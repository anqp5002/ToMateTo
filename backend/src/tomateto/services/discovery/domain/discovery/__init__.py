"""Discovery entities and references shared with the social group."""

from tomateto.domain.social import _reference_tables as _social_references
from tomateto.services.discovery.domain.discovery import _reference_tables as _reference_tables
from tomateto.services.discovery.domain.discovery.trending import (
    TrendingDishSnapshot as TrendingDishSnapshot,
)
from tomateto.services.discovery.domain.discovery.trending import (
    TrendingPostSnapshot as TrendingPostSnapshot,
)
from tomateto.services.discovery.domain.discovery.trending import TrendingRun as TrendingRun
from tomateto.services.discovery.domain.discovery.trending import (
    TrendingTagSnapshot as TrendingTagSnapshot,
)

__all__ = [
    "TrendingDishSnapshot",
    "TrendingPostSnapshot",
    "TrendingRun",
    "TrendingTagSnapshot",
    "_reference_tables",
    "_social_references",
]
