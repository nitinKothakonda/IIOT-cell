"""Read-only link to the cell's existing Micro800 over EtherNet/IP (pycomm3).

Only GLOBAL variables in the CCW program can be read from outside the PLC.
Nothing here writes to the PLC.
"""
from __future__ import annotations

import random
import time


class Plc:
    def __init__(self, ip: str):
        from pycomm3 import LogixDriver

        self.ip = ip
        self.drv = LogixDriver(ip, init_tags=False)

    def __enter__(self):
        self.drv.open()
        return self

    def __exit__(self, *exc):
        self.drv.close()

    def read(self, tags: list[str]) -> dict:
        out = {}
        for t in tags:                    # one at a time: Micro800 is unreliable with multi-tag reads
            r = self.drv.read(t)
            if r.error:
                raise RuntimeError(f"Read {t} failed: {r.error}")
            out[t] = r.value
        return out


class FakePlc:
    """Pretends to be the cell: runs, stops now and then, parts pass the sensor every few seconds."""

    def __init__(self, ip: str = "fake", tag_map: dict | None = None, cycle_s: float = 6.0):
        self.m = tag_map or {}
        self.cycle_s = cycle_s
        self.running, self.sensor = True, False
        self.parts = self.rejects = 0
        self.next_part = time.time() + 2
        self.sensor_off = 0.0
        self.next_toggle = time.time() + random.uniform(40, 70)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def _step(self):
        now = time.time()
        if now >= self.next_toggle:                       # occasional stop for availability
            self.running = not self.running
            self.next_toggle = now + (random.uniform(8, 15) if not self.running else random.uniform(40, 70))
            self.next_part = max(self.next_part, now + 2)
        if self.running and now >= self.next_part:
            self.sensor, self.sensor_off = True, now + 0.6
            self.parts += 1
            self.rejects += random.random() < 0.15
            self.next_part = now + self.cycle_s * random.uniform(0.9, 1.5)
        if self.sensor and now >= self.sensor_off:
            self.sensor = False

    def read(self, tags: list[str]) -> dict:
        self._step()
        vals = {"running": self.running, "part_sensor": self.sensor,
                "part_count": self.parts, "reject_count": self.rejects, "fault": False}
        rev = {v: k for k, v in self.m.items() if v}
        return {t: vals.get(rev.get(t, ""), 0) for t in tags}
