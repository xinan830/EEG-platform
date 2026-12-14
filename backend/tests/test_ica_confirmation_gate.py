"""ICA application requires an acknowledged decision, including on prepared-cache hits."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from app.scientific.artifact_removal import apply_offline_artifact_removal
from app.scientific.contracts.artifact_removal import ArtifactRemovalSpec, IcaReviewError
from app.scientific.contracts.preprocessing import OfflinePreprocessingSpec, ScientificFilterSpec
from app.services.preprocessing.continuous_preprocessing import ContinuousPreprocessingService
from app.services.preprocessing.ica_review_cache import IcaReviewCache
from test_iclabel_review_loop import _fake_model

FP = "a1b2c3d4e5f60718293a4b5c"


def _cache(tmp_path):
    cache = IcaReviewCache(storage_dir=tmp_path)
    model = _fake_model()
    cache.put(FP, model, recording_id="rec-1", token=cache.publication_token("rec-1"))
    return cache, model


def test_missing_selection_never_fits_or_applies_recommendations(monkeypatch):
    fit = Mock(side_effect=AssertionError("application must not fit without confirmation"))
    monkeypatch.setattr("app.scientific.artifact_removal.fit_ica_model", fit)
    with pytest.raises(IcaReviewError) as error:
        apply_offline_artifact_removal(np.ones((500, 4)), 100, ("F3", "F4", "O1", "O2"),
            ArtifactRemovalSpec(method="ica_infomax"))
    assert error.value.code == "ICA_REVIEW_REQUIRED"
    fit.assert_not_called()


def test_only_saved_selection_of_current_recording_model_is_executable(tmp_path):
    cache, model = _cache(tmp_path)
    spec = ArtifactRemovalSpec(method="ica_infomax", ica_fit_fingerprint=FP, ica_exclude_components=())
    with pytest.raises(IcaReviewError) as error:
        cache.require_reviewed_model("rec-1", spec)
    assert error.value.code == "ICA_REVIEW_REQUIRED"
    cache.save_review_decision("rec-1", FP, [])
    assert cache.require_reviewed_model("rec-1", spec) is model
    for changed in (replace(spec, ica_exclude_components=None), replace(spec, ica_fit_fingerprint=None)):
        with pytest.raises(IcaReviewError) as error:
            cache.require_reviewed_model("rec-1", changed)
        assert error.value.code == "ICA_REVIEW_REQUIRED"
    with pytest.raises(IcaReviewError) as error:
        cache.require_reviewed_model("rec-1", replace(spec, ica_exclude_components=(0,)))
    assert error.value.code == "ICA_REVIEW_DECISION_MISMATCH"
    with pytest.raises(IcaReviewError) as error:
        cache.require_reviewed_model("another-recording", spec)
    assert error.value.code == "ICA_REVIEW_MODEL_EXPIRED"
    cache.save_review_decision("rec-1", FP, [2])
    assert cache.require_reviewed_model("rec-1", replace(spec, ica_exclude_components=(2,))) is model
    cache.invalidate_recording("rec-1")
    with pytest.raises(IcaReviewError) as error:
        cache.require_reviewed_model("rec-1", spec)
    assert error.value.code == "ICA_REVIEW_MODEL_EXPIRED"


def test_disk_failure_does_not_publish_unsaved_decision_in_memory(tmp_path, monkeypatch):
    cache, _ = _cache(tmp_path)
    original = cache.save_review_decision("rec-1", FP, [])
    with monkeypatch.context() as patch:
        patch.setattr("app.services.preprocessing.ica_review_cache.write_decision_file",
            Mock(side_effect=OSError("disk full")))
        with pytest.raises(OSError, match="disk full"):
            cache.save_review_decision("rec-1", FP, [2])
    assert cache.get_review_decision("rec-1", FP) == original
    assert IcaReviewCache(storage_dir=tmp_path).get_review_decision("rec-1", FP) == original


def test_expired_model_blocks_preparation_before_cached_source_can_be_used(tmp_path):
    cache, _ = _cache(tmp_path)
    cache.save_review_decision("rec-1", FP, [0])
    cache._entries.clear()  # Decision persists, but no restorable model remains.
    lookup = Mock(side_effect=AssertionError("must gate before cache lookup"))
    service = ContinuousPreprocessingService(SimpleNamespace(ica_review_cache=cache),
        SimpleNamespace(lookup=lookup))
    spec = OfflinePreprocessingSpec(filter_spec=ScientificFilterSpec(1, 50, 50),
        artifact_removal=ArtifactRemovalSpec(method="ica_infomax", ica_fit_fingerprint=FP,
            ica_exclude_components=(0,)))
    with pytest.raises(IcaReviewError) as error:
        service.load(SimpleNamespace(id="rec-1"), spec)
    assert error.value.code == "ICA_REVIEW_MODEL_EXPIRED"
    lookup.assert_not_called()
