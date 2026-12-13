#!/usr/bin/env python3
"""
42 BioTech / BioScan-1 — single-dish growth analysis (backlight images).

  python analyze.py scans                         analyse all photos in ./scans
  python analyze.py scans --ref ref.jpg           use a reference photo (dish with agar, no culture)
  python analyze.py scans --first 39              only photos with number >= 39 (one series in a mixed folder)
  python analyze.py scans --first 39 --last 120   ... and <= 120
  python analyze.py scans --delta 0.12            darkness threshold (12 % darker than agar = growth)
  python analyze.py scans --px-per-mm 12.3        scale from a physical ruler instead of the window size

Output: scans/results/<run>/  (a new folder for every run, nothing is overwritten)
  growth.csv        one row per photo: time, coverage %, colony area / radius / centre, extra objects ...
  growth.png        growth curve: coverage % and colony radius vs time, radial growth rate
  meta.json         what produced these numbers: script hash, git commit (+ dirty flag), parameters,
                    reference hash, library versions, warnings
  debug/*.png       every photo with the detected growth outlined (check these!)

How it works
  1. Finds the lit window (round bright area under the dish) and its size in pixels.
     Scale = window size / 86 mm. CAUTION: the window edge is blurred and the found radius depends
     on exposure (~5 % between two calibrations, 2026-12-13). Within one series the geometry is
     taken once from the reference, so it is constant; absolute mm are only as good as this.
     Use --px-per-mm from a ruler photo when absolute size matters.
  2. Evens out the light: divides each photo by the reference photo (--ref), or, without one,
     by a smooth "centre -> edge" brightness model fitted on the first photo.
  3. Growth = pixels darker than clean agar by more than --delta (mycelium blocks light).
  4. The colony is TRACKED: in the first photo with growth it is the biggest object; later it is
     the object that contains (or is nearest to) the previous colony centre. Other objects bigger
     than --min-obj-mm2 are "extra_objects": a possible contamination signal.
     If the colony grows into another object, they become one blob: track = "merged" and a warning.
     From that photo on the colony radius includes the other object and is NOT the colony any more.
  5. Time: from the camera log (epoch = UTC seconds) when possible; growth.csv keeps it in column
     "epoch", "time" is the same moment written for people. "hours" = (epoch - first epoch) / 3600,
     so summer/winter time changes do not distort it. A time zone is needed only when the log is
     missing and the time has to be read from the file name (the firmware writes Kyiv local time there). Column time_src says where each time
     came from (log / name / mtime); mtime changes when files are copied - treat it as unreliable.

Needs: pip install -r requirements.txt
Every photo is analysed independently: a broken photo never stops the series.
"""
import argparse
import csv
import hashlib
import json
import platform
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

try:
    from zoneinfo import ZoneInfo
except ImportError:                                   # Python < 3.9
    ZoneInfo = None

WINDOW_MM = 86.0           # light window diameter in the lid (scale reference)
ROI_FRACTION = 0.93        # analyse only the inner 93 % of the window radius (dish wall shadow)
CAMERA_TZ = "Europe/Kyiv"  # time zone the firmware uses for file names (NTP, Kyiv)

# Okabe-Ito (colour-blind safe) + different markers
C_COVER, C_RADIUS, C_FIT = "#0072B2", "#D55E00", "#009E73"

WARNINGS = []


def warn(msg):
    WARNINGS.append(msg)
    print("WARNING:", msg)


# ---------------------------------------------------------------- helpers
def load_gray(path):
    img = Image.open(path).convert("RGB")
    rgb = np.asarray(img, dtype=np.float32)
    return rgb, rgb.mean(axis=2)


def find_window(gray):
    """Bright disk of the backlight window: centre (x, y) and radius in px.
    Threshold-based: the radius depends on exposure (blurred edge)."""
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


def photo_number(path):
    m = re.match(r"(\d+)", path.name)
    return int(m.group(1)) if m else None


def camera_tz():
    if ZoneInfo is None:
        return None
    try:
        return ZoneInfo(CAMERA_TZ)
    except Exception:
        try:
            return ZoneInfo("Europe/Kiev")                  # older tz databases
        except Exception:
            return None


def photo_time(path, log_times):
    """Timezone-aware time of a photo and where it came from."""
    if path.name in log_times and log_times[path.name] > 0:
        return datetime.fromtimestamp(log_times[path.name], tz=timezone.utc), "log"
    m = re.search(r"(\d{8})_(\d{6})", path.name)
    if m:
        t = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        tz = camera_tz()
        if tz is None:
            warn(f"{path.name}: no time zone database, name time taken as UTC")
            return t.replace(tzinfo=timezone.utc), "name"
        return t.replace(tzinfo=tz), "name"
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc), "mtime"


def read_log(folder):
    """{file name: epoch}. Bad rows and duplicate names are reported, never silently dropped."""
    times = {}
    log = folder / "log.csv"
    if not log.exists():
        warn(f"{log} not found: times come from file names or file dates")
        return times
    bad = 0
    with open(log, newline="") as f:
        for line_no, row in enumerate(csv.DictReader(f), start=2):
            try:
                name, epoch = Path(row["file"]).name, int(row["epoch"])
            except (KeyError, ValueError, TypeError):
                bad += 1
                continue
            if name in times and times[name] != epoch:
                warn(f"log.csv line {line_no}: {name} listed again with another time "
                     f"({times[name]} -> {epoch}); the later one is used")
            times[name] = epoch
    if bad:
        warn(f"log.csv: {bad} unreadable row(s) skipped")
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


def pick_colony(lab, big, sizes, prev_xy):
    """Return (label, how): the tracked colony among the big objects."""
    if not big:
        return None, "none"
    if prev_xy is None:
        return max(big, key=lambda i: sizes[i - 1]), "largest"
    px, py = int(round(prev_xy[0])), int(round(prev_xy[1]))
    if 0 <= py < lab.shape[0] and 0 <= px < lab.shape[1] and lab[py, px] in big:
        return int(lab[py, px]), "contains"
    cents = ndi.center_of_mass(np.ones_like(lab), lab, big)
    d = [np.hypot(cx - prev_xy[0], cy - prev_xy[1]) for cy, cx in cents]
    return big[int(np.argmin(d))], "nearest"


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def git_info():
    here = Path(__file__).resolve().parent
    try:
        sha = subprocess.run(["git", "-C", str(here), "rev-parse", "HEAD"], capture_output=True,
                             text=True, timeout=5).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(here), "status", "--porcelain"], capture_output=True,
                               text=True, timeout=5).stdout.strip()
        return {"commit": sha or None, "dirty": bool(dirty) if sha else None}
    except Exception:
        return {"commit": None, "dirty": None}


def versions():
    import PIL
    import scipy
    out = {"python": platform.python_version(), "numpy": np.__version__,
           "scipy": scipy.__version__, "pillow": PIL.__version__}
    try:
        import matplotlib
        out["matplotlib"] = matplotlib.__version__
    except ImportError:
        out["matplotlib"] = None
    return out


# ---------------------------------------------------------------- main
def analyse(folder, ref_path=None, delta=0.12, min_obj_mm2=1.0, first=None, last=None,
            px_per_mm=None, out_dir=None, debug=True, _save_debug=None):
    WARNINGS.clear()
    save_dbg = _save_debug or save_debug
    folder = Path(folder)
    photos = sorted(p for p in folder.glob("*.jpg") if not p.name.startswith("ref"))
    if first is not None or last is not None:
        def keep(p):
            n = photo_number(p)
            return n is not None and (first is None or n >= first) and (last is None or n <= last)
        photos = [p for p in photos if keep(p)]
    if not photos:
        raise SystemExit(f"no matching .jpg in {folder}")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    res_dir = Path(out_dir) if out_dir else folder / "results" / stamp
    dbg_dir = res_dir / "debug"
    res_dir.mkdir(parents=True, exist_ok=True)
    if debug:
        dbg_dir.mkdir(exist_ok=True)
    log_times = read_log(folder)

    # geometry + flat field from the reference (or the first photo)
    base_path = Path(ref_path) if ref_path else photos[0]
    _, base = load_gray(base_path)
    cx, cy, r = find_window(base)
    scale_src = "window"
    if px_per_mm:
        scale_src = "given"
    else:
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
    min_obj_px = min_obj_mm2 * px_per_mm ** 2
    # clean agar level, measured ONCE on the base photo (outer ring of the dish).
    # Per photo the ring is used only for small light corrections; once the colony
    # reaches the ring, the fixed level is used (otherwise growth "vanishes" at the edge).
    agar0 = float(np.median((base / flat)[ring]))
    print(f"window: centre ({cx:.0f}, {cy:.0f}) px, radius {r:.0f} px; scale {px_per_mm:.2f} px/mm ({scale_src})")
    print(f"flat field: {flat_kind}; {len(photos)} photos -> {res_dir}")

    rows, t0, prev_xy, prev_others, merged = [], None, None, [], False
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
            main, track = pick_colony(lab, big, sizes, prev_xy)
            colony = ndi.binary_fill_holes(lab == main) if main else np.zeros_like(growth)
            # merge check: did an object that was separate in the previous photo become part of the colony?
            if main and any(0 <= int(oy) < h and 0 <= int(ox) < w and colony[int(oy), int(ox)]
                            for ox, oy in prev_others):
                if not merged:
                    warn(f"{p.name}: colony merged with another object - radius from here on is not the colony")
                merged = True
            if merged and main:
                track = "merged"
            others = [i for i in big if i != main]
            prev_others = [(cx_, cy_) for cy_, cx_ in ndi.center_of_mass(growth, lab, others)] if others else []
            colony_px = float(colony.sum())
            if colony_px:
                cyc, cxc = ndi.center_of_mass(colony)
                prev_xy = (cxc, cyc)
            t, t_src = photo_time(p, log_times)
            t0 = t0 or t
            row = {
                "file": p.name,
                "epoch": int(t.timestamp()),                    # the time itself (UTC seconds)
                "time": t.astimezone().isoformat(timespec="seconds"),   # for reading only
                "time_src": t_src,
                "hours": round((t - t0).total_seconds() / 3600, 3),
                "coverage_pct": round(100 * growth.sum() / roi.sum(), 3),
                "colony_area_mm2": round(colony_px / px_per_mm ** 2, 2),
                "colony_radius_mm": round(np.sqrt(colony_px / np.pi) / px_per_mm, 3),
                "colony_x_mm": round((prev_xy[0] - cx) / px_per_mm, 2) if colony_px else "",
                "colony_y_mm": round((prev_xy[1] - cy) / px_per_mm, 2) if colony_px else "",
                "track": track,
                "objects": len(big),
                "extra_objects": max(0, len(big) - 1),
                "agar_level": round(float(agar), 3),
                "ring_level": round(ring_level, 3),
                "agar_src": agar_src,
                "window_shift_px": round(shift, 1),
                "status": "ok",
            }
            if debug:
                try:
                    save_dbg(rgb, roi, growth, colony, dbg_dir / (p.stem + "_debug.png"))
                except Exception as e:                         # measurement is fine, only the picture failed
                    row["status"] = f"ok (debug image failed: {e})"
            rows.append(row)                                   # exactly one row per photo (SCHRODINGER-001)
            print(f"{p.name}: cover {row['coverage_pct']:6.2f} %  colony r {row['colony_radius_mm']:6.2f} mm"
                  f"  objects {len(big)}  track {track}  shift {shift:.1f} px  time {t_src}")
        except Exception as e:                                 # keep going: one bad photo is data too
            rows.append({"file": p.name, "status": f"error: {e}"})
            print(f"{p.name}: ERROR {e}")

    srcs = {r.get("time_src") for r in rows if r.get("time_src")}
    if "mtime" in srcs:
        warn("some times come from file dates (mtime): they change when files are copied")
    if len(srcs) > 1:
        warn(f"mixed time sources in one series: {sorted(srcs)}")

    fields = ["file", "epoch", "time", "time_src", "hours", "coverage_pct", "colony_area_mm2", "colony_radius_mm",
              "colony_x_mm", "colony_y_mm", "track", "objects", "extra_objects", "agar_level",
              "ring_level", "agar_src", "window_shift_px", "status"]
    with open(res_dir / "growth.csv", "w", newline="") as f:
        wr_ = csv.DictWriter(f, fieldnames=fields)
        wr_.writeheader()
        wr_.writerows(rows)

    g = git_info()
    if g["dirty"]:
        warn("analysis code has uncommitted changes (git dirty): do not put these numbers in the journal")
    meta = {
        "run": stamp,
        "script_sha256": file_sha256(__file__),
        "git": g,
        "params": {"folder": str(folder), "ref": str(ref_path) if ref_path else None, "delta": delta,
                   "min_obj_mm2": min_obj_mm2, "first": first, "last": last,
                   "px_per_mm": round(px_per_mm, 4), "scale_src": scale_src,
                   "window_mm": WINDOW_MM, "roi_fraction": ROI_FRACTION},
        "geometry": {"cx": round(cx, 1), "cy": round(cy, 1), "r_px": round(r, 1)},
        "ref_sha256": file_sha256(base_path),
        "photos": [p.name for p in photos],
        "versions": versions(),
        "warnings": list(WARNINGS),
    }
    (res_dir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    plot(rows, res_dir / "growth.png")
    print(f"-> {res_dir}")
    return rows, meta


def plot(rows, path):
    try:
        import matplotlib
    except ImportError:
        warn("matplotlib not installed: no growth.png")
        return
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ok = [r for r in rows if str(r.get("status", "")).startswith("ok")]
    if len(ok) < 2:
        return
    hrs = np.array([r["hours"] for r in ok])
    cov = np.array([r["coverage_pct"] for r in ok])
    rad = np.array([r["colony_radius_mm"] for r in ok])
    clean = np.array([r.get("track") != "merged" for r in ok])     # after a merge the radius is not the colony

    fig, ax1 = plt.subplots(figsize=(9, 5))
    ax1.plot(hrs, cov, "o-", color=C_COVER, label="coverage, %", markersize=4)
    ax1.set_xlabel("time since first photo, h")
    ax1.set_ylabel("coverage of the dish, %", color=C_COVER)
    ax2 = ax1.twinx()
    ax2.plot(hrs[clean], rad[clean], "s--", color=C_RADIUS, label="colony radius, mm", markersize=4)
    if (~clean).any():
        ax2.plot(hrs[~clean], rad[~clean], "x", color="grey", label="merged with another object", markersize=5)
    ax2.set_ylabel("colony radius, mm", color=C_RADIUS)

    # radial growth rate: straight line through the 10-80 % part of the radius curve
    title = "BioScan-1 growth"
    if clean.any() and rad[clean].max() > 1:
        rmax = rad[clean].max()
        sel = clean & (rad > 0.1 * rmax) & (rad < 0.8 * rmax)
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
    plt.close(fig)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="BioScan-1 single-dish growth analysis")
    ap.add_argument("folder", nargs="?", default="scans")
    ap.add_argument("--ref", help="reference photo: dish with clean agar, same settings")
    ap.add_argument("--delta", type=float, default=0.12, help="growth = darker than agar by this fraction")
    ap.add_argument("--min-obj-mm2", type=float, default=1.0, help="ignore smaller specks")
    ap.add_argument("--first", type=int, help="first photo number of the series")
    ap.add_argument("--last", type=int, help="last photo number of the series")
    ap.add_argument("--px-per-mm", type=float, help="scale from a ruler photo (overrides the window)")
    ap.add_argument("--out", help="results folder (default: <folder>/results/<date_time>)")
    ap.add_argument("--no-debug", action="store_true", help="skip debug images (faster)")
    a = ap.parse_args()
    analyse(a.folder, a.ref, a.delta, a.min_obj_mm2, a.first, a.last, a.px_per_mm, a.out,
            debug=not a.no_debug)
