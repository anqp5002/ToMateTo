"""Root GraphQL schema: one `Query`/`Mutation` for every S9 group.

`QUERY_PARTS` / `MUTATION_PARTS` are the extension points: Identity adds its
types to these lists in the next round without touching this module. The
schema runs synchronous resolvers in a thread pool and maps both error trees
through the shared `ErrorMapper` (DOC 5.2-A §6).
"""

from strawberry.tools import merge_types

from tomateto.presentation.content_graphql import ContentMutation, ContentQuery
from tomateto.presentation.graphql.social.collection_mutation_resolver import CollectionMutation
from tomateto.presentation.graphql.social.collection_query_resolver import CollectionQuery
from tomateto.presentation.graphql.social.like_mutation_resolver import LikeMutation
from tomateto.presentation.graphql.social.profile_query_resolver import ProfileQuery
from tomateto.service_kit.graphql import RootSchema
from tomateto.services.discovery import graphql_parts as discovery

#: Các mảnh Query gộp vào schema gốc; Identity (đợt 2) append vào đây.
QUERY_PARTS: list[type] = [
    *discovery.QUERY_PARTS,
    ProfileQuery,
    CollectionQuery,
    ContentQuery,
]

#: Các mảnh Mutation gộp vào schema gốc; Identity (đợt 2) append vào đây.
MUTATION_PARTS: list[type] = [
    *discovery.MUTATION_PARTS,
    LikeMutation,
    CollectionMutation,
    ContentMutation,
]

Query = merge_types("Query", tuple(QUERY_PARTS))
Mutation = merge_types("Mutation", tuple(MUTATION_PARTS))


schema = RootSchema(query=Query, mutation=Mutation)
