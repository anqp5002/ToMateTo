"""M2: J1 taste evidence ingestion pipeline connecting Content post sources to V3.3 analyzer."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC

from tomateto.service_kit.clock import Clock
from tomateto.services.discovery.business.taste_analyzer import (
    SCHEMA_VERSION,
    TasteAnalyzerService,
    scrub_pii,
    segment_taste_text,
)
from tomateto.services.discovery.business.taste_detail import TastePostSource
from tomateto.services.discovery.business.taste_ranking import TASTE_AXES
from tomateto.services.discovery.dataaccess.taste_repository import (
    TasteEvidenceRecord,
    TasteStore,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class TasteIngestionReport:
    """Summary metrics for a single J1 V3.3 ingestion pass."""

    posts_seen: int
    segments_analyzed: int
    segments_quarantined: int
    evidence_accepted: int
    evidence_pending_review: int
    skipped_existing: int
    model_versions: tuple[str, ...]
    errors: int


def _existing_evidence_keys(store: TasteStore) -> set[tuple[str, int, str]]:
    """Collect `(source_id, content_revision, model_version)` already persisted for idempotency."""
    keys: set[tuple[str, int, str]] = set()
    # Include both accepted and pending rows when inspectable on the store; fall back to
    # `list_accepted_evidence()` on minimal TasteStore implementations.
    raw_map = getattr(store, "evidence", None)
    if isinstance(raw_map, Mapping):
        for rec in raw_map.values():
            if isinstance(rec, TasteEvidenceRecord):
                keys.add((rec.source_id, rec.content_revision, rec.model_version))
        return keys

    for rec in store.list_accepted_evidence():
        keys.add((rec.source_id, rec.content_revision, rec.model_version))
    return keys


def _compose_post_text(source: TastePostSource) -> str:
    """Combine only PII-scrubbed caption and feeling (never address/location/author identity)."""
    parts: list[str] = []
    for raw in (source.caption, source.feeling):
        if raw and raw.strip():
            cleaned = scrub_pii(raw)
            if cleaned:
                parts.append(cleaned)
    return ". ".join(parts)


def ingest_post_sources_with_model(
    store: TasteStore,
    sources: Sequence[TastePostSource],
    analyzer: TasteAnalyzerService,
    *,
    clock: Clock,
    author_ids: Mapping[int, int] | None = None,
    known_dishes: Mapping[str, int] | None = None,
) -> TasteIngestionReport:
    """Run PII scrub -> dish segmentation -> V3.3 NLP -> `taste_evidence` upsert for J1.

    Rules enforced (PROTOCOL.md & model_integration_spec.md M2):
    - Only `caption` and `feeling` (scrubbed of PII) are analyzed; never infer taste from
      addresses, hometowns, or author identity.
    - `PENDING_REVIEW` segments (plain dish names, multi-dish ambiguity, non-taste noise)
      are quarantined and never produce `ACCEPTED` evidence.
    - `present == False` axes are skipped (never stored as level 0).
    - `levelNeedsReview == True` or `level is None` axes are stored as `PENDING_REVIEW` with
      `trusted=False` and `level=None`, keeping them out of `taste_snapshot`.
    - Repeated runs for the same `(post_id, content_revision, model_version)` are idempotent.
    """
    now = clock.now()
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)

    existing_keys = _existing_evidence_keys(store)
    expected_version = analyzer.known_model_version

    posts_seen = 0
    segments_analyzed = 0
    segments_quarantined = 0
    evidence_accepted = 0
    evidence_pending_review = 0
    skipped_existing = 0
    errors = 0
    seen_versions: list[str] = []

    for src in sources:
        posts_seen += 1
        source_id = f"post:{src.post_id}"
        if (
            expected_version is not None
            and (source_id, src.content_revision, expected_version) in existing_keys
        ):
            skipped_existing += 1
            continue

        combined_text = _compose_post_text(src)
        if not combined_text:
            continue

        segments = segment_taste_text(
            combined_text,
            primary_dish_id=src.dish_id,
            primary_dish_name=src.dish_name,
            known_dishes=known_dishes,
        )
        author_id = author_ids.get(src.post_id) if author_ids is not None else None
        post_already_stored = False
        post_model_versions: set[str] = set()

        for seg in segments:
            if seg.status != "ACCEPTED" or seg.dish_id is None:
                segments_quarantined += 1
                continue

            req_id = f"j1-{src.post_id}-r{src.content_revision}-{seg.segment_id}"
            source_rev = f"post{src.post_id}.r{src.content_revision}.{seg.segment_id}"
            try:
                resp = analyzer.analyze(
                    {
                        "schemaVersion": SCHEMA_VERSION,
                        "requestId": req_id,
                        "sourceRevision": source_rev,
                        "text": seg.text,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "taste_ingestion_segment_failed post_id=%s seg=%s err=%s",
                    src.post_id,
                    seg.segment_id,
                    type(exc).__name__,
                )
                errors += 1
                continue

            model_version = str(resp["modelVersion"])
            if model_version not in seen_versions:
                seen_versions.append(model_version)
            if expected_version is None:
                expected_version = model_version

            if (source_id, src.content_revision, model_version) in existing_keys:
                post_already_stored = True
                break

            segments_analyzed += 1
            axes_map = resp.get("axes", {})
            for axis_name in TASTE_AXES:
                row = axes_map.get(axis_name)
                if not isinstance(row, Mapping) or not bool(row.get("present")):
                    continue

                needs_review = bool(row.get("levelNeedsReview")) or row.get("level") is None
                level_val = None if needs_review else int(row["level"])
                expected_lvl = (
                    float(row["expectedLevel"]) if row.get("expectedLevel") is not None else None
                )
                presence_score = float(row.get("presenceScore") or 0.0)
                level_score = (
                    float(row["levelScore"]) if row.get("levelScore") is not None else None
                )
                sentiment_score = (
                    float(row["sentimentScore"]) if row.get("sentimentScore") is not None else None
                )
                sentiment = str(row["sentiment"]) if row.get("sentiment") is not None else None
                sent_review = bool(row.get("sentimentNeedsReview"))

                record = TasteEvidenceRecord(
                    source_id=source_id,
                    content_revision=src.content_revision,
                    segment_id=seg.segment_id,
                    post_id=src.post_id,
                    dish_id=seg.dish_id,
                    axis=axis_name,
                    model_version=model_version,
                    source_kind="MODEL",
                    author_id=author_id,
                    present=True,
                    level=level_val,
                    expected_level=expected_lvl,
                    sentiment=sentiment,
                    level_needs_review=needs_review,
                    sentiment_needs_review=sent_review,
                    presence_score=presence_score,
                    level_score=level_score,
                    sentiment_score=sentiment_score,
                    review_status="PENDING_REVIEW" if needs_review else "ACCEPTED",
                    trusted=not needs_review,
                    created_at=now,
                )
                store.upsert_evidence(record, now)
                post_model_versions.add(model_version)
                if needs_review:
                    evidence_pending_review += 1
                else:
                    evidence_accepted += 1

        for mv in post_model_versions:
            existing_keys.add((source_id, src.content_revision, mv))

        if post_already_stored:
            skipped_existing += 1

    store.commit()
    return TasteIngestionReport(
        posts_seen=posts_seen,
        segments_analyzed=segments_analyzed,
        segments_quarantined=segments_quarantined,
        evidence_accepted=evidence_accepted,
        evidence_pending_review=evidence_pending_review,
        skipped_existing=skipped_existing,
        model_versions=tuple(seen_versions),
        errors=errors,
    )
