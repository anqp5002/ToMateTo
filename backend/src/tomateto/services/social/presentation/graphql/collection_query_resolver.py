"""Resolver GraphQL cho query bộ sưu tập (`myCollections`, `collectionItems`, `savedCollection`)."""

from __future__ import annotations

import strawberry
from strawberry.types import Info

from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.pagination import (
    StubCursorCodec as CursorCodec,
)
from tomateto.service_kit.pagination import (
    StubPageRequest as PageRequest,
)
from tomateto.services.social.presentation.graphql.collection_mutation_resolver import (
    build_collection_service,
)
from tomateto.services.social.presentation.graphql.social_types import (
    Collection,
    CollectionConnection,
    CollectionEdge,
    PageInfo,
    PageInput,
    PostSummaryConnection,
    PostSummaryEdge,
    parse_int_id,
    to_graphql_collection,
    to_graphql_post_summary,
)


@strawberry.type
class CollectionQuery:
    """Query bộ sưu tập của người dùng đang đăng nhập."""

    @strawberry.field
    def my_collections(
        self,
        info: Info[RequestContext, None],
        page: PageInput | None = None,
    ) -> CollectionConnection:
        service = build_collection_service(info.context)
        request = (
            PageRequest.from_input(page.first, page.after)
            if page is not None
            else PageRequest.default()
        )
        result = service.list_collections(info.context.principal, request)
        counts = service.item_counts([col.id for col in result.items])
        edges = [
            CollectionEdge(
                cursor=CursorCodec.encode(col.created_at, col.id),
                node=to_graphql_collection(col, item_count=counts.get(col.id, 0)),
            )
            for col in result.items
        ]
        return CollectionConnection(
            edges=edges,
            page_info=PageInfo(
                end_cursor=result.end_cursor,
                has_next_page=result.has_next_page,
            ),
        )

    @strawberry.field
    def collection_items(
        self,
        info: Info[RequestContext, None],
        collection_id: strawberry.ID,
        page: PageInput | None = None,
    ) -> PostSummaryConnection:
        service = build_collection_service(info.context)
        request = (
            PageRequest.from_input(page.first, page.after)
            if page is not None
            else PageRequest.default()
        )
        result = service.list_collection_items(
            parse_int_id(collection_id, "collectionId"),
            request,
            info.context.principal,
        )
        edges = [
            PostSummaryEdge(
                cursor=entry.cursor,
                node=to_graphql_post_summary(entry.post),
            )
            for entry in result.items
        ]
        return PostSummaryConnection(
            edges=edges,
            page_info=PageInfo(
                end_cursor=result.end_cursor,
                has_next_page=result.has_next_page,
            ),
        )

    @strawberry.field
    def saved_collection(
        self,
        info: Info[RequestContext, None],
        post_id: strawberry.ID,
    ) -> Collection | None:
        service = build_collection_service(info.context)
        found = service.saved_collection(
            parse_int_id(post_id, "postId"),
            info.context.principal,
        )
        if found is None:
            return None
        counts = service.item_counts([found.id])
        return to_graphql_collection(found, item_count=counts.get(found.id, 0))
