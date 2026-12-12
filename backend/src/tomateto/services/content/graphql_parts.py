"""GraphQL schema parts exposed by the content service."""

from tomateto.services.content.presentation.content_graphql import ContentMutation, ContentQuery

QUERY: list[type] = [ContentQuery]
MUTATION: list[type] = [ContentMutation]
