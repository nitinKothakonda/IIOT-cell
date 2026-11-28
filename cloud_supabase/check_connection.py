r"""Check the cloud database: can we connect, how fast, which tables exist and how many rows.

  python check_connection.py                  uses DATABASE_URL from ..\cloud\.env
  python check_connection.py "postgresql://..."   test a URI before putting it in .env

Read-only: it only runs SELECT queries.
"""
import os
import sys
import time

import psycopg2

from _env import HERE, ROOT, load_env, masked

EXPECTED = ["wafer_events", "oee_snapshots", "edge_status", "alerts"]


def main():
    load_env(HERE / ".env", ROOT / "cloud" / ".env")
    url = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("No DATABASE_URL: put it in cloud\\.env or pass it as an argument.")
    print("Connecting to", masked(url))
    t0 = time.time()
    try:
        conn = psycopg2.connect(url, connect_timeout=10)
    except psycopg2.OperationalError as e:
        msg = str(e).strip().splitlines()[0]
        print("FAILED:", msg)
        if "password authentication failed" in msg:
            print("-> wrong password, or the user isn't postgres.<project-ref> in the pooler URI")
        elif "could not translate host name" in msg or "Network is unreachable" in msg:
            print("-> host not reachable: use the Session pooler URI (IPv4), not the Direct one")
        elif "timeout" in msg.lower():
            print("-> this network may block outgoing port 5432 (try another network, or keep the local DB)")
        sys.exit(1)
    connect_ms = (time.time() - t0) * 1000
    with conn, conn.cursor() as cur:
        t1 = time.time()
        cur.execute("select 1")
        ping_ms = (time.time() - t1) * 1000
        cur.execute("show server_version")
        print(f"Connected: PostgreSQL {cur.fetchone()[0]}  |  connect {connect_ms:.0f} ms, query round trip {ping_ms:.0f} ms")
        cur.execute("select table_name from information_schema.tables where table_schema='public' order by 1")
        tables = [r[0] for r in cur.fetchall()]
        if not tables:
            print("No tables yet: run cloud\\schema.sql in the Supabase SQL Editor (README step 2).")
        for t in tables:
            cur.execute(f'select count(*) from "{t}"')
            print(f"  {t:16} {cur.fetchone()[0]:8} rows")
        expected = EXPECTED if "part_events" not in tables else ["part_events", "oee_snapshots", "edge_status", "alerts"]
        missing = [t for t in expected if t not in tables]
        if tables and missing:
            print("Missing tables:", ", ".join(missing), "-> run cloud\\schema.sql")
    conn.close()
    print("OK")


if __name__ == "__main__":
    main()
