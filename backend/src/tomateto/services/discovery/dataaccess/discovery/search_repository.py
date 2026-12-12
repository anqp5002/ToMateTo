"""Read-only discovery queries. All caller input is bound as SQL parameters."""

import hashlib
import math
from dataclasses import dataclass
from typing import Literal
from unicodedata import normalize

from sqlalchemy import text
from sqlalchemy.orm import Session

from tomateto.service_kit.domain_errors import FieldError, ValidationError
from tomateto.service_kit.legacy_pagination import PageRequest
from tomateto.services.discovery.dataaccess.discovery.page import RepositoryPage
from tomateto.services.discovery.dataaccess.discovery.ranked_cursor import (
    RankedCursorCodec,
    SearchCursor,
)

SearchKind = Literal["DISH", "RESTAURANT", "POST"]
_CATALOG_DISHES = """
    SELECT 'DISH',1,id,name,name_normalized,'' FROM dishes
"""
_CATALOG_RESTAURANTS = """
    SELECT 'RESTAURANT',2,id,name,name_normalized,'' FROM restaurants
"""
_CANDIDATE_POSTS = """
    SELECT 'POST',3,p.id,d.name,d.name_normalized,
           lower(public.unaccent(btrim(regexp_replace(
               normalize(coalesce(p.caption,''), NFC),'[[:space:]]+',' ','g'))))
    FROM posts p JOIN dishes d ON d.id=p.dish_id
    WHERE NOT p.is_hidden
      AND p.user_id <> ALL(CAST(:blocked_user_ids AS bigint[]))
"""
_PROJECTED_POSTS = """
    SELECT 'POST',3,p.post_id,p.dish_name,
           lower(public.unaccent(btrim(regexp_replace(
               normalize(p.dish_name, NFC),'[[:space:]]+',' ','g')))),
           lower(public.unaccent(btrim(regexp_replace(
               normalize(coalesce(p.caption,''), NFC),'[[:space:]]+',' ','g'))))
    FROM public.search_documents p
    LEFT JOIN public.search_profiles a ON a.user_id=p.author_id
    WHERE NOT p.is_hidden AND NOT p.is_deleted
      AND NOT coalesce(a.is_deactivated,false)
      AND p.author_id <> ALL(CAST(:blocked_user_ids AS bigint[]))
"""
NEARBY_CANDIDATES_SQL = """
    SELECT id,name,latitude,longitude FROM restaurants
    WHERE latitude BETWEEN :min_lat AND :max_lat
      AND longitude IS NOT NULL
      AND (:all_longitudes OR
           (:min_lon<=:max_lon AND longitude BETWEEN :min_lon AND :max_lon) OR
           (:min_lon>:max_lon AND (longitude>=:min_lon OR longitude<=:max_lon)))
    ORDER BY id
"""


def nearby_parameters(
    latitude: float, longitude: float, radius_meters: int
) -> dict[str, float | bool]:
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180) or radius_meters <= 0:
        message = "Vị trí chưa hợp lệ. Vui lòng thử lại."
        raise ValidationError(
            message=message, field_errors=(FieldError("location", "LOCATION_INVALID", message),)
        )
    angular_radius = radius_meters / 6_371_000
    latitude_delta = math.degrees(angular_radius)
    min_lat = max(-90.0, latitude - latitude_delta)
    max_lat = min(90.0, latitude + latitude_delta)
    all_longitudes = min_lat <= -90 or max_lat >= 90
    longitude_delta = (
        180.0
        if all_longitudes
        else math.degrees(
            math.asin(min(1.0, math.sin(angular_radius) / math.cos(math.radians(latitude))))
        )
    )
    return {
        "min_lat": min_lat,
        "max_lat": max_lat,
        "min_lon": (longitude - longitude_delta + 180) % 360 - 180,
        "max_lon": (longitude + longitude_delta + 180) % 360 - 180,
        "all_longitudes": all_longitudes,
    }


@dataclass(frozen=True)
class SearchHit:
    kind: str
    item_id: int
    title: str
    relevance: int
    type_rank: int


@dataclass(frozen=True)
class NearbyCandidate:
    restaurant_id: int
    name: str
    latitude: float
    longitude: float


class SearchRepository:
    def __init__(self, session: Session, *, use_post_projection: bool = False) -> None:
        self._session = session
        self._codec = RankedCursorCodec()
        self._post_candidates = _PROJECTED_POSTS if use_post_projection else _CANDIDATE_POSTS

    def search(
        self,
        query: str,
        page: PageRequest,
        viewer_id: int | None = None,
        *,
        type_filter: SearchKind | None = None,
        excluded_user_ids: frozenset[int],
    ) -> RepositoryPage[SearchHit]:
        normalized = self._session.scalar(
            text(
                "SELECT lower(public.unaccent(btrim("
                "regexp_replace(:query, '[[:space:]]+', ' ', 'g'))))"
            ),
            {"query": normalize("NFC", query)},
        )
        normalized_query = str(normalized)
        filter_key = type_filter or "ALL"
        query_hash = hashlib.sha256(normalized_query.encode()).hexdigest()
        scope = f"search:{filter_key}:{viewer_id}:{query_hash}"
        key: SearchCursor | None = None
        if page.after is not None:
            decoded = self._codec.decode(page.after, "SEARCH", scope=scope)
            if not isinstance(decoded, SearchCursor):
                raise ValidationError("Con trỏ không hợp lệ.")
            key = decoded
        sources = {
            "DISH": _CATALOG_DISHES,
            "RESTAURANT": _CATALOG_RESTAURANTS,
            "POST": self._post_candidates,
        }
        candidates = sources[type_filter] if type_filter else " UNION ALL ".join(sources.values())
        statement = text(f"""
            WITH candidates(kind,type_rank,id,title,field1,field2) AS (
                {candidates}
            ), ranked AS (
                SELECT *, greatest(
                    CASE WHEN field1=:query THEN 3
                         WHEN starts_with(field1,:query) THEN 2
                         WHEN position(:query IN field1)>0 THEN 1 ELSE 0 END,
                    CASE WHEN field2=:query THEN 3
                         WHEN starts_with(field2,:query) THEN 2
                         WHEN position(:query IN field2)>0 THEN 1 ELSE 0 END
                ) AS relevance FROM candidates
            )
            SELECT kind,type_rank,id,title,relevance FROM ranked
            WHERE relevance>0 AND (CAST(:after_score AS integer) IS NULL
                OR relevance<:after_score
                OR (relevance=:after_score AND (type_rank,id)>(:after_type,:after_id)))
            ORDER BY relevance DESC,type_rank ASC,id ASC LIMIT :limit
        """)  # noqa: S608 - interpolated SQL is assembled from fixed query fragments
        rows = (
            self._session.execute(
                statement,
                {
                    "query": normalized_query,
                    "blocked_user_ids": list(excluded_user_ids),
                    "after_score": key.relevance if key else None,
                    "after_type": key.type_rank if key else None,
                    "after_id": key.item_id if key else None,
                    "limit": page.first + 1,
                },
            )
            .mappings()
            .all()
        )
        items = [
            SearchHit(
                str(r["kind"]),
                int(r["id"]),
                str(r["title"]),
                int(r["relevance"]),
                int(r["type_rank"]),
            )
            for r in rows
        ]
        return RepositoryPage.from_rows(
            items,
            page,
            lambda item: self._codec.encode_search(
                item.relevance, item.type_rank, item.item_id, scope=scope
            ),
        )

    def find_nearby(
        self, latitude: float, longitude: float, radius_meters: int = 5000
    ) -> list[NearbyCandidate]:
        rows = (
            self._session.execute(
                text(NEARBY_CANDIDATES_SQL), nearby_parameters(latitude, longitude, radius_meters)
            )
            .mappings()
            .all()
        )
        return [
            NearbyCandidate(
                int(r["id"]), str(r["name"]), float(r["latitude"]), float(r["longitude"])
            )
            for r in rows
        ]
