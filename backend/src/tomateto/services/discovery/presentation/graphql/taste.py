"""Strawberry GraphQL types, queries, and mutations for Taste intelligence (H1/H2/H3/D2/D4)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import cast

import strawberry
from strawberry.types import Info

from tomateto.service_kit.common_types import Cursor, PageInfo, PageInput
from tomateto.service_kit.errors import ErrorMapper, FieldError, ValidationError
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.services.discovery.business.taste_browse import (
    TasteBrowseRequest,
    TasteBrowseService,
)
from tomateto.services.discovery.business.taste_detail import (
    TasteAdjustmentView,
    TasteDetailService,
)
from tomateto.services.discovery.business.taste_profile_events import (
    TasteEventCommand,
    TasteEventsService,
    TasteProfileService,
)
from tomateto.services.discovery.business.taste_ranking import TastePreferenceSpec
from tomateto.services.discovery.presentation.graphql.assistant import LocationInput
from tomateto.services.discovery.presentation.graphql.federated_post import Post
from tomateto.services.discovery.presentation.graphql.nearby import NearbyPlace


@strawberry.enum
class TasteAxis(str, Enum):
    SPICY = "SPICY"
    SWEET = "SWEET"
    SALTY = "SALTY"
    SOUR = "SOUR"
    RICH = "RICH"


@strawberry.enum
class TasteSurface(str, Enum):
    FEED = "FEED"
    SEARCH = "SEARCH"
    NEARBY = "NEARBY"


@strawberry.enum
class TasteStrategy(str, Enum):
    PERSONALIZED = "PERSONALIZED"
    TRENDING = "TRENDING"
    EMPTY = "EMPTY"


@strawberry.enum
class TasteAction(str, Enum):
    IMPRESSION = "IMPRESSION"
    NOT_INTERESTED = "NOT_INTERESTED"
    UNDO_HIDE = "UNDO_HIDE"
    MATCH = "MATCH"
    MISMATCH = "MISMATCH"
    JUST_RIGHT = "JUST_RIGHT"
    TOO_HIGH = "TOO_HIGH"
    TOO_LOW = "TOO_LOW"
    RATE_LEVEL = "RATE_LEVEL"


@strawberry.enum
class TasteReason(str, Enum):
    SESSION_MATCH = "SESSION_MATCH"
    PROFILE_MATCH = "PROFILE_MATCH"
    NEW_DISH = "NEW_DISH"
    TRENDING = "TRENDING"
    NEARBY = "NEARBY"
    LIMITED_EVIDENCE = "LIMITED_EVIDENCE"


@strawberry.enum
class TasteEvidence(str, Enum):
    INSUFFICIENT = "INSUFFICIENT"
    LIMITED = "LIMITED"
    SUPPORTED = "SUPPORTED"


@strawberry.input
class TastePreferenceInput:
    axis: TasteAxis
    target: int
    weight: int


@strawberry.type
class TastePreference:
    axis: TasteAxis
    target: int
    weight: int


@strawberry.type
class TasteProfile:
    revision: int
    preferences: list[TastePreference]


@strawberry.input
class TasteProfileInput:
    request_id: strawberry.ID
    expected_revision: int
    preferences: list[TastePreferenceInput]


@strawberry.input
class TasteOverride:
    axis: TasteAxis
    target: int
    weight: int
    minimum: int | None = None
    maximum: int | None = None


@strawberry.input
class TasteBrowseInput:
    surface: TasteSurface
    session_id: strawberry.ID
    intent: list[TasteOverride]
    query: str | None = None
    location: LocationInput | None = None
    radius_meters: int | None = None
    page: PageInput | None = None


@strawberry.type
class TasteHit:
    token: strawberry.ID
    post: Post | None
    place: NearbyPlace | None
    calibrated_axes: list[TasteAxis]
    evidence: TasteEvidence
    match_score: float | None
    reasons: list[TasteReason]
    matched_axes: list[TasteAxis]
    missing_axes: list[TasteAxis]


@strawberry.type
class TastePage:
    request_id: strawberry.ID
    strategy: TasteStrategy
    policy_version: str
    used_default_location: bool
    hits: list[TasteHit]
    page_info: PageInfo


@strawberry.input
class TasteDetailInput:
    session_id: strawberry.ID
    post_id: strawberry.ID
    intent: list[TasteOverride]


@strawberry.type
class TasteHint:
    axis: TasteAxis
    ingredient_index: int
    step_index: int
    description: str


@strawberry.type
class TasteAdjustment:
    draft_id: strawberry.ID
    recipe_version: strawberry.ID
    axis: TasteAxis
    step_index: int
    original_step: str
    suggestion: str


@strawberry.type
class TasteDetail:
    token: strawberry.ID
    recipe_version: strawberry.ID | None
    hints: list[TasteHint]
    can_adjust: bool
    active_draft: TasteAdjustment | None


@strawberry.input
class TasteAdjustmentInput:
    request_id: strawberry.ID
    token: strawberry.ID
    recipe_version: strawberry.ID
    axis: TasteAxis
    servings: int | None = None


@strawberry.input
class TasteEventInput:
    event_id: strawberry.ID
    token: strawberry.ID
    action: TasteAction
    observed_at: datetime
    draft_id: strawberry.ID | None = None
    axis: TasteAxis | None = None
    perceived_level: int | None = None


@strawberry.type
class TasteReceipt:
    event_id: strawberry.ID
    accepted: bool


@dataclass(frozen=True, slots=True)
class TasteBrowseDependencies:
    service: TasteBrowseService
    excluded_user_ids: frozenset[int]


TasteProfileFactory = Callable[[RequestContext], TasteProfileService]
TasteBrowseFactory = Callable[[RequestContext], TasteBrowseDependencies]
TasteDetailFactory = Callable[[RequestContext], TasteDetailService]
TasteEventsFactory = Callable[[RequestContext], TasteEventsService]


def _to_draft_type(view: TasteAdjustmentView) -> TasteAdjustment:
    return TasteAdjustment(
        draft_id=strawberry.ID(view.draft_id),
        recipe_version=strawberry.ID(view.recipe_version),
        axis=TasteAxis(view.axis),
        step_index=view.step_index,
        original_step=view.original_step,
        suggestion=view.suggestion,
    )


def _to_override_specs(items: list[TasteOverride]) -> tuple[TastePreferenceSpec, ...]:
    return tuple(
        TastePreferenceSpec(
            axis=item.axis.value,
            target=item.target,
            weight=item.weight,
            minimum=item.minimum,
            maximum=item.maximum,
        )
        for item in items
    )


def _parse_post_id(raw: strawberry.ID) -> int:
    try:
        pid = int(str(raw).strip())
    except ValueError:
        raise ValidationError(
            "postId không hợp lệ.",
            field_errors=(FieldError("postId", "INVALID_VALUE", "postId không hợp lệ."),),
        ) from None
    if pid <= 0:
        raise ValidationError(
            "postId không hợp lệ.",
            field_errors=(FieldError("postId", "INVALID_VALUE", "postId phải lớn hơn 0."),),
        )
    return pid


@strawberry.type
class TasteQuery:
    """Taste queries exposed exclusively on the Discovery federation subgraph."""

    @strawberry.field
    def my_taste_profile(self, info: Info[RequestContext, None]) -> TasteProfile:
        try:
            request = info.context.request
            if request is None:
                raise RuntimeError("Missing request context")
            svc = cast(TasteProfileFactory, request.app.state.taste_profile_service_factory)(
                info.context
            )
            rec = svc.my_taste_profile(info.context.principal)
            return TasteProfile(
                revision=rec.revision,
                preferences=[
                    TastePreference(axis=TasteAxis(p.axis), target=p.target, weight=p.weight)
                    for p in rec.preferences
                ],
            )
        except Exception as error:
            raise ErrorMapper().to_graphql_error(error) from None

    @strawberry.field
    def taste_browse(self, info: Info[RequestContext, None], input: TasteBrowseInput) -> TastePage:
        try:
            request = info.context.request
            if request is None:
                raise RuntimeError("Missing request context")
            deps = cast(TasteBrowseFactory, request.app.state.taste_browse_service_factory)(
                info.context
            )
            first = input.page.first if (input.page and input.page.first is not None) else 10
            after = str(input.page.after) if (input.page and input.page.after is not None) else None
            req = TasteBrowseRequest(
                surface=input.surface.value,
                session_id=str(input.session_id),
                intent=_to_override_specs(input.intent),
                query=input.query,
                latitude=input.location.latitude if input.location else None,
                longitude=input.location.longitude if input.location else None,
                radius_meters=input.radius_meters,
                first=first,
                after=after,
            )
            page = deps.service.browse(
                req, ctx=info.context, excluded_user_ids=deps.excluded_user_ids
            )
            return TastePage(
                request_id=strawberry.ID(page.request_id),
                strategy=TasteStrategy(page.strategy),
                policy_version=page.policy_version,
                used_default_location=page.used_default_location,
                hits=[
                    TasteHit(
                        token=strawberry.ID(h.token),
                        post=Post(id=strawberry.ID(str(h.post_id))),
                        place=(
                            NearbyPlace(
                                id=strawberry.ID(h.place.id),
                                name=h.place.name,
                                latitude=h.place.latitude,
                                longitude=h.place.longitude,
                                distance_meters=h.place.distance_meters,
                            )
                            if h.place is not None
                            else None
                        ),
                        calibrated_axes=[TasteAxis(ax) for ax in h.calibrated_axes],
                        evidence=TasteEvidence(h.evidence),
                        match_score=h.match_score,
                        reasons=[TasteReason(r) for r in h.reasons],
                        matched_axes=[TasteAxis(ax) for ax in h.matched_axes],
                        missing_axes=[TasteAxis(ax) for ax in h.missing_axes],
                    )
                    for h in page.hits
                ],
                page_info=PageInfo(
                    end_cursor=Cursor(page.end_cursor) if page.end_cursor else None,
                    has_next_page=page.has_next_page,
                ),
            )
        except Exception as error:
            raise ErrorMapper().to_graphql_error(error) from None

    @strawberry.field
    def taste_detail(
        self, info: Info[RequestContext, None], input: TasteDetailInput
    ) -> TasteDetail:
        try:
            request = info.context.request
            if request is None:
                raise RuntimeError("Missing request context")
            svc = cast(TasteDetailFactory, request.app.state.taste_detail_service_factory)(
                info.context
            )
            detail = svc.taste_detail(
                info.context.principal,
                session_id=str(input.session_id),
                post_id=_parse_post_id(input.post_id),
                intent=_to_override_specs(input.intent),
                ctx=info.context,
            )
            return TasteDetail(
                token=strawberry.ID(detail.token),
                recipe_version=(
                    strawberry.ID(detail.recipe_version)
                    if detail.recipe_version is not None
                    else None
                ),
                hints=[
                    TasteHint(
                        axis=TasteAxis(h.axis),
                        ingredient_index=h.ingredient_index,
                        step_index=h.step_index,
                        description=h.description,
                    )
                    for h in detail.hints
                ],
                can_adjust=detail.can_adjust,
                active_draft=(
                    _to_draft_type(detail.active_draft) if detail.active_draft is not None else None
                ),
            )
        except Exception as error:
            raise ErrorMapper().to_graphql_error(error) from None


@strawberry.type
class TasteMutation:
    """Taste mutations exposed exclusively on the Discovery federation subgraph."""

    @strawberry.mutation
    def put_taste_profile(
        self, info: Info[RequestContext, None], input: TasteProfileInput
    ) -> TasteProfile:
        try:
            request = info.context.request
            if request is None:
                raise RuntimeError("Missing request context")
            svc = cast(TasteProfileFactory, request.app.state.taste_profile_service_factory)(
                info.context
            )
            rec = svc.put_taste_profile(
                info.context.principal,
                request_id=str(input.request_id),
                expected_revision=input.expected_revision,
                preferences=[
                    TastePreferenceSpec(axis=p.axis.value, target=p.target, weight=p.weight)
                    for p in input.preferences
                ],
            )
            return TasteProfile(
                revision=rec.revision,
                preferences=[
                    TastePreference(axis=TasteAxis(p.axis), target=p.target, weight=p.weight)
                    for p in rec.preferences
                ],
            )
        except Exception as error:
            raise ErrorMapper().to_graphql_error(error) from None

    @strawberry.mutation
    def adjust_taste_recipe(
        self, info: Info[RequestContext, None], input: TasteAdjustmentInput
    ) -> TasteAdjustment:
        try:
            request = info.context.request
            if request is None:
                raise RuntimeError("Missing request context")
            svc = cast(TasteDetailFactory, request.app.state.taste_detail_service_factory)(
                info.context
            )
            adj = svc.adjust_recipe(
                info.context.principal,
                request_id=str(input.request_id),
                token=str(input.token),
                recipe_version=str(input.recipe_version),
                axis=input.axis.value,
                servings=input.servings,
                ctx=info.context,
            )
            return _to_draft_type(adj)
        except Exception as error:
            raise ErrorMapper().to_graphql_error(error) from None

    @strawberry.mutation
    def discard_taste_draft(
        self,
        info: Info[RequestContext, None],
        draft_id: strawberry.ID,
        request_id: strawberry.ID,
    ) -> bool:
        try:
            request = info.context.request
            if request is None:
                raise RuntimeError("Missing request context")
            svc = cast(TasteDetailFactory, request.app.state.taste_detail_service_factory)(
                info.context
            )
            return svc.discard_draft(
                info.context.principal,
                draft_id=str(draft_id),
                request_id=str(request_id),
            )
        except Exception as error:
            raise ErrorMapper().to_graphql_error(error) from None

    @strawberry.mutation
    def record_taste_events(
        self, info: Info[RequestContext, None], events: list[TasteEventInput]
    ) -> list[TasteReceipt]:
        try:
            request = info.context.request
            if request is None:
                raise RuntimeError("Missing request context")
            svc = cast(TasteEventsFactory, request.app.state.taste_events_service_factory)(
                info.context
            )
            receipts = svc.record_events(
                info.context.principal,
                [
                    TasteEventCommand(
                        event_id=str(ev.event_id),
                        token=str(ev.token),
                        action=ev.action.value,
                        observed_at=ev.observed_at,
                        draft_id=str(ev.draft_id) if ev.draft_id is not None else None,
                        axis=ev.axis.value if ev.axis is not None else None,
                        perceived_level=ev.perceived_level,
                    )
                    for ev in events
                ],
                ctx=info.context,
            )
            return [
                TasteReceipt(event_id=strawberry.ID(r.event_id), accepted=r.accepted)
                for r in receipts
            ]
        except Exception as error:
            raise ErrorMapper().to_graphql_error(error) from None


__all__ = [
    "TasteAction",
    "TasteAdjustment",
    "TasteAdjustmentInput",
    "TasteAxis",
    "TasteBrowseDependencies",
    "TasteBrowseFactory",
    "TasteBrowseInput",
    "TasteDetail",
    "TasteDetailFactory",
    "TasteDetailInput",
    "TasteEventInput",
    "TasteEventsFactory",
    "TasteEvidence",
    "TasteHint",
    "TasteHit",
    "TasteMutation",
    "TasteOverride",
    "TastePage",
    "TastePreference",
    "TastePreferenceInput",
    "TasteProfile",
    "TasteProfileFactory",
    "TasteProfileInput",
    "TasteQuery",
    "TasteReason",
    "TasteReceipt",
    "TasteStrategy",
    "TasteSurface",
]
