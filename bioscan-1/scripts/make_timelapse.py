#!/usr/bin/env python3
"""
42 BioTech / BioScan-1 — time-lapse video from a photo series.

  python make_timelapse.py scans --out bs0.mp4                 all photos in ./scans
  python make_timelapse.py scans --first 39 --fps 10            one series, 10 photos a second
  python make_timelapse.py scans --t0 "2026-12-13 16:00"        count hours from the lid closing
  python make_timelapse.py scans --no-align --no-stretch        raw frames, nothing touched

What it does
  1. Sorts the photos by time (camera log, file name or file date - same rule as analyze.py).
  2. Finds the lit window on the first photo and crops a square around it.
  3. Aligns every photo to the first one (phase correlation), so the dish does not jitter.
     The shift is a fraction of a pixel between auto photos, but a manual photo can sit a few
     pixels off; without this the colonies would wobble.
  4. Brightness: ONE mapping for the whole series, measured on the first photo. Never per photo -
     per-photo normalisation would hide exactly what we are filming (the dish going darker).
  5. Burns in the photo number, the hours since t0 and the local time, plus a 10 mm scale bar.
  6. Encodes with ffmpeg (falls back to OpenCV if ffmpeg is missing).

A broken photo is skipped with a warning, it never stops the series.
Needs: pip install -r requirements.txt, and ffmpeg for good compression.
"""
import argparse
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analyze import WINDOW_MM, camera_tz, find_window, photo_number, read_log, photo_time

FONT = cv2.FONT_HERSHEY_SIMPLEX


def parse_t0(text):
    """Local wall-clock time of the camera's zone, e.g. '2026-12-13 16:00'."""
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M"):
        try:
            t = datetime.strptime(text, fmt)
        except ValueError:
            continue
        tz = camera_tz()
        return t.replace(tzinfo=tz) if tz else t.replace(tzinfo=timezone.utc)
    raise SystemExit(f"--t0: cannot read '{text}', use \"YYYY-MM-DD HH:MM\"")


def grayscale(path):
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if img is None:
        raise OSError("not an image")
    return img, cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)


def agar_level(gray, cx, cy, r):
    """Brightness of clean agar: median inside the window (it is most of the dish)."""
    h, w = gray.shape
    yy, xx = np.ogrid[:h, :w]
    inside = (xx - cx) ** 2 + (yy - cy) ** 2 <= (0.9 * r) ** 2
    return float(np.median(gray[inside]))


def tone_mapping(level, stretch):
    """One mapping for the whole series, anchored on the agar, measured on the first photo.

    Colonies are only 5-15 % darker than the agar, so a plain min-max stretch shows nothing
    (and a stretch over the whole crop blows the dish out to white - the dark dish wall drags
    the percentiles down). Instead: agar -> near white, `stretch` sets how deep below the agar
    goes to black. stretch 4 = everything 25 % darker than the agar is black.
    """
    stretch = max(stretch, 1.0)
    lo, hi = level * (1.0 - 1.0 / stretch), level * 1.03
    alpha = 255.0 / max(hi - lo, 1e-3)
    return alpha, -lo * alpha


def draw_labels(frame, number, hours, stamp, px_per_mm, scale_bar):
    h, w = frame.shape[:2]
    s = w / 900.0                                        # text scales with the frame
    cv2.putText(frame, f"{number:06d}", (int(18 * s), int(40 * s)),
                FONT, 0.9 * s, (255, 255, 255), max(1, int(2 * s)), cv2.LINE_AA)
    right = f"t+{hours:5.1f} h   {stamp}" if hours is not None else stamp
    (tw, _), _ = cv2.getTextSize(right, FONT, 0.8 * s, max(1, int(2 * s)))
    cv2.putText(frame, right, (w - tw - int(18 * s), int(40 * s)),
                FONT, 0.8 * s, (255, 255, 255), max(1, int(2 * s)), cv2.LINE_AA)
    if scale_bar and px_per_mm:
        bar = int(10 * px_per_mm)                        # 10 mm
        x, y = int(22 * s), h - int(30 * s)
        cv2.line(frame, (x, y), (x + bar, y), (255, 255, 255), max(2, int(3 * s)), cv2.LINE_AA)
        cv2.putText(frame, "10 mm", (x, y - int(10 * s)),
                    FONT, 0.6 * s, (255, 255, 255), max(1, int(2 * s)), cv2.LINE_AA)
    return frame


def encode(folder, out, fps):
    if shutil.which("ffmpeg"):
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps),
               "-i", str(folder / "%05d.jpg"), "-c:v", "libx264", "-crf", "20",
               "-preset", "medium", "-pix_fmt", "yuv420p", str(out)]
        subprocess.run(cmd, check=True)
        return "ffmpeg/h264"
    first = cv2.imread(str(folder / "00000.jpg"))
    h, w = first.shape[:2]
    vw = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for p in sorted(folder.glob("*.jpg")):
        vw.write(cv2.imread(str(p)))
    vw.release()
    print("WARNING: ffmpeg not found, used OpenCV (bigger file, lower quality)")
    return "opencv/mp4v"


def build(folder, out, first=None, last=None, fps=10, t0=None, margin=1.06,
          width=900, stretch=4.0, align=True, scale_bar=True, max_shift=20.0,
          flat=False):
    folder = Path(folder)
    photos = sorted(p for p in folder.iterdir()
                    if p.suffix.lower() in (".jpg", ".jpeg") and photo_number(p) is not None)
    if first is not None:
        photos = [p for p in photos if photo_number(p) >= first]
    if last is not None:
        photos = [p for p in photos if photo_number(p) <= last]
    if not photos:
        raise SystemExit(f"no photos in {folder}")
    log = read_log(folder)
    photos.sort(key=lambda p: photo_time(p, log)[0])

    bgr, gray = grayscale(photos[0])
    cx, cy, r = find_window(gray)
    half = int(r * margin)
    H, W = gray.shape
    x0, y0 = max(0, int(cx) - half), max(0, int(cy) - half)
    x1, y1 = min(W, int(cx) + half), min(H, int(cy) + half)
    px_per_mm = (2 * r / WINDOW_MM) * (width / (x1 - x0))
    level = agar_level(gray, cx, cy, r)
    alpha, beta = tone_mapping(level, stretch)
    # NOT cv2.convertScaleAbs: it takes the ABSOLUTE value, so everything mapping below 0
    # (the dark dish wall, the surround) comes back white. A clipping LUT is what we want.
    lut = np.clip(np.arange(256) * alpha + beta, 0, 255).astype(np.uint8)
    ref = gray.astype(np.float64)
    ref_bgr = bgr.astype(np.float32) if flat else None
    if flat:
        yy, xx = np.ogrid[:H, :W]
        disk = ((xx - cx) ** 2 + (yy - cy) ** 2 <= (0.995 * r) ** 2)[:, :, None].repeat(3, 2)
    hann = cv2.createHanningWindow((W, H), cv2.CV_64F) if align else None

    t_start = t0 if t0 is not None else photo_time(photos[0], log)[0]
    tmp = Path(tempfile.mkdtemp(prefix="bioscan_tl_"))
    kept, shifts, skipped = 0, [], []
    try:
        for p in photos:
            try:
                bgr, gray = grayscale(p)
                if align:
                    # ref.copy(): cv2.phaseCorrelate OVERWRITES its first argument
                    # (OpenCV 5.0; checked - the reference is multiplied by the window in place).
                    # Without the copy every photo after the first is aligned to a wrecked
                    # reference and the shifts come out in the hundreds of pixels.
                    (dx, dy), _ = cv2.phaseCorrelate(ref.copy(), gray.astype(np.float64), hann)
                    if np.hypot(dx, dy) > max_shift:     # correlation failed, or the rig moved
                        print(f"WARNING: {p.name}: shift {np.hypot(dx, dy):.0f} px over "
                              f"--max-shift {max_shift}, photo left unaligned")
                        dx = dy = 0.0
                    shifts.append((dx, dy))
                    M = np.float32([[1, 0, -dx], [0, 1, -dy]])
                    bgr = cv2.warpAffine(bgr, M, (W, H), flags=cv2.INTER_LINEAR,
                                         borderMode=cv2.BORDER_REPLICATE)
                if flat:          # divide by the first photo: uneven light out, change in
                    f = (bgr.astype(np.float32) + 1.0) / (ref_bgr + 1.0) * level
                    # outside the window both photos are nearly black, and dark/dark is pure
                    # noise - blank it instead of showing a ring of colour confetti
                    f[~disk] = level * 0.3
                    bgr = np.clip(f, 0, 255).astype(np.uint8)
                crop = bgr[y0:y1, x0:x1]
                crop = cv2.LUT(crop, lut)
                side = width - width % 2
                crop = cv2.resize(crop, (side, side), interpolation=cv2.INTER_AREA)
                t, _ = photo_time(p, log)
                hours = (t - t_start).total_seconds() / 3600 if t_start else None
                tz = camera_tz()
                stamp = (t.astimezone(tz) if tz else t).strftime("%d.%m %H:%M")
                draw_labels(crop, photo_number(p), hours, stamp, px_per_mm, scale_bar)
                cv2.imwrite(str(tmp / f"{kept:05d}.jpg"), crop,
                            [int(cv2.IMWRITE_JPEG_QUALITY), 95])
                kept += 1
            except Exception as exc:                      # one bad photo never stops the series
                skipped.append(f"{p.name}: {exc}")
                print("WARNING: skipped", p.name, exc)
        if not kept:
            raise SystemExit("every photo failed")
        codec = encode(tmp, Path(out), fps)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    span = (photo_time(photos[-1], log)[0] - photo_time(photos[0], log)[0]).total_seconds() / 3600
    print(f"photos      {kept} of {len(photos)}" + (f" ({len(skipped)} skipped)" if skipped else ""))
    print(f"series      {span:.1f} h -> {kept / fps:.1f} s at {fps} fps")
    print(f"window      centre ({cx:.0f}, {cy:.0f}), r {r:.0f} px; crop {x1 - x0} px -> {width} px")
    print(f"brightness  agar level {level:.0f}; one mapping for the series: "
          f"alpha {alpha:.2f}, beta {beta:.0f}" + ("; flat-fielded" if flat else ""))
    if shifts:
        a = np.abs(np.array(shifts))
        print(f"alignment   max shift {a.max():.1f} px, median {np.median(a):.2f} px")
    print(f"codec       {codec}")
    print(f"->          {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Time-lapse video from a BioScan-1 photo series")
    ap.add_argument("folder", nargs="?", default="scans", help="folder with the photos")
    ap.add_argument("--out", default="timelapse.mp4", help="output video")
    ap.add_argument("--first", type=int, help="first photo number of the series")
    ap.add_argument("--last", type=int, help="last photo number")
    ap.add_argument("--fps", type=int, default=10, help="photos per second (default 10)")
    ap.add_argument("--t0", help='count hours from this local time, e.g. "2026-12-13 16:00"')
    ap.add_argument("--width", type=int, default=900, help="video side in px (default 900)")
    ap.add_argument("--margin", type=float, default=1.06, help="crop = window radius x this")
    ap.add_argument("--stretch", type=float, default=4.0,
                    help="contrast: 4 = black at 25 %% below the agar level, 1 = no stretch")
    ap.add_argument("--flat", action="store_true",
                    help="divide every photo by the first one: uneven light gone, only change left")
    ap.add_argument("--max-shift", type=float, default=20.0,
                    help="a bigger shift is treated as a failed match (default 20 px)")
    ap.add_argument("--no-align", action="store_true", help="do not align the photos")
    ap.add_argument("--no-stretch", action="store_true", help="same as --stretch 1.0")
    ap.add_argument("--no-scale-bar", action="store_true", help="do not draw the 10 mm bar")
    a = ap.parse_args()
    build(a.folder, a.out, first=a.first, last=a.last, fps=a.fps,
          t0=parse_t0(a.t0) if a.t0 else None, margin=a.margin, width=a.width,
          stretch=1.0 if a.no_stretch else a.stretch,
          align=not a.no_align, scale_bar=not a.no_scale_bar, max_shift=a.max_shift,
          flat=a.flat)
