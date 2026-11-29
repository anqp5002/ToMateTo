"""T08 `restaurants` — địa điểm ăn uống (DOC 6.4-B)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Double, Identity, Index, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.base import Base


class Restaurant(Base):
    """Quán ăn gắn với bài viết; toạ độ đi theo cặp hợp lệ hoặc cùng NULL."""

    __tablename__ = "restaurants"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    name_normalized: Mapped[str] = mapped_column(Text, nullable=False)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Double, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Double, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "(latitude IS NULL AND longitude IS NULL) OR "
            "(latitude IS NOT NULL AND longitude IS NOT NULL "
            "AND latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180)",
            name="ck_restaurants_coordinates",
        ),
        Index("ix_restaurants_coordinates", "latitude", "longitude"),
        Index(
            "ix_restaurants_name_search",
            "name_normalized",
            postgresql_using="gin",
            postgresql_ops={"name_normalized": "gin_trgm_ops"},
        ),
    )
