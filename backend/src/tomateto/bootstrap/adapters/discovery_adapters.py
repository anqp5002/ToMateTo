"""Sprint A bridge to Content's seed catalog, kept outside the Discovery service."""

from sqlalchemy import text
from sqlalchemy.orm import Session

from tomateto.services.discovery.dataaccess.trending_repository import CatalogDish


class SqlSeedCatalog:
    def __init__(self, session: Session) -> None:
        self._session = session

    def list_seed_dishes(
        self, limit: int, *, run_id: int | None, excluded_user_ids: frozenset[int]
    ) -> list[CatalogDish]:
        # rm_dishes has no is_seed flag. Exclude overlap before LIMIT, even for
        # a trending dish ranked below the current page of visible results.
        rows = self._session.execute(
            text("""
                SELECT d.id, d.name FROM dishes d
                WHERE d.is_seed AND NOT EXISTS (
                    SELECT 1 FROM trending_dish_snapshots s
                    JOIN rm_dishes rd ON rd.id = s.dish_id
                    JOIN trending_post_snapshots ps ON ps.run_id = s.run_id
                    JOIN search_documents sd ON sd.post_id = ps.post_id
                    WHERE s.run_id = :run_id AND s.dish_id = d.id AND sd.dish_id = d.id
                      AND NOT sd.is_hidden
                      AND sd.author_id <> ALL(CAST(:excluded AS bigint[]))
                )
                ORDER BY d.id LIMIT :limit
            """),
            {"limit": limit, "run_id": run_id, "excluded": sorted(excluded_user_ids)},
        )
        return [CatalogDish(row.id, row.name) for row in rows]
