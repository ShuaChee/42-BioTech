#!/usr/bin/env python3
"""
42 BioTech / BioScan-1 — laptop tool for the bioscan_cam firmware.

  python bioscan_tool.py status                 all camera settings + photo counter + free space
  python bioscan_tool.py set aec_value 300      change one setting (live, not saved)
  python bioscan_tool.py calibrate [230]        fix white balance, find exposure so the brightest
                                                COLOUR CHANNEL in the brightest part of the dish is
                                                ~230 of 255, then save to the card
  python bioscan_tool.py save                   save current settings to /bioscan.cfg on the card
  python bioscan_tool.py shoot                  take a photo to the card now
  python bioscan_tool.py set light 1            backlight on (0 = off)
  python bioscan_tool.py pull [folder]          download new photos + log.csv (default ./scans)

Needs: pip install requests pillow numpy
"""
import json
import sys
import time
from io import BytesIO
from pathlib import Path

import numpy as np
import requests
from PIL import Image

CAM_IP = "192.168.0.15"          # <-- camera IP (Serial Monitor shows it at boot)
BASE = f"http://{CAM_IP}"
TIMEOUT = 30


def get(path, **params):
    r = requests.get(BASE + path, params=params, timeout=TIMEOUT)
    r.raise_for_status()
    return r


def set_var(var, val):
    return get("/control", var=var, val=val).text


def frame_rgb():
    img = Image.open(BytesIO(get("/capture").content)).convert("RGB")
    return np.asarray(img, dtype=float)


def bright_level(rgb):
    """Brightness of the brightest part of the picture (the dish) in the brightest colour channel,
    ignoring single hot pixels, and % of pixels clipped in ANY channel.
    Per channel, not grey: on amber agar the white balance boosts blue, and a grey target let the
    blue channel clip on 42 % of the window (2026-12-13, frame 000038)."""
    level = max(float(np.percentile(rgb[..., i], 99.5)) for i in range(3))
    clipped = float((rgb >= 250).any(axis=2).mean() * 100)
    return level, clipped


def cmd_calibrate(target=230.0):
    st = get("/status").json()
    if st.get("shot_framesize") != st.get("framesize"):
        print("live video size differs from photo size, switching back for calibration")
        set_var("framesize", st["shot_framesize"])

    set_var("light", 1)           # keep the backlight on during calibration
    time.sleep(2)
    print("1/3 white balance: auto for 5 s, then frozen")
    set_var("awb", 1)
    time.sleep(5)
    set_var("awb", 0)

    print("2/3 exposure: auto gain off, searching exposure value")
    for var, val in (("aec", 0), ("aec2", 0), ("agc", 0), ("agc_gain", 0)):
        set_var(var, val)
    lo, hi = 1, 1200
    best = None
    for _ in range(11):
        mid = (lo + hi) // 2
        set_var("aec_value", mid)
        time.sleep(0.5)
        level, clipped = bright_level(frame_rgb())
        print(f"   aec_value={mid:5d}  bright={level:6.1f}  clipped={clipped:5.2f}%")
        if best is None or abs(level - target) < abs(best[1] - target):
            best = (mid, level, clipped)
        if level > target:
            hi = mid - 1
        else:
            lo = mid + 1
        if lo > hi:
            break
    set_var("aec_value", best[0])
    print(f"   chosen aec_value={best[0]} (bright {best[1]:.0f}, clipped {best[2]:.2f}%)")

    print("3/3 saving to the card")
    print("  ", get("/save").text)
    set_var("light", 0)


def cmd_pull(folder="scans"):
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    lines = [l for l in get("/list").text.splitlines() if l.strip()]
    new = 0
    for line in lines:
        name, size = line.rsplit(",", 1)
        local = out / Path(name).name
        if local.exists() and local.stat().st_size == int(size):
            continue
        # the camera does not decode %2F in the query, so the name goes in as-is
        r = requests.get(f"{BASE}/file?name={name}", timeout=TIMEOUT)
        r.raise_for_status()
        local.write_bytes(r.content)
        new += 1
        print("got", local.name)
    (out / "log.csv").write_bytes(get("/log").content)
    print(f"{new} new photos, {len(lines)} on the card, log.csv updated -> {out}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        print(__doc__)
    elif a[0] == "status":
        print(json.dumps(get("/status").json(), indent=2))
    elif a[0] == "set" and len(a) == 3:
        print(set_var(a[1], a[2]))
    elif a[0] == "calibrate":
        cmd_calibrate(float(a[1]) if len(a) > 1 else 230.0)
    elif a[0] == "save":
        print(get("/save").text)
    elif a[0] == "shoot":
        print(get("/shoot").text)
    elif a[0] == "pull":
        cmd_pull(a[1] if len(a) > 1 else "scans")
    else:
        print(__doc__)
