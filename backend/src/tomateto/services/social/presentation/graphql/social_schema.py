"""Schema Social giữ API cũ, trỏ về schema gốc dùng chung."""

from __future__ import annotations

import strawberry


def build_social_schema() -> strawberry.Schema:
    """Trả schema gốc (đã chứa Query/Mutation của nhóm Social)."""
    from tomateto.presentation.graphql.schema import schema

    return schema


__all__ = ["build_social_schema"]
