#!/usr/bin/env python3
"""
42 BioTech / BioScan-1 — single-dish growth analysis (backlight images).

  python analyze.py scans                      analyse all photos in ./scans
  python analyze.py scans --ref ref.jpg        use a reference photo (dish with agar, no culture)
  python analyze.py scans --delta 0.12         darkness threshold (12 % darker than agar = growth)

Output in scans/results/:
  growth.csv        one row per photo: time, coverage %, colony area / radius, extra objects ...
  growth.png        growth curve: coverage % and colony radius vs time, radial growth rate
  debug/*.png       every photo with the detected growth outlined (check these!)

How it works
  1. Finds the lit window (round bright area under the dish) and measures its size in pixels.
     The window is 86 mm, so this also gives the scale (px per mm) - no ruler needed.
  2. Evens out the light: divides each photo by the reference photo (--ref), or, without one,
     by a smooth "centre -> edge" brightness model fitted on the first photo.
  3. Growth = pixels that are darker than clean agar by more than --delta (mycelium blocks light).
  4. The biggest object is the colony. Other objects bigger than --min-obj-mm2 are counted as
     "extra_objects": a possible contamination signal (or a second inoculation point).

Needs: pip install numpy scipy pillow matplotlib
Every photo is analysed independently: a broken photo never stops the series.
"""
import argparse
import csv
import re
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

WINDOW_MM = 86.0           # light window diameter in the lid (scale reference)
ROI_FRACTION = 0.93        # analyse only the inner 93 % of the window radius (dish wall shadow)

# Okabe-Ito (colour-blind safe) + different markers
C_COVER, C_RADIUS, C_FIT = "#0072B2", "#D55E00", "#009E73"


# ---------------------------------------------------------------- helpers
def load_gray(path):
    img = Image.open(path).convert("RGB")
    rgb = np.asarray(img, dtype=np.float32)
    return rgb, rgb.mean(axis=2)


def find_window(gray):
    """Bright disk of the backlight window: centre (x, y) and radius in px."""
    thr = 0.5 * (np.percentile(gray, 5) + np.percentile(gray, 99))
    mask = gray > thr
    mask = ndi.binary_opening(mask, iterations=3)
    lab, n = ndi.label(mask)
    if n == 0:
        raise ValueError("no bright window found")
    sizes = ndi.sum(mask, lab, range(1, n + 1))
    disk = ndi.binary_fill_holes(lab == (np.argmax(sizes) + 1))   # fill colony / inoculum holes
    ys, xs = np.nonzero(disk)
    return float(xs.mean()), float(ys.mean()), float(np.sqrt(disk.sum() / np.pi))


def radial_model(gray, cx, cy, r):
    """Smooth brightness model b(r) = a + b*r^2 + c*r^4 fitted on clean agar pixels."""
    h, w = gray.shape
    yy, xx = np.mgrid[0:h, 0:w]
    rr = np.hypot(xx - cx, yy - cy) / r
    inside = rr < ROI_FRACTION
    vals = gray[inside]
    clean = inside & (gray > np.median(vals) * 0.9)          # skip dark objects
    x = rr[clean] ** 2
    A = np.stack([np.ones_like(x), x, x ** 2], axis=1)
    coef, *_ = np.linalg.lstsq(A, gray[clean], rcond=None)
    model = coef[0] + coef[1] * rr ** 2 + coef[2] * rr ** 4
    return np.clip(model, 1, None)


def photo_time(path, log_times):
    if path.name in log_times and log_times[path.name] > 0:
        return datetime.fromtimestamp(log_times[path.name])
    m = re.search(r"(\d{8})_(\d{6})", path.name)
    if m:
        return datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
    return datetime.fromtimestamp(path.stat().st_mtime)


def read_log(folder):
    times = {}
    log = folder / "log.csv"
    if log.exists():
        with open(log, newline="") as f:
            for row in csv.DictReader(f):
                try:
                    times[Path(row["file"]).name] = int(row["epoch"])
                except (KeyError, ValueError):
                    pass
    return times


def save_debug(rgb, roi, growth, colony, path):
    out = rgb.copy()
    edge_g = growth & ~ndi.binary_erosion(growth, iterations=2)
    edge_c = colony & ~ndi.binary_erosion(colony, iterations=3)
    edge_roi = roi & ~ndi.binary_erosion(roi, iterations=2)
    out[edge_roi] = (230, 159, 0)          # orange: analysed area
    out[edge_g] = (86, 180, 233)           # sky blue: all detected growth
    out[edge_c] = (213, 94, 0)             # vermillion: main colony
    Image.fromarray(out.clip(0, 255).astype(np.uint8)).save(path)


# ---------------------------------------------------------------- main
def analyse(folder, ref_path, delta, min_obj_mm2):
    folder = Path(folder)
    photos = sorted(p for p in folder.glob("*.jpg") if not p.name.startswith("ref"))
    if not photos:
        raise SystemExit(f"no .jpg in {folder}")
    res_dir = folder / "results"
    dbg_dir = res_dir / "debug"
    dbg_dir.mkdir(parents=True, exist_ok=True)
    log_times = read_log(folder)

    # geometry + flat field from the reference (or the first photo)
    base_path = Path(ref_path) if ref_path else photos[0]
    _, base = load_gray(base_path)
    cx, cy, r = find_window(base)
    px_per_mm = 2 * r / WINDOW_MM
    h, w = base.shape
    yy, xx = np.mgrid[0:h, 0:w]
    rr_px = np.hypot(xx - cx, yy - cy)
    roi = rr_px < r * ROI_FRACTION
    ring = roi & (rr_px > r * (ROI_FRACTION - 0.08))
    if ref_path:
        flat = ndi.gaussian_filter(base, 3)                   # real reference photo
        flat_kind = f"reference {base_path.name}"
    else:
        flat = radial_model(base, cx, cy, r)                  # smooth model
        flat_kind = f"radial model from {base_path.name}"
    flat = np.clip(flat, 1, None)
    print(f"window: centre ({cx:.0f}, {cy:.0f}) px, radius {r:.0f} px -> {px_per_mm:.2f} px/mm")
    print(f"flat field: {flat_kind}")
    min_obj_px = min_obj_mm2 * px_per_mm ** 2
    # clean agar level, measured ONCE on the base photo (outer ring of the dish).
    # Per photo the ring is used only for small light corrections; once the colony
    # reaches the ring, the fixed level is used (otherwise growth "vanishes" at the edge).
    agar0 = float(np.median((base / flat)[ring]))

    rows = []
    t0 = None
    for p in photos:
        try:
            rgb, gray = load_gray(p)
            if gray.shape != base.shape:
                raise ValueError(f"size {gray.shape} differs from {base.shape}")
            wx, wy, wr = find_window(gray)
            shift = float(np.hypot(wx - cx, wy - cy))
            norm = gray / flat / agar0                         # 1.0 = clean agar level
            ring_level = float(np.median(norm[ring]))
            if abs(ring_level - 1.0) < delta / 2:              # ring still clean: correct light drift
                agar, agar_src = ring_level, "ring"
            else:                                              # colony (or big light change) in the ring
                agar, agar_src = 1.0, "fixed"
            norm = norm / agar
            growth = roi & (norm < 1.0 - delta)
            growth = ndi.binary_opening(growth, iterations=2)
            growth = ndi.binary_closing(growth, iterations=3)
            lab, n = ndi.label(growth)
            sizes = ndi.sum(growth, lab, range(1, n + 1)) if n else np.array([])
            big = [i + 1 for i, s in enumerate(sizes) if s >= min_obj_px]
            if big:
                main = max(big, key=lambda i: sizes[i - 1])
                colony = ndi.binary_fill_holes(lab == main)
            else:
                colony = np.zeros_like(growth)
            colony_px = float(colony.sum())
            t = photo_time(p, log_times)
            t0 = t0 or t
            rows.append({
                "file": p.name,
                "time": t.strftime("%Y-%m-%d %H:%M:%S"),
                "hours": round((t - t0).total_seconds() / 3600, 3),
                "coverage_pct": round(100 * growth.sum() / roi.sum(), 3),
                "colony_area_mm2": round(colony_px / px_per_mm ** 2, 2),
                "colony_radius_mm": round(np.sqrt(colony_px / np.pi) / px_per_mm, 3),
                "objects": len(big),
                "extra_objects": max(0, len(big) - 1),
                "agar_level": round(float(agar), 3),
                "ring_level": round(ring_level, 3),
                "agar_src": agar_src,
                "window_shift_px": round(shift, 1),
                "status": "ok",
            })
            save_debug(rgb, roi, growth, colony, dbg_dir / (p.stem + "_debug.png"))
            print(f"{p.name}: cover {rows[-1]['coverage_pct']:6.2f} %  colony r {rows[-1]['colony_radius_mm']:6.2f} mm"
                  f"  objects {len(big)}  shift {shift:.1f} px")
        except Exception as e:                                 # keep going: one bad photo is data too
            rows.append({"file": p.name, "status": f"error: {e}"})
            print(f"{p.name}: ERROR {e}")

    fields = ["file", "time", "hours", "coverage_pct", "colony_area_mm2", "colony_radius_mm",
              "objects", "extra_objects", "agar_level", "ring_level", "agar_src",
              "window_shift_px", "status"]
    with open(res_dir / "growth.csv", "w", newline="") as f:
        wr_ = csv.DictWriter(f, fieldnames=fields)
        wr_.writeheader()
        wr_.writerows(rows)
    plot(rows, res_dir / "growth.png")
    print(f"-> {res_dir}")


def plot(rows, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ok = [r for r in rows if r.get("status") == "ok"]
    if len(ok) < 2:
        return
    hrs = np.array([r["hours"] for r in ok])
    cov = np.array([r["coverage_pct"] for r in ok])
    rad = np.array([r["colony_radius_mm"] for r in ok])

    fig, ax1 = plt.subplots(figsize=(9, 5))
    ax1.plot(hrs, cov, "o-", color=C_COVER, label="coverage, %", markersize=4)
    ax1.set_xlabel("time since first photo, h")
    ax1.set_ylabel("coverage of the dish, %", color=C_COVER)
    ax2 = ax1.twinx()
    ax2.plot(hrs, rad, "s--", color=C_RADIUS, label="colony radius, mm", markersize=4)
    ax2.set_ylabel("colony radius, mm", color=C_RADIUS)

    # radial growth rate: straight line through the 10-80 % part of the radius curve
    title = "BioScan-1 growth"
    if rad.max() > 1:
        sel = (rad > 0.1 * rad.max()) & (rad < 0.8 * rad.max())
        if sel.sum() >= 3:
            k, b = np.polyfit(hrs[sel], rad[sel], 1)
            ax2.plot(hrs[sel], k * hrs[sel] + b, "-", color=C_FIT, linewidth=2,
                     label=f"fit: {k * 24:.2f} mm/day")
            title += f" | radial growth {k * 24:.2f} mm/day"
    lines = ax1.get_legend_handles_labels()[0] + ax2.get_legend_handles_labels()[0]
    labels = ax1.get_legend_handles_labels()[1] + ax2.get_legend_handles_labels()[1]
    ax1.legend(lines, labels, loc="upper left")
    ax1.set_title(title)
    ax1.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=130)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="BioScan-1 single-dish growth analysis")
    ap.add_argument("folder", nargs="?", default="scans")
    ap.add_argument("--ref", help="reference photo: dish with clean agar, same settings")
    ap.add_argument("--delta", type=float, default=0.12, help="growth = darker than agar by this fraction")
    ap.add_argument("--min-obj-mm2", type=float, default=1.0, help="ignore smaller specks")
    a = ap.parse_args()
    analyse(a.folder, a.ref, a.delta, a.min_obj_mm2)
