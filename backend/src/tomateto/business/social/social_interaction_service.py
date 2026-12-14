"""Dịch vụ tương tác xã hội S9.1 / S9.2 (`set_like`, `save_post`, `remove_saved_post`).

Theo SPEC S9 mục 2.4 và CHI_TIET_LEAD_4.3_SOCIAL (WP43-S9.1, WP43-S9.2):
- `set_like` là lệnh đặt trạng thái idempotent; ghi T12 `likes` và thông báo T17
  `LIKE` nằm chung một transaction; không tự thông báo; không gửi push.
- Bài ẩn (`is_hidden = true`) hoặc tác giả bị chặn → `NOT_FOUND` (không lộ `FORBIDDEN`).
- `save_post` thiếu `collection_id` → tự dùng bộ mặc định (chưa có thì `create_default`).
- `remove_saved_post` thiếu `collection_id` → chỉ bỏ khỏi bộ mặc định (Giả thuyết O12).
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tomateto.business.policy.write_authorization_policy import WriteAuthorizationPolicy
from tomateto.business.post.post_gateway import SocialPostRepository
from tomateto.business.social.block_filter import BlockFilter
from tomateto.dataaccess.social.collection_repository import CollectionRepository
from tomateto.dataaccess.social.like_repository import LikeRepository
from tomateto.dataaccess.social.notification_repository import NotificationRepository
from tomateto.domain.enum.write_action import WriteAction
from tomateto.domain.social.notification import Notification, NotificationType
from tomateto.domain.value.principal import Principal
from tomateto.domain.value.resource_ref import ResourceRef
from tomateto.service_kit.clock import Clock
from tomateto.service_kit.domain_errors import UNAUTHENTICATED, AuthorizationError, NotFoundError
from tomateto.service_kit.transaction import TransactionManager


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
        posts: SocialPostRepository,
        likes: LikeRepository,
        notifications: NotificationRepository,
        collections: CollectionRepository,
        block_filter: BlockFilter,
        clock: Clock,
    ) -> None:
        self._session = session
        self._transaction = transaction
        self._policy = policy
        self._posts = posts
        self._likes = likes
        self._notifications = notifications
        self._collections = collections
        self._block_filter = block_filter
        self._clock = clock

    def set_like(
        self,
        post_id: int,
        liked: bool,
        principal: Principal | None,
    ) -> LikeStateData:
        """Đặt trạng thái thích của `principal` trên `post_id` (5 bước S9.1)."""
        self._policy.authorize_write(principal, WriteAction.LIKE)
        if principal is None:  # policy đã ném; nhánh này chỉ để thu hẹp kiểu
            raise AuthorizationError(
                "Cần đăng nhập để thực hiện thao tác này.", code=UNAUTHENTICATED
            )

        excluded = self._block_filter.for_viewer(principal.user_id)
        post = self._posts.find_viewable(
            post_id,
            principal.user_id,
            excluded_user_ids=excluded,
        )
        if post is None:
            raise NotFoundError("Bài viết không tồn tại hoặc không khả dụng.")

        def _apply() -> None:
            changed = self._likes.set_state(principal.user_id, post.id, liked)
            if changed and liked and principal.user_id != post.user_id:
                self._notifications.save(
                    Notification(
                        user_id=post.user_id,
                        actor_id=principal.user_id,
                        post_id=post.id,
                        type=NotificationType.LIKE,
                        created_at=self._clock.now(),
                    )
                )

        self._transaction.run(_apply)
        like_count = self._likes.count_by_post(post.id)
        return LikeStateData(post_id=post.id, liked=liked, like_count=like_count)

    def save_post(
        self,
        post_id: int,
        collection_id: int | None,
        principal: Principal | None,
    ) -> SaveStateData:
        """Lưu bài vào bộ chỉ định hoặc bộ mặc định "Đã lưu" (no-op nếu đã lưu)."""
        if principal is None:
            self._policy.authorize_write(None, WriteAction.SAVE)
            raise AuthorizationError(
                "Cần đăng nhập để thực hiện thao tác này.", code=UNAUTHENTICATED
            )  # pragma: no cover

        excluded = self._block_filter.for_viewer(principal.user_id)
        post = self._posts.find_viewable(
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
            self._transaction.run(lambda: self._collections.add_item(target_id, post.id))
            return SaveStateData(saved=True, collection_id=target_id)

        def _save_to_default() -> int:
            default_collection = self._collections.find_default(principal.user_id)
            if default_collection is None:
                try:
                    with self._session.begin_nested():
                        default_collection = self._collections.create_default(principal.user_id)
                except IntegrityError:
                    default_collection = self._collections.find_default(principal.user_id)
                    if default_collection is None:  # pragma: no cover
                        raise
            self._policy.authorize_write(
                principal,
                WriteAction.SAVE,
                ResourceRef(
                    resource_id=default_collection.id,
                    owner_id=default_collection.user_id,
                ),
            )
            self._collections.add_item(default_collection.id, post.id)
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
            )  # pragma: no cover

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
            self._transaction.run(lambda: self._collections.remove_item(target_id, post_id))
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
        self._transaction.run(lambda: self._collections.remove_item(default_id, post_id))
        return SaveStateData(saved=False, collection_id=default_id)
