"""Unified architecture governance gate for backend, desktop, and OpenSpec checks."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYTHON = sys.executable


def _run(label: str, command: list[str]) -> None:
    print(f"[governance] {label}: {' '.join(command)}", flush=True)
    result = subprocess.run(command, cwd=ROOT)
    if result.returncode != 0:
        raise SystemExit(result.returncode)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-desktop", action="store_true", help="Also run DesktopArchitectureBoundaryTests.")
    args = parser.parse_args()

    _run("file-size-policy", [PYTHON, "backend/scripts/check_file_sizes.py"])
    _run(
        "backend-boundaries-and-contracts",
        [
            PYTHON,
            "-m",
            "pytest",
            "backend/tests/test_backend_responsibilities.py",
            "backend/tests/test_algorithm_runtime_architecture.py",
            "backend/tests/test_algorithm_admission.py",
            "backend/tests/test_builtin_algorithm_registry.py",
            "backend/tests/test_scalar_on_demand_capabilities.py",
            "backend/tests/test_execution_snapshot.py",
            "backend/tests/test_topomap.py",
            "backend/tests/test_spikenet2_backend.py",
            "backend/tests/test_execution_migrations.py",
            "backend/tests/test_platform_contracts.py",
            "backend/tests/test_storage_recovery.py",
            "-q",
        ],
    )
    openspec = shutil.which("openspec")
    if openspec:
        change = "govern-platform-architecture-traceability"
        target = ([change] if (ROOT / "openspec/changes" / change).is_dir()
                  else ["platform/architecture-traceability", "--type", "spec"])
        _run(
            "openspec-strict",
            [openspec, "validate", *target, "--strict"],
        )
    else:
        raise SystemExit("openspec CLI not found on PATH")

    if args.with_desktop:
        dotnet = shutil.which("dotnet")
        if not dotnet:
            raise SystemExit("dotnet CLI not found on PATH")
        _run(
            "desktop-boundaries-and-diagnostics",
            [
                dotnet,
                "test",
                "desktop-client/BrainPlatform.Desktop.Tests/BrainPlatform.Desktop.Tests.csproj",
                "-c",
                "Release",
                "--filter",
                "FullyQualifiedName~DesktopArchitectureBoundaryTests|FullyQualifiedName~DesktopDiagnosticsTests"
                "|FullyQualifiedName~Linked_epoch_spectral_source_valid_override_reaches_connectivity"
                "|FullyQualifiedName~Four_panel_preset_applies_twenty_seconds_before_any_dependent_solve"
                "|FullyQualifiedName~Session_six_panels_keep_instances_and_order_on_edit"
                "|FullyQualifiedName~Selected_event_windows_reach_comparison|FullyQualifiedName~Missing_psd_map"
                "|FullyQualifiedName~ChannelTemplateTests|FullyQualifiedName~ReviewEventWindowTests",
                "--verbosity",
                "minimal",
            ],
        )

    print("[governance] ALL CHECKS PASSED", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
