"""Schema Social giữ API cũ, nhưng trỏ về schema gốc dùng chung.

`build_social_schema()` vẫn trả một `strawberry.Schema` để test cũ gọi
`execute_sync`; nội dung là schema gốc (đã gộp Profile/Collection/Like), nên
không còn `_SocialSchema.process_errors` riêng — lỗi đi qua `ErrorMapper` chung
của `presentation/graphql/schema.py`.
"""

from __future__ import annotations

import strawberry

from tomateto.presentation.graphql.schema import schema


def build_social_schema() -> strawberry.Schema:
    """Trả schema gốc (đã chứa Query/Mutation của nhóm Social)."""
    return schema


__all__ = ["build_social_schema"]
