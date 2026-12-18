from pathlib import Path

import mne
import numpy as np
import pytest

from app.scientific.primitives import source_lobe_rms
from app.scientific.primitives.source_model_approval import APPROVED_DISPLAY_SURFACE_SHA256


def test_dk_lobes_signed_li_and_zero():
    path = Path(__file__).resolve().parents[1] / "app/assets/source_model/fsaverage-src.fif"
    src = mne.read_source_spaces(path, verbose=False)
    digest = APPROVED_DISPLAY_SURFACE_SHA256
    rms = np.repeat([1., 3.], 10242)
    rows = source_lobe_rms(src, rms, digest)
    assert [r[0] for r in rows] == ["frontal", "parietal", "temporal", "occipital"]
    for _, left, right, li in rows:
        assert (left, right, li) == pytest.approx((1, 3, -50))
    assert all(r[-1] is None for r in source_lobe_rms(src, rms * 0, digest))
    with pytest.raises(ValueError, match="atlas"):
        source_lobe_rms(src, rms, "mismatch")
