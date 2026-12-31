"""Identity value objects and HMAC-SHA256 internal principal signing."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final, Protocol
from uuid import UUID, uuid4

from tomateto.service_kit.errors import SharedAuthorizationError

#: Signing key reserved strictly for tests and local subgraph checks.
TEST_KEY: Final[bytes] = b"tomateto-dev-test-principal-key-32b"


@dataclass(frozen=True, slots=True)
class Principal:
    """Verified caller identity carried in request context and `x-principal`."""

    user_id: int
    jti: UUID
    version: int


@dataclass(frozen=True, slots=True)
class SessionClaims:
    """Parsed JWT session claims produced by Identity."""

    subject: int
    jti: UUID
    version: int
    issued_at: datetime
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class SessionToken:
    """Issued session token wrapper."""

    raw: str = field(repr=False)
    jti: UUID
    expires_at: datetime


@dataclass(frozen=True)
class ContentPrincipal:
    """Legacy content-module principal shape (`jti: str`, `token_version: int`)."""

    user_id: int
    jti: str
    token_version: int


class ContentSessionVerifier(Protocol):
    """Legacy verification contract implemented by the Identity group."""

    def verify_session(self, raw_token: str) -> ContentPrincipal: ...


class UnavailableSessionVerifier:
    """Fail closed until the Identity group's verifier is wired at startup."""

    def verify_session(self, raw_token: str) -> ContentPrincipal:
        raise SharedAuthorizationError("UNAUTHENTICATED")


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(encoded: str) -> bytes:
    padded = encoded + "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def sign(principal: Principal, key: bytes) -> str:
    """Sign `principal` with HMAC-SHA256 for the `x-principal` header."""
    if not key:
        raise ValueError("HMAC signing key must not be empty.")
    payload = {
        "userId": principal.user_id,
        "jti": str(principal.jti),
        "version": principal.version,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = _b64url_encode(payload_bytes)
    digest = hmac.new(key, payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url_encode(digest)}"


def verify(header: str | None, key: bytes) -> Principal | None:
    """Verify an `x-principal` header; return `None` when missing or invalid."""
    if not header or not key or not header.isascii():
        return None
    parts = header.strip().split(".")
    if len(parts) != 2:
        return None
    payload_b64, sig_b64 = parts
    if not payload_b64 or not sig_b64:
        return None

    expected_digest = hmac.new(key, payload_b64.encode("ascii"), hashlib.sha256).digest()
    if not hmac.compare_digest(sig_b64, _b64url_encode(expected_digest)):
        return None

    try:
        raw_payload = _b64url_decode(payload_b64)
        payload = json.loads(raw_payload.decode("utf-8"))
        if not isinstance(payload, dict) or set(payload) != {"userId", "jti", "version"}:
            return None
        user_id = payload["userId"]
        jti_raw = payload["jti"]
        version = payload["version"]
        if type(user_id) is not int or user_id <= 0:
            return None
        if not isinstance(jti_raw, str):
            return None
        jti = UUID(jti_raw)
        if type(version) is not int or version < 0:
            return None
    except (ValueError, TypeError, KeyError, UnicodeDecodeError, binascii.Error):
        return None
    return Principal(user_id=user_id, jti=jti, version=version)


def sign_guest_read(target: str, request_id: str, key: bytes) -> str:
    """Bind a guest GET to its exact path, query and request ID, never a user."""
    if not key:
        raise ValueError("Missing signing key")
    data = json.dumps(["guest-v1", "GET", target, request_id], separators=(",", ":")).encode()
    return "guest-v1." + _b64url_encode(hmac.digest(key, data, "sha256"))


def verify_guest_read(header: str | None, target: str, request_id: str, key: bytes) -> bool:
    return bool(
        header
        and header.isascii()
        and request_id
        and hmac.compare_digest(header, sign_guest_read(target, request_id, key))
    )


def sign_guest_post(target: str, request_id: str, key: bytes) -> str:
    """Bind an internal guest POST lookup to its exact path and request ID, never a user."""
    if not key:
        raise ValueError("Missing signing key")
    data = json.dumps(["guest-v1", "POST", target, request_id], separators=(",", ":")).encode()
    return "guest-post-v1." + _b64url_encode(hmac.digest(key, data, "sha256"))


def verify_guest_post(header: str | None, target: str, request_id: str, key: bytes) -> bool:
    return bool(
        header
        and header.isascii()
        and request_id
        and hmac.compare_digest(header, sign_guest_post(target, request_id, key))
    )


def sign_service_call(service: str, target: str, request_id: str, key: bytes) -> str:
    """Sign an internal service-to-service call (e.g. J1 batch jobs or D3 analyzer)."""
    if not key or not service:
        raise ValueError("Missing signing key or service name")
    data = json.dumps(["svc-v1", service, target, request_id], separators=(",", ":")).encode()
    return f"svc-v1.{service}.{_b64url_encode(hmac.digest(key, data, 'sha256'))}"


def verify_service_call(
    header: str | None,
    target: str,
    request_id: str,
    key: bytes,
    *,
    allowed_services: frozenset[str] | None = None,
) -> str | None:
    """Verify a signed service-to-service header and return the caller service name."""
    if not header or not header.isascii() or not request_id or not key:
        return None
    parts = header.strip().split(".")
    if len(parts) != 3 or parts[0] != "svc-v1":
        return None
    service = parts[1]
    if not service or (allowed_services is not None and service not in allowed_services):
        return None
    expected = sign_service_call(service, target, request_id, key)
    return service if hmac.compare_digest(header.strip(), expected) else None


def sign_for_test(user_id: int) -> str:
    """Create a signed `x-principal` header for tests using `TEST_KEY`."""
    if type(user_id) is not int or user_id <= 0:
        raise ValueError("user_id must be a positive integer.")
    return sign(Principal(user_id=user_id, jti=uuid4(), version=0), TEST_KEY)
