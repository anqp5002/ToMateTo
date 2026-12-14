"""Check cursor contracts and metadata without a database."""

from decimal import Decimal

import pytest

from tomateto.domain.base import Base
from tomateto.service_kit.domain_errors import ValidationError
from tomateto.service_kit.pagination import (
    CursorCodec,
    SearchCursor,
    TrendingCursor,
)
from tomateto.services.discovery.domain.assistant.chat import ChatSession
from tomateto.services.discovery.domain.discovery.trending import TrendingPostSnapshot


def test_parent_tables_are_resolved_in_shared_metadata() -> None:
    assert ChatSession.__table__.c.user_id.references(Base.metadata.tables["users"].c.id)
    assert TrendingPostSnapshot.__table__.c.post_id.references(Base.metadata.tables["posts"].c.id)
    assert {"users", "posts", "dishes", "tags"} <= Base.metadata.tables.keys()
    list(Base.metadata.sorted_tables)


def test_ranked_cursor_checks_kind_scope_and_run() -> None:
    codec = CursorCodec()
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


def test_ranked_cursors_reject_nonpositive_identifiers() -> None:
    codec = CursorCodec()
    with pytest.raises(ValidationError):
        codec.decode(codec.encode_search(2, 1, 0), "SEARCH")
    with pytest.raises(ValidationError):
        codec.decode(codec.encode_trending(0, Decimal("3"), 1), "TRENDING")
    with pytest.raises(ValidationError):
        codec.decode(codec.encode_trending(1, Decimal("3"), -1), "TRENDING")


def test_nearby_rejects_invalid_coordinates_without_querying() -> None:
    import pytest

    from tomateto.service_kit.domain_errors import ValidationError
    from tomateto.services.discovery.dataaccess.discovery.search_repository import nearby_parameters

    with pytest.raises(ValidationError) as error:
        nearby_parameters(91.0, 106.0, 5000)
    assert error.value.field_errors[0].code == "LOCATION_INVALID"
