"""Cross-layer contract, error serialization, snapshot, and lifecycle tests."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.api.domain_errors import comparison_domain_error_handler
from app.core.api_contract import RequestContextMiddleware
from app.core.execution_snapshot_builder import build_execution_snapshot
from app.core.execution_snapshot_contract import SnapshotParamItem
from app.core.execution_snapshot_extractors import extract_signal_processing, normalize_reference_label
from app.lifecycle import AppLifecycle, LifecycleStep
from app.services.analysis.comparison_errors import ComparisonDomainError


def test_comparison_domain_error_preserves_structured_dict_without_stringifying():
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)
    app.add_exception_handler(ComparisonDomainError, comparison_domain_error_handler)

    @app.get("/fail")
    def fail():
        raise ComparisonDomainError(
            status_code=409,
            detail={"code": "COMPARISON_STALE", "message": "预览已过期", "expected_digest": "abc"},
        )

    client = TestClient(app)
    resp = client.get("/fail", headers={"X-Request-ID": "req-contract-1"})
    assert resp.status_code == 409
    assert resp.headers["X-Request-ID"] == "req-contract-1"
    body = resp.json()
    assert body["code"] == "COMPARISON_STALE"
    assert body["message"] == "预览已过期"
    assert body["request_id"] == "req-contract-1"
    assert body["details"] == {"expected_digest": "abc"}
    assert "{" not in body["message"]


def test_execution_snapshot_handles_deterministic_ts_no_valid_value_and_reference_normalization():
    raw_ref = {"mode": "acquisition_montage_snapshot", "analysis_montage": {"id": "system-ant-ref", "formulas": [{"negative_kind": "originalhardwarereference"}]}}
    label, mid = normalize_reference_label(str(raw_ref))
    assert label == "原始硬件参考 (REF)"
    assert mid == "system-ant-ref"
    assert "{" not in label

    sig = extract_signal_processing(preprocessing=None, filter_low_hz=1.0, filter_high_hz=50.0, notch_hz=50.0)
    snap = build_execution_snapshot(
        effective_evidence={
            "recording_id": "rec-1",
            "algorithm_id": "specparam",
            "algorithm_version": "v3",
            "requested_start_s": 0.0,
            "requested_end_s": 10.0,
            "effective_start_s": 0.0,
            "effective_end_s": 10.0,
            "effective_clean_duration_s": 0.0,
            "effective_channels": ["F3"],
            "selected_reference": raw_ref,
            "quality_status": "unavailable",
        },
        algorithm_label="FOOOF 谱分解",
        signal_processing=sig,
        algorithm_params=[SnapshotParamItem("mean_mae", "平均 MAE", "—")],
        generated_at="2026-12-30T00:00:00Z",
    )
    assert snap["schema_version"] == "execution-snapshot-v1"
    assert snap["reproducibility"]["generated_at"] == "2026-12-30T00:00:00Z"
    assert snap["data_input"]["selected_reference"] == "原始硬件参考 (REF)"
    assert snap["overall_status"] == "error"
    assert snap["time_window"]["valid_coverage_ratio"] == 0.0


def test_app_lifecycle_rolls_back_in_reverse_order_and_shutdown_is_idempotent():
    events: list[str] = []

    class FakeRecordings:
        def remove_delete_listener(self, listener):
            events.append(f"unreg:{listener.__name__}")

    def listener_a(rid: str) -> None:
        pass

    lifecycle = AppLifecycle(
        (
            LifecycleStep("s1", "owner1", "process", start=lambda: events.append("start:s1"), stop=lambda: events.append("stop:s1")),
            LifecycleStep("s2", "owner2", "process", start=lambda: (_ for _ in ()).throw(RuntimeError("boom")), stop=lambda: events.append("stop:s2")),
        ),
        delete_listeners=((FakeRecordings(), listener_a),),
    )
    with pytest.raises(RuntimeError, match="boom"):
        lifecycle.startup()
    assert events == ["start:s1", "stop:s1", "unreg:listener_a"]
    lifecycle.shutdown()
    assert events == ["start:s1", "stop:s1", "unreg:listener_a"]


def test_action_id_and_request_id_propagate_through_middleware_and_contextvars():
    from app.core.api_contract import get_current_action_id, get_current_request_id

    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)

    @app.get("/ctx")
    def ctx():
        return {"request_id": get_current_request_id(), "action_id": get_current_action_id()}

    client = TestClient(app)
    resp = client.get("/ctx", headers={"X-Request-ID": "req-42", "X-Action-Id": "act-99"})
    assert resp.status_code == 200
    assert resp.headers["X-Request-ID"] == "req-42"
    assert resp.headers["X-Action-Id"] == "act-99"
    assert resp.json() == {"request_id": "req-42", "action_id": "act-99"}
    assert get_current_request_id() is None
    assert get_current_action_id() is None


def test_log_redaction_preserves_trailing_fields_and_prunes_old_files(tmp_path):
    from app.core.logging_setup import prune_old_logs, redact_log_text

    sample = r"err path=C:\Users\Alice\rec.edf unc=\\srv\share\a.bdf home=/home/bob/data.edf token=xyz status=409 elapsed_ms=4.2"
    redacted = redact_log_text(sample)
    private = redact_log_text(r"path=C:\Sample Folder\private.edf authorization=Bearer dummy_value status=400")
    assert "private" not in private and "dummy_value" not in private and "status=400" in private
    assert "Alice" not in redacted and "srv" not in redacted and "bob" not in redacted and "xyz" not in redacted
    assert "status=409" in redacted and "elapsed_ms=4.2" in redacted and "token=<redacted>" in redacted

    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    for i in range(5):
        p = log_dir / f"backend-2026120{i}.log"
        p.write_text("x", encoding="utf-8")
    removed = prune_old_logs(log_dir, max_files=2)
    assert removed == 3
    assert len(list(log_dir.glob("backend-*.log*"))) == 2
