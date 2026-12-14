"""Session verification contract implemented by the Identity group."""

from typing import Protocol

from tomateto.domain.value.principal import Principal, SessionClaims
from tomateto.service_kit.domain_errors import AuthorizationError

__all__ = ["Principal", "SessionClaims", "SessionVerifier", "UnavailableSessionVerifier"]


class SessionVerifier(Protocol):
    """B1 checks signature, expiry, revocation and current account version."""

    def verify_session(self, raw_token: str) -> Principal: ...


class UnavailableSessionVerifier:
    """Fail closed until the Identity group's verifier is wired at startup."""

    def verify_session(self, raw_token: str) -> Principal:
        raise AuthorizationError(code="UNAUTHENTICATED")
