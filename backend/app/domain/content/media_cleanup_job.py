"""T24 `media_cleanup_jobs` — hàng đợi dọn ảnh bền vững (DOC 6.4-B)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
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


class MediaCleanupJob(Base):
    """Công việc xoá tệp ảnh vật lý khỏi provider sau khi asset chuyển DELETE_PENDING."""

    __tablename__ = "media_cleanup_jobs"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    media_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey(
            "media_assets.id",
            name="fk_media_cleanup_jobs_media_id",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("media_id", name="uq_media_cleanup_jobs_media_id"),
        CheckConstraint("attempts >= 0", name="ck_media_cleanup_jobs_attempts"),
        Index(
            "ix_media_cleanup_jobs_pending",
            "next_attempt_at",
            "id",
            postgresql_where=text("completed_at IS NULL"),
        ),
    )
