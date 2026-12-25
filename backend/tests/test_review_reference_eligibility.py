"""Regression cases from real REF, M1 and Cz montage replay."""
from types import SimpleNamespace

import pytest

from app.algorithms.brainbeat.config import BrainbeatConfig
from app.algorithms.brainbeat.runner import BrainbeatAlgorithm
from app.scientific.electrodes.analysis_roles import resolve_electrode_roles
from app.scientific.electrodes.common_reference import common_channel_sites, common_spatial_sites
from app.scientific.electrodes.roles import formula_role_matcher, formula_reference_matcher, resolve_posterior_roi
from app.scientific.primitives import STANDARD_19_EEG_CHANNELS, SourceLocalizationUnavailableError
from app.services.analysis.cortical_inputs import select_cortical_channels
from app.services.analysis.montage_formula_validation import resolve_ordered_template_channels


def rows(ref, sites):
    return [dict(name=f"{site}-{ref}", positive=site, negative_kind="channel",
                 negative_labels=[ref], negative_weights=[1.0]) for site in sites]


@pytest.mark.parametrize("invalid", [
    [], rows("M1", ["Fz"]), rows("M1", ["Fz", "FZ"]), rows("M1", ["Fz", "M1"]),
    rows("M1", ["Fz"]) + rows("Cz", ["Pz"]),
    rows("M1", ["Fz"]) + [dict(rows("M1", ["Pz"])[0], name="Pz-Cz")],
    rows("M1", ["Fz"]) + [dict(rows("M1", ["Pz"])[0], negative_weights=[0.5])],
    rows("M1", ["Fz", "Pz"]) + [dict(name="O1", positive="O1", negative_kind="mean")],
])
def test_never_infer_a_common_reference_from_selected_pair(invalid):
    assert not common_channel_sites(invalid)
    assert not formula_role_matcher(invalid)("Fz-M1", "Fz")
    config = BrainbeatConfig(channel="Fz-M1", secondary_channel="Pz-M1", mode="static", start_s=0, end_s=30)
    recording = SimpleNamespace(channels=["Fz-M1", "Pz-M1"], common_channel_sites=lambda: common_channel_sites(invalid))
    with pytest.raises(ValueError, match="快照"):
        BrainbeatAlgorithm().resolve_inputs(recording, config)


@pytest.mark.parametrize("ref", ["Cz", "M1"])
def test_verified_positive_sites_preserve_columns_and_virtual_oz(ref):
    formulas = rows(ref, ["O2", "M2", "Pz", "Fz", "O1"])
    names = [f["name"] for f in formulas]
    selected = select_cortical_channels(names, {n.casefold() for n in names}, {"formulas": formulas}, [],
                                        require_single=True, check_cancelled=lambda: None)
    assert selected.indices == [0, 2, 3, 4]
    assert list(selected.labels.values()) == ["O2", "Pz", "Fz", "O1"]
    assert selected.excluded == [names[1]]
    roi = resolve_posterior_roi(names, role_matcher=formula_role_matcher(formulas),
                                reference_matcher=formula_reference_matcher(formulas))
    assert roi.source_channels == (names[2], names[4], names[0])
    plan = resolve_electrode_roles(names, ["Fz", "Pz", "Oz"], formulas=formulas)
    assert plan.source_channels == (names[3], *roi.source_channels)


def test_virtual_oz_requires_identical_reference_even_without_pz():
    formulas = [dict(name=f"{p}-AVG", positive=p, negative_kind="mean", negative_labels=["M1", ref])
                for p, ref in [("O1", "M2"), ("O2", "Cz")]]
    with pytest.raises(ValueError):
        resolve_posterior_roi(["O1-AVG", "O2-AVG"], role_matcher=formula_role_matcher(formulas),
                              reference_matcher=formula_reference_matcher(formulas))


@pytest.mark.parametrize("ref", ["Cz", "M1"])
def test_template_requires_all_actual_sites_and_preserves_original_labels(ref, monkeypatch):
    from app.services.analysis import montage_formula_validation as validation
    sites = [ch for ch in reversed(STANDARD_19_EEG_CHANNELS) if ch != ref]
    formulas = rows(ref, sites + ["M2"])
    names = [f["name"] for f in formulas]
    monkeypatch.setattr(validation, "scientific_channel_names", lambda *_: names)
    recordings = SimpleNamespace(analysis_signal_provenance=lambda _: {"formulas": formulas})
    args = (recordings, object(), names, names, f"REF({ref})")
    if ref == "Cz":
        with pytest.raises(SourceLocalizationUnavailableError, match="缺少 Cz"):
            resolve_ordered_template_channels(*args)
    else:
        indices, kept, mapping, excluded, _, verified, _ = resolve_ordered_template_channels(*args)
        assert indices == list(range(19)) and kept == names[:-1]
        assert [mapping[n] for n in kept] == sites
        assert excluded == ["M2-M1"] and verified == "REF(M1)"


def test_spatial_groups_check_reference_pool_weights_and_all_positives():
    formulas = [dict(name=f"{p}-AVG", positive=p, negative_kind="mean", negative_labels=pool)
                for p, pool in [("F3", ["M1", "M2"]), ("F4", ["M2", "M1"])]]
    assert common_spatial_sites(formulas) == {"f3-avg": "F3", "f4-avg": "F4"}
    for bad in (dict(negative_labels=["A1", "A2"]), dict(negative_weights=[.2, .8]),
                dict(negative_labels=["M1", "m1"]), dict(name="F3-AVG", positive="F3"),
                dict(name="P4-AVG"), dict(name="F4-REF", negative_kind="originalhardwarereference", negative_labels=[])):
        assert not common_spatial_sites([formulas[0], {**formulas[1], **bad}])


def test_topomap_binds_values_in_result_order_but_checks_full_snapshot():
    from app.services.analysis.results.topomap import TopomapService
    from app.services.analysis.results.topomap_context import topomap_sites

    formulas = rows("Cz", ["F3", "F4", "O1", "O2", "M1"])
    names = ["O2-Cz", "F3-Cz", "M1-Cz", "F4-Cz"]
    positions = {site: dict(status="available", x=i / 10, y=.2) for i, site in enumerate(["f3", "F4", "O2", "M1"])}
    quality = {"F4-Cz": {"status": "unavailable", "reasons": ["gap"]}}
    service = TopomapService(None, None)
    points, usable = service._build_points(names, [1., 2., 3., 4.], topomap_sites(formulas), positions, quality)
    assert [p.channel for p in points] == names
    assert [p.electrode_label for p in points] == ["O2", "F3", "M1", "F4"]
    assert usable == [("O2-Cz", .2, .2, 1.), ("F3-Cz", 0., .2, 2.)]
    assert [p.reason for p in points[2:]] == ["non_cortical_electrode", "gap"]
    # The omitted O1 row must still prevent an unsafe spatial projection.
    formulas[2] = rows("M2", ["O1"])[0]
    _, usable = service._build_points(names, [1., 2., 3., 4.], topomap_sites(formulas), positions)
    assert not usable


def test_microstate_pair_does_not_enable_network_or_topomap_pair_projection():
    from app.services.analysis.microstates_reference import microstate_sites
    from app.scientific.primitives import MicrostatesUnavailableError
    formulas = [dict(name=f"{p}-PAIR", positive=p, negative_kind="specifiedpair",
                     negative_labels=["M1", "M2"]) for p in ("F3", "F4")]
    outputs = [f["name"] for f in formulas]
    assert microstate_sites({"formulas": formulas}, outputs) == {"f3-pair": "F3", "f4-pair": "F4"}
    assert not common_spatial_sites(formulas)
    for bad in [formulas[:1], [formulas[0], dict(formulas[1], negative_weights=[.6, .4])]]:
        with pytest.raises(MicrostatesUnavailableError, match="共同参考"):
            microstate_sites({"formulas": bad}, outputs)


def test_template_rejects_mixed_reference_outside_requested_subset(monkeypatch):
    from app.services.analysis import montage_formula_validation as validation
    names = list(STANDARD_19_EEG_CHANNELS)
    outputs = names + ["M1-AVG"]
    formulas = [dict(name=p, positive=p, negative_kind="originalhardwarereference") for p in names]
    formulas.append(dict(name="M1-AVG", positive="M1", negative_kind="mean", negative_labels=names))
    recordings = SimpleNamespace(analysis_signal_provenance=lambda _: {"formulas": formulas})
    monkeypatch.setattr(validation, "scientific_channel_names", lambda *_: names)
    with pytest.raises(SourceLocalizationUnavailableError) as error:
        resolve_ordered_template_channels(recordings, SimpleNamespace(channels=outputs), names, names, "REF")
    assert error.value.code == "SOURCE_LOCALIZATION_REFERENCE_INVALID"
