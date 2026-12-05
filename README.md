# Wafer IIoT cell (MFG 598 Group 3)

An end-to-end IIoT pipeline that monitors a robotic wafer-handling cell in real time. It covers the PLC, MQTT, PostgreSQL and a live OEE dashboard.

**Team:** Nitin Kothakonda, Krishna Vamshi Challa, Chakradhar Reddy Lakkireddy, Sathvik Merugu  
**Course:** MFG 598 Industrial Internet of Things, Arizona State University, Fall 2026

![Dashboard](docs/dashboard.png)

## Project summary

**Objective:** Measure how productive a robotic cell is, and why it stops, without changing how the cell runs.

**Problem:** The two-arm wafer-handling cell in our lab has a Micro850 PLC, a Pro600 cobot, a Dobot M1 Pro, a conveyor and a camera, but it recorded no data. Cycle times, stoppages and rejects were not logged anywhere, so nobody could say how well the cell performed. The cell belongs to another student's project, so our solution could only read from it.

**What we built:**
- A Python edge reader polls the PLC over Modbus TCP (read-only), turns register changes into one event per wafer, computes OEE (Availability × Performance × Quality) and publishes both over MQTT.
- An ingest service stores the data in PostgreSQL, either locally or on Supabase in the cloud, and raises alerts.
- A Flask dashboard shows live OEE, wafer results, a fault log and data export.

We first built and tested the same pipeline on a simulated sorting line (Factory I/O with the Micro850 simulator), then moved it to the real cell.

## System overview

![Architecture](docs/architecture.png)

| Layer | Tools | What it does |
| --- | --- | --- |
| Physical | Pro600 cobot, Dobot M1 Pro, conveyor, 3 sensor stations, overhead camera | Moves wafers between stations; the camera checks each wafer: blue tape = good, green tape = defect |
| Control | Allen-Bradley Micro850 PLC | Runs the conveyor and reads the station sensors (the cell owner's program) |
| Edge | Python, `pymodbus`, `edge/cell_reader.py` | Reads PLC registers over Modbus TCP, detects each wafer, calculates OEE |
| Messaging | Mosquitto MQTT, QoS 1, `paho-mqtt` | Topics `mfg598/group3/wafer/{wafer,oee,status}` |
| Storage | PostgreSQL (local or Supabase cloud), `cloud/ingest.py` | Stores wafer events, OEE snapshots, edge status and alerts |
| Application | Flask and Chart.js, `dashboard/app.py` | Live OEE dashboard, fault log page, export to xlsx/json/csv/png |

**OEE method** (in `edge/oee.py`):
- Availability = run time / (run time + down time)
- Performance = wafers × ideal cycle / run time
- Quality = good wafers / all wafers

### The cell

Photos are in [`docs/setup`](docs/setup).

| Device | What it is | Address |
| --- | --- | --- |
| Allen-Bradley Micro850 PLC (2080-L50E) | Runs the conveyor through a stepper driver and reads the station sensors | 192.168.10.10 |
| Elephant Robotics Cobot Pro600 | Arm with a suction cup | 192.168.10.20 |
| Dobot M1 Pro | SCARA arm with a 3D-printed fork | 192.168.10.40 |
| Overhead camera | Black stand above the conveyor; read by `lab/bridges/vision_bridge.py` (HSV colour detection) | — |

The cell also has a conveyor with a 3D-printed carrier cradle and three 3D-printed stations (yellow, blue, grey) with small sensors wired to the PLC.

### Wafer event

One JSON message per wafer on `.../wafer`, stored in `wafer_events`:

| Field | Meaning |
| --- | --- |
| `wafer_id` | Unique wafer number, for example W00220 |
| `arm` | `arm_a` or `arm_b` |
| `station` | Where it happened, currently `handoff` |
| `ts_start`, `ts_end` | Start and end of the transfer |
| `cycle_s` | Transfer time in seconds |
| `label`, `confidence` | Colour class from the camera's HSV detection and its confidence |
| `result` | `good` or `defect`, used for the quality figure |


## Requirements

What you need depends on which option you run (see [How to run it](#how-to-run-it)).

### Computer

- A Windows 10 or 11 PC. The run steps use PowerShell and default Windows install paths.
- Admin rights, to install Mosquitto and PostgreSQL and to stop the Mosquitto service.

### Software

| Software | Needed for | Notes |
| --- | --- | --- |
| Python 3.10 or newer | All options | Tick "Add Python to PATH" when you install it |
| Git | All options | To clone the repo |
| Mosquitto (MQTT broker) | B, C | Default install path `C:\Program Files\mosquitto` |
| PostgreSQL | B, C | Default install path `C:\Program Files\PostgreSQL\<version>`; remember the `postgres` password |
| A web browser | B, C | Dashboard at http://localhost:5000 |
| Supabase account (free plan) | Optional | Only if you move the database to the cloud |
| A plant simulator and a PLC (simulated or real) | Stage 1 simulation only | Your choice. We recommend Factory I/O with Connected Components Workbench (CCW), using either the CCW Micro850 simulator or a real Micro850 PLC for lag-free runs. See [Stage 1: simulation](#stage-1-simulation) |

### Python packages

Install them from the `requirements.txt` file in each folder:

| Folder | Packages |
| --- | --- |
| `cloud/` | `paho-mqtt`, `psycopg2-binary` |
| `dashboard/` | `flask`, `psycopg2-binary`, `openpyxl` |
| `edge/` | `paho-mqtt`, `pymodbus` (3.x) |
| `simulation/tools/` | `pyyaml`, `paho-mqtt`, `psycopg2-binary`, `matplotlib` |
| `simulation/edge/` | `pycomm3`, `opencv-python`, `numpy`, `pyyaml`, `paho-mqtt`, `mss` |
| `cloud_supabase/` | `psycopg2-binary`, `openpyxl` |
| `lab/bridges/` | `pymodbus`, plus `pymycobot`, `opencv-python` and `numpy` on the cell laptop only |

### Hardware (option C only)

- The two-arm wafer cell in the lab: Micro850 PLC, Pro600 cobot, Dobot M1 Pro, conveyor, three sensor stations and the overhead camera.
- The cell laptop running the three bridges in `lab/bridges`.
- Wafers with blue tape (good) or green tape (defect).

### Network

| Connection | Address and port | Needed for |
| --- | --- | --- |
| PLC, Modbus TCP | 192.168.10.10:502 | C. Your PC must be on the cell's 192.168.10.x network (wired into the cell network) |
| MQTT broker | localhost:1883 | B, C |
| PostgreSQL | localhost:5432, or Supabase on port 5432 | B, C. Some networks block outgoing database connections, so test Supabase on the lab network first |
| Dashboard | localhost:5000 | B, C. Only one dashboard can run at a time on this port |

## How to run it

There are three ways to run the project, from easiest to hardest:

| Option | Hardware needed | Section |
| --- | --- | --- |
| A. Sample data only | None | [Sample data](#sample-data) |
| B. Full pipeline with a simulated wafer source | None | [Run the pipeline on Windows](#run-the-pipeline-on-windows) |
| C. Full pipeline on the real cell | The lab cell | [Run on the real cell](#run-on-the-real-cell) |

### Run the pipeline on Windows

You need Python 3.10 or newer, Mosquitto and PostgreSQL. Use four PowerShell windows, each opened in the project folder.

1. **Broker users.** Create the `edge` user, then the second user in a separate file, because `mosquitto_passwd` on Windows fails when it updates an existing file:
   ```
   & "C:\Program Files\mosquitto\mosquitto_passwd.exe" -c broker\passwd edge
   & "C:\Program Files\mosquitto\mosquitto_passwd.exe" -c -b broker\passwd_cloud cloud <password>
   icacls broker\passwd_cloud /reset
   icacls broker\passwd /reset
   Get-Content broker\passwd_cloud | Add-Content broker\passwd
   Remove-Item broker\passwd_cloud
   ```
2. **Broker.** If the Mosquitto Windows service is running, stop it first with `net stop mosquitto` in an administrator PowerShell. Then start the broker from inside the `broker` folder, because `mq.conf` uses relative paths:
   ```
   cd broker
   & "C:\Program Files\mosquitto\mosquitto.exe" -c mq.conf -v
   ```
3. **Database.** Replace `19` with your PostgreSQL version:
   ```
   & "C:\Program Files\PostgreSQL\19\bin\createdb.exe" -U postgres wafer
   & "C:\Program Files\PostgreSQL\19\bin\psql.exe" -U postgres -d wafer -f cloud\schema.sql
   ```
4. **Settings.** Copy `cloud\.env.example` to `cloud\.env` and set `DATABASE_URL` and `MQTT_PASS`. If the database password contains `@`, write it as `%40` in the URL. Never commit `.env`.
5. **Packages.**
   ```
   pip install -r cloud\requirements.txt -r dashboard\requirements.txt -r edge\requirements.txt
   ```
6. **Run.** One window each:
   ```
   cd cloud;     python ingest.py
   cd dashboard; python app.py          # then open http://localhost:5000
   cd edge;      python wafer_sim.py --user edge --password <edge password> --speed 5
   ```
   Add `--burst` to the last command to force defects and trigger the `quality_low` alert.

Ingest currently logs in as the `edge` user, because the `cloud` user's login was rejected on the Windows broker. `cloud/.env.example` is set up accordingly.

### Run on the real cell

The cell owner's PLC serves Modbus TCP on 192.168.10.10:502 (register map in `lab/MbSrvConf.xml`, logic in `lab/sequencer.stf`). `edge/cell_reader.py` only reads. A wafer event is published when the vision verdict counter (Pass_Count blue tape = good, Reject_Count green tape = defect) rises and the Pro 600 has lifted the wafer; run and down time come from the step and Fault registers.

Run on the real cell, from the project root, with the cell's bridges (`lab/bridges`) already running:
```
python edge\cell_reader.py --user edge --password <pw> --ideal-cycle 36 --log logs\run1.csv
python lab\auto_start.py --max 3        # optional: restart the cell for N wafers; omit --max to loop
```
`--log` writes every state change and wafer event to a CSV with UTC and local timestamps. `lab/auto_start.py` only writes the Start coil, when the cell is idle with a wafer on the yellow rack and no fault.

Test without the cell, three windows in the project folder:
```
python lab\plc_sim.py --no-console          # the lab's PLC simulator
python lab\fake_bridges.py                  # stands in for the three robot/vision bridges
python edge\cell_reader.py --sim --dry-run  # prints events; drop --dry-run to publish to MQTT
```

### Cloud database (optional)

To move the database to Supabase, follow [`cloud_supabase/README.md`](cloud_supabase/README.md). No code changes are needed; only `DATABASE_URL` in `cloud\.env` changes.

## Sample data

[`simulation/tools/sample_8h_shift/`](simulation/tools/sample_8h_shift) contains a generated 8-hour shift. Its cycle timing is measured from the simulated line. The stops, slow cycles and defect rate are assumptions added by `simdata.py`, so the OEE figures are illustrative, not measured. Every row is marked `simulated`.

| File | Contents |
| --- | --- |
| `part_events.csv` | One row per part: time, label, confidence, good/defect (1,189 parts) |
| `oee_snapshots.csv` | Availability, performance, quality and OEE every 10 s |
| `stops.csv` | Each stoppage with start, end, duration and reason |
| `alerts.csv` | Alerts raised during the shift |

Generate it yourself, or load it into the database:
```
cd simulation\tools
pip install -r requirements.txt
python simdata.py --hours 8          # writes the CSVs to simdata_out\
python plot_shift.py                 # draws the OEE chart
python simdata.py --hours 8 --db     # loads it into the simcell database
```

## Expected output

**Live dashboard** at http://localhost:5000: OEE with availability, performance and quality, the wafer table, a per-arm summary, and trend and class charts (screenshot at the top of this page).

**Simulated 8-hour shift** (`python plot_shift.py`): 1,189 parts, 8 stops, OEE 74% (Availability 89% × Performance 94% × Quality 89%).

![Simulated 8 h shift](simulation/tools/sample_8h_shift/shift_oee.png)

**Real cell:** about 18 s per wafer transfer and 36 s from wafer to wafer. With `--log`, each wafer is written to a CSV with UTC and local timestamps.

### Export and fault log

The dashboard has an Export menu (xlsx, json, csv, png, jpg, plus the trend and class charts) and a **Fault log** page at http://localhost:5000/faults. The page rebuilds stoppages from the OEE history (down time rising while the PLC is faulted), so it costs the cell nothing. Fault codes are not stored live; they come from `cloud/fault_annotations.json`, which labels known periods, and other stops show "cause not recorded". The same data can be exported offline with `python cloud\export_data.py`, which writes the `exports/` folder (git-ignored).

## Stage 1: simulation

Before the real cell, we tested the same pipeline on a simulated line.

**Which simulator to use is up to you.** Any plant simulator works, as long as the edge script can read the PLC tags. We recommend Factory I/O with Connected Components Workbench (CCW) and a Micro850 PLC, simulated or real, because:
- Factory I/O connects directly to Allen-Bradley PLCs through its Micro800 driver, so there's no extra middleware, and
- the same ladder program runs on either the CCW Micro850 simulator or a real Micro850 PLC.

**Simulated PLC or real PLC.** The simulated PLC in CCW is enough for short test runs, but it lags and can crash on long runs. For reliable, lag-free operation, download the same program to an actual Micro850 PLC and point Factory I/O and the edge script (`plc: ip:` in `simulation/edge/config_sim.yaml`) at its IP address instead.

Our setup ran Factory I/O's Sorting Station scene, controlled by our own ladder program on the Micro850 simulator, with the edge script reading it over EtherNet/IP. See [`simulation/README.md`](simulation/README.md) for the PLC program, the measured timing and how to run it.

## Repository layout

```
broker/           Mosquitto config (mq.conf)
cloud/            ingest.py, schema.sql, export_data.py, fault_annotations.json, .env.example
cloud_supabase/   move the database to Supabase (cloud PostgreSQL)
dashboard/        Flask app: dashboard and fault log pages
edge/             cell_reader.py (real cell), wafer_sim.py (fake source), oee.py
lab/              cell owner's bridges (lab/bridges), auto_start.py, PLC simulator
simulation/       Stage 1: Factory I/O + Micro850 simulator, sample 8 h shift
docs/             architecture diagram, dashboard screenshot, setup photos
```

## Limitations

- The good/defect result comes from the cell's own HSV colour detection (blue or green tape), not from a trained model.
- Fault codes are not stored live. The fault log labels known stops from `cloud/fault_annotations.json`.
- The ideal cycle (36 s) is based on short runs.
- The cell belongs to another student's project and is used with permission. Our code only reads from it; `lab/auto_start.py` writes only the Start coil.
