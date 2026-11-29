"""T06 `dishes` — danh mục món ăn (DOC 6.4-B)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Identity,
    Index,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.base import Base


class Dish(Base):
    """Món ăn chuẩn hoá tên để tránh trùng lặp và hỗ trợ tìm kiếm trigram."""

    __tablename__ = "dishes"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    name_normalized: Mapped[str] = mapped_column(Text, nullable=False)
    is_seed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("name_normalized", name="uq_dishes_name_normalized"),
        CheckConstraint(
            "btrim(name) <> '' AND btrim(name_normalized) <> ''",
            name="ck_dishes_name",
        ),
        Index(
            "ix_dishes_name_search",
            "name_normalized",
            postgresql_using="gin",
            postgresql_ops={"name_normalized": "gin_trgm_ops"},
        ),
    )
