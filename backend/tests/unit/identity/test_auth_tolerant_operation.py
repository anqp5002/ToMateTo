"""Thao tác không cần phiên không bị header token cũ chặn (T4 #3)."""

from typing import cast

from tomateto._stubs.clock import Clock
from tomateto._stubs.errors import AuthorizationError
from tomateto.domain.value.principal import Principal
from tomateto.presentation.graphql.context import RequestContext, RequestScope
from tomateto.presentation.graphql.schema import (
    AUTH_TOLERANT_FIELDS,
    _needs_session,
    root_field_names,
    schema,
)


class _Verifier:
    def verify_session(self, raw_token: str) -> Principal:
        raise AssertionError("Không dùng trong test này")


class _Scope:
    session = None
    session_verifier = _Verifier()


def _context_with_bad_token() -> RequestContext:
    return RequestContext(
        None,
        cast(RequestScope, _Scope()),
        Clock(),
        auth_error=AuthorizationError("Phiên không hợp lệ", code="UNAUTHENTICATED"),
    )


def test_tolerant_set_is_exactly_the_public_identity_operations() -> None:
    assert AUTH_TOLERANT_FIELDS == {
        "register",
        "registrationUsernameAvailable",
        "verifyRegistration",
        "login",
        "refreshSession",
        "logout",
        "requestPasswordReset",
        "resendResetOtp",
        "verifyPasswordResetOtp",
        "resetPassword",
    }


def test_root_field_names_unwraps_fragments_and_operation_names() -> None:
    login = 'mutation M { login(input: {email: "a", password: "b"}) { accessToken } }'
    assert root_field_names("mutation { logout { success } }", None) == {"logout"}
    assert root_field_names(login, "M") == {"login"}
    assert root_field_names(
        "query { ...Viewer } fragment Viewer on Query { viewer { id } }", None
    ) == {"viewer"}
    assert root_field_names("mutation { ... on Mutation { logout { success } } }", None) == {
        "logout"
    }


def test_unreadable_query_still_requires_a_session() -> None:
    assert root_field_names("nonsense((", None) is None
    assert root_field_names(None, None) is None
    assert _needs_session("nonsense((", None) is True


def test_only_pure_tolerant_operations_skip_the_token_check() -> None:
    login = 'mutation { login(input: {email: "a", password: "b"}) { accessToken } }'
    assert _needs_session("mutation { logout { success } }", None) is False
    assert _needs_session(login, None) is False
    assert _needs_session("query { viewer { id } }", None) is True
    # Trộn một trường cần phiên vào là phải xác thực lại.
    assert (
        _needs_session(
            'mutation { logout { success } setLike(postId: "1", liked: true) { liked } }', None
        )
        is True
    )


def test_bad_token_short_circuits_a_protected_query() -> None:
    result = schema.execute_sync("{ viewer { id } }", context_value=_context_with_bad_token())
    assert result.data is None
    assert result.errors is not None
    assert result.errors[0].extensions == {"code": "UNAUTHENTICATED"}


def test_bad_token_does_not_short_circuit_logout() -> None:
    """Logout phải chạy resolver (revocation idempotent), không trả lỗi token trước."""
    result = schema.execute_sync(
        "mutation { logout { success } }", context_value=_context_with_bad_token()
    )
    assert result.errors is not None
    # Không phải short-circuit: lỗi là do context test thiếu `request`/`app.state`,
    # schema gốc map thành INTERNAL_ERROR an toàn.
    assert result.errors[0].extensions == {"code": "INTERNAL_ERROR"}
