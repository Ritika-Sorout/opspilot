"""OpsPilot Week 3 — incident store (spec section 4).

Postgres is the store (triage/incidents.sql). DATABASE_URL selects
it; without one, a local SQLite file is used instead so triage can
be tested on this machine, which has no Postgres server — the table
shape is identical, only the DDL dialect differs (SERIAL vs
INTEGER PRIMARY KEY AUTOINCREMENT). On EC2, always use Postgres:
the incident table lives in the same database as the orders.
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone


def _is_postgres(database_url: str | None) -> bool:
    return bool(database_url) and database_url.startswith(("postgres://", "postgresql://"))


def connect(database_url: str | None = None, sqlite_path: str = "incidents.db"):
    """Return (connection, dialect) where dialect is 'postgres' or 'sqlite'."""
    url = database_url or os.environ.get("DATABASE_URL")
    if _is_postgres(url):
        import psycopg2
        return psycopg2.connect(url), "postgres"
    conn = sqlite3.connect(sqlite_path)
    conn.row_factory = sqlite3.Row
    return conn, "sqlite"


def ensure_table(conn, dialect: str) -> None:
    if dialect == "postgres":
        ddl = """
        CREATE TABLE IF NOT EXISTS incidents (
            incident_id SERIAL PRIMARY KEY,
            started_at TIMESTAMPTZ NOT NULL,
            detected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            suspected_service TEXT NOT NULL,
            suspected_fault TEXT NOT NULL,
            confidence NUMERIC(4, 3) NOT NULL,
            runbook_id TEXT NOT NULL,
            summary TEXT NOT NULL,
            resolved_at TIMESTAMPTZ
        )"""
    else:
        ddl = """
        CREATE TABLE IF NOT EXISTS incidents (
            incident_id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at TEXT NOT NULL,
            detected_at TEXT NOT NULL,
            suspected_service TEXT NOT NULL,
            suspected_fault TEXT NOT NULL,
            confidence REAL NOT NULL,
            runbook_id TEXT NOT NULL,
            summary TEXT NOT NULL,
            resolved_at TEXT
        )"""
    cur = conn.cursor()
    cur.execute(ddl)
    conn.commit()


def insert_incident(conn, dialect: str, *, started_at, suspected_service: str,
                    suspected_fault: str, confidence: float, runbook_id: str,
                    summary: str) -> int:
    """Insert one incident; return its incident_id."""
    ensure_table(conn, dialect)
    detected = datetime.now(timezone.utc).isoformat()
    started = started_at.isoformat() if hasattr(started_at, "isoformat") else str(started_at)
    ph = "%s" if dialect == "postgres" else "?"
    returning = " RETURNING incident_id" if dialect == "postgres" else ""
    cur = conn.cursor()
    cur.execute(
        f"""INSERT INTO incidents
            (started_at, detected_at, suspected_service, suspected_fault,
             confidence, runbook_id, summary)
            VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}){returning}""",
        (started, detected, suspected_service, suspected_fault,
         round(float(confidence), 3), runbook_id, summary),
    )
    if dialect == "postgres":
        incident_id = cur.fetchone()[0]
    else:
        incident_id = cur.lastrowid
    conn.commit()
    return int(incident_id)


def resolve_incident(conn, dialect: str, incident_id: int) -> bool:
    """Set resolved_at = now; return True when a row was updated."""
    ensure_table(conn, dialect)
    ph = "%s" if dialect == "postgres" else "?"
    cur = conn.cursor()
    cur.execute(
        f"UPDATE incidents SET resolved_at = {ph} "
        f"WHERE incident_id = {ph} AND resolved_at IS NULL",
        (datetime.now(timezone.utc).isoformat(), incident_id),
    )
    conn.commit()
    return cur.rowcount == 1


def list_open(conn, dialect: str) -> list[dict]:
    ensure_table(conn, dialect)
    cur = conn.cursor()
    cur.execute(
        "SELECT incident_id, started_at, detected_at, suspected_service,"
        " suspected_fault, confidence, runbook_id, summary"
        " FROM incidents WHERE resolved_at IS NULL ORDER BY detected_at")
    rows = cur.fetchall()
    if dialect == "postgres":
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, r)) for r in rows]
    return [dict(r) for r in rows]
