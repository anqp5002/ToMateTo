"""Content-owned scored post DTO (trending snapshot SQL moved to Discovery)."""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class ScoredPost:
    post_id: int
    score: Decimal
