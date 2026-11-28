r"""Copy the data already recorded in the LOCAL database into the CLOUD database (Supabase).

  python migrate_to_cloud.py --from "postgresql://postgres:<local password>@localhost:5432/wafer"
                             [--to "postgresql://...pooler.supabase.com:5432/postgres"]
                             [--dry-run]

--to defaults to DATABASE_URL in ..\cloud\.env. Run cloud\schema.sql in Supabase first.

Safe to run more than once: rows whose id already exists in the cloud are skipped, so nothing is
duplicated or overwritten. The local database is only read, never changed.
"""
import argparse
import io
import os
import sys

import psycopg2

from _env import HERE, ROOT, load_env, masked

# tables in insert order, with their key column(s)
TABLES = [("wafer_events", ["id"]),   # real cell
          ("part_events", ["id"]),    # simulation (simcell) - tables that don't exist locally are skipped
          ("oee_snapshots", ["id"]), ("alerts", ["id"]), ("edge_status", ["cell"])]


def columns(cur, table):
    cur.execute("select column_name from information_schema.columns "
                "where table_schema='public' and table_name=%s order by ordinal_position", (table,))
    return [r[0] for r in cur.fetchall()]


def main():
    ap = argparse.ArgumentParser(description="Copy local data into the cloud database")
    ap.add_argument("--from", dest="src", required=True, help="local database URI")
    ap.add_argument("--to", dest="dst", help="cloud database URI (default: DATABASE_URL in cloud\\.env)")
    ap.add_argument("--dry-run", action="store_true", help="only count what would be copied")
    a = ap.parse_args()
    load_env(HERE / ".env", ROOT / "cloud" / ".env")
    dst_url = a.dst or os.environ.get("DATABASE_URL")
    if not dst_url:
        sys.exit("No cloud URI: pass --to or set DATABASE_URL in cloud\\.env")
    if dst_url == a.src:
        sys.exit("--from and --to are the same database; nothing to do.")
    print("From (local):", masked(a.src))
    print("To   (cloud):", masked(dst_url))

    src = psycopg2.connect(a.src)
    src.set_session(readonly=True)
    dst = psycopg2.connect(dst_url, connect_timeout=15)
    total = 0
    with src.cursor() as s, dst.cursor() as d:
        for table, key in TABLES:
            cols_src, cols_dst = columns(s, table), columns(d, table)
            if not cols_src:
                print(f"  {table:16} not in the local database, skipped")
                continue
            if not cols_dst:
                sys.exit(f"  {table} is missing in the cloud: run cloud\\schema.sql there first.")
            cols = [c for c in cols_src if c in cols_dst]
            col_list = ", ".join(f'"{c}"' for c in cols)
            s.execute(f'select count(*) from "{table}"')
            n_local = s.fetchone()[0]
            # copy local rows into a temp table in the cloud, then insert only the new ones
            buf = io.StringIO()
            s.copy_expert(f'copy (select {col_list} from "{table}") to stdout with csv', buf)
            buf.seek(0)
            d.execute(f'create temp table _in (like "{table}" including defaults) on commit drop')
            d.copy_expert(f"copy _in ({col_list}) from stdin with csv", buf)
            on = " and ".join(f't."{k}" = i."{k}"' for k in key)
            d.execute(f'select count(*) from _in i where not exists (select 1 from "{table}" t where {on})')
            n_new = d.fetchone()[0]
            if not a.dry_run and n_new:
                d.execute(f'insert into "{table}" ({col_list}) select {col_list} from _in i '
                          f'where not exists (select 1 from "{table}" t where {on})')
                if key == ["id"]:   # keep the id counter ahead of the copied ids, so ingest can keep inserting
                    d.execute(f"select setval(pg_get_serial_sequence('{table}','id'), "
                              f'greatest((select max(id) from "{table}"), 1))')
            d.execute("drop table _in")
            print(f"  {table:16} local {n_local:7} rows, new for the cloud {n_new:7}"
                  + ("  (dry run)" if a.dry_run else ""))
            total += n_new
    if a.dry_run:
        dst.rollback()
        print(f"Dry run: {total} rows would be copied. Nothing changed.")
    else:
        dst.commit()
        print(f"Done: {total} rows copied.")
    src.close()
    dst.close()


if __name__ == "__main__":
    main()
