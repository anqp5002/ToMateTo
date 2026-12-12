"""Protected media routes owned by the Content service."""

from typing import cast
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from tomateto.bootstrap.graphql_runtime import content_principal, session_factory_for
from tomateto.dataaccess.schema import media_assets
from tomateto.service_kit.errors import SharedDomainError as DomainError
from tomateto.service_kit.principal import ContentPrincipal as Principal
from tomateto.services.content.business.contracts import invalid
from tomateto.services.content.business.media_service import MediaService
from tomateto.services.content.contracts import BlockLookup
from tomateto.services.content.integration.media_storage import MAX_UPLOAD_BYTES

router = APIRouter()


def _resolve_excluded_users(request: Request, session: Session, viewer_id: int | None) -> list[int]:
    if viewer_id is None:
        return []
    state = request.app.state
    factory = getattr(state, "media_block_lookup_for", None)
    lookup: BlockLookup | None = None
    if callable(factory):
        lookup = cast(BlockLookup, factory(session))
    else:
        candidate = getattr(state, "block_lookup", None)
        if candidate is not None:
            lookup = cast(BlockLookup, candidate)
    if lookup is None:
        return []
    return list(lookup.for_viewer(viewer_id))


@router.post("/media/uploads")
async def upload(request: Request) -> JSONResponse:
    state = request.app.state
    factory = session_factory_for(request.app)

    def authenticate() -> Principal | None:
        with factory() as session:
            viewer = content_principal(request, session)
            owner = state.content_write_policy.authorize_write(viewer, "uploadMedia")
            if state.upload_guard:
                state.upload_guard(owner)
            return (
                None
                if viewer is None
                else Principal(
                    user_id=viewer.user_id, jti=str(viewer.jti), token_version=viewer.version
                )
            )

    viewer = await run_in_threadpool(authenticate)
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data;"):
        raise DomainError("UNSUPPORTED_MEDIA_TYPE")
    async with request.form(max_files=1, max_fields=1) as form:
        file, purpose = form.get("file"), form.get("purpose")
        if not isinstance(file, UploadFile) or not isinstance(purpose, str):
            raise invalid("file")
        content = await file.read(MAX_UPLOAD_BYTES + 1)

    def write() -> JSONResponse:
        with factory() as session:
            asset = MediaService(
                session, state.media_storage, state.content_write_policy, state.content_clock
            ).upload(viewer, purpose, content)
            return JSONResponse(
                {
                    "uploadId": str(asset.id),
                    "url": asset.url,
                    "purpose": asset.purpose,
                    "width": asset.width,
                    "height": asset.height,
                    "expiresAt": asset.expires_at.isoformat(),
                },
                status_code=201,
            )

    return await run_in_threadpool(write)


@router.get("/media/{asset_id}")
def media(asset_id: UUID, request: Request) -> FileResponse:
    with session_factory_for(request.app)() as session:
        viewer = content_principal(request, session)
        viewer_id = viewer.user_id if viewer else None
        asset = session.execute(select(media_assets).where(media_assets.c.id == asset_id))
        row = asset.mappings().first()
        if row is None or row["state"] not in {"PENDING", "ATTACHED"}:
            raise DomainError("NOT_AVAILABLE")
        permitted = row["owner_id"] == viewer_id
        if not permitted and row["state"] == "ATTACHED":
            excluded = _resolve_excluded_users(request, session, viewer_id)
            permitted = bool(
                session.execute(
                    text("""
                  SELECT EXISTS(
                    SELECT 1 FROM post_images pi JOIN posts p ON p.id = pi.post_id
                    WHERE pi.media_id = :asset
                      AND NOT p.is_hidden
                      AND NOT (p.user_id = ANY(CAST(:excluded AS bigint[])))
                  )
                  OR EXISTS(
                    SELECT 1 FROM profile_media_grants g
                    WHERE g.media_id = :asset
                      AND g.is_public = true
                      AND NOT (g.user_id = ANY(CAST(:excluded AS bigint[])))
                  )
                """),
                    {"asset": asset_id, "excluded": excluded},
                ).scalar_one()
            )
        if not permitted:
            raise DomainError("NOT_AVAILABLE")
        try:
            path = request.app.state.media_storage.path(row["storage_key"])
        except ValueError:
            raise DomainError("NOT_AVAILABLE") from None
        if not path.is_file():
            raise DomainError("NOT_AVAILABLE")
        return FileResponse(
            path,
            media_type=row["mime_type"],
            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
        )
