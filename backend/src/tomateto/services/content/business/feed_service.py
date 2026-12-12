"""Feed query service bridges S8/S10 records with BE's versioned opaque cursor contract."""

import time
from collections.abc import Collection

from sqlalchemy.orm import Session

from tomateto.service_kit.errors import IntegrationError
from tomateto.service_kit.errors import SharedDomainError as DomainError
from tomateto.service_kit.errors import SharedIntegrationError as SharedIntegrationError
from tomateto.service_kit.pagination import (
    CursorCodec,
    Edge,
    LatestCursor,
    PageRequest,
    RepositoryPage,
    TrendingCursor,
)
from tomateto.service_kit.principal import ContentPrincipal as Principal
from tomateto.services.content.business.contracts import invalid, validate_bigint
from tomateto.services.content.contracts import (
    AuthorLookup,
    BlockLookup,
    TrendingLookup,
    ViewerStateLookup,
)
from tomateto.services.content.dataaccess.post_projection import PostProjection, PostView
from tomateto.services.content.dataaccess.post_repo import PostRepository
from tomateto.services.content.domain.paging import PostCursor


class FeedQueryService:
    def __init__(
        self,
        session: Session,
        *,
        author_lookup: AuthorLookup | None = None,
        viewer_state_lookup: ViewerStateLookup | None = None,
        block_lookup: BlockLookup | None = None,
        trending_lookup: TrendingLookup | None = None,
        trending_timeout_s: float = 0.3,
    ) -> None:
        self.session = session
        self.codec = CursorCodec()
        self._author_lookup = author_lookup
        self._viewer_state_lookup = viewer_state_lookup
        self._block_lookup = block_lookup
        self._trending_lookup = trending_lookup
        self._trending_timeout_s = trending_timeout_s

    def _projection(self) -> PostProjection:
        return PostProjection(
            self.session,
            author_lookup=self._author_lookup,
            viewer_state_lookup=self._viewer_state_lookup,
            block_lookup=self._block_lookup,
        )

    def _resolve_excluded(
        self, viewer: int | None, excluded_user_ids: Collection[int] | None
    ) -> Collection[int]:
        if excluded_user_ids is not None:
            return excluded_user_ids
        if viewer is not None and self._block_lookup is not None:
            return self._block_lookup.for_viewer(viewer)
        return ()

    def latest(
        self,
        page: PageRequest,
        principal: Principal | None,
        author_id: int | None = None,
        *,
        excluded_user_ids: Collection[int] | None = None,
    ) -> RepositoryPage[PostView]:
        viewer = principal.user_id if principal else None
        scope = f"content:{author_id}:{viewer}"
        after_time, after_id = None, None
        if page.after:
            cursor = self.codec.decode(page.after, "LATEST", scope=scope)
            if not isinstance(cursor, LatestCursor) or cursor.item_id <= 0:
                raise invalid("page.after", "CURSOR_INVALID")
            after_time, after_id = cursor.created_at, cursor.item_id
        excluded = self._resolve_excluded(viewer, excluded_user_ids)
        projection = self._projection()
        items, has_next_page = projection.list_latest_ids(
            page.first,
            viewer,
            author_id=author_id,
            after_time=after_time,
            after_id=after_id,
            excluded_user_ids=excluded,
        )
        if not items:
            return RepositoryPage([], False)
        views = projection.read(
            [post_id for post_id, _ in items],
            viewer,
            excluded_user_ids=excluded,
        )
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

    def get_post(
        self,
        post_id: int,
        principal: Principal | None,
        *,
        excluded_user_ids: Collection[int] | None = None,
    ) -> PostView:
        validate_bigint(post_id, "id")
        record = PostRepository(self.session).find_by_id(post_id)
        if record is None:
            raise DomainError("NOT_FOUND")
        viewer = principal.user_id if principal else None
        excluded = self._resolve_excluded(viewer, excluded_user_ids)
        view = self._projection().read([post_id], viewer, excluded_user_ids=excluded).get(post_id)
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
        projection = self._projection()
        rows = projection.owned_ids(principal.user_id, page.first, after)
        if not rows:
            return RepositoryPage([], False)
        views = projection.read(
            [r.id for r in rows[: page.first]],
            principal.user_id,
            own_hidden=True,
            excluded_user_ids=(),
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
        excluded_user_ids: Collection[int] | None = None,
    ) -> RepositoryPage[PostView]:
        viewer = principal.user_id if principal else None
        scope = f"trending-posts:{viewer}"
        run_id: int | None = None
        after_score = None
        after_post_id = None
        if page.after:
            key = self.codec.decode(page.after, "TRENDING", scope=scope)
            if not isinstance(key, TrendingCursor) or key.target_id <= 0:
                raise invalid("page.after", "CURSOR_INVALID")
            run_id = key.run_id
            after_score = key.score
            after_post_id = key.target_id

        if self._trending_lookup is None:
            return RepositoryPage([], False)

        excluded = self._resolve_excluded(viewer, excluded_user_ids)
        started = time.monotonic()
        try:
            trending_page = self._trending_lookup.fetch_posts(
                run_id=run_id,
                after_score=after_score,
                after_post_id=after_post_id,
                first=page.first,
                excluded_user_ids=excluded,
            )
        except (IntegrationError, SharedIntegrationError, TimeoutError, OSError):
            return self.latest(PageRequest.of(page.first), principal, excluded_user_ids=excluded)

        if time.monotonic() - started > self._trending_timeout_s:
            return self.latest(PageRequest.of(page.first), principal, excluded_user_ids=excluded)

        if trending_page.run_id is None or not trending_page.items:
            return RepositoryPage([], False)

        selected = trending_page.items[: page.first]
        views = self._projection().read(
            [item.post_id for item in selected],
            viewer,
            excluded_user_ids=excluded,
        )
        return RepositoryPage(
            [
                Edge(
                    self.codec.encode_trending(
                        trending_page.run_id, item.score, item.post_id, scope=scope
                    ),
                    views[item.post_id],
                )
                for item in selected
                if item.post_id in views
            ],
            trending_page.has_next_page,
        )
