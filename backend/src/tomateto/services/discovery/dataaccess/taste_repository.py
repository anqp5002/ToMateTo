"""Discovery Taste persistence (`taste_*` tables): SQL implementation + in-memory test store."""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import text
from sqlalchemy.orm import Session

from tomateto.services.discovery.business.taste_ranking import TastePreferenceSpec


@dataclass(frozen=True, slots=True)
class TasteProfileRecord:
    owner_id: int
    revision: int
    preferences: tuple[TastePreferenceSpec, ...]
    last_request_id: str | None = None
    last_payload_hash: str | None = None


@dataclass(frozen=True, slots=True)
class TasteEvidenceRecord:
    source_id: str
    content_revision: int
    segment_id: str
    post_id: int
    dish_id: int
    axis: str
    model_version: str
    source_kind: str  # AUTHOR | TASTING | MODEL
    author_id: int | None
    present: bool
    level: int | None
    expected_level: float | None
    sentiment: str | None
    level_needs_review: bool
    sentiment_needs_review: bool
    presence_score: float
    level_score: float | None
    sentiment_score: float | None
    review_status: str  # ACCEPTED | PENDING_REVIEW | REJECTED
    trusted: bool
    created_at: datetime


@dataclass(frozen=True, slots=True)
class TasteSnapshotEntry:
    snapshot_id: str
    post_id: int
    content_revision: int
    axis: str
    dish_id: int
    restaurant_id: int | None
    recipe_version: str | None
    mean_level: float
    trusted: bool
    sample_count: int
    effective_n: float
    std_dev: float


@dataclass(frozen=True, slots=True)
class TasteExposureRecord:
    token_hash: str
    request_id: str
    owner_id: int | None
    session_id: str
    post_id: int
    surface: str
    position: int
    strategy: str
    policy_version: str
    snapshot_id: str | None
    recipe_version: str | None
    content_revision: int
    expires_at: datetime
    created_at: datetime
    dish_id: int | None = None
    intent_targets: Mapping[str, int] | None = None


@dataclass(frozen=True, slots=True)
class TasteEventRecord:
    owner_id: int
    event_id: str
    token_hash: str
    post_id: int
    session_id: str
    action: str
    observed_at: datetime
    received_at: datetime
    draft_id: str | None
    axis: str | None
    perceived_level: int | None
    payload_hash: str
    policy_version: str


@dataclass(frozen=True, slots=True)
class TasteDraftRecord:
    owner_id: int
    draft_id: str
    post_id: int
    content_revision: int
    recipe_version: str
    axis: str
    step_index: int
    original_step: str
    suggestion: str
    request_id: str
    feedback_action: str | None = None
    feedback_level: int | None = None
    discarded_at: datetime | None = None
    discard_request_id: str | None = None
    created_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class TastePolicyRecord:
    version: str
    active_snapshot_id: str | None
    previous_version: str | None
    is_active: bool
    metrics_json: dict[str, Any]
    reason: str
    approved_by: str | None = None


@dataclass(frozen=True, slots=True)
class BrowsePostSeed:
    """Candidate metadata read from Discovery's own read models (`search_documents`, `rm_*`)."""

    post_id: int
    author_id: int
    dish_id: int
    dish_name: str
    caption: str | None
    restaurant_id: int | None
    restaurant_name: str | None
    latitude: float | None
    longitude: float | None
    created_at: datetime
    is_trending: bool = False


class TasteStore(Protocol):
    """Persistence contract for Discovery's taste intelligence tables."""

    def commit(self) -> None: ...
    def get_profile(self, owner_id: int) -> TasteProfileRecord: ...
    def save_profile(
        self,
        owner_id: int,
        *,
        new_revision: int,
        preferences: Sequence[TastePreferenceSpec],
        request_id: str,
        payload_hash: str,
        now: datetime,
    ) -> TasteProfileRecord: ...
    def delete_user_data(self, user_id: int, now: datetime) -> None: ...
    def list_deactivated_users(self) -> frozenset[int]: ...
    def list_hidden_posts(self, owner_id: int) -> frozenset[int]: ...
    def hide_post(self, owner_id: int, post_id: int, now: datetime) -> None: ...
    def unhide_post(self, owner_id: int, post_id: int) -> None: ...
    def save_exposure(self, record: TasteExposureRecord) -> None: ...
    def get_exposure(self, token_hash: str) -> TasteExposureRecord | None: ...
    def get_event(self, owner_id: int, event_id: str) -> TasteEventRecord | None: ...
    def save_events(self, events: Sequence[TasteEventRecord]) -> None: ...
    def list_user_events(
        self, owner_id: int, *, post_id: int | None = None
    ) -> list[TasteEventRecord]: ...
    def list_event_owners(self) -> list[int]: ...
    def upsert_evidence(self, record: TasteEvidenceRecord, now: datetime) -> None: ...
    def list_accepted_evidence(self) -> list[TasteEvidenceRecord]: ...
    def delete_post_taste_data(self, post_id: int) -> None: ...
    def get_active_policy(self) -> TastePolicyRecord | None: ...
    def save_policy(self, policy: TastePolicyRecord, now: datetime) -> None: ...
    def activate_policy(self, version: str, now: datetime) -> TastePolicyRecord | None: ...
    def save_snapshot_rows(self, rows: Sequence[TasteSnapshotEntry], now: datetime) -> None: ...
    def load_snapshot_for_posts(
        self, snapshot_id: str, post_ids: Sequence[int]
    ) -> dict[int, list[TasteSnapshotEntry]]: ...
    def load_viewer_biases(self, owner_id: int) -> dict[str, tuple[float, bool]]: ...
    def save_viewer_bias(
        self,
        owner_id: int,
        axis: str,
        *,
        bias_version: str,
        bias_value: float,
        shared_count: int,
        lambda_param: float,
        calibrated: bool,
        now: datetime,
    ) -> None: ...
    def load_viewer_affinities(self, owner_id: int) -> dict[int, float]: ...
    def save_viewer_affinity(
        self,
        owner_id: int,
        dish_id: int,
        *,
        policy_version: str,
        score: float,
        effective_signal_sum: float,
        session_count: int,
        now: datetime,
    ) -> None: ...
    def get_active_draft(
        self, owner_id: int, post_id: int, recipe_version: str
    ) -> TasteDraftRecord | None: ...
    def get_draft_by_id(self, owner_id: int, draft_id: str) -> TasteDraftRecord | None: ...
    def get_draft_by_request(self, owner_id: int, request_id: str) -> TasteDraftRecord | None: ...
    def get_draft_by_discard_request(
        self, owner_id: int, request_id: str
    ) -> TasteDraftRecord | None: ...
    def save_draft(self, draft: TasteDraftRecord, now: datetime) -> None: ...
    def mark_draft_discarded(
        self, owner_id: int, draft_id: str, request_id: str, now: datetime
    ) -> bool: ...
    def record_draft_feedback(
        self,
        owner_id: int,
        draft_id: str,
        action: str,
        perceived_level: int | None,
        now: datetime,
    ) -> None: ...
    def has_prior_too_high_feedback(self, owner_id: int, post_id: int, axis: str) -> bool: ...
    def list_browse_candidates(
        self,
        *,
        surface: str,
        query: str | None = None,
        excluded_user_ids: frozenset[int] = frozenset(),
        limit: int = 120,
    ) -> list[BrowsePostSeed]: ...
    def list_viewer_known_dishes(self, owner_id: int) -> frozenset[int]: ...


class SqlTasteRepository:
    """PostgreSQL repository operating exclusively on Discovery-owned tables."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def commit(self) -> None:
        self._session.commit()

    def get_profile(self, owner_id: int) -> TasteProfileRecord:
        prof = (
            self._session.execute(
                text(
                    "SELECT owner_id, revision, last_request_id, last_payload_hash "
                    "FROM taste_profile WHERE owner_id = :owner_id"
                ),
                {"owner_id": owner_id},
            )
            .mappings()
            .first()
        )
        if prof is None:
            return TasteProfileRecord(owner_id=owner_id, revision=0, preferences=())
        pref_rows = (
            self._session.execute(
                text(
                    "SELECT axis, target, weight FROM taste_preference "
                    "WHERE owner_id = :owner_id ORDER BY axis ASC"
                ),
                {"owner_id": owner_id},
            )
            .mappings()
            .all()
        )
        prefs = tuple(
            TastePreferenceSpec(
                axis=str(r["axis"]),
                target=int(r["target"]),
                weight=int(r["weight"]),
            )
            for r in pref_rows
        )
        return TasteProfileRecord(
            owner_id=owner_id,
            revision=int(prof["revision"]),
            preferences=prefs,
            last_request_id=prof["last_request_id"],
            last_payload_hash=prof["last_payload_hash"],
        )

    def save_profile(
        self,
        owner_id: int,
        *,
        new_revision: int,
        preferences: Sequence[TastePreferenceSpec],
        request_id: str,
        payload_hash: str,
        now: datetime,
    ) -> TasteProfileRecord:
        resp_json = json.dumps(
            {
                "revision": new_revision,
                "preferences": [
                    {"axis": p.axis, "target": p.target, "weight": p.weight} for p in preferences
                ],
            }
        )
        self._session.execute(
            text(
                """
                INSERT INTO taste_profile (
                    owner_id, revision, last_request_id, last_payload_hash,
                    last_response_json, created_at, updated_at
                )
                VALUES (
                    :owner_id, :revision, :req_id, :phash,
                    CAST(:resp AS jsonb), :now, :now
                )
                ON CONFLICT (owner_id) DO UPDATE SET
                    revision = EXCLUDED.revision,
                    last_request_id = EXCLUDED.last_request_id,
                    last_payload_hash = EXCLUDED.last_payload_hash,
                    last_response_json = EXCLUDED.last_response_json,
                    updated_at = EXCLUDED.updated_at
                """
            ),
            {
                "owner_id": owner_id,
                "revision": new_revision,
                "req_id": request_id,
                "phash": payload_hash,
                "resp": resp_json,
                "now": now,
            },
        )
        self._session.execute(
            text("DELETE FROM taste_preference WHERE owner_id = :owner_id"),
            {"owner_id": owner_id},
        )
        for pref in preferences:
            self._session.execute(
                text(
                    """
                    INSERT INTO taste_preference (owner_id, axis, target, weight, updated_at)
                    VALUES (:owner_id, :axis, :target, :weight, :now)
                    """
                ),
                {
                    "owner_id": owner_id,
                    "axis": pref.axis,
                    "target": pref.target,
                    "weight": pref.weight,
                    "now": now,
                },
            )
        return TasteProfileRecord(
            owner_id=owner_id,
            revision=new_revision,
            preferences=tuple(preferences),
            last_request_id=request_id,
            last_payload_hash=payload_hash,
        )

    def delete_user_data(self, user_id: int, now: datetime) -> None:
        self._session.execute(
            text(
                """
                INSERT INTO taste_deactivated_users (user_id, deactivated_at)
                VALUES (:uid, :now)
                ON CONFLICT (user_id) DO UPDATE SET deactivated_at = EXCLUDED.deactivated_at
                """
            ),
            {"uid": user_id, "now": now},
        )
        for tbl, col in (
            ("taste_preference", "owner_id"),
            ("taste_profile", "owner_id"),
            ("taste_draft", "owner_id"),
            ("taste_exposure", "owner_id"),
            ("taste_hide", "owner_id"),
            ("taste_user_bias", "owner_id"),
            ("taste_user_affinity", "owner_id"),
            ("taste_event", "owner_id"),
        ):
            self._session.execute(text(f"DELETE FROM {tbl} WHERE {col} = :uid"), {"uid": user_id})  # noqa: S608

    def list_deactivated_users(self) -> frozenset[int]:
        rows = self._session.execute(text("SELECT user_id FROM taste_deactivated_users")).all()
        return frozenset(int(r[0]) for r in rows)

    def list_hidden_posts(self, owner_id: int) -> frozenset[int]:
        rows = self._session.execute(
            text("SELECT post_id FROM taste_hide WHERE owner_id = :owner_id"),
            {"owner_id": owner_id},
        ).all()
        return frozenset(int(r[0]) for r in rows)

    def hide_post(self, owner_id: int, post_id: int, now: datetime) -> None:
        self._session.execute(
            text(
                """
                INSERT INTO taste_hide (owner_id, post_id, hidden_at)
                VALUES (:owner_id, :post_id, :now)
                ON CONFLICT (owner_id, post_id) DO UPDATE SET hidden_at = EXCLUDED.hidden_at
                """
            ),
            {"owner_id": owner_id, "post_id": post_id, "now": now},
        )

    def unhide_post(self, owner_id: int, post_id: int) -> None:
        self._session.execute(
            text("DELETE FROM taste_hide WHERE owner_id = :owner_id AND post_id = :post_id"),
            {"owner_id": owner_id, "post_id": post_id},
        )

    def save_exposure(self, record: TasteExposureRecord) -> None:
        intent_raw = (
            json.dumps(dict(record.intent_targets), sort_keys=True)
            if record.intent_targets
            else None
        )
        self._session.execute(
            text(
                """
                INSERT INTO taste_exposure (
                    token_hash, request_id, owner_id, session_id, post_id, surface,
                    position, strategy, policy_version, snapshot_id, recipe_version,
                    dish_id, intent_json, content_revision, expires_at, created_at
                )
                VALUES (
                    :token_hash, :request_id, :owner_id, :session_id, :post_id, :surface,
                    :position, :strategy, :policy_version, :snapshot_id, :recipe_version,
                    :dish_id, CAST(:intent_json AS jsonb), :content_revision,
                    :expires_at, :created_at
                )
                ON CONFLICT (token_hash) DO NOTHING
                """
            ),
            {
                "token_hash": record.token_hash,
                "request_id": record.request_id,
                "owner_id": record.owner_id,
                "session_id": record.session_id,
                "post_id": record.post_id,
                "surface": record.surface,
                "position": record.position,
                "strategy": record.strategy,
                "policy_version": record.policy_version,
                "snapshot_id": record.snapshot_id,
                "recipe_version": record.recipe_version,
                "dish_id": record.dish_id,
                "intent_json": intent_raw,
                "content_revision": record.content_revision,
                "expires_at": record.expires_at,
                "created_at": record.created_at,
            },
        )

    def get_exposure(self, token_hash: str) -> TasteExposureRecord | None:
        row = (
            self._session.execute(
                text(
                    """
                    SELECT token_hash, request_id, owner_id, session_id, post_id, surface,
                           position, strategy, policy_version, snapshot_id, recipe_version,
                           dish_id, intent_json, content_revision, expires_at, created_at
                    FROM taste_exposure WHERE token_hash = :token_hash
                    """
                ),
                {"token_hash": token_hash},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        raw_intent = row["intent_json"]
        intent_targets: dict[str, int] | None = None
        if isinstance(raw_intent, dict):
            intent_targets = {str(k): int(v) for k, v in raw_intent.items()}
        return TasteExposureRecord(
            token_hash=str(row["token_hash"]),
            request_id=str(row["request_id"]),
            owner_id=int(row["owner_id"]) if row["owner_id"] is not None else None,
            session_id=str(row["session_id"]),
            post_id=int(row["post_id"]),
            surface=str(row["surface"]),
            position=int(row["position"]),
            strategy=str(row["strategy"]),
            policy_version=str(row["policy_version"]),
            snapshot_id=row["snapshot_id"],
            recipe_version=row["recipe_version"],
            dish_id=int(row["dish_id"]) if row["dish_id"] is not None else None,
            intent_targets=intent_targets,
            content_revision=int(row["content_revision"]),
            expires_at=row["expires_at"],
            created_at=row["created_at"],
        )

    def get_event(self, owner_id: int, event_id: str) -> TasteEventRecord | None:
        row = (
            self._session.execute(
                text(
                    """
                    SELECT owner_id, event_id, token_hash, post_id, session_id, action,
                           observed_at, received_at, draft_id, axis, perceived_level,
                           payload_hash, policy_version
                    FROM taste_event WHERE owner_id = :owner_id AND event_id = :event_id
                    """
                ),
                {"owner_id": owner_id, "event_id": event_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        return self._row_to_event(row)

    def save_events(self, events: Sequence[TasteEventRecord]) -> None:
        for ev in events:
            self._session.execute(
                text(
                    """
                    INSERT INTO taste_event (
                        owner_id, event_id, token_hash, post_id, session_id, action,
                        observed_at, received_at, draft_id, axis, perceived_level,
                        payload_hash, policy_version
                    )
                    VALUES (
                        :owner_id, :event_id, :token_hash, :post_id, :session_id, :action,
                        :observed_at, :received_at, :draft_id, :axis, :perceived_level,
                        :payload_hash, :policy_version
                    )
                    ON CONFLICT (owner_id, event_id) DO NOTHING
                    """
                ),
                {
                    "owner_id": ev.owner_id,
                    "event_id": ev.event_id,
                    "token_hash": ev.token_hash,
                    "post_id": ev.post_id,
                    "session_id": ev.session_id,
                    "action": ev.action,
                    "observed_at": ev.observed_at,
                    "received_at": ev.received_at,
                    "draft_id": ev.draft_id,
                    "axis": ev.axis,
                    "perceived_level": ev.perceived_level,
                    "payload_hash": ev.payload_hash,
                    "policy_version": ev.policy_version,
                },
            )

    def list_user_events(
        self, owner_id: int, *, post_id: int | None = None
    ) -> list[TasteEventRecord]:
        if post_id is not None:
            rows = (
                self._session.execute(
                    text(
                        """
                        SELECT owner_id, event_id, token_hash, post_id, session_id, action,
                               observed_at, received_at, draft_id, axis, perceived_level,
                               payload_hash, policy_version
                        FROM taste_event
                        WHERE owner_id = :owner_id AND post_id = :post_id
                        ORDER BY received_at ASC
                        """
                    ),
                    {"owner_id": owner_id, "post_id": post_id},
                )
                .mappings()
                .all()
            )
        else:
            rows = (
                self._session.execute(
                    text(
                        """
                        SELECT owner_id, event_id, token_hash, post_id, session_id, action,
                               observed_at, received_at, draft_id, axis, perceived_level,
                               payload_hash, policy_version
                        FROM taste_event WHERE owner_id = :owner_id ORDER BY received_at ASC
                        """
                    ),
                    {"owner_id": owner_id},
                )
                .mappings()
                .all()
            )
        return [self._row_to_event(r) for r in rows]

    def list_event_owners(self) -> list[int]:
        rows = self._session.execute(
            text("SELECT DISTINCT owner_id FROM taste_event ORDER BY owner_id ASC")
        ).all()
        return [int(r[0]) for r in rows]

    @staticmethod
    def _row_to_event(row: Mapping[Any, Any]) -> TasteEventRecord:
        return TasteEventRecord(
            owner_id=int(row["owner_id"]),
            event_id=str(row["event_id"]),
            token_hash=str(row["token_hash"]),
            post_id=int(row["post_id"]),
            session_id=str(row["session_id"]),
            action=str(row["action"]),
            observed_at=row["observed_at"],
            received_at=row["received_at"],
            draft_id=row["draft_id"],
            axis=row["axis"],
            perceived_level=(
                int(row["perceived_level"]) if row["perceived_level"] is not None else None
            ),
            payload_hash=str(row["payload_hash"]),
            policy_version=str(row["policy_version"]),
        )

    def upsert_evidence(self, record: TasteEvidenceRecord, now: datetime) -> None:
        self._session.execute(
            text(
                """
                INSERT INTO taste_evidence (
                    source_id, content_revision, segment_id, post_id, dish_id, axis,
                    model_version, source_kind, author_id, present, level, expected_level,
                    sentiment, level_needs_review, sentiment_needs_review, presence_score,
                    level_score, sentiment_score, review_status, trusted, created_at, updated_at
                )
                VALUES (
                    :source_id, :content_revision, :segment_id, :post_id, :dish_id, :axis,
                    :model_version, :source_kind, :author_id, :present, :level, :expected_level,
                    :sentiment, :level_needs_review, :sentiment_needs_review, :presence_score,
                    :level_score, :sentiment_score, :review_status, :trusted, :created_at, :now
                )
                ON CONFLICT (
                    source_id, content_revision, segment_id, dish_id, axis, model_version
                )
                DO UPDATE SET
                    present = EXCLUDED.present,
                    level = EXCLUDED.level,
                    expected_level = EXCLUDED.expected_level,
                    sentiment = EXCLUDED.sentiment,
                    level_needs_review = EXCLUDED.level_needs_review,
                    sentiment_needs_review = EXCLUDED.sentiment_needs_review,
                    presence_score = EXCLUDED.presence_score,
                    level_score = EXCLUDED.level_score,
                    sentiment_score = EXCLUDED.sentiment_score,
                    review_status = EXCLUDED.review_status,
                    trusted = EXCLUDED.trusted,
                    updated_at = EXCLUDED.updated_at
                """
            ),
            {
                "source_id": record.source_id,
                "content_revision": record.content_revision,
                "segment_id": record.segment_id,
                "post_id": record.post_id,
                "dish_id": record.dish_id,
                "axis": record.axis,
                "model_version": record.model_version,
                "source_kind": record.source_kind,
                "author_id": record.author_id,
                "present": record.present,
                "level": record.level,
                "expected_level": record.expected_level,
                "sentiment": record.sentiment,
                "level_needs_review": record.level_needs_review,
                "sentiment_needs_review": record.sentiment_needs_review,
                "presence_score": record.presence_score,
                "level_score": record.level_score,
                "sentiment_score": record.sentiment_score,
                "review_status": record.review_status,
                "trusted": record.trusted,
                "created_at": record.created_at,
                "now": now,
            },
        )

    def list_accepted_evidence(self) -> list[TasteEvidenceRecord]:
        rows = (
            self._session.execute(
                text(
                    """
                    SELECT source_id, content_revision, segment_id, post_id, dish_id, axis,
                           model_version, source_kind, author_id, present, level, expected_level,
                           sentiment, level_needs_review, sentiment_needs_review, presence_score,
                           level_score, sentiment_score, review_status, trusted, created_at
                    FROM taste_evidence
                    WHERE review_status = 'ACCEPTED' AND present = true AND level IS NOT NULL
                    ORDER BY created_at ASC
                    """
                )
            )
            .mappings()
            .all()
        )
        return [
            TasteEvidenceRecord(
                source_id=str(r["source_id"]),
                content_revision=int(r["content_revision"]),
                segment_id=str(r["segment_id"]),
                post_id=int(r["post_id"]),
                dish_id=int(r["dish_id"]),
                axis=str(r["axis"]),
                model_version=str(r["model_version"]),
                source_kind=str(r["source_kind"]),
                author_id=int(r["author_id"]) if r["author_id"] is not None else None,
                present=bool(r["present"]),
                level=int(r["level"]) if r["level"] is not None else None,
                expected_level=(
                    float(r["expected_level"]) if r["expected_level"] is not None else None
                ),
                sentiment=r["sentiment"],
                level_needs_review=bool(r["level_needs_review"]),
                sentiment_needs_review=bool(r["sentiment_needs_review"]),
                presence_score=float(r["presence_score"]),
                level_score=float(r["level_score"]) if r["level_score"] is not None else None,
                sentiment_score=(
                    float(r["sentiment_score"]) if r["sentiment_score"] is not None else None
                ),
                review_status=str(r["review_status"]),
                trusted=bool(r["trusted"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def delete_post_taste_data(self, post_id: int) -> None:
        for tbl in ("taste_snapshot", "taste_evidence", "taste_exposure", "taste_draft"):
            self._session.execute(
                text(f"DELETE FROM {tbl} WHERE post_id = :post_id"),  # noqa: S608
                {"post_id": post_id},
            )

    def get_active_policy(self) -> TastePolicyRecord | None:
        row = (
            self._session.execute(
                text(
                    """
                    SELECT version, active_snapshot_id, previous_version, is_active,
                           metrics_json, reason, approved_by
                    FROM taste_policy WHERE is_active = true
                    ORDER BY updated_at DESC LIMIT 1
                    """
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        return TastePolicyRecord(
            version=str(row["version"]),
            active_snapshot_id=row["active_snapshot_id"],
            previous_version=row["previous_version"],
            is_active=bool(row["is_active"]),
            metrics_json=dict(row["metrics_json"] or {}),
            reason=str(row["reason"] or ""),
            approved_by=row["approved_by"],
        )

    def save_policy(self, policy: TastePolicyRecord, now: datetime) -> None:
        if policy.is_active:
            self._session.execute(text("UPDATE taste_policy SET is_active = false"))
        self._session.execute(
            text(
                """
                INSERT INTO taste_policy (
                    version, active_snapshot_id, previous_version, is_active,
                    metrics_json, reason, approved_by, created_at, updated_at
                )
                VALUES (
                    :version, :snap, :prev, :active,
                    CAST(:metrics AS jsonb), :reason, :approved_by, :now, :now
                )
                ON CONFLICT (version) DO UPDATE SET
                    active_snapshot_id = EXCLUDED.active_snapshot_id,
                    previous_version = EXCLUDED.previous_version,
                    is_active = EXCLUDED.is_active,
                    metrics_json = EXCLUDED.metrics_json,
                    reason = EXCLUDED.reason,
                    approved_by = EXCLUDED.approved_by,
                    updated_at = EXCLUDED.updated_at
                """
            ),
            {
                "version": policy.version,
                "snap": policy.active_snapshot_id,
                "prev": policy.previous_version,
                "active": policy.is_active,
                "metrics": json.dumps(policy.metrics_json),
                "reason": policy.reason,
                "approved_by": policy.approved_by,
                "now": now,
            },
        )

    def activate_policy(self, version: str, now: datetime) -> TastePolicyRecord | None:
        row = (
            self._session.execute(
                text("SELECT version FROM taste_policy WHERE version = :v"),
                {"v": version},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        self._session.execute(text("UPDATE taste_policy SET is_active = false"))
        self._session.execute(
            text(
                "UPDATE taste_policy SET is_active = true, updated_at = :now " "WHERE version = :v"
            ),
            {"v": version, "now": now},
        )
        return self.get_active_policy()

    def save_snapshot_rows(self, rows: Sequence[TasteSnapshotEntry], now: datetime) -> None:
        for row in rows:
            self._session.execute(
                text(
                    """
                    INSERT INTO taste_snapshot (
                        snapshot_id, post_id, content_revision, axis, dish_id,
                        restaurant_id, recipe_version, mean_level, trusted,
                        sample_count, effective_n, std_dev, created_at
                    )
                    VALUES (
                        :snapshot_id, :post_id, :content_revision, :axis, :dish_id,
                        :restaurant_id, :recipe_version, :mean_level, :trusted,
                        :sample_count, :effective_n, :std_dev, :now
                    )
                    ON CONFLICT (snapshot_id, post_id, content_revision, axis)
                    DO UPDATE SET
                        mean_level = EXCLUDED.mean_level,
                        trusted = EXCLUDED.trusted,
                        sample_count = EXCLUDED.sample_count,
                        effective_n = EXCLUDED.effective_n,
                        std_dev = EXCLUDED.std_dev
                    """
                ),
                {
                    "snapshot_id": row.snapshot_id,
                    "post_id": row.post_id,
                    "content_revision": row.content_revision,
                    "axis": row.axis,
                    "dish_id": row.dish_id,
                    "restaurant_id": row.restaurant_id,
                    "recipe_version": row.recipe_version,
                    "mean_level": row.mean_level,
                    "trusted": row.trusted,
                    "sample_count": row.sample_count,
                    "effective_n": row.effective_n,
                    "std_dev": row.std_dev,
                    "now": now,
                },
            )

    def load_snapshot_for_posts(
        self, snapshot_id: str, post_ids: Sequence[int]
    ) -> dict[int, list[TasteSnapshotEntry]]:
        if not post_ids:
            return {}
        rows = (
            self._session.execute(
                text(
                    """
                    SELECT snapshot_id, post_id, content_revision, axis, dish_id,
                           restaurant_id, recipe_version, mean_level, trusted,
                           sample_count, effective_n, std_dev
                    FROM taste_snapshot
                    WHERE snapshot_id = :snap AND post_id = ANY(CAST(:ids AS bigint[]))
                    """
                ),
                {"snap": snapshot_id, "ids": list(post_ids)},
            )
            .mappings()
            .all()
        )
        grouped: dict[int, list[TasteSnapshotEntry]] = {}
        for r in rows:
            entry = TasteSnapshotEntry(
                snapshot_id=str(r["snapshot_id"]),
                post_id=int(r["post_id"]),
                content_revision=int(r["content_revision"]),
                axis=str(r["axis"]),
                dish_id=int(r["dish_id"]),
                restaurant_id=int(r["restaurant_id"]) if r["restaurant_id"] is not None else None,
                recipe_version=r["recipe_version"],
                mean_level=float(r["mean_level"]),
                trusted=bool(r["trusted"]),
                sample_count=int(r["sample_count"]),
                effective_n=float(r["effective_n"]),
                std_dev=float(r["std_dev"]),
            )
            grouped.setdefault(entry.post_id, []).append(entry)
        return grouped

    def load_viewer_biases(self, owner_id: int) -> dict[str, tuple[float, bool]]:
        rows = (
            self._session.execute(
                text(
                    """
                    SELECT DISTINCT ON (axis) axis, bias_value, calibrated
                    FROM taste_user_bias
                    WHERE owner_id = :owner_id
                    ORDER BY axis, updated_at DESC
                    """
                ),
                {"owner_id": owner_id},
            )
            .mappings()
            .all()
        )
        return {str(r["axis"]): (float(r["bias_value"]), bool(r["calibrated"])) for r in rows}

    def save_viewer_bias(
        self,
        owner_id: int,
        axis: str,
        *,
        bias_version: str,
        bias_value: float,
        shared_count: int,
        lambda_param: float,
        calibrated: bool,
        now: datetime,
    ) -> None:
        self._session.execute(
            text(
                """
                INSERT INTO taste_user_bias (
                    owner_id, axis, bias_version, bias_value, shared_count,
                    lambda_param, calibrated, data_cutoff_at, updated_at
                )
                VALUES (
                    :owner_id, :axis, :ver, :val, :cnt, :lam, :cal, :now, :now
                )
                ON CONFLICT (owner_id, axis, bias_version) DO UPDATE SET
                    bias_value = EXCLUDED.bias_value,
                    shared_count = EXCLUDED.shared_count,
                    lambda_param = EXCLUDED.lambda_param,
                    calibrated = EXCLUDED.calibrated,
                    updated_at = EXCLUDED.updated_at
                """
            ),
            {
                "owner_id": owner_id,
                "axis": axis,
                "ver": bias_version,
                "val": bias_value,
                "cnt": shared_count,
                "lam": lambda_param,
                "cal": calibrated,
                "now": now,
            },
        )

    def load_viewer_affinities(self, owner_id: int) -> dict[int, float]:
        rows = (
            self._session.execute(
                text(
                    """
                    SELECT DISTINCT ON (dish_id) dish_id, score
                    FROM taste_user_affinity
                    WHERE owner_id = :owner_id AND session_count >= 2
                    ORDER BY dish_id, updated_at DESC
                    """
                ),
                {"owner_id": owner_id},
            )
            .mappings()
            .all()
        )
        return {int(r["dish_id"]): float(r["score"]) for r in rows}

    def save_viewer_affinity(
        self,
        owner_id: int,
        dish_id: int,
        *,
        policy_version: str,
        score: float,
        effective_signal_sum: float,
        session_count: int,
        now: datetime,
    ) -> None:
        self._session.execute(
            text(
                """
                INSERT INTO taste_user_affinity (
                    owner_id, dish_id, policy_version, score, effective_signal_sum,
                    session_count, last_signal_at, updated_at
                )
                VALUES (:owner_id, :dish_id, :ver, :score, :sig, :sess, :now, :now)
                ON CONFLICT (owner_id, dish_id, policy_version) DO UPDATE SET
                    score = EXCLUDED.score,
                    effective_signal_sum = EXCLUDED.effective_signal_sum,
                    session_count = EXCLUDED.session_count,
                    last_signal_at = EXCLUDED.last_signal_at,
                    updated_at = EXCLUDED.updated_at
                """
            ),
            {
                "owner_id": owner_id,
                "dish_id": dish_id,
                "ver": policy_version,
                "score": score,
                "sig": effective_signal_sum,
                "sess": session_count,
                "now": now,
            },
        )

    def get_active_draft(
        self, owner_id: int, post_id: int, recipe_version: str
    ) -> TasteDraftRecord | None:
        row = (
            self._session.execute(
                text(
                    """
                    SELECT owner_id, draft_id, post_id, content_revision, recipe_version,
                           axis, step_index, original_step, suggestion, request_id,
                           feedback_action, feedback_level, discarded_at, discard_request_id,
                           created_at
                    FROM taste_draft
                    WHERE owner_id = :owner_id AND post_id = :post_id
                      AND recipe_version = :rv AND discarded_at IS NULL
                    ORDER BY created_at DESC LIMIT 1
                    """
                ),
                {"owner_id": owner_id, "post_id": post_id, "rv": recipe_version},
            )
            .mappings()
            .first()
        )
        return self._row_to_draft(row) if row is not None else None

    def get_draft_by_id(self, owner_id: int, draft_id: str) -> TasteDraftRecord | None:
        row = (
            self._session.execute(
                text(
                    """
                    SELECT owner_id, draft_id, post_id, content_revision, recipe_version,
                           axis, step_index, original_step, suggestion, request_id,
                           feedback_action, feedback_level, discarded_at, discard_request_id,
                           created_at
                    FROM taste_draft WHERE owner_id = :owner_id AND draft_id = :draft_id
                    """
                ),
                {"owner_id": owner_id, "draft_id": draft_id},
            )
            .mappings()
            .first()
        )
        return self._row_to_draft(row) if row is not None else None

    def get_draft_by_request(self, owner_id: int, request_id: str) -> TasteDraftRecord | None:
        row = (
            self._session.execute(
                text(
                    """
                    SELECT owner_id, draft_id, post_id, content_revision, recipe_version,
                           axis, step_index, original_step, suggestion, request_id,
                           feedback_action, feedback_level, discarded_at, discard_request_id,
                           created_at
                    FROM taste_draft WHERE owner_id = :owner_id AND request_id = :req_id
                    """
                ),
                {"owner_id": owner_id, "req_id": request_id},
            )
            .mappings()
            .first()
        )
        return self._row_to_draft(row) if row is not None else None

    def get_draft_by_discard_request(
        self, owner_id: int, request_id: str
    ) -> TasteDraftRecord | None:
        row = (
            self._session.execute(
                text(
                    """
                    SELECT owner_id, draft_id, post_id, content_revision, recipe_version,
                           axis, step_index, original_step, suggestion, request_id,
                           feedback_action, feedback_level, discarded_at, discard_request_id,
                           created_at
                    FROM taste_draft
                    WHERE owner_id = :owner_id AND discard_request_id = :req_id
                    """
                ),
                {"owner_id": owner_id, "req_id": request_id},
            )
            .mappings()
            .first()
        )
        return self._row_to_draft(row) if row is not None else None

    @staticmethod
    def _row_to_draft(row: Mapping[Any, Any]) -> TasteDraftRecord:
        return TasteDraftRecord(
            owner_id=int(row["owner_id"]),
            draft_id=str(row["draft_id"]),
            post_id=int(row["post_id"]),
            content_revision=int(row["content_revision"]),
            recipe_version=str(row["recipe_version"]),
            axis=str(row["axis"]),
            step_index=int(row["step_index"]),
            original_step=str(row["original_step"]),
            suggestion=str(row["suggestion"]),
            request_id=str(row["request_id"]),
            feedback_action=row["feedback_action"],
            feedback_level=(
                int(row["feedback_level"]) if row["feedback_level"] is not None else None
            ),
            discarded_at=row["discarded_at"],
            discard_request_id=row["discard_request_id"],
            created_at=row["created_at"],
        )

    def save_draft(self, draft: TasteDraftRecord, now: datetime) -> None:
        self._session.execute(
            text(
                """
                INSERT INTO taste_draft (
                    owner_id, draft_id, post_id, content_revision, recipe_version,
                    axis, step_index, original_step, suggestion, request_id,
                    feedback_action, feedback_level, discarded_at, discard_request_id,
                    created_at, updated_at
                )
                VALUES (
                    :owner_id, :draft_id, :post_id, :content_revision, :recipe_version,
                    :axis, :step_index, :original_step, :suggestion, :request_id,
                    :feedback_action, :feedback_level, :discarded_at, :discard_request_id,
                    :now, :now
                )
                ON CONFLICT (owner_id, draft_id) DO UPDATE SET
                    suggestion = EXCLUDED.suggestion,
                    updated_at = EXCLUDED.updated_at
                """
            ),
            {
                "owner_id": draft.owner_id,
                "draft_id": draft.draft_id,
                "post_id": draft.post_id,
                "content_revision": draft.content_revision,
                "recipe_version": draft.recipe_version,
                "axis": draft.axis,
                "step_index": draft.step_index,
                "original_step": draft.original_step,
                "suggestion": draft.suggestion,
                "request_id": draft.request_id,
                "feedback_action": draft.feedback_action,
                "feedback_level": draft.feedback_level,
                "discarded_at": draft.discarded_at,
                "discard_request_id": draft.discard_request_id,
                "now": now,
            },
        )

    def mark_draft_discarded(
        self, owner_id: int, draft_id: str, request_id: str, now: datetime
    ) -> bool:
        existing = self.get_draft_by_id(owner_id, draft_id)
        if existing is None:
            return False
        if existing.discarded_at is not None:
            return True
        self._session.execute(
            text(
                """
                UPDATE taste_draft
                SET discarded_at = :now, discard_request_id = :req_id, updated_at = :now
                WHERE owner_id = :owner_id AND draft_id = :draft_id
                """
            ),
            {"owner_id": owner_id, "draft_id": draft_id, "req_id": request_id, "now": now},
        )
        return True

    def record_draft_feedback(
        self,
        owner_id: int,
        draft_id: str,
        action: str,
        perceived_level: int | None,
        now: datetime,
    ) -> None:
        self._session.execute(
            text(
                """
                UPDATE taste_draft
                SET feedback_action = :action, feedback_level = :lvl, updated_at = :now
                WHERE owner_id = :owner_id AND draft_id = :draft_id
                """
            ),
            {
                "owner_id": owner_id,
                "draft_id": draft_id,
                "action": action,
                "lvl": perceived_level,
                "now": now,
            },
        )

    def has_prior_too_high_feedback(self, owner_id: int, post_id: int, axis: str) -> bool:
        row = self._session.execute(
            text(
                """
                SELECT 1 FROM taste_draft
                WHERE owner_id = :owner_id AND post_id = :post_id
                  AND axis = :axis AND feedback_action = 'TOO_HIGH'
                LIMIT 1
                """
            ),
            {"owner_id": owner_id, "post_id": post_id, "axis": axis},
        ).first()
        return row is not None

    def list_browse_candidates(
        self,
        *,
        surface: str,
        query: str | None = None,
        excluded_user_ids: frozenset[int] = frozenset(),
        limit: int = 120,
    ) -> list[BrowsePostSeed]:
        trending_ids: set[int] = set()
        latest_run = self._session.execute(
            text("SELECT id FROM trending_runs ORDER BY published_at DESC, id DESC LIMIT 1")
        ).scalar()
        if latest_run is not None:
            t_rows = self._session.execute(
                text("SELECT post_id FROM trending_post_snapshots WHERE run_id = :run_id"),
                {"run_id": int(latest_run)},
            ).all()
            trending_ids = {int(r[0]) for r in t_rows}

        norm_q: str | None = None
        if surface == "SEARCH" and query:
            scalar_q = self._session.scalar(
                text(
                    "SELECT lower(public.unaccent(btrim("
                    "regexp_replace(:query, '[[:space:]]+', ' ', 'g'))))"
                ),
                {"query": unicodedata.normalize("NFC", query)},
            )
            norm_q = str(scalar_q) if scalar_q else ""

        params: dict[str, Any] = {
            "lim": limit,
            "excluded": list(excluded_user_ids),
            "only_nearby": surface == "NEARBY",
            "norm_q": norm_q,
        }
        rows = (
            self._session.execute(
                text(
                    """
                    SELECT sd.post_id, sd.author_id, sd.dish_id, sd.dish_name, sd.caption,
                           sd.restaurant_id, sd.restaurant_name, rr.latitude, rr.longitude,
                           sd.created_at
                    FROM search_documents sd
                    LEFT JOIN rm_restaurants rr ON rr.id = sd.restaurant_id
                    WHERE NOT sd.is_hidden
                      AND (
                        cardinality(CAST(:excluded AS bigint[])) = 0
                        OR sd.author_id <> ALL(CAST(:excluded AS bigint[]))
                      )
                      AND (
                        NOT :only_nearby
                        OR (
                          sd.restaurant_id IS NOT NULL
                          AND rr.latitude IS NOT NULL
                          AND rr.longitude IS NOT NULL
                        )
                      )
                      AND (
                        CAST(:norm_q AS text) IS NULL
                        OR position(CAST(:norm_q AS text) IN sd.dish_name_normalized) > 0
                        OR position(CAST(:norm_q AS text) IN sd.caption_normalized) > 0
                        OR position(
                            CAST(:norm_q AS text) IN coalesce(rr.name_normalized, '')
                        ) > 0
                      )
                    ORDER BY sd.created_at DESC, sd.post_id DESC
                    LIMIT :lim
                    """
                ),
                params,
            )
            .mappings()
            .all()
        )
        return [
            BrowsePostSeed(
                post_id=int(r["post_id"]),
                author_id=int(r["author_id"]),
                dish_id=int(r["dish_id"]),
                dish_name=str(r["dish_name"]),
                caption=r["caption"],
                restaurant_id=int(r["restaurant_id"]) if r["restaurant_id"] is not None else None,
                restaurant_name=r["restaurant_name"],
                latitude=float(r["latitude"]) if r["latitude"] is not None else None,
                longitude=float(r["longitude"]) if r["longitude"] is not None else None,
                created_at=r["created_at"],
                is_trending=int(r["post_id"]) in trending_ids,
            )
            for r in rows
        ]

    def list_viewer_known_dishes(self, owner_id: int) -> frozenset[int]:
        rows = self._session.execute(
            text(
                """
                SELECT DISTINCT sd.dish_id
                FROM rm_engagement_events e
                JOIN search_documents sd ON sd.post_id = e.post_id
                WHERE e.actor_id = :owner_id
                """
            ),
            {"owner_id": owner_id},
        ).all()
        return frozenset(int(r[0]) for r in rows)


class InMemoryTasteStore:
    """Fast deterministic in-memory `TasteStore` for unit & contract tests (no Postgres needed)."""

    def __init__(self) -> None:
        self.commit_count: int = 0
        self.profiles: dict[int, TasteProfileRecord] = {}
        self.deactivated: set[int] = set()
        self.hides: dict[int, set[int]] = {}
        self.exposures: dict[str, TasteExposureRecord] = {}
        self.events: dict[tuple[int, str], TasteEventRecord] = {}
        self.evidence: dict[tuple[str, int, str, int, str, str], TasteEvidenceRecord] = {}
        self.snapshots: dict[str, dict[int, list[TasteSnapshotEntry]]] = {}
        self.policies: dict[str, TastePolicyRecord] = {}
        self.biases: dict[tuple[int, str], tuple[float, bool]] = {}
        self.affinities: dict[tuple[int, int], float] = {}
        self.drafts: dict[tuple[int, str], TasteDraftRecord] = {}
        self.candidates: list[BrowsePostSeed] = []
        self.known_dishes: dict[int, set[int]] = {}

    def get_profile(self, owner_id: int) -> TasteProfileRecord:
        return self.profiles.get(
            owner_id, TasteProfileRecord(owner_id=owner_id, revision=0, preferences=())
        )

    def save_profile(
        self,
        owner_id: int,
        *,
        new_revision: int,
        preferences: Sequence[TastePreferenceSpec],
        request_id: str,
        payload_hash: str,
        now: datetime,
    ) -> TasteProfileRecord:
        _ = now
        rec = TasteProfileRecord(
            owner_id=owner_id,
            revision=new_revision,
            preferences=tuple(preferences),
            last_request_id=request_id,
            last_payload_hash=payload_hash,
        )
        self.profiles[owner_id] = rec
        return rec

    def delete_user_data(self, user_id: int, now: datetime) -> None:
        _ = now
        self.deactivated.add(user_id)
        self.profiles.pop(user_id, None)
        self.hides.pop(user_id, None)
        self.exposures = {k: v for k, v in self.exposures.items() if v.owner_id != user_id}
        self.events = {k: v for k, v in self.events.items() if k[0] != user_id}
        self.drafts = {k: v for k, v in self.drafts.items() if k[0] != user_id}
        self.biases = {k: v for k, v in self.biases.items() if k[0] != user_id}
        self.affinities = {k: v for k, v in self.affinities.items() if k[0] != user_id}

    def list_deactivated_users(self) -> frozenset[int]:
        return frozenset(self.deactivated)

    def list_hidden_posts(self, owner_id: int) -> frozenset[int]:
        return frozenset(self.hides.get(owner_id, set()))

    def hide_post(self, owner_id: int, post_id: int, now: datetime) -> None:
        _ = now
        self.hides.setdefault(owner_id, set()).add(post_id)

    def unhide_post(self, owner_id: int, post_id: int) -> None:
        self.hides.get(owner_id, set()).discard(post_id)

    def save_exposure(self, record: TasteExposureRecord) -> None:
        self.exposures.setdefault(record.token_hash, record)

    def get_exposure(self, token_hash: str) -> TasteExposureRecord | None:
        return self.exposures.get(token_hash)

    def get_event(self, owner_id: int, event_id: str) -> TasteEventRecord | None:
        return self.events.get((owner_id, event_id))

    def save_events(self, events: Sequence[TasteEventRecord]) -> None:
        for ev in events:
            self.events.setdefault((ev.owner_id, ev.event_id), ev)

    def list_user_events(
        self, owner_id: int, *, post_id: int | None = None
    ) -> list[TasteEventRecord]:
        return [
            ev
            for (uid, _), ev in self.events.items()
            if uid == owner_id and (post_id is None or ev.post_id == post_id)
        ]

    def list_event_owners(self) -> list[int]:
        return sorted({uid for (uid, _) in self.events})

    def upsert_evidence(self, record: TasteEvidenceRecord, now: datetime) -> None:
        _ = now
        key = (
            record.source_id,
            record.content_revision,
            record.segment_id,
            record.dish_id,
            record.axis,
            record.model_version,
        )
        self.evidence[key] = record

    def list_accepted_evidence(self) -> list[TasteEvidenceRecord]:
        return [
            ev
            for ev in self.evidence.values()
            if ev.review_status == "ACCEPTED" and ev.present and ev.level is not None
        ]

    def delete_post_taste_data(self, post_id: int) -> None:
        self.evidence = {k: v for k, v in self.evidence.items() if v.post_id != post_id}
        for snap in self.snapshots.values():
            snap.pop(post_id, None)
        self.exposures = {k: v for k, v in self.exposures.items() if v.post_id != post_id}
        self.drafts = {k: v for k, v in self.drafts.items() if v.post_id != post_id}

    def get_active_policy(self) -> TastePolicyRecord | None:
        for pol in self.policies.values():
            if pol.is_active:
                return pol
        return None

    def save_policy(self, policy: TastePolicyRecord, now: datetime) -> None:
        _ = now
        if policy.is_active:
            for key, existing in list(self.policies.items()):
                self.policies[key] = replace(existing, is_active=False)
        self.policies[policy.version] = policy

    def activate_policy(self, version: str, now: datetime) -> TastePolicyRecord | None:
        _ = now
        if version not in self.policies:
            return None
        for key, existing in list(self.policies.items()):
            self.policies[key] = replace(existing, is_active=(key == version))
        return self.policies[version]

    def save_snapshot_rows(self, rows: Sequence[TasteSnapshotEntry], now: datetime) -> None:
        _ = now
        for row in rows:
            by_post = self.snapshots.setdefault(row.snapshot_id, {})
            existing = [e for e in by_post.get(row.post_id, []) if e.axis != row.axis]
            existing.append(row)
            by_post[row.post_id] = existing

    def load_snapshot_for_posts(
        self, snapshot_id: str, post_ids: Sequence[int]
    ) -> dict[int, list[TasteSnapshotEntry]]:
        by_post = self.snapshots.get(snapshot_id, {})
        return {pid: list(by_post[pid]) for pid in post_ids if pid in by_post}

    def load_viewer_biases(self, owner_id: int) -> dict[str, tuple[float, bool]]:
        return {ax: val for (uid, ax), val in self.biases.items() if uid == owner_id}

    def save_viewer_bias(
        self,
        owner_id: int,
        axis: str,
        *,
        bias_version: str,
        bias_value: float,
        shared_count: int,
        lambda_param: float,
        calibrated: bool,
        now: datetime,
    ) -> None:
        _ = (bias_version, shared_count, lambda_param, now)
        self.biases[(owner_id, axis)] = (bias_value, calibrated)

    def load_viewer_affinities(self, owner_id: int) -> dict[int, float]:
        return {did: val for (uid, did), val in self.affinities.items() if uid == owner_id}

    def save_viewer_affinity(
        self,
        owner_id: int,
        dish_id: int,
        *,
        policy_version: str,
        score: float,
        effective_signal_sum: float,
        session_count: int,
        now: datetime,
    ) -> None:
        _ = (policy_version, effective_signal_sum, now)
        if session_count >= 2:
            self.affinities[(owner_id, dish_id)] = score

    def get_active_draft(
        self, owner_id: int, post_id: int, recipe_version: str
    ) -> TasteDraftRecord | None:
        matches = [
            d
            for (uid, _), d in self.drafts.items()
            if uid == owner_id
            and d.post_id == post_id
            and d.recipe_version == recipe_version
            and d.discarded_at is None
        ]
        if not matches:
            return None
        return matches[-1]

    def get_draft_by_id(self, owner_id: int, draft_id: str) -> TasteDraftRecord | None:
        return self.drafts.get((owner_id, draft_id))

    def get_draft_by_request(self, owner_id: int, request_id: str) -> TasteDraftRecord | None:
        for (uid, _), d in self.drafts.items():
            if uid == owner_id and d.request_id == request_id:
                return d
        return None

    def get_draft_by_discard_request(
        self, owner_id: int, request_id: str
    ) -> TasteDraftRecord | None:
        for (uid, _), d in self.drafts.items():
            if uid == owner_id and d.discard_request_id == request_id:
                return d
        return None

    def save_draft(self, draft: TasteDraftRecord, now: datetime) -> None:
        self.drafts[(draft.owner_id, draft.draft_id)] = replace(
            draft, created_at=draft.created_at or now
        )

    def mark_draft_discarded(
        self, owner_id: int, draft_id: str, request_id: str, now: datetime
    ) -> bool:
        existing = self.drafts.get((owner_id, draft_id))
        if existing is None:
            return False
        if existing.discarded_at is None:
            self.drafts[(owner_id, draft_id)] = replace(
                existing, discarded_at=now, discard_request_id=request_id
            )
        return True

    def record_draft_feedback(
        self,
        owner_id: int,
        draft_id: str,
        action: str,
        perceived_level: int | None,
        now: datetime,
    ) -> None:
        _ = now
        existing = self.drafts.get((owner_id, draft_id))
        if existing is not None:
            self.drafts[(owner_id, draft_id)] = replace(
                existing, feedback_action=action, feedback_level=perceived_level
            )

    def has_prior_too_high_feedback(self, owner_id: int, post_id: int, axis: str) -> bool:
        return any(
            d.owner_id == owner_id
            and d.post_id == post_id
            and d.axis == axis
            and d.feedback_action == "TOO_HIGH"
            for d in self.drafts.values()
        )

    def list_browse_candidates(
        self,
        *,
        surface: str,
        query: str | None = None,
        excluded_user_ids: frozenset[int] = frozenset(),
        limit: int = 120,
    ) -> list[BrowsePostSeed]:
        out: list[BrowsePostSeed] = []
        q_norm = _fold_vn(query) if query else ""
        for item in self.candidates:
            if item.author_id in excluded_user_ids or item.author_id in self.deactivated:
                continue
            if surface == "NEARBY" and (
                item.restaurant_id is None or item.latitude is None or item.longitude is None
            ):
                continue
            if surface == "SEARCH" and q_norm:
                hay = _fold_vn(
                    " ".join(
                        filter(
                            None, [item.dish_name, item.caption or "", item.restaurant_name or ""]
                        )
                    )
                )
                if q_norm not in hay:
                    continue
            out.append(item)
            if len(out) >= limit:
                break
        return out

    def commit(self) -> None:
        self.commit_count += 1

    def list_viewer_known_dishes(self, owner_id: int) -> frozenset[int]:
        return frozenset(self.known_dishes.get(owner_id, set()))


def _fold_vn(text_val: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text_val.replace("đ", "d").replace("Đ", "D"))
    stripped = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return " ".join(stripped.casefold().split())


def utc_now() -> datetime:
    return datetime.now(UTC)
