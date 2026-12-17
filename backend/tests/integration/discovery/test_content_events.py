"""Check the real Content outbox against both Sprint A post consumers."""

import json
from datetime import UTC, datetime
from pathlib import Path

import jsonschema
import pytest
from sqlalchemy.orm import Session, sessionmaker

from tomateto.service_kit.clock import FixedClock
from tomateto.service_kit.consumer_runner import ConsumerRunner
from tomateto.service_kit.principal import ContentPrincipal
from tomateto.service_kit.relay import OutboxRelay
from tomateto.service_kit.stream import InMemoryStreamTransport
from tomateto.services.content.business.contracts import ContentWritePolicy, PostInput
from tomateto.services.content.business.post_service import PostLifecycleService
from tomateto.services.discovery.consumers import register_consumers
from tomateto.services.discovery.dataaccess.read_model_repo import ReadModelRepository
from tomateto.services.social.consumers.author_posts import register_author_post_consumers
from tomateto.services.social.dataaccess.author_post_repository import AuthorPostRepository

EVENTS = Path(__file__).resolve().parents[4] / "contracts" / "events" / "schema"


@pytest.mark.parametrize("venue", [None, "Quán An"], ids=["home", "restaurant"])
def test_content_outbox_reaches_both_read_models(session: Session, venue: str | None) -> None:
    factory = sessionmaker(bind=session.connection(), join_transaction_mode="create_savepoint")
    transport = InMemoryStreamTransport()
    relay = OutboxRelay(factory, transport)
    social = ConsumerRunner(consumer="social:runner", session_factory=factory, transport=transport)
    discovery = ConsumerRunner(
        consumer="discovery:runner", session_factory=factory, transport=transport
    )
    register_author_post_consumers(social)
    register_consumers(discovery)
    owner = ContentPrincipal(1, "owner", 0)
    clock = FixedClock(datetime(2030, 1, 1, tzinfo=UTC))

    def deliver(event_type: str, caption: str | None) -> None:
        assert relay.run_once() == 1
        [event] = transport.messages_for(event_type)
        schema = json.loads((EVENTS / f"{event_type}.v1.schema.json").read_text(encoding="utf8"))
        jsonschema.validate(event.to_dict(), schema)
        transport.publish(event)
        for runner in (social, discovery):
            assert runner.run_once() == 1
        with factory() as reader:
            card = AuthorPostRepository(reader).find_visible(post.id)
            doc = ReadModelRepository(reader).get_search_document(post.id)
            if event_type == "PostDeleted":
                assert card is None and doc is None
                return
            assert card and doc
            assert int(event.data["dishId"]) == card.dish_id == doc.dish_id == post.dish_id
            assert card.caption == doc.caption == caption
            assert doc.restaurant_name == venue
            if venue is None:
                assert event.data["restaurant"] is None and doc.restaurant_id is None
            else:
                assert event.data["restaurant"]["name"] == venue
                assert int(event.data["restaurant"]["id"]) == doc.restaurant_id

    with factory() as writer:
        content = PostLifecycleService(writer, ContentWritePolicy(), clock)
        post = content.create_post(
            owner, PostInput(dish_name="Bún chả", caption="Mới đăng", restaurant_name=venue)
        )
        deliver("PostCreated", "Mới đăng")
        content.update_post(owner, post.id, PostInput(caption="Đã sửa"))
        deliver("PostUpdated", "Đã sửa")
        content.delete_post(owner, post.id)
        deliver("PostDeleted", None)
