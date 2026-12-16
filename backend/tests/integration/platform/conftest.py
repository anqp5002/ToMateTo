"""Share the disposable PostgreSQL fixture across Sprint B platform tests."""

from tests.integration.platform.test_schema_isolation_b import (
    isolated_sb_engine as isolated_sb_engine,
)
