"""Download everything collected in the cloud database to CSV files (for Excel / analysis / the report).

  python export_csv.py            -> exports/<date-time>/part_events.csv, oee_snapshots.csv, alerts.csv, edge_status.csv
"""
import csv
import os
from datetime import datetime
from pathlib import Path

import psycopg2

env = Path(__file__).with_name(".env")
if env.exists():
    for line in env.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

out = Path(__file__).with_name("exports") / datetime.now().strftime("%Y%m%d-%H%M%S")
out.mkdir(parents=True)
with psycopg2.connect(os.environ["DATABASE_URL"]) as db, db.cursor() as cur:
    for table in ["part_events", "oee_snapshots", "alerts", "edge_status"]:
        cur.execute(f"select * from {table} order by 1")
        rows = cur.fetchall()
        with open(out / f"{table}.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow([d[0] for d in cur.description])
            w.writerows(rows)
        print(f"{table:15} {len(rows):6} rows")
print(f"Saved to {out}")
