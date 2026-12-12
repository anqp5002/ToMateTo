"""Resolver GraphQL cho mutation lưu bài và CRUD bộ sưu tập (WP43-S9.2)."""

from __future__ import annotations

import strawberry
from strawberry.types import Info

from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.policy import WriteAuthorizationPolicy
from tomateto.service_kit.transaction import TransactionManager
from tomateto.services.social.business.collection_service import CollectionService
from tomateto.services.social.business.post_gateway import SocialPostRepository
from tomateto.services.social.business.post_summary_builder import PostSummaryBuilder
from tomateto.services.social.dataaccess.collection_repository import CollectionRepository
from tomateto.services.social.presentation.graphql.block_filter_context import block_filter_for
from tomateto.services.social.presentation.graphql.like_mutation_resolver import (
    build_interaction_service,
)
from tomateto.services.social.presentation.graphql.social_types import (
    Collection,
    CollectionInput,
    RenameCollectionInput,
    SaveState,
    SuccessPayload,
    parse_int_id,
    resolve_post_cards_lookup,
    resolve_user_profile_lookup,
    session_from_context,
    to_graphql_collection,
)


def build_collection_service(context: RequestContext) -> CollectionService:
    """Dựng `CollectionService` dùng chung session và `BlockFilter` của request."""
    session = session_from_context(context)
    post_cards = resolve_post_cards_lookup(context)
    profiles = resolve_user_profile_lookup(context)
    return CollectionService(
        session=session,
        transaction=TransactionManager(session),
        policy=WriteAuthorizationPolicy(),
        collections=CollectionRepository(session),
        posts=SocialPostRepository(session, post_cards=post_cards, profiles=profiles),
        post_summary_builder=PostSummaryBuilder(session, profiles=profiles, post_cards=post_cards),
        block_filter=block_filter_for(context),
    )


@strawberry.type
class CollectionMutation:
    """Mutation lưu/bỏ lưu bài và tạo/đổi tên/xoá bộ sưu tập."""

    @strawberry.mutation
    def save_post(
        self,
        info: Info[RequestContext, None],
        post_id: strawberry.ID,
        collection_id: strawberry.ID | None = None,
    ) -> SaveState:
        service = build_interaction_service(info.context)
        parsed_collection = (
            parse_int_id(collection_id, "collectionId") if collection_id is not None else None
        )
        result = service.save_post(
            parse_int_id(post_id, "postId"),
            parsed_collection,
            info.context.principal,
        )
        return SaveState(
            saved=result.saved,
            collection_id=(
                strawberry.ID(str(result.collection_id))
                if result.collection_id is not None
                else None
            ),
        )

    @strawberry.mutation
    def remove_saved_post(
        self,
        info: Info[RequestContext, None],
        post_id: strawberry.ID,
        collection_id: strawberry.ID | None = None,
    ) -> SaveState:
        service = build_interaction_service(info.context)
        parsed_collection = (
            parse_int_id(collection_id, "collectionId") if collection_id is not None else None
        )
        result = service.remove_saved_post(
            parse_int_id(post_id, "postId"),
            parsed_collection,
            info.context.principal,
        )
        return SaveState(
            saved=result.saved,
            collection_id=(
                strawberry.ID(str(result.collection_id))
                if result.collection_id is not None
                else None
            ),
        )

    @strawberry.mutation
    def create_collection(
        self,
        info: Info[RequestContext, None],
        input: CollectionInput,
    ) -> Collection:
        service = build_collection_service(info.context)
        created = service.create(input.name, info.context.principal)
        return to_graphql_collection(created, item_count=0)

    @strawberry.mutation
    def rename_collection(
        self,
        info: Info[RequestContext, None],
        input: RenameCollectionInput,
    ) -> Collection:
        service = build_collection_service(info.context)
        col_id = parse_int_id(input.collection_id, "collectionId")
        renamed = service.rename(col_id, input.name, info.context.principal)
        counts = service.item_counts([renamed.id])
        return to_graphql_collection(renamed, item_count=counts.get(renamed.id, 0))

    @strawberry.mutation
    def delete_collection(
        self,
        info: Info[RequestContext, None],
        collection_id: strawberry.ID,
    ) -> SuccessPayload:
        service = build_collection_service(info.context)
        service.delete(parse_int_id(collection_id, "collectionId"), info.context.principal)
        return SuccessPayload(success=True)
