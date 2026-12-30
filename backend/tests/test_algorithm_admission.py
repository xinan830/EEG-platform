"""Cross-check production registrations, window declarations and allowed module edges."""
from pathlib import Path

import pytest

from app.algorithm_runtime.windows import build_dynamic_analysis_frames, latest_dynamic_analysis_frame_at_or_before
from app.algorithms.builtin_modules import build_builtin_modules
from architecture_imports import imports

ROOT = Path(__file__).resolve().parents[1]
MODULES = build_builtin_modules()
RESEARCH = {
    "connectivity", "dynamic_connectivity", "envelope_cap", "gaussian_hmm", "microstates",
    "specparam", "entropy", "pac", "source_localization", "sleep_staging", "sleep_microstructure",
    "spikenet2_ied", "signal_quality", "comparison", "multi_comparison", "research_batch",
    "mri_registration", "topomap", "topomap_3d", "result_scalars", "custom_frequency_inspection",
}


def test_registered_production_paths():
    from app.main import app
    from app.algorithm_runtime.on_demand_registry import DynamicWindowCapabilityRegistry

    ids = {m.manifest.algorithm_id for m in MODULES}
    dynamic = DynamicWindowCapabilityRegistry.from_algorithm_registry(app.state.algorithm_runtime_registry)
    assert {(m.manifest.algorithm_id, m.manifest.scientific_version) for m in dynamic.list()} == {
        (m.manifest.algorithm_id, m.manifest.scientific_version) for m in MODULES if "dynamic" in m.manifest.supported_modes
    }
    live = app.state.live_analysis_coordinator._registry._algorithms
    assert set(live) == (ids - {"band_ratio", "peak_frequency"}) | {"rbp-topomap", "psd-topomap"}
    for name, algorithm in live.items():
        method = "calculate_from_source" if getattr(algorithm, "requires_serial_frames", False) else "calculate"
        assert callable(algorithm.configure) and callable(getattr(algorithm, method, None)), name
    registered = {key.removesuffix("_service") for key, value in app.state._state.items()
                  if key.endswith("_service") and type(value).__module__.startswith("app.services.analysis.")}
    assert RESEARCH <= registered
    assert not registered - RESEARCH - {
        "run", "result", "batch_run", "dynamic_window", "cache_maintenance", "spectral_analysis",
        "independent_spectral_reference",
    }


@pytest.mark.parametrize("module", MODULES, ids=lambda m: m.manifest.algorithm_id)
def test_declared_window_excludes_future_sample(module):
    manifest = module.manifest
    policy = manifest.dynamic_policy
    assert manifest.signal_requirements and policy and manifest.output_contract
    first = policy.minimum_window_s if policy.allow_warmup else policy.default_window_s
    end = 2 * policy.default_window_s

    def at(cursor):
        return latest_dynamic_analysis_frame_at_or_before(
            0, end, duration_s=end, cursor_s=cursor, window_s=policy.default_window_s,
            step_s=policy.refresh_step_s, minimum_window_s=policy.minimum_window_s,
            allow_warmup=policy.allow_warmup)

    assert at(first - 1 / 250) is None
    assert at(first).window_end_s == first
    assert at(end).window_end_s <= end
    short = first - 1 / 250
    settings = dict(duration_s=short, window_s=policy.default_window_s, step_s=policy.refresh_step_s,
                    minimum_window_s=policy.minimum_window_s, allow_warmup=policy.allow_warmup)
    assert build_dynamic_analysis_frames(0, short, **settings) == []
    assert latest_dynamic_analysis_frame_at_or_before(0, short, cursor_s=short, **settings) is None


def forbidden(owner, target):
    parts = target.split(".")
    if len(parts) < 3 or parts[:2] != ["app", "algorithms"] or parts[2] == owner:
        return False
    if parts[2] in {"capabilities", "spectral_snapshot"}:
        return False
    if owner in {"brainbeat", "theta_beta"} and target == "app.algorithms.iapf.official":
        return False
    if owner == "individualized" and target == "app.algorithms.iapf":
        return False
    return not (owner in {"brainbeat", "meditation_feedback", "fatigue_index"}
                and target in {"app.algorithms.individualized.runner", "app.algorithms.individualized.manifest"})


def test_algorithm_dependencies_are_declared():
    assert forbidden("psd", "app.algorithms.rbp.runner")
    assert not forbidden("psd", "app.scientific.primitives")
    violations = []
    for path in (ROOT / "app/algorithms").rglob("*/*.py"):
        package = path.parent.relative_to(ROOT).parts
        for edge in imports(path.read_text(encoding="utf-8"), package, root=ROOT, filename=str(path)):
            if forbidden(package[2], edge.target):
                violations.append((path.name, edge.line, edge.target))
    assert not violations
