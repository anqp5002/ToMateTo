"""Social shares the real T01 User and T09 Post mappings with Identity and Content.

Schema creation uses DOC 6.4-B, not ORM create_all.
"""

from __future__ import annotations

from typing import cast

from sqlalchemy import Table

from app.domain.content.post import Post
from app.domain.identity.user import User

#: T01: reuse the same table, so metadata never registers users twice.
users_table: Table = cast(Table, User.__table__)

#: T09: reuse the same table, so metadata never registers posts twice.
posts_table: Table = cast(Table, Post.__table__)
