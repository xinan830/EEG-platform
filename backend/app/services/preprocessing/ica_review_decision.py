"""Audit record builder and disk persistence for user-confirmed ICA component decisions."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from typing import Any, Sequence
import uuid

from app.scientific.contracts.artifact_removal import ArtifactRemovalSpec, IcaReviewError

_FINGERPRINT_PATTERN = re.compile(r"^[0-9a-f]{24}$")


def validate_ica_application_decision(recording_id: str, spec: ArtifactRemovalSpec, decision: dict | None) -> None:
    """A selection is executable only when it exactly matches the saved model-bound decision."""
    if not spec.ica_fit_fingerprint or spec.ica_exclude_components is None or decision is None:
        raise IcaReviewError("ICA_REVIEW_REQUIRED", "请先审查并保存 ICA 成分选择，再执行预处理。")
    if (decision.get("recording_id") != str(recording_id)
            or decision.get("ica_fit_fingerprint") != spec.ica_fit_fingerprint
            or decision.get("user_excluded_components") != list(spec.ica_exclude_components)):
        raise IcaReviewError("ICA_REVIEW_DECISION_MISMATCH", "ICA 选择与已保存决策不一致，请重新确认。")


def _validate_fingerprint(fingerprint: str) -> str:
    value = str(fingerprint)
    if _FINGERPRINT_PATTERN.fullmatch(value) is None:
        raise ValueError("ICA fit fingerprint must be a 24-character lowercase SHA-256 prefix")
    return value


def build_ica_decision_record(
    recording_id: str,
    fingerprint: str,
    model: Any,
    user_excluded_components: Sequence[int],
) -> dict[str, Any]:
    """Build an immutable audit record separating model recommendations from user choices."""
    fingerprint = _validate_fingerprint(fingerprint)
    n_comp = len(model.component_scores)
    cleaned: list[int] = []
    seen: set[int] = set()
    for raw in user_excluded_components:
        idx = int(raw)
        if idx < 0 or idx >= n_comp:
            raise ValueError(f"ICA component index {idx} out of range [0, {n_comp})")
        if idx not in seen:
            seen.add(idx)
            cleaned.append(idx)
    cleaned.sort()
    rec_set = set(int(i) for i in model.recommended_exclude_components)
    user_set = set(cleaned)
    comp_rows = [
        {
            "component_index": int(row.get("component_index", i)),
            "iclabel_label": row.get("iclabel_label"),
            "iclabel_probability": row.get("iclabel_probability"),
            "iclabel_probabilities": row.get("iclabel_probabilities"),
            "recommended_exclude": bool(row.get("recommended_exclude", False)),
            "recommendation_reasons": list(row.get("recommendation_reasons") or ()),
            "user_excluded": int(row.get("component_index", i)) in user_set,
        }
        for i, row in enumerate(model.component_scores)
    ]
    return {
        "schema_version": 1,
        "recording_id": str(recording_id),
        "ica_fit_fingerprint": fingerprint,
        "confirmed_at": datetime.now(timezone.utc).isoformat(),
        "recommended_exclude_components": sorted(rec_set),
        "user_excluded_components": cleaned,
        "override_added_components": sorted(user_set - rec_set),
        "override_removed_components": sorted(rec_set - user_set),
        "classifier_method": model.classifier_method,
        "classifier_status": model.classifier_status,
        "classifier_version": model.classifier_version,
        "onnxruntime_version": model.onnxruntime_version,
        "iclabel_model_sha256": model.iclabel_model_sha256,
        "recommendation_rule_version": model.recommendation_rule_version,
        "fit_parameters": {
            "ica_algorithm": model.ica_algorithm,
            "fit_bandpass_hz": None if model.fit_bandpass_hz is None else list(model.fit_bandpass_hz),
            "fit_notch_hz": model.fit_notch_hz,
            "sampling_rate_hz": float(model.sampling_rate_hz),
            "sample_count": int(model.sample_count),
            "channel_names": list(model.channel_names),
            "eog_channels_used": list(model.eog_channels_used),
            "ecg_channels_used": list(model.ecg_channels_used),
        },
        "component_decisions": comp_rows,
    }


def write_decision_file(rec_dir: Path, fingerprint: str, record: dict[str, Any]) -> None:
    fingerprint = _validate_fingerprint(fingerprint)
    rec_dir.mkdir(parents=True, exist_ok=True)
    tmp = rec_dir / f".{fingerprint}.{uuid.uuid4().hex[:8]}.decision.json"
    try:
        tmp.write_text(json.dumps(record, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, rec_dir / f"{fingerprint}.decision.json")
    finally:
        tmp.unlink(missing_ok=True)


def read_decision_file(rec_dir: Path, fingerprint: str | None = None) -> dict[str, Any] | None:
    if fingerprint is not None:
        fingerprint = _validate_fingerprint(fingerprint)
        path = rec_dir / f"{fingerprint}.decision.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    if not rec_dir.is_dir():
        return None
    files = sorted(rec_dir.glob("*.decision.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return json.loads(files[0].read_text(encoding="utf-8")) if files else None
