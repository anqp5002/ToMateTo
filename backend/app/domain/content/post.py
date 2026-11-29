"""T09 `posts` — bài viết ẩm thực (DOC 6.4-B)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    Identity,
    Index,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.base import Base


class Post(Base):
    """Bài viết chia sẻ món ăn của người dùng."""

    __tablename__ = "posts"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey(
            "users.id",
            name="fk_posts_user_id",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    dish_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey(
            "dishes.id",
            name="fk_posts_dish_id",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    restaurant_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey(
            "restaurants.id",
            name="fk_posts_restaurant_id",
            onupdate="RESTRICT",
            ondelete="SET NULL",
        ),
        nullable=True,
    )
    caption: Mapped[str | None] = mapped_column(Text, nullable=True)
    feeling: Mapped[str | None] = mapped_column(Text, nullable=True)
    location_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    location_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Double, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Double, nullable=True)
    price_range: Mapped[str | None] = mapped_column(Text, nullable=True)
    recipe_ingredients: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    recipe_steps: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    is_hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "(latitude IS NULL AND longitude IS NULL) OR "
            "(latitude IS NOT NULL AND longitude IS NOT NULL "
            "AND latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180)",
            name="ck_posts_coordinates",
        ),
        CheckConstraint(
            "price_range IN ('UNDER_50K','FROM_50K_TO_100K','FROM_100K_TO_200K','ABOVE_200K')",
            name="ck_posts_price_range",
        ),
        Index(
            "ix_posts_feed",
            text("created_at DESC"),
            text("id DESC"),
            postgresql_where=text("is_hidden = false"),
        ),
        Index("ix_posts_author", "user_id", text("created_at DESC"), text("id DESC")),
        Index("ix_posts_dish", "dish_id", text("created_at DESC"), text("id DESC")),
        Index("ix_posts_restaurant", "restaurant_id"),
    )
