"""Recover queued windows through normal admission while respecting shutdown and capacity."""

from uuid import uuid4

from app.algorithm_runtime.errors import DynamicWindowCapacityExceededError
from app.algorithm_runtime.on_demand import DynamicWindowRequest
from app.persistence.repositories.dynamic_window import DynamicWindowRepository


def recover_queued_windows(
    repository: DynamicWindowRepository, capabilities, limit: int, stopped, ensure, logger,
) -> None:
    repository.recover_expired_attempts()
    repository.recover_orphaned_full_producers()
    for window in repository.recoverable_windows(limit):
        if stopped():
            return
        session = repository.get_session(window.session_id)
        if session.algorithm_id not in {item.manifest.algorithm_id for item in capabilities.list()}:
            continue
        payload = DynamicWindowRequest(
            recording_id=session.recording_id, algorithm_id=session.algorithm_id,
            definition_id=session.definition_id, definition_version=session.definition_version,
            config=session.configuration, cursor_sample=window.end_sample,
            project_id=session.project_id, request_id=f"recovery-{uuid4().hex}",
        )
        try:
            ensure(payload, recovering=window)
        except DynamicWindowCapacityExceededError:
            break
        except (KeyError, ValueError) as exc:
            logger.exception("dynamic_window_recovery_invalid window_id=%s", window.window_id)
            current = repository.get_window(window.window_id)
            if current is not None and current.state == "queued":
                repository.transition_window(window.window_id, "failed", quality="failed",
                    failure={"code": "WINDOW_RECOVERY_IDENTITY_INVALID", "message": str(exc)})


def run_recovery_loop(stop, recover, logger) -> None:
    while not stop.wait(1):
        try:
            recover()
        except Exception:
            logger.exception("dynamic_window_recovery_failed")
