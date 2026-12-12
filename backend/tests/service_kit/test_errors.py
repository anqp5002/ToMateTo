"""Tests for `tomateto.service_kit.errors` (both trees and unified `ErrorMapper`)."""

from __future__ import annotations

import pytest

from tomateto.service_kit.errors import (
    UNAUTHENTICATED,
    VALIDATION_FAILED,
    AuthorizationError,
    BaseDomainError,
    ErrorMapper,
    FieldError,
    SharedAuthorizationError,
    SharedValidationError,
    ValidationError,
)


def test_both_error_trees_inherit_from_base_domain_error() -> None:
    stub_err = ValidationError(
        "Sai dữ liệu",
        field_errors=(FieldError("query", "TOO_SHORT", "Quá ngắn"),),
    )
    shared_err = SharedValidationError(
        field_errors=[FieldError("id", "INVALID_VALUE", "Invalid input")],
        retry_after_seconds=5,
    )

    assert isinstance(stub_err, BaseDomainError)
    assert isinstance(shared_err, BaseDomainError)
    assert not isinstance(stub_err, SharedValidationError)
    assert not isinstance(shared_err, ValidationError)


def test_error_mapper_maps_both_trees_for_graphql_and_http() -> None:
    mapper = ErrorMapper()

    stub_err = AuthorizationError("Thiếu token", code=UNAUTHENTICATED)
    gql_stub = mapper.to_graphql_error(stub_err)
    assert gql_stub.message == "Thiếu token"
    assert gql_stub.extensions == {"code": UNAUTHENTICATED}
    assert mapper.to_http_status(stub_err) == 401
    assert mapper.to_http_body(stub_err) == {
        "error": {"message": "Thiếu token", "code": UNAUTHENTICATED}
    }

    shared_err = SharedValidationError(
        field_errors=[FieldError("uploadId", "IMAGE_PURPOSE", "Invalid purpose")],
        retry_after_seconds=3,
    )
    gql_shared = mapper.to_graphql_error(shared_err)
    assert gql_shared.extensions == {
        "code": VALIDATION_FAILED,
        "fieldErrors": [
            {"field": "uploadId", "code": "IMAGE_PURPOSE", "message": "Invalid purpose"}
        ],
        "retryAfterSeconds": 3,
    }
    assert mapper.to_http_status(shared_err) == 400
    msg, ext = mapper.to_safe_error(shared_err)
    assert msg == gql_shared.message
    assert ext == gql_shared.extensions


def test_error_mapper_masks_unexpected_exceptions() -> None:
    mapper = ErrorMapper()
    mapped = mapper.to_graphql_error(RuntimeError("secret sql trace"))

    assert mapped.extensions == {"code": "INTERNAL_ERROR"}
    assert "secret sql trace" not in mapped.message
    assert mapper.to_http_status(RuntimeError("boom")) == 500


@pytest.mark.parametrize("code", ["UNAUTHENTICATED", "FORBIDDEN", "NOT_AVAILABLE", "RATE_LIMITED"])
def test_shared_authorization_and_status_codes(code: str) -> None:
    mapper = ErrorMapper()
    err = SharedAuthorizationError(code)
    assert mapper.to_http_status(err) in {401, 403, 404, 429}
