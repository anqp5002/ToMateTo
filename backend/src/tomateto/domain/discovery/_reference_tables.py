"""Minimal references for D3 tables until the content entities are integrated.

Actual tables are created from the team's DDL, never from these references.
The post reference is reused from the shared social mapping.
"""

from sqlalchemy import BigInteger, Column, Table

from tomateto.domain.base import Base

for _name in ("dishes", "tags"):
    if _name not in Base.metadata.tables:
        Table(_name, Base.metadata, Column("id", BigInteger, primary_key=True))
