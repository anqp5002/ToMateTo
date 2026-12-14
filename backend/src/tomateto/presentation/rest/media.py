"""Protected media routes shared by the unified application."""

from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select, text
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from tomateto.bootstrap.graphql_runtime import content_principal, session_factory_for
from tomateto.business.content.contracts import invalid
from tomateto.business.content.media_service import MediaService
from tomateto.dataaccess.schema import media_assets
from tomateto.integration.media_storage import MAX_UPLOAD_BYTES
from tomateto.service_kit.domain_errors import DomainError
from tomateto.service_kit.identity import Principal

router = APIRouter()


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
            return viewer

    viewer = await run_in_threadpool(authenticate)
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data;"):
        raise DomainError(code="UNSUPPORTED_MEDIA_TYPE")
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
            raise DomainError(code="NOT_AVAILABLE")
        permitted = row["owner_id"] == viewer_id
        if not permitted and row["state"] == "ATTACHED":
            permitted = bool(
                session.execute(
                    text("""
                  SELECT EXISTS(SELECT 1 FROM post_images pi JOIN posts p ON p.id=pi.post_id
                  WHERE pi.media_id=:asset AND NOT p.is_hidden AND
                  (CAST(:viewer AS bigint) IS NULL OR NOT EXISTS(SELECT 1 FROM user_blocks b
                    WHERE (b.blocker_id=:viewer AND b.blocked_id=p.user_id)
                       OR (b.blocked_id=:viewer AND b.blocker_id=p.user_id))))
                  OR EXISTS(SELECT 1 FROM users u WHERE
                    ((u.avatar_media_id=:asset AND 'avatarUrl'=ANY(u.public_profile_fields)) OR
                     (u.cover_media_id=:asset AND 'coverUrl'=ANY(u.public_profile_fields))) AND
                    (CAST(:viewer AS bigint) IS NULL OR NOT EXISTS(SELECT 1 FROM user_blocks b
                     WHERE (b.blocker_id=:viewer AND b.blocked_id=u.id)
                        OR (b.blocked_id=:viewer AND b.blocker_id=u.id))))
                """),
                    {"asset": asset_id, "viewer": viewer_id},
                ).scalar_one()
            )
        if not permitted:
            raise DomainError(code="NOT_AVAILABLE")
        try:
            path = request.app.state.media_storage.path(row["storage_key"])
        except ValueError:
            raise DomainError(code="NOT_AVAILABLE") from None
        if not path.is_file():
            raise DomainError(code="NOT_AVAILABLE")
        return FileResponse(
            path,
            media_type=row["mime_type"],
            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
        )
