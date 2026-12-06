"""Read the S11 evidence checklist. Never create a release tag or push a branch."""

import argparse
import json
from pathlib import Path

REQUIRED = {
    "backend_tests",
    "frontend_tests",
    "static_checks",
    "content_nfr",
    "web_build",
    "android_validation",
    "identity_and_shared_runtime",
    "lead_cross_qa",
    "fe_cross_qa",
    "contract_signoff",
    "full_system_acceptance",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--checklist",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "docs/qa_qc/S11_RELEASE_CHECKLIST.json",
    )
    args = parser.parse_args()
    data = json.loads(args.checklist.read_text(encoding="utf-8"))
    checks = data["checks"]
    names = [item["id"] for item in checks]
    if len(names) != len(set(names)):
        raise ValueError("Duplicate checklist IDs")
    statuses = {item["id"]: item["status"] for item in checks}
    if any(value not in {"PASS", "FAIL", "BLOCKED", "NOT_RUN"} for value in statuses.values()):
        raise ValueError("Unknown checklist status")
    missing = sorted(name for name in REQUIRED if statuses.get(name) != "PASS")
    print(
        json.dumps(
            {
                "release_ready": not missing,
                "incomplete": missing,
                "action": "read-only; no tag, no push",
            },
            indent=2,
        )
    )
    raise SystemExit(2 if missing else 0)


if __name__ == "__main__":
    main()
