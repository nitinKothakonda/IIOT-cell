"""Step 1: check every tag in the config can be read from the PLC (or the CCW simulator). Read-only.

  python plc_link_test.py                           uses config_sim.yaml
  python plc_link_test.py config_sim.yaml 127.0.0.1 override the IP
"""
import sys
from pathlib import Path

import yaml
from pycomm3 import LogixDriver

here = Path(__file__).parent
args = sys.argv[1:]
cfg_file = args.pop(0) if args and args[0].endswith((".yaml", ".yml")) else "config_sim.yaml"
cfg = yaml.safe_load((here / cfg_file).read_text())
ip = args[0] if args else cfg["plc"]["ip"]
print(f"Connecting to {ip} ({cfg_file}) ...")
ok = True
with LogixDriver(ip, init_tags=False) as plc:
    print("PLC:", plc.info.get("product_name"), "| firmware", plc.info.get("revision"))
    for role, tag in cfg["tags"].items():
        if not tag:
            print(f"  {role:13} (not set)")
            continue
        r = plc.read(tag)
        ok &= r.error is None
        print(f"  {role:13} {tag:20} -> {r.value if r.error is None else 'ERROR: ' + str(r.error)}")
print("\nAll good. Next: python collector.py" + (f" --config {cfg_file}" if cfg_file != "config_sim.yaml" else "")
      if ok else "\nSome tags failed. They must be GLOBAL variables in CCW, spelled exactly the same.")
