"""One-shot Swarm task, also applicable to an already initialized PostgreSQL volume."""
import sys
from pathlib import Path

import psycopg
from psycopg import sql


def main(secrets=Path("/run/secrets"), host="postgres", port=5432):
    admin = (secrets / "pg_admin_password").read_text().strip()
    password = (secrets / "notify_db_password").read_text().strip()
    if not admin or not password:
        raise ValueError("Secretos de PostgreSQL vacíos")
    args = {"host": host, "port": port, "connect_timeout": 5}
    with psycopg.connect(**args, dbname="postgres", user="postgres",
                         password=admin, autocommit=True) as db:
        db.execute("SET log_statement = 'none'")
        db.execute("SET log_min_error_statement = 'panic'")
        db.execute("SELECT pg_advisory_lock(20260104)")
        role = db.execute(
            """SELECT rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls
                      OR NOT rolcanlogin OR EXISTS (
                          SELECT FROM pg_auth_members m WHERE m.member = pg_roles.oid)
               FROM pg_roles WHERE rolname = 'notify_owner'"""
        ).fetchone()
        if role is None:
            db.execute(sql.SQL("CREATE ROLE notify_owner LOGIN PASSWORD {}").format(sql.Literal(password)))
        elif role[0]:
            raise RuntimeError("El rol de notify tiene permisos inesperados")
        database = db.execute(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = 'notify_db'"
        ).fetchone()
        if database is None:
            db.execute("CREATE DATABASE notify_db OWNER notify_owner")
        elif database[0] != "notify_owner":
            raise RuntimeError("La base de notify tiene un propietario inesperado")
        db.execute("REVOKE ALL ON DATABASE notify_db FROM PUBLIC")
        db.execute("GRANT CONNECT ON DATABASE notify_db TO notify_owner")
    with psycopg.connect(**args, dbname="notify_db", user="notify_owner", password=password) as db:
        db.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
        db.execute("SELECT current_user")
    print("PostgreSQL: notify_db y notify_owner verificados.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Fallo de aprovisionamiento: {type(error).__name__}; SQLSTATE={getattr(error, 'sqlstate', None)}",
              file=sys.stderr)
        raise SystemExit(1) from None
