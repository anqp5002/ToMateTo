"""H2 Taste Profile service and D2 Taste Events service (idempotent, clock-guarded, ACL-checked)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, Protocol

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.errors import (
    CONFLICT,
    NOT_AVAILABLE,
    UNAUTHENTICATED,
    AuthorizationError,
    BusinessRuleError,
    FieldError,
    ValidationError,
)
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.principal import Principal
from tomateto.services.discovery.business.taste_ranking import (
    TASTE_AXIS_SET,
    TastePreferenceSpec,
    validate_preferences,
)
from tomateto.services.discovery.dataaccess.taste_repository import (
    TasteEventRecord,
    TasteEvidenceRecord,
    TasteProfileRecord,
    TasteStore,
)

TASTE_ACTIONS: Final[frozenset[str]] = frozenset(
    {
        "IMPRESSION",
        "NOT_INTERESTED",
        "UNDO_HIDE",
        "MATCH",
        "MISMATCH",
        "JUST_RIGHT",
        "TOO_HIGH",
        "TOO_LOW",
        "RATE_LEVEL",
    }
)
COOKING_FEEDBACK_ACTIONS: Final[frozenset[str]] = frozenset({"JUST_RIGHT", "TOO_HIGH", "TOO_LOW"})


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _stable_hash(obj: object) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


class TasteProfileService:
    """H2: Owner-only taste profile read & optimistic-concurrency write."""

    def __init__(self, store: TasteStore, clock: Clock) -> None:
        self._store = store
        self._clock = clock

    def my_taste_profile(self, principal: Principal | None) -> TasteProfileRecord:
        if principal is None:
            raise AuthorizationError("Cần đăng nhập để xem khẩu vị.", code=UNAUTHENTICATED)
        return self._store.get_profile(principal.user_id)

    def put_taste_profile(
        self,
        principal: Principal | None,
        *,
        request_id: str,
        expected_revision: int,
        preferences: Sequence[TastePreferenceSpec],
    ) -> TasteProfileRecord:
        if principal is None:
            raise AuthorizationError("Cần đăng nhập để lưu khẩu vị.", code=UNAUTHENTICATED)
        req_id = request_id.strip()
        if not req_id or len(req_id) > 96:
            raise ValidationError(
                "requestId không hợp lệ.",
                field_errors=(FieldError("requestId", "INVALID_VALUE", "requestId không hợp lệ."),),
            )
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValidationError(
                "expectedRevision không hợp lệ.",
                field_errors=(
                    FieldError(
                        "expectedRevision", "INVALID_VALUE", "expectedRevision không hợp lệ."
                    ),
                ),
            )
        try:
            validated_map = validate_preferences(preferences, temporary=False)
        except ValueError as exc:
            raise ValidationError(
                "Cấu hình khẩu vị không hợp lệ.",
                field_errors=(FieldError("preferences", "INVALID_VALUE", str(exc)),),
            ) from None

        ordered = tuple(validated_map[ax] for ax in sorted(validated_map))
        payload_hash = _stable_hash(
            [{"axis": p.axis, "target": p.target, "weight": p.weight} for p in ordered]
        )

        current = self._store.get_profile(principal.user_id)
        # Idempotent retry on exact same (requestId, payload) returns stored profile cleanly.
        if current.last_request_id == req_id:
            if current.last_payload_hash == payload_hash:
                return current
            raise BusinessRuleError(
                "requestId đã được dùng với nội dung khác.",
                code=CONFLICT,
                field_errors=(
                    FieldError(
                        "requestId",
                        "CONFLICT",
                        "requestId đã được dùng với nội dung khác.",
                    ),
                ),
            )

        if current.revision != expected_revision:
            raise BusinessRuleError(
                "Hồ sơ khẩu vị đã thay đổi ở phiên khác. Vui lòng tải lại.",
                code=CONFLICT,
                field_errors=(
                    FieldError(
                        "expectedRevision",
                        "REVISION_MISMATCH",
                        "Phiên bản hồ sơ không khớp.",
                    ),
                ),
            )

        saved = self._store.save_profile(
            principal.user_id,
            new_revision=current.revision + 1,
            preferences=ordered,
            request_id=req_id,
            payload_hash=payload_hash,
            now=self._clock.now(),
        )
        self._store.commit()
        return saved


@dataclass(frozen=True, slots=True)
class TasteEventCommand:
    event_id: str
    token: str
    action: str
    observed_at: datetime
    draft_id: str | None = None
    axis: str | None = None
    perceived_level: int | None = None


@dataclass(frozen=True, slots=True)
class TasteEventReceipt:
    event_id: str
    accepted: bool


class EventVisibilityChecker(Protocol):
    """Live post visibility/block checker (`POST /internal/posts/visibility-batch`)."""

    def check_visibility(
        self, post_ids: Sequence[int], *, ctx: RequestContext
    ) -> dict[int, int]: ...


class TasteEventsService:
    """D2: Atomic batch ingestion of taste impressions, hides, undo, tastings, and cook feedback."""

    def __init__(
        self,
        store: TasteStore,
        clock: Clock,
        *,
        visibility: EventVisibilityChecker | None = None,
    ) -> None:
        self._store = store
        self._clock = clock
        self._visibility = visibility

    def record_events(
        self,
        principal: Principal | None,
        events: Sequence[TasteEventCommand],
        *,
        ctx: RequestContext | None = None,
    ) -> list[TasteEventReceipt]:
        if principal is None:
            raise AuthorizationError("Cần đăng nhập để gửi phản hồi khẩu vị.", code=UNAUTHENTICATED)
        if not (1 <= len(events) <= 30):
            raise ValidationError(
                "Số lượng sự kiện phải từ 1 đến 30.",
                field_errors=(
                    FieldError("events", "INVALID_VALUE", "Số lượng sự kiện phải từ 1 đến 30."),
                ),
            )

        now = self._clock.now()
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        min_time = now - timedelta(hours=24)
        max_time = now + timedelta(minutes=5)

        seen_ids: set[str] = set()
        to_persist: list[TasteEventRecord] = []
        tasting_evidence: list[TasteEvidenceRecord] = []
        side_effects: list[tuple[str, int, str | None, int | None]] = []
        receipts: list[TasteEventReceipt] = []

        # Phase 1: Validate the ENTIRE batch atomically before writing anything.
        for idx, ev in enumerate(events):
            event_id = ev.event_id.strip()
            if not event_id or len(event_id) > 96 or event_id in seen_ids:
                raise ValidationError(
                    "eventId không hợp lệ hoặc bị trùng trong lô.",
                    field_errors=(
                        FieldError(f"events.{idx}.eventId", "INVALID_VALUE", "Trùng/rỗng"),
                    ),
                )
            seen_ids.add(event_id)

            if ev.action not in TASTE_ACTIONS:
                raise ValidationError(
                    "Loại sự kiện không hợp lệ.",
                    field_errors=(
                        FieldError(f"events.{idx}.action", "INVALID_VALUE", "Sai action"),
                    ),
                )

            obs = ev.observed_at
            if obs.tzinfo is None or not (min_time <= obs <= max_time):
                raise ValidationError(
                    "Thời gian sự kiện nằm ngoài cửa sổ cho phép.",
                    field_errors=(
                        FieldError(
                            f"events.{idx}.observedAt",
                            "INVALID_TIMESTAMP",
                            "Thời gian nằm ngoài biên [-24h, +5m] theo giờ máy chủ.",
                        ),
                    ),
                )

            is_rated = ev.action == "RATE_LEVEL"
            is_cooking = ev.action in COOKING_FEEDBACK_ACTIONS
            draft_id = ev.draft_id.strip() if ev.draft_id else None
            if bool(draft_id) != is_cooking:
                raise ValidationError(
                    "draftId chỉ dùng cho phản hồi sau nấu.",
                    field_errors=(
                        FieldError(f"events.{idx}.draftId", "INVALID_VALUE", "Sai draftId"),
                    ),
                )
            if bool(ev.axis) != (is_rated or is_cooking):
                raise ValidationError(
                    "axis bắt buộc cho phản hồi chấm vị/sau nấu và cấm với hành động khác.",
                    field_errors=(FieldError(f"events.{idx}.axis", "INVALID_VALUE", "Sai axis"),),
                )
            if ev.axis is not None and ev.axis not in TASTE_AXIS_SET:
                raise ValidationError(
                    "Trục vị không hợp lệ.",
                    field_errors=(
                        FieldError(f"events.{idx}.axis", "INVALID_VALUE", "Sai trục vị"),
                    ),
                )
            if is_rated and ev.perceived_level is None:
                raise ValidationError(
                    "RATE_LEVEL yêu cầu perceivedLevel từ 0 đến 4.",
                    field_errors=(
                        FieldError(f"events.{idx}.perceivedLevel", "REQUIRED", "Thiếu mức vị"),
                    ),
                )
            if ev.perceived_level is not None and (
                not (is_rated or is_cooking)
                or type(ev.perceived_level) is not int
                or not (0 <= ev.perceived_level <= 4)
            ):
                raise ValidationError(
                    "perceivedLevel phải là số nguyên 0–4.",
                    field_errors=(
                        FieldError(f"events.{idx}.perceivedLevel", "INVALID_VALUE", "Mức vị 0–4"),
                    ),
                )

            token_h = hash_token(ev.token.strip())
            payload_hash = _stable_hash(
                {
                    "tokenHash": token_h,
                    "action": ev.action,
                    "draftId": draft_id,
                    "axis": ev.axis,
                    "perceivedLevel": ev.perceived_level,
                }
            )
            existing = self._store.get_event(principal.user_id, event_id)
            if existing is not None:
                if existing.payload_hash != payload_hash:
                    raise BusinessRuleError(
                        "eventId đã tồn tại với nội dung khác.",
                        code=CONFLICT,
                        field_errors=(
                            FieldError(
                                f"events.{idx}.eventId",
                                "CONFLICT",
                                "Trùng khóa nhưng khác payload.",
                            ),
                        ),
                    )
                receipts.append(TasteEventReceipt(event_id=event_id, accepted=True))
                continue

            exposure = self._store.get_exposure(token_h)
            if (
                exposure is None
                or exposure.owner_id != principal.user_id
                or exposure.expires_at < now
            ):
                raise AuthorizationError(
                    "Token khẩu vị không hợp lệ hoặc đã hết hạn.",
                    code=NOT_AVAILABLE,
                )

            if is_rated and exposure.surface != "DETAIL":
                raise ValidationError(
                    "RATE_LEVEL yêu cầu token chi tiết bài.",
                    field_errors=(
                        FieldError(f"events.{idx}.token", "INVALID_VALUE", "Cần detail token"),
                    ),
                )

            if is_cooking:
                if exposure.surface != "DETAIL":
                    raise ValidationError(
                        "Phản hồi sau nấu yêu cầu token chi tiết bài.",
                        field_errors=(
                            FieldError(
                                f"events.{idx}.token",
                                "INVALID_VALUE",
                                "Cần detail token",
                            ),
                        ),
                    )
                if draft_id is None:
                    raise ValidationError("Thiếu draftId cho phản hồi sau nấu.")
                draft = self._store.get_draft_by_id(principal.user_id, draft_id)
                if (
                    draft is None
                    or draft.discarded_at is not None
                    or draft.post_id != exposure.post_id
                    or (ev.axis is not None and draft.axis != ev.axis)
                    or (
                        exposure.recipe_version is not None
                        and draft.recipe_version != exposure.recipe_version
                    )
                ):
                    raise AuthorizationError(
                        "Bản điều chỉnh không tồn tại hoặc không còn hiệu lực.",
                        code=NOT_AVAILABLE,
                    )

            record = TasteEventRecord(
                owner_id=principal.user_id,
                event_id=event_id,
                token_hash=token_h,
                post_id=exposure.post_id,
                session_id=exposure.session_id,
                action=ev.action,
                observed_at=obs,
                received_at=now,
                draft_id=draft_id,
                axis=ev.axis,
                perceived_level=ev.perceived_level,
                payload_hash=payload_hash,
                policy_version=exposure.policy_version,
            )
            to_persist.append(record)
            side_effects.append((ev.action, exposure.post_id, draft_id, ev.perceived_level))
            if (
                is_rated
                and ev.axis is not None
                and ev.perceived_level is not None
                and exposure.dish_id is not None
            ):
                tasting_evidence.append(
                    TasteEvidenceRecord(
                        source_id=f"rate:{principal.user_id}:{event_id}",
                        content_revision=exposure.content_revision,
                        segment_id="tasting",
                        post_id=exposure.post_id,
                        dish_id=exposure.dish_id,
                        axis=ev.axis,
                        model_version="tasting-v1",
                        source_kind="TASTING",
                        author_id=principal.user_id,
                        present=True,
                        level=ev.perceived_level,
                        expected_level=float(ev.perceived_level),
                        sentiment=None,
                        level_needs_review=False,
                        sentiment_needs_review=False,
                        presence_score=1.0,
                        level_score=1.0,
                        sentiment_score=None,
                        review_status="ACCEPTED",
                        trusted=False,
                        created_at=now,
                    )
                )
            receipts.append(TasteEventReceipt(event_id=event_id, accepted=True))

        # Recheck live visibility and two-way blocks before writing feedback (INTEGRATION §2).
        if to_persist and self._visibility is not None and ctx is not None:
            unique_post_ids = list(dict.fromkeys(rec.post_id for rec in to_persist))
            visible = self._visibility.check_visibility(unique_post_ids, ctx=ctx)
            for rec in to_persist:
                if rec.post_id not in visible:
                    raise AuthorizationError(
                        "Bài viết không còn khả dụng để ghi nhận phản hồi.",
                        code=NOT_AVAILABLE,
                    )

        # Phase 2: Commit all validated events & immediate side-effects atomically.
        if to_persist:
            self._store.save_events(to_persist)
            for ev_rec in tasting_evidence:
                self._store.upsert_evidence(ev_rec, now)
            for action, post_id, draft_id, perceived_level in side_effects:
                if action == "NOT_INTERESTED":
                    self._store.hide_post(principal.user_id, post_id, now)
                elif action == "UNDO_HIDE":
                    self._store.unhide_post(principal.user_id, post_id)
                elif action in COOKING_FEEDBACK_ACTIONS and draft_id is not None:
                    self._store.record_draft_feedback(
                        principal.user_id, draft_id, action, perceived_level, now
                    )
            self._store.commit()

        return receipts
