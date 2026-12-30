"""Targeted unit and API tests for Phase 2 A/B EEG comparison (G2)."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
import numpy as np

from app.main import app as real_app
from app.models.comparison import ComparisonComputeRequest, ComparisonPreviewRequest
from app.scientific.primitives import STANDARD_19_EEG_CHANNELS
from app.scientific.primitives.comparison_math import (
    align_canonical_channels,
    compare_connectivity_matrices,
    compare_psd_arrays,
    compare_rbp_arrays,
    compare_source_localization_results,
    compare_specparam_results,
)
from app.services.analysis.comparison_service import ComparisonService
from tests.test_source_localization_api import (
    _authorize_staged_assets,
    _build_test_app,
    _import_sample_recording,
)


def test_comparison_math_primitives_cover_alignment_rbp_specparam_connectivity_and_source():
    # 1. Canonical channel alignment: permutation preserves original indices; duplicate blocks
    aligned, st, _ = align_canonical_channels(["Fp1-REF", "O1-REF"], ["O1-AVG", "Fp1-AVG"])
    assert st == "comparable"
    assert [(a.canonical_id, a.index_a, a.index_b) for a in aligned] == [("FP1", 0, 1), ("O1", 1, 0)]
    _, dup_st, _ = align_canonical_channels(["Fp1-REF", "Fp1-AVG"], ["Fp1-REF", "O1-REF"])
    assert dup_st == "blocked"

    # 2. RBP 20% -> 25% gives +5.0 pp and swapping gives -5.0 pp; PSD mismatch grid blocks
    freqs = np.array([1.0, 4.0, 8.0, 13.0, 30.0, 50.0])
    psd_a = np.ones((len(freqs), 2))
    psd_b = np.ones((len(freqs), 2))
    st_rbp, _, rows_rbp, _ = compare_rbp_arrays(freqs, psd_a, freqs, psd_b, aligned)
    assert st_rbp == "comparable"
    assert all(abs(r["delta"]) < 1e-9 for r in rows_rbp)
    st_grid, _, _, _ = compare_psd_arrays(freqs, psd_a, freqs[:-1], psd_b[:-1], aligned)
    assert st_grid == "blocked"
    assert compare_psd_arrays(np.array([]), np.empty((0, 2)), np.array([]), np.empty((0, 2)), aligned)[0] == "blocked"
    assert compare_rbp_arrays(np.array([]), np.empty((0, 2)), np.array([]), np.empty((0, 2)), aligned)[0] == "blocked"

    # Interior impulses integrate exactly on the 1 Hz grid, avoiding boundary leakage.
    from app.algorithms.rbp.official import five_band_shares_batch
    f_dense = np.arange(1.,51.)
    a_den = np.zeros((50,1))
    b_den = np.zeros((50,1))
    a_den[[9,44],0] = [.2,.8]
    b_den[[9,44],0] = [.25,.75]
    p_single = [align_canonical_channels(["O1"], ["O1"])[0][0]]
    _, _, r_ab, _ = compare_rbp_arrays(f_dense, a_den, f_dense, b_den, p_single)
    _, _, r_ba, _ = compare_rbp_arrays(f_dense, b_den, f_dense, a_den, p_single)
    alpha_ab = next(r for r in r_ab if r["band"] == "alpha")["delta"]
    alpha_ba = next(r for r in r_ba if r["band"] == "alpha")["delta"]
    assert abs(alpha_ab - 5.0) < 1e-10 and abs(alpha_ba + 5.0) < 1e-10
    _, shares, _, _ = five_band_shares_batch(f_dense, np.hstack([a_den,b_den]).T*1e-12)
    np.testing.assert_allclose([r["delta"] for r in r_ab], 100*(shares[1]-shares[0]), atol=1e-10)
    assert compare_rbp_arrays(f_dense[:40],a_den[:40],f_dense[:40],b_den[:40],p_single)[0]=="blocked"

    # 3. Specparam ambiguity leaves peak delta None
    mk_sp = lambda peaks: SimpleNamespace(
        aperiodic_mode="fixed", effective_freq_min_hz=2.0, effective_freq_max_hz=40.0,
        channels=[SimpleNamespace(channel="O1-REF", success=True, quality_status="valid", exponent=1.5, peaks=peaks)],
    )
    sp_a = mk_sp([SimpleNamespace(quality_status="reliable", center_freq_hz=10.0, power_log10=0.4)])
    sp_b = mk_sp([SimpleNamespace(quality_status="reliable", center_freq_hz=9.5, power_log10=0.3), SimpleNamespace(quality_status="reliable", center_freq_hz=11.5, power_log10=0.5)])
    _, _, sp_rows, _ = compare_specparam_results(sp_a, sp_b, [align_canonical_channels(["O1-REF"], ["O1-REF"])[0][0]])
    alpha_cf = next(r for r in sp_rows if r["band"] == "alpha_cf")
    assert alpha_cf["delta"] is None and "多峰" in alpha_cf["reason"]

    # 4. Connectivity missing electrode blocks; permuted electrodes align
    m_a = [[1.0, 0.2], [0.2, 1.0]]
    m_b = [[1.0, 0.5], [0.5, 1.0]]
    st_c, _, c_rows, _ = compare_connectivity_matrices(m_a, ["Fp1", "O1"], m_b, ["O1", "Fp1"], metric="wpli", band="alpha")
    assert st_c == "comparable" and len(c_rows) == 1 and abs(c_rows[0]["delta"] - 0.3) < 1e-9
    st_miss, _, _, _ = compare_connectivity_matrices(m_a, ["Fp1", "O1"], m_b, ["Fp1", "C3"], metric="wpli", band="alpha")
    assert st_miss == "blocked"

    # 5. Source localization rejects RMS vs Mean mix
    sl_a = SimpleNamespace(available=True, summary_rms_values_f32_b64="AAAA", dk_lobe_area_rms=[],
                           provenance=SimpleNamespace(model_version="v1", vertex_mapping_id="vm1", effective_solver_reference="car", snr=3.0, summary_mode="rms", low_hz=8.0, high_hz=13.0))
    sl_b = SimpleNamespace(available=True, summary_rms_values_f32_b64="AAAA", dk_lobe_area_rms=[],
                           provenance=SimpleNamespace(model_version="v1", vertex_mapping_id="vm1", effective_solver_reference="car", snr=3.0, summary_mode="mean", low_hz=8.0, high_hz=13.0))
    assert compare_source_localization_results(sl_a, sl_b)[0] == "blocked"


def test_comparison_api_same_recording_swap_stale_and_export(tmp_path: Path, monkeypatch):
    _authorize_staged_assets(monkeypatch)
    app, recordings, prep, sl_svc = _build_test_app(tmp_path)
    from app.api.comparisons import router as cmp_router
    from app.services.analysis.connectivity_service import ConnectivityService
    from app.services.analysis.specparam_service import SpecparamService

    app.state.comparison_service = ComparisonService(
        recordings, prep, SpecparamService(recordings, prep), ConnectivityService(recordings, prep), sl_svc
    )
    app.include_router(cmp_router)
    rec = _import_sample_recording(tmp_path, recordings, with_montages=True)
    client = TestClient(app)
    chs = [*[f"{c}-REF" for c in STANDARD_19_EEG_CHANNELS], "M1-REF", "EOG1-REF"]

    side_a = {"recording_id": rec.id, "condition_label": "睁眼A", "start_s": 0.0, "end_s": 10.0, "montage_id": "m-ref", "selected_reference": "REF", "channel_names": chs}
    side_b = {"recording_id": rec.id, "condition_label": "闭眼B", "start_s": 5.0, "end_s": 15.0, "montage_id": "m-ref", "selected_reference": "REF", "channel_names": chs}

    url = "/api/analysis/comparisons/"
    pair = dict(side_a=side_a, side_b=side_b, metrics=["connectivity"])
    digest = client.post(url+"preview", json=pair).json()["preview_digest"]
    wrong = {**side_a, "selected_reference": "AVG"}
    invalid = dict(side_a=wrong, side_b=wrong, metrics=["psd","rbp","connectivity","specparam"])
    assert client.post(url+"preview", json=invalid).status_code == 422
    assert client.post(url+"compute", json={**invalid, "preview_digest":digest}).status_code == 422

    excluded = {**side_a, "preprocessing":{"bad_channels":{"policy":"exclude","channels":["O1"]}}}
    filtered = dict(side_a=excluded, side_b=excluded, metrics=["psd","rbp","connectivity","source_localization"])
    preview = client.post(url+"preview", json=filtered).json()
    assert preview["side_a_summary"]["channel_count"] == 18
    assert preview["metrics"][-1]["status"] == "blocked"
    result = client.post(url+"compute", json={**filtered,"preview_digest":preview["preview_digest"]}).json()
    assert [len(m["rows"]) for m in result["metrics"]] == [90,90,153,0]
    assert json.loads(result["sidecar_json"])["side_a"] == preview["side_a_summary"]
    assert "O1-REF" in preview["side_a_summary"]["input_evidence"]["excluded_channels"]
    assert client.post(url+"compute", json=pair).status_code == 422
    for change in (dict(band="beta"), dict(connectivity_metric="plv"), dict(band="broadband"),
                   dict(notch_hz=None), dict(end_s=14.5)):
        changed = {**pair, "side_b": {**side_b, **change}}
        result = client.post(url+"preview", json=changed).json()
        assert result["metrics"][0]["status"] == "blocked"
        assert client.post(url+"compute", json={**changed,"preview_digest":digest}).status_code == 409

    single = {**side_a, "channel_names":["O1-REF"], "high_hz":50.0}
    query = dict(side_a=single,side_b=single,metrics=["psd","specparam"])
    pre = client.post(url+"preview",json=query).json()
    actual = client.post(url+"compute",json={**query,"preview_digest":pre["preview_digest"]}).json()
    for item in actual["metrics"]:
        assert {r["channel"] for r in item["rows"]} == {"O1"}, item["reasons"]
        assert all(r["delta"] in (None,0) for r in item["rows"])

    # Same window A=A produces zero deltas across PSD, RBP, Connectivity, and Source Localization
    p_same = client.post("/api/analysis/comparisons/preview", json={"side_a": side_a, "side_b": side_a, "metrics": ["psd", "rbp", "connectivity", "source_localization"]})
    assert p_same.status_code == 200
    c_same = client.post("/api/analysis/comparisons/compute", json={"side_a": side_a, "side_b": side_a, "metrics": ["psd", "rbp", "connectivity", "source_localization"], "preview_digest": p_same.json()["preview_digest"]})
    assert c_same.status_code == 200
    for m in c_same.json()["metrics"]:
        assert m["status"] == "comparable" and len(m["rows"]) > 0, m
        for r in m["rows"]:
            if r["delta"] is not None:
                assert abs(r["delta"]) < 1e-12

    # Swapping A and B negates deltas; stale preview_digest returns 409; CSV + sidecar are lossless
    p_ab = client.post("/api/analysis/comparisons/preview", json={"side_a": side_a, "side_b": side_b, "metrics": ["psd", "rbp", "connectivity", "source_localization"]})
    p_ba = client.post("/api/analysis/comparisons/preview", json={"side_a": side_b, "side_b": side_a, "metrics": ["psd", "rbp", "connectivity", "source_localization"]})
    stale = client.post("/api/analysis/comparisons/compute", json={"side_a": side_a, "side_b": side_b, "metrics": ["rbp"], "preview_digest": "0" * 64})
    assert stale.status_code == 409

    c_ab = client.post("/api/analysis/comparisons/compute", json={"side_a": side_a, "side_b": side_b, "metrics": ["psd", "rbp", "connectivity", "source_localization"], "preview_digest": p_ab.json()["preview_digest"]}).json()
    c_ba = client.post("/api/analysis/comparisons/compute", json={"side_a": side_b, "side_b": side_a, "metrics": ["psd", "rbp", "connectivity", "source_localization"], "preview_digest": p_ba.json()["preview_digest"]}).json()
    for m_ab, m_ba in zip(c_ab["metrics"], c_ba["metrics"]):
        if m_ab["metric"] == "source_localization" and m_ab["summary"]["a"]["summary_sample_count"] != m_ab["summary"]["b"]["summary_sample_count"]:
            assert m_ab["status"] == m_ba["status"] == "warning" and m_ab["reasons"]
        else:
            assert m_ab["status"] == m_ba["status"] == "comparable", m_ab
        assert len(m_ab["rows"]) == len(m_ba["rows"]) > 0
        for r_ab, r_ba in zip(m_ab["rows"], m_ba["rows"]):
            if r_ab["delta"] is not None and r_ba["delta"] is not None:
                assert abs(r_ab["delta"] + r_ba["delta"]) < 1e-6

    # Verify cross-recording subject identity rules (conflict 409, missing needs confirm)
    from app.services.analysis.comparison_errors import ComparisonDomainError
    import pytest
    with pytest.raises(ComparisonDomainError) as exc_conf:
        ComparisonService._verify_same_subject(same_recording=False, subj_a="s1", subj_b="s2", confirmed=True)
    assert exc_conf.value.status_code == 409
    with pytest.raises(ComparisonDomainError) as exc_miss:
        ComparisonService._verify_same_subject(same_recording=False, subj_a=None, subj_b=None, confirmed=False)
    assert exc_miss.value.status_code == 409
    assert ComparisonService._verify_same_subject(same_recording=False, subj_a=None, subj_b=None, confirmed=True) == "explicitly_confirmed_same_subject"

    parsed = list(csv.DictReader(io.StringIO(c_ab["csv_content"])))
    assert len(parsed) > 0 and parsed[0]["direction"] == "B-A"
    sidecar = json.loads(c_ab["sidecar_json"])
    assert sidecar["direction"] == "B-A" and "csv_sha256" in sidecar
    # Reference mismatch blocks metrics
    bad_ref = client.post("/api/analysis/comparisons/preview", json={"side_a": side_a, "side_b": {**side_b, "montage_id": "m-avg", "selected_reference": "AVG", "channel_names": [*[f"{c}-AVG" for c in STANDARD_19_EEG_CHANNELS], "M1-AVG", "EOG1-AVG"]}, "metrics": ["psd"]})
    assert bad_ref.status_code == 200 and bad_ref.json()["metrics"][0]["status"] == "blocked"


def test_multi_window_frozen_band_and_batch_retry(tmp_path, monkeypatch):
    from app.api.comparisons_multi import router
    from app.models.research_batch import ResearchBatchCreateRequest
    from app.services.analysis.comparison_multi_service import MultiWindowComparisonService
    from app.services.analysis.connectivity_service import ConnectivityService
    from app.services.analysis.research_batch_service import ResearchBatchService
    from app.services.analysis.specparam_service import SpecparamService

    app, rs, prep, sl = _build_test_app(tmp_path)
    rec = _import_sample_recording(tmp_path, rs, with_montages=True)
    from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinator
    gate = ScientificComputeCoordinator(wait_poll_s=0.005)
    comparison = ComparisonService(rs, prep, SpecparamService(rs, prep), ConnectivityService(rs, prep), sl,
                                   compute_coordinator=gate)
    app.state.multi_comparison_service = MultiWindowComparisonService(comparison, rs, database_path=tmp_path/"multi.db")
    app.include_router(router)
    client = TestClient(app)
    url = "/api/analysis/comparisons/multi-window/"
    side = dict(recording_id=rec.id, start_s=0, end_s=10, montage_id="m-ref", selected_reference="REF",
                channel_names=["O1-REF", "O2-REF"], band="custom", custom_low_hz=20, custom_high_hz=25)
    req = dict(condition_a_windows=[dict(side, window_key="a")],
               condition_b_windows=[dict(side, window_key="b", channel_names=["O1-REF"])],
               allow_common_channel_subset=True, metrics=["psd", "rbp"])
    assert client.post(url+"compute", json=req).status_code == 422
    for invalid_side in ("condition_a_windows", "condition_b_windows"):
        invalid = dict(req, **{invalid_side: [dict(req[invalid_side][0], end_s=9999)]})
        preview = client.post(url+"preview", json=invalid)
        assert preview.status_code == 200, preview.text
        body = preview.json()
        assert all(m["status"] == "blocked" for m in body["summaries"])
        assert sum(w["status"] == "excluded" for w in body["windows"]) == 1
        result = client.post(url+"compute", json=dict(invalid, preview_digest=body["preview_digest"]))
        assert result.status_code == 200, result.text
        assert all(m["status"] == "blocked" for m in result.json()["summaries"])
    digest = client.post(url+"preview", json=req).json()["preview_digest"]
    actual = client.post(url+"compute", json=dict(req, preview_digest=digest)).json()
    assert all(s["delta_mean"] == 0 for s in actual["summaries"]), actual
    assert actual["windows"][0]["evidence"]["channels"] == ["O1-REF"]
    assert actual["windows"][0]["evidence"]["psd"]["band_hz"] == [20, 25]
    req["condition_b_windows"][0]["end_s"] = 9
    assert client.post(url+"compute", json=dict(req, preview_digest=digest)).status_code == 409
    assert all(s["status"] == "blocked" for s in client.post(url+"preview", json=req).json()["summaries"])

    service = ResearchBatchService(rs, prep, None, database_path=tmp_path/"batch.db", artifact_dir=tmp_path/"results",
                                   compute_coordinator=gate)
    import hashlib
    import re
    import pytest
    item = dict(recording_id=rec.id, montage_id="m-ref", window_start_s=1, window_end_s=11,
                condition_label="PRIVATE_NAME", window_key="=PRIVATE_WINDOW")
    request = ResearchBatchCreateRequest(recipe=dict(metrics=["psd"]), items=[item, item])
    from concurrent.futures import ThreadPoolExecutor
    import time
    acquired = gate.snapshot()["metrics"]["acquired"]["batch"]
    assert acquired > 0
    pending = service.create_and_run(request.model_copy(update={"execute_immediately": False}))
    with ThreadPoolExecutor(1) as pool, gate.acquire("interactive"):
        future = pool.submit(service.retry_failed, pending.batch_id)
        deadline = time.monotonic() + 3
        while not gate.snapshot()["waiting"]["batch"] and time.monotonic() < deadline:
            time.sleep(0.005)
        assert gate.snapshot()["waiting"]["batch"] == 1
        service.cancel_batch(pending.batch_id)
        assert future.result(timeout=2).status_counts["cancelled"] == 1
    assert gate.snapshot()["metrics"]["acquired"]["batch"] == acquired
    assert not list((tmp_path/"results").glob(pending.batch_id+"*"))
    original = service._run_metric
    def fail(*args):
        raise OSError("transient")
    monkeypatch.setattr(service, "_run_metric", fail)
    first = service.create_and_run(request)
    assert first.deduplicated_count == 1 and first.status_counts["failed"] == 1
    monkeypatch.setattr(service, "_run_metric", original)
    retried = service.retry_failed(first.batch_id)
    assert retried.status_counts["succeeded"] == 1, retried.items
    ref = json.loads(retried.sidecar_json)["asset_back_references"]["row_1"]
    from app.core.provenance import implementation_version
    assert ref["implementation_version"] == implementation_version()
    with monkeypatch.context() as changed:
        changed.setenv("BRAIN_PLATFORM_BUILD_VERSION", "future-reader")
        saved = json.loads(service.get_summary(first.batch_id).sidecar_json)
        assert saved["asset_back_references"]["row_1"]["implementation_version"] == ref["implementation_version"]
    assert (ref["start_s"], ref["end_s"], ref["input_digest"]) == (1, 11, first.items[0].input_digest)

    for summary in (first, retried):
        for content in (summary.long_csv, summary.wide_csv, summary.sidecar_json,
                        summary.report_markdown, summary.report_html):
            assert "PRIVATE_" not in content
    assert "<svg" not in first.report_html
    assert list(csv.DictReader(io.StringIO(first.long_csv)))[0]["value"] == ""
    info = json.loads(retried.sidecar_json)
    svg = re.search(r"<svg.*?</svg>", retried.report_html, re.S).group()
    figure = info["figure_back_references"]["figure_1"]
    assert figure["row_ids"] == ["row_1"]
    row, = csv.DictReader(io.StringIO(retried.long_csv))
    assert float(row["value"]) == ref["value"]
    assert row["output_sha256"] == ref["output_sha256"] == retried.items[0].output_sha256
    assert hashlib.sha256(svg.encode()).hexdigest() == figure["svg_sha256"]
    assert info["wide_column_dictionary"]["psd__alpha__all_channels"] == "uV^2/Hz"
    assert service.get_summary(first.batch_id).export_sha256 == retried.export_sha256
    with service._connect() as conn:
        conn.execute("UPDATE research_batch_items SET payload_json='[]' WHERE batch_id=?", (first.batch_id,))
    with pytest.raises(ValueError, match="摘要不一致"):
        service.get_summary(first.batch_id)

    def cancel(recipe, state, *args):
        service.cancel_batch(state.batch_id)
        return []
    monkeypatch.setattr(service, "_run_metric", cancel)
    stopped = service.create_and_run(request)
    assert stopped.status_counts["cancelled"] == 1
    assert not list((tmp_path/"results").glob(stopped.batch_id+"*"))


def test_cross_entry_snapshot_parity_and_stale_isolation(tmp_path: Path):
    """Same recording/window/montage yields identical coordinates, order, reference, and PSD values."""
    from app.services.analysis.comparison_errors import ComparisonDomainError
    import pytest
    from app.models.comparison import ComparisonSideRequest
    from app.models.comparison_multi import MultiWindowComparisonPreviewRequest, MultiWindowSideItem
    from app.models.research_batch import ResearchBatchItemInput, ResearchRecipeSpec
    from app.services.analysis.comparison_inputs import welch
    from app.services.analysis.comparison_multi_service import MultiWindowComparisonService
    from app.services.analysis.connectivity_service import ConnectivityService
    from app.services.analysis.research_batch_inputs import freeze_input, spectral_rows
    from app.services.analysis.specparam_service import SpecparamService

    _, rs, prep, sl = _build_test_app(tmp_path)
    rec = _import_sample_recording(tmp_path, rs, with_montages=True)
    cmp_svc = ComparisonService(rs, prep, SpecparamService(rs, prep), ConnectivityService(rs, prep), sl)
    multi_svc = MultiWindowComparisonService(cmp_svc, rs, database_path=tmp_path / "multi_parity.db")

    chs = ["O1-REF", "O2-REF"]
    side_req = ComparisonSideRequest(
        recording_id=rec.id, condition_label="A", start_s=1.0, end_s=11.0,
        montage_id="m-ref", selected_reference="REF", channel_names=chs,
        low_hz=1.0, high_hz=50.0, notch_hz=50.0,
    )
    # 1. Direct single-entry welch
    f_direct, psd_direct, names_direct, ev_direct = welch(rs, prep, side_req)

    # 2. A/B ComparisonService preview + compute
    ab_pre = cmp_svc.preview(ComparisonPreviewRequest(side_a=side_req, side_b=side_req, metrics=["psd"]))
    ab_cmp = cmp_svc.compute(ComparisonComputeRequest(
        side_a=side_req, side_b=side_req, metrics=["psd"], preview_digest=ab_pre.preview_digest,
    ))
    ev_ab = ab_cmp.metrics[0].summary["a"]
    assert ab_pre.side_a_summary.input_evidence["sample_range"] == {
        "start_sample": ev_direct["start_sample"], "end_sample": ev_direct["end_sample"], "half_open": True,
    }
    assert (ev_ab["start_sample"], ev_ab["end_sample"], ev_ab["channels"]) == (
        ev_direct["start_sample"], ev_direct["end_sample"], names_direct,
    )
    assert all(row["delta"] == 0 for row in ab_cmp.metrics[0].rows)

    # 3. ResearchBatch freeze_input + spectral_rows
    recipe = ResearchRecipeSpec(metrics=["psd"], selected_reference="REF", band="alpha", low_hz=1.0, high_hz=50.0, notch_hz=50.0)
    entry = ResearchBatchItemInput(recording_id=rec.id, montage_id="m-ref", window_start_s=1.0, window_end_s=11.0)
    digest_1, frozen_side, target = freeze_input(rs, recipe, entry, "psd")
    # Changing window by 0.1 s changes input_digest
    digest_2, _, _ = freeze_input(rs, recipe, entry.model_copy(update={"window_end_s": 11.1}), "psd")
    assert digest_1 != digest_2
    state = SimpleNamespace(
        metric="psd", subject_key="s", session_key="sess", condition_label="c",
        window_key="w", anonymous_recording_key="rec", input_digest=digest_1,
    )
    rows = spectral_rows(rs, prep, state, entry, frozen_side.model_copy(update={"channel_names": chs}), target, lambda: None)
    ev_batch = rows[0]["evidence"]
    assert (ev_batch["start_sample"], ev_batch["end_sample"], ev_batch["channels"]) == (
        ev_direct["start_sample"], ev_direct["end_sample"], names_direct,
    )
    assert ev_batch["mask_sha256"] == ev_direct["mask_sha256"]
    assert f_direct.size >= 2 and psd_direct.shape[1] == len(names_direct)

    # 4. MultiWindowComparisonService stale digest rejection
    m_item = MultiWindowSideItem(
        window_key="w1", recording_id=rec.id, start_s=1.0, end_s=11.0,
        montage_id="m-ref", selected_reference="REF", channel_names=chs,
        low_hz=1.0, high_hz=50.0, notch_hz=50.0,
    )
    m_pre = multi_svc.preview(MultiWindowComparisonPreviewRequest(
        condition_a_windows=[m_item], condition_b_windows=[m_item.model_copy(update={"window_key": "w2"})],
        metrics=["psd"],
    ))
    changed_item = m_item.model_copy(update={"window_key": "w2", "end_s": 10.5})
    from app.models.comparison_multi import MultiWindowComparisonComputeRequest
    with pytest.raises(ComparisonDomainError) as exc_stale:
        multi_svc.compute(MultiWindowComparisonComputeRequest(
            condition_a_windows=[m_item], condition_b_windows=[changed_item],
            metrics=["psd"], preview_digest=m_pre.preview_digest,
        ))
    assert exc_stale.value.status_code == 409

    # 5. Error isolation: ineligible source_localization does not contaminate valid psd
    iso_pre = cmp_svc.preview(ComparisonPreviewRequest(
        side_a=side_req, side_b=side_req, metrics=["psd", "source_localization"],
    ))
    iso = cmp_svc.compute(ComparisonComputeRequest(
        side_a=side_req, side_b=side_req, metrics=["psd", "source_localization"],
        preview_digest=iso_pre.preview_digest,
    ))
    by_metric = {m.metric: m for m in iso.metrics}
    assert by_metric["psd"].status == "comparable"
    assert by_metric["source_localization"].status == "blocked"
