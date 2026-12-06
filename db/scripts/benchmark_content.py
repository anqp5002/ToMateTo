"""S11 measurements over real HTTP. Never equate SQL timing or pytest duration with API p95."""

import argparse
import json
import math
import os
from io import BytesIO
from pathlib import Path
from time import perf_counter
from typing import Any

import httpx
from PIL import Image

from db.seeds.image_fixtures import png

QUERY = """query($mode:FeedMode!,$page:PageInput){feed(mode:$mode,page:$page){
 edges{cursor node{id dishName caption author{id displayName} images{id url position}
 likeCount isLikedByViewer isSavedByViewer createdAt}}
 pageInfo{endCursor hasNextPage}}}"""


def statistics(samples: list[float]) -> dict[str, Any]:
    if not samples:
        raise ValueError("No samples")
    ordered = sorted(samples)
    return {
        **{
            f"p{percent}_ms": round(ordered[math.ceil(len(ordered) * percent / 100) - 1] * 1000, 3)
            for percent in (50, 90, 95)
        },
        "samples": len(samples),
        "raw_seconds": samples,
    }


def feed_page(
    client: httpx.Client, mode: str, first: int | None = None, after: str | None = None
) -> dict[str, Any]:
    variables: dict[str, Any] = {"mode": mode, "page": {}}
    if first is not None:
        variables["page"]["first"] = first
    if after is not None:
        variables["page"]["after"] = after
    response = client.post("/graphql", json={"query": QUERY, "variables": variables})
    response.raise_for_status()
    body = response.json()
    if body.get("errors"):
        raise AssertionError("GraphQL feed request failed; do not count it as a fast success")
    return dict(body["data"]["feed"])


def measure_feed(client: httpx.Client, *, samples: int = 20) -> dict[str, Any]:
    if samples < 20:
        raise ValueError("NFR requires at least 20 samples per query")
    default = feed_page(client, "LATEST")
    capped = feed_page(client, "LATEST", 100)
    after = None
    for _ in range(9):
        page = feed_page(client, "LATEST", 10, after)
        if not page["pageInfo"]["hasNextPage"]:
            raise AssertionError("At least 10 populated pages are required")
        after = page["pageInfo"]["endCursor"]
    timings: dict[str, list[float]] = {"latest_page_1": [], "latest_page_10": [], "trending": []}
    has_data = True
    # Warm up each query twice, then interleave samples to reduce order bias.
    for index in range(samples + 2):
        for name, mode, cursor in [
            ("latest_page_1", "LATEST", None),
            ("latest_page_10", "LATEST", after),
            ("trending", "TRENDING", None),
        ]:
            started = perf_counter()
            result = feed_page(client, mode, 10, cursor)
            elapsed = perf_counter() - started
            has_data = has_data and bool(result["edges"])
            if index >= 2:
                timings[name].append(elapsed)
    measured = {name: statistics(values) for name, values in timings.items()}
    deep_not_slower = measured["latest_page_10"]["p95_ms"] <= measured["latest_page_1"]["p95_ms"]
    return {
        "method": "nearest-rank p95; 2 warmups excluded; interleaved real HTTP",
        "queries": measured,
        "all_queries_have_data": has_data,
        "nfr01_feed_pass": has_data and all(item["p95_ms"] <= 2000 for item in measured.values()),
        "default_page_count": len(default["edges"]),
        "requested_100_count": len(capped["edges"]),
        "nfr02_page_bounds_pass": len(default["edges"]) == 10 and len(capped["edges"]) == 50,
        "deep_page_number": 10,
        "nfr02_deep_not_slower_observed": deep_not_slower,
        "scope": "Content feed only; search, JWT cost, device fps and full-system load excluded",
    }


def measure_upload(client: httpx.Client, token: str) -> dict[str, Any]:
    if not token:
        raise ValueError("Set NFR_BEARER_TOKEN without writing it into source")
    headers = {"Authorization": f"Bearer {token}"}
    large = BytesIO()
    Image.new("RGB", (4000, 3000), "green").save(large, format="PNG")
    results = []
    for label, content, expected in [
        ("valid_9_9_mib", png(1, 1, target_bytes=int(9.9 * 1024**2)), 201),
        ("too_large_10_1_mib", png(1, 1, target_bytes=int(10.1 * 1024**2)), 413),
        ("not_image", b"not-an-image", 400),
        ("resize_4000_3000", large.getvalue(), 201),
    ]:
        response = client.post(
            "/media/uploads",
            headers=headers,
            data={"purpose": "POST"},
            files={"file": ("fixture.png", content, "image/png")},
        )
        case: dict[str, Any] = {
            "case": label,
            "input_bytes": len(content),
            "http_status": response.status_code,
            "expected_status": expected,
            "passed": response.status_code == expected,
        }
        if response.status_code == 201:
            payload = response.json()
            saved = client.get(payload["url"], headers=headers)
            saved.raise_for_status()
            with Image.open(BytesIO(saved.content)) as image:
                case.update(
                    stored_width=image.width,
                    stored_height=image.height,
                    longest_side=max(image.size),
                    metadata_matches=(
                        image.width == payload["width"] and image.height == payload["height"]
                    ),
                )
                case["passed"] = (
                    case["passed"] and max(image.size) <= 1600 and case["metadata_matches"]
                )
                if label == "resize_4000_3000":
                    case["passed"] = case["passed"] and image.size == (1600, 1200)
        results.append(case)
    return {
        "cases": results,
        "nfr05_pass": all(case["passed"] for case in results),
        "scope": "Real upload and protected GET of stored image; identity supplied by caller",
    }


def main(kind: str | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    if kind is None:
        parser.add_argument("kind", choices=["feed", "upload"])
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with httpx.Client(base_url=args.base_url, timeout=30, trust_env=False) as client:
        result = (
            measure_feed(client)
            if (kind or args.kind) == "feed"
            else measure_upload(client, os.environ.get("NFR_BEARER_TOKEN", ""))
        )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Measurement written to {args.output}")


if __name__ == "__main__":
    main()
