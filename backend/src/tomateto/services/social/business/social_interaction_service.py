"""Dịch vụ tương tác xã hội S9.1 / S9.2 (`set_like`, `save_post`, `remove_saved_post`).

Trong kiến trúc microservice Sprint A:
- `set_like` và `save_post` chỉ ghi dữ liệu Social + sự kiện `PostLiked`/`PostSaved`
  vào `outbox` trong cùng transaction (không ghi trực tiếp bảng `notifications`).
- Kiểm tra bài hiển thị qua Protocol `PostVisibility` (hoặc `SocialPostRepository`).
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.errors import UNAUTHENTICATED, AuthorizationError, NotFoundError
from tomateto.service_kit.flow_trace import trace_step
from tomateto.service_kit.policy import ResourceRef, WriteAction, WriteAuthorizationPolicy
from tomateto.service_kit.principal import Principal
from tomateto.service_kit.transaction import TransactionManager
from tomateto.services.social.business.block_filter import BlockFilter
from tomateto.services.social.business.post_gateway import SocialPostRepository
from tomateto.services.social.contracts import PostVisibility
from tomateto.services.social.dataaccess.collection_repository import CollectionRepository
from tomateto.services.social.dataaccess.like_repository import LikeRepository
from tomateto.services.social.events import SocialEvents


@dataclass(frozen=True, slots=True)
class LikeStateData:
    """Kết quả trả về của `set_like`."""

    post_id: int
    liked: bool
    like_count: int


@dataclass(frozen=True, slots=True)
class SaveStateData:
    """Kết quả trả về của `save_post` / `remove_saved_post`."""

    saved: bool
    collection_id: int | None


class SocialInteractionService:
    """Nghiệp vụ thích và lưu/bỏ lưu bài viết."""

    def __init__(
        self,
        *,
        session: Session,
        transaction: TransactionManager,
        policy: WriteAuthorizationPolicy,
        likes: LikeRepository,
        collections: CollectionRepository,
        block_filter: BlockFilter,
        clock: Clock,
        post_visibility: PostVisibility | None = None,
        posts: SocialPostRepository | None = None,
    ) -> None:
        self._session = session
        self._transaction = transaction
        self._policy = policy
        self._post_visibility: PostVisibility = (
            post_visibility or posts or SocialPostRepository(session)
        )
        self._likes = likes
        self._collections = collections
        self._block_filter = block_filter
        self._clock = clock

    def set_like(
        self,
        post_id: int,
        liked: bool,
        principal: Principal | None,
        *,
        request_id: str | None = None,
    ) -> LikeStateData:
        """Đặt trạng thái thích của `principal` trên `post_id` và ghi `PostLiked` vào outbox."""
        self._policy.authorize_write(principal, WriteAction.LIKE)
        if principal is None:
            raise AuthorizationError(
                "Cần đăng nhập để thực hiện thao tác này.", code=UNAUTHENTICATED
            )

        excluded = self._block_filter.for_viewer(principal.user_id)
        post = self._post_visibility.find_visible(
            post_id,
            principal.user_id,
            excluded_user_ids=excluded,
        )
        if post is None:
            raise NotFoundError("Bài viết không tồn tại hoặc không khả dụng.")

        def _apply() -> None:
            changed = self._likes.set_state(principal.user_id, post.post_id, liked)
            if changed:
                event = SocialEvents.publish_post_liked(
                    self._session,
                    post_id=post.post_id,
                    liker_id=principal.user_id,
                    author_id=post.author_id,
                    liked=liked,
                )
                if event is not None:
                    self._transaction.after_commit(
                        lambda: trace_step(
                            "social.committed", request_id=request_id, event_id=event.id
                        )
                    )

        self._transaction.run(_apply)
        like_count = self._likes.count_by_post(post.post_id)
        return LikeStateData(post_id=post.post_id, liked=liked, like_count=like_count)

    def save_post(
        self,
        post_id: int,
        collection_id: int | None,
        principal: Principal | None,
    ) -> SaveStateData:
        """Lưu bài vào bộ chỉ định hoặc bộ mặc định "Đã lưu" và ghi `PostSaved` vào outbox."""
        if principal is None:
            self._policy.authorize_write(None, WriteAction.SAVE)
            raise AuthorizationError(
                "Cần đăng nhập để thực hiện thao tác này.", code=UNAUTHENTICATED
            )

        excluded = self._block_filter.for_viewer(principal.user_id)
        post = self._post_visibility.find_visible(
            post_id,
            principal.user_id,
            excluded_user_ids=excluded,
        )
        if post is None:
            raise NotFoundError("Bài viết không tồn tại hoặc không khả dụng.")

        if collection_id is not None:
            collection = self._collections.find_by_id(collection_id)
            if collection is None or collection.user_id != principal.user_id:
                raise NotFoundError("Không tìm thấy bộ sưu tập.")
            self._policy.authorize_write(
                principal,
                WriteAction.SAVE,
                ResourceRef(resource_id=collection.id, owner_id=collection.user_id),
            )
            target_id = collection.id

            def _save_to_custom() -> None:
                self._collections.lock_user_post(principal.user_id, post.post_id)
                was_saved = self._collections.is_post_saved_by_user(principal.user_id, post.post_id)
                if self._collections.add_item(target_id, post.post_id) and not was_saved:
                    SocialEvents.publish_post_saved(
                        self._session,
                        post_id=post.post_id,
                        saver_id=principal.user_id,
                        author_id=post.author_id,
                        saved=True,
                    )

            self._transaction.run(_save_to_custom)
            return SaveStateData(saved=True, collection_id=target_id)

        def _save_to_default() -> int:
            default_collection = self._collections.find_default(principal.user_id)
            if default_collection is None:
                try:
                    with self._session.begin_nested():
                        default_collection = self._collections.create_default(principal.user_id)
                except IntegrityError:
                    default_collection = self._collections.find_default(principal.user_id)
                    if default_collection is None:
                        raise
            self._policy.authorize_write(
                principal,
                WriteAction.SAVE,
                ResourceRef(
                    resource_id=default_collection.id,
                    owner_id=default_collection.user_id,
                ),
            )
            self._collections.lock_user_post(principal.user_id, post.post_id)
            was_saved = self._collections.is_post_saved_by_user(principal.user_id, post.post_id)
            if self._collections.add_item(default_collection.id, post.post_id) and not was_saved:
                SocialEvents.publish_post_saved(
                    self._session,
                    post_id=post.post_id,
                    saver_id=principal.user_id,
                    author_id=post.author_id,
                    saved=True,
                )
            return default_collection.id

        resolved_collection_id = self._transaction.run(_save_to_default)
        return SaveStateData(saved=True, collection_id=resolved_collection_id)

    def remove_saved_post(
        self,
        post_id: int,
        collection_id: int | None,
        principal: Principal | None,
    ) -> SaveStateData:
        """Bỏ lưu bài khỏi bộ chỉ định hoặc chỉ bộ mặc định khi thiếu `collection_id` (O12)."""
        if principal is None:
            self._policy.authorize_write(None, WriteAction.SAVE)
            raise AuthorizationError(
                "Cần đăng nhập để thực hiện thao tác này.", code=UNAUTHENTICATED
            )

        if collection_id is not None:
            collection = self._collections.find_by_id(collection_id)
            if collection is None or collection.user_id != principal.user_id:
                raise NotFoundError("Không tìm thấy bộ sưu tập.")
            self._policy.authorize_write(
                principal,
                WriteAction.SAVE,
                ResourceRef(resource_id=collection.id, owner_id=collection.user_id),
            )
            target_id = collection.id
            self._remove_and_emit_if_unsaved(principal.user_id, target_id, post_id)
            return SaveStateData(saved=False, collection_id=target_id)

        default_collection = self._collections.find_default(principal.user_id)
        if default_collection is None:
            return SaveStateData(saved=False, collection_id=None)

        self._policy.authorize_write(
            principal,
            WriteAction.SAVE,
            ResourceRef(
                resource_id=default_collection.id,
                owner_id=default_collection.user_id,
            ),
        )
        default_id = default_collection.id
        self._remove_and_emit_if_unsaved(principal.user_id, default_id, post_id)
        return SaveStateData(saved=False, collection_id=default_id)

    def _remove_and_emit_if_unsaved(self, viewer_id: int, collection_id: int, post_id: int) -> None:
        def _apply() -> None:
            self._collections.lock_user_post(viewer_id, post_id)
            was_saved = self._collections.is_post_saved_by_user(viewer_id, post_id)
            self._collections.remove_item(collection_id, post_id)
            if not was_saved:
                return
            if self._collections.is_post_saved_by_user(viewer_id, post_id):
                return
            authors = self._collections.find_author_ids([post_id])
            author_id = authors.get(post_id)
            if author_id is None:
                visible = self._post_visibility.find_visible(
                    post_id, viewer_id, excluded_user_ids=frozenset()
                )
                author_id = visible.author_id if visible is not None else None
            if author_id is not None:
                SocialEvents.publish_post_saved(
                    self._session,
                    post_id=post_id,
                    saver_id=viewer_id,
                    author_id=author_id,
                    saved=False,
                )

        self._transaction.run(_apply)
