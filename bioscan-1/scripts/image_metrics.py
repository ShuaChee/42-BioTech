#!/usr/bin/env python3
"""
42 BioTech / BioScan-1 — quality numbers of one photo (the numbers used in the run journals).

  python image_metrics.py scans/000039_20261213_182340.jpg [more.jpg ...]

Per photo, inside the lit window (inner 93 %):
  p99.5 R/G/B   brightness of the brightest part per colour channel (target: below ~245)
  clip R/G/B    % of window pixels at 250+ (overexposed; should be 0)
  noise %       pixel noise: std of (photo - 8 px blurred photo), relative to the mean
  centre/edge   mean brightness at r < 0.2 and 0.75..0.93 of the window radius; how much darker the centre is
  window        apparent window centre and radius, px (threshold-based: depends on exposure, see analyze.py)
"""
import sys

import numpy as np
from scipy import ndimage as ndi

import analyze


def metrics(path):
    rgb, g = analyze.load_gray(path)
    cx, cy, r = analyze.find_window(g)
    yy, xx = np.mgrid[0:g.shape[0], 0:g.shape[1]]
    rr = np.hypot(xx - cx, yy - cy) / r
    win = rr < analyze.ROI_FRACTION
    out = {"file": str(path), "window_cx": round(cx), "window_cy": round(cy), "window_r_px": round(r)}
    for i, ch in enumerate("RGB"):
        v = rgb[..., i][win]
        out[f"p99.5_{ch}"] = round(float(np.percentile(v, 99.5)), 1)
        out[f"clip_{ch}_pct"] = round(float((v >= 250).mean() * 100), 3)
    res = g - ndi.gaussian_filter(g, 8)
    inner = rr < 0.9
    out["noise_pct"] = round(float(res[inner].std() / g[inner].mean() * 100), 2)
    c = float(g[rr < 0.2].mean())
    e = float(g[(rr >= 0.75) & win].mean())
    out["centre"], out["edge"] = round(c, 1), round(e, 1)
    out["centre_darker_pct"] = round((1 - c / e) * 100, 1)
    return out


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    for p in sys.argv[1:]:
        m = metrics(p)
        print(m.pop("file"))
        for k, v in m.items():
            print(f"  {k:18s} {v}")
