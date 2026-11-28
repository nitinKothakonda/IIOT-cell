"""Generate simulated production data for the Factory I/O sorting line, without running Factory I/O for hours.

The timing comes from a recorded run of the real simulation (Factory I/O "Sorting Station" + Micro850
simulator, recording 2026-11-24, 164 s, 8 parts). See measured_run.json:
  - one part every 20.2 s (sd 0.1 s): the emitter interval, one part in the line at a time
  - part held at the stop blade ~1 s
  - blue parts reach their chute ~8-10 s after entering; green parts ride to the end in ~14 s
On top of that steady rhythm the generator adds what a real shift has and a 3-minute recording doesn't:
  - stops (jam, material shortage, operator break, maintenance)  -> Availability
  - slow cycles / micro-stops                                     -> Performance
  - defects (green parts) at a chosen rate                        -> Quality
Everything is random but repeatable (--seed). All output is SIMULATED and labelled as such.

  python simdata.py --hours 8                         CSV files in tools/simdata_out/
  python simdata.py --hours 8 --db                    also fill the database (uses cloud/.env DATABASE_URL)
  python simdata.py --hours 1 --mqtt --speed 60       replay through MQTT: 1 h of line time in 1 minute,
                                                      the live pipeline (ingest, alerts, dashboard) runs on it
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "edge"))
from oee import compute  # noqa: E402  same OEE math as the live collector

# ---- measured from the recording (see measured_run.json) ----
CYCLE_S = 20.2           # time between parts
CYCLE_SD = 0.1
TRAVEL_S = {"blue": 9.0, "green": 13.75}   # entry -> sorted
HOLD_S = 1.0

STOP_REASONS = [("jam at stop blade", 0.35, (60, 240)),
                ("no material at emitter", 0.25, (120, 420)),
                ("operator break", 0.25, (300, 900)),
                ("sorter maintenance", 0.15, (600, 1500))]


def load_env():
    for env in (HERE.parent / "cloud" / ".env", HERE / ".env"):
        if env.exists():
            for line in env.read_text().splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())


def pick_reason(rng):
    r, acc = rng.random(), 0.0
    for name, p, rng_s in STOP_REASONS:
        acc += p
        if r <= acc:
            return name, rng.uniform(*rng_s)
    name, _, rng_s = STOP_REASONS[-1]
    return name, rng.uniform(*rng_s)


def generate(args):
    """Yields events in time order: ('part', dict) / ('oee', dict) / ('stop', dict) / ('alert', dict)."""
    rng = random.Random(args.seed)
    start = args.start
    end_s = args.hours * 3600
    t = 0.0                    # seconds since shift start
    run_s = down_s = 0.0
    parts = good = 0
    next_stop = rng.expovariate(1 / (args.mtbf_min * 60))
    next_snap = 0.0
    running = True
    alerts_open = {}

    def ts(sec):
        return (start + timedelta(seconds=sec)).isoformat(timespec="milliseconds")

    def snapshot(sec):
        s = compute(int(run_s), int(down_s), parts, good, args.ideal_cycle_s)
        s.update(time=ts(sec), running=running, simulated=True)
        return s

    while t < end_s:
        # --- stop?
        if run_s >= next_stop:
            reason, dur = pick_reason(rng)
            dur = min(dur, end_s - t)
            running = False
            yield "stop", {"start": ts(t), "end": ts(t + dur), "duration_s": round(dur), "reason": reason}
            stop_end = t + dur
            raised = False
            while t < stop_end:                      # snapshots while stopped
                if t >= next_snap:
                    yield "oee", snapshot(t)
                    next_snap += args.snapshot_s
                if not raised and t - (stop_end - dur) > 60:
                    alerts_open["stopped"] = {"kind": "stopped", "ts": ts(t),
                                              "message": f"Cell stopped for more than 60 s ({reason})"}
                    raised = True
                step = min(args.snapshot_s, stop_end - t)
                t += step
                down_s += step
            if raised:
                yield "alert", {**alerts_open.pop("stopped"), "cleared": ts(t)}
            running = True
            next_stop = run_s + rng.expovariate(1 / (args.mtbf_min * 60))
            continue

        # --- one part cycle (measured rhythm, plus the occasional slow cycle)
        cycle = rng.gauss(CYCLE_S, CYCLE_SD)
        if rng.random() < args.slow_rate:
            cycle += rng.uniform(5, 40)              # micro-stop: still "running" but slow
        colour = "green" if rng.random() < args.defect_rate else "blue"
        result = "defect" if colour == "green" else "good"
        conf = round(rng.uniform(0.86, 0.99), 3)
        if rng.random() < args.misread_rate:         # the camera occasionally gets it wrong
            colour, result = ("green", "defect") if result == "good" else ("blue", "good")
        sorted_at = t + TRAVEL_S["green" if result == "defect" else "blue"]

        # snapshots during the cycle
        cyc_end = t + cycle
        while next_snap <= min(cyc_end, end_s):
            run_s += next_snap - t
            t = next_snap
            yield "oee", snapshot(t)
            next_snap += args.snapshot_s
        run_s += min(cyc_end, end_s) - t
        t = min(cyc_end, end_s)
        if sorted_at <= end_s:
            parts += 1
            good += result == "good"
            yield "part", {"time": ts(sorted_at), "label": colour, "confidence": conf, "result": result,
                           "simulated": True}
            q = good / parts
            if parts >= 5 and q < 0.6 and "quality_low" not in alerts_open:
                alerts_open["quality_low"] = {"kind": "quality_low", "ts": ts(sorted_at),
                                              "message": f"Quality {q:.0%} is below 60%"}
            elif q >= 0.6 and "quality_low" in alerts_open:
                yield "alert", {**alerts_open.pop("quality_low"), "cleared": ts(sorted_at)}
    for a in alerts_open.values():
        yield "alert", {**a, "cleared": None}
    yield "oee", snapshot(end_s)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hours", type=float, default=8, help="length of the simulated shift")
    ap.add_argument("--start", default=None, help="shift start, e.g. 2026-11-30T08:00 (default: now - hours)")
    ap.add_argument("--seed", type=int, default=598)
    ap.add_argument("--defect-rate", type=float, default=0.10, help="share of green (defect) parts")
    ap.add_argument("--misread-rate", type=float, default=0.01, help="camera wrong-verdict rate")
    ap.add_argument("--mtbf-min", type=float, default=45, help="average running minutes between stops")
    ap.add_argument("--slow-rate", type=float, default=0.06, help="share of cycles with a micro-stop")
    ap.add_argument("--ideal-cycle-s", type=float, default=CYCLE_S, help="fastest cycle (measured 20.2 s)")
    ap.add_argument("--snapshot-s", type=float, default=10, help="OEE snapshot interval in the output")
    ap.add_argument("--out", default=str(HERE / "simdata_out"))
    ap.add_argument("--db", action="store_true", help="insert into the database (cloud/.env DATABASE_URL)")
    ap.add_argument("--cell", default="sim", help="cell name in the database, keeps it apart from live data")
    ap.add_argument("--mqtt", action="store_true", help="replay through MQTT instead of writing files")
    ap.add_argument("--speed", type=float, default=60, help="replay speed for --mqtt (60 = 1 h in 1 min)")
    ap.add_argument("--config", default=str(HERE.parent / "edge" / "config_sim.yaml"),
                    help="MQTT settings for --mqtt are taken from this collector config")
    args = ap.parse_args()

    if args.start:
        args.start = datetime.fromisoformat(args.start).astimezone(timezone.utc)
    else:
        args.start = (datetime.now(timezone.utc) - timedelta(hours=args.hours)).replace(microsecond=0)
    if args.mqtt:
        args.start = datetime.now(timezone.utc)
        return replay(args)

    events = list(generate(args))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tables = {"part_events": [], "oee_snapshots": [], "stops": [], "alerts": []}
    for kind, e in events:
        tables[{"part": "part_events", "oee": "oee_snapshots", "stop": "stops", "alert": "alerts"}[kind]].append(e)
    for name, rows in tables.items():
        with open(out / f"{name}.csv", "w", newline="") as f:
            if rows:
                w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                w.writeheader()
                w.writerows(rows)
    final = tables["oee_snapshots"][-1]
    print(f"SIMULATED {args.hours} h shift from {args.start:%Y-%m-%d %H:%M} UTC (seed {args.seed})")
    print(f"  parts {final['parts']}  good {final['good']}  reject {final['reject']}  stops {len(tables['stops'])}")
    print(f"  OEE {final['oee']:.1%} = A {final['availability']:.1%} x P {final['performance']:.1%} "
          f"x Q {final['quality']:.1%}")
    print(f"  CSVs in {out}")
    if args.db:
        to_db(args, tables)


def to_db(args, tables):
    import psycopg2

    load_env()
    with psycopg2.connect(os.environ["DATABASE_URL"]) as db, db.cursor() as cur:
        cur.execute("delete from part_events where cell=%s", (args.cell,))
        cur.execute("delete from oee_snapshots where cell=%s", (args.cell,))
        cur.execute("delete from alerts where cell=%s", (args.cell,))
        cur.executemany("insert into part_events (cell, ts, label, confidence, result) values (%s,%s,%s,%s,%s)",
                        [(args.cell, p["time"], p["label"], p["confidence"], p["result"]) for p in tables["part_events"]])
        cur.executemany("""insert into oee_snapshots (cell, ts, availability, performance, quality, oee,
                           run_s, down_s, parts, good, reject, running) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        [(args.cell, s["time"], s["availability"], s["performance"], s["quality"], s["oee"],
                          s["run_s"], s["down_s"], s["parts"], s["good"], s["reject"], s["running"])
                         for s in tables["oee_snapshots"]])
        cur.executemany("insert into alerts (cell, ts, kind, message, cleared) values (%s,%s,%s,%s,%s)",
                        [(args.cell, a["ts"], a["kind"], "[SIM] " + a["message"], a["cleared"]) for a in tables["alerts"]])
    print(f"  Inserted into the database as cell '{args.cell}' (old '{args.cell}' rows replaced)")


def replay(args):
    """Publish the events in (sped-up) real time, exactly like collector.py would."""
    import paho.mqtt.client as mqtt
    import yaml

    load_env()
    cfg = yaml.safe_load(Path(args.config).read_text())["mqtt"]
    prefix = cfg.get("topic_prefix", "mfg598/group3/cell")
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="mfg598-sim-replay")
    if cfg.get("username"):
        c.username_pw_set(cfg["username"], cfg.get("password", ""))
    c.will_set(f"{prefix}/status", json.dumps({"online": False}), qos=1, retain=True)
    c.connect(cfg.get("host", "localhost"), int(cfg.get("port", 1883)))
    c.loop_start()
    c.publish(f"{prefix}/status", json.dumps({"online": True}), qos=1, retain=True)
    args.snapshot_s = 2 * args.speed / 60 if args.speed > 30 else 2   # ~2 s of wall time between snapshots
    t0 = time.time()
    print(f"Replaying {args.hours} h of SIMULATED line time at {args.speed:g}x "
          f"(~{args.hours * 60 / args.speed:.1f} min) to {prefix}/ ... Ctrl+C stops")
    try:
        for kind, e in generate(args):
            if kind in ("stop", "alert"):
                if kind == "stop":
                    print(f"  stop: {e['reason']} ({e['duration_s']} s of line time)")
                continue                                  # alerts come from ingest, as in live use
            sim_s = (datetime.fromisoformat(e["time"]) - args.start).total_seconds()
            wait = t0 + sim_s / args.speed - time.time()
            if wait > 0:
                time.sleep(wait)
            c.publish(f"{prefix}/{kind}", json.dumps(e), qos=1)
            if kind == "part":
                print(f"  {e['time'][11:19]}  {e['result']:6} {e['label']}")
    except KeyboardInterrupt:
        pass
    c.publish(f"{prefix}/status", json.dumps({"online": False}), qos=1, retain=True)
    time.sleep(0.5)
    c.loop_stop()


if __name__ == "__main__":
    main()
