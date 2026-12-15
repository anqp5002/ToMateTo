"""Kiểm schema không lộ trường tài khoản riêng tư.

Auth hợp lệ dùng `email`/`password` trong **input** (`RegisterInput`,
`LoginInput`), nên không thể quét thô cả SDL. Quy tắc:
- `passwordHash`, `phone`: không được xuất hiện ở bất kỳ đâu (kể cả input,
  tên type, description).
- `email`: chỉ được là trường của input type; **mọi** output type
  (`GraphQLObjectType`) phải không có `email`.
"""

from __future__ import annotations

import re

import strawberry
from graphql import GraphQLInputObjectType, GraphQLObjectType

FORBIDDEN_EVERYWHERE = ("passwordHash", "phone")
FORBIDDEN_ON_OUTPUT = ("email", "phone", "passwordHash")


def assert_no_private_fields(schema: strawberry.Schema) -> None:
    sdl = str(schema)
    for name in FORBIDDEN_EVERYWHERE:
        assert re.search(rf"\b{name}\b", sdl) is None, f"{name} xuất hiện trong SDL"

    type_map = schema._schema.type_map
    for type_name, graphql_type in type_map.items():
        if isinstance(graphql_type, GraphQLObjectType):
            leaked = set(graphql_type.fields) & set(FORBIDDEN_ON_OUTPUT)
            assert not leaked, f"output type {type_name} lộ {sorted(leaked)}"
        if isinstance(graphql_type, GraphQLInputObjectType):
            # Input được phép có email/password, nhưng không bao giờ chứa dữ liệu dẫn xuất.
            assert "passwordHash" not in graphql_type.fields
