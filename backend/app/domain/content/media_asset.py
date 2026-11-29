"""T05 `media_assets` — tài nguyên ảnh và vòng đời lưu trữ (DOC 6.4-B)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.base import Base


class MediaAsset(Base):
    """Tệp ảnh do người dùng tải lên; theo dõi trạng thái PENDING → ATTACHED → DELETED."""

    __tablename__ = "media_assets"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    owner_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey(
            "users.id",
            name="fk_media_assets_owner_id",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'PENDING'"))
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    input_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    stored_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("provider", "storage_key", name="uq_media_assets_provider_storage_key"),
        CheckConstraint("purpose IN ('POST','AVATAR','COVER')", name="ck_media_assets_purpose"),
        CheckConstraint(
            "state IN ('PENDING','ATTACHED','DELETE_PENDING','DELETED')",
            name="ck_media_assets_state",
        ),
        CheckConstraint(
            "input_size_bytes > 0 AND stored_size_bytes > 0",
            name="ck_media_assets_size",
        ),
        CheckConstraint(
            "mime_type IN ('image/jpeg','image/png','image/webp')",
            name="ck_media_assets_mime",
        ),
        CheckConstraint(
            "width BETWEEN 1 AND 1600 AND height BETWEEN 1 AND 1600",
            name="ck_media_assets_dimensions",
        ),
        CheckConstraint("expires_at > created_at", name="ck_media_assets_expiry"),
        CheckConstraint(
            "(state = 'PENDING' AND consumed_at IS NULL AND deleted_at IS NULL) OR "
            "(state = 'ATTACHED' AND consumed_at IS NOT NULL AND deleted_at IS NULL) OR "
            "(state = 'DELETE_PENDING' AND deleted_at IS NULL) OR "
            "(state = 'DELETED' AND deleted_at IS NOT NULL)",
            name="ck_media_assets_lifecycle",
        ),
        Index("ix_media_assets_state_expiry", "state", "expires_at"),
        Index("ix_media_assets_owner_created", "owner_id", "created_at", "id"),
    )
