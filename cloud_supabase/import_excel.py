r"""Load a dashboard Excel export (Export -> xlsx) into the cloud database.

Use this when the live cell isn't available: the data recorded in the lab goes into Supabase,
and the dashboard then shows it from the cloud.

  python import_excel.py wafer-cell-20261125-175353.xlsx --dry-run
  python import_excel.py wafer-cell-20261125-175353.xlsx            uses DATABASE_URL in ..\cloud\.env
  python import_excel.py <file.xlsx> --to "postgresql://..."        or give the cloud URI directly

Sheets used: Wafers -> wafer_events, OEE_snapshots -> oee_snapshots, Alerts -> alerts.
(Summary and Downtime are calculated views; the dashboard rebuilds them from these tables.)
Rows keep their original ids, so importing the same file twice adds nothing the second time.
Run cloud\schema.sql in Supabase first.
"""
import argparse
import os
import sys

import psycopg2
from openpyxl import load_workbook

from _env import HERE, ROOT, load_env, masked

# sheet -> (table, {excel column: database column}); columns not listed are ignored (the *_local copies)
SHEETS = {
    "Wafers": ("wafer_events", {
        "id": "id", "cell": "cell", "wafer_id": "wafer_id", "ts_start_utc": "ts_start", "ts_end_utc": "ts_end",
        "arm": "arm", "station": "station", "cycle_s": "cycle_s", "label": "label",
        "confidence": "confidence", "result": "result"}),
    "OEE_snapshots": ("oee_snapshots", {
        "id": "id", "cell": "cell", "ts_utc": "ts", "availability": "availability", "performance": "performance",
        "quality": "quality", "oee": "oee", "run_s": "run_s", "down_s": "down_s", "parts": "parts",
        "good": "good", "reject": "reject", "running": "running"}),
    "Alerts": ("alerts", {
        "id": "id", "cell": "cell", "ts_utc": "ts", "kind": "kind", "message": "message", "cleared_utc": "cleared"}),
}


def read_sheet(wb, sheet, mapping):
    ws = wb[sheet]
    rows = ws.iter_rows(values_only=True)
    header = [str(h).strip() if h is not None else "" for h in next(rows)]
    missing = [c for c in mapping if c not in header]
    if missing:
        sys.exit(f"Sheet '{sheet}' is missing columns {missing}. Is this a dashboard export?")
    idx = {c: header.index(c) for c in mapping}
    out = []
    for r in rows:
        if r is None or all(v is None for v in r):
            continue
        rec = {}
        for xl, db in mapping.items():
            v = r[idx[xl]]
            rec[db] = None if v == "" else v
        out.append(rec)
    return out


def main():
    ap = argparse.ArgumentParser(description="Import a dashboard Excel export into the cloud database")
    ap.add_argument("xlsx", help="the .xlsx file from the dashboard's Export menu")
    ap.add_argument("--to", dest="dst", help="cloud database URI (default: DATABASE_URL in cloud\\.env)")
    ap.add_argument("--dry-run", action="store_true", help="only count what would be imported")
    a = ap.parse_args()
    load_env(HERE / ".env", ROOT / "cloud" / ".env")
    url = a.dst or os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("No cloud URI: pass --to or set DATABASE_URL in cloud\\.env")

    wb = load_workbook(a.xlsx, read_only=True, data_only=True)
    print("File:", a.xlsx)
    print("To:  ", masked(url))
    conn = psycopg2.connect(url, connect_timeout=15)
    total = 0
    with conn.cursor() as cur:
        for sheet, (table, mapping) in SHEETS.items():
            if sheet not in wb.sheetnames:
                print(f"  {sheet:14} not in the file, skipped")
                continue
            recs = read_sheet(wb, sheet, mapping)
            cur.execute("select column_name from information_schema.columns "
                        "where table_schema='public' and table_name=%s", (table,))
            if not cur.fetchall():
                sys.exit(f"Table {table} doesn't exist in the cloud: run cloud\\schema.sql there first.")
            ids = [r["id"] for r in recs]
            cur.execute(f'select id from "{table}" where id = any(%s)', (ids,))
            have = {r[0] for r in cur.fetchall()}
            new = [r for r in recs if r["id"] not in have]
            if new and not a.dry_run:
                cols = list(mapping.values())
                col_list = ", ".join(f'"{c}"' for c in cols)
                marks = ", ".join(["%s"] * len(cols))
                cur.executemany(f'insert into "{table}" ({col_list}) values ({marks})',
                                [[r[c] for c in cols] for r in new])
                cur.execute(f"select setval(pg_get_serial_sequence('{table}','id'), "
                            f'greatest((select max(id) from "{table}"), 1))')
            print(f"  {sheet:14} -> {table:14} {len(recs):5} rows in file, {len(new):5} new"
                  + ("  (dry run)" if a.dry_run else ""))
            total += len(new)
    if a.dry_run:
        conn.rollback()
        print(f"Dry run: {total} rows would be imported. Nothing changed.")
    else:
        conn.commit()
        print(f"Done: {total} rows imported. Open the dashboard (python dashboard\\app.py) to see them.")
    conn.close()


if __name__ == "__main__":
    main()
