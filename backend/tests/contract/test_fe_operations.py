"""Contract test validating all GraphQL operations extracted from ``app/lib/**``."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from graphql import parse, validate

from tomateto.presentation.graphql.schema import schema

REPO_ROOT = Path(__file__).resolve().parents[3]
APP_LIB_DIR = REPO_ROOT / "app" / "lib"

# Matches Dart string literals (raw or regular, triple-quoted or single-quoted).
_DART_STRING_TOKEN_RE = re.compile(
    r"(?P<raw>r?)(?P<quote>'''|\"\"\"|'|\")" r"(?P<body>.*?)" r"(?P=quote)",
    re.DOTALL,
)
_CONST_STRING_RE = re.compile(
    r"(?:static\s+)?const\s+String\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*"
    r"(?P<expr>(?:r?(?:'''|\"\"\"|'|\"|\s).*?)+?);",
    re.DOTALL,
)
_INTERP_RE = re.compile(r"(?<!\\)\$([A-Za-z_][A-Za-z0-9_]*)")
_OP_START_RE = re.compile(r"^\s*(query|mutation|subscription)\b")


@dataclass(frozen=True)
class DartGraphQLOperation:
    """A GraphQL operation extracted from a Dart source file."""

    file: Path
    name: str
    source: str


def _decode_dart_string_expr(expr: str, constants: dict[str, str]) -> str:
    """Decode adjacent Dart string literals and resolve simple ``$const`` interpolations."""
    parts: list[str] = []
    for match in _DART_STRING_TOKEN_RE.finditer(expr):
        is_raw = match.group("raw") == "r"
        body = match.group("body")
        if not is_raw:
            body = _INTERP_RE.sub(lambda m: constants.get(m.group(1), m.group(0)), body)
            body = body.replace(r"\$", "$")
        parts.append(body)
    return "".join(parts)


def _strip_dart_comments(text: str) -> str:
    """Remove ``//`` line comments outside string literals to avoid false matches."""
    return re.sub(r"(?m)^\s*//.*$", "", text)


def extract_fe_operations(app_lib_dir: Path) -> list[DartGraphQLOperation]:
    """Extract all GraphQL query/mutation/subscription documents from Dart files."""
    operations: list[DartGraphQLOperation] = []

    for dart_file in sorted(app_lib_dir.rglob("*.dart")):
        content = _strip_dart_comments(dart_file.read_text(encoding="utf-8"))

        # First pass: collect `const String foo = ...;` definitions in the file.
        constants: dict[str, str] = {}
        for const_match in _CONST_STRING_RE.finditer(content):
            name = const_match.group("name")
            value = _decode_dart_string_expr(const_match.group("expr"), constants)
            constants[name] = value

        # Second pass: find adjacent Dart string literal expressions (e.g. `'a' 'b'`).
        # Group consecutive string tokens separated only by whitespace.
        tokens = list(_DART_STRING_TOKEN_RE.finditer(content))
        idx = 0
        while idx < len(tokens):
            start_tok = tokens[idx]
            end_pos = start_tok.end()
            group_end = idx + 1
            while group_end < len(tokens):
                between = content[end_pos : tokens[group_end].start()]
                if between.strip() == "":
                    end_pos = tokens[group_end].end()
                    group_end += 1
                else:
                    break

            combined_expr = content[start_tok.start() : end_pos]
            decoded = _decode_dart_string_expr(combined_expr, constants)
            if "{" in decoded and _OP_START_RE.match(decoded):
                op_match = re.match(
                    r"^\s*(?:query|mutation|subscription)\s+([A-Za-z_][A-Za-z0-9_]*)",
                    decoded,
                )
                op_name = op_match.group(1) if op_match else "<anonymous>"
                operations.append(
                    DartGraphQLOperation(
                        file=dart_file.relative_to(app_lib_dir),
                        name=op_name,
                        source=decoded.strip(),
                    )
                )
            idx = group_end

    return operations


def test_all_fe_operations_are_valid_against_root_schema() -> None:
    """Every GraphQL operation in ``app/lib/**`` must parse and validate cleanly."""
    assert APP_LIB_DIR.is_dir(), f"Missing app/lib directory: {APP_LIB_DIR}"
    operations = extract_fe_operations(APP_LIB_DIR)
    # Keep the original 18 operations and the search query from PR #69.
    # A duplicate must not mask a missing named operation.
    expected = [
        "Profile",
        "ProfilePosts",
        "FoundationSmoke",
        "SetLike",
        "SavePost",
        "RemoveSavedPost",
        "MyCollections",
        "CollectionItems",
        "SavedCollection",
        "CreateCollection",
        "RenameCollection",
        "DeleteCollection",
        *(["<anonymous>"] * 6),
        "DiscoverySearch",
        "RegistrationUsername",
        "Login",
        "Register",
        "VerifyRegistration",
        "RefreshSession",
        "Logout",
        "LogoutWithRefresh",
        "RequestPasswordReset",
        "ResendResetOtp",
        "VerifyPasswordResetOtp",
        "ResetPassword",
    ]
    assert sorted(op.name for op in operations) == sorted(expected)

    failures: list[str] = []
    for op in operations:
        document = parse(op.source)
        errors = validate(schema._schema, document)
        if errors:
            err_msgs = "; ".join(e.message for e in errors)
            failures.append(f"{op.file} ({op.name}): {err_msgs}")

    assert failures == [], "Invalid FE GraphQL operations:\n" + "\n".join(failures)
