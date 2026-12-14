"""Schema gốc S9: một bộ type, một ErrorMapper, auth_error chặn resolver."""

import re
from typing import cast

import pytest
from graphql import GraphQLError

from tomateto.business.content.contracts import validate_bigint
from tomateto.domain.value.principal import Principal as DomainPrincipal
from tomateto.presentation.graphql.context import RequestContext, RequestScope
from tomateto.presentation.graphql.schema import MUTATION_PARTS, QUERY_PARTS, schema
from tomateto.service_kit.clock import Clock
from tomateto.service_kit.domain_errors import AuthorizationError, FieldError, ValidationError
from tomateto.service_kit.errors import ErrorMapper


class _Verifier:
    def verify_session(self, raw_token: str) -> DomainPrincipal:
        raise AssertionError("not used")


class _Scope:
    session = None
    session_verifier = _Verifier()


def _context(auth_error: AuthorizationError | None = None) -> RequestContext:
    return RequestContext(None, cast(RequestScope, _Scope()), Clock(), auth_error=auth_error)


def test_sdl_merges_three_groups_without_duplicate_types() -> None:
    sdl = schema.as_str()
    for name in ("PageInfo", "PageInput", "Post", "Recipe", "PublicUser", "Restaurant"):
        assert len(re.findall(rf"^(?:type|input|scalar) {name}\b", sdl, re.MULTILINE)) == 1

    probe = schema.execute_sync(
        "{ __schema { queryType { fields { name } } mutationType { fields { name } } } }"
    )
    assert probe.data is not None
    query = {field["name"] for field in probe.data["__schema"]["queryType"]["fields"]}
    assert {"search", "trending", "feed", "post", "profile", "myCollections"} <= query
    mutation = {field["name"] for field in probe.data["__schema"]["mutationType"]["fields"]}
    assert {"askAssistant", "setLike", "createCollection", "createPost"} <= mutation


def test_post_author_is_public_user_with_nullable_display_name() -> None:
    sdl = schema.as_str()
    post = sdl[sdl.index("type Post {") : sdl.index("type PostConnection")]
    assert "author: PublicUser!" in post
    assert "recipe: Recipe\n" in post
    public_user = sdl[sdl.index("type PublicUser {") : sdl.index("type Recipe {")]
    assert "displayName: String\n" in public_user


def test_query_and_mutation_parts_are_extension_lists() -> None:
    assert len(QUERY_PARTS) >= 6
    assert len(MUTATION_PARTS) >= 4


def test_auth_error_short_circuits_without_running_resolvers() -> None:
    context = _context(AuthorizationError("bad", code="UNAUTHENTICATED"))
    result = schema.execute_sync("{ trending { state } }", context_value=context)
    assert result.data is None
    assert result.errors is not None
    assert result.errors[0].extensions == {"code": "UNAUTHENTICATED"}


def test_content_error_is_caught_by_the_same_class_used_by_discovery() -> None:
    with pytest.raises(ValidationError) as caught:
        validate_bigint(0, "id")
    mapped = ErrorMapper().to_graphql_error(caught.value)
    assert mapped.extensions is not None
    assert mapped.extensions["code"] == "VALIDATION_FAILED"
    assert mapped.extensions["fieldErrors"][0]["field"] == "id"


def test_error_mapper_preserves_field_errors_and_retry_delay() -> None:
    mapper = ErrorMapper()

    validation = mapper.to_graphql_error(
        ValidationError("Sai dữ liệu", field_errors=(FieldError("query", "", "Quá ngắn"),))
    )
    assert validation.extensions == {
        "code": "VALIDATION_FAILED",
        "fieldErrors": [{"field": "query", "code": "", "message": "Quá ngắn"}],
    }

    retry = mapper.to_graphql_error(
        ValidationError(
            field_errors=[FieldError("id", "INVALID_VALUE", "Invalid input")],
            retry_after_seconds=3,
        )
    )
    assert retry.extensions == {
        "code": "VALIDATION_FAILED",
        "fieldErrors": [{"field": "id", "code": "INVALID_VALUE", "message": "Invalid input"}],
        "retryAfterSeconds": 3,
    }

    unknown = mapper.to_graphql_error(RuntimeError("internal database details"))
    assert unknown.extensions == {"code": "INTERNAL_ERROR"}
    assert "internal database details" not in unknown.message


def test_passing_an_already_mapped_error_is_kept() -> None:
    result = schema.execute_sync('{ post(id: "abc") { id } }', context_value=_context())
    assert result.data == {"post": None}
    assert result.errors is not None
    assert result.errors[0].extensions == {
        "code": "VALIDATION_FAILED",
        "fieldErrors": [{"field": "id", "code": "INVALID_VALUE", "message": "Invalid input"}],
    }


def test_unmapped_domain_error_is_mapped_by_the_schema() -> None:
    """Resolver của Social ném thẳng `DomainError`; schema gốc phải map sang extensions."""
    original = AuthorizationError("Hết phiên", code="UNAUTHENTICATED")
    error = GraphQLError("Hết phiên", original_error=original)
    schema.process_errors([error], None)
    assert error.extensions == {"code": "UNAUTHENTICATED"}
