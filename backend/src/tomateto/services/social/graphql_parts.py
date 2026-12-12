"""GraphQL schema parts exposed by the social service."""

from tomateto.services.social.presentation.graphql.collection_mutation_resolver import (
    CollectionMutation,
)
from tomateto.services.social.presentation.graphql.collection_query_resolver import (
    CollectionQuery,
)
from tomateto.services.social.presentation.graphql.like_mutation_resolver import LikeMutation
from tomateto.services.social.presentation.graphql.profile_query_resolver import ProfileQuery

QUERY: list[type] = [ProfileQuery, CollectionQuery]
MUTATION: list[type] = [LikeMutation, CollectionMutation]
