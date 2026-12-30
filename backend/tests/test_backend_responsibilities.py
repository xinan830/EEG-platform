"""Enforce dependency direction even for lazy, re-exported and type-only imports."""

import json
from pathlib import Path
from pkgutil import resolve_name
import subprocess
import sys

import pytest

from architecture_imports import imports


ROOT = Path(__file__).resolve().parents[1]
PURE = {"scientific", "algorithms", "algorithm_runtime", "models", "definitions", "eeg_core"}
ALLOWED = {
    "scientific": {"core"},
    "algorithms": {"algorithm_runtime", "scientific", "core"},
    "algorithm_runtime": {"scientific", "core"},
    "models": {"algorithm_runtime", "scientific", "core"},
    "persistence": {"models", "core"},
    "bootstrap": {"algorithm_runtime", "algorithms"},
    "assets": set(),
    "definitions": {"eeg_core"},
    "eeg_core": {"scientific"},
    "core": set(),
}


COMPOSITION_ROOTS = {"main", "server_entry", "research_workflow_wiring", "lifecycle"}
DECLARED_APP_ENTRIES = {
    "__init__.py",
    "main.py",
    "server_entry.py",
    "research_workflow_wiring.py",
    "lifecycle.py",
    "bootstrap",
    "api",
    "models",
    "services",
    "algorithm_runtime",
    "algorithms",
    "scientific",
    "persistence",
    "definitions",
    "eeg_core",
    "core",
    "assets",
}


def violations(path, root=ROOT):
    rel = path.relative_to(root)
    owner = rel.parts[1]
    for edge in imports(path.read_text("utf-8-sig"), rel.parent.parts, root=root, filename=str(rel)):
        name = edge.target
        prefix, _, rest = name.partition(".")
        layer = rest.partition(".")[0]
        if prefix == "app":
            if layer == owner:
                continue
            if owner == "models" and layer == "scientific":
                if name == "app.scientific.contracts" or name.startswith("app.scientific.contracts."):
                    continue
            elif owner == "algorithm_runtime" and name == "app.core.dynamic_window":
                continue
            elif layer == "core" and owner in PURE:
                if name in {"app.core", "app.core.recording_time", "app.core.provenance"}:
                    continue
            elif owner in ALLOWED:
                if not layer or layer in ALLOWED[owner]:
                    continue
            elif owner == "services":
                if layer not in {"api", *COMPOSITION_ROOTS} and not name.startswith(
                    ("app.scientific.primitives.", "app.scientific.quality.")
                ):
                    continue
            elif owner != "api" or layer not in {"persistence", "algorithms"}:
                continue
        elif owner not in PURE or prefix not in {"fastapi", "starlette", "sqlite3"}:
            continue
        mode = "type" if edge.type_only else "runtime"
        yield f"{rel}:{edge.line} -> {name} ({mode})"


def test_all_production_modules_have_declared_domain():
    actual = {
        p.name for p in (ROOT / "app").iterdir()
        if p.name != "__pycache__" and p.suffix != ".txt" and (p.is_file() or any(p.rglob("*.py")))
    }
    assert actual == DECLARED_APP_ENTRIES, sorted(actual ^ DECLARED_APP_ENTRIES)


def test_no_new_runtime_import_cycles():
    """Enforce zero runtime import cycles across backend/app."""
    _check_runtime_import_cycles(ROOT)


def _check_runtime_import_cycles(root):
    from graphlib import TopologicalSorter

    graph = TopologicalSorter()
    for path in sorted((root / "app").rglob("*.py")):
        rel = path.relative_to(root)
        source = ".".join(rel.with_suffix("").parts).removesuffix(".__init__")
        for edge in imports(path.read_text("utf-8-sig"), rel.parent.parts, root=root, filename=str(rel)):
            target = edge.target
            if edge.type_only or not target.startswith("app.") or source == target:
                continue
            graph.add(source, target)
    tuple(graph.static_order())


def test_algorithm_runtime_has_no_algorithm_id_branches():
    """Generic runtime must not branch on built-in algorithm identifiers."""
    import ast
    from app.algorithms.builtin_modules import build_builtin_modules

    builtin_ids = {m.manifest.algorithm_id for m in build_builtin_modules()}
    hits = []
    for path in sorted((ROOT / "app" / "algorithm_runtime").rglob("*.py")):
        tree = ast.parse(path.read_text("utf-8-sig"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Compare):
                for side in (node.left, *node.comparators):
                    if isinstance(side, ast.Constant) and side.value in builtin_ids:
                        hits.append(f"{path.relative_to(ROOT)}:{node.lineno} compares {side.value!r}")
    assert not hits, "\n".join(hits)


def _sql_calls(tree, rel):
    import ast
    import re
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr not in {"execute", "executemany", "executescript"}:
            continue
        receiver = ast.unparse(node.func.value).split(".")[-1]
        first = ast.unparse(node.args[0]) if node.args else ""
        if receiver in {"conn", "connection", "cursor", "db"} or re.match(
            r"^[fr]*['\"]+\s*(?:SELECT|INSERT|UPDATE|REPLACE|DELETE|BEGIN|CREATE|DROP|PRAGMA)\b", first, re.I
        ):
            yield f"{rel}:{node.lineno} embedded SQL outside persistence"


def _find_service_http_or_sqlite_violations(root=ROOT):
    import ast
    errors = []
    for path in sorted((root / "app" / "services").rglob("*.py")):
        rel = path.relative_to(root)
        text = path.read_text("utf-8-sig")
        for edge in imports(text, rel.parent.parts, root=root, filename=str(rel)):
            prefix = edge.target.partition(".")[0]
            if prefix in {"fastapi", "starlette", "sqlite3"} or edge.target in {
                "app.persistence.connect_database",
                "app.persistence.database.connect_database",
            }:
                errors.append(f"{rel}:{edge.line} -> {edge.target}")
        tree = ast.parse(text, filename=str(rel))
        errors.extend(_sql_calls(tree, rel))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("app.persistence"):
                for alias in node.names:
                    if alias.name == "connect_database":
                        errors.append(f"{rel}:{node.lineno} -> {node.module}.{alias.name}")
    return errors


def _find_api_boundary_violations(root=ROOT):
    import ast
    errors = []
    for path in sorted((root / "app" / "api").rglob("*.py")):
        rel = path.relative_to(root)
        text = path.read_text("utf-8-sig")
        for edge in imports(text, rel.parent.parts, root=root, filename=str(rel)):
            if edge.target.startswith(("sqlite3", "scipy", "app.scientific.primitives.automatic_mri")) or edge.target == "app.persistence.connect_database":
                errors.append(f"{rel}:{edge.line} -> {edge.target}")
        tree = ast.parse(text, filename=str(rel))
        errors.extend(_sql_calls(tree, rel))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.id if isinstance(func, ast.Name) else (func.attr if isinstance(func, ast.Attribute) else "")
                if name in {"Lock", "RLock", "TemporaryDirectory"}:
                    errors.append(f"{rel}:{node.lineno} calls {name}()")
    return errors


def test_services_have_no_http_or_sqlite_imports():
    """Services must delegate HTTP errors to API and SQL/connections to persistence."""
    errors = _find_service_http_or_sqlite_violations()
    assert not errors, "\n".join(errors)


def test_api_has_no_locks_sqlite_or_direct_mri_solver():
    """API routes must stay thin transport adapters without locks, SQL, or solvers."""
    errors = _find_api_boundary_violations()
    assert not errors, "\n".join(errors)


@pytest.mark.parametrize("source", [
    "import fastapi\n",
    "import sqlite3\n",
    "from app.persistence.database import connect_database\n",
    "connection.execute(sql)",
    "repository.execute('SELECT 1')",
])
def test_service_boundary_guard_rejects_illegal_imports(tmp_path, source):
    p = tmp_path / "app" / "services" / "bad.py"
    p.parent.mkdir(parents=True)
    p.write_text(source, "utf8")
    assert _find_service_http_or_sqlite_violations(tmp_path)


@pytest.mark.parametrize("source", [
    "import sqlite3\n",
    "from scipy.io.matlab import MatReadError\n",
    "from tempfile import TemporaryDirectory\nx = TemporaryDirectory()\n",
    "from threading import Lock\nx = Lock()\n",
    "from app.scientific.primitives.automatic_mri import fit_display\n",
    "cursor.executemany(query, rows)",
])
def test_api_boundary_guard_rejects_illegal_code(tmp_path, source):
    p = tmp_path / "app" / "api" / "bad.py"
    p.parent.mkdir(parents=True)
    p.write_text(source, "utf8")
    assert _find_api_boundary_violations(tmp_path)


def test_cycle_guard_rejects_runtime_cycle(tmp_path):
    from graphlib import CycleError
    app = tmp_path / "app"
    app.mkdir()
    (app / "a.py").write_text("import app.b", encoding="utf8")
    (app / "b.py").write_text("import app.a", encoding="utf8")
    with pytest.raises(CycleError):
        _check_runtime_import_cycles(tmp_path)


@pytest.mark.parametrize("domain, source", [
    ("persistence", "from app.algorithm_runtime.errors import UnknownAlgorithmError"),
    ("persistence", "from app.services.analysis import runs"),
    ("models", "from app.scientific.primitives import fit_display"),
])
def test_storage_and_dto_dependencies_are_enforced(tmp_path, domain, source):
    path = tmp_path / "app" / domain / "bad.py"
    path.parent.mkdir(parents=True)
    path.write_text(source, encoding="utf8")
    assert list(violations(path, tmp_path))


def test_backend_dependency_directions():
    errors = [e for domain in (*ALLOWED, "services", "api")
              for path in sorted((ROOT / "app" / domain).rglob("*.py"))
              for e in violations(path)]
    assert not errors, "\n".join(errors)


@pytest.mark.parametrize("source", [
    "def run():\n    import app.services.analysis",
    "from ...services import analysis",
    "from app.services.analysis import helper as public_helper",
    "from importlib import import_module as load\nload('app.services.analysis')",
    "import importlib as lib\nlib.import_module('...services.analysis', __package__)",
    "if TYPE_CHECKING:\n    from app.services.analysis import Input",
    "__import__('app.services.analysis')",
])
def test_illegal_algorithm_edges_include_origin_and_target(tmp_path, source):
    path = tmp_path / "app" / "algorithms" / "demo" / "__init__.py"
    path.parent.mkdir(parents=True)
    path.write_text(source, "utf8")
    result = list(violations(path, tmp_path))
    assert result and all("__init__.py:" in e and " -> app.services" in e for e in result)
    assert ("(type)" in result[0]) == ("TYPE_CHECKING" in source)


def test_unresolved_loader_cannot_hide_dependency():
    with pytest.raises(AssertionError, match="demo:2 -> unresolved dynamic import"):
        list(imports("import importlib\nimportlib.import_module(module)", ("app",), filename="demo", root=ROOT))


def test_isolated_contract_imports_have_no_upper_layer_side_effects():
    code = """
import sys
import app.core.recording_time, app.core.provenance, app.models.source_localization, app.models.iapf_fit
import app.algorithm_runtime.availability, app.algorithm_runtime.channel_roles, app.algorithm_runtime.batch_inputs
import app.scientific.contracts.source_bands, app.scientific.contracts.preprocessing_identity
import app.definitions, app.eeg_core
bad = ('app.api', 'app.algorithms', 'app.services', 'app.persistence', 'app.main', 'fastapi', 'sqlite3')
assert not set(bad).intersection(sys.modules), sorted(set(bad).intersection(sys.modules))
"""
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True, timeout=45)


def test_registry_and_scientific_authorities_are_bijective():
    from app.algorithms.builtin_modules import build_builtin_modules

    entries = json.loads((ROOT / "app/scientific/authority_manifest.json").read_text("utf-8"))["entries"]
    active = [item for item in entries if item["authority"]]
    assert len(active) == len({item["capability"] for item in active})
    for item in active:
        assert callable(resolve_name(item["canonical_import"])), item
    official = {e["capability"]: (e["scientific_version"], e["implementation_identity"])
                for e in active if e["kind"] == "algorithm"}
    builtins = build_builtin_modules()
    assert len(official) == len(builtins)
    assert official == {"official_" + m.manifest.algorithm_id:
                        (m.manifest.scientific_version, m.manifest.implementation_identity) for m in builtins}
