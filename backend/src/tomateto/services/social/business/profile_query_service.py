"""Truy vấn hồ sơ và bài hiển thị của tác giả qua `UserProfileLookup` và `author_posts`."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from tomateto.service_kit.errors import IntegrationError, NotFoundError
from tomateto.service_kit.pagination import StubPageRequest as PageRequest
from tomateto.service_kit.principal import Principal
from tomateto.services.social.business.block_filter import BlockFilter
from tomateto.services.social.business.post_gateway import SocialPostRepository
from tomateto.services.social.business.post_summary_builder import PostSummary, PostSummaryBuilder
from tomateto.services.social.contracts import PostCardsLookup, UserProfile, UserProfileLookup
from tomateto.services.social.dataaccess.block_repository import BlockRepository
from tomateto.services.social.dataaccess.follow_repository import FollowRepository


@dataclass(frozen=True, slots=True)
class ProfileData:
    """Profile payload returned by `profile(userId)`."""

    id: int
    username: str | None
    display_name: str | None
    bio: str | None
    avatar_url: str | None
    visible_fields: list[str]
    post_count: int | None
    follower_count: int | None
    following_count: int | None
    is_following: bool | None


@dataclass(frozen=True, slots=True)
class PostSummaryPage:
    """Paginated `PostSummary` connection DTO."""

    items: list[PostSummary]
    end_cursor: str | None
    has_next_page: bool


class ProfileQueryService:
    """Query author profile and posts using Social's read models and injected adapters."""

    def __init__(
        self,
        session: Session,
        block_filter: BlockFilter | None = None,
        *,
        profiles: UserProfileLookup | None = None,
        post_cards: PostCardsLookup | None = None,
    ) -> None:
        self._session = session
        self._blocks = block_filter or BlockFilter(BlockRepository(session))
        self._profiles = profiles
        self._posts = SocialPostRepository(
            session,
            post_cards=post_cards,
            profiles=profiles,
        )
        self._builder = PostSummaryBuilder(session, profiles=profiles, post_cards=post_cards)
        self._follows = FollowRepository(session)

    def _user(self, user_id: int, viewer: Principal | None) -> UserProfile:
        viewer_id = viewer.user_id if viewer else None
        if self._blocks.is_blocked(viewer_id, user_id):
            raise NotFoundError("Không tìm thấy hồ sơ.")
        if self._profiles is None:
            raise IntegrationError("Dịch vụ hồ sơ tạm thời chưa sẵn sàng.")
        user = self._profiles.get_profiles([user_id]).get(user_id)
        if user is None or not user.is_active:
            raise NotFoundError("Không tìm thấy hồ sơ.")
        return user

    def profile(self, user_id: int, viewer: Principal | None) -> ProfileData:
        user = self._user(user_id, viewer)
        owner = viewer is not None and viewer.user_id == user_id
        fields = list(user.public_profile_fields)
        counts = self._follows.counts(user_id)
        following = (
            self._follows.is_following(viewer.user_id, user_id) if viewer and not owner else None
        )
        return ProfileData(
            user.id,
            user.username,
            user.display_name if owner or "displayName" in fields else None,
            user.bio if owner or "bio" in fields else None,
            user.avatar_url if owner or "avatarUrl" in fields else None,
            fields,
            self._posts.count_visible_by_author(user_id),
            counts.followers,
            counts.following,
            following,
        )

    def profile_posts(
        self, user_id: int, page: PageRequest, viewer: Principal | None
    ) -> PostSummaryPage:
        self._user(user_id, viewer)
        viewer_id = viewer.user_id if viewer else None
        excluded = self._blocks.for_viewer(viewer_id)
        rows = self._posts.list_by_author(user_id, page, viewer_id, excluded_user_ids=excluded)
        views = self._posts.read(rows.post_ids, viewer_id, excluded_user_ids=excluded)
        ordered = [views[post_id] for post_id in rows.post_ids if post_id in views]
        return PostSummaryPage(
            self._builder.build(viewer_id, ordered), rows.end_cursor, rows.has_next_page
        )
