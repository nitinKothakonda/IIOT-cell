"""Edge collector for the existing lab cell: reads the PLC (read-only), optionally inspects
each part with a camera, calculates OEE and publishes everything over MQTT.

  python plc_link_test.py           1. check the tags in config.yaml can be read
  python collector.py               2. run (Ctrl+C to stop)
  python collector.py --fake        run with a simulated cell, no hardware

  With a camera (camera: enabled: true):
  python collector.py --setup       draw the inspection box around the part at the sensor
  python collector.py --calibrate   read the HSV colour of each part type for config.yaml
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import ssl
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import yaml

from oee import compute
from plc import FakePlc, Plc

HERE = Path(__file__).resolve().parent


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


# ---------- camera helpers (only imported when the camera is used) ----------

class TestCamera:
    """Synthetic part images for --fake, drawn in the colours of the configured classes."""

    def __init__(self, classes: dict):
        import cv2
        import numpy as np

        self.cv2, self.np, self.rng = cv2, np, np.random.default_rng(0)
        self.colours = {}
        for name, c in classes.items():
            hsv = np.uint8([[[sum(c["h"]) // 2, sum(c["s"]) // 2, sum(c["v"]) // 2]]])
            self.colours[name] = tuple(int(x) for x in cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)[0, 0])
        self.names = list(self.colours)
        good = [n for n in self.names if classes[n].get("good")]
        self.p = [(0.85 / len(good)) if n in good else (0.15 / max(1, len(self.names) - len(good)))
                  for n in self.names]
        self.p = [x / sum(self.p) for x in self.p]

    def grab(self):
        img = self.np.full((120, 160, 3), 25, self.np.uint8)
        name = self.rng.choice(self.names, p=self.p)
        self.cv2.rectangle(img, (50, 35), (110, 95), self.colours[name], -1)
        return img


def open_camera(cfg, fake=False, roi=True):
    from vision import Camera

    if fake:
        return TestCamera(cfg["classes"])
    c = cfg["camera"]
    if roi and not c.get("roi"):
        raise SystemExit("No inspection box yet. Run:  python collector.py --setup")
    return Camera(c.get("source", "webcam"), c.get("roi") if roi else None, c.get("webcam_index", 0))


def setup_roi(cfg, cfg_path: Path):
    import cv2

    frame = open_camera(cfg, roi=False).full_frame()
    print("Put a part where it sits when the sensor triggers (Factory I/O: pause with the part there).\n"
          "Drag a box round it, press Enter.")
    roi = cv2.selectROI("Draw the inspection box", frame, showCrosshair=True)
    cv2.destroyAllWindows()
    if roi[2] and roi[3]:
        text = re.sub(r"^(\s*roi:)[^#\n]*", rf"\1 [{roi[0]}, {roi[1]}, {roi[2]}, {roi[3]}]   ",
                      cfg_path.read_text(), count=1, flags=re.M)
        cfg_path.write_text(text)
        print(f"Saved inspection box {list(map(int, roi))}.")


def calibrate(cfg):
    import cv2
    from vision import annotate, classify, hsv_stats

    cam, last = open_camera(cfg), 0.0
    print("Hold one part in the box. Copy its H/S/V range into classes: in config.yaml. q quits.")
    while True:
        img = cam.grab()
        label, conf = classify(img, cfg["classes"], cfg["vision"]["min_fraction"])
        if time.time() - last > 1:
            last = time.time()
            print(f"{hsv_stats(img)}   -> {label} ({conf:.0%})")
        cv2.imshow("Calibrate (q quits)", annotate(img, label, conf, "CAL", []))
        if cv2.waitKey(30) & 0xFF == ord("q"):
            break


# ---------- MQTT ----------

def make_mqtt(cfg, prefix):
    m = cfg.get("mqtt", {})
    if not m.get("enabled"):
        return None
    import paho.mqtt.client as mqtt

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"mfg598-edge-{int(time.time())}")
    if m.get("username"):
        c.username_pw_set(m["username"], m.get("password", ""))
    if m.get("tls", False):
        c.tls_set(tls_version=ssl.PROTOCOL_TLS_CLIENT)
    c.will_set(f"{prefix}/status", json.dumps({"online": False}), qos=1, retain=True)
    c.connect(m["host"], int(m.get("port", 1883)))
    c.loop_start()
    c.publish(f"{prefix}/status", json.dumps({"online": True, "time": now_iso()}), qos=1, retain=True)
    return c


# ---------- main loop ----------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(HERE / "config_sim.yaml"))
    ap.add_argument("--fake", action="store_true", help="simulated cell, no hardware")
    ap.add_argument("--setup", action="store_true")
    ap.add_argument("--calibrate", action="store_true")
    ap.add_argument("--seconds", type=float, default=0, help="stop after this long (0 = run until Ctrl+C)")
    ap.add_argument("--headless", action="store_true", help="no camera preview window")
    args = ap.parse_args()

    cfg_path = Path(args.config)
    cfg = yaml.safe_load(cfg_path.read_text())
    if args.setup:
        return setup_roi(cfg, cfg_path)
    if args.calibrate:
        return calibrate(cfg)

    tm = {k: (v or "") for k, v in cfg["tags"].items()}
    tags = [v for v in tm.values() if v]
    if not tm["part_count"] and not tm["part_sensor"]:
        raise SystemExit("Set tags: part_count or tags: part_sensor in config.yaml.")
    use_cam = bool(cfg["camera"].get("enabled"))
    cam = open_camera(cfg, fake=args.fake) if use_cam else None
    classes, vis = cfg["classes"], cfg["vision"]
    good_classes = {n for n, c in classes.items() if c.get("good")}

    prefix = cfg["mqtt"].get("topic_prefix", "mfg598/group3/cell")
    mqtt = make_mqtt(cfg, prefix)

    log_path = HERE / "parts_log.csv"
    new_log = not log_path.exists()
    log = open(log_path, "a", newline="")
    writer = csv.writer(log)
    if new_log:
        writer.writerow(["time", "label", "confidence", "result"])
    shots = HERE / "captures"
    if use_cam:
        shots.mkdir(exist_ok=True)

    plc = FakePlc(tag_map=tm) if args.fake else Plc(cfg["plc"]["ip"])
    run_s = down_s = 0.0
    parts = rejects = 0
    base = {}                      # counter values when the collector started
    invert = bool(cfg["plc"].get("part_sensor_invert", False))
    last_sensor = None              # first reading only sets the baseline, never counts
    pending: list[float] = []      # camera grabs waiting for their delay
    stats: dict = {}
    last = {"img": None, "label": "none", "conf": 0.0, "verdict": "WAITING"}   # for the preview
    show = use_cam and not args.headless
    started = last_t = time.time()
    last_pub = 0.0

    def part_event(label="part", conf=None, result="counted"):
        writer.writerow([datetime.now().isoformat(timespec="seconds"), label, conf, result])
        log.flush()
        if mqtt:
            mqtt.publish(f"{prefix}/part", json.dumps(
                {"time": now_iso(), "label": label, "confidence": conf, "result": result}), qos=1)

    with plc:
        print(f"Reading {'simulated cell' if args.fake else 'PLC at ' + cfg['plc']['ip']}: {', '.join(tags)}")
        try:
            while True:
                v = plc.read(tags)
                now = time.time()
                running = bool(v[tm["running"]]) if tm["running"] else True
                if running:
                    run_s += now - last_t
                else:
                    down_s += now - last_t
                last_t = now

                # --- count parts ---
                new_parts = 0
                if tm["part_count"]:
                    cnt = int(v[tm["part_count"]])
                    base.setdefault("p", cnt)
                    if cnt < base["p"] + parts:            # PLC counter was reset
                        base["p"] = cnt - parts
                    new_parts = cnt - base["p"] - parts
                else:
                    s = bool(v[tm["part_sensor"]]) != invert   # invert: beam sensors are TRUE when clear
                    new_parts = int(s and last_sensor is False)  # rising edge = one part
                    last_sensor = s
                parts += new_parts

                if tm["reject_count"]:
                    rc = int(v[tm["reject_count"]])
                    base.setdefault("r", rc)
                    if rc < base["r"] + rejects:
                        base["r"] = rc - rejects
                    rejects = rc - base["r"]

                # --- each new part: camera verdict or just a count ---
                for _ in range(new_parts):
                    if use_cam:
                        pending.append(now + cfg["camera"].get("delay_s", 0.3))
                    else:
                        part_event()
                while pending and now >= pending[0]:
                    pending.pop(0)
                    from vision import classify
                    import cv2

                    frames = [cam.grab() for _ in range(int(vis.get("votes", 3)))]
                    votes = [classify(f, classes, vis["min_fraction"]) for f in frames]
                    label = Counter(x[0] for x in votes).most_common(1)[0][0]
                    conf = max(c for l, c in votes if l == label)
                    result = "good" if label in good_classes else "defect"
                    if not tm["reject_count"] and result == "defect":
                        rejects += 1
                    cv2.imwrite(str(shots / f"{datetime.now():%Y%m%d-%H%M%S-%f}_{label}.png"), frames[-1])
                    part_event(label, conf, result)
                    print(f"{datetime.now():%H:%M:%S}  {result.upper():6} {label} ({conf:.0%})")
                    last.update(img=frames[-1], label=label, conf=conf, verdict=result.upper(), t=now)

                # --- OEE ---
                if now - last_pub >= cfg["oee"]["publish_every_s"]:
                    last_pub = now
                    stats = compute(int(run_s), int(down_s), parts, parts - rejects, cfg["oee"]["ideal_cycle_s"])
                    stats["running"] = running
                    if tm["fault"]:
                        stats["fault"] = bool(v[tm["fault"]])
                    if mqtt:
                        mqtt.publish(f"{prefix}/oee", json.dumps({"time": now_iso(), **stats}), qos=1)
                    print(f"OEE {stats['oee']:.0%}  A {stats['availability']:.0%}  P {stats['performance']:.0%}  "
                          f"Q {stats['quality']:.0%}  | parts {parts}  rejects {rejects}  "
                          f"{'RUNNING' if running else 'STOPPED'}", end="\r", flush=True)

                # --- live preview: camera view, last verdict, OEE ---
                if show:
                    import cv2
                    from vision import annotate

                    # show the inspected part for 2 s, then the live camera
                    hold = last["img"] is not None and (args.fake or now - last.get("t", 0) < 2)
                    img = last["img"] if hold else cam.grab()
                    lines = [f"OEE {stats.get('oee', 0):.0%}   A {stats.get('availability', 0):.0%}   "
                             f"P {stats.get('performance', 0):.0%}   Q {stats.get('quality', 0):.0%}",
                             f"Parts {parts}   rejects {rejects}   {'RUNNING' if running else 'STOPPED'}"]
                    cv2.imshow("MFG598 cell: vision + OEE (q quits)",
                               annotate(img, last["label"], last["conf"], last["verdict"], lines))
                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        break

                if args.seconds and now - started > args.seconds:
                    break
                time.sleep(cfg["plc"]["poll_s"])
        except KeyboardInterrupt:
            pass

    if mqtt:
        mqtt.publish(f"{prefix}/status", json.dumps({"online": False, "time": now_iso()}), qos=1, retain=True)
        time.sleep(0.5)
        mqtt.loop_stop()
    log.close()
    print("\nFinal:", json.dumps(stats))


if __name__ == "__main__":
    main()
