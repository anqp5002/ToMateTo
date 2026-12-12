"""AST import-boundary contract tests for ``tomateto.services.*``."""

from __future__ import annotations

import ast
from pathlib import Path

SERVICES: tuple[str, ...] = ("identity", "content", "social", "notification", "discovery")
SERVICES_ROOT = Path(__file__).resolve().parents[2] / "src" / "tomateto" / "services"


def _resolve_relative_module(
    *,
    file_path: Path,
    services_root: Path,
    level: int,
    module: str | None,
) -> str | None:
    """Resolve a relative import inside ``tomateto.services`` to a dotted module path."""
    rel_parts = file_path.relative_to(services_root).parts
    # Full package parts starting from `tomateto.services`.
    pkg_parts = ("tomateto", "services", *rel_parts[:-1])
    if level > len(pkg_parts):
        return None
    base_parts = pkg_parts[: len(pkg_parts) - (level - 1)]
    if module:
        return ".".join([*base_parts, *module.split(".")])
    return ".".join(base_parts)


def _extract_target_service(dotted_module: str) -> str | None:
    """Return the service name if ``dotted_module`` points into ``tomateto.services.<svc>``."""
    parts = dotted_module.split(".")
    if len(parts) >= 3 and parts[0] == "tomateto" and parts[1] == "services":
        candidate = parts[2]
        if candidate in SERVICES:
            return candidate
    return None


def find_cross_service_violations(
    services_root: Path,
    *,
    only_service: str | None = None,
) -> list[str]:
    """Scan ``services_root/<svc>/**/*.py`` via AST and return cross-service import violations."""
    violations: list[str] = []
    targets = (only_service,) if only_service is not None else SERVICES

    for service_name in targets:
        service_dir = services_root / service_name
        if not service_dir.is_dir():
            continue
        for py_file in sorted(service_dir.rglob("*.py")):
            source = py_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(py_file))
            rel_file = py_file.relative_to(services_root)

            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        target = _extract_target_service(alias.name)
                        if target is not None and target != service_name:
                            violations.append(
                                f"{rel_file}:{node.lineno}: "
                                f"service '{service_name}' must not import '{alias.name}'"
                            )
                elif isinstance(node, ast.ImportFrom):
                    if node.level == 0:
                        if node.module is None:
                            continue
                        dotted = node.module
                    else:
                        resolved = _resolve_relative_module(
                            file_path=py_file,
                            services_root=services_root,
                            level=node.level,
                            module=node.module,
                        )
                        if resolved is None:
                            continue
                        dotted = resolved

                    target = _extract_target_service(dotted)
                    if target is not None and target != service_name:
                        violations.append(
                            f"{rel_file}:{node.lineno}: "
                            f"service '{service_name}' must not import from '{dotted}'"
                        )

                    # Also check `from tomateto.services import <other_service>`
                    if dotted == "tomateto.services":
                        for alias in node.names:
                            if alias.name in SERVICES and alias.name != service_name:
                                violations.append(
                                    f"{rel_file}:{node.lineno}: "
                                    f"service '{service_name}' must not import "
                                    f"sibling service '{alias.name}'"
                                )

    return violations


def test_no_cross_service_imports() -> None:
    """No service package may import from another service package."""
    assert SERVICES_ROOT.is_dir(), f"Missing services directory: {SERVICES_ROOT}"
    violations = find_cross_service_violations(SERVICES_ROOT)
    assert violations == [], "Cross-service imports detected:\n" + "\n".join(violations)


def test_negative_cross_service_import_is_caught(tmp_path: Path) -> None:
    """Negative test: AST checker catches both absolute and relative cross-service imports."""
    content_dir = tmp_path / "content"
    social_dir = tmp_path / "social"
    content_dir.mkdir()
    social_dir.mkdir()

    (content_dir / "bad_abs.py").write_text(
        "from tomateto.services.social import graphql_parts\n",
        encoding="utf-8",
    )
    (social_dir / "bad_rel.py").write_text(
        "from ..identity import something\n",
        encoding="utf-8",
    )
    (content_dir / "bad_pkg.py").write_text(
        "import tomateto.services.discovery.search\n",
        encoding="utf-8",
    )

    violations = find_cross_service_violations(tmp_path)
    assert len(violations) == 3
    assert any("bad_abs.py" in v and "social" in v for v in violations)
    assert any("bad_rel.py" in v and "identity" in v for v in violations)
    assert any("bad_pkg.py" in v and "discovery" in v for v in violations)
