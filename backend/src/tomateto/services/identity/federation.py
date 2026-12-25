"""Strawberry Federation subgraph schema for the Identity service."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Protocol, cast
from uuid import UUID

import strawberry
from graphql import GraphQLError
from sqlalchemy import select
from sqlalchemy.orm import Session
from strawberry.dataloader import DataLoader
from strawberry.tools import merge_types
from strawberry.types import ExecutionContext, Info
from strawberry.types.execution import ExecutionResult
from strawberry.types.graphql import OperationType

from tomateto.service_kit.errors import ErrorMapper
from tomateto.service_kit.federation_sdl import subgraph_sdl
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.services.identity.domain.user import User
from tomateto.services.identity.graphql_parts import MUTATION as IDENTITY_MUTATION
from tomateto.services.identity.graphql_parts import QUERY as IDENTITY_QUERY

MAX_BIGINT: Final[int] = 9_223_372_036_854_775_807
_LOADER_ATTR: Final[str] = "_identity_public_user_loader"


@dataclass(frozen=True, slots=True)
class PublicUserRecord:
    """Raw identity user projection prior to `public_profile_fields` filtering."""

    user_id: int
    display_name: str
    avatar_media_id: UUID | None
    public_profile_fields: tuple[str, ...]
    is_active: bool
    username: str | None = None
    bio: str | None = None


class PublicUserBatchReader(Protocol):
    """Batch reader contract for loading `PublicUserRecord`s by user IDs."""

    def batch_get(self, user_ids: Sequence[int]) -> Mapping[int, PublicUserRecord]: ...


class SqlPublicUserBatchReader:
    """Single-query SQLAlchemy batch reader against `identity.users`."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def batch_get(self, user_ids: Sequence[int]) -> Mapping[int, PublicUserRecord]:
        """Fetch matching users in one `WHERE id IN (...)` query (no N+1)."""
        unique_ids = list(dict.fromkeys(user_ids))
        if not unique_ids:
            return {}
        stmt = select(
            User.id,
            User.display_name,
            User.avatar_media_id,
            User.public_profile_fields,
            User.is_active,
            User.username,
            User.bio,
        ).where(User.id.in_(unique_ids))
        rows = self._session.execute(stmt).all()
        result: dict[int, PublicUserRecord] = {}
        for row in rows:
            uid = int(row[0])
            result[uid] = PublicUserRecord(
                user_id=uid,
                display_name=str(row[1]),
                avatar_media_id=row[2],
                public_profile_fields=tuple(row[3] or ()),
                is_active=bool(row[4]),
                username=row[5],
                bio=row[6],
            )
        return result


def filter_public_user(
    record: PublicUserRecord,
    *,
    viewer_id: int | None,
) -> PublicUser:
    """Project a `PublicUserRecord` respecting `is_active` and `public_profile_fields`."""
    if not record.is_active:
        return PublicUser(
            id=strawberry.ID(str(record.user_id)),
            display_name=None,
            avatar_url=None,
        )
    fields = set(record.public_profile_fields)
    is_owner = viewer_id is not None and viewer_id == record.user_id
    display_name = record.display_name if (is_owner or "displayName" in fields) else None
    avatar_url = (
        f"/media/{record.avatar_media_id}"
        if record.avatar_media_id is not None and (is_owner or "avatarUrl" in fields)
        else None
    )
    return PublicUser(
        id=strawberry.ID(str(record.user_id)),
        display_name=display_name,
        avatar_url=avatar_url,
        username=record.username if is_owner or "username" in fields else None,
        bio=record.bio if is_owner or "bio" in fields else None,
        visible_fields=list(record.public_profile_fields),
    )


def _resolve_batch_reader(context: RequestContext) -> PublicUserBatchReader | None:
    scope_reader = getattr(context.scope, "public_user_reader", None)
    if scope_reader is not None:
        return cast(PublicUserBatchReader, scope_reader)
    request = getattr(context, "request", None)
    app = getattr(request, "app", None) if request is not None else None
    app_state = getattr(app, "state", None) if app is not None else None
    state_reader = getattr(app_state, "public_user_reader", None) if app_state is not None else None
    if state_reader is not None:
        return cast(PublicUserBatchReader, state_reader)
    session = getattr(context.scope, "session", None)
    if session is not None:
        return SqlPublicUserBatchReader(cast(Session, session))
    return None


def _get_public_user_loader(context: RequestContext) -> DataLoader[int, PublicUser | None]:
    existing = getattr(context, _LOADER_ATTR, None)
    if isinstance(existing, DataLoader):
        return existing

    viewer_id = context.principal.user_id if context.principal is not None else None

    async def load_users(keys: list[int]) -> list[PublicUser | None]:
        reader = _resolve_batch_reader(context)
        if reader is None:
            return [None for _ in keys]
        records = reader.batch_get(list(dict.fromkeys(keys)))
        output: list[PublicUser | None] = []
        for uid in keys:
            rec = records.get(uid)
            output.append(filter_public_user(rec, viewer_id=viewer_id) if rec is not None else None)
        return output

    loader: DataLoader[int, PublicUser | None] = DataLoader(load_fn=load_users)
    setattr(context, _LOADER_ATTR, loader)
    return loader


def _parse_user_id(raw_id: strawberry.ID) -> int | None:
    try:
        uid = int(str(raw_id))
    except ValueError:
        return None
    if not (1 <= uid <= MAX_BIGINT):
        return None
    return uid


@strawberry.federation.type(keys=["id"])
class PublicUser:
    """Federated public user entity owned by the Identity service."""

    id: strawberry.ID
    display_name: str | None = None
    avatar_url: str | None = None
    # Only Social's batch lookup uses these fields. Keep them off the public graph.
    username: str | None = strawberry.federation.field(inaccessible=True, default=None)
    bio: str | None = strawberry.federation.field(inaccessible=True, default=None)
    visible_fields: list[str] | None = strawberry.federation.field(inaccessible=True, default=None)

    @classmethod
    async def resolve_reference(
        cls,
        id: strawberry.ID,
        info: Info[RequestContext, None],
    ) -> PublicUser | None:
        """Resolve a batch of ``PublicUser`` references via per-request ``DataLoader``."""
        uid = _parse_user_id(id)
        if uid is None:
            return None
        loader = _get_public_user_loader(info.context)
        return await loader.load(uid)


@strawberry.type(name="Query")
class _EmptyIdentityQuery:
    """Empty Query placeholder when Identity exposes only federated entities."""


IdentityQuery: type = (
    merge_types("Query", tuple(IDENTITY_QUERY)) if IDENTITY_QUERY else _EmptyIdentityQuery
)
IdentityMutation: type | None = (
    merge_types("Mutation", tuple(IDENTITY_MUTATION)) if IDENTITY_MUTATION else None
)


class IdentityFederationSchema(strawberry.federation.Schema):
    """Federation schema mapping domain errors and enforcing `x-auth-error`."""

    def process_errors(
        self,
        errors: list[GraphQLError],
        execution_context: ExecutionContext | None = None,
    ) -> None:
        mapper = ErrorMapper()
        for error in errors:
            original = error.original_error
            if original is None or isinstance(original, GraphQLError):
                continue
            mapped = mapper.to_graphql_error(original)
            error.message = mapped.message
            error.extensions = dict(mapped.extensions or {})
        super().process_errors(errors, execution_context=execution_context)

    def execute_sync(
        self,
        query: str | None,
        variable_values: dict[str, Any] | None = None,
        context_value: Any | None = None,
        root_value: Any | None = None,
        operation_name: str | None = None,
        allowed_operation_types: Iterable[OperationType] | None = None,
    ) -> ExecutionResult:
        auth_error = getattr(context_value, "auth_error", None)
        if auth_error is not None:
            return ExecutionResult(data=None, errors=[ErrorMapper().to_graphql_error(auth_error)])
        return super().execute_sync(
            query,
            variable_values,
            context_value,
            root_value,
            operation_name,
            allowed_operation_types,
        )

    async def execute(
        self,
        query: str | None,
        variable_values: dict[str, Any] | None = None,
        context_value: Any | None = None,
        root_value: Any | None = None,
        operation_name: str | None = None,
        allowed_operation_types: Iterable[OperationType] | None = None,
    ) -> ExecutionResult:
        auth_error = getattr(context_value, "auth_error", None)
        if auth_error is not None:
            return ExecutionResult(data=None, errors=[ErrorMapper().to_graphql_error(auth_error)])
        return await super().execute(
            query,
            variable_values,
            context_value,
            root_value,
            operation_name,
            allowed_operation_types,
        )


schema = IdentityFederationSchema(
    query=IdentityQuery,
    mutation=IdentityMutation,
    types=[PublicUser],
    enable_federation_2=True,
)


def export_sdl() -> str:
    """Return the Strawberry Federation SDL for the identity subgraph."""
    return subgraph_sdl(schema)
