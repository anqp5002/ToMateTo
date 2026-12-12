"""Contract test verifying current root GraphQL SDL matches ``contracts/schema/root.v0.graphql``."""

from __future__ import annotations

from pathlib import Path

from graphql.utilities import build_schema, find_breaking_changes, find_dangerous_changes

from tomateto.presentation.graphql.schema import schema

REPO_ROOT = Path(__file__).resolve().parents[3]
BASELINE_SDL_PATH = REPO_ROOT / "contracts" / "schema" / "root.v0.graphql"


def test_root_sdl_is_compatible_both_directions() -> None:
    """Current root schema must have zero breaking or dangerous changes vs v0 in both directions."""
    assert BASELINE_SDL_PATH.is_file(), (
        f"Baseline SDL file not found: {BASELINE_SDL_PATH}. "
        "Ensure contracts/schema/root.v0.graphql has been generated."
    )

    baseline_schema = build_schema(BASELINE_SDL_PATH.read_text(encoding="utf-8"))
    current_schema = build_schema(str(schema))

    forward_breaking = find_breaking_changes(baseline_schema, current_schema)
    backward_breaking = find_breaking_changes(current_schema, baseline_schema)
    forward_dangerous = find_dangerous_changes(baseline_schema, current_schema)
    backward_dangerous = find_dangerous_changes(current_schema, baseline_schema)

    assert forward_breaking == [], f"Forward breaking changes: {forward_breaking}"
    assert backward_breaking == [], f"Backward breaking changes: {backward_breaking}"
    assert forward_dangerous == [], f"Forward dangerous changes: {forward_dangerous}"
    assert backward_dangerous == [], f"Backward dangerous changes: {backward_dangerous}"
