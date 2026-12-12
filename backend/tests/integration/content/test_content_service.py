"""Service-level S9 tests for feed single-pass projection, validation bounds, and contracts."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import update
from sqlalchemy.orm import Session

from tomateto.dataaccess.schema import posts
from tomateto.service_kit.errors import SharedValidationError as ValidationError
from tomateto.service_kit.pagination import PageRequest
from tomateto.service_kit.principal import ContentPrincipal as Principal
from tomateto.services.content.business.contracts import ContentWritePolicy, PostInput, RecipeInput
from tomateto.services.content.business.feed_service import FeedQueryService
from tomateto.services.content.business.post_service import PostLifecycleService
from tomateto.services.content.dataaccess.post_repo import PostRepository
from tomateto.services.content.domain.paging import PageRequest as RepositoryPageRequest


class FrozenClock:
    def now(self) -> datetime:
        return datetime(2030, 1, 1, tzinfo=UTC)


def test_latest_feed_skips_redundant_post_repo_hydration(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_repo_feed(
        self: PostRepository,
        mode: str,
        page: RepositoryPageRequest,
        viewer_id: int | None = None,
        blocked_user_ids: list[int] | None = None,
    ) -> object:
        raise AssertionError("PostRepository.list_feed must not be called")

    def fail_repo_author(
        self: PostRepository,
        author_id: int,
        page: RepositoryPageRequest,
        viewer_id: int | None = None,
    ) -> object:
        raise AssertionError("PostRepository.list_by_author must not be called")

    monkeypatch.setattr(PostRepository, "list_feed", fail_repo_feed)
    monkeypatch.setattr(PostRepository, "list_by_author", fail_repo_author)

    service = PostLifecycleService(session, ContentWritePolicy(), FrozenClock())
    created = service.create_post(Principal(1, "jti-1", 0), PostInput(dish_name="Cơm tấm"))
    feed_service = FeedQueryService(session)

    global_page = feed_service.latest(PageRequest.of(10), None)
    assert any(edge.node.id == created.id for edge in global_page.edges)

    author_page = feed_service.latest(PageRequest.of(10), None, author_id=1)
    assert any(edge.node.id == created.id for edge in author_page.edges)


def test_recipe_input_forbids_extra_fields() -> None:
    with pytest.raises(PydanticValidationError):
        RecipeInput.model_validate({"ingredients": ["Phở"], "unknown": 1})


@pytest.mark.parametrize("bad_id", [0, -1, 9_223_372_036_854_775_808])
def test_bigint_bounds_rejected_on_get_post_and_create_post(session: Session, bad_id: int) -> None:
    feed_service = FeedQueryService(session)
    with pytest.raises(ValidationError) as exc_get:
        feed_service.get_post(bad_id, None)
    assert exc_get.value.field_errors[0].field == "id"

    post_service = PostLifecycleService(session, ContentWritePolicy(), FrozenClock())
    with pytest.raises(ValidationError) as exc_create:
        post_service.create_post(
            Principal(1, "jti-1", 0), PostInput(dish_name="Phở", restaurant_id=bad_id)
        )
    assert exc_create.value.field_errors[0].field == "restaurantId"


def test_post_repository_find_viewable_filters_hidden_excluded_and_two_way_blocks(
    session: Session,
) -> None:
    class _FakeBlockLookup:
        def __init__(self, blocked: dict[int, frozenset[int]]) -> None:
            self._blocked = blocked

        def for_viewer(self, viewer_id: int) -> frozenset[int]:
            return self._blocked.get(viewer_id, frozenset())

    service = PostLifecycleService(session, ContentWritePolicy(), FrozenClock())
    visible_post = service.create_post(Principal(1, "jti-1", 0), PostInput(dish_name="Bún bò"))
    post_by_2 = service.create_post(Principal(2, "jti-2", 0), PostInput(dish_name="Phở gà"))
    hidden_post = service.create_post(Principal(1, "jti-1", 0), PostInput(dish_name="Bún riêu"))
    session.execute(update(posts).where(posts.c.id == hidden_post.id).values(is_hidden=True))

    repo = PostRepository(session)
    found = repo.find_viewable(visible_post.id, viewer_id=2)
    assert found is not None
    assert found.id == visible_post.id

    assert repo.find_viewable(hidden_post.id, viewer_id=2) is None
    assert repo.find_viewable(visible_post.id, viewer_id=2, excluded_user_ids={1}) is None

    blocked_repo = PostRepository(
        session, block_lookup=_FakeBlockLookup({1: frozenset({2}), 2: frozenset({1})})
    )
    assert blocked_repo.find_viewable(visible_post.id, viewer_id=2) is None
    assert blocked_repo.find_viewable(post_by_2.id, viewer_id=1) is None


def test_post_repository_list_by_author_filters_excluded_user_ids(session: Session) -> None:
    service = PostLifecycleService(session, ContentWritePolicy(), FrozenClock())
    created = service.create_post(Principal(1, "jti-1", 0), PostInput(dish_name="Bánh mì"))

    repo = PostRepository(session)
    page = RepositoryPageRequest(first=10)

    included = repo.list_by_author(1, page, viewer_id=2)
    assert any(item.id == created.id for item in included.items)

    excluded = repo.list_by_author(1, page, viewer_id=2, excluded_user_ids={1})
    assert excluded.items == ()
    assert excluded.has_next_page is False
    assert excluded.end_cursor is None


def test_post_repository_count_visible_by_author_excludes_hidden(session: Session) -> None:
    service = PostLifecycleService(session, ContentWritePolicy(), FrozenClock())
    repo = PostRepository(session)
    baseline = repo.count_visible_by_author(1)

    service.create_post(Principal(1, "jti-1", 0), PostInput(dish_name="Mì Quảng"))
    hidden_post = service.create_post(Principal(1, "jti-1", 0), PostInput(dish_name="Cao lầu"))
    session.execute(update(posts).where(posts.c.id == hidden_post.id).values(is_hidden=True))

    assert repo.count_visible_by_author(1) == baseline + 1
