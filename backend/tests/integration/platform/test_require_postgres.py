"""Kiểm tra chính sách khi PostgreSQL không khả dụng."""

import pytest
from sqlalchemy.engine import make_url

from tests.conftest import _skip_without_postgres


@pytest.mark.parametrize("value", ["1", "true", "TRUE"])
def test_required_postgres_fails(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("REQUIRE_POSTGRES", value)
    with pytest.raises(BaseException, match="Không kết nối được PostgreSQL") as result:
        _skip_without_postgres(make_url("postgresql://localhost:1/test"), OSError())
    assert isinstance(result.value, pytest.fail.Exception)


def test_optional_postgres_skips(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REQUIRE_POSTGRES", raising=False)
    with pytest.raises(pytest.skip.Exception, match="Không kết nối được PostgreSQL"):
        _skip_without_postgres(make_url("postgresql://localhost:1/test"), OSError())
