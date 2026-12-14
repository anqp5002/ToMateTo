"""Signed identity forwarded by the router to internal services."""

import base64
import binascii
import hmac
import json
from typing import Any
from uuid import UUID, uuid4

from tomateto.domain.value.principal import Principal
from tomateto.service_kit.domain_errors import UNAUTHENTICATED, AuthorizationError

TEST_KEY = b"tomateto-dev-test-principal-key-32b"


def unauthenticated() -> AuthorizationError:
    return AuthorizationError("Phiên đăng nhập không hợp lệ hoặc đã hết hạn.", code=UNAUTHENTICATED)


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def sign(principal: Principal, key: bytes) -> str:
    """Use the same unpadded Base64URL envelope as Content and Social."""
    if not key:
        raise ValueError("A principal signing key is required.")
    claims = {
        "userId": principal.user_id,
        "jti": str(principal.jti),
        "version": principal.version,
    }
    payload = _encode(json.dumps(claims, sort_keys=True, separators=(",", ":")).encode())
    signature = _encode(hmac.digest(key, payload.encode("ascii"), "sha256"))
    return f"{payload}.{signature}"


def principal_from_claims(claims: dict[str, Any]) -> Principal:
    """Identity returns userId as text on /internal/auth/verify."""
    if set(claims) != {"userId", "jti", "version"}:
        raise ValueError("Invalid principal fields.")
    subject, jti, version = claims["userId"], claims["jti"], claims["version"]
    if (
        not isinstance(subject, str)
        or not subject.isascii()
        or not subject.isdecimal()
        or len(subject) > 19
        or not isinstance(jti, str)
        or type(version) is not int
        or not 0 <= version < 2**31
    ):
        raise ValueError("Invalid principal claims.")
    user_id = int(subject)
    if not 0 < user_id < 2**63:
        raise ValueError("Invalid principal user ID.")
    return Principal(user_id, UUID(jti), version)


def verify(header: str | None, key: bytes) -> Principal | None:
    if header is None:
        return None
    try:
        if not key or len(header) > 1024:
            raise ValueError
        encoded, signature = header.split(".")
        expected = _encode(hmac.digest(key, encoded.encode("ascii"), "sha256"))
        if not hmac.compare_digest(signature, expected):
            raise ValueError
        padded = encoded + "=" * (-len(encoded) % 4)
        claims = json.loads(base64.b64decode(padded, altchars=b"-_", validate=True))
        if not isinstance(claims, dict) or type(claims.get("userId")) is not int:
            raise ValueError
        claims["userId"] = str(claims["userId"])
        return principal_from_claims(claims)
    except (ValueError, TypeError, AttributeError, binascii.Error):
        raise unauthenticated() from None


def sign_for_test(user_id: int) -> str:
    return sign(Principal(user_id, uuid4(), 0), TEST_KEY)
