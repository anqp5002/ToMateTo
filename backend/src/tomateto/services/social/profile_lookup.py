"""Request-scoped Identity federation lookup used by standalone Social."""

from collections.abc import Sequence

from pydantic import BaseModel, Field

from tomateto.service_kit.errors import IntegrationError
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.service_kit.internal_client import InternalClient
from tomateto.services.social.contracts import UserProfile

_QUERY = """
query SocialProfiles($reps: [_Any!]!) {
  _entities(representations: $reps) {
    ... on PublicUser { id username displayName avatarUrl bio visibleFields }
  }
}
"""


class _Profile(BaseModel):
    id: str
    username: str | None
    display_name: str | None = Field(alias="displayName")
    bio: str | None
    avatar_url: str | None = Field(alias="avatarUrl")
    visible_fields: list[str] | None = Field(alias="visibleFields")


class IdentityProfiles:
    def __init__(self, client: InternalClient, ctx: RequestContext) -> None:
        self._client = client
        self._ctx = ctx
        self._cache: dict[int, UserProfile | None] = {}

    def get_profiles(self, user_ids: Sequence[int]) -> dict[int, UserProfile]:
        missing = list(dict.fromkeys(uid for uid in user_ids if uid not in self._cache))
        if missing:
            reps = [{"__typename": "PublicUser", "id": str(uid)} for uid in missing]
            response = self._client.post(
                "/graphql", {"query": _QUERY, "variables": {"reps": reps}}, ctx=self._ctx
            )
            try:
                rows = response["data"]["_entities"]
                if response.get("errors") or not isinstance(rows, list):
                    raise ValueError
                for uid, row in zip(missing, rows, strict=True):
                    profile = _Profile.model_validate(row) if row is not None else None
                    if profile is not None and profile.id != str(uid):
                        raise ValueError
                    if profile is None or profile.visible_fields is None:
                        self._cache[uid] = None
                        continue
                    self._cache[uid] = UserProfile(
                        id=uid,
                        username=profile.username,
                        display_name=profile.display_name or "",
                        bio=profile.bio,
                        avatar_url=profile.avatar_url,
                        public_profile_fields=tuple(profile.visible_fields),
                    )
            except (KeyError, TypeError, ValueError) as exc:
                raise IntegrationError("Dịch vụ hồ sơ tạm thời chưa sẵn sàng.") from exc
        return {uid: row for uid in user_ids if (row := self._cache[uid]) is not None}
