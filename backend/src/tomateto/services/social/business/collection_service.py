"""Dịch vụ quản lý bộ sưu tập S9.2 (`CollectionService`)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tomateto.service_kit.errors import (
    UNAUTHENTICATED,
    AuthorizationError,
    FieldError,
    NotFoundError,
    ValidationError,
)
from tomateto.service_kit.pagination import (
    StubCursorCodec as CursorCodec,
)
from tomateto.service_kit.pagination import (
    StubPageRequest as PageRequest,
)
from tomateto.service_kit.policy import ResourceRef, WriteAction, WriteAuthorizationPolicy
from tomateto.service_kit.principal import Principal
from tomateto.service_kit.transaction import TransactionManager
from tomateto.services.social.business.block_filter import BlockFilter
from tomateto.services.social.business.post_gateway import SocialPostRepository
from tomateto.services.social.business.post_summary_builder import PostSummary, PostSummaryBuilder
from tomateto.services.social.dataaccess.collection_repository import (
    CollectionPage,
    CollectionRepository,
)
from tomateto.services.social.domain.collection import Collection
from tomateto.services.social.domain.collection_item import CollectionItem
from tomateto.services.social.events import SocialEvents

#: Thông điệp cố định khi cố xoá bộ mặc định (SPEC S9 mục 2.4).
DELETE_DEFAULT_COLLECTION_MESSAGE = "Không thể xoá bộ sưu tập mặc định."


@dataclass(frozen=True, slots=True)
class CollectionItemEntry:
    """Một phần tử trong trang `collectionItems`, kèm cursor `(added_at, post_id)`."""

    cursor: str
    post: PostSummary


@dataclass(frozen=True, slots=True)
class CollectionItemPage:
    """Trang bài viết trong bộ sưu tập đã tổng hợp thành `PostSummary`."""

    items: list[CollectionItemEntry]
    end_cursor: str | None
    has_next_page: bool


class CollectionService:
    """CRUD bộ sưu tập và truy vấn danh sách bộ / bài trong bộ."""

    def __init__(
        self,
        *,
        session: Session,
        transaction: TransactionManager,
        policy: WriteAuthorizationPolicy,
        collections: CollectionRepository,
        posts: SocialPostRepository,
        post_summary_builder: PostSummaryBuilder,
        block_filter: BlockFilter,
    ) -> None:
        self._session = session
        self._transaction = transaction
        self._policy = policy
        self._collections = collections
        self._posts = posts
        self._post_summary_builder = post_summary_builder
        self._block_filter = block_filter

    def create(self, name: str, principal: Principal | None) -> Collection:
        """Tạo bộ sưu tập thường (`is_default=false`) cho `principal`."""
        actor = self._require_authenticated(principal)
        self._policy.authorize_write(
            actor,
            WriteAction.COLLECTION,
            ResourceRef(resource_id=None, owner_id=actor.user_id),
        )
        cleaned = self._validate_name(name)
        if self._collections.exists_name(actor.user_id, cleaned):
            raise _duplicate_name_error()

        try:
            return self._transaction.run(lambda: self._collections.create(actor.user_id, cleaned))
        except IntegrityError as exc:
            raise _duplicate_name_error() from exc

    def rename(
        self,
        collection_id: int,
        name: str,
        principal: Principal | None,
    ) -> Collection:
        """Đổi tên bộ sưu tập của chủ; chặn đổi tên bộ mặc định."""
        actor = self._require_authenticated(principal)
        collection = self._require_owned_collection(collection_id, actor)
        if collection.is_default:
            raise AuthorizationError("Không thể đổi tên bộ sưu tập mặc định.")

        cleaned = self._validate_name(name)
        if self._collections.exists_name(actor.user_id, cleaned, exclude_id=collection.id):
            raise _duplicate_name_error()

        def _rename() -> Collection:
            self._collections.rename(collection.id, cleaned)
            self._session.refresh(collection)
            return collection

        try:
            return self._transaction.run(_rename)
        except IntegrityError as exc:
            raise _duplicate_name_error() from exc

    def delete(self, collection_id: int, principal: Principal | None) -> None:
        """Xoá bộ sưu tập thường của chủ và phát `PostSaved(saved=false)` cho bài hết lưu."""
        actor = self._require_authenticated(principal)
        collection = self._require_owned_collection(collection_id, actor)
        if collection.is_default:
            raise AuthorizationError(DELETE_DEFAULT_COLLECTION_MESSAGE)

        def _apply() -> None:
            post_ids = self._collections.list_post_ids_in_collection(collection.id)
            for pid in post_ids:
                self._collections.lock_user_post(actor.user_id, pid)
            authors = self._collections.find_author_ids(post_ids)
            self._collections.delete(collection.id)
            if not post_ids:
                return
            still_saved = self._collections.saved_by_user(actor.user_id, post_ids)
            for pid in post_ids:
                if pid in still_saved:
                    continue
                author_id = authors.get(pid)
                if author_id is not None:
                    SocialEvents.publish_post_saved(
                        self._session,
                        post_id=pid,
                        saver_id=actor.user_id,
                        author_id=author_id,
                        saved=False,
                    )

        self._transaction.run(_apply)

    def list_collections(
        self,
        principal: Principal | None,
        page: PageRequest,
    ) -> CollectionPage:
        """Liệt kê các bộ sưu tập của `principal`."""
        actor = self._require_authenticated(principal)
        return self._collections.list_by_user(actor.user_id, page)

    def list_collection_items(
        self,
        collection_id: int,
        page: PageRequest,
        principal: Principal | None,
    ) -> CollectionItemPage:
        """Danh sách bài trong bộ theo cursor `(added_at, post_id)`, dựng `PostSummary` 1 lượt."""
        actor = self._require_authenticated(principal)
        collection = self._collections.find_by_id(collection_id)
        if collection is None or collection.user_id != actor.user_id:
            raise NotFoundError("Không tìm thấy bộ sưu tập.")

        excluded = self._block_filter.for_viewer(actor.user_id)
        raw_page = self._collections.list_items(
            collection.id,
            page,
            viewer_id=actor.user_id,
            blocked_user_ids=tuple(excluded),
        )
        post_ids = [item.post_id for item in raw_page.items]
        views_by_id = self._posts.read(
            post_ids,
            actor.user_id,
            excluded_user_ids=excluded,
        )
        ordered = [
            (item, views_by_id[item.post_id])
            for item in raw_page.items
            if item.post_id in views_by_id
        ]
        summaries = self._post_summary_builder.build(
            actor.user_id,
            [view for _, view in ordered],
        )
        entries = [
            CollectionItemEntry(
                cursor=CursorCodec.encode(item.added_at, item.post_id),
                post=summary,
            )
            for (item, _), summary in zip(ordered, summaries, strict=True)
        ]
        return CollectionItemPage(
            items=entries,
            end_cursor=raw_page.end_cursor,
            has_next_page=raw_page.has_next_page,
        )

    def saved_collection(
        self,
        post_id: int,
        principal: Principal | None,
    ) -> Collection | None:
        """Trả bộ sưu tập của `principal` đang chứa `post_id` (ưu tiên bộ mặc định), hoặc `None`."""
        actor = self._require_authenticated(principal)
        stmt = (
            select(Collection)
            .join(CollectionItem, CollectionItem.collection_id == Collection.id)
            .where(
                Collection.user_id == actor.user_id,
                CollectionItem.post_id == post_id,
            )
            .order_by(Collection.is_default.desc(), CollectionItem.added_at.desc())
            .limit(1)
        )
        return self._session.scalar(stmt)

    def item_counts(self, collection_ids: list[int]) -> dict[int, int]:
        """Đếm số bài của nhiều bộ trong một truy vấn (dùng cho GraphQL `Collection.itemCount`)."""
        if not collection_ids:
            return {}
        rows = self._session.execute(
            select(CollectionItem.collection_id, func.count())
            .where(CollectionItem.collection_id.in_(collection_ids))
            .group_by(CollectionItem.collection_id)
        ).all()
        return {int(cid): int(total) for cid, total in rows}

    # --------------------------------------------------------------- helpers

    def _require_authenticated(self, principal: Principal | None) -> Principal:
        if principal is None:
            self._policy.authorize_write(None, WriteAction.COLLECTION)
            raise AuthorizationError(
                "Cần đăng nhập để thực hiện thao tác này.", code=UNAUTHENTICATED
            )
        return principal

    def _require_owned_collection(self, collection_id: int, actor: Principal) -> Collection:
        collection = self._collections.find_by_id(collection_id)
        if collection is None or collection.user_id != actor.user_id:
            raise NotFoundError("Không tìm thấy bộ sưu tập.")
        self._policy.authorize_write(
            actor,
            WriteAction.COLLECTION,
            ResourceRef(resource_id=collection.id, owner_id=collection.user_id),
        )
        return collection

    @staticmethod
    def _validate_name(name: str) -> str:
        cleaned = name.strip()
        if not cleaned:
            raise ValidationError(
                "Tên bộ sưu tập không được để trống.",
                field_errors=(
                    FieldError(
                        field="name",
                        code="REQUIRED",
                        message="Tên bộ sưu tập không được để trống.",
                    ),
                ),
            )
        if len(cleaned) > 100:
            raise ValidationError(
                "Tên bộ sưu tập tối đa 100 ký tự.",
                field_errors=(
                    FieldError(
                        field="name",
                        code="TOO_LONG",
                        message="Tên bộ sưu tập tối đa 100 ký tự.",
                    ),
                ),
            )
        return cleaned


def _duplicate_name_error() -> ValidationError:
    return ValidationError(
        "Tên bộ sưu tập đã tồn tại.",
        field_errors=(
            FieldError(field="name", code="DUPLICATE", message="Tên bộ sưu tập đã tồn tại."),
        ),
    )
