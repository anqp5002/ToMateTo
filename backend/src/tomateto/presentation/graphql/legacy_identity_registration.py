"""Keep the pre-Sprint A collection transaction in the existing core."""

from sqlalchemy.orm import Session

from tomateto.dataaccess.social.collection_repository import CollectionRepository
from tomateto.domain.identity.user import User


def create_default_collection(session: Session, user: User) -> None:
    CollectionRepository(session).create_default(user.id)
