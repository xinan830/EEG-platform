"""Persisted current official Definition metadata is immutable and idempotent."""

from app.services.analysis.official_algorithm_catalog import (
    OFFICIAL_ALGORITHM_MANIFESTS,
    ensure_official_definitions,
    official_definition,
    official_definition_draft,
)
from app.services.workspace.definitions import DefinitionService


def test_official_definition_metadata_retains_distinct_faa_brainbeat_and_iapf_semantics():
    assert official_definition("faa")["paired_quality"] is True
    assert official_definition("brainbeat")["independent_windows"] is True
    assert official_definition("brainbeat")["cross_window_ema"] is False
    assert official_definition("brainbeat")["power_type"] == "absolute"
    assert official_definition("brainbeat_individualized")["canonical_grid"] == "4s/1s"
    assert official_definition("brainbeat_individualized")["state_schema"] == "individualized-state-v1"
    assert official_definition("iapf")["sources"] == ["peak", "cog"]


def test_official_definitions_are_immutable_published_records(tmp_path):
    service = DefinitionService(tmp_path / "official-definitions.sqlite3")
    first = ensure_official_definitions(service)
    second = ensure_official_definitions(service)
    assert first == second
    assert len(service.list()) == len(OFFICIAL_ALGORITHM_MANIFESTS)
    assert official_definition_draft("rbp").graph["outputs"] == [
        "delta_rbp", "theta_rbp", "alpha_rbp", "beta_rbp", "gamma_rbp",
    ]
    assert all(official_definition_draft("rbp").outputs[f"{band}_absolute_power"] == {
        "type": "BandPower", "unit": "uV^2",
    } for band in ("delta", "theta", "alpha", "beta", "gamma"))
    assert official_definition_draft("iapf").quality_rules["execution_kind"] == "official_composite_run_adapter"
