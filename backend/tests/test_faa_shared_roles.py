"""Official FAA shares formula validation and continuous preprocessing, never a second filter."""
import numpy as np
import pytest

from app.algorithms.faa.config import FaaConfig
from app.algorithms.faa.runner import FaaAlgorithm
from app.algorithms.faa.signal_source import load_faa_source
from test_faa_on_demand_capability import _context


def test_official_discard_uses_prepared_samples_and_actual_rounded_bounds():
    t = np.arange(40 * 250) / 250
    pair = np.column_stack((np.sin(2 * np.pi * 10 * t), 2 * np.sin(2 * np.pi * 10 * t))) * 12e-6
    context = _context(pair, 250)
    module = FaaAlgorithm()
    config = FaaConfig(channel="f3", f4_channel="f4", mode="static", start_s=.001, end_s=35.001, discard_s=12, notch_hz=None)
    try:
        inputs = module.resolve_inputs(context, config)
        prepared = load_faa_source(inputs, config.model_copy(update={"discard_s": 0}), config.start_s, config.end_s)
        discarded = load_faa_source(inputs, config, config.start_s, config.end_s)
        np.testing.assert_array_equal(discarded.values_v, prepared.values_v[3000:])
        result = module.execute_static(inputs, config)
        assert result.actual_range == {"start_s": 12., "end_s": 35.}
        assert result.value == pytest.approx(np.log(4), abs=1e-10)
        evidence = result.evidence["extensions"]["faa_evidence"]
        assert evidence["analyzed_s"] == 23
        assert evidence["scientific_pipeline"]["shared_preprocessing"]["applied_once"] is True
        with pytest.raises(ValueError, match="F3/F4|duplicate"):
            module.execute_static(inputs, config.model_copy(update={"f4_channel": "F3"}))
    finally:
        context.close()


def test_same_names_cannot_hide_bipolar_or_mixed_reference_formulas():
    from app.scientific.electrodes.analysis_roles import resolve_electrode_roles
    common = [{"name": role + "-AVG", "positive": role, "negative_kind": "mean", "negative_labels": ["M1", "M2"]}
              for role in ("F3", "F4")]
    assert resolve_electrode_roles(["F4-AVG", "F3-AVG"], ("F3", "F4"), formulas=common).channels == ("F3-AVG", "F4-AVG")
    for change in ({"negative_kind": "channel", "negative_labels": ["F4"]}, {"negative_labels": ["A1", "A2"]}):
        with pytest.raises(ValueError, match="ELECTRODE_ROLES_UNAVAILABLE"):
            resolve_electrode_roles(["F3-AVG", "F4-AVG"], ("F3", "F4"), formulas=[{**common[0], **change}, common[1]])
