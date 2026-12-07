#!/usr/bin/env python3
"""Render sample frames (and the pressed strips) without HA or LLSS.

usage: PYTHONPATH=src python scripts/preview.py [out_dir]
"""
import sys
import time
from datetime import datetime
from pathlib import Path

from hass_hlss import home
from hass_hlss.render import floorplan as fp
from hass_hlss.screen import ALL_PRESSED, build_frame, render_view

out = Path(sys.argv[1] if len(sys.argv) > 1 else "out")
out.mkdir(parents=True, exist_ok=True)
states = {e: "21.37" for e in home.SENSOR_ENTITIES} | {e: "62" for e in home.SENSOR_ENTITIES if "humid" in e}
states |= {home.KEYS[0][1]: "on", home.KEYS[4][1]: "on"}
now = datetime(2026, 12, 5, 14, 37)
for name, v in [("online", home.view(states, now)), ("offline", home.view({}, now, online=False))]:
    t = time.perf_counter()
    f = build_frame(v, home.HOME, 50, 50)
    print(f"{name}: {(time.perf_counter() - t) * 1000:.0f} ms, {len(f.png)} B")
    (out / f"{name}.png").write_bytes(f.png)
    render_view(v).resize((fp.W * 2, fp.H * 2), 0).save(out / f"{name}@2x.png")
render_view(home.view(states, now), home.HOME, ALL_PRESSED).save(out / "pressed.png")
states |= {"switch.tv_sala": "on", "switch.pc_gui": "off"}
for room in home.ROOMS:
    t = time.perf_counter()
    f = build_frame(home.view(states, now), room, 50, 50)
    print(f"room {room}: {(time.perf_counter() - t) * 1000:.0f} ms, {len(f.png)} B")
    (out / f"room_{room}.png").write_bytes(f.png)
render_view(home.view(states, now), "sala", ALL_PRESSED).save(out / "room_pressed.png")
print("keys:", [f"BTN_{i + 1}={n}" for i, (n, _) in enumerate(home.KEYS)])
