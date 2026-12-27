"""Upgrades a database made by the older version. Safe to run on every startup.

create_all() only creates missing tables; it never changes existing ones, so without this
an old database would break login, adding students and scanning.
"""
import shutil
import sqlite3

from sqlalchemy import inspect, text
from sqlalchemy.schema import CreateIndex, CreateTable

import models


def needs_migration(engine) -> bool:
    return "password_salt" not in {c["name"] for c in inspect(engine).get_columns("students")}


# Old entries take their type from the session they belonged to.
ENTRY_TYPE = "(SELECT s.session_type FROM sessions s WHERE s.id = scan_logs.session_id)"
# A student's current state comes from their latest scan; never scanned means "in".
STATE = """COALESCE((SELECT s.session_type FROM scan_logs l JOIN sessions s ON s.id = l.session_id
           WHERE l.student_id = students.id ORDER BY l.timestamp DESC, l.id DESC LIMIT 1), 'in')"""


def migrate(engine):
    if not needs_migration(engine):
        return
    if engine.dialect.name == "sqlite":
        _migrate_sqlite(engine)
    else:
        _migrate_server(engine)


def _migrate_sqlite(engine):
    # SQLite can't relax NOT NULL or drop a constraint, so each changed table is rebuilt.
    path = engine.url.database
    engine.dispose()
    shutil.copy2(path, path + ".backup")

    conn = sqlite3.connect(path, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")  # all or nothing

        def rebuild(model, computed):
            table = model.__table__
            old = {row[1] for row in conn.execute(f"PRAGMA table_info({table.name})")}
            columns, values = [], []
            for column in table.columns:
                if column.name in computed:
                    columns.append(column.name)
                    values.append(computed[column.name])
                elif column.name in old:
                    columns.append(column.name)
                    values.append(column.name)
            ddl = str(CreateTable(table).compile(engine)).replace(
                f"CREATE TABLE {table.name}", f"CREATE TABLE {table.name}_new", 1)
            conn.execute(ddl)
            conn.execute(f"INSERT INTO {table.name}_new ({', '.join(columns)}) "
                         f"SELECT {', '.join(values)} FROM {table.name}")

        def swap(model):
            table = model.__table__
            conn.execute(f"DROP TABLE {table.name}")
            conn.execute(f"ALTER TABLE {table.name}_new RENAME TO {table.name}")
            for index in table.indexes:
                conn.execute(str(CreateIndex(index).compile(engine)))

        # Copy everything first (these read the old session types), then swap.
        rebuild(models.ScanLog, {"entry_type": ENTRY_TYPE})
        # Old passwords were salted with the roll number, so keep that as their salt.
        rebuild(models.Student, {"password_salt": "roll_no", "state": STATE})
        rebuild(models.CheckSession, {})
        for model in (models.ScanLog, models.Student, models.CheckSession):
            swap(model)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _migrate_server(engine):
    # PostgreSQL / MySQL
    mysql = engine.dialect.name == "mysql"
    timestamp_type = "DATETIME" if mysql else "TIMESTAMP"
    statements = [
        "ALTER TABLE students ADD COLUMN password_salt VARCHAR(64)",
        "ALTER TABLE students ADD COLUMN state VARCHAR(3)",
        f"ALTER TABLE students ADD COLUMN last_scan_at {timestamp_type}",
        "ALTER TABLE scan_logs ADD COLUMN entry_type VARCHAR(3)",
        f"UPDATE scan_logs SET entry_type = {ENTRY_TYPE}",
        f"UPDATE students SET password_salt = roll_no, state = {STATE}",
    ]
    if mysql:
        statements += [
            "ALTER TABLE students MODIFY password_salt VARCHAR(64) NOT NULL, MODIFY state VARCHAR(3) NOT NULL, "
            "MODIFY roll_no VARCHAR(30) NULL, MODIFY mobile_no VARCHAR(15) NULL, MODIFY room_no VARCHAR(20) NULL",
            "CREATE INDEX ix_scan_logs_student_id ON scan_logs (student_id)",
            "ALTER TABLE scan_logs DROP INDEX uq_student_session",
        ]
    else:
        statements += [f"ALTER TABLE students ALTER COLUMN {c} SET NOT NULL" for c in ("password_salt", "state")]
        statements += [f"ALTER TABLE students ALTER COLUMN {c} DROP NOT NULL" for c in ("roll_no", "mobile_no", "room_no")]
        statements += [
            "ALTER TABLE scan_logs DROP CONSTRAINT uq_student_session",
            "CREATE INDEX ix_scan_logs_student_id ON scan_logs (student_id)",
        ]
    statements.append("ALTER TABLE sessions DROP COLUMN session_type")

    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))


def lock_tables(engine):
    """Turn on Row Level Security (with no policies) so only this server can read the tables.

    Supabase can serve tables through a public API. The server connects as the table owner,
    which RLS does not restrict.
    """
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as conn:
        for table in models.Base.metadata.sorted_tables:
            enabled = conn.execute(
                text("SELECT relrowsecurity FROM pg_class WHERE oid = to_regclass(:name)"), {"name": table.name}
            ).scalar()
            if not enabled:
                conn.execute(text(f"ALTER TABLE {table.name} ENABLE ROW LEVEL SECURITY"))
