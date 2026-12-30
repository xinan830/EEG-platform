"""Single authoritative startup, teardown, and resource ownership manifest."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI


logger = logging.getLogger("brain_platform.lifecycle")


@dataclass(frozen=True)
class LifecycleStep:
    """One named process resource with optional start/stop hooks."""

    name: str
    owner: str
    scope: str
    start: Callable[[], None] | None = None
    stop: Callable[[], None] | None = None


class AppLifecycle:
    """Coordinates ordered startup with rollback and idempotent teardown."""

    def __init__(
        self,
        steps: Iterable[LifecycleStep],
        *,
        delete_listeners: Iterable[tuple[Any, Callable[[str], None]]] = (),
    ) -> None:
        self._steps = tuple(steps)
        self._delete_listeners = tuple(delete_listeners)
        self._lock = threading.RLock()
        self._shutdown_done = False

    def resource_manifest(self) -> tuple[dict[str, str], ...]:
        """Return read-only ownership metadata for diagnostics and audits."""
        return tuple(
            {"name": step.name, "owner": step.owner, "scope": step.scope}
            for step in self._steps
        )

    def startup(self) -> None:
        """Start resources in order; roll back already-started steps on failure."""
        with self._lock:
            self._shutdown_done = False
            self._startup_owned()

    def _startup_owned(self) -> None:
        # Stop-only resources were already acquired by the composition root.
        owned = {i for i, step in enumerate(self._steps) if step.start is None}
        try:
            for i, step in enumerate(self._steps):
                if step.start is not None:
                    step.start()
                    owned.add(i)
        except BaseException:
            logger.exception("lifecycle_startup_failed rolling_back=%d", len(owned))
            for i in sorted(owned, reverse=True):
                self._safe_stop(self._steps[i])
            self._unregister_listeners()
            self._shutdown_done = True
            raise

    def shutdown(self) -> None:
        """Stop all registered resources idempotently without skipping errors."""
        with self._lock:
            if self._shutdown_done:
                return
            self._shutdown_done = True
            for step in reversed(self._steps):
                self._safe_stop(step)
            self._unregister_listeners()

    def _safe_stop(self, step: LifecycleStep) -> None:
        if step.stop is None:
            return
        try:
            step.stop()
        except Exception:
            logger.exception("lifecycle_stop_failed resource=%s owner=%s", step.name, step.owner)

    def _unregister_listeners(self) -> None:
        for recording_service, listener in self._delete_listeners:
            remove = getattr(recording_service, "remove_delete_listener", None)
            if callable(remove):
                try:
                    remove(listener)
                except Exception:
                    logger.exception("lifecycle_listener_unregister_failed")


def build_app_lifecycle(
    application: FastAPI,
    *,
    delete_listeners: Iterable[tuple[Any, Callable[[str], None]]] = (),
) -> AppLifecycle:
    """Build the single production resource lifecycle for ``application``."""
    steps = (
        LifecycleStep(
            name="live_recording_access",
            owner="live_recording_access_service",
            scope="process",
            stop=application.state.live_recording_access_service.close_all,
        ),
        LifecycleStep(
            name="live_faa_periods",
            owner="faa_period_service",
            scope="process",
            stop=lambda: application.state.faa_period_service.shutdown(wait=True),
        ),
        LifecycleStep(
            name="live_analysis_coordinator",
            owner="live_analysis_coordinator",
            scope="process",
            stop=lambda: application.state.live_analysis_coordinator.shutdown(wait=True),
        ),
        LifecycleStep(
            name="scientific_compute_coordinator",
            owner="scientific_compute_coordinator",
            scope="process",
            stop=application.state.scientific_compute_coordinator.close,
        ),
        LifecycleStep(
            name="dynamic_window_service",
            owner="dynamic_window_service",
            scope="process",
            stop=lambda: application.state.dynamic_window_service.close(wait=True),
        ),
        LifecycleStep(
            name="waveform_playback_service",
            owner="waveform_playback_service",
            scope="process",
            stop=application.state.waveform_playback_service.close_all,
        ),
        LifecycleStep(
            name="live_filter_service",
            owner="live_filter_service",
            scope="process",
            stop=lambda: (
                getattr(application.state, "live_filter_service", None) is not None
                and application.state.live_filter_service.close_all()
            ),
        ),
        LifecycleStep(
            name="research_batch_service",
            owner="research_batch_service",
            scope="process",
            stop=lambda: (
                getattr(application.state, "research_batch_service", None) is not None
                and application.state.research_batch_service.shutdown(wait=True)
            ),
        ),
        LifecycleStep(
            name="spikenet2_ied_service",
            owner="spikenet2_ied_service",
            scope="process",
            stop=lambda: (
                getattr(application.state, "spikenet2_ied_service", None) is not None
                and application.state.spikenet2_ied_service.shutdown(wait=True)
            ),
        ),
        LifecycleStep(
            name="persistent_run_worker",
            owner="run_worker",
            scope="process",
            start=application.state.run_worker.start,
            stop=application.state.run_worker.stop,
        ),
    )
    return AppLifecycle(steps, delete_listeners=delete_listeners)
