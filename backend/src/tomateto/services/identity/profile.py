"""Owner profile queries and writes for the Identity subgraph."""

import os
from uuid import UUID

import strawberry
from sqlalchemy import select
from sqlalchemy.orm import Session
from strawberry.types import Info

from tomateto.service_kit.errors import AuthorizationError, IntegrationError, ValidationError
from tomateto.service_kit.graphql_context import RequestContext, require_principal
from tomateto.service_kit.internal_client import InternalClient
from tomateto.service_kit.transaction import TransactionManager
from tomateto.services.identity.domain.user import User
from tomateto.services.identity.events import IdentityEvents

_PUBLIC_FIELDS = {"displayName", "avatarUrl", "bio", "coverUrl", "city", "socialLinks"}


@strawberry.type
class OwnProfile:
    id: strawberry.ID
    display_name: str
    bio: str | None
    avatar_url: str | None
    visible_fields: list[str]


@strawberry.input
class UpdateProfileInput:
    display_name: str | None = strawberry.UNSET
    bio: str | None = strawberry.UNSET
    avatar_upload_id: strawberry.ID | None = None


@strawberry.type
class VisibilityPayload:
    success: bool
    visible_fields: list[str]


def _profile(user: User) -> OwnProfile:
    return OwnProfile(
        id=strawberry.ID(str(user.id)),
        display_name=user.display_name,
        bio=user.bio,
        avatar_url=f"/media/{user.avatar_media_id}" if user.avatar_media_id else None,
        visible_fields=list(user.public_profile_fields),
    )


def _session(ctx: RequestContext) -> Session:
    session = getattr(ctx.scope, "session", None)
    if not isinstance(session, Session):
        raise IntegrationError("Không kết nối được dữ liệu hồ sơ.")
    return session


def _owner(session: Session, user_id: int, *, lock: bool = False) -> User:
    stmt = select(User).where(User.id == user_id, User.is_active.is_(True))
    user = session.scalar(stmt.with_for_update() if lock else stmt)
    if user is None:
        raise AuthorizationError("Tài khoản không còn hoạt động.")
    return user


def _publish(session: Session, user: User, ctx: RequestContext) -> None:
    user.updated_at = ctx.clock.now()
    IdentityEvents.publish_user_profile_updated(
        session,
        user_id=user.id,
        display_name=user.display_name,
        avatar_media_id=user.avatar_media_id,
        cover_media_id=user.cover_media_id,
        avatar_url=_profile(user).avatar_url,
        public_profile_fields=user.public_profile_fields,
    )


@strawberry.type
class ProfileQuery:
    @strawberry.field
    def my_profile(self, info: Info[RequestContext, None]) -> OwnProfile:
        principal = require_principal(info.context)
        return _profile(_owner(_session(info.context), principal.user_id))


@strawberry.type
class ProfileMutation:
    @strawberry.mutation
    def update_profile(
        self, info: Info[RequestContext, None], input: UpdateProfileInput
    ) -> OwnProfile:
        ctx = info.context
        principal = require_principal(ctx)
        name = input.display_name
        if name is not strawberry.UNSET and (not name or not name.strip()):
            raise ValidationError("Vui lòng nhập tên hiển thị.")
        session = _session(ctx)

        def write() -> OwnProfile:
            user = _owner(session, principal.user_id, lock=True)
            if input.avatar_upload_id is not None:
                content_url = os.getenv("CONTENT_SERVICE_URL", "http://content:8000")
                with InternalClient(content_url, timeout_s=2.0) as client:
                    consumed = client.post(
                        "/internal/media/consume",
                        {
                            "uploadId": str(input.avatar_upload_id),
                            "ownerId": str(user.id),
                            "purpose": "AVATAR",
                        },
                        ctx=ctx,
                    )
                try:
                    user.avatar_media_id = UUID(consumed["mediaId"])
                except (KeyError, TypeError, ValueError, AttributeError) as exc:
                    raise IntegrationError("Dịch vụ ảnh trả về dữ liệu không hợp lệ.") from exc
            if isinstance(name, str):
                user.display_name = name.strip()
            if input.bio is not strawberry.UNSET:
                user.bio = (input.bio or "").strip() or None
            _publish(session, user, ctx)
            return _profile(user)

        return TransactionManager(session).run(write)

    @strawberry.mutation
    def set_profile_visibility(
        self, info: Info[RequestContext, None], fields: list[str]
    ) -> VisibilityPayload:
        ctx = info.context
        principal = require_principal(ctx)
        if not set(fields) <= _PUBLIC_FIELDS:
            raise ValidationError("Danh sách có trường không được công khai.")
        session = _session(ctx)

        def write() -> VisibilityPayload:
            user = _owner(session, principal.user_id, lock=True)
            user.public_profile_fields = list(dict.fromkeys(fields))
            _publish(session, user, ctx)
            return VisibilityPayload(success=True, visible_fields=list(user.public_profile_fields))

        return TransactionManager(session).run(write)
