"""Shared Postgres helpers for OpsPilot services (spec section 1).

- DATABASE_URL comes from the environment (set in docker-compose.yml;
  on EC2 it points at the `db` service). No credentials in code.
- One short-lived connection per call: open, use, commit/rollback,
  close. No connection pool in Week 1 — connection handling itself
  becomes fault F4 (exhaustion) in Week 2, so it stays visible here.
- Tables are created by db/init.sql (Compose) or by the smoke test.
"""
import os

import psycopg2
import psycopg2.extras


def connect():
    return psycopg2.connect(os.environ["DATABASE_URL"])


def insert(table: str, row: dict) -> int:
    """Insert one row, return the generated id. Row keys are column names."""
    columns = ", ".join(row.keys())
    placeholders = ", ".join(["%s"] * len(row))
    sql = f"INSERT INTO {table} ({columns}) VALUES ({placeholders}) RETURNING id"
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, list(row.values()))
            new_id = cur.fetchone()[0]
        conn.commit()
        return new_id
    finally:
        conn.close()


def fetch_one(sql: str, params: tuple):
    conn = connect()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params)
            return cur.fetchone()
    finally:
        conn.close()
