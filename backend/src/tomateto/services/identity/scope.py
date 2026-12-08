"""Construct the Identity service with the caller's request-owned session."""

from sqlalchemy.orm import Session

from tomateto._stubs.clock import Clock
from tomateto.services.identity.business.config import IdentityConfig
from tomateto.services.identity.business.identity_service import IdentityService
from tomateto.services.identity.business.session_token_service import SessionTokenService
from tomateto.services.identity.dataaccess.account_repository import AccountRepository
from tomateto.services.identity.dataaccess.session_repository import SessionRepository


def build_identity_service(
    session: Session, config: IdentityConfig, clock: Clock
) -> IdentityService:
    return IdentityService(
        AccountRepository(session), SessionRepository(session), SessionTokenService(config, clock)
    )
