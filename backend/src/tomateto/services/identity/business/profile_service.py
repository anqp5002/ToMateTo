"""Identity-owned profile writes and the Sprint A media boundary."""

from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.orm import Session

from tomateto._stubs.clock import Clock
from tomateto._stubs.errors import FieldError, IntegrationError, ValidationError
from tomateto._stubs.transaction import TransactionManager
from tomateto.domain.identity.user import User
from tomateto.services.identity.business.session_token_service import unauthenticated
from tomateto.services.identity.dataaccess.account_repository import AccountRepository
from tomateto.services.identity.events import PublishIdentityEvent

MediaPurpose = Literal["AVATAR", "COVER"]
PUBLIC_FIELDS = frozenset({"displayName", "bio", "avatarUrl", "coverUrl", "city", "socialLinks"})


@dataclass(frozen=True)
class ConsumedMedia:
    media_id: UUID
    url: str


class ProfileMedia(Protocol):
    def consume(self, upload_id: str, owner_id: int, purpose: MediaPurpose) -> ConsumedMedia: ...


class ProfileMediaPurposeError(ValidationError):
    """Content rejected the upload because its purpose does not match."""


@dataclass(frozen=True)
class ProfilePatch:
    display_name: str | None = None
    bio: str | None = None
    bio_provided: bool = False
    avatar_upload_id: str | None = None
    cover_upload_id: str | None = None


def _field_error(field: str, message: str) -> ValidationError:
    return ValidationError(message, field_errors=(FieldError(field, "INVALID", message),))


def media_url(asset_id: UUID | None) -> str | None:
    return f"/media/{asset_id}" if asset_id is not None else None


class ProfileService:
    def __init__(
        self,
        session: Session,
        clock: Clock,
        publish: PublishIdentityEvent,
        media: ProfileMedia | None = None,
    ) -> None:
        self.session = session
        self.clock = clock
        self.publish = publish
        self.media = media
        self.accounts = AccountRepository(session)
        self.transaction = TransactionManager(session)

    def _active(self, user_id: int) -> User:
        user = self.accounts.find_by_id(user_id, for_update=True)
        if user is None or not user.is_active:
            raise unauthenticated()
        return user

    def _emit_profile(self, user: User, avatar_url: str | None) -> None:
        visible = user.public_profile_fields
        self.publish(
            self.session,
            "UserProfileUpdated",
            {
                "userId": str(user.id),
                "displayName": user.display_name if "displayName" in visible else None,
                "avatarUrl": avatar_url if "avatarUrl" in visible else None,
                "publicProfileFields": visible,
            },
        )

    def _consume(self, upload_id: str, owner_id: int, purpose: MediaPurpose) -> ConsumedMedia:
        if self.media is None:
            raise IntegrationError("Dịch vụ ảnh chưa khả dụng.")
        return self.media.consume(upload_id, owner_id, purpose)

    def update_profile(self, user_id: int, patch: ProfilePatch) -> tuple[User, str | None]:
        name = patch.display_name.strip() if patch.display_name is not None else None
        if name is not None and not name:
            raise _field_error("displayName", "Vui lòng nhập tên hiển thị.")

        def write() -> tuple[User, str | None]:
            user = self._active(user_id)
            avatar_url = media_url(user.avatar_media_id)
            if name is not None:
                user.display_name = name
            if patch.bio_provided:
                user.bio = patch.bio
            if patch.avatar_upload_id is not None:
                avatar = self._consume(patch.avatar_upload_id, user_id, "AVATAR")
                user.avatar_media_id = avatar.media_id
                avatar_url = avatar.url
            if patch.cover_upload_id is not None:
                user.cover_media_id = self._consume(
                    patch.cover_upload_id, user_id, "COVER"
                ).media_id
            user.updated_at = self.clock.now()
            self._emit_profile(user, avatar_url)
            return user, avatar_url

        return self.transaction.run(write)

    def set_visibility(self, user_id: int, fields: list[str]) -> list[str]:
        if not set(fields) <= PUBLIC_FIELDS:
            raise _field_error("fields", "Có trường hồ sơ không được phép công khai.")
        visible = list(dict.fromkeys(fields))

        def write() -> list[str]:
            user = self._active(user_id)
            user.public_profile_fields = visible
            user.updated_at = self.clock.now()
            self._emit_profile(user, media_url(user.avatar_media_id))
            return visible

        return self.transaction.run(write)

    def deactivate(self, user_id: int) -> None:
        def write() -> None:
            user = self.accounts.find_by_id(user_id, for_update=True)
            if user is None or not user.is_active:
                return
            user.is_active = False
            user.token_version += 1
            user.updated_at = self.clock.now()
            self.publish(self.session, "UserDeactivated", {"userId": str(user.id)})

        self.transaction.run(write)
