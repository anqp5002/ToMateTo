"""HTTP internal client adapters for Content's cross-service Protocols."""

from __future__ import annotations

import base64
import json
from collections.abc import Collection
from decimal import Decimal
from urllib.parse import urlencode

from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.internal_client import InternalClient
from tomateto.services.content.contracts import TrendingItem, TrendingLookup, TrendingPage


class InternalTrendingLookup(TrendingLookup):
    """`TrendingLookup` backed by Discovery's `GET /internal/trending/posts`."""

    def __init__(self, client: InternalClient, *, ctx: RequestContext) -> None:
        self._client = client
        self._ctx = ctx

    def fetch_posts(
        self,
        *,
        run_id: int | None,
        after_score: Decimal | None,
        after_post_id: int | None,
        first: int,
        excluded_user_ids: Collection[int] = (),
    ) -> TrendingPage:
        _ = excluded_user_ids
        after_cursor = ""
        if after_score is not None and after_post_id is not None:
            raw = json.dumps(
                {"score": str(after_score), "postId": after_post_id},
                separators=(",", ":"),
            ).encode("utf-8")
            after_cursor = base64.urlsafe_b64encode(raw).decode("ascii")
        query = urlencode(
            {
                "runId": "" if run_id is None else str(run_id),
                "after": after_cursor,
                "first": str(first),
            }
        )
        payload = self._client.get(f"/internal/trending/posts?{query}", ctx=self._ctx)
        raw_run = payload.get("runId")
        resolved_run_id = int(raw_run) if raw_run is not None else None
        raw_items = payload.get("items") or []
        items = [
            TrendingItem(post_id=int(item["postId"]), score=Decimal(str(item["score"])))
            for item in raw_items
        ]
        return TrendingPage(
            run_id=resolved_run_id,
            items=items,
            has_next_page=bool(payload.get("hasNextPage", False)),
        )
