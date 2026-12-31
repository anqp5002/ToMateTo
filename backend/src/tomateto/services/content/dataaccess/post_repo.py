from collections.abc import Collection
from pathlib import Path

from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.orm import Session

from tomateto.dataaccess.schema import dishes, post_images, posts
from tomateto.services.content.contracts import BlockLookup, ViewerStateLookup
from tomateto.services.content.dataaccess.common import snapshot, values
from tomateto.services.content.domain.paging import FeedItem, PageRequest, PageResult, PostCursor
from tomateto.services.content.domain.records import PostImageRecord, PostRecord

FEED_SQL = Path(__file__).with_name("sql").joinpath("feed_latest.sql").read_text(encoding="utf-8")


class PostRepository:
    def __init__(
        self,
        session: Session,
        *,
        block_lookup: BlockLookup | None = None,
        viewer_state_lookup: ViewerStateLookup | None = None,
    ) -> None:
        self.session = session
        self._block_lookup = block_lookup
        self._viewer_state_lookup = viewer_state_lookup

    def find_by_id(self, post_id: int, for_update: bool = False) -> PostRecord | None:
        statement = select(posts).where(posts.c.id == post_id)
        if for_update:
            statement = statement.with_for_update()
        row = self.session.execute(statement).mappings().first()
        return snapshot(PostRecord, row) if row else None

    def find_many_by_ids(self, post_ids: list[int]) -> dict[int, PostRecord]:
        if not post_ids:
            return {}
        rows = self.session.execute(select(posts).where(posts.c.id.in_(post_ids))).mappings().all()
        return {int(row["id"]): snapshot(PostRecord, row) for row in rows}

    def find_taste_sources(self, post_ids: list[int]) -> dict[int, tuple[PostRecord, str]]:
        if not post_ids:
            return {}
        stmt = (
            select(posts, dishes.c.name.label("_dish_name"))
            .join(dishes, dishes.c.id == posts.c.dish_id)
            .where(posts.c.id.in_(post_ids))
        )
        rows = self.session.execute(stmt).mappings().all()
        result: dict[int, tuple[PostRecord, str]] = {}
        for row in rows:
            data = dict(row)
            dish_name = str(data.pop("_dish_name"))
            record = snapshot(PostRecord, data)
            result[record.id] = (record, dish_name)
        return result

    def find_viewable(
        self,
        post_id: int,
        viewer_id: int | None,
        *,
        excluded_user_ids: Collection[int] | None = None,
    ) -> PostRecord | None:
        if excluded_user_ids is not None:
            excluded = set(excluded_user_ids)
        elif viewer_id is not None and self._block_lookup is not None:
            excluded = set(self._block_lookup.for_viewer(viewer_id))
        else:
            excluded = set()

        statement = select(posts).where(
            posts.c.id == post_id,
            posts.c.is_hidden.is_(False),
        )
        if excluded:
            statement = statement.where(posts.c.user_id.notin_(excluded))
        row = self.session.execute(statement).mappings().first()
        return snapshot(PostRecord, row) if row else None

    def save(self, post: PostRecord) -> PostRecord:
        row = (
            self.session.execute(insert(posts).values(**values(post)).returning(posts))
            .mappings()
            .one()
        )
        return snapshot(PostRecord, row)

    def update(self, post: PostRecord) -> PostRecord:
        row = (
            self.session.execute(
                update(posts)
                .where(posts.c.id == post.id)
                .values(**values(post, include_id=False))
                .returning(posts)
            )
            .mappings()
            .one()
        )
        return snapshot(PostRecord, row)

    def delete(self, post_id: int) -> None:
        # Caller must authorize, lock, detach assets and enqueue jobs in the same transaction.
        self.session.execute(delete(posts).where(posts.c.id == post_id))

    def replace_images(self, post_id: int, images: list[PostImageRecord]) -> None:
        if any(image.post_id != post_id for image in images):
            raise ValueError("Image belongs to a different post")
        self.session.execute(delete(post_images).where(post_images.c.post_id == post_id))
        if images:
            self.session.execute(insert(post_images), [values(i, include_id=False) for i in images])

    def _page(
        self,
        page: PageRequest,
        viewer_id: int | None,
        author_id: int | None = None,
        blocked_user_ids: list[int] | None = None,
    ) -> PageResult:
        after = page.after
        excluded_set: set[int] = set()
        if viewer_id is not None:
            if blocked_user_ids:
                excluded_set.update(blocked_user_ids)
            if self._block_lookup is not None:
                excluded_set.update(self._block_lookup.for_viewer(viewer_id))
        excluded = sorted(excluded_set)

        rows = list(
            self.session.execute(
                text(FEED_SQL),
                {
                    "viewer_id": viewer_id,
                    "first": page.effective_first,
                    "after_time": after.created_at if after else None,
                    "after_id": after.id if after else None,
                    "author_id": author_id,
                    "blocked_user_ids": excluded,
                },
            ).mappings()
        )
        page_rows = rows[: page.effective_first]
        states = (
            self._viewer_state_lookup.batch_get(
                [int(row["id"]) for row in page_rows], viewer_id=viewer_id
            )
            if page_rows and self._viewer_state_lookup is not None
            else {}
        )
        items = tuple(
            FeedItem(
                id=int(row["id"]),
                user_id=int(row["user_id"]),
                dish_id=int(row["dish_id"]),
                dish_name=str(row["dish_name"]),
                caption=row["caption"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                like_count=(
                    states[int(row["id"])].like_count
                    if int(row["id"]) in states
                    else int(row["like_count"])
                ),
                is_liked=(
                    states[int(row["id"])].is_liked
                    if int(row["id"]) in states
                    else (None if viewer_id is None else False)
                ),
                is_saved=(
                    states[int(row["id"])].is_saved
                    if int(row["id"]) in states
                    else (None if viewer_id is None else False)
                ),
                images=tuple(row["images"]),
            )
            for row in page_rows
        )
        cursor = PostCursor(items[-1].created_at, items[-1].id) if items else None
        return PageResult(items, len(rows) > page.effective_first, cursor)

    def list_feed(
        self,
        mode: str,
        page: PageRequest,
        viewer_id: int | None = None,
        blocked_user_ids: list[int] | None = None,
    ) -> PageResult:
        if mode != "LATEST":
            raise NotImplementedError("TRENDING is the S10 discovery integration")
        return self._page(page, viewer_id, blocked_user_ids=blocked_user_ids)

    def list_by_author(
        self,
        author_id: int,
        page: PageRequest,
        viewer_id: int | None = None,
        *,
        excluded_user_ids: Collection[int] | None = None,
    ) -> PageResult:
        if excluded_user_ids is not None:
            excluded = set(excluded_user_ids)
        elif viewer_id is not None and self._block_lookup is not None:
            excluded = set(self._block_lookup.for_viewer(viewer_id))
        else:
            excluded = set()
        if author_id in excluded:
            return PageResult((), False, None)
        return self._page(page, viewer_id, author_id, blocked_user_ids=list(excluded))

    def count_visible_by_author(self, author_id: int) -> int:
        count = self.session.execute(
            select(func.count())
            .select_from(posts)
            .where(posts.c.user_id == author_id, posts.c.is_hidden.is_(False))
        ).scalar_one()
        return int(count)
