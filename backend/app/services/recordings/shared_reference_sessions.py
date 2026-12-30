"""Process-local, session-scoped shared-reference confirmation registry.

Confirmations are intentionally held in memory only (never persisted to SQLite)
so reopening a recording, restarting the backend, saving presets, or replaying a
confirmation ID from another recording/revision never auto-confirms a reference.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from threading import RLock
from uuid import uuid4

from app.scientific.contracts.signal_input_identity import ReferenceEvidence


class SharedReferenceError(ValueError):
    """Structured error for session-scoped shared-reference confirmation."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 422,
        details: dict[str, object] | None = None,
    ) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


@dataclass(frozen=True)
class SharedReferenceConfirmation:
    recording_id: str
    confirmation_id: str
    selection_revision: int
    source_sha256: str | None
    role_fingerprint: str | None
    reference_status: str
    confirmed_at: str

    def to_dict(self) -> dict[str, object]:
        return {
            "recording_id": self.recording_id,
            "confirmation_id": self.confirmation_id,
            "selection_revision": self.selection_revision,
            "source_sha256": self.source_sha256,
            "role_fingerprint": self.role_fingerprint,
            "reference_status": self.reference_status,
            "confirmed_at": self.confirmed_at,
            "scope": "current_session_only",
        }


class SharedReferenceSessionStore:
    """Thread-safe in-memory confirmation store with monotonic selection revisions."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._revisions: dict[str, int] = {}
        self._confirmations: dict[str, SharedReferenceConfirmation] = {}

    def selection_revision(self, recording_id: str) -> int:
        with self._lock:
            return self._revisions.get(str(recording_id), 0)

    def bump_selection_revision(self, recording_id: str, *, clear_confirmation: bool = False) -> int:
        rec_id = str(recording_id)
        with self._lock:
            next_rev = self._revisions.get(rec_id, 0) + 1
            self._revisions[rec_id] = next_rev
            if clear_confirmation:
                self._confirmations.pop(rec_id, None)
            return next_rev

    def active_confirmation(
        self,
        recording,
        *,
        role_fingerprint: str | None,
    ) -> SharedReferenceConfirmation | None:
        rec_id = str(recording.id)
        with self._lock:
            current = self._confirmations.get(rec_id)
            if current is None:
                return None
            if (
                current.source_sha256 != recording.source_sha256
                or (current.role_fingerprint or None) != (role_fingerprint or None)
            ):
                self._confirmations.pop(rec_id, None)
                self._revisions[rec_id] = self._revisions.get(rec_id, 0) + 1
                return None
            return current

    def confirm(
        self,
        recording,
        *,
        role_fingerprint: str | None,
        reference_evidence: ReferenceEvidence,
        has_trusted_snapshot: bool = False,
        expected_source_sha256: str | None = None,
        expected_role_fingerprint: str | None = None,
        expected_selection_revision: int | None = None,
    ) -> SharedReferenceConfirmation:
        rec_id = str(recording.id)
        if expected_source_sha256 is not None and expected_source_sha256 != recording.source_sha256:
            raise SharedReferenceError(
                "SHARED_REFERENCE_REVISION_STALE",
                "录音源摘要已变化，请重新读取后再确认。",
                status_code=409,
                details={"field": "source_sha256", "recovery_action": "reload_input_state"},
            )
        if (
            expected_role_fingerprint is not None
            and (expected_role_fingerprint or None) != (role_fingerprint or None)
        ):
            raise SharedReferenceError(
                "SHARED_REFERENCE_REVISION_STALE",
                "通道身份已变化，请重新读取后再确认。",
                status_code=409,
                details={"field": "role_fingerprint", "recovery_action": "reload_input_state"},
            )
        if has_trusted_snapshot:
            raise SharedReferenceError(
                "SHARED_REFERENCE_ALREADY_EXPLICIT",
                "当前录音已有可信采集参考快照，不允许用人工共同参考确认覆盖。",
                status_code=409,
                details={"field": "reference_evidence", "recovery_action": "use_acquisition_snapshot"},
            )
        if reference_evidence.status == "conflict" or not reference_evidence.can_confirm_shared_reference:
            reason = reference_evidence.unavailable_reason or "shared_reference_not_confirmable"
            raise SharedReferenceError(
                "SHARED_REFERENCE_CONFLICT",
                f"当前录音不能确认共同参考：{reason}",
                status_code=422,
                details={
                    "reason": reason,
                    "conflicts": list(reference_evidence.conflicts),
                    "recovery_action": "inspect_channel_identities",
                },
            )
        with self._lock:
            current_rev = self._revisions.get(rec_id, 0)
            if expected_selection_revision is not None and expected_selection_revision != current_rev:
                raise SharedReferenceError(
                    "SHARED_REFERENCE_REVISION_STALE",
                    "选择修订已过期，请刷新输入状态后重新确认。",
                    status_code=409,
                    details={
                        "field": "selection_revision",
                        "expected": expected_selection_revision,
                        "current": current_rev,
                        "recovery_action": "reload_input_state",
                    },
                )
            if rec_id in self._confirmations:
                raise SharedReferenceError(
                    "SHARED_REFERENCE_ALREADY_CONFIRMED",
                    "该录音已有有效的共同参考确认，请刷新输入状态。",
                    status_code=409,
                    details={"field": "confirmation_id", "recovery_action": "reload_input_state"},
                )
            next_rev = current_rev + 1
            confirmation = SharedReferenceConfirmation(
                recording_id=rec_id,
                confirmation_id=f"srconf-{uuid4().hex}",
                selection_revision=next_rev,
                source_sha256=recording.source_sha256,
                role_fingerprint=role_fingerprint or None,
                reference_status="user_declared",
                confirmed_at=datetime.now(timezone.utc).isoformat(),
            )
            self._revisions[rec_id] = next_rev
            self._confirmations[rec_id] = confirmation
            return confirmation

    def revoke(self, recording_id: str, *, confirmation_id: str | None = None) -> int:
        rec_id = str(recording_id)
        with self._lock:
            current = self._confirmations.get(rec_id)
            if current is None or current.confirmation_id != confirmation_id:
                raise SharedReferenceError(
                    "SHARED_REFERENCE_CONFIRMATION_INVALID",
                    "指定的共同参考确认已失效或不属于当前录音。",
                    status_code=409,
                    details={"field": "confirmation_id", "recovery_action": "reload_input_state"},
                )
            self._confirmations.pop(rec_id, None)
            next_rev = self._revisions.get(rec_id, 0) + 1
            self._revisions[rec_id] = next_rev
            return next_rev

    def clear_recording(self, recording_id: str) -> None:
        rec_id = str(recording_id)
        with self._lock:
            self._confirmations.pop(rec_id, None)
            self._revisions.pop(rec_id, None)

    def verify(
        self,
        recording,
        *,
        role_fingerprint: str | None,
        confirmation_id: str | None = None,
        expected_selection_revision: int | None = None,
    ) -> SharedReferenceConfirmation:
        rec_id = str(recording.id)
        with self._lock:
            current = self._confirmations.get(rec_id)
            current_rev = self._revisions.get(rec_id, 0)
            if current is None:
                raise SharedReferenceError(
                    "SHARED_REFERENCE_NOT_CONFIRMED",
                    "当前会话尚未确认共同参考，或确认已撤销/过期。",
                    status_code=409,
                    details={"field": "confirmation_id", "recovery_action": "confirm_shared_reference"},
                )
            if (
                current.source_sha256 != recording.source_sha256
                or (current.role_fingerprint or None) != (role_fingerprint or None)
            ):
                self._confirmations.pop(rec_id, None)
                self._revisions[rec_id] = current_rev + 1
                raise SharedReferenceError(
                    "SHARED_REFERENCE_REVISION_STALE",
                    "录音源或通道身份已变化，原共同参考确认已失效。",
                    status_code=409,
                    details={"field": "role_fingerprint", "recovery_action": "confirm_shared_reference"},
                )
            if confirmation_id is not None and current.confirmation_id != confirmation_id:
                raise SharedReferenceError(
                    "SHARED_REFERENCE_CONFIRMATION_INVALID",
                    "共同参考确认凭证无效或已过期，禁止重放。",
                    status_code=409,
                    details={"field": "confirmation_id", "recovery_action": "reload_input_state"},
                )
            if expected_selection_revision is not None and expected_selection_revision != current_rev:
                raise SharedReferenceError(
                    "SHARED_REFERENCE_REVISION_STALE",
                    "选择修订已变化，请重新读取后再运行。",
                    status_code=409,
                    details={
                        "field": "selection_revision",
                        "expected": expected_selection_revision,
                        "current": current_rev,
                        "recovery_action": "reload_input_state",
                    },
                )
            return current
