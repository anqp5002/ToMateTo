"""Truy vấn hồ sơ và bài hiển thị của tác giả."""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from tomateto.business.post.post_gateway import SocialPostRepository
from tomateto.business.post.post_summary_builder import PostSummary, PostSummaryBuilder
from tomateto.business.social.block_filter import BlockFilter
from tomateto.dataaccess.social.block_repository import BlockRepository
from tomateto.dataaccess.social.follow_repository import FollowRepository
from tomateto.domain.identity.user import User
from tomateto.domain.value.principal import Principal
from tomateto.service_kit.domain_errors import NotFoundError
from tomateto.service_kit.legacy_pagination import PageRequest


@dataclass(frozen=True, slots=True)
class ProfileData:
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
    items: list[PostSummary]
    end_cursor: str | None
    has_next_page: bool


class ProfileQueryService:
    def __init__(self, session: Session, block_filter: BlockFilter | None = None) -> None:
        self._session = session
        self._blocks = block_filter or BlockFilter(BlockRepository(session))
        self._posts = SocialPostRepository(session)
        self._builder = PostSummaryBuilder(session)
        self._follows = FollowRepository(session)

    def _user(self, user_id: int, viewer: Principal | None) -> User:
        viewer_id = viewer.user_id if viewer else None
        if self._blocks.is_blocked(viewer_id, user_id):
            raise NotFoundError("Không tìm thấy hồ sơ.")
        user = self._session.get(User, user_id)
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
            None,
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
