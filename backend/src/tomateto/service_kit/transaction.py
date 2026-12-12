"""One service-owned transaction and its isolated after-commit callbacks."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Protocol, TypeVar

T = TypeVar("T")
logger = logging.getLogger(__name__)


class SessionLike(Protocol):
    """Minimal session boundary needed by `TransactionManager`."""

    def commit(self) -> None: ...

    def rollback(self) -> None: ...


class TransactionManager:
    """Bọc một callback trong transaction và giữ danh sách việc chạy sau commit."""

    def __init__(self, session: SessionLike) -> None:
        self.session = session
        self._callbacks: list[Callable[[], None]] = []
        self._running = False

    def after_commit(self, callback: Callable[[], None]) -> None:
        """Đăng ký việc chạy sau commit; bị bỏ nếu transaction rollback."""
        if not self._running:
            raise RuntimeError("After-commit work must be registered inside run().")
        self._callbacks.append(callback)

    def run(self, callback: Callable[[], T]) -> T:
        """Chạy `callback`; commit khi thành công, rollback và ném lại khi lỗi."""
        if self._running:
            raise RuntimeError("Nested transaction boundaries are not supported.")
        self._running = True
        try:
            result = callback()
            self.session.commit()
        except BaseException:
            self.session.rollback()
            self._callbacks.clear()
            raise
        finally:
            self._running = False
        callbacks, self._callbacks = self._callbacks, []
        for after_commit in callbacks:
            try:
                after_commit()
            except Exception:
                # Callback failures cannot undo committed data or expose provider details.
                logger.warning("after_commit_failed", extra={"event": "after_commit_failed"})
        return result
