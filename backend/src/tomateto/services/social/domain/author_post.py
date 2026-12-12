"""`author_posts` — Social read model of published/hidden posts for profile queries."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, Index, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from tomateto.service_kit.domain_base import Base


class AuthorPost(Base):
    """Compact post projection maintained by Social from Content lifecycle events."""

    __tablename__ = "author_posts"

    post_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    author_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    dish_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    dish_name: Mapped[str] = mapped_column(Text, nullable=False)
    caption: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("btrim(dish_name) <> ''", name="ck_author_posts_dish_name"),
        Index(
            "ix_author_posts_author_created",
            "author_id",
            text("created_at DESC"),
            text("post_id DESC"),
            postgresql_where=text("is_hidden = false"),
        ),
    )
