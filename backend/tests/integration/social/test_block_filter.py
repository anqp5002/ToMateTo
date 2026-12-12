from typing import cast

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.support.factories import insert_user
from tests.support.query_counter import count_queries
from tomateto.service_kit.clock import Clock
from tomateto.service_kit.graphql_context import RequestContext, RequestScope
from tomateto.services.social.business.block_filter import BlockFilter
from tomateto.services.social.dataaccess.block_repository import BlockRepository
from tomateto.services.social.presentation.graphql.block_filter_context import block_filter_for


def test_tc_be_1405_block_cached_and_direction(db_session: Session) -> None:
    connection = db_session.connection()
    viewer, outgoing, incoming = [insert_user(connection) for _ in range(3)]
    db_session.execute(
        text("INSERT INTO user_blocks VALUES (:a, :b, now()), (:c, :a, now())"),
        {"a": viewer, "b": outgoing, "c": incoming},
    )
    filters = BlockFilter(BlockRepository(db_session))
    with count_queries(connection) as queries:
        for _ in range(5):
            assert filters.for_viewer(viewer) == frozenset({outgoing, incoming})
        for author in [viewer, outgoing, incoming] * 7:
            filters.is_blocked(viewer, author)
    print(f"block filter: {queries.count} queries")
    assert queries.count == 1
    assert BlockFilter(BlockRepository(db_session), two_way=False).for_viewer(viewer) == frozenset(
        {outgoing}
    )
    assert filters.for_viewer(None) == frozenset()


def test_block_flag_and_request_cache(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    class Scope:
        session = db_session

    connection = db_session.connection()
    viewer, incoming = insert_user(connection), insert_user(connection)
    db_session.execute(
        text("INSERT INTO user_blocks (blocker_id, blocked_id) VALUES (:a, :b)"),
        {"a": incoming, "b": viewer},
    )
    monkeypatch.setenv("BLOCK_TWO_WAY", "false")
    context = RequestContext(None, cast(RequestScope, Scope()), Clock())
    assert block_filter_for(context) is block_filter_for(context)
    assert block_filter_for(context).for_viewer(viewer) == frozenset()
    monkeypatch.setenv("BLOCK_TWO_WAY", "true")
    other = RequestContext(None, cast(RequestScope, Scope()), Clock())
    assert block_filter_for(other).for_viewer(viewer) == frozenset({incoming})
