"""Shared GraphQL values required by the discovery and assistant contracts.

Định nghĩa thật nằm ở `presentation/graphql/common_types.py` (TRA_LOI_T1);
module này giữ tên import cũ cho tầng business/contract.
"""

import strawberry

from tomateto.presentation.graphql.common_types import Cursor, PageInfo, PageInput, Recipe

__all__ = ["Cursor", "Dish", "PageInfo", "PageInput", "Recipe"]


@strawberry.type
class Dish:
    id: strawberry.ID
    name: str
