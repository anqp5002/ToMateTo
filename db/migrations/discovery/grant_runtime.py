"""Grant runtime DML on Discovery only. Existing logins are managed by the DB owner."""

import os

import psycopg
from db.connection import database_url
from psycopg import sql
from sqlalchemy.engine import make_url


def main() -> None:
    url = make_url(database_url()).set(drivername="postgresql")
    with psycopg.connect(url.render_as_string(hide_password=False)) as conn:
        role = conn.execute(
            "SELECT rolsuper, rolcanlogin FROM pg_roles WHERE rolname='svc_discovery'"
        ).fetchone()
        if role is None:
            conn.execute(
                sql.SQL(
                    "CREATE ROLE svc_discovery LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                    "NOINHERIT PASSWORD {}"
                ).format(sql.Literal(os.environ["DISCOVERY_DB_PASSWORD"]))
            )
        elif role != (False, True):
            raise RuntimeError("svc_discovery must be a non-superuser login")
        # Standalone Discovery deployments may not have the other schemas yet.
        others = conn.execute(
            "SELECT nspname FROM pg_namespace "
            "WHERE nspname IN ('identity', 'content', 'social', 'notification')"
        ).fetchall()
        for (schema,) in others:
            conn.execute(
                sql.SQL("REVOKE ALL ON SCHEMA {} FROM svc_discovery").format(sql.Identifier(schema))
            )
            # Never change PUBLIC or other roles to mask an inherited grant.
            if conn.execute(
                "SELECT 1 WHERE has_schema_privilege('svc_discovery', %s, 'USAGE, CREATE')",
                (schema,),
            ).fetchone():
                raise RuntimeError(f"svc_discovery still has access to schema {schema}")

        conn.execute("GRANT USAGE ON SCHEMA discovery TO svc_discovery")
        conn.execute(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES "
            "IN SCHEMA discovery TO svc_discovery"
        )
        conn.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA discovery TO svc_discovery")


if __name__ == "__main__":
    main()
