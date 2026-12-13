#!/usr/bin/env python3
"""
Synthetic BioScan-1 series for testing analyze.py.

Deliberately NOT from the same family as the analysis (lesson of the 2026-12-13 review):
  - background = a REAL reference photo (real lighting, real blurred window edge, real noise),
    not the a + b*r^2 model that analyze.py fits;
  - the colony is an irregular blob (wavy edge) with a soft edge and uneven darkening,
    not an ideal uniform disk;
  - a second object ("contaminant") appears later and outgrows the colony, to test tracking;
  - times come from a log.csv in UTC epoch and the series crosses the 2026-10-25 change to winter time.

Ground truth (truth.csv): true colony area/radius in px, measured on the blob mask BEFORE blur and
darkening, i.e. independent of the detection threshold.

  python gen_synthetic.py OUT_DIR [--ref ../runs/EXP-2026-BS0_test-nonsterile/ref_000039.jpg]
"""
import argparse
import csv
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

HERE = Path(__file__).resolve().parent
DEFAULT_REF = HERE.parent / "runs" / "EXP-2026-BS0_test-nonsterile" / "ref_000039.jpg"


def blob(shape, cx, cy, r, seed, wobble=0.12):
    """Irregular blob: radius modulated by a few random harmonics."""
    rng = np.random.default_rng(seed)
    h, w = shape
    yy, xx = np.mgrid[0:h, 0:w]
    ang = np.arctan2(yy - cy, xx - cx)
    rad = np.hypot(xx - cx, yy - cy)
    mod = np.ones_like(ang)
    for k in (3, 5, 7):
        mod += wobble / k * 3 * np.sin(k * ang + rng.uniform(0, 2 * np.pi))
    return rad < r * mod


def make(out, ref=DEFAULT_REF, n=10, step_min=30, seed=1, merge=False):
    """merge=False: contaminant outgrows the colony but stays separate; True: they grow into each other."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    base = np.asarray(Image.open(ref).convert("RGB"), dtype=np.float32)
    h, w, _ = base.shape
    rng = np.random.default_rng(seed)
    # colony centre: a bit off the window centre; contaminant: elsewhere
    gray = base.mean(axis=2)
    ys, xs = np.nonzero(gray > np.percentile(gray, 60))
    wcx, wcy = xs.mean(), ys.mean()
    if merge:
        col, con = (wcx + 40, wcy - 30), (wcx - 230, wcy + 180)
    else:
        col, con = (wcx + 150, wcy - 120), (wcx - 200, wcy + 170)
    t0 = datetime(2026, 10, 24, 22, 0, tzinfo=timezone.utc)     # 01:00 Kyiv; change at 01:00 UTC 25.10
    tex = ndi.gaussian_filter(rng.normal(0, 1, (h, w)), 4)       # uneven mycelium density
    tex = 0.75 + 0.25 * (tex - tex.min()) / (tex.max() - tex.min())
    truth = []
    with open(out / "log.csv", "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["seq", "file", "epoch", "local_time", "boot", "bytes", "rssi", "aec_value", "agc_gain"])
        for i in range(n):
            if merge:
                r_col = 30 + 22 * i                               # px, linear growth
                r_con = 0 if i < 4 else 20 + 70 * (i - 4)         # appears at i=4, grows into the colony
            else:
                r_col = 30 + 15 * i
                r_con = 0 if i < 4 else 60 + 30 * (i - 4)         # appears at i=4, outgrows the colony
            m_col = blob((h, w), *col, r_col, seed=11, wobble=0.08)
            m_con = blob((h, w), *con, r_con, seed=22, wobble=0.08) if r_con else np.zeros((h, w), bool)
            dark = 0.35 * tex * ndi.gaussian_filter(m_col.astype(np.float32), 1.5)
            dark = np.maximum(dark, 0.30 * ndi.gaussian_filter(m_con.astype(np.float32), 1.5))
            img = base * (1 - dark)[..., None] + rng.normal(0, 1.2, base.shape)
            epoch = int(t0.timestamp()) + i * step_min * 60
            name = f"{100 + i:06d}_{datetime.fromtimestamp(epoch, tz=timezone.utc):%Y%m%d_%H%M%S}.jpg"
            Image.fromarray(img.clip(0, 255).astype(np.uint8)).save(out / name, quality=92)
            wr.writerow([100 + i, f"/img/{name}", epoch, "", 1, 0, -60, 660, 0])
            truth.append({"file": name, "epoch": epoch, "col_area_px": int(m_col.sum()),
                          "col_r_px": float(np.sqrt(m_col.sum() / np.pi)), "con_area_px": int(m_con.sum())})
    with open(out / "truth.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(truth[0]))
        wr.writeheader()
        wr.writerows(truth)
    Image.fromarray(base.clip(0, 255).astype(np.uint8)).save(out / "ref.jpg", quality=95)
    return truth


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--ref", default=str(DEFAULT_REF))
    ap.add_argument("-n", type=int, default=10)
    ap.add_argument("--merge", action="store_true")
    a = ap.parse_args()
    make(a.out, a.ref, a.n, merge=a.merge)
    print("written to", a.out)
