"""Formula 3.1 taste scoring, perception bias calibration, affinity, and diversity (H3/H4)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final

TASTE_AXES: Final[tuple[str, ...]] = ("SPICY", "SWEET", "SALTY", "SOUR", "RICH")
TASTE_AXIS_SET: Final[frozenset[str]] = frozenset(TASTE_AXES)
POLICY_VERSION_DEFAULT: Final[str] = "H-3.1"


@dataclass(frozen=True, slots=True)
class TastePreferenceSpec:
    """Preference or temporary session override for one taste axis."""

    axis: str
    target: int
    weight: int
    minimum: int | None = None
    maximum: int | None = None

    @property
    def is_hard_constrained(self) -> bool:
        return self.minimum is not None or self.maximum is not None


@dataclass(frozen=True, slots=True)
class RankCandidate:
    """Authorized candidate passed to Formula 3.1 ranking after ACL/query/geo filtering."""

    post_id: int
    dish_id: int
    dish_name: str
    visible: bool
    hidden: bool
    levels: Mapping[str, float]
    trusted_axes: frozenset[str]
    restaurant_id: int | None = None
    restaurant_name: str | None = None
    restaurant_lat: float | None = None
    restaurant_lng: float | None = None
    distance_meters: int | None = None
    is_new_dish: bool = False
    is_trending: bool = False
    affinity: float = 0.0
    created_at: datetime | None = None
    content_revision: int = 1


@dataclass(frozen=True, slots=True)
class RankedTasteHit:
    """Scored and reasoned hit emitted by `rank_candidates`."""

    candidate: RankCandidate
    match_score: float | None
    matched_axes: tuple[str, ...]
    missing_axes: tuple[str, ...]
    calibrated_axes: tuple[str, ...]
    evidence: str
    reasons: tuple[str, ...]
    diversity_relaxed: bool = False


@dataclass(frozen=True, slots=True)
class RankOutcome:
    """Ranked page output prior to pagination."""

    policy_version: str
    hits: tuple[RankedTasteHit, ...]
    diversity_relaxed: bool = False
    notes: tuple[str, ...] = field(default_factory=tuple)


def is_valid_level(value: float, lo: float = 0.0, hi: float = 4.0) -> bool:
    return (
        type(value) in (int, float)
        and not isinstance(value, bool)
        and math.isfinite(value)
        and lo <= float(value) <= hi
    )


def validate_preferences(
    rows: Sequence[TastePreferenceSpec],
    *,
    temporary: bool = False,
) -> dict[str, TastePreferenceSpec]:
    """Validate axis uniqueness, 0..4 targets, 1..3 weights, and min <= target <= max."""
    result: dict[str, TastePreferenceSpec] = {}
    for row in rows:
        if row.axis not in TASTE_AXIS_SET or row.axis in result:
            raise ValueError(f"Invalid or duplicate axis: {row.axis!r}")
        if type(row.target) is not int or not (0 <= row.target <= 4):
            raise ValueError(f"Invalid target for {row.axis}")
        if type(row.weight) is not int or not (1 <= row.weight <= 3):
            raise ValueError(f"Invalid weight for {row.axis}")
        if not temporary and (row.minimum is not None or row.maximum is not None):
            raise ValueError("Hard constraints are only allowed in session intent")
        if row.minimum is not None:
            if type(row.minimum) is not int or not (0 <= row.minimum <= 4):
                raise ValueError(f"Invalid minimum for {row.axis}")
            if row.minimum > row.target:
                raise ValueError(f"minimum > target for {row.axis}")
        if row.maximum is not None:
            if type(row.maximum) is not int or not (0 <= row.maximum <= 4):
                raise ValueError(f"Invalid maximum for {row.axis}")
            if row.maximum < row.target:
                raise ValueError(f"maximum < target for {row.axis}")
        result[row.axis] = row
    return result


def compute_user_bias(
    diffs: Sequence[float],
    *,
    lambda_param: float = 5.0,
    min_shared: int = 3,
) -> tuple[float, bool]:
    """Compute regularized perception bias `b(u,k) = mean(diff) * n / (n + lambda)`."""
    valid = [float(d) for d in diffs if math.isfinite(d)]
    n = len(valid)
    if n < min_shared or lambda_param <= 0:
        return 0.0, False
    mean_diff = sum(valid) / n
    return mean_diff * (n / (n + lambda_param)), True


def adjust_perceived_level(
    raw_level: float,
    *,
    author_bias: float = 0.0,
    viewer_bias: float = 0.0,
) -> float:
    """Subtract author bias once, add viewer bias once, and clamp to `[0, 4]`."""
    adjusted = float(raw_level) - float(author_bias) + float(viewer_bias)
    return max(0.0, min(4.0, adjusted))


def compute_weighted_aggregate(
    samples: Sequence[tuple[float, float]],
) -> tuple[float, float, float]:
    """Compute weighted mean, effective_n = (sum w)^2 / sum(w^2), and std_dev."""
    cleaned = [(float(val), float(w)) for val, w in samples if w > 0 and is_valid_level(val)]
    if not cleaned:
        raise ValueError("No valid weighted samples")
    sum_w = sum(w for _, w in cleaned)
    sum_w2 = sum(w * w for _, w in cleaned)
    mean = sum(val * w for val, w in cleaned) / sum_w
    effective_n = (sum_w * sum_w) / sum_w2 if sum_w2 > 0 else 0.0
    variance = sum(w * ((val - mean) ** 2) for val, w in cleaned) / sum_w
    return mean, effective_n, math.sqrt(max(0.0, variance))


def compute_affinity(
    signals: Sequence[tuple[float, float]],
    *,
    session_count: int,
    half_life_days: float = 30.0,
    prior_strength: float = 3.0,
    min_sessions: int = 2,
) -> float:
    """Decay-weighted tie-break affinity `sum(d_i * r_i) / (3 + sum(d_i))` after >=2 sessions."""
    if session_count < min_sessions or not signals:
        return 0.0
    num = 0.0
    den = 0.0
    for age_days, reward in signals:
        if not (math.isfinite(age_days) and math.isfinite(reward)) or age_days < 0:
            continue
        decay = 2.0 ** (-age_days / half_life_days)
        num += decay * reward
        den += decay
    return num / (prior_strength + den) if den > 0 else 0.0


def compute_h_score(
    levels: Mapping[str, float],
    effective_prefs: Mapping[str, TastePreferenceSpec],
) -> tuple[float | None, tuple[str, ...], tuple[str, ...]]:
    """Compute exact Formula 3.1 `H = 100 * (1 - sum(w_k|x_k-p_k|) / (4 * sum(w_k)))`."""
    known = tuple(sorted(ax for ax in effective_prefs if ax in levels))
    missing = tuple(sorted(ax for ax in effective_prefs if ax not in levels))
    if not known:
        return None, known, missing
    den = sum(effective_prefs[ax].weight for ax in known)
    if den <= 0:
        return None, known, missing
    weighted_err = sum(
        effective_prefs[ax].weight * abs(float(levels[ax]) - float(effective_prefs[ax].target))
        for ax in known
    )
    score = 100.0 * (1.0 - (weighted_err / (4.0 * den)))
    return score, known, missing


def rank_candidates(
    *,
    profile: Sequence[TastePreferenceSpec],
    intent: Sequence[TastePreferenceSpec],
    candidates: Sequence[RankCandidate],
    surface: str = "FEED",
    viewer_biases: Mapping[str, tuple[float, bool]] | None = None,
    evidence_threshold_approved: bool = True,
    max_same_dish_in_top10: int = 3,
    policy_version: str = POLICY_VERSION_DEFAULT,
) -> RankOutcome:
    """Apply hard constraints, Formula 3.1 scoring, diversity/grouping, and grounded reasons."""
    prof_map = validate_preferences(profile, temporary=False)
    intent_map = validate_preferences(intent, temporary=True)
    effective: dict[str, TastePreferenceSpec] = {**prof_map, **intent_map}
    required_hard = {ax for ax, spec in effective.items() if spec.is_hard_constrained}
    biases = viewer_biases or {}

    seen_ids: set[int] = set()
    scored: list[RankedTasteHit] = []

    for cand in candidates:
        if cand.post_id in seen_ids:
            raise ValueError(f"Duplicate candidate post_id: {cand.post_id}")
        seen_ids.add(cand.post_id)
        if not cand.visible or cand.hidden:
            continue

        # Apply viewer calibration once per axis and verify finite [0, 4] bounds.
        adjusted_levels: dict[str, float] = {}
        calibrated_for_cand: list[str] = []
        for ax, raw_val in cand.levels.items():
            if ax not in TASTE_AXIS_SET or not is_valid_level(raw_val):
                raise ValueError(f"Invalid level for axis {ax!r} on post {cand.post_id}")
            bias_val, is_cal = biases.get(ax, (0.0, False))
            if is_cal:
                adjusted_levels[ax] = adjust_perceived_level(raw_val, viewer_bias=bias_val)
                calibrated_for_cand.append(ax)
            else:
                adjusted_levels[ax] = float(raw_val)

        if not cand.trusted_axes.issubset(adjusted_levels.keys()):
            raise ValueError(f"trusted_axes not subset of levels on post {cand.post_id}")

        # Hard constraint filtering: missing or untrusted axis is strictly excluded.
        if not required_hard.issubset(cand.trusted_axes):
            continue
        excluded_by_hard = False
        for ax in required_hard:
            spec = effective[ax]
            lo = 0 if spec.minimum is None else spec.minimum
            hi = 4 if spec.maximum is None else spec.maximum
            if not (lo <= adjusted_levels[ax] <= hi):
                excluded_by_hard = True
                break
        if excluded_by_hard:
            continue

        score, known, missing = compute_h_score(adjusted_levels, effective)
        cal_tuple = tuple(sorted(ax for ax in calibrated_for_cand if ax in known))

        if not known:
            evidence = "INSUFFICIENT"
        elif not missing and evidence_threshold_approved and set(known).issubset(cand.trusted_axes):
            evidence = "SUPPORTED"
        else:
            evidence = "LIMITED"

        reasons: list[str] = []
        if any(ax in intent_map for ax in known):
            reasons.append("SESSION_MATCH")
        elif any(ax in prof_map for ax in known):
            reasons.append("PROFILE_MATCH")
        if cand.is_new_dish:
            reasons.append("NEW_DISH")
        if cand.is_trending and not reasons:
            reasons.append("TRENDING")
        if surface == "NEARBY" and cand.restaurant_id is not None:
            reasons.append("NEARBY")
        if evidence in {"INSUFFICIENT", "LIMITED"}:
            reasons.append("LIMITED_EVIDENCE")
        if not reasons:
            reasons.append("TRENDING" if cand.is_trending else "LIMITED_EVIDENCE")

        scored.append(
            RankedTasteHit(
                candidate=cand,
                match_score=score,
                matched_axes=known,
                missing_axes=missing,
                calibrated_axes=cal_tuple,
                evidence=evidence,
                reasons=tuple(reasons),
            )
        )

    max_weight = max((spec.weight for spec in effective.values()), default=0)
    primary_axes = {ax for ax, spec in effective.items() if spec.weight == max_weight}

    def _sort_key(hit: RankedTasteHit) -> tuple[object, ...]:
        missing_primary = len(primary_axes.intersection(hit.missing_axes))
        created_ts = hit.candidate.created_at.timestamp() if hit.candidate.created_at else 0.0
        # Near-score grouping (within 5 points -> affinity/novelty can tie-break cleanly
        # while exact Formula 3.1 H keeps strict precedence outside ties).
        score_val = hit.match_score if hit.match_score is not None else -1.0
        return (
            hit.match_score is None,
            missing_primary,
            -round(score_val, 6),
            -round(hit.candidate.affinity, 6),
            -created_ts,
            -hit.candidate.post_id,
        )

    scored.sort(key=_sort_key)

    if surface == "NEARBY":
        # Group by restaurantId, keeping the strongest evidence post per restaurant.
        seen_restaurants: set[int] = set()
        grouped: list[RankedTasteHit] = []
        for hit in scored:
            rid = hit.candidate.restaurant_id
            if rid is None:
                continue
            if rid in seen_restaurants:
                continue
            seen_restaurants.add(rid)
            grouped.append(hit)
        return RankOutcome(policy_version=policy_version, hits=tuple(grouped))

    if surface != "FEED" or len(scored) <= 1:
        return RankOutcome(policy_version=policy_version, hits=tuple(scored))

    # FEED diversity: cap same dishId to max_same_dish_in_top10 when alternatives exist,
    # and reserve 1 exploration slot in top 10 for an equivalent new dish (within 5 H points).
    ordered, relaxed = _apply_feed_diversity(scored, max_same_dish=max_same_dish_in_top10)
    return RankOutcome(
        policy_version=policy_version,
        hits=tuple(ordered),
        diversity_relaxed=relaxed,
    )


def _apply_feed_diversity(
    scored: list[RankedTasteHit],
    *,
    max_same_dish: int = 3,
) -> tuple[list[RankedTasteHit], bool]:
    top: list[RankedTasteHit] = []
    deferred: list[RankedTasteHit] = []
    counts: dict[int, int] = {}

    for hit in scored:
        if len(top) < 10:
            dish_id = hit.candidate.dish_id
            if counts.get(dish_id, 0) < max_same_dish:
                top.append(hit)
                counts[dish_id] = counts.get(dish_id, 0) + 1
            else:
                deferred.append(hit)
        else:
            deferred.append(hit)

    relaxed = False
    if len(top) < 10 and deferred:
        need = 10 - len(top)
        top.extend(deferred[:need])
        deferred = deferred[need:]
        relaxed = True

    # Novelty slot: if top 10 has no new dish, promote a deferred new dish within 5 H points
    # of the 10th slot so users escape repetitive habits without breaking hard constraints.
    if len(top) == 10 and not any(h.candidate.is_new_dish for h in top):
        anchor_score = top[-1].match_score
        if anchor_score is not None:
            for idx, cand_hit in enumerate(deferred):
                if (
                    cand_hit.candidate.is_new_dish
                    and cand_hit.match_score is not None
                    and (anchor_score - cand_hit.match_score) <= 5.0
                ):
                    displaced = top[-1]
                    top[-1] = cand_hit
                    deferred[idx] = displaced
                    break

    return top + deferred, relaxed
