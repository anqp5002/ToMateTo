"""T10 `post_images` — danh sách ảnh gắn vào bài viết (DOC 6.4-B)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Identity,
    Integer,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.base import Base


class PostImage(Base):
    """Ảnh của bài viết theo thứ tự `position`; ràng buộc UNIQUE deferrable để hoán đổi vị trí."""

    __tablename__ = "post_images"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    post_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey(
            "posts.id",
            name="fk_post_images_post_id",
            onupdate="RESTRICT",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    media_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey(
            "media_assets.id",
            name="fk_post_images_media_id",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint("media_id", name="uq_post_images_media_id"),
        UniqueConstraint(
            "post_id",
            "position",
            name="uq_post_images_post_id_position",
            deferrable=True,
            initially="IMMEDIATE",
        ),
        CheckConstraint("position >= 0", name="ck_post_images_position"),
    )
