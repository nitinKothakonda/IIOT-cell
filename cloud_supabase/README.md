# Cloud database (Supabase)

Moves the project's PostgreSQL database from the laptop to the cloud. **No code changes:** `cloud/ingest.py`,
the dashboard and `cloud/export_data.py` all read one setting, `DATABASE_URL` in `cloud\.env`.
Point it at Supabase and the whole pipeline writes to and reads from the cloud.

```
Micro850 PLC ──Modbus TCP──► edge/cell_reader.py ──MQTT──► Mosquitto ──► cloud/ingest.py ──► Supabase (PostgreSQL, cloud)
                                                                                                   │
                                                                         dashboard/app.py ◄────────┘
```

| File | What it does |
|---|---|
| `import_excel.py` | Loads a dashboard Excel export (lab data) into the cloud: no live cell needed |
| `check_connection.py` | Tests the cloud connection: speed, tables, row counts. Read-only |
| `migrate_to_cloud.py` | Copies the runs already recorded in the local database into the cloud. Never changes the local DB, never duplicates |
| `.env.example` | The format of the Supabase connection string |

**Why Supabase:** free plan, real hosted PostgreSQL (the same database the project already uses, so
`cloud/schema.sql` runs unchanged), and a web Table Editor that shows the data arriving live.
The data is small: a few MB per day of running, far below the free plan's 500 MB.

## Setup (about 20 minutes)

### 1. Create the project
supabase.com → sign in → **New project** → name `mfg598-wafer`, region **West US**, set a database password.
Avoid `@ : / #` in the password (or URL-encode them in the next step, e.g. `@` → `%40`).

### 2. Create the tables
**SQL Editor** → New query → paste all of `cloud\schema.sql` → **Run**.
**Table Editor** now lists `wafer_events`, `oee_snapshots`, `edge_status`, `alerts`.

### 3. Get the connection string
**Connect** (top of the project page) → **Session pooler** → copy the URI and put your password in it:
```
postgresql://postgres.<project-ref>:<password>@aws-0-us-west-1.pooler.supabase.com:5432/postgres
```
Use **Session pooler**, not *Direct connection*: Direct needs IPv6, which campus and home networks often lack.

### 4. Test it
```powershell
cd cloud_supabase
pip install psycopg2-binary
python check_connection.py "postgresql://postgres.<project-ref>:<password>@aws-0-us-west-1.pooler.supabase.com:5432/postgres"
```
Expect `Connected: PostgreSQL ...` and the four tables with 0 rows. **Run it once on the lab network too**:
some networks block outgoing database connections.

### 5. Switch the project to the cloud
In `cloud\.env` change only this line (keep a copy of the old one):
```
DATABASE_URL=postgresql://postgres.<project-ref>:<password>@aws-0-us-west-1.pooler.supabase.com:5432/postgres
```
Then `python check_connection.py` (no argument) should show the same result.

### 6. Bring the existing runs along
```powershell
python migrate_to_cloud.py --from "postgresql://postgres:<local password>@localhost:5432/wafer" --dry-run
python migrate_to_cloud.py --from "postgresql://postgres:<local password>@localhost:5432/wafer"
```
The dry run only counts. The real run copies `wafer_events`, `oee_snapshots`, `alerts`, `edge_status`.
Running it again copies nothing new, so it's safe to repeat.

### 7. Restart and check
Restart `cloud\ingest.py` and `dashboard\app.py`, run the cell (or `edge\wafer_sim.py`).
New rows appear in Supabase → **Table Editor**, and the dashboard shows the full history from the cloud.

## No live cell? Use the lab data from the Excel export

The dashboard's **Export → xlsx** file holds everything recorded in the lab. Load it into the cloud and the
dashboard shows the real lab data from Supabase, with no PLC, broker or ingest running.

After steps 1–5 above:
```powershell
cd cloud_supabase
pip install -r requirements.txt
python import_excel.py "C:\path\to\wafer-cell-20261125-175353.xlsx" --dry-run
python import_excel.py "C:\path\to\wafer-cell-20261125-175353.xlsx"
python check_connection.py                  # wafer_events 25, oee_snapshots 925, alerts 41
cd ..\dashboard
pip install -r requirements.txt openpyxl
python app.py                               # http://localhost:5000, reading from the cloud
```
Sheets used: `Wafers`, `OEE_snapshots`, `Alerts`. `Summary` and `Downtime` are calculated views that the
dashboard (and its Fault log page) rebuild from these tables. Ids are kept, so importing twice adds nothing.

**The 2026-11-25 lab run (16:37–17:53 local):** 25 wafers (16 good, 9 defect), average transfer 18.2 s,
final OEE 46.7% = A 87.3% × P 83.5% × Q 64%.
Between 17:42 and 17:44 two copies of the edge reader ran at once with the same MQTT client id: one published
the real counts, the other started from zero (34 all-zero snapshots), and the broker kept disconnecting one for
the other, firing the last-will `edge_offline` alert every ~3 s. The data is kept as recorded.
Side effect on the **Fault log** page: it rebuilds stops from "down time rising", so each jump from the zero
snapshots back to the real value (157 s) counts as a new stop. That adds ~18 phantom 157 s stops in that window.
The real figures for this run are **5 stops, all fault 3 (wafer not in carrier), about 2.5 min down in total**
(the export's Downtime sheet and the dashboard's "down 157 s" agree).

## Things to know
- **Free projects pause after a week with no activity.** Open the Supabase dashboard the day before a demo.
  A paused project keeps its data; resume it from the dashboard.
- **Fallback:** put the old local `DATABASE_URL` back in `cloud\.env` and restart. Everything works as before.
- **Never commit `cloud\.env`.** It holds the database password (already in `.gitignore`).
- **Simulation (`simulation/`):** it uses the same table names (`oee_snapshots`, `alerts`, `edge_status`),
  so don't put it in the same Supabase project. Use a second free project, run `simulation\cloud\schema.sql`
  there, and migrate with `--from ...localhost:5432/simcell --to <second project URI>`.

## Troubleshooting
| Message | Fix |
|---|---|
| `password authentication failed` | Wrong password, or the user isn't `postgres.<project-ref>` (the pooler URI includes the project ref) |
| `could not translate host name` / `Network is unreachable` | Use the Session pooler URI, not Direct |
| Timeout | The network blocks port 5432: try another network, or stay on the local DB |
| `... is missing in the cloud` | Run `cloud\schema.sql` in the Supabase SQL Editor first |
| Dashboard shows NO DATA | `ingest.py` / `app.py` not restarted after changing `.env` |
