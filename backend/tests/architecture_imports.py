"""Import edges for the runtime and backend boundary tests."""

import ast
from dataclasses import dataclass
from importlib.util import resolve_name
from pathlib import Path


@dataclass(frozen=True)
class Edge:
    target: str
    line: int
    type_only: bool


def imports(source: str, package: tuple[str, ...], *, root: Path, filename: str):
    tree = ast.parse(source, filename=filename)
    modules = {"importlib"}
    loaders = {"__import__"}
    type_checks = {"TYPE_CHECKING"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(a.asname or a.name for a in node.names if a.name == "importlib")
        if isinstance(node, ast.ImportFrom) and node.module == "importlib":
            loaders.update(a.asname or a.name for a in node.names if a.name == "import_module")
        if isinstance(node, ast.ImportFrom) and node.module == "typing":
            type_checks.update(a.asname or a.name for a in node.names if a.name == "TYPE_CHECKING")

    def visit(node, type_only=False):
        if isinstance(node, ast.If):
            test = node.test
            if ((isinstance(test, ast.Name) and test.id in type_checks)
                    or (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING")):
                for stmt in node.body:
                    yield from visit(stmt, True)
                for stmt in node.orelse:
                    yield from visit(stmt, type_only)
                return
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield Edge(alias.name, node.lineno, type_only)
        elif isinstance(node, ast.ImportFrom):
            name = "." * node.level + (node.module or "")
            base = resolve_name(name, ".".join(package))
            yield Edge(base, node.lineno, type_only)
            for alias in node.names:
                if alias.name == "*":
                    continue
                target = f"{base}.{alias.name}"
                path = root.joinpath(*target.split("."))
                if path.with_suffix(".py").exists() or (path / "__init__.py").exists():
                    yield Edge(target, node.lineno, type_only)
        elif isinstance(node, ast.Call):
            func = node.func
            if ((isinstance(func, ast.Name) and func.id in loaders)
                    or (isinstance(func, ast.Attribute) and func.attr == "import_module"
                        and isinstance(func.value, ast.Name) and func.value.id in modules)):
                args = {kw.arg: kw.value for kw in node.keywords}
                value = node.args[0] if node.args else args.get("name")
                assert isinstance(value, ast.Constant) and isinstance(value.value, str), (
                    f"{filename}:{node.lineno} -> unresolved dynamic import"
                )
                anchor = node.args[1] if len(node.args) > 1 else args.get("package")
                base = ".".join(package)
                if value.value.startswith(".") and anchor is not None:
                    if isinstance(anchor, ast.Constant):
                        base = anchor.value
                    else:
                        assert isinstance(anchor, ast.Name) and anchor.id == "__package__", (
                            f"{filename}:{node.lineno} -> unresolved dynamic package"
                        )
                yield Edge(resolve_name(value.value, base), node.lineno, type_only)
        for child in ast.iter_child_nodes(node):
            yield from visit(child, type_only)

    yield from visit(tree)
