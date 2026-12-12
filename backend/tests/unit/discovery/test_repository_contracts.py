"""Check cursor contracts and metadata without a database."""

from decimal import Decimal

import pytest

from tomateto.service_kit.domain_base import Base
from tomateto.service_kit.errors import ValidationError
from tomateto.services.discovery.dataaccess.ranked_cursor import (
    RankedCursorCodec,
    SearchCursor,
    TrendingCursor,
)
from tomateto.services.discovery.domain.chat import ChatSession
from tomateto.services.discovery.domain.trending import TrendingPostSnapshot


def test_discovery_models_have_no_foreign_service_table_dependencies() -> None:
    assert not ChatSession.__table__.c.user_id.foreign_keys
    assert not TrendingPostSnapshot.__table__.c.post_id.foreign_keys
    assert {
        "chat_sessions",
        "trending_runs",
        "trending_post_snapshots",
    } <= Base.metadata.tables.keys()
    list(Base.metadata.sorted_tables)


def test_ranked_cursor_checks_kind_scope_and_run() -> None:
    codec = RankedCursorCodec()
    search = codec.encode_search(3, 1, 14, scope="search:pho")
    assert codec.decode(search, "SEARCH", scope="search:pho") == SearchCursor(3, 1, 14)
    with pytest.raises(ValidationError):
        codec.decode(search, "SEARCH", scope="search:bun")
    with pytest.raises(ValidationError):
        codec.decode(search, "TRENDING", scope="search:pho")
    ranked = codec.encode_trending(5, Decimal("3.7"), 9, scope="viewer:1")
    assert codec.decode(ranked, "TRENDING", run_id=5, scope="viewer:1") == TrendingCursor(
        5, Decimal("3.7"), 9
    )
    with pytest.raises(ValidationError):
        codec.decode(ranked, "TRENDING", run_id=6, scope="viewer:1")


def test_nearby_rejects_invalid_coordinates_without_querying() -> None:
    import pytest

    from tomateto.service_kit.errors import ValidationError
    from tomateto.services.discovery.dataaccess.search_repository import nearby_parameters

    with pytest.raises(ValidationError) as error:
        nearby_parameters(91.0, 106.0, 5000)
    assert error.value.field_errors[0].code == "LOCATION_INVALID"
