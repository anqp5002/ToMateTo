"""Outbox event tests for Social (`PostLiked`, `PostSaved`, `UserFollowed`, `UserBlocked`)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import jsonschema
from db.testing import engine, session  # noqa: F401
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.integration.social._helpers import DbPostVisibility, sync_sequences
from tests.support.factories import insert_post, insert_user
from tomateto.service_kit.clock import FixedClock
from tomateto.service_kit.events import Event
from tomateto.service_kit.policy import WriteAuthorizationPolicy
from tomateto.service_kit.principal import Principal
from tomateto.service_kit.transaction import TransactionManager
from tomateto.services.social.business.block_filter import BlockFilter
from tomateto.services.social.business.social_interaction_service import SocialInteractionService
from tomateto.services.social.dataaccess.block_repository import BlockRepository
from tomateto.services.social.dataaccess.collection_repository import CollectionRepository
from tomateto.services.social.dataaccess.like_repository import LikeRepository
from tomateto.services.social.events import SocialEvents

CONTRACTS_EVENTS_DIR = Path(__file__).resolve().parents[4] / "contracts" / "events" / "schema"


def _validate_against_contract(event_type: str, row: dict[str, Any]) -> None:
    # PostSaved is still local to Social in Sprint B. Keep the Sprint A schema as a
    # regression fixture until it becomes part of the shared event contracts.
    directory = (
        Path(__file__).parent / "fixtures" if event_type == "PostSaved" else CONTRACTS_EVENTS_DIR
    )
    schema = json.loads((directory / f"{event_type}.v1.schema.json").read_text(encoding="utf-8"))
    raw_id = row["id"]
    event_id = raw_id if isinstance(raw_id, UUID) else UUID(str(raw_id))
    occurred_at = row["occurred_at"]
    if not isinstance(occurred_at, datetime):
        raise TypeError("occurred_at must be a datetime")
    envelope = Event(
        id=event_id,
        type=str(row["type"]),
        version=int(row["version"]),
        occurred_at=occurred_at,
        producer=str(row["producer"]),
        data=dict(row["data"]),
    ).to_dict()
    jsonschema.validate(instance=envelope, schema=schema)


def _service(db_session: Session) -> SocialInteractionService:
    return SocialInteractionService(
        session=db_session,
        transaction=TransactionManager(db_session),
        policy=WriteAuthorizationPolicy(),
        post_visibility=DbPostVisibility(db_session),
        likes=LikeRepository(db_session),
        collections=CollectionRepository(db_session),
        block_filter=BlockFilter(BlockRepository(db_session)),
        clock=FixedClock(datetime(2026, 12, 8, 10, 0, tzinfo=UTC)),
    )


def test_set_like_and_save_post_emit_valid_outbox_events(
    session: Session,  # noqa: F811
) -> None:
    """`set_like` and `save_post` each write exactly 1 contract-valid outbox row."""
    sync_sequences(session)
    conn = session.connection()
    author_id = insert_user(conn)
    actor_id = insert_user(conn)
    post_id = insert_post(conn, user_id=author_id)
    actor = Principal(user_id=actor_id, jti=uuid4(), version=1)

    service = _service(session)
    service.set_like(post_id, True, actor)
    service.save_post(post_id, None, actor)

    rows = (
        session.execute(
            text(
                "SELECT id, type, version, occurred_at, producer, data "
                "FROM outbox ORDER BY type, id"
            )
        )
        .mappings()
        .all()
    )
    assert [r["type"] for r in rows] == ["PostLiked", "PostSaved"]
    _validate_against_contract("PostLiked", dict(rows[0]))
    _validate_against_contract("PostSaved", dict(rows[1]))
    assert rows[0]["data"] == {
        "postId": str(post_id),
        "likerId": str(actor_id),
        "authorId": str(author_id),
        "liked": True,
    }
    assert rows[1]["data"] == {
        "postId": str(post_id),
        "saverId": str(actor_id),
        "authorId": str(author_id),
        "saved": True,
    }


def test_follow_and_block_event_builders_match_contract(
    session: Session,  # noqa: F811
) -> None:
    """`publish_user_followed` and `publish_user_blocked` match JSON schemas."""
    e_follow = SocialEvents.publish_user_followed(
        session, follower_id=30, followee_id=12, followed=True
    )
    e_block = SocialEvents.publish_user_blocked(session, blocker_id=12, blocked_id=30, blocked=True)
    follow_schema = json.loads(
        (CONTRACTS_EVENTS_DIR / "UserFollowed.v1.schema.json").read_text(encoding="utf-8")
    )
    block_schema = json.loads(
        (CONTRACTS_EVENTS_DIR / "UserBlocked.v1.schema.json").read_text(encoding="utf-8")
    )
    jsonschema.validate(instance=e_follow.to_dict(), schema=follow_schema)
    jsonschema.validate(instance=e_block.to_dict(), schema=block_schema)
