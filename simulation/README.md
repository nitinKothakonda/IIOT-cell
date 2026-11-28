# Stage 1: simulation (Factory I/O + Micro850 simulator)

Before the real wafer cell, the same IIoT idea was built and tested on a **simulated sorting line**:
Factory I/O's *Sorting Station* scene, controlled by a ladder program on the **CCW Micro850 simulator**.
A Python edge app reads the PLC, inspects every part with a "camera" (screen capture of Factory I/O),
calculates OEE, and sends it over MQTT to a database and a live dashboard.

Everything in this folder is separate from the real cell code: its own config, its own database (`simcell`)
and its own MQTT topics (`mfg598/group3/cell/...`). It can share the broker in `../broker`.

![Simulated 8 h shift](tools/sample_8h_shift/shift_oee.png)

## How it maps to the real cell

| Layer | Stage 1: simulation (this folder) | Stage 2: real wafer cell (repo root) |
|---|---|---|
| Physical | Factory I/O Sorting Station (virtual plant) | Pro600 + M1 Pro arms, conveyor, stations |
| Control | Micro850 **simulator** running our ladder | Micro850 PLC running the cell owner's program |
| Network | **EtherNet/IP** (CIP), read-only, `pycomm3` | **Modbus TCP**, read-only, `pymodbus` |
| Edge | `edge/collector.py`: part counting, screen-capture vision, OEE | `edge/cell_reader.py` |
| Messaging | MQTT, topics `mfg598/group3/cell/{part,oee,status}` | MQTT, topics `mfg598/group3/wafer/...` |
| Storage | PostgreSQL `simcell` | PostgreSQL `wafer` |
| Application | Flask OEE dashboard | Flask OEE dashboard + fault log + export |

What carried over: MQTT with QoS 1, last will and store-and-forward; the ingest + alert pattern; the
OEE definition. What changed: only the physical/edge layers and the PLC protocol.

## What's in here

| Path | What it is |
|---|---|
| `plc/` | CCW project for the Micro850 (open `Group3_simulation.ccwsln`); `Prog1_ladder_export.txt` is the ladder as text |
| `factoryio/Sorting Station.factoryio` | The Factory I/O scene (Micro800 driver) |
| `edge/collector.py` | Edge app: reads the PLC (read-only), counts parts, screen-capture inspection, OEE, MQTT |
| `edge/config_sim.yaml` | Simulator IP, tag names (`Running`, `INT_IN_0`), part colours measured from Factory I/O |
| `edge/plc_link_test.py` | Checks every configured tag can be read from the simulator |
| `edge/vision.py`, `plc.py`, `oee.py` | Camera/screen capture + HSV classifier, PLC link (+ fake PLC), OEE math |
| `tools/measured_run.json` | Timing measured from a recording of the simulation (below) |
| `tools/simdata.py` | Generates hours of simulated data with that measured timing |
| `tools/plot_shift.py` | Charts a generated shift |
| `tools/sample_8h_shift/` | A generated 8 h shift: parts, OEE every 10 s, stops, alerts, chart |
| `cloud/` | `ingest.py` (MQTT → PostgreSQL + alerts), `schema.sql`, `export_csv.py` |
| `dashboard/` | Flask OEE dashboard (Chart.js bundled, works offline) |

## The PLC program (Prog1, ladder)

| Rung | Logic |
|---|---|
| 1 | Run latch: (START `BOOL_IN_1` or `Running`) and STOP `BOOL_IN_3` and E-STOP `BOOL_IN_4` → `Running` |
| 2 | `Running` → entry/exit conveyors, sorter 1–3 belts, start light |
| 3 | not `Running` → stop light |
| 4 | `Running` and not `CYCLE_ACTIVE` → `TON_1` (6 s) → `TP_Emit` (330 ms) → emitter: one part at a time |
| 5 | `Running` and not `TON_Hold.Q` → stop blade up (holds the part) |
| 6 | vision sensor `INT_IN_0` ≠ 0 → `TON_Hold` (1 s) → part type into `Last_Vision`, set `CYCLE_ACTIVE` |
| 7 | (`TON_Hold.Q` and `INT_IN_0` = 0) or `TON_Safe` (8 s) → reset `CYCLE_ACTIVE` |
| 8–10 | `Last_Vision` = 1 / 2 / 3 → sorter 1 / 2 / 3 turns; other part types run to the end bin |

The edge app reads only `Running` (availability) and `INT_IN_0` (one part per 0 → non-zero step).

## Measured from the simulation

A 164 s screen recording of the running simulation (2026-11-24) was analysed frame by frame
(`tools/measured_run.json`):

- one part every **20.2 s** (±0.1 s): the emitter interval, one part in the line at a time
- each part held **~1 s** at the stop blade
- **blue** parts sorted into a chute **~9 s** after entering; **green** parts run to the end bin in **~14 s**
- Factory I/O colours: blue parts are hue 91–94 (cyan), green parts hue 41–46; the blue vision-sensor post
  (hue 102–105) and the emitter's green light (hue 56) are excluded by the configured ranges

## Simulated data (`tools/simdata.py`)

Factory I/O and the CCW simulator lag and eventually crash over long runs, so a full shift was not recorded.
Instead `simdata.py` repeats the **measured** rhythm and adds what a 3-minute recording can't contain:
stops (jams, no material, breaks, maintenance), slow cycles, and green (defect) parts at a chosen rate.
OEE uses the same `edge/oee.py` as the live collector.

Sample 8 h shift (`tools/sample_8h_shift/`, seed 598):
**1189 parts, 8 stops, OEE 74% = Availability 89% × Performance 94% × Quality 89%.**
Check: at 20.2 s/part the line could make 1426 parts in 8 h; 1426 × 0.886 × 0.941 ≈ 1189.

> The cycle timing is measured. The stops, slow-cycle rate and defect rate are **assumptions**
> (`--mtbf-min 45`, `--slow-rate 0.06`, `--defect-rate 0.10`). Every generated row is marked `simulated`,
> and alerts loaded with `--db` start with `[SIM]`.

```powershell
cd simulation\tools
pip install -r requirements.txt
python simdata.py --hours 8                 # CSVs in tools\simdata_out\
python plot_shift.py                        # chart: tools\simdata_out\shift_oee.png
python simdata.py --hours 8 --db            # load into the simcell database (uses ..\cloud\.env)
python simdata.py --mqtt --hours 1 --speed 60   # replay 1 h in 1 min through MQTT -> ingest -> dashboard
```

## Running the live simulation (Windows)

1. **CCW:** open `plc\Group3_simulation.ccwsln`, build, download to the Micro850 simulator and put it in Run.
   Disconnect CCW afterwards: it slows the simulator.
2. **Factory I/O:** open `factoryio\Sorting Station.factoryio`, Micro800 driver connected to the simulator.
   The emitter already makes blue and green raw parts, lids and bases. Fix the camera view and don't move or zoom it afterwards.
3. **Python packages:**
   ```powershell
   cd simulation\edge
   pip install -r requirements.txt
   ```
4. **Link test:** set `plc: ip:` in `config_sim.yaml` to the IP shown in the Micro800 Simulator window, then
   ```powershell
   python plc_link_test.py
   ```
   Every tag must print a value. *"Tag doesn't exist"* means the simulator runs an older download (download
   again) or the variable is local rather than global.
5. **Screen "camera":** pause Factory I/O with a part at the blade, then
   ```powershell
   python collector.py --setup        # drag a tight box on the belt next to the blue post, Enter
   python collector.py --calibrate    # blue part -> blue, green part -> green, empty -> none; q quits
   python collector.py                # preview window: GOOD/DEFECT per part + OEE
   ```
6. **To the database and dashboard:** with the broker from `../broker` running,
   - create the database once: `createdb -U postgres simcell`, then `psql -U postgres -d simcell -f simulation\cloud\schema.sql`
   - copy `cloud\.env.example` to `cloud\.env` and fill it in
   - set `mqtt: enabled: true` and the edge password in `config_sim.yaml`
   - one PowerShell window each:
     ```powershell
     cd simulation\cloud;     python ingest.py
     cd simulation\dashboard; python app.py          # http://localhost:5000 (stop the wafer dashboard first, same port)
     cd simulation\edge;      python collector.py
     ```

Without Factory I/O, `python collector.py --fake` runs everything against a simulated PLC and test images.

## Limitations
- Colour classification by HSV thresholds, not a trained model.
- Part counting uses the vision sensor value `INT_IN_0`; it works because the ladder releases one part at a time.
- The live run was checked against the simulator only in short runs; the link test with `INT_IN_0` should be
  repeated after a fresh download (an earlier attempt reported `Running` missing, most likely an older download).
- Long simulator runs are unstable, which is why the long-run data is generated from measured timing.
