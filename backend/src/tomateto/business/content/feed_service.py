"""Feed query service bridges S8/S10 records with BE's versioned opaque cursor contract."""

from collections.abc import Collection

from sqlalchemy.orm import Session

from tomateto.business.content.contracts import invalid, validate_bigint
from tomateto.dataaccess.content.post_projection import PostProjection, PostView
from tomateto.dataaccess.content.post_repo import PostRepository
from tomateto.dataaccess.content.snapshot_feed import SnapshotFeedReader
from tomateto.domain.content.paging import PostCursor
from tomateto.shared.exceptions import DomainError
from tomateto.shared.identity import Principal
from tomateto.shared.pagination import (
    CursorCodec,
    Edge,
    LatestCursor,
    PageRequest,
    RepositoryPage,
    TrendingCursor,
)


class FeedQueryService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.codec = CursorCodec()

    def latest(
        self,
        page: PageRequest,
        principal: Principal | None,
        author_id: int | None = None,
        *,
        excluded_user_ids: Collection[int] = (),
    ) -> RepositoryPage[PostView]:
        viewer = principal.user_id if principal else None
        scope = f"content:{author_id}:{viewer}"
        after_time, after_id = None, None
        if page.after:
            cursor = self.codec.decode(page.after, "LATEST", scope=scope)
            if not isinstance(cursor, LatestCursor) or cursor.item_id <= 0:
                raise invalid("page.after", "CURSOR_INVALID")
            after_time, after_id = cursor.created_at, cursor.item_id
        projection = PostProjection(self.session)
        items, has_next_page = projection.list_latest_ids(
            page.first,
            viewer,
            author_id=author_id,
            after_time=after_time,
            after_id=after_id,
            excluded_user_ids=excluded_user_ids,
        )
        if not items:
            return RepositoryPage([], False)
        views = projection.read([post_id for post_id, _ in items], viewer)
        return RepositoryPage(
            [
                Edge(
                    self.codec.encode_latest(created_at, post_id, scope=scope),
                    views[post_id],
                )
                for post_id, created_at in items
                if post_id in views
            ],
            has_next_page,
        )

    def get_post(self, post_id: int, principal: Principal | None) -> PostView:
        validate_bigint(post_id, "id")
        record = PostRepository(self.session).find_by_id(post_id)
        if record is None:
            raise DomainError("NOT_FOUND")
        viewer = principal.user_id if principal else None
        view = PostProjection(self.session).read([post_id], viewer).get(post_id)
        if view is None:
            raise DomainError("NOT_AVAILABLE")
        return view

    def my_posts(self, page: PageRequest, principal: Principal | None) -> RepositoryPage[PostView]:
        if principal is None:
            raise DomainError("UNAUTHENTICATED")
        scope = f"my-posts:{principal.user_id}"
        after = None
        if page.after:
            key = self.codec.decode(page.after, "LATEST", scope=scope)
            if not isinstance(key, LatestCursor):
                raise invalid("page.after", "CURSOR_INVALID")
            after = PostCursor(key.created_at, key.item_id)
        projection = PostProjection(self.session)
        rows = projection.owned_ids(principal.user_id, page.first, after)
        if not rows:
            return RepositoryPage([], False)
        views = projection.read(
            [r.id for r in rows[: page.first]], principal.user_id, own_hidden=True
        )
        return RepositoryPage(
            [
                Edge(self.codec.encode_latest(r.created_at, r.id, scope=scope), views[r.id])
                for r in rows[: page.first]
                if r.id in views
            ],
            len(rows) > page.first,
        )

    def trending(
        self,
        page: PageRequest,
        principal: Principal | None,
        *,
        excluded_user_ids: Collection[int] = (),
    ) -> RepositoryPage[PostView]:
        viewer = principal.user_id if principal else None
        scope = f"trending-posts:{viewer}"
        reader = SnapshotFeedReader(self.session)
        run_id: int | None
        after = None
        if page.after:
            key = self.codec.decode(page.after, "TRENDING", scope=scope)
            if not isinstance(key, TrendingCursor) or key.target_id <= 0:
                raise invalid("page.after", "CURSOR_INVALID")
            after, run_id = key, key.run_id
            if not reader.exists(run_id):
                raise invalid("page.after", "CURSOR_INVALID")
        else:
            run_id = reader.latest_run()
        if run_id is None:
            return RepositoryPage([], False)
        scored = reader.page(run_id, viewer, page.first, after, excluded_user_ids=excluded_user_ids)
        if not scored:
            return RepositoryPage([], False)
        views = PostProjection(self.session).read([r.post_id for r in scored[: page.first]], viewer)
        return RepositoryPage(
            [
                Edge(
                    self.codec.encode_trending(run_id, r.score, r.post_id, scope=scope),
                    views[r.post_id],
                )
                for r in scored[: page.first]
                if r.post_id in views
            ],
            len(scored) > page.first,
        )
