"""Test doubles for service_kit: `InMemoryBus`, `FakeInternalClient`, and test signing helpers."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from tomateto.service_kit.errors import map_http_error
from tomateto.service_kit.events import Event, EventBus, Handler
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.internal_client import InternalClient, _resolve_request_id
from tomateto.service_kit.principal import TEST_KEY, sign_for_test

_TEMPLATE_SEGMENT = re.compile(r"^\{[^/]+\}$")
_PLACEHOLDER_SEGMENTS = frozenset({"id", "userId", "postId"})


def _default_contracts_dir() -> Path:
    env_dir = os.environ.get("TOMATETO_CONTRACTS_DIR")
    if env_dir:
        return Path(env_dir)
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "contracts"
        if candidate.is_dir():
            return candidate
    return Path(__file__).resolve().parents[4] / "contracts"


class InMemoryBus(EventBus):
    """In-memory event bus for isolated consumer unit and integration tests."""

    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = {}

    def subscribe(self, types: set[str], handler: Handler) -> None:
        for event_type in types:
            self._handlers.setdefault(event_type, []).append(handler)

    def deliver(self, session: Session, event: Event) -> None:
        """Synchronously invoke subscribed handlers for `event.type`."""
        for handler in self._handlers.get(event.type, ()):
            handler(session, event)

    @staticmethod
    def load_sample(type: str, *, contracts_dir: Path | None = None) -> Event:
        """Load `contracts/events/<Type>.v1.json` into an `Event` instance."""
        root = contracts_dir if contracts_dir is not None else _default_contracts_dir()
        sample_path = root / "events" / f"{type}.v1.json"
        payload = json.loads(sample_path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"Sample event file must contain a JSON object: {sample_path}")
        return Event.from_dict(payload)


@dataclass(frozen=True)
class RecordedInternalCall:
    """Recorded invocation made against `FakeInternalClient`."""

    method: str
    path: str
    body: dict[str, Any] | None
    request_id: str
    user_id: int | None


@dataclass(frozen=True)
class _StubbedResponse:
    payload: dict[str, Any] | Exception
    status_code: int = 200


class FakeInternalClient(InternalClient):
    """Test double reading `contracts/internal/<method>_<path>.json` or `set_response()`."""

    def __init__(
        self,
        base_url: str = "http://fake.internal",
        *,
        timeout_s: float = 0.3,
        contracts_dir: Path | None = None,
    ) -> None:
        super().__init__(base_url, timeout_s=timeout_s, signing_key=TEST_KEY)
        self._contracts_dir = contracts_dir
        self._responses: dict[tuple[str, str], _StubbedResponse] = {}
        self.calls: list[RecordedInternalCall] = []

    def set_response(
        self,
        method: str,
        path: str,
        response: dict[str, Any] | Exception,
        *,
        status_code: int = 200,
    ) -> None:
        """Override response payload (or exception) for a given method and path."""
        key = (method.upper(), path)
        self._responses[key] = _StubbedResponse(payload=response, status_code=status_code)

    def get(self, path: str, *, ctx: RequestContext) -> dict[str, Any]:
        return self._dispatch("GET", path, body=None, ctx=ctx)

    def post(self, path: str, body: dict[str, Any], *, ctx: RequestContext) -> dict[str, Any]:
        return self._dispatch("POST", path, body=body, ctx=ctx)

    def _dispatch(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None,
        ctx: RequestContext,
    ) -> dict[str, Any]:
        upper_method = method.upper()
        self.calls.append(
            RecordedInternalCall(
                method=upper_method,
                path=path,
                body=dict(body) if body is not None else None,
                request_id=_resolve_request_id(ctx),
                user_id=ctx.principal.user_id if ctx.principal is not None else None,
            )
        )

        override = self._match_override(upper_method, path)
        if override is not None:
            if isinstance(override.payload, Exception):
                raise override.payload
            if override.status_code >= 400:
                raise map_http_error(override.status_code, override.payload)
            return dict(override.payload)

        return self._load_contract_sample(upper_method, path)

    def _match_override(self, method: str, path: str) -> _StubbedResponse | None:
        if (method, path) in self._responses:
            return self._responses[(method, path)]
        path_no_query = path.split("?", 1)[0]
        if (method, path_no_query) in self._responses:
            return self._responses[(method, path_no_query)]
        target_segments = path_no_query.strip("/").split("/")
        for (registered_method, registered_path), stubbed in self._responses.items():
            if registered_method != method:
                continue
            pattern_segments = registered_path.split("?", 1)[0].strip("/").split("/")
            if _segments_match(pattern_segments, target_segments):
                return stubbed
        return None

    def _load_contract_sample(self, method: str, path: str) -> dict[str, Any]:
        root = self._contracts_dir if self._contracts_dir is not None else _default_contracts_dir()
        internal_dir = root / "internal"
        clean_path = path.split("?", 1)[0].strip("/")
        target_segments = [part for part in clean_path.split("/") if part]
        prefix = f"{method.lower()}_"

        exact_name = f"{prefix}{'_'.join(target_segments)}.json"
        exact_path = internal_dir / exact_name
        if exact_path.is_file():
            return _read_json_dict(exact_path)

        if internal_dir.is_dir():
            for candidate in sorted(internal_dir.glob(f"{prefix}*.json")):
                stem_rest = candidate.stem[len(prefix) :]
                candidate_segments = [part for part in stem_rest.split("_") if part]
                if _segments_match(candidate_segments, target_segments):
                    return _read_json_dict(candidate)

        raise FileNotFoundError(f"No contract sample found for {method} {path} in {internal_dir}")


def _segments_match(pattern: list[str], target: list[str]) -> bool:
    if len(pattern) != len(target):
        return False
    return all(
        pat == tgt or _TEMPLATE_SEGMENT.match(pat) is not None or pat in _PLACEHOLDER_SEGMENTS
        for pat, tgt in zip(pattern, target, strict=True)
    )


def _read_json_dict(path: Path) -> dict[str, Any]:
    parsed = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError(f"Contract sample must be a JSON object: {path}")
    return parsed


__all__ = [
    "FakeInternalClient",
    "InMemoryBus",
    "RecordedInternalCall",
    "TEST_KEY",
    "sign_for_test",
]
