"""PostgreSQL connections used by the local web service."""

from contextlib import contextmanager
import hashlib
import hmac
import os
import re

from dotenv import dotenv_values
import psycopg
from psycopg import sql
from psycopg_pool import ConnectionPool

from olist_db import ROOT


READER = "olist_web_reader"
WRITER = "olist_web_session"


def provision_login(admin, role, password, description):
    info = admin.execute(
        "SELECT shobj_description(oid, 'pg_authid'), rolsuper OR rolcreaterole OR rolcreatedb "
        "OR rolreplication OR rolbypassrls FROM pg_roles WHERE rolname = %s", (role,)
    ).fetchone()
    name = sql.Identifier(role)
    if info is None:
        admin.execute(sql.SQL("CREATE ROLE {} LOGIN").format(name))
        admin.execute(sql.SQL("COMMENT ON ROLE {} IS {}").format(name, sql.Literal(description)))
    elif info != (description, False):
        raise RuntimeError(f"数据库角色 {role} 已用于其他用途。")
    admin.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(name, sql.Literal(password)))


def pool_for(config, user, password):
    return ConnectionPool(conninfo="", kwargs={**config, "user": user, "password": password},
                          min_size=1, max_size=6, timeout=10, open=False, name=user)


class WebDatabase:
    def __init__(self, reports, sessions):
        self.reports = reports
        self.sessions = sessions

    def query(self, template, params):
        # The same project templates are also runnable in psql. Bind values with libpq here.
        statement = re.sub(r":'([a-z_]+)'", r"%(\1)s", template.replace("%", "%%"))
        with self.reports.connection() as conn:
            cur = conn.execute(statement, params)
            columns = [column.name for column in cur.description]
            rows = [[str(value) if value is not None else None for value in row] for row in cur]
        return {"columns": columns, "rows": rows}


@contextmanager
def open_database():
    settings = {**dotenv_values(ROOT / ".env", interpolate=False), **os.environ}
    secret = settings.get("POSTGRES_PASSWORD")
    if not secret:
        raise RuntimeError("请先用项目准备脚本配置本地 PostgreSQL。")
    config = {"host": settings.get("OLIST_DB_HOST", "127.0.0.1"),
              "port": int(settings.get("OLIST_DB_PORT", settings.get("OLIST_HOST_PORT", 55432))),
              "dbname": "olist", "connect_timeout": 5}
    if settings.get("OLIST_DB_SSLMODE"):
        config["sslmode"] = settings["OLIST_DB_SSLMODE"]
    reader_key = hmac.new(secret.encode(), READER.encode(), hashlib.sha256).hexdigest()
    writer_key = hmac.new(secret.encode(), WRITER.encode(), hashlib.sha256).hexdigest()
    with psycopg.connect(**config, user="olist_admin", password=secret, autocommit=True) as admin:
        reader_setup = (ROOT / "sql/03_experiment_reader.sql").read_text(encoding="utf-8")
        admin.execute(reader_setup.removeprefix("\\set ON_ERROR_STOP on\n"))
        with admin.transaction():
            admin.execute("SELECT pg_advisory_xact_lock(hashtext('olist.web.setup'))")
            provision_login(admin, READER, reader_key, "Olist web report reader")
            admin.execute("GRANT olist_eval_reader TO olist_web_reader")
            admin.execute("ALTER ROLE olist_web_reader IN DATABASE olist SET default_transaction_read_only = on")
            admin.execute("ALTER ROLE olist_web_reader IN DATABASE olist SET statement_timeout = '8s'")
            provision_login(admin, WRITER, writer_key, "Olist web conversation store")
            admin.execute((ROOT / "sql/04_web_sessions.sql").read_text(encoding="utf-8"))
    reports = pool_for(config, READER, reader_key)
    sessions = pool_for(config, WRITER, writer_key)
    try:
        reports.open(wait=True)
        sessions.open(wait=True)
        yield WebDatabase(reports, sessions)
    finally:
        sessions.close()
        reports.close()
