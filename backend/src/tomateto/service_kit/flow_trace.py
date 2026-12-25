"""Optional correlation of HTTP and outbox activity without logging payloads."""

import json
import os
from datetime import UTC, datetime
from uuid import UUID


def trace_step(
    step: str,
    *,
    request_id: str | None = None,
    event_id: UUID | None = None,
    stream_id: str | None = None,
) -> None:
    if os.environ.get("TOMATETO_TRACE") != "1":
        return
    if request_id is not None:
        try:
            request_id = str(UUID(request_id))
        except ValueError:
            # Never echo arbitrary client-controlled headers.
            request_id = None
    record = {
        "step": step,
        "at": datetime.now(UTC).isoformat(),
        "request_id": request_id,
        "event_id": str(event_id) if event_id else None,
        "stream_id": stream_id,
    }
    try:
        print(json.dumps(record, separators=(",", ":")), flush=True)
    except OSError:
        # Trace output must never roll back a write or prevent an ACK.
        pass
