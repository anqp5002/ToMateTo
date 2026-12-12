"""Construct the Identity service with the caller's request-owned session."""

from sqlalchemy.orm import Session

from tomateto.business.identity.config import IdentityConfig
from tomateto.business.identity.identity_service import IdentityService
from tomateto.business.identity.session_token_service import SessionTokenService
from tomateto.dataaccess.identity.account_repository import AccountRepository
from tomateto.dataaccess.identity.session_repository import SessionRepository
from tomateto.service_kit.clock import Clock


def build_identity_service(
    session: Session, config: IdentityConfig, clock: Clock
) -> IdentityService:
    return IdentityService(
        AccountRepository(session), SessionRepository(session), SessionTokenService(config, clock)
    )
