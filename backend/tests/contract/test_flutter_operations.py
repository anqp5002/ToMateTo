"""Regression checks for the Dart templates used in the app."""

import pytest
from graphql import parse

from tests.contract.flutter_operations import documents


def _extract(source: str) -> list[str]:
    docs = dict(documents(source, "example.dart"))
    for value in docs.values():
        parse(value)
    return list(docs.values())


def test_auth_pairs_variable_type_with_matching_operation_and_selection() -> None:
    source = r"""
    static const _authFields = 'accessToken user { id }';
    final operation = name == null ? 'login' : 'register';
    final inputType = name == null ? 'LoginInput' : 'RegisterInput';
    _send('mutation Auth(\$input: $inputType!) { $operation(input: \$input) '
          '{ ${name == null ? _authFields : 'accepted registrationToken'} } }');
    """
    assert _extract(source) == [
        "mutation Auth($input: LoginInput!) { login(input: $input) { accessToken user { id } } }",
        "mutation Auth($input: RegisterInput!) { register(input: $input) "
        "{ accepted registrationToken } }",
    ]


def test_recovery_expands_each_call_with_its_own_fields() -> None:
    source = r"""
    final operation = resend ? 'resendResetOtp' : 'requestPasswordReset';
    final input = resend ? 'ResendResetOtpInput' : 'RequestPasswordResetInput';
    _send(operation, input, {'email': address}, 'accepted', callback);
    _send('verifyPasswordResetOtp', 'VerifyPasswordResetOtpInput',
          {'otp': code}, 'resetToken expiresInSeconds', callback);
    _send('resetPassword', 'ResetPasswordInput', {'token': token}, 'success', callback);
    Future<void> _send(String operation, String inputType, JsonMap data, String selection) {
      mutate('mutation Recovery(\$input: $inputType!) {'
             '$operation(input: \$input) { $selection } }');
    }
    """
    docs = _extract(source)
    assert len(docs) == 4
    assert "ResendResetOtpInput!" in docs[0] and "resendResetOtp(" in docs[0]
    assert "RequestPasswordResetInput!" in docs[1] and "requestPasswordReset(" in docs[1]
    assert "verifyPasswordResetOtp(" in docs[2] and "resetToken expiresInSeconds" in docs[2]
    assert "resetPassword(" in docs[3] and "success" in docs[3]


def test_adjacent_raw_strings_and_two_documents_on_one_line() -> None:
    source = r"""
    // 'query Example { notInApp }'
    query(r'query User($id: ID!) {' r' user(id: $id) { name } }');
    send(guest ? 'mutation { logout { success } }' : 'mutation { reset { success } }');
    """
    assert _extract(source) == [
        "query User($id: ID!) { user(id: $id) { name } }",
        "mutation { logout { success } }",
        "mutation { reset { success } }",
    ]


def test_unknown_variable_reports_the_source_and_cannot_be_skipped() -> None:
    with pytest.raises(ValueError, match=r"example\.dart:1:.*missing"):
        _extract("query('query { item { $missing } }');")
