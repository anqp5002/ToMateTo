"""Pure write authorization policy and resource reference value object."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from tomateto.service_kit.errors import UNAUTHENTICATED, AuthorizationError
from tomateto.service_kit.principal import Principal


class WriteAction(StrEnum):
    """Mười hai hành động ghi cần kiểm quyền trước khi chạm CSDL.

    Dùng `StrEnum` để log/trace đọc được mà vẫn so sánh theo giá trị ổn định.
    """

    CREATE_POST = "CREATE_POST"
    UPDATE_POST = "UPDATE_POST"
    DELETE_POST = "DELETE_POST"
    UPDATE_PROFILE = "UPDATE_PROFILE"
    SET_VISIBILITY = "SET_VISIBILITY"
    LIKE = "LIKE"
    SAVE = "SAVE"
    REPORT = "REPORT"
    FOLLOW = "FOLLOW"
    COLLECTION = "COLLECTION"
    NOTIFICATION = "NOTIFICATION"
    ASSISTANT = "ASSISTANT"


@dataclass(frozen=True, slots=True)
class ResourceRef:
    """Tham chiếu tối thiểu để kiểm quyền: mã tài nguyên và mã chủ sở hữu."""

    resource_id: int | None = None
    owner_id: int | None = None

    def __post_init__(self) -> None:
        if self.resource_id is not None and self.resource_id <= 0:
            raise ValueError("resource_id phải là số dương hoặc None.")
        if self.owner_id is not None and self.owner_id <= 0:
            raise ValueError("owner_id phải là số dương hoặc None.")


#: Hành động chỉ cần có principal, không so chủ tài nguyên.
_PRINCIPAL_ONLY: frozenset[WriteAction] = frozenset(
    {
        WriteAction.CREATE_POST,
        WriteAction.LIKE,
        WriteAction.FOLLOW,
        WriteAction.REPORT,
    }
)


class WriteAuthorizationPolicy:
    """Singleton không trạng thái; khởi tạo bằng constructor rỗng."""

    __slots__ = ()

    def authorize_write(
        self,
        principal: Principal | None,
        action: WriteAction,
        resource: ResourceRef | None = None,
    ) -> None:
        """Cho qua hoặc ném `AuthorizationError` theo bảng kiểm CHI_TIET_LEAD dòng 394–402."""
        if principal is None:
            raise AuthorizationError(
                "Cần đăng nhập để thực hiện thao tác này.",
                code=UNAUTHENTICATED,
            )

        if action in _PRINCIPAL_ONLY:
            return

        if action is WriteAction.SAVE:
            self.assert_owner(principal, _owner_of(resource), "bộ sưu tập")
            return

        labels = {
            WriteAction.UPDATE_POST: "bài viết",
            WriteAction.DELETE_POST: "bài viết",
            WriteAction.UPDATE_PROFILE: "hồ sơ",
            WriteAction.SET_VISIBILITY: "hồ sơ",
            WriteAction.COLLECTION: "bộ sưu tập",
            WriteAction.NOTIFICATION: "thông báo",
            WriteAction.ASSISTANT: "phiên trợ lý",
        }
        label = labels.get(action, "tài nguyên")
        self.assert_owner(principal, _owner_of(resource), label)

    def assert_owner(
        self,
        principal: Principal | None,
        owner_id: int | None,
        resource: str,
    ) -> None:
        """Dạng rút gọn cho tài nguyên một chủ (bài, bộ sưu tập, thông báo, phiên)."""
        if principal is None:
            raise AuthorizationError(
                "Cần đăng nhập để thực hiện thao tác này.",
                code=UNAUTHENTICATED,
            )
        if owner_id is None or owner_id != principal.user_id:
            raise AuthorizationError(f"Bạn không phải chủ {resource} này.")


def _owner_of(resource: ResourceRef | None) -> int | None:
    """Chủ của tài nguyên, hoặc `None` khi service không truyền tài nguyên."""
    return None if resource is None else resource.owner_id
