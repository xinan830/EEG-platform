"""Strict current live contracts: forged identities, stale generations and invalid values fail closed."""
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.services.live_analysis.live_cortical_hai_algorithm import LiveCorticalHaiAlgorithm, LiveCorticalHaiResult
from app.services.live_analysis.live_faa_algorithm import LiveFaaAlgorithm, LiveFaaResult
from app.services.live_analysis.live_recording_access import LiveRecordingAccessSession, LiveSourceIdentity
from test_live_scalar_algorithms import _synthetic_eeg


@pytest.fixture(params=["faa", "cortical_hai"])
def live_result(request):
    names = ("F3", "F4") if request.param == "faa" else ("Fz", "Pz", "Oz")
    seconds = 20 if request.param == "faa" else 30
    values = _synthetic_eeg(seconds, 200, names)
    source = LiveRecordingAccessSession(LiveSourceIdentity("contracts", "s", "r"), 200, names, ("V",) * len(names), len(values))
    source.append(0, values, len(values))
    algorithm = LiveFaaAlgorithm() if request.param == "faa" else LiveCorticalHaiAlgorithm()
    config, plan = algorithm.configure(source, {})
    config._generation = 3
    return algorithm.calculate("contracts", source.read_samples(0, len(values), plan.channels), config, 0)


@pytest.mark.parametrize("field,value", [("generation", -1), ("end_sample", 0), ("time_s", 999.),
    ("scientific_identity", "retired"), ("implementation_identity", "retired"), ("channels", ["Fz", "Fz"]),
    ("end_s", float("nan")), ("quality", "unknown")])
def test_wire_contract_rejects_invalid_fields(live_result, field, value):
    payload = live_result.model_dump(mode="json")
    payload[field] = value
    with pytest.raises(ValidationError):
        type(live_result).model_validate(payload)


def test_wire_roundtrip_preserves_null_and_generation(live_result):
    restored = type(live_result).model_validate_json(live_result.model_dump_json())
    assert restored == live_result and restored.generation == 3


@pytest.mark.parametrize("algorithm_id", ["faa", "cortical_hai", "fatigue_index"])
@pytest.mark.parametrize("reference", ["CPz", None])
def test_live_reference_evidence_uses_montage_metadata_not_session_id(algorithm_id, reference):
    import json
    from app.services.live_analysis.live_individualized_algorithms import LiveIndividualizedAlgorithm
    from app.services.live_analysis.live_iapf_lock import LiveIapfLockOwner
    from app.services.live_analysis.live_scientific_preprocessing import LiveScientificPreprocessingService
    names = ("F3", "F4") if algorithm_id == "faa" else ("Fz", "Pz", "Oz")
    source = LiveRecordingAccessSession(LiveSourceIdentity("session-not-an-electrode", "s", "r"),
        200, names, ("V",) * len(names), 8000)
    source.set_montage({"ChannelConfigurationSnapshot": {"HardwareReferenceElectrodeLocation": reference}, "DerivedChannels": [
        {"Name": f"{name}-REF", "PositiveLabel": name, "NegativeKind": 0,
         "NegativeLabels": [], "DisplayOrder": index} for index, name in enumerate(names)
    ]}, 1, 0)
    seconds = 30 if algorithm_id == "cortical_hai" else 20 if algorithm_id == "faa" else 4
    values = _synthetic_eeg(seconds, 200, names)
    source.append(0, values, len(values))
    preprocessor = LiveScientificPreprocessingService()
    algorithm = (LiveFaaAlgorithm(preprocessor) if algorithm_id == "faa" else
                 LiveCorticalHaiAlgorithm(preprocessor) if algorithm_id == "cortical_hai" else
                 LiveIndividualizedAlgorithm(algorithm_id, preprocessor, LiveIapfLockOwner(preprocessor)))
    config, plan = algorithm.configure(source, {})
    block = source.read_samples(0, len(values), plan.channels)
    result = (algorithm.calculate_from_source(source, block, config, 0) if algorithm_id == "fatigue_index"
              else algorithm.calculate(source.identity.acquisition_session_id, block, config, 0))
    roles = result.provenance["scientific_pipeline"]["electrode_roles"]
    assert json.loads(roles["reference_identity"]) == ["originalhardwarereference", reference]
    assert "session-not-an-electrode" not in roles["reference_identity"]
