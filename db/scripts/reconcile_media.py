"""Read-only reconciliation for provider-success/DB-failure gaps; never delete storage files."""

import argparse
import json
import time
from pathlib import Path

from sqlalchemy import Engine, select
from tomateto.dataaccess.schema import media_assets

from db.connection import make_engine


def inventory(engine: Engine, root: Path, *, min_age_seconds: int = 3600) -> list[str]:
    if min_age_seconds < 0:
        raise ValueError("Age must be nonnegative")
    storage = root.resolve()
    with engine.connect() as connection:
        known = set(connection.scalars(select(media_assets.c.storage_key)))
    cutoff = time.time() - min_age_seconds
    return sorted(
        str(file.relative_to(storage).as_posix())
        for file in storage.rglob("*")
        if file.is_file()
        and file.resolve().is_relative_to(storage)
        and file.stat().st_mtime <= cutoff
        and file.relative_to(storage).as_posix() not in known
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--media-root", type=Path, required=True)
    parser.add_argument("--min-age-seconds", type=int, default=3600)
    args = parser.parse_args()
    engine = make_engine()
    try:
        print(
            json.dumps(
                {
                    "mode": "read-only",
                    "unregistered_candidates": inventory(
                        engine, args.media_root, min_age_seconds=args.min_age_seconds
                    ),
                },
                indent=2,
            )
        )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
