"""Search validation and query orchestration."""

from unicodedata import normalize

from tomateto.service_kit.domain_errors import FieldError, ValidationError
from tomateto.service_kit.legacy_pagination import PageRequest
from tomateto.services.discovery.dataaccess.discovery.page import RepositoryPage
from tomateto.services.discovery.dataaccess.discovery.search_repository import (
    SearchHit,
    SearchKind,
    SearchRepository,
)


class DiscoverySearchService:
    def __init__(self, repository: SearchRepository) -> None:
        self._repository = repository

    def search(
        self,
        query: str,
        page: PageRequest,
        viewer_id: int | None,
        *,
        excluded_user_ids: frozenset[int],
        type_filter: SearchKind | None = None,
    ) -> RepositoryPage[SearchHit]:
        query = normalize("NFC", query).strip()
        if len(query) < 2:
            message = "Vui lòng nhập ít nhất 2 ký tự để tìm kiếm."
            raise ValidationError(message, field_errors=(FieldError("query", "", message),))
        return self._repository.search(
            query,
            page,
            viewer_id,
            type_filter=type_filter,
            excluded_user_ids=excluded_user_ids,
        )
