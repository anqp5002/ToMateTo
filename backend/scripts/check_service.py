"""Independent verification script for a single ToMateTo service.

Usage (from ``backend/``):
    python scripts/check_service.py <service>
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SERVICES: tuple[str, ...] = ("identity", "content", "social", "notification", "discovery")

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _run_module(module: str, args: list[str]) -> int:
    cmd = [sys.executable, "-m", module, *args]
    print(f"+ {' '.join(cmd)}", flush=True)
    completed = subprocess.run(cmd, cwd=BACKEND_ROOT, check=False)  # noqa: S603
    return completed.returncode


def check_service(service: str) -> int:
    """Run ruff, mypy, AST boundary checks, and pytest for ``service``."""
    service_src = Path("src") / "tomateto" / "services" / service
    if not (BACKEND_ROOT / service_src).is_dir():
        print(f"ERROR: service directory not found: {service_src}", file=sys.stderr)
        return 1

    paths_to_lint: list[str] = [str(service_src)]
    service_tests = Path("tests") / service
    has_service_tests = (BACKEND_ROOT / service_tests).is_dir() and any(
        (BACKEND_ROOT / service_tests).rglob("*.py")
    )
    if has_service_tests:
        paths_to_lint.append(str(service_tests))

    # 1. Ruff lint & format
    if rc := _run_module("ruff", ["check", *paths_to_lint]):
        return rc
    if rc := _run_module("ruff", ["format", "--check", *paths_to_lint]):
        return rc

    # 2. Mypy strict type check
    if rc := _run_module("mypy", paths_to_lint):
        return rc

    # 3. AST import-boundary & SQL ownership checks for this service
    from tests.contract.test_import_boundaries import (
        SERVICES_ROOT,
        find_cross_service_violations,
    )
    from tests.contract.test_sql_ownership import find_sql_ownership_violations

    import_violations = find_cross_service_violations(SERVICES_ROOT, only_service=service)
    if import_violations:
        print("Cross-service import violations:", file=sys.stderr)
        for violation in import_violations:
            print(f"  - {violation}", file=sys.stderr)
        return 1

    sql_violations = find_sql_ownership_violations(SERVICES_ROOT, only_service=service)
    if sql_violations:
        print("SQL ownership violations:", file=sys.stderr)
        for violation in sql_violations:
            print(f"  - {violation}", file=sys.stderr)
        return 1

    print(f"+ AST boundary & SQL ownership OK for '{service}'", flush=True)

    # 4. Pytest: service-specific tests (if present) + contract boundary tests
    pytest_targets: list[str] = [
        "tests/contract/test_import_boundaries.py",
        "tests/contract/test_sql_ownership.py",
    ]
    if has_service_tests:
        pytest_targets.append(str(service_tests))

    return _run_module("pytest", ["-p", "no:cacheprovider", "-q", "-rs", *pytest_targets])


def main() -> int:
    """CLI entrypoint."""
    parser = argparse.ArgumentParser(description="Verify a single ToMateTo service.")
    parser.add_argument("service", choices=SERVICES, help="Service name to verify")
    parsed = parser.parse_args()
    return check_service(parsed.service)


if __name__ == "__main__":
    raise SystemExit(main())
