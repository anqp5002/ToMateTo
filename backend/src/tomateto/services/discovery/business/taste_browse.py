"""H3/H4 Taste Browse, ACL visibility verification, opaque cursor/tokens, and J1 snapshot job."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import secrets
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, timedelta
from typing import Any, Final, Protocol

from tomateto.service_kit.clock import Clock
from tomateto.service_kit.errors import (
    CONFLICT,
    BusinessRuleError,
    FieldError,
    IntegrationError,
    ValidationError,
)
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.internal_client import InternalClient
from tomateto.service_kit.principal import TEST_KEY, Principal
from tomateto.services.discovery.business.geo import distance_meters as haversine_meters
from tomateto.services.discovery.business.taste_profile_events import hash_token
from tomateto.services.discovery.business.taste_ranking import (
    POLICY_VERSION_DEFAULT,
    TASTE_AXES,
    RankCandidate,
    TastePreferenceSpec,
    compute_affinity,
    compute_user_bias,
    compute_weighted_aggregate,
    rank_candidates,
    validate_preferences,
)
from tomateto.services.discovery.dataaccess.taste_repository import (
    TasteExposureRecord,
    TastePolicyRecord,
    TasteSnapshotEntry,
    TasteStore,
)

DEFAULT_RADIUS_METERS: Final[int] = 5000
MAX_RADIUS_METERS: Final[int] = 5000
CURSOR_TTL: Final[timedelta] = timedelta(minutes=30)
TOKEN_TTL: Final[timedelta] = timedelta(hours=2)
DEFAULT_LOCATION: Final[tuple[float, float]] = (21.0285, 105.8542)  # Hanoi center default


class VisibilityBatchGateway(Protocol):
    """D2 internal batch visibility check (`POST /internal/posts/visibility-batch`)."""

    def check_visibility(self, post_ids: Sequence[int], *, ctx: RequestContext) -> dict[int, int]:
        """Return `{post_id: content_revision}` for authorized visible posts; raise on failure."""
        ...


class HttpVisibilityBatchGateway:
    """Calls Content `POST /internal/posts/visibility-batch` (fail-closed on transport error)."""

    def __init__(self, client: InternalClient) -> None:
        self._client = client

    def check_visibility(self, post_ids: Sequence[int], *, ctx: RequestContext) -> dict[int, int]:
        if not post_ids:
            return {}
        unique_ids = list(dict.fromkeys(int(pid) for pid in post_ids))
        result: dict[int, int] = {}
        for start in range(0, len(unique_ids), 50):
            chunk = unique_ids[start : start + 50]
            payload = self._client.post_public(
                "/internal/posts/visibility-batch",
                {"postIds": [str(pid) for pid in chunk]},
                ctx=ctx,
            )
            items = payload.get("items")
            if not isinstance(items, list):
                raise IntegrationError("Phản hồi kiểm quyền từ Content không hợp lệ.")
            for item in items:
                if not isinstance(item, dict):
                    raise IntegrationError("Phản hồi kiểm quyền từ Content không hợp lệ.")
                pid = int(str(item["postId"]))
                rev = int(item["contentRevision"])
                if rev < 1:
                    raise IntegrationError("Phiên bản bài viết không hợp lệ.")
                result[pid] = rev
        return result


class FallbackLocalVisibilityGateway:
    """Test-only visibility stub (injectable in unit tests; never used as production default)."""

    def __init__(self, allowed_revisions: Mapping[int, int] | None = None) -> None:
        self._allowed = dict(allowed_revisions) if allowed_revisions is not None else None

    def check_visibility(self, post_ids: Sequence[int], *, ctx: RequestContext) -> dict[int, int]:
        _ = ctx
        if self._allowed is not None:
            return {
                int(pid): self._allowed[int(pid)] for pid in post_ids if int(pid) in self._allowed
            }
        return {int(pid): 1 for pid in post_ids}


class UnconfiguredVisibilityGateway:
    """Fail-closed default when `CONTENT_SERVICE_URL` is unset in production."""

    def check_visibility(self, post_ids: Sequence[int], *, ctx: RequestContext) -> dict[int, int]:
        _ = ctx
        if not post_ids:
            return {}
        raise IntegrationError("Cổng kiểm tra quyền xem bài viết chưa được cấu hình.")


class HttpSocialInteractionsReconciler:
    """Calls Social `POST /internal/social/interactions/batch` for H4 worker reconciliation."""

    def __init__(self, client: InternalClient, *, service: str = "taste") -> None:
        self._client = client
        self._service = service

    def __call__(
        self, pairs: Sequence[tuple[int, int]]
    ) -> dict[tuple[int, int], tuple[bool, bool]]:
        unique_pairs = list(dict.fromkeys((int(uid), int(pid)) for uid, pid in pairs))
        if not unique_pairs:
            return {}
        resolved: dict[tuple[int, int], tuple[bool, bool]] = {}
        for i in range(0, len(unique_pairs), 50):
            chunk = unique_pairs[i : i + 50]
            expected = set(chunk)
            payload = self._client.post_service(
                "/internal/social/interactions/batch",
                {"pairs": [{"userId": str(uid), "postId": str(pid)} for uid, pid in chunk]},
                service=self._service,
            )
            items = payload.get("items")
            if not isinstance(items, list):
                raise IntegrationError("Phản hồi đối soát tương tác Social không hợp lệ.")
            seen_in_chunk: set[tuple[int, int]] = set()
            for item in items:
                if not isinstance(item, Mapping):
                    raise IntegrationError("Bản ghi tương tác Social không hợp lệ.")
                try:
                    pair_key = (int(str(item["userId"])), int(str(item["postId"])))
                except (KeyError, ValueError, TypeError) as exc:
                    raise IntegrationError("Cặp userId/postId từ Social không hợp lệ.") from exc
                liked = item.get("liked")
                saved = item.get("saved")
                if (
                    pair_key not in expected
                    or pair_key in seen_in_chunk
                    or type(liked) is not bool
                    or type(saved) is not bool
                ):
                    raise IntegrationError("Dữ liệu đối soát Social chứa cặp sai hoặc trùng.")
                seen_in_chunk.add(pair_key)
                resolved[pair_key] = (liked, saved)
        return resolved


@dataclass(frozen=True, slots=True)
class TasteBrowsePlace:
    id: str
    name: str
    latitude: float | None
    longitude: float | None
    distance_meters: int


@dataclass(frozen=True, slots=True)
class TasteBrowseHitView:
    token: str
    post_id: int
    place: TasteBrowsePlace | None
    calibrated_axes: tuple[str, ...]
    evidence: str
    match_score: float | None
    reasons: tuple[str, ...]
    matched_axes: tuple[str, ...]
    missing_axes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TasteBrowsePageView:
    request_id: str
    strategy: str
    policy_version: str
    used_default_location: bool
    hits: tuple[TasteBrowseHitView, ...]
    end_cursor: str | None
    has_next_page: bool


@dataclass(frozen=True, slots=True)
class TasteBrowseRequest:
    surface: str
    session_id: str
    intent: tuple[TastePreferenceSpec, ...]
    query: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    radius_meters: int | None = None
    first: int = 10
    after: str | None = None


def _b64_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64_decode(val: str) -> bytes:
    padded = val + "=" * (-len(val) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _sign_cursor(payload: dict[str, Any], key: bytes) -> str:
    body = _b64_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = _b64_encode(hmac.new(key, body.encode("ascii"), hashlib.sha256).digest())
    return f"tc1.{body}.{sig}"


def _verify_cursor(raw: str, key: bytes) -> dict[str, Any]:
    parts = raw.strip().split(".")
    if len(parts) != 3 or parts[0] != "tc1":
        raise ValidationError(
            "Con trỏ phân trang không hợp lệ.",
            field_errors=(FieldError("after", "INVALID_VALUE", "Con trỏ không đúng định dạng."),),
        )
    _, body, sig = parts
    expected = _b64_encode(hmac.new(key, body.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        raise ValidationError(
            "Con trỏ phân trang không hợp lệ.",
            field_errors=(FieldError("after", "INVALID_VALUE", "Chữ ký con trỏ không hợp lệ."),),
        )
    try:
        parsed = json.loads(_b64_decode(body).decode("utf-8"))
    except Exception:
        raise ValidationError(
            "Con trỏ phân trang không hợp lệ.",
            field_errors=(FieldError("after", "INVALID_VALUE", "Con trỏ hỏng."),),
        ) from None
    if not isinstance(parsed, dict):
        raise ValidationError(
            "Con trỏ phân trang không hợp lệ.",
            field_errors=(FieldError("after", "INVALID_VALUE", "Con trỏ hỏng."),),
        )
    return parsed


def _scope_fingerprint(
    *,
    owner_id: int | None,
    session_id: str,
    surface: str,
    query: str | None,
    lat: float | None,
    lng: float | None,
    radius: int | None,
    profile_rev: int,
    intent: Sequence[TastePreferenceSpec],
    snapshot_id: str | None,
) -> str:
    data = {
        "owner": owner_id,
        "session": session_id,
        "surface": surface,
        "query": query.strip() if query else None,
        "lat": round(lat, 4) if lat is not None else None,
        "lng": round(lng, 4) if lng is not None else None,
        "radius": radius,
        "profileRev": profile_rev,
        "snapshot": snapshot_id,
        "intent": [
            {
                "axis": p.axis,
                "target": p.target,
                "weight": p.weight,
                "min": p.minimum,
                "max": p.maximum,
            }
            for p in sorted(intent, key=lambda x: x.axis)
        ],
    }
    raw = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


class TasteBrowseService:
    """H3/H4: Multi-surface taste browsing (`FEED`, `SEARCH`, `NEARBY`) with strict ACL."""

    def __init__(
        self,
        store: TasteStore,
        visibility: VisibilityBatchGateway,
        clock: Clock,
        *,
        signing_key: bytes = TEST_KEY,
        default_location: tuple[float, float] = DEFAULT_LOCATION,
        evidence_threshold_approved: bool | None = None,
    ) -> None:
        self._store = store
        self._visibility = visibility
        self._clock = clock
        self._key = signing_key
        self._default_location = default_location
        self._evidence_threshold_approved = evidence_threshold_approved

    def browse(
        self,
        req: TasteBrowseRequest,
        *,
        ctx: RequestContext,
        excluded_user_ids: frozenset[int] = frozenset(),
    ) -> TasteBrowsePageView:
        self._validate_request(req)
        req_id = ctx.request_id or f"req-{secrets.token_hex(6)}"
        principal: Principal | None = ctx.principal
        owner_id = principal.user_id if principal is not None else None
        now = self._clock.now()
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)

        # Guest reads are completely stateless (no profile, no history, no saved bias).
        profile_rec = self._store.get_profile(owner_id) if owner_id is not None else None
        profile_prefs = profile_rec.preferences if profile_rec is not None else ()
        profile_rev = profile_rec.revision if profile_rec is not None else 0

        policy = self._store.get_active_policy()
        snapshot_id = policy.active_snapshot_id if policy is not None else None
        policy_version = policy.version if policy is not None else POLICY_VERSION_DEFAULT

        used_default_location = False
        center_lat: float | None = req.latitude
        center_lng: float | None = req.longitude
        radius = req.radius_meters if req.radius_meters is not None else DEFAULT_RADIUS_METERS
        if req.surface == "NEARBY" and (center_lat is None or center_lng is None):
            center_lat, center_lng = self._default_location
            used_default_location = True

        scope_fp = _scope_fingerprint(
            owner_id=owner_id,
            session_id=req.session_id,
            surface=req.surface,
            query=req.query,
            lat=center_lat,
            lng=center_lng,
            radius=radius if req.surface == "NEARBY" else None,
            profile_rev=profile_rev,
            intent=req.intent,
            snapshot_id=snapshot_id,
        )

        delivered_ids: set[int] = set()
        if req.after:
            cursor_data = _verify_cursor(req.after, self._key)
            exp_ts = float(cursor_data.get("exp", 0))
            if exp_ts < now.timestamp() or cursor_data.get("fp") != scope_fp:
                raise BusinessRuleError(
                    "Ngữ cảnh hoặc trang đã thay đổi. Vui lòng tải lại từ đầu.",
                    code=CONFLICT,
                    field_errors=(
                        FieldError(
                            "after",
                            "CURSOR_STALE",
                            "Con trỏ phân trang đã hết hạn hoặc ngữ cảnh đã đổi.",
                        ),
                    ),
                )
            raw_seen = cursor_data.get("seen", [])
            if isinstance(raw_seen, list):
                delivered_ids = {int(x) for x in raw_seen}

        # Step 1: Load Discovery candidates & drop hidden/blocked/deactivated early.
        deactivated = self._store.list_deactivated_users()
        all_excluded = excluded_user_ids | deactivated
        hidden_posts = (
            self._store.list_hidden_posts(owner_id) if owner_id is not None else frozenset()
        )

        raw_seeds = self._store.list_browse_candidates(
            surface=req.surface,
            query=req.query,
            excluded_user_ids=all_excluded,
            limit=150,
        )
        geo_filtered: list[tuple[Any, int | None]] = []
        for seed in raw_seeds:
            if seed.post_id in hidden_posts or seed.post_id in delivered_ids:
                continue
            dist: int | None = None
            if req.surface == "NEARBY":
                if (
                    seed.restaurant_id is None
                    or seed.latitude is None
                    or seed.longitude is None
                    or center_lat is None
                    or center_lng is None
                ):
                    continue
                dist = int(
                    round(haversine_meters(center_lat, center_lng, seed.latitude, seed.longitude))
                )
                if dist > radius:
                    continue
            geo_filtered.append((seed, dist))

        # Step 2: Authoritative visibility re-check via Content `visibility-batch` (fail-closed).
        candidate_ids = [seed.post_id for seed, _ in geo_filtered]
        authorized_revs = self._visibility.check_visibility(candidate_ids, ctx=ctx)

        visible_seeds = [
            (seed, dist, authorized_revs[seed.post_id])
            for seed, dist in geo_filtered
            if seed.post_id in authorized_revs
        ]

        if not visible_seeds:
            return TasteBrowsePageView(
                request_id=req_id,
                strategy="EMPTY",
                policy_version=policy_version,
                used_default_location=used_default_location,
                hits=(),
                end_cursor=None,
                has_next_page=False,
            )

        # Step 3: Load snapshot taste evidence, viewer biases & affinities.
        snap_map = (
            self._store.load_snapshot_for_posts(
                snapshot_id, [seed.post_id for seed, _, _ in visible_seeds]
            )
            if snapshot_id is not None
            else {}
        )
        viewer_biases = self._store.load_viewer_biases(owner_id) if owner_id is not None else {}
        viewer_affinities = (
            self._store.load_viewer_affinities(owner_id) if owner_id is not None else {}
        )
        known_dishes = (
            self._store.list_viewer_known_dishes(owner_id) if owner_id is not None else frozenset()
        )

        effective_has_prefs = bool(profile_prefs) or bool(req.intent)
        has_hard_constraint = any(p.is_hard_constrained for p in req.intent)

        candidates: list[RankCandidate] = []
        any_snapshot_evidence = False
        for seed, dist, live_rev in visible_seeds:
            entries = [e for e in snap_map.get(seed.post_id, []) if e.content_revision == live_rev]
            if entries:
                any_snapshot_evidence = True
            levels = {e.axis: e.mean_level for e in entries}
            trusted = frozenset(e.axis for e in entries if e.trusted)
            candidates.append(
                RankCandidate(
                    post_id=seed.post_id,
                    dish_id=seed.dish_id,
                    dish_name=seed.dish_name,
                    visible=True,
                    hidden=False,
                    levels=levels,
                    trusted_axes=trusted,
                    restaurant_id=seed.restaurant_id,
                    restaurant_name=seed.restaurant_name,
                    restaurant_lat=seed.latitude,
                    restaurant_lng=seed.longitude,
                    distance_meters=dist,
                    is_new_dish=(owner_id is not None and seed.dish_id not in known_dishes),
                    is_trending=seed.is_trending,
                    affinity=viewer_affinities.get(seed.dish_id, 0.0),
                    created_at=seed.created_at,
                    content_revision=live_rev,
                )
            )

        # Fallback: when user has no prefs OR no snapshot evidence exists (and no hard filter),
        # serve filtered TRENDING (still ACL-checked, hidden-filtered, geo/query-filtered!).
        # Per PROTOCOL.md §1: never emit SUPPORTED until policy threshold is explicitly approved.
        threshold_approved = (
            self._evidence_threshold_approved
            if self._evidence_threshold_approved is not None
            else bool(policy is not None and policy.approved_by)
        )
        outcome = rank_candidates(
            profile=profile_prefs,
            intent=req.intent,
            candidates=candidates,
            surface=req.surface,
            viewer_biases=viewer_biases,
            evidence_threshold_approved=threshold_approved,
            policy_version=policy_version,
        )

        if not outcome.hits:
            return TasteBrowsePageView(
                request_id=req_id,
                strategy="EMPTY",
                policy_version=policy_version,
                used_default_location=used_default_location,
                hits=(),
                end_cursor=None,
                has_next_page=False,
            )

        strategy = "PERSONALIZED" if (effective_has_prefs and any_snapshot_evidence) else "TRENDING"
        if strategy == "TRENDING" and not has_hard_constraint:
            # Sort fallback by trending flag first, then recency, preserving nearby grouping.
            ranked_hits = sorted(
                outcome.hits,
                key=lambda h: (
                    not h.candidate.is_trending,
                    -(h.candidate.created_at.timestamp() if h.candidate.created_at else 0.0),
                    -h.candidate.post_id,
                ),
            )
        else:
            ranked_hits = list(outcome.hits)

        page_hits = ranked_hits[: req.first]
        has_next = len(ranked_hits) > req.first

        views: list[TasteBrowseHitView] = []
        new_seen = sorted(delivered_ids | {h.candidate.post_id for h in page_hits})
        for pos, hit in enumerate(page_hits):
            raw_token = f"th1_{secrets.token_urlsafe(18)}"
            if owner_id is not None:
                self._store.save_exposure(
                    TasteExposureRecord(
                        token_hash=hash_token(raw_token),
                        request_id=req_id,
                        owner_id=owner_id,
                        session_id=req.session_id,
                        post_id=hit.candidate.post_id,
                        surface=req.surface,
                        position=len(delivered_ids) + pos,
                        strategy=strategy,
                        policy_version=policy_version,
                        snapshot_id=snapshot_id,
                        recipe_version=None,
                        dish_id=hit.candidate.dish_id,
                        content_revision=hit.candidate.content_revision,
                        expires_at=now + TOKEN_TTL,
                        created_at=now,
                    )
                )
            place: TasteBrowsePlace | None = None
            if (
                hit.candidate.restaurant_id is not None
                and hit.candidate.restaurant_name is not None
                and hit.candidate.distance_meters is not None
            ):
                place = TasteBrowsePlace(
                    id=str(hit.candidate.restaurant_id),
                    name=hit.candidate.restaurant_name,
                    latitude=hit.candidate.restaurant_lat,
                    longitude=hit.candidate.restaurant_lng,
                    distance_meters=hit.candidate.distance_meters,
                )
            reasons = (
                hit.reasons
                if strategy == "PERSONALIZED"
                else (("TRENDING", "NEARBY") if req.surface == "NEARBY" else ("TRENDING",))
            )
            views.append(
                TasteBrowseHitView(
                    token=raw_token,
                    post_id=hit.candidate.post_id,
                    place=place,
                    calibrated_axes=hit.calibrated_axes,
                    evidence=hit.evidence,
                    match_score=hit.match_score,
                    reasons=reasons,
                    matched_axes=hit.matched_axes,
                    missing_axes=hit.missing_axes,
                )
            )
        if views and owner_id is not None:
            self._store.commit()

        end_cursor = (
            _sign_cursor(
                {
                    "fp": scope_fp,
                    "seen": new_seen,
                    "exp": (now + CURSOR_TTL).timestamp(),
                },
                self._key,
            )
            if has_next and views
            else None
        )

        return TasteBrowsePageView(
            request_id=req_id,
            strategy=strategy,
            policy_version=policy_version,
            used_default_location=used_default_location,
            hits=tuple(views),
            end_cursor=end_cursor,
            has_next_page=has_next,
        )

    @staticmethod
    def _validate_request(req: TasteBrowseRequest) -> None:
        if req.surface not in {"FEED", "SEARCH", "NEARBY"}:
            raise ValidationError(
                "Bề mặt không hợp lệ.",
                field_errors=(
                    FieldError("surface", "INVALID_VALUE", "Chỉ nhận FEED/SEARCH/NEARBY"),
                ),
            )
        if not req.session_id.strip() or len(req.session_id.strip()) > 96:
            raise ValidationError(
                "sessionId không hợp lệ.",
                field_errors=(FieldError("sessionId", "INVALID_VALUE", "Thiếu sessionId"),),
            )
        if not (1 <= req.first <= 30):
            raise ValidationError(
                "Kích thước trang phải từ 1 đến 30.",
                field_errors=(FieldError("page.first", "INVALID_VALUE", "first 1..30"),),
            )
        try:
            validate_preferences(req.intent, temporary=True)
        except ValueError as exc:
            raise ValidationError(
                "Lựa chọn khẩu vị phiên không hợp lệ.",
                field_errors=(FieldError("intent", "INVALID_VALUE", str(exc)),),
            ) from None

        if req.surface == "FEED":
            if (
                req.query is not None
                or req.latitude is not None
                or req.longitude is not None
                or req.radius_meters is not None
            ):
                raise ValidationError(
                    "FEED không nhận từ khóa hoặc tọa độ.",
                    field_errors=(
                        FieldError("surface", "INVALID_VALUE", "FEED cấm query/location"),
                    ),
                )
        elif req.surface == "SEARCH":
            trimmed = (req.query or "").strip()
            if len(trimmed) < 2:
                raise ValidationError(
                    "Từ khóa tìm kiếm cần ít nhất 2 ký tự.",
                    field_errors=(FieldError("query", "MIN_LENGTH", "Cần ít nhất 2 ký tự."),),
                )
            if (
                req.latitude is not None
                or req.longitude is not None
                or req.radius_meters is not None
            ):
                raise ValidationError(
                    "SEARCH không nhận tọa độ hoặc bán kính.",
                    field_errors=(FieldError("location", "INVALID_VALUE", "SEARCH cấm location"),),
                )
        elif req.surface == "NEARBY":
            if req.query is not None:
                raise ValidationError(
                    "NEARBY không nhận từ khóa.",
                    field_errors=(FieldError("query", "INVALID_VALUE", "NEARBY cấm query"),),
                )
            if req.radius_meters is not None and not (1 <= req.radius_meters <= MAX_RADIUS_METERS):
                raise ValidationError(
                    "Bán kính phải từ 1 đến 5000 mét.",
                    field_errors=(FieldError("radiusMeters", "INVALID_VALUE", "1..5000 m"),),
                )
            if (req.latitude is None) != (req.longitude is None):
                raise ValidationError(
                    "Tọa độ không đầy đủ.",
                    field_errors=(FieldError("location", "INVALID_VALUE", "Thiếu vĩ độ/kinh độ"),),
                )
            if req.latitude is not None and req.longitude is not None:
                if (
                    not math.isfinite(req.latitude)
                    or not math.isfinite(req.longitude)
                    or not (-90.0 <= req.latitude <= 90.0)
                    or not (-180.0 <= req.longitude <= 180.0)
                ):
                    raise ValidationError(
                        "Tọa độ ngoài miền hợp lệ.",
                        field_errors=(FieldError("location", "INVALID_VALUE", "Tọa độ sai"),),
                    )


def refresh_taste_snapshot(
    store: TasteStore,
    *,
    clock: Clock,
    policy_version: str | None = None,
    reason: str = "scheduled_refresh",
    post_meta: Mapping[int, tuple[int | None, str | None]] | None = None,
    social_reconciler: Callable[
        [Sequence[tuple[int, int]]], Mapping[tuple[int, int], tuple[bool, bool]]
    ]
    | None = None,
) -> TastePolicyRecord:
    """H4 J1 job: aggregate evidence, refresh bias & affinity, and publish snapshot pointer."""
    now = clock.now()
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    deactivated = store.list_deactivated_users()
    evidence_rows = [
        ev
        for ev in store.list_accepted_evidence()
        if ev.author_id is None or ev.author_id not in deactivated
    ]

    # Deduplicate repeated evidence per (post_id, content_revision, axis, author_or_source)
    # so spam from a single author never inflates sample weight.
    grouped: dict[tuple[int, int, str, int], dict[str, list[tuple[float, float, bool]]]] = {}
    for ev in evidence_rows:
        if ev.level is None or ev.axis not in TASTE_AXES:
            continue
        key = (ev.post_id, ev.content_revision, ev.axis, ev.dish_id)
        actor_key = f"u:{ev.author_id}" if ev.author_id is not None else f"s:{ev.source_id}"
        weight = (
            1.0 if ev.source_kind == "TASTING" else (0.75 if ev.source_kind == "AUTHOR" else 0.5)
        )
        grouped.setdefault(key, {}).setdefault(actor_key, []).append(
            (float(ev.level), weight, ev.trusted)
        )

    snapshot_id = f"snap-{now.strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(3)}"
    snap_entries: list[TasteSnapshotEntry] = []
    meta = post_meta or {}

    # Track per-(post, axis) reference mean for leave-one-out user bias calculation.
    tasting_by_item: dict[tuple[int, str], dict[int, float]] = {}
    for ev in evidence_rows:
        if ev.source_kind == "TASTING" and ev.author_id is not None and ev.level is not None:
            tasting_by_item.setdefault((ev.post_id, ev.axis), {})[ev.author_id] = float(ev.level)

    # Refresh user perception bias b(u, k) from shared tasted items only (leave-one-out mean).
    user_diffs: dict[tuple[int, str], list[float]] = {}
    for (_pid, axis), ratings in tasting_by_item.items():
        if len(ratings) < 2:
            continue
        total = sum(ratings.values())
        cnt = len(ratings)
        for uid, u_val in ratings.items():
            other_mean = (total - u_val) / (cnt - 1)
            user_diffs.setdefault((uid, axis), []).append(u_val - other_mean)

    bias_ver = f"bias-{snapshot_id}"
    user_bias_lookup: dict[tuple[int, str], float] = {}
    for (uid, axis), diffs in user_diffs.items():
        b_val, calibrated = compute_user_bias(diffs)
        user_bias_lookup[(uid, axis)] = b_val if calibrated else 0.0
        store.save_viewer_bias(
            uid,
            axis,
            bias_version=bias_ver,
            bias_value=b_val,
            shared_count=len(diffs),
            lambda_param=5.0,
            calibrated=calibrated,
            now=now,
        )

    for (post_id, rev, axis, dish_id), by_actor in grouped.items():
        samples: list[tuple[float, float]] = []
        any_trusted = False
        for actor_key, entries in by_actor.items():
            # Average multiple mentions by the same author into a single capped vote.
            avg_lvl = sum(v for v, _, _ in entries) / len(entries)
            max_w = max(w for _, w, _ in entries)
            if actor_key.startswith("u:"):
                author_id = int(actor_key[2:])
                avg_lvl = max(0.0, min(4.0, avg_lvl - user_bias_lookup.get((author_id, axis), 0.0)))
            samples.append((avg_lvl, max_w))
            if any(t for _, _, t in entries):
                any_trusted = True
        mean_val, eff_n, std_dev = compute_weighted_aggregate(samples)
        rest_id, recipe_ver = meta.get(post_id, (None, None))
        snap_entries.append(
            TasteSnapshotEntry(
                snapshot_id=snapshot_id,
                post_id=post_id,
                content_revision=rev,
                axis=axis,
                dish_id=dish_id,
                restaurant_id=rest_id,
                recipe_version=recipe_ver,
                mean_level=round(mean_val, 5),
                trusted=any_trusted,
                sample_count=len(samples),
                effective_n=round(eff_n, 4),
                std_dev=round(std_dev, 4),
            )
        )

    if snap_entries:
        store.save_snapshot_rows(snap_entries, now)

    prev = store.get_active_policy()
    new_version = policy_version or f"H-3.1-{snapshot_id}"
    # Reconcile Social liked/saved signals if reconciler provided (without double-counting).
    pending_social_pairs = 0
    if social_reconciler is not None:
        # Refresh affinity for ALL owners who have taste events (not only evidence authors).
        post_to_dish = {e.post_id: e.dish_id for e in snap_entries}
        seen_owners = set(store.list_event_owners())
        for uid in sorted(seen_owners):
            user_events = store.list_user_events(uid)
            by_dish_session: dict[tuple[int, str], tuple[float, float]] = {}
            pairs = list(dict.fromkeys((uid, ev.post_id) for ev in user_events))
            social_states = social_reconciler(pairs) if pairs else {}
            for uev in user_events:
                did = post_to_dish.get(uev.post_id)
                if did is None:
                    continue
                age_days = max(0.0, (now - uev.received_at).total_seconds() / 86400.0)
                reward: float | None = None
                if uev.action in {"MATCH", "JUST_RIGHT"}:
                    reward = 1.0
                elif uev.action == "MISMATCH":
                    reward = -1.0
                else:
                    # Missing pair must remain pending sync (never assume False/False).
                    state = social_states.get((uid, uev.post_id))
                    if state is None:
                        pending_social_pairs += 1
                        continue
                    liked, saved = state
                    if liked or saved:
                        reward = 0.5
                if reward is not None:
                    by_dish_session[(did, uev.session_id)] = (age_days, reward)
            by_dish: dict[int, list[tuple[float, float]]] = {}
            for (did, _sess), sig in by_dish_session.items():
                by_dish.setdefault(did, []).append(sig)
            for did, sigs in by_dish.items():
                score = compute_affinity(sigs, session_count=len(sigs))
                store.save_viewer_affinity(
                    uid,
                    did,
                    policy_version=new_version,
                    score=score,
                    effective_signal_sum=sum(r for _, r in sigs),
                    session_count=len(sigs),
                    now=now,
                )

    policy = TastePolicyRecord(
        version=new_version,
        active_snapshot_id=snapshot_id,
        previous_version=prev.version if prev is not None else None,
        is_active=True,
        metrics_json={
            "snapshotRows": len(snap_entries),
            "calibratedUsers": len(user_bias_lookup),
            "pendingSocialPairs": pending_social_pairs,
        },
        reason=reason,
    )
    store.save_policy(policy, now)
    return policy


def rollback_taste_policy(
    store: TasteStore, *, target_version: str | None = None, clock: Clock
) -> TastePolicyRecord | None:
    """H4 rollback: atomically reactivate `target_version` or `active.previous_version`."""
    active = store.get_active_policy()
    chosen = target_version or (active.previous_version if active is not None else None)
    if not chosen:
        return None
    return store.activate_policy(chosen, clock.now())
