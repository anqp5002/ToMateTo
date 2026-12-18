"""Tests for `tomateto.service_kit.principal` HMAC-SHA256 signing and verification."""

from __future__ import annotations

import base64
import json
from uuid import uuid4

import pytest

from tomateto.service_kit.principal import TEST_KEY, Principal, sign, sign_for_test, verify


def test_sign_and_verify_round_trip() -> None:
    key = b"unit-test-hmac-key-32-bytes-long"
    principal = Principal(user_id=42, jti=uuid4(), version=3)

    header = sign(principal, key)
    verified = verify(header, key)

    assert verified == principal


def test_verify_rejects_wrong_key_or_tampered_payload() -> None:
    key = b"secret-key-one"
    principal = Principal(user_id=10, jti=uuid4(), version=1)
    header = sign(principal, key)
    payload_b64, sig_b64 = header.split(".")

    assert verify(header, b"wrong-key") is None

    tampered_payload = (
        base64.urlsafe_b64encode(
            json.dumps({"userId": 999, "jti": str(principal.jti), "version": 1}).encode("utf-8")
        )
        .decode("ascii")
        .rstrip("=")
    )
    assert verify(f"{tampered_payload}.{sig_b64}", key) is None
    assert verify(f"{payload_b64}.AAAA", key) is None
    assert verify(header + "!!!!", key) is None


@pytest.mark.parametrize(
    "header",
    [
        None,
        "",
        "   ",
        "no-dot-separator",
        "only.two.dots",
        ".missing-payload",
        "missing-sig.",
        "không-hợp-lệ.signature",
        "not!valid!b64.not!valid!b64",
    ],
)
def test_verify_returns_none_for_malformed_headers(header: str | None) -> None:
    assert verify(header, TEST_KEY) is None


def test_verify_returns_none_when_key_empty_or_claims_invalid() -> None:
    assert verify("abc.def", b"") is None

    bad_claims = {"userId": 0, "jti": str(uuid4()), "version": 0}
    payload_b64 = base64.urlsafe_b64encode(json.dumps(bad_claims).encode("utf-8")).decode("ascii")
    # Even with valid signature for invalid claims, verify must reject.
    import hashlib
    import hmac

    sig = base64.urlsafe_b64encode(
        hmac.new(TEST_KEY, payload_b64.rstrip("=").encode("ascii"), hashlib.sha256).digest()
    ).decode("ascii")
    assert verify(f"{payload_b64.rstrip('=')}.{sig.rstrip('=')}", TEST_KEY) is None


def test_sign_rejects_empty_key() -> None:
    with pytest.raises(ValueError, match="empty"):
        sign(Principal(user_id=1, jti=uuid4(), version=0), b"")


def test_sign_for_test_verifies_with_test_key() -> None:
    header = sign_for_test(77)
    verified = verify(header, TEST_KEY)

    assert verified is not None
    assert verified.user_id == 77
    assert verified.version == 0


def test_sign_for_test_rejects_non_positive_user_id() -> None:
    with pytest.raises(ValueError, match="positive"):
        sign_for_test(0)
