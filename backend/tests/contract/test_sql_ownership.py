"""Contract test verifying SQL and ORM table ownership per service."""

from __future__ import annotations

import ast
import re
from pathlib import Path

SERVICES_ROOT = Path(__file__).resolve().parents[2] / "src" / "tomateto" / "services"

# Table ownership per service (KE_HOACH_MICROSERVICE_CHI_TIET.md §I.2).
SERVICE_TABLES: dict[str, frozenset[str]] = {
    "identity": frozenset(
        {
            "users",
            "password_resets",
            "revoked_tokens",
            "pending_registrations",
            "refresh_sessions",
            "outbox",
            "processed_events",
        }
    ),
    "content": frozenset(
        {
            "posts",
            "post_images",
            "post_tags",
            "tags",
            "dishes",
            "restaurants",
            "media_assets",
            "media_cleanup_jobs",
            "profile_media_grants",
            "outbox",
            "processed_events",
        }
    ),
    "social": frozenset(
        {
            "likes",
            "follows",
            "collections",
            "collection_items",
            "reports",
            "user_blocks",
            "author_posts",
            "outbox",
            "processed_events",
        }
    ),
    "notification": frozenset({"notifications", "user_devices", "outbox", "processed_events"}),
    "discovery": frozenset(
        {
            "chat_sessions",
            "chat_messages",
            "trending_runs",
            "trending_post_snapshots",
            "trending_dish_snapshots",
            "trending_tag_snapshots",
            "search_documents",
            "rm_dishes",
            "rm_restaurants",
            "rm_engagement_events",
            "rm_posts",
            "taste_profile",
            "taste_preference",
            "taste_evidence",
            "taste_snapshot",
            "taste_exposure",
            "taste_event",
            "taste_hide",
            "taste_user_bias",
            "taste_user_affinity",
            "taste_draft",
            "taste_policy",
            "taste_deactivated_users",
            "outbox",
            "processed_events",
        }
    ),
}

ALL_KNOWN_TABLES: frozenset[str] = frozenset().union(*SERVICE_TABLES.values())

_SQL_TABLE_REF_RE = re.compile(
    r"\b(?:FROM|JOIN|INTO|UPDATE|DELETE\s+FROM|TRUNCATE(?:\s+TABLE)?|"
    r"ALTER\s+TABLE|CREATE\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?|REFERENCES)\s+"
    r"(?:[a-zA-Z_][a-zA-Z0-9_]*\.)?"
    r"(?P<table>[a-zA-Z_][a-zA-Z0-9_]*)",
    re.IGNORECASE,
)


def _extract_tables_from_sql(text: str) -> list[str]:
    return [m.group("table").lower() for m in _SQL_TABLE_REF_RE.finditer(text)]


def find_sql_ownership_violations(
    services_root: Path,
    *,
    only_service: str | None = None,
) -> list[str]:
    """Return violations where ``services/<x>`` references a table owned by another service."""
    violations: list[str] = []
    targets = (only_service,) if only_service is not None else tuple(SERVICE_TABLES)

    for service_name in targets:
        allowed_tables = SERVICE_TABLES[service_name]
        service_dir = services_root / service_name
        if not service_dir.is_dir():
            continue

        for sql_file in sorted(service_dir.rglob("*.sql")):
            rel_file = sql_file.relative_to(services_root)
            for table in _extract_tables_from_sql(sql_file.read_text(encoding="utf-8")):
                if table in ALL_KNOWN_TABLES and table not in allowed_tables:
                    violations.append(
                        f"{rel_file}: service '{service_name}' references foreign table '{table}'"
                    )

        for py_file in sorted(service_dir.rglob("*.py")):
            rel_file = py_file.relative_to(services_root)
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))

            for node in ast.walk(tree):
                # __tablename__ = "..."
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        if (
                            isinstance(target, ast.Name)
                            and target.id == "__tablename__"
                            and isinstance(node.value, ast.Constant)
                            and isinstance(node.value.value, str)
                        ):
                            table = node.value.value.lower()
                            if table in ALL_KNOWN_TABLES and table not in allowed_tables:
                                violations.append(
                                    f"{rel_file}:{node.lineno}: service '{service_name}' "
                                    f"defines foreign __tablename__ '{table}'"
                                )
                # Table("...", metadata, ...)
                elif isinstance(node, ast.Call):
                    func = node.func
                    is_table_call = (isinstance(func, ast.Name) and func.id == "Table") or (
                        isinstance(func, ast.Attribute) and func.attr == "Table"
                    )
                    if (
                        is_table_call
                        and node.args
                        and isinstance(node.args[0], ast.Constant)
                        and isinstance(node.args[0].value, str)
                    ):
                        table = node.args[0].value.lower()
                        if table in ALL_KNOWN_TABLES and table not in allowed_tables:
                            violations.append(
                                f"{rel_file}:{node.lineno}: service '{service_name}' "
                                f"references foreign Table('{table}')"
                            )
                # Raw SQL inside string literals
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    for table in _extract_tables_from_sql(node.value):
                        if table in ALL_KNOWN_TABLES and table not in allowed_tables:
                            violations.append(
                                f"{rel_file}:{node.lineno}: service '{service_name}' "
                                f"SQL references foreign table '{table}'"
                            )

    return violations


def test_sql_ownership_per_service() -> None:
    """Each service may only reference tables it owns."""
    assert SERVICES_ROOT.is_dir(), f"Missing services directory: {SERVICES_ROOT}"
    violations = find_sql_ownership_violations(SERVICES_ROOT)
    assert violations == [], "Cross-service SQL/table references detected:\n" + "\n".join(
        violations
    )


def test_negative_sql_ownership_is_caught(tmp_path: Path) -> None:
    """Negative test: SQL ownership checker catches foreign table access."""
    social_dir = tmp_path / "social"
    social_dir.mkdir()
    (social_dir / "bad_repo.py").write_text(
        'SQL = "SELECT id FROM content.posts WHERE id = :id"\n',
        encoding="utf-8",
    )
    (social_dir / "bad_model.py").write_text(
        'class BadModel:\n    __tablename__ = "users"\n',
        encoding="utf-8",
    )

    violations = find_sql_ownership_violations(tmp_path, only_service="social")
    assert len(violations) == 2
    assert any("bad_repo.py" in v and "posts" in v for v in violations)
    assert any("bad_model.py" in v and "users" in v for v in violations)
