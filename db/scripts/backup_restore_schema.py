"""Independent per-schema backup and restore using pure-Python psycopg COPY (B-Duc3)."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict, deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import psycopg
from psycopg import sql
from sqlalchemy import Engine
from sqlalchemy.engine import make_url

from db.connection import database_url

SERVICE_SCHEMAS: Final[tuple[str, ...]] = (
    "identity",
    "content",
    "social",
    "notification",
    "discovery",
)


def validate_schema(schema: str) -> str:
    """Ensure the target schema is one of the 5 isolated service schemas."""
    if schema not in SERVICE_SCHEMAS:
        raise ValueError(
            f"Unsupported service schema {schema!r}; expected one of {SERVICE_SCHEMAS}"
        )
    return schema


def _to_libpq_url(target: Engine | str) -> str:
    raw = target.url.render_as_string(hide_password=False) if isinstance(target, Engine) else target
    parsed = make_url(raw)
    return parsed.set(drivername="postgresql").render_as_string(hide_password=False)


def _list_schema_tables(conn: psycopg.Connection, schema: str) -> list[str]:
    rows = conn.execute(
        """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = %s
          AND table_type = 'BASE TABLE'
          AND table_name <> 'alembic_version'
        ORDER BY table_name
        """,
        (schema,),
    ).fetchall()
    return [str(row[0]) for row in rows]


def _topo_sort_tables(
    conn: psycopg.Connection, schema: str, tables: list[str]
) -> tuple[list[str], dict[str, list[str]]]:
    """Return tables ordered parents-first plus self-referential FK columns per table."""
    table_set = set(tables)
    parents_of: dict[str, set[str]] = {table: set() for table in tables}
    children_of: dict[str, set[str]] = defaultdict(set)
    self_fk_cols: dict[str, list[str]] = defaultdict(list)

    fk_rows = conn.execute(
        """
        SELECT
            src.relname AS child_table,
            dst.relname AS parent_table,
            att.attname AS fk_column
        FROM pg_constraint c
        JOIN pg_class src ON src.oid = c.conrelid
        JOIN pg_namespace src_ns ON src_ns.oid = src.relnamespace
        JOIN pg_class dst ON dst.oid = c.confrelid
        JOIN pg_namespace dst_ns ON dst_ns.oid = dst.relnamespace
        JOIN unnest(c.conkey) AS cols(attnum) ON true
        JOIN pg_attribute att ON att.attrelid = src.oid AND att.attnum = cols.attnum
        WHERE c.contype = 'f'
          AND src_ns.nspname = %s
          AND dst_ns.nspname = %s
        ORDER BY src.relname, att.attnum
        """,
        (schema, schema),
    ).fetchall()

    for child_raw, parent_raw, col_raw in fk_rows:
        child = str(child_raw)
        parent = str(parent_raw)
        col = str(col_raw)
        if child not in table_set or parent not in table_set:
            continue
        if child == parent:
            if col not in self_fk_cols[child]:
                self_fk_cols[child].append(col)
        else:
            parents_of[child].add(parent)
            children_of[parent].add(child)

    in_degree = {table: len(parents_of[table]) for table in tables}
    ready = deque(sorted(table for table, deg in in_degree.items() if deg == 0))
    ordered: list[str] = []

    while ready:
        current = ready.popleft()
        ordered.append(current)
        for child in sorted(children_of[current]):
            in_degree[child] -= 1
            if in_degree[child] == 0:
                ready.append(child)

    if len(ordered) != len(tables):
        remaining = sorted(set(tables) - set(ordered))
        raise RuntimeError(f"Cycle detected in intra-schema FKs for {schema!r}: {remaining}")

    return ordered, dict(self_fk_cols)


def _table_columns(conn: psycopg.Connection, schema: str, table: str) -> list[str]:
    rows = conn.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = %s AND table_name = %s
        ORDER BY ordinal_position
        """,
        (schema, table),
    ).fetchall()
    return [str(row[0]) for row in rows]


def _pk_columns(conn: psycopg.Connection, schema: str, table: str) -> list[str]:
    rows = conn.execute(
        """
        SELECT att.attname
        FROM pg_constraint c
        JOIN pg_class cls ON cls.oid = c.conrelid
        JOIN pg_namespace ns ON ns.oid = cls.relnamespace
        JOIN unnest(c.conkey) WITH ORDINALITY AS k(attnum, ord) ON true
        JOIN pg_attribute att ON att.attrelid = cls.oid AND att.attnum = k.attnum
        WHERE c.contype = 'p'
          AND ns.nspname = %s
          AND cls.relname = %s
        ORDER BY k.ord
        """,
        (schema, table),
    ).fetchall()
    return [str(row[0]) for row in rows]


def _read_sequences(conn: psycopg.Connection, schema: str) -> list[dict[str, Any]]:
    seq_rows = conn.execute(
        """
        SELECT
            c.table_name,
            c.column_name,
            pg_get_serial_sequence(
                quote_ident(c.table_schema) || '.' || quote_ident(c.table_name),
                c.column_name
            ) AS seq_name
        FROM information_schema.columns c
        WHERE c.table_schema = %s
          AND pg_get_serial_sequence(
                quote_ident(c.table_schema) || '.' || quote_ident(c.table_name),
                c.column_name
              ) IS NOT NULL
        ORDER BY c.table_name, c.ordinal_position
        """,
        (schema,),
    ).fetchall()

    sequences: list[dict[str, Any]] = []
    for table_raw, col_raw, seq_raw in seq_rows:
        seq_parts = str(seq_raw).split(".", 1)
        if len(seq_parts) == 2:
            seq_ident = sql.Identifier(seq_parts[0].strip('"'), seq_parts[1].strip('"'))
        else:
            seq_ident = sql.Identifier(schema, seq_parts[0].strip('"'))
        state = conn.execute(
            sql.SQL("SELECT last_value, is_called FROM {seq}").format(seq=seq_ident)
        ).fetchone()
        if state is None:
            continue
        sequences.append(
            {
                "table": str(table_raw),
                "column": str(col_raw),
                "last_value": int(state[0]),
                "is_called": bool(state[1]),
            }
        )
    return sequences


def backup_schema(
    target: Engine | str,
    schema: str,
    output_path: Path,
) -> dict[str, Any]:
    """Back up a single service schema into a self-contained JSON+CSV archive."""
    validate_schema(schema)
    libpq_url = _to_libpq_url(target)

    with psycopg.connect(libpq_url, options="-c timezone=UTC") as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        tables = _list_schema_tables(conn, schema)
        ordered_tables, self_fk_cols = _topo_sort_tables(conn, schema, tables)

        alembic_ver: str | None = None
        has_alembic = conn.execute(
            "SELECT to_regclass(%s) IS NOT NULL", (f"{schema}.alembic_version",)
        ).fetchone()
        if has_alembic and has_alembic[0]:
            ver_row = conn.execute(
                sql.SQL("SELECT version_num FROM {tbl} LIMIT 1").format(
                    tbl=sql.Identifier(schema, "alembic_version")
                )
            ).fetchone()
            if ver_row is not None:
                alembic_ver = str(ver_row[0])

        table_entries: list[dict[str, Any]] = []
        row_counts: dict[str, int] = {}

        for table in ordered_tables:
            columns = _table_columns(conn, schema, table)
            table_ident = sql.Identifier(schema, table)
            col_idents = sql.SQL(", ").join(sql.Identifier(col) for col in columns)

            order_terms: list[sql.Composable] = [
                sql.SQL("{col} NULLS FIRST").format(col=sql.Identifier(col))
                for col in self_fk_cols.get(table, [])
            ]
            if order_terms:
                for pk_col in _pk_columns(conn, schema, table):
                    order_terms.append(sql.SQL("{col} ASC").format(col=sql.Identifier(pk_col)))
                select_sql = sql.SQL("SELECT {cols} FROM {tbl} ORDER BY {order}").format(
                    cols=col_idents,
                    tbl=table_ident,
                    order=sql.SQL(", ").join(order_terms),
                )
            else:
                select_sql = sql.SQL("SELECT {cols} FROM {tbl}").format(
                    cols=col_idents,
                    tbl=table_ident,
                )

            copy_sql = sql.SQL(
                "COPY ({select_query}) TO STDOUT (FORMAT CSV, HEADER true, NULL '\\N')"
            ).format(select_query=select_sql)

            chunks: list[bytes] = []
            with conn.cursor() as cur, cur.copy(copy_sql) as copy:
                for chunk in copy:
                    chunks.append(bytes(chunk))
            csv_text = b"".join(chunks).decode("utf-8")

            count_row = conn.execute(
                sql.SQL("SELECT count(*) FROM {tbl}").format(tbl=table_ident)
            ).fetchone()
            row_count = int(count_row[0]) if count_row is not None else 0
            row_counts[table] = row_count

            table_entries.append(
                {
                    "name": table,
                    "columns": columns,
                    "row_count": row_count,
                    "csv": csv_text,
                }
            )

        sequences = _read_sequences(conn, schema)

    payload: dict[str, Any] = {
        "format": "tomateto-schema-backup-v1",
        "schema": schema,
        "alembic_version": alembic_ver,
        "created_at": datetime.now(tz=UTC).isoformat(),
        "tables": table_entries,
        "sequences": sequences,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "schema": schema,
        "output": str(output_path),
        "tables": ordered_tables,
        "row_counts": row_counts,
        "sequences": len(sequences),
    }


def restore_schema(
    target: Engine | str,
    schema: str,
    input_path: Path,
) -> dict[str, Any]:
    """Restore a single service schema from backup without altering any other schema."""
    validate_schema(schema)
    payload = json.loads(input_path.read_text(encoding="utf-8"))
    if payload.get("schema") != schema:
        raise ValueError(
            f"Backup schema mismatch: archive has {payload.get('schema')!r}, expected {schema!r}"
        )

    raw_tables = payload.get("tables")
    if not isinstance(raw_tables, list):
        raise ValueError("Invalid backup archive: missing 'tables' list")
    raw_sequences = payload.get("sequences", [])
    if not isinstance(raw_sequences, list):
        raise ValueError("Invalid backup archive: invalid 'sequences' list")

    libpq_url = _to_libpq_url(target)
    restored_counts: dict[str, int] = {}

    with psycopg.connect(
        libpq_url,
        options=f"-c timezone=UTC -c search_path={schema},pg_catalog",
    ) as conn:
        with conn.transaction():
            existing_tables = set(_list_schema_tables(conn, schema))
            backup_table_names = [str(entry["name"]) for entry in raw_tables]
            unknown_tables = sorted(set(backup_table_names) - existing_tables)
            if unknown_tables:
                raise RuntimeError(
                    f"Target schema {schema!r} is missing tables from backup: {unknown_tables}"
                )

            if existing_tables:
                truncate_targets = sql.SQL(", ").join(
                    sql.Identifier(schema, tbl) for tbl in sorted(existing_tables)
                )
                conn.execute(
                    sql.SQL("TRUNCATE TABLE {targets} RESTART IDENTITY").format(
                        targets=truncate_targets
                    )
                )

            for entry in raw_tables:
                table_name = str(entry["name"])
                columns = [str(col) for col in entry["columns"]]
                csv_bytes = str(entry["csv"]).encode("utf-8")

                table_ident = sql.Identifier(schema, table_name)
                col_idents = sql.SQL(", ").join(sql.Identifier(col) for col in columns)
                copy_sql = sql.SQL(
                    "COPY {tbl} ({cols}) FROM STDIN (FORMAT CSV, HEADER true, NULL '\\N')"
                ).format(tbl=table_ident, cols=col_idents)

                with conn.cursor() as cur, cur.copy(copy_sql) as copy:
                    copy.write(csv_bytes)

                count_row = conn.execute(
                    sql.SQL("SELECT count(*) FROM {tbl}").format(tbl=table_ident)
                ).fetchone()
                restored_counts[table_name] = int(count_row[0]) if count_row is not None else 0

            for seq_entry in raw_sequences:
                table_name = str(seq_entry["table"])
                column_name = str(seq_entry["column"])
                last_value = int(seq_entry["last_value"])
                is_called = bool(seq_entry["is_called"])
                conn.execute(
                    "SELECT setval(pg_get_serial_sequence(%s, %s), %s, %s)",
                    (f"{schema}.{table_name}", column_name, last_value, is_called),
                )

    return {
        "schema": schema,
        "input": str(input_path),
        "restored_tables": list(restored_counts.keys()),
        "row_counts": restored_counts,
    }


def main() -> None:
    """CLI entrypoint for per-schema backup and restore."""
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    backup_cmd = subparsers.add_parser("backup", help="Back up one service schema")
    backup_cmd.add_argument("--schema", required=True, choices=SERVICE_SCHEMAS)
    backup_cmd.add_argument("--output", required=True, type=Path)
    backup_cmd.add_argument("--database-url", default=None)

    restore_cmd = subparsers.add_parser("restore", help="Restore one service schema")
    restore_cmd.add_argument("--schema", required=True, choices=SERVICE_SCHEMAS)
    restore_cmd.add_argument("--input", required=True, type=Path)
    restore_cmd.add_argument("--database-url", default=None)

    args = parser.parse_args()
    url = args.database_url or database_url()

    if args.command == "backup":
        result = backup_schema(url, args.schema, args.output)
    else:
        result = restore_schema(url, args.schema, args.input)

    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
