"""Check backend module import boundaries and cycles against a TOML specification."""

from __future__ import annotations

import argparse
import ast
import sys
import tomllib
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

IGNORED_DIRS = {"migrations", "__pycache__", ".pytest_cache", ".ruff_cache"}


@dataclass(frozen=True)
class BoundaryViolation:
    """Represents a single forbidden dependency or import cycle."""

    kind: str
    message: str


def is_test_file(path: Path) -> bool:
    """Return True if the file name matches pytest test module conventions."""
    name = path.name
    return name == "tests.py" or name.startswith(("test_", "tests_")) or name.endswith("_tests.py")


def module_name_from_path(backend_root: Path, file_path: Path) -> str:
    """Convert a Python source path relative to backend_root into a dotted module name."""
    rel = file_path.relative_to(backend_root).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def discover_modules(backend_root: Path, packages: list[str]) -> dict[str, Path]:
    """Discover all non-test Python modules inside the configured top-level packages."""
    modules: dict[str, Path] = {}
    for package in packages:
        pkg_dir = backend_root / package
        if not pkg_dir.is_dir():
            continue
        for file_path in sorted(pkg_dir.rglob("*.py")):
            if any(part in IGNORED_DIRS for part in file_path.parts):
                continue
            if is_test_file(file_path):
                continue
            modules[module_name_from_path(backend_root, file_path)] = file_path
    return modules


def resolve_relative_base(
    module_name: str,
    is_package_init: bool,
    level: int,
    mod: str | None,
) -> str:
    """Resolve a relative Python import base into an absolute dotted module path."""
    parts = module_name.split(".")
    package_parts = parts if is_package_init else parts[:-1]
    up_levels = level - 1
    if up_levels > 0:
        if up_levels >= len(package_parts):
            package_parts = []
        else:
            package_parts = package_parts[:-up_levels]
    if mod:
        package_parts = [*package_parts, mod]
    return ".".join(package_parts)


def extract_imports(
    file_path: Path,
    module_name: str,
    known_modules: set[str],
) -> list[tuple[str, int]]:
    """Extract (target_module, lineno) pairs imported inside file_path."""
    tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
    is_package_init = file_path.name == "__init__.py"
    edges: list[tuple[str, int]] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                edges.append((alias.name, node.lineno))
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                base = resolve_relative_base(module_name, is_package_init, node.level, node.module)
            else:
                base = node.module or ""
            if not base:
                continue

            resolved_submodule = False
            for alias in node.names:
                candidate = f"{base}.{alias.name}"
                if candidate in known_modules:
                    edges.append((candidate, node.lineno))
                    resolved_submodule = True
            if not resolved_submodule or base in known_modules:
                edges.append((base, node.lineno))

    return edges


def matches_prefix(module: str, prefix: str) -> bool:
    """Return True if module equals prefix or is a submodule of prefix."""
    return module == prefix or module.startswith(f"{prefix}.")


def find_strongly_connected_cycles(graph: dict[str, set[str]]) -> list[list[str]]:
    """Return strongly connected components representing import cycles."""
    index = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    cycles: list[list[str]] = []

    def strongconnect(node: str) -> None:
        nonlocal index
        indices[node] = index
        lowlink[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)

        for neighbor in sorted(graph.get(node, ())):
            if neighbor not in indices:
                strongconnect(neighbor)
                lowlink[node] = min(lowlink[node], lowlink[neighbor])
            elif neighbor in on_stack:
                lowlink[node] = min(lowlink[node], indices[neighbor])

        if lowlink[node] == indices[node]:
            component: list[str] = []
            while True:
                member = stack.pop()
                on_stack.remove(member)
                component.append(member)
                if member == node:
                    break
            if len(component) > 1 or node in graph.get(node, ()):
                cycles.append(sorted(component))

    for node in sorted(graph):
        if node not in indices:
            strongconnect(node)

    return sorted(cycles)


def check_boundaries(
    backend_root: Path,
    config_path: Path,
) -> tuple[list[BoundaryViolation], int, int]:
    """Validate backend module boundaries and return (violations, module_count, rule_count)."""
    config = tomllib.loads(config_path.read_text(encoding="utf-8"))
    settings = config.get("settings", {})
    packages = settings.get("packages", ["core", "comments"])
    enforce_no_cycles = bool(settings.get("enforce_no_cycles", True))
    rules = config.get("rules", [])
    exceptions = config.get("exceptions", {})

    allowed_edges: set[tuple[str, str]] = set()
    for exc in exceptions.get("edges", []):
        if not exc.get("reason"):
            raise ValueError(f"Exception edge {exc} must declare a non-empty reason.")
        allowed_edges.add((exc["source"], exc["target"]))

    modules = discover_modules(backend_root, packages)
    known_modules = set(modules)
    violations: list[BoundaryViolation] = []
    graph: dict[str, set[str]] = defaultdict(set)

    for source_module, file_path in modules.items():
        for target_module, lineno in extract_imports(file_path, source_module, known_modules):
            if not any(matches_prefix(target_module, pkg) for pkg in packages):
                continue

            if (
                (source_module, target_module) not in allowed_edges
                and target_module in known_modules
                and target_module != source_module
            ):
                graph[source_module].add(target_module)

            if (source_module, target_module) in allowed_edges:
                continue

            for rule in rules:
                if not matches_prefix(source_module, rule["source"]):
                    continue
                if any(matches_prefix(target_module, forb) for forb in rule["forbidden"]):
                    violations.append(
                        BoundaryViolation(
                            kind="BOUNDARY",
                            message=(
                                f"[BOUNDARY] rule={rule['name']} "
                                f"{source_module}:{lineno} -> {target_module}"
                            ),
                        )
                    )

    if enforce_no_cycles:
        for cycle in find_strongly_connected_cycles(graph):
            violations.append(
                BoundaryViolation(
                    kind="CYCLE",
                    message=f"[CYCLE] circular dependency detected: {' <-> '.join(cycle)}",
                )
            )

    return violations, len(modules), len(rules)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for architecture boundary checks."""
    default_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Validate backend module architecture boundaries.")
    parser.add_argument("--root", type=Path, default=default_root, help="Backend root directory.")
    parser.add_argument(
        "--config",
        type=Path,
        default=default_root / "architecture_boundaries.toml",
        help="Path to TOML boundary specification.",
    )
    args = parser.parse_args(argv)

    violations, module_count, rule_count = check_boundaries(args.root, args.config)
    if violations:
        for violation in violations:
            print(violation.message, file=sys.stderr)
        print(
            f"Architecture check failed: {len(violations)} violation(s) "
            f"across {module_count} modules ({rule_count} rules).",
            file=sys.stderr,
        )
        return 1

    print(f"Architecture check OK: {module_count} modules verified against {rule_count} rules.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
