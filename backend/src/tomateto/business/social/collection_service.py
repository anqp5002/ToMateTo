"""Dịch vụ quản lý bộ sưu tập S9.2 (`CollectionService`).

Theo SPEC S9 mục 2.4 và CHI_TIET_LEAD_4.3_SOCIAL (WP43-S9.2):
- `create`: cắt khoảng trắng, không rỗng, không trùng tên chuẩn hoá
  → `VALIDATION_FAILED · DUPLICATE`.
- `rename` / `delete`: bộ người khác → `NOT_FOUND`; bộ mặc định → `FORBIDDEN`
  (chuỗi cố định khi xoá: `"Không thể xoá bộ sưu tập mặc định."`).
- `list_collection_items`: phân trang theo cursor `(added_at, post_id)`, lọc bài ẩn
  và người bị chặn, dựng `PostSummary` một lần cho cả trang bằng `PostSummaryBuilder`.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tomateto.business.policy.write_authorization_policy import WriteAuthorizationPolicy
from tomateto.business.post.post_gateway import SocialPostRepository
from tomateto.business.post.post_summary_builder import PostSummary, PostSummaryBuilder
from tomateto.business.social.block_filter import BlockFilter
from tomateto.dataaccess.social.collection_repository import CollectionPage, CollectionRepository
from tomateto.domain.enum.write_action import WriteAction
from tomateto.domain.social.collection import Collection
from tomateto.domain.social.collection_item import CollectionItem
from tomateto.domain.value.principal import Principal
from tomateto.domain.value.resource_ref import ResourceRef
from tomateto.service_kit.domain_errors import (
    AuthorizationError,
    FieldError,
    NotFoundError,
    ValidationError,
)
from tomateto.service_kit.legacy_pagination import CursorCodec, PageRequest
from tomateto.service_kit.transaction import TransactionManager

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
        """Xoá bộ sưu tập thường của chủ; chặn xoá bộ mặc định."""
        actor = self._require_authenticated(principal)
        collection = self._require_owned_collection(collection_id, actor)
        if collection.is_default:
            raise AuthorizationError(DELETE_DEFAULT_COLLECTION_MESSAGE)
        self._transaction.run(lambda: self._collections.delete(collection.id))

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
            raise AssertionError("unreachable")  # pragma: no cover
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
        return cleaned


def _duplicate_name_error() -> ValidationError:
    return ValidationError(
        "Tên bộ sưu tập đã tồn tại.",
        field_errors=(
            FieldError(
                field="name",
                code="DUPLICATE",
                message="Tên bộ sưu tập đã tồn tại.",
            ),
        ),
    )
