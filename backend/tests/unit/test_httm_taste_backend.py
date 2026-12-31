"""Comprehensive unit & HTTP tests for HTTM Taste Intelligence (H1–H4, D2–D4; T01–T18)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.errors import (
    CONFLICT,
    INTEGRATION_UNAVAILABLE,
    NOT_AVAILABLE,
    RATE_LIMITED,
    UNAUTHENTICATED,
    AuthorizationError,
    BusinessRuleError,
    IntegrationError,
    SharedDomainError,
    ValidationError,
)
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.principal import (
    TEST_KEY,
    Principal,
    sign,
    sign_service_call,
)
from tomateto.services.content.domain.records import compute_recipe_version
from tomateto.services.discovery.app import create_app as create_discovery_app
from tomateto.services.discovery.business.taste_analyzer import (
    AnalyzerConflictError,
    AnalyzerValidationError,
    TasteAnalyzerService,
    deterministic_analyze,
    scrub_pii,
    segment_taste_text,
)
from tomateto.services.discovery.business.taste_browse import (
    FallbackLocalVisibilityGateway,
    TasteBrowseRequest,
    TasteBrowseService,
    refresh_taste_snapshot,
    rollback_taste_policy,
)
from tomateto.services.discovery.business.taste_detail import (
    HttpTasteSourcesGateway,
    StaticTasteSourcesGateway,
    TasteDetailService,
    TastePostSource,
    build_grounded_hints,
)
from tomateto.services.discovery.business.taste_profile_events import (
    TasteEventCommand,
    TasteEventsService,
    TasteProfileService,
)
from tomateto.services.discovery.business.taste_ranking import (
    RankCandidate,
    TastePreferenceSpec,
    adjust_perceived_level,
    compute_affinity,
    compute_user_bias,
    rank_candidates,
)
from tomateto.services.discovery.dataaccess.taste_repository import (
    BrowsePostSeed,
    InMemoryTasteStore,
    TasteEvidenceRecord,
    TastePolicyRecord,
    TasteSnapshotEntry,
)
from tomateto.services.discovery.integration.ai_adapter import AiAdapterFake, AiCompletion
from tomateto.services.discovery.worker import _build_parser as build_worker_parser


class FixedClock(Clock):
    def __init__(self, current: datetime) -> None:
        self._current = current

    def now(self) -> datetime:
        return self._current

    def advance(self, delta: timedelta) -> None:
        self._current = self._current + delta


def _ctx(
    user_id: int | None,
    request_id: str = "req-ctx-1",
    *,
    principal: Principal | None = None,
    clock: Clock | None = None,
) -> RequestContext:
    resolved = principal or (
        Principal(user_id=user_id, jti=uuid4(), version=0) if user_id is not None else None
    )
    return RequestContext(
        scope=None,  # type: ignore[arg-type]
        clock=clock or Clock(),
        principal=resolved,
        request_id=request_id,
    )


# ---------------------------------------------------------------------------
# D2: Content recipeVersion determinism
# ---------------------------------------------------------------------------


def test_compute_recipe_version_is_deterministic_and_null_when_empty() -> None:
    assert compute_recipe_version(501, 1, [], []) is None
    assert compute_recipe_version(501, 1, ["  "], ["\n"]) is None
    v1 = compute_recipe_version(501, 7, ["Bún", "Sa tế"], ["Nấu nước dùng", "Nêm sa tế"])
    v2 = compute_recipe_version(501, 7, [" Bún ", "Sa   tế"], ["Nấu nước dùng", "Nêm sa tế"])
    v3 = compute_recipe_version(501, 8, ["Bún", "Sa tế"], ["Nấu nước dùng", "Nêm sa tế"])
    assert v1 is not None
    assert v1 == v2
    assert v1 != v3


# ---------------------------------------------------------------------------
# H2 (T01): Taste Profile — 0 vs omitted, optimistic concurrency, idempotency
# ---------------------------------------------------------------------------


def test_t01_profile_zero_vs_omitted_revision_conflict_and_idempotency() -> None:
    clock = FixedClock(datetime(2026, 12, 31, 10, 0, tzinfo=UTC))
    store = InMemoryTasteStore()
    svc = TasteProfileService(store, clock)

    # Guest cannot read or write profile
    with pytest.raises(AuthorizationError) as exc_guest:
        svc.my_taste_profile(None)
    assert exc_guest.value.code == UNAUTHENTICATED

    p1 = Principal(user_id=10, jti=uuid4(), version=0)
    empty = svc.my_taste_profile(p1)
    assert empty.revision == 0
    assert empty.preferences == ()

    # Save SPICY=0 (avoid), omit SWEET (different from 0!)
    saved = svc.put_taste_profile(
        p1,
        request_id="req-prof-1",
        expected_revision=0,
        preferences=[TastePreferenceSpec(axis="SPICY", target=0, weight=3)],
    )
    assert saved.revision == 1
    assert len(saved.preferences) == 1
    assert saved.preferences[0].axis == "SPICY"
    assert saved.preferences[0].target == 0

    # Idempotent retry with same requestId and payload returns revision 1 without bumping
    replayed = svc.put_taste_profile(
        p1,
        request_id="req-prof-1",
        expected_revision=0,
        preferences=[TastePreferenceSpec(axis="SPICY", target=0, weight=3)],
    )
    assert replayed.revision == 1

    # Same requestId with different payload raises CONFLICT
    with pytest.raises(BusinessRuleError) as exc_dup:
        svc.put_taste_profile(
            p1,
            request_id="req-prof-1",
            expected_revision=0,
            preferences=[TastePreferenceSpec(axis="SPICY", target=2, weight=3)],
        )
    assert exc_dup.value.code == CONFLICT

    # Concurrent stale device (expectedRevision=0 when server is 1) raises CONFLICT on field
    with pytest.raises(BusinessRuleError) as exc_stale:
        svc.put_taste_profile(
            p1,
            request_id="req-prof-2",
            expected_revision=0,
            preferences=[TastePreferenceSpec(axis="SPICY", target=2, weight=3)],
        )
    assert exc_stale.value.code == CONFLICT
    assert any(fe.field == "expectedRevision" for fe in exc_stale.value.field_errors)


# ---------------------------------------------------------------------------
# H3 / H4 (T02, T03, T05, T06, T13, T14): Table 3.1, session flip, hard filter,
# nearby 5km boundary + restaurant grouping, ACL fail-closed, cursor staleness
# ---------------------------------------------------------------------------


def test_t03_t05_table_3_1_formula_and_hard_filter_and_session_override() -> None:
    profile = [
        TastePreferenceSpec(axis="SPICY", target=2, weight=3),
        TastePreferenceSpec(axis="SWEET", target=2, weight=1),
    ]
    cands = [
        RankCandidate(
            post_id=1,
            dish_id=8,
            dish_name="Bún bò A",
            visible=True,
            hidden=False,
            levels={"SPICY": 3.0, "SWEET": 2.0},
            trusted_axes=frozenset({"SPICY", "SWEET"}),
        ),
        RankCandidate(
            post_id=2,
            dish_id=8,
            dish_name="Bún bò B",
            visible=True,
            hidden=False,
            levels={"SPICY": 2.0, "SWEET": 3.0},
            trusted_axes=frozenset({"SPICY", "SWEET"}),
        ),
        RankCandidate(
            post_id=3,
            dish_id=9,
            dish_name="Phở thiếu cay",
            visible=True,
            hidden=False,
            levels={"SWEET": 2.0},
            trusted_axes=frozenset(),
        ),
    ]

    # Profile p=(2,2), w=(3,1): B=93.75 > A=81.25
    res1 = rank_candidates(profile=profile, intent=[], candidates=cands, surface="FEED")
    assert [(h.candidate.post_id, h.match_score) for h in res1.hits[:2]] == [
        (2, 93.75),
        (1, 81.25),
    ]

    # Session intent overrides SPICY=3: A=100 > B=75 (saved profile untouched!)
    res2 = rank_candidates(
        profile=profile,
        intent=[TastePreferenceSpec(axis="SPICY", target=3, weight=3)],
        candidates=cands,
        surface="FEED",
    )
    assert [(h.candidate.post_id, h.match_score) for h in res2.hits[:2]] == [
        (1, 100.0),
        (2, 75.0),
    ]
    assert "SESSION_MATCH" in res2.hits[0].reasons

    # Hard constraint SPICY maximum=1 excludes levels 2-4 AND missing/untrusted!
    res3 = rank_candidates(
        profile=profile,
        intent=[TastePreferenceSpec(axis="SPICY", target=1, weight=3, maximum=1)],
        candidates=cands,
        surface="FEED",
    )
    assert res3.hits == ()


def test_t06_t13_t14_browse_acl_fail_closed_nearby_5km_and_cursor_conflict() -> None:
    now = datetime(2026, 12, 31, 10, 0, tzinfo=UTC)
    clock = FixedClock(now)
    store = InMemoryTasteStore()
    store.save_profile(
        1,
        new_revision=1,
        preferences=[
            TastePreferenceSpec(axis="SPICY", target=2, weight=3),
            TastePreferenceSpec(axis="SWEET", target=2, weight=1),
        ],
        request_id="r1",
        payload_hash="h1",
        now=now,
    )
    store.save_policy(
        TastePolicyRecord(
            version="H-3.1-test",
            active_snapshot_id="snap-1",
            previous_version=None,
            is_active=True,
            metrics_json={},
            reason="test",
        ),
        now,
    )
    # Center (10.78, 106.70); 1 deg lat ~= 111,195 m -> ~4990m vs ~5100m
    store.candidates = [
        BrowsePostSeed(
            post_id=101,
            author_id=2,
            dish_id=8,
            dish_name="Bún bò Huế",
            caption="Ít cay ngon",
            restaurant_id=50,
            restaurant_name="Quán Gần",
            latitude=10.78 + 0.0445,  # ~4948 m <= 5000m
            longitude=106.70,
            created_at=now,
            is_trending=False,
        ),
        BrowsePostSeed(
            post_id=102,
            author_id=2,
            dish_id=9,
            dish_name="Bún bò Đặc biệt",
            caption="Cùng quán gần",
            restaurant_id=50,
            restaurant_name="Quán Gần",
            latitude=10.78 + 0.0445,
            longitude=106.70,
            created_at=now - timedelta(minutes=1),
            is_trending=True,
        ),
        BrowsePostSeed(
            post_id=103,
            author_id=3,
            dish_id=8,
            dish_name="Bún bò Xa",
            caption="Ngoài 5km",
            restaurant_id=51,
            restaurant_name="Quán Xa",
            latitude=10.78 + 0.0460,  # ~5115 m > 5000m
            longitude=106.70,
            created_at=now - timedelta(minutes=2),
            is_trending=True,
        ),
    ]
    store.save_snapshot_rows(
        [
            TasteSnapshotEntry(
                snapshot_id="snap-1",
                post_id=101,
                content_revision=1,
                axis="SPICY",
                dish_id=8,
                restaurant_id=50,
                recipe_version=None,
                mean_level=1.0,
                trusted=True,
                sample_count=4,
                effective_n=4.0,
                std_dev=0.2,
            ),
            TasteSnapshotEntry(
                snapshot_id="snap-1",
                post_id=102,
                content_revision=1,
                axis="SPICY",
                dish_id=9,
                restaurant_id=50,
                recipe_version=None,
                mean_level=3.0,
                trusted=True,
                sample_count=4,
                effective_n=4.0,
                std_dev=0.2,
            ),
        ],
        now,
    )

    svc = TasteBrowseService(
        store,
        FallbackLocalVisibilityGateway({101: 1, 102: 1, 103: 1}),
        clock,
        signing_key=TEST_KEY,
    )

    # NEARBY within 5000m: excludes 103 (>5000m) and groups 101+102 into 1 restaurant hit
    nearby = svc.browse(
        TasteBrowseRequest(
            surface="NEARBY",
            session_id="sess-1",
            intent=(TastePreferenceSpec(axis="SPICY", target=1, weight=3, maximum=1),),
            latitude=10.78,
            longitude=106.70,
            radius_meters=5000,
        ),
        ctx=_ctx(1),
    )
    assert nearby.strategy == "PERSONALIZED"
    assert not nearby.used_default_location
    assert len(nearby.hits) == 1
    assert nearby.hits[0].post_id == 101
    assert nearby.hits[0].place is not None
    assert nearby.hits[0].place.id == "50"
    assert nearby.hits[0].place.distance_meters <= 5000

    # FEED pagination + stale cursor returns CONFLICT on `after`
    page1 = svc.browse(
        TasteBrowseRequest(surface="FEED", session_id="sess-1", intent=(), first=1),
        ctx=_ctx(1),
    )
    assert len(page1.hits) == 1
    assert page1.has_next_page and page1.end_cursor is not None
    with pytest.raises(BusinessRuleError) as exc_stale:
        svc.browse(
            TasteBrowseRequest(
                surface="FEED",
                session_id="sess-1",
                intent=(TastePreferenceSpec(axis="SPICY", target=1, weight=3),),
                first=1,
                after=page1.end_cursor,
            ),
            ctx=_ctx(1),
        )
    assert exc_stale.value.code == CONFLICT
    assert any(fe.field == "after" for fe in exc_stale.value.field_errors)

    # ACL outage fails closed with INTEGRATION_UNAVAILABLE (never returns unverified list!)
    class FailingAcl:
        def check_visibility(self, post_ids: Any, *, ctx: RequestContext) -> dict[int, int]:
            raise IntegrationError("Content down")

    failing_svc = TasteBrowseService(store, FailingAcl(), clock, signing_key=TEST_KEY)
    with pytest.raises(IntegrationError) as exc_acl:
        failing_svc.browse(
            TasteBrowseRequest(surface="FEED", session_id="sess-1", intent=()),
            ctx=_ctx(1),
        )
    assert exc_acl.value.code == INTEGRATION_UNAVAILABLE


# ---------------------------------------------------------------------------
# D2 (T09, T10, T11): Events batch atomicity, clock skew, hide/undo, RATE_LEVEL
# ---------------------------------------------------------------------------


def test_t09_t10_t11_taste_events_atomic_clock_hide_undo_and_tasting() -> None:
    now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
    clock = FixedClock(now)
    store = InMemoryTasteStore()
    store.candidates = [
        BrowsePostSeed(
            post_id=501,
            author_id=2,
            dish_id=8,
            dish_name="Bún bò",
            caption="Cay",
            restaurant_id=None,
            restaurant_name=None,
            latitude=None,
            longitude=None,
            created_at=now,
        )
    ]
    browse_svc = TasteBrowseService(
        store, FallbackLocalVisibilityGateway({501: 1}), clock, signing_key=TEST_KEY
    )
    events_svc = TasteEventsService(store, clock)
    p1 = Principal(user_id=10, jti=uuid4(), version=0)
    p2 = Principal(user_id=20, jti=uuid4(), version=0)

    page = browse_svc.browse(
        TasteBrowseRequest(surface="FEED", session_id="s1", intent=()),
        ctx=_ctx(None, "r1", principal=p1, clock=clock),
    )
    hit_token = page.hits[0].token

    # Another user CANNOT reuse p1's token (T11)
    with pytest.raises(AuthorizationError) as exc_other:
        events_svc.record_events(
            p2,
            [
                TasteEventCommand(
                    event_id="e-steal",
                    token=hit_token,
                    action="IMPRESSION",
                    observed_at=now,
                )
            ],
        )
    assert exc_other.value.code == NOT_AVAILABLE

    # Future timestamp > +5min rejected atomically (entire batch fails!)
    with pytest.raises(ValidationError):
        events_svc.record_events(
            p1,
            [
                TasteEventCommand(
                    event_id="e-ok",
                    token=hit_token,
                    action="IMPRESSION",
                    observed_at=now,
                ),
                TasteEventCommand(
                    event_id="e-future",
                    token=hit_token,
                    action="NOT_INTERESTED",
                    observed_at=now + timedelta(minutes=10),
                ),
            ],
        )
    assert store.get_event(10, "e-ok") is None
    assert 501 not in store.list_hidden_posts(10)

    # Hide immediately excludes post; UNDO_HIDE restores it
    res_hide = events_svc.record_events(
        p1,
        [
            TasteEventCommand(
                event_id="e-hide",
                token=hit_token,
                action="NOT_INTERESTED",
                observed_at=now,
            )
        ],
    )
    assert res_hide[0].accepted
    assert 501 in store.list_hidden_posts(10)

    # Idempotent retry same eventId + same payload returns accepted=True
    res_retry = events_svc.record_events(
        p1,
        [
            TasteEventCommand(
                event_id="e-hide",
                token=hit_token,
                action="NOT_INTERESTED",
                observed_at=now,
            )
        ],
    )
    assert res_retry[0].accepted

    # Same eventId + different payload raises CONFLICT
    with pytest.raises(BusinessRuleError) as exc_conflict:
        events_svc.record_events(
            p1,
            [
                TasteEventCommand(
                    event_id="e-hide",
                    token=hit_token,
                    action="MATCH",
                    observed_at=now,
                )
            ],
        )
    assert exc_conflict.value.code == CONFLICT

    events_svc.record_events(
        p1,
        [
            TasteEventCommand(
                event_id="e-undo",
                token=hit_token,
                action="UNDO_HIDE",
                observed_at=now,
            )
        ],
    )
    assert 501 not in store.list_hidden_posts(10)


# ---------------------------------------------------------------------------
# D4 (T07, T08): Grounded step-3 sa tế hints, X4 anti-hallucination, rate limit,
# TOO_HIGH next-time side-serving, discardDraft
# ---------------------------------------------------------------------------


def test_t07_t08_detail_grounded_step3_x4_guards_and_too_high_memory() -> None:
    now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
    clock = FixedClock(now)
    store = InMemoryTasteStore()
    rv = "recipe-501-r7-abc"
    src_map = {
        501: TastePostSource(
            post_id=501,
            content_revision=7,
            dish_id=8,
            dish_name="Bún bò Huế",
            restaurant_id=None,
            caption="Bún bò nấu nhà",
            feeling="Cay ngon",
            price_range=None,
            recipe_version=rv,
            ingredients=("Bún", "Sa tế", "Ớt lát"),
            instructions=(
                "Chuẩn bị bún",
                "Nấu nước dùng",
                "Nêm sa tế vừa ăn",
                "Dọn ớt riêng",
            ),
        ),
        502: TastePostSource(
            post_id=502,
            content_revision=1,
            dish_id=9,
            dish_name="Phở quán",
            restaurant_id=10,
            caption="Ăn tại quán",
            feeling=None,
            price_range="FROM_50K_TO_100K",
            recipe_version=None,
            ingredients=(),
            instructions=(),
        ),
    }

    # Hallucinating AI tries to invent "2 muỗng" when source only said "vừa ăn" -> rejected!
    hallucinating_ai = AiAdapterFake(
        AiCompletion(
            content="Cho 2 muỗng sa tế vào bước 3.",
            draft={"stepIndex": 2, "recipeVersion": rv},
        )
    )
    svc = TasteDetailService(
        store, StaticTasteSourcesGateway(src_map), clock, ai_provider=hallucinating_ai
    )
    events_svc = TasteEventsService(store, clock)
    p1 = Principal(user_id=10, jti=uuid4(), version=0)
    p2 = Principal(user_id=20, jti=uuid4(), version=0)

    # Post without recipe -> hints=[], canAdjust=False, AI NOT called
    d_no_recipe = svc.taste_detail(
        p1,
        session_id="s1",
        post_id=502,
        intent=(),
        ctx=_ctx(None, "r0", principal=p1, clock=clock),
    )
    assert d_no_recipe.hints == ()
    assert not d_no_recipe.can_adjust
    assert hallucinating_ai.calls == []

    # Post 501 -> grounded hint at index 2 (UI step 3: Nêm sa tế vừa ăn), NOT step 4 (Dọn ớt riêng)
    d501 = svc.taste_detail(
        p1,
        session_id="s1",
        post_id=501,
        intent=(TastePreferenceSpec(axis="SPICY", target=1, weight=3),),
        ctx=_ctx(None, "r1", principal=p1, clock=clock),
    )
    assert d501.can_adjust
    assert len(d501.hints) == 1
    assert d501.hints[0].step_index == 2
    assert d501.hints[0].ingredient_index == 1
    assert hallucinating_ai.calls == []  # Query NEVER invokes X4!

    # Explicit adjust -> hallucinated "2 muỗng" is rejected, safe qualitative guidance returned!
    adj1 = svc.adjust_recipe(
        p1,
        request_id="adj-1",
        token=d501.token,
        recipe_version=rv,
        axis="SPICY",
        servings=None,
        ctx=_ctx(None, "r2", principal=p1, clock=clock),
    )
    assert adj1.step_index == 2
    assert adj1.original_step == "Nêm sa tế vừa ăn"
    assert "2 muỗng" not in adj1.suggestion
    assert len(hallucinating_ai.calls) == 1

    # Idempotent retry same requestId does NOT double-call AI
    adj1_retry = svc.adjust_recipe(
        p1,
        request_id="adj-1",
        token=d501.token,
        recipe_version=rv,
        axis="SPICY",
        servings=None,
        ctx=_ctx(None, "r3", principal=p1, clock=clock),
    )
    assert adj1_retry.draft_id == adj1.draft_id
    assert len(hallucinating_ai.calls) == 1

    # Wrong recipeVersion -> CONFLICT
    with pytest.raises(BusinessRuleError) as exc_ver:
        svc.adjust_recipe(
            p1,
            request_id="adj-wrong-ver",
            token=d501.token,
            recipe_version="stale-version",
            axis="SPICY",
            servings=None,
            ctx=_ctx(None, "r4", principal=p1, clock=clock),
        )
    assert exc_ver.value.code == CONFLICT

    # Record TOO_HIGH post-cook feedback -> next adjust recommends serving sa tế on the side!
    events_svc.record_events(
        p1,
        [
            TasteEventCommand(
                event_id="evt-too-high",
                token=d501.token,
                action="TOO_HIGH",
                observed_at=now,
                draft_id=adj1.draft_id,
                axis="SPICY",
                perceived_level=4,
            )
        ],
    )
    adj2 = svc.adjust_recipe(
        p1,
        request_id="adj-2",
        token=d501.token,
        recipe_version=rv,
        axis="SPICY",
        servings=4,
        ctx=_ctx(None, "r5", principal=p1, clock=clock),
    )
    assert "riêng" in adj2.suggestion.lower()

    # Other user cannot see or discard p1's draft
    with pytest.raises(AuthorizationError) as exc_foreign:
        svc.discard_draft(p2, draft_id=adj2.draft_id, request_id="disc-bad")
    assert exc_foreign.value.code == NOT_AVAILABLE

    # Owner discard is idempotent
    assert svc.discard_draft(p1, draft_id=adj2.draft_id, request_id="disc-1") is True
    assert svc.discard_draft(p1, draft_id=adj2.draft_id, request_id="disc-1") is True

    # Rate limit: 5 calls per 10 minutes -> 6th unique call raises RATE_LIMITED with retryAfter
    for idx in range(3, 6):
        svc.adjust_recipe(
            p1,
            request_id=f"adj-{idx}",
            token=d501.token,
            recipe_version=rv,
            axis="SPICY",
            servings=None,
            ctx=_ctx(None, f"rl-{idx}", principal=p1, clock=clock),
        )
    with pytest.raises(SharedDomainError) as exc_rl:
        svc.adjust_recipe(
            p1,
            request_id="adj-6",
            token=d501.token,
            recipe_version=rv,
            axis="SPICY",
            servings=None,
            ctx=_ctx(None, "rl-6", principal=p1, clock=clock),
        )
    assert exc_rl.value.code == RATE_LIMITED
    assert exc_rl.value.retry_after_seconds is not None and exc_rl.value.retry_after_seconds >= 1

    # Standalone RATE_LEVEL works even on post without recipe (502), level=0 valid!
    receipts = events_svc.record_events(
        p1,
        [
            TasteEventCommand(
                event_id="evt-rate-0",
                token=d_no_recipe.token,
                action="RATE_LEVEL",
                observed_at=now,
                axis="SPICY",
                perceived_level=0,
            )
        ],
    )
    assert receipts[0].accepted


# ---------------------------------------------------------------------------
# D3 (T12, T15): Segmenter, PII scrub, v2 analyzer HTTP endpoint + 409 conflict
# ---------------------------------------------------------------------------


def test_t12_t15_d3_segmenter_pii_and_internal_analyze_v2_endpoint() -> None:
    assert "[redacted]" in scrub_pii("Liên hệ test@example.com hoặc 0912345678")

    # Multi-dish sentence splits cleanly when both dishes are confirmed
    segs = segment_taste_text(
        "Chè ngọt vừa, canh mặn quá",
        primary_dish_id=1,
        primary_dish_name="Chè",
        known_dishes={"Canh": 2},
    )
    assert [(s.dish_id, s.status) for s in segs] == [(1, "ACCEPTED"), (2, "ACCEPTED")]

    # When only "Chè" is confirmed, "canh" clause is quarantined as PENDING_REVIEW
    segs_partial = segment_taste_text(
        "Chè ngọt vừa, canh mặn quá",
        primary_dish_id=1,
        primary_dish_name="Chè",
    )
    assert segs_partial[0].status == "ACCEPTED" and segs_partial[0].dish_id == 1
    assert segs_partial[1].status == "PENDING_REVIEW" and segs_partial[1].dish_id is None

    # Non-taste noise & plain dish names quarantined
    noise = segment_taste_text(
        "Dầu dính bàn nhiều quá", primary_dish_id=1, primary_dish_name="Bún bò"
    )
    assert noise[0].status == "PENDING_REVIEW"

    # Reference sentence matches An's response.json contract
    ref = deterministic_analyze(
        {
            "schemaVersion": "2",
            "requestId": "req-001",
            "sourceRevision": "post501.r7.s1",
            "text": "Nước dùng rất cay nhưng đúng gu mình, mình thích lắm.",
        }
    )
    assert ref["axes"]["SPICY"]["level"] == 4
    assert ref["axes"]["SPICY"]["levelNeedsReview"] is False
    assert ref["axes"]["SPICY"]["sentimentNeedsReview"] is True
    assert ref["axes"]["SWEET"]["present"] is False
    assert ref["axes"]["SWEET"]["level"] is None

    # Service layer: 409 conflict on reused requestId with different text
    analyzer = TasteAnalyzerService()
    r1 = analyzer.analyze(
        {
            "schemaVersion": "2",
            "requestId": "r-unique",
            "sourceRevision": "p1.r1.s1",
            "text": "Nước dùng ít cay rất thanh.",
        }
    )
    assert r1["axes"]["SPICY"]["level"] == 1
    with pytest.raises(AnalyzerConflictError):
        analyzer.analyze(
            {
                "schemaVersion": "2",
                "requestId": "r-unique",
                "sourceRevision": "p1.r1.s1",
                "text": "Rất mặn và gắt.",
            }
        )
    with pytest.raises(AnalyzerValidationError):
        analyzer.analyze(
            {
                "schemaVersion": "2",
                "requestId": "r-bad",
                "sourceRevision": "p1.r1.s1",
                "text": "   ",
            }
        )


# ---------------------------------------------------------------------------
# H4 (T16, T18): Bias calibration, affinity, snapshot publish & rollback
# ---------------------------------------------------------------------------


def test_t16_t18_bias_affinity_snapshot_publish_and_rollback() -> None:
    b0, cal0 = compute_user_bias([0.5, 0.3], min_shared=3)
    assert b0 == 0.0 and not cal0
    b1, cal1 = compute_user_bias([0.6, 0.6, 0.6, 0.6, 0.6], lambda_param=5.0, min_shared=3)
    assert cal1 and pytest.approx(b1, abs=1e-6) == 0.3
    # Reviewer +0.4, viewer -0.6 on raw 3 -> 3 - 0.4 + (-0.6) = 2.0 (THIET_KE §3.3!)
    assert adjust_perceived_level(3.0, author_bias=0.4, viewer_bias=-0.6) == pytest.approx(2.0)

    # Affinity disabled when session_count < 2
    assert compute_affinity([(0.0, 1.0)], session_count=1) == 0.0
    assert compute_affinity([(0.0, 1.0), (0.0, 1.0)], session_count=2) == pytest.approx(0.4)

    now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
    clock = FixedClock(now)
    store = InMemoryTasteStore()
    # Spam capping: same author submits 5 entries -> still 1 capped sample!
    for idx in range(5):
        store.upsert_evidence(
            TasteEvidenceRecord(
                source_id=f"spam-{idx}",
                content_revision=1,
                segment_id="s1",
                post_id=501,
                dish_id=8,
                axis="SPICY",
                model_version="v33",
                source_kind="TASTING",
                author_id=99,
                present=True,
                level=4,
                expected_level=4.0,
                sentiment="POSITIVE",
                level_needs_review=False,
                sentiment_needs_review=False,
                presence_score=0.95,
                level_score=0.9,
                sentiment_score=0.9,
                review_status="ACCEPTED",
                trusted=True,
                created_at=now,
            ),
            now,
        )
    pol1 = refresh_taste_snapshot(store, clock=clock, policy_version="H-3.1-v1")
    assert pol1.is_active
    assert pol1.active_snapshot_id is not None
    rows = store.load_snapshot_for_posts(pol1.active_snapshot_id, [501])[501]
    assert rows[0].sample_count == 1  # Same-author spam capped to 1 vote!

    refresh_taste_snapshot(store, clock=clock, policy_version="H-3.1-v2")
    active_after = store.get_active_policy()
    assert active_after is not None and active_after.version == "H-3.1-v2"

    rolled = rollback_taste_policy(store, clock=clock)
    assert rolled is not None and rolled.version == "H-3.1-v1"


# ---------------------------------------------------------------------------
# End-to-end Discovery FastAPI HTTP test (GraphQL + /internal/v2/taste/analyze)
# ---------------------------------------------------------------------------


def test_discovery_fastapi_graphql_and_internal_v2_analyze_http() -> None:
    now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
    clock = FixedClock(now)
    store = InMemoryTasteStore()
    store.candidates = [
        BrowsePostSeed(
            post_id=501,
            author_id=2,
            dish_id=8,
            dish_name="Bún bò Huế",
            caption="Ít cay",
            restaurant_id=None,
            restaurant_name=None,
            latitude=None,
            longitude=None,
            created_at=now,
            is_trending=True,
        )
    ]

    class _DummySession:
        def close(self) -> None:
            pass

    app: FastAPI = create_discovery_app(
        session_factory=lambda: _DummySession(),  # type: ignore[arg-type,return-value]
        internal_principal_key=TEST_KEY,
        clock=clock,
    )
    app.state.taste_store_override = store
    app.state.taste_visibility_gateway = FallbackLocalVisibilityGateway({501: 1})
    app.state.taste_sources_gateway = StaticTasteSourcesGateway(
        {
            501: TastePostSource(
                post_id=501,
                content_revision=1,
                dish_id=8,
                dish_name="Bún bò Huế",
                restaurant_id=None,
                caption="Bún bò",
                feeling=None,
                price_range=None,
                recipe_version="rv-501",
                ingredients=("Bún", "Sa tế"),
                instructions=("Trụng bún", "Nấu nước", "Nêm sa tế vừa ăn"),
            )
        }
    )

    client = TestClient(app)
    p1 = Principal(user_id=10, jti=uuid4(), version=0)
    auth_headers = {"x-principal": sign(p1, TEST_KEY), "x-request-id": "http-req-1"}

    # 1. Internal D3 analyze endpoint requires signed service/principal header
    r_unauth = client.post("/internal/v2/taste/analyze", json={})
    assert r_unauth.status_code == 401

    svc_headers = {
        "x-request-id": "svc-req-1",
        "x-principal": sign_service_call(
            "discovery", "/internal/v2/taste/analyze", "svc-req-1", TEST_KEY
        ),
    }
    r_analyze = client.post(
        "/internal/v2/taste/analyze",
        headers=svc_headers,
        json={
            "schemaVersion": "2",
            "requestId": "req-001",
            "sourceRevision": "post501.r7.s1",
            "text": "Nước dùng rất cay nhưng đúng gu mình, mình thích lắm.",
        },
    )
    assert r_analyze.status_code == 200
    assert r_analyze.json()["axes"]["SPICY"]["level"] == 4

    # 2. GraphQL ChangeTaste -> MyTaste -> BrowseTaste -> DetailTaste -> AdjustRecipe
    g_put = client.post(
        "/graphql",
        headers=auth_headers,
        json={
            "operationName": "ChangeTaste",
            "query": (
                "mutation ChangeTaste($input: TasteProfileInput!) { "
                "putTasteProfile(input: $input) { revision preferences { axis target weight } } }"
            ),
            "variables": {
                "input": {
                    "requestId": "req-put-1",
                    "expectedRevision": 0,
                    "preferences": [{"axis": "SPICY", "target": 2, "weight": 3}],
                }
            },
        },
    )
    assert g_put.status_code == 200
    assert g_put.json()["data"]["putTasteProfile"]["revision"] == 1

    g_browse = client.post(
        "/graphql",
        headers=auth_headers,
        json={
            "operationName": "BrowseTaste",
            "query": (
                "query BrowseTaste($input: TasteBrowseInput!) { "
                "tasteBrowse(input: $input) { strategy policyVersion hits { token post { id } } } }"
            ),
            "variables": {
                "input": {
                    "surface": "FEED",
                    "sessionId": "demo-session",
                    "intent": [],
                }
            },
        },
    )
    assert g_browse.status_code == 200
    hits = g_browse.json()["data"]["tasteBrowse"]["hits"]
    assert len(hits) == 1 and hits[0]["post"]["id"] == "501"

    g_detail = client.post(
        "/graphql",
        headers=auth_headers,
        json={
            "operationName": "DetailTaste",
            "query": (
                "query DetailTaste($input: TasteDetailInput!) { "
                "tasteDetail(input: $input) { token recipeVersion canAdjust hints { stepIndex } } }"
            ),
            "variables": {"input": {"sessionId": "demo-session", "postId": "501", "intent": []}},
        },
    )
    assert g_detail.status_code == 200
    detail_data = g_detail.json()["data"]["tasteDetail"]
    assert detail_data["canAdjust"] is True
    assert detail_data["hints"][0]["stepIndex"] == 2


def test_grounded_hints_preserves_original_step_index_with_blank_lines() -> None:
    hints = build_grounded_hints(
        ["", "Sa tế", "Ớt lát"],
        ["Chuẩn bị bún", "", "Nêm sa tế vừa ăn", "Dọn ớt riêng"],
        effective_prefs={"SPICY": TastePreferenceSpec(axis="SPICY", target=1, weight=3)},
    )
    assert len(hints) == 1
    assert hints[0].ingredient_index == 1
    assert hints[0].step_index == 2


def test_p0_audit_fixes_commits_session_intent_tasting_loop_and_j1_auth() -> None:
    """Verify every P0/P1 audit fix: commits, VN search fold, session intent on AdjustRecipe,
    unapproved SUPPORTED guard, RATE_LEVEL->TASTING evidence loop, J1 service auth, worker CLI."""
    now = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
    clock = FixedClock(now)
    store = InMemoryTasteStore()
    p1 = Principal(user_id=10, jti=uuid4(), version=0)
    p2 = Principal(user_id=20, jti=uuid4(), version=0)

    # P0-1: Profile save commits cleanly
    prof_svc = TasteProfileService(store, clock)
    prof_svc.put_taste_profile(
        p1,
        request_id="req-lan-1",
        expected_revision=0,
        preferences=[TastePreferenceSpec(axis="SPICY", target=2, weight=3)],
    )
    assert store.commit_count == 1

    # P0-2 & P0-4: Accent-insensitive VN SEARCH & unapproved policy must NEVER emit SUPPORTED
    store.candidates.append(
        BrowsePostSeed(
            post_id=501,
            author_id=99,
            dish_id=8,
            dish_name="Bún bò Huế",
            caption="Nước dùng đậm đà",
            restaurant_id=None,
            restaurant_name=None,
            latitude=None,
            longitude=None,
            created_at=now,
        )
    )
    store.save_snapshot_rows(
        [
            TasteSnapshotEntry(
                snapshot_id="snap-unapproved",
                post_id=501,
                content_revision=7,
                axis="SPICY",
                dish_id=8,
                restaurant_id=None,
                recipe_version="rv-501",
                mean_level=2.0,
                trusted=True,
                sample_count=5,
                effective_n=5.0,
                std_dev=0.2,
            )
        ],
        now,
    )
    store.save_policy(
        TastePolicyRecord(
            version="H-3.1-draft",
            active_snapshot_id="snap-unapproved",
            previous_version=None,
            is_active=True,
            metrics_json={},
            reason="unapproved",
            approved_by=None,
        ),
        now,
    )
    browse_svc = TasteBrowseService(store, FallbackLocalVisibilityGateway({501: 7}), clock)
    unapproved_page = browse_svc.browse(
        TasteBrowseRequest(
            surface="SEARCH",
            session_id="s-lan",
            intent=(),
            query="bun bo",
        ),
        ctx=_ctx(None, "r-search-1", principal=p1, clock=clock),
    )
    assert len(unapproved_page.hits) == 1
    assert unapproved_page.hits[0].evidence == "LIMITED"
    assert store.commit_count == 2

    # Approving policy enables SUPPORTED when all selected axes are trusted
    store.save_policy(
        TastePolicyRecord(
            version="H-3.1-approved",
            active_snapshot_id="snap-unapproved",
            previous_version="H-3.1-draft",
            is_active=True,
            metrics_json={},
            reason="approved",
            approved_by="qa-lead",
        ),
        now,
    )
    approved_page = browse_svc.browse(
        TasteBrowseRequest(
            surface="SEARCH",
            session_id="s-lan",
            intent=(),
            query="bún bò",
        ),
        ctx=_ctx(None, "r-search-2", principal=p1, clock=clock),
    )
    assert approved_page.hits[0].evidence == "SUPPORTED"

    # P0-3: Lan's saved profile SPICY=2 + session intent SPICY=1 -> adjust_recipe MUST reduce
    rv = "recipe-501-r7"
    src_map = {
        501: TastePostSource(
            post_id=501,
            content_revision=7,
            dish_id=8,
            dish_name="Bún bò Huế",
            restaurant_id=None,
            caption="Bún bò nấu nhà",
            feeling="Cay ngon",
            price_range=None,
            recipe_version=rv,
            ingredients=("Bún", "Sa tế", "Ớt lát"),
            instructions=(
                "Chuẩn bị bún",
                "Nấu nước dùng",
                "Nêm sa tế vừa ăn",
                "Dọn ớt riêng",
            ),
        )
    }
    detail_svc = TasteDetailService(store, StaticTasteSourcesGateway(src_map), clock)
    detail = detail_svc.taste_detail(
        p1,
        session_id="s-lan",
        post_id=501,
        intent=(TastePreferenceSpec(axis="SPICY", target=1, weight=3),),
        ctx=_ctx(None, "r-det-1", principal=p1, clock=clock),
    )
    before_commits = store.commit_count
    adj = detail_svc.adjust_recipe(
        p1,
        request_id="req-adj-lan",
        token=detail.token,
        recipe_version=rv,
        axis="SPICY",
        servings=4,
        ctx=_ctx(None, "r-adj-1", principal=p1, clock=clock),
    )
    assert "giảm" in adj.suggestion.lower()
    assert store.commit_count == before_commits + 1

    # P0-6: RATE_LEVEL ingests TASTING evidence directly into refresh_taste_snapshot & bias
    events_svc = TasteEventsService(store, clock)
    detail_p2 = detail_svc.taste_detail(
        p2,
        session_id="s-p2",
        post_id=501,
        intent=(),
        ctx=_ctx(None, "r-det-2", principal=p2, clock=clock),
    )
    events_svc.record_events(
        p1,
        [
            TasteEventCommand(
                event_id="ev-rate-p1",
                token=detail.token,
                action="RATE_LEVEL",
                observed_at=now,
                axis="SPICY",
                perceived_level=3,
            )
        ],
    )
    events_svc.record_events(
        p2,
        [
            TasteEventCommand(
                event_id="ev-rate-p2",
                token=detail_p2.token,
                action="RATE_LEVEL",
                observed_at=now,
                axis="SPICY",
                perceived_level=1,
            )
        ],
    )
    tasting_rows = [ev for ev in store.list_accepted_evidence() if ev.source_kind == "TASTING"]
    assert len(tasting_rows) == 2
    snap_policy = refresh_taste_snapshot(store, clock=clock)
    assert snap_policy.active_snapshot_id is not None
    snap_rows = store.load_snapshot_for_posts(snap_policy.active_snapshot_id, [501])[501]
    assert snap_rows[0].sample_count == 2
    assert snap_rows[0].mean_level == pytest.approx(2.0)

    # P0-5: HttpTasteSourcesGateway routes J1 through post_service and B9 through post_public
    calls: list[tuple[str, str]] = []

    class _FakeClient:
        def post_service(
            self,
            path: str,
            payload: dict[str, Any],
            *,
            service: str,
            request_id: str | None = None,
        ) -> dict[str, Any]:
            _ = (payload, request_id)
            calls.append(("service:" + service, path))
            return {"items": []}

        def post_public(
            self,
            path: str,
            payload: dict[str, Any],
            *,
            ctx: RequestContext,
        ) -> dict[str, Any]:
            _ = (payload, ctx)
            calls.append(("public", path))
            return {"items": []}

    gw = HttpTasteSourcesGateway(_FakeClient())  # type: ignore[arg-type]
    gw.fetch_post_source(501, ctx=_ctx(None, "r-j1", principal=None, clock=clock), purpose="J1")
    gw.fetch_post_source(501, ctx=_ctx(None, "r-b9", principal=p1, clock=clock), purpose="B9")
    assert calls == [
        ("service:j1", "/internal/posts/taste-sources"),
        ("public", "/internal/posts/taste-sources"),
    ]

    # P1-5: Worker CLI supports --job taste / all
    parsed = build_worker_parser().parse_args(["--job", "taste", "--once"])
    assert parsed.job == "taste"
    assert parsed.once is True
