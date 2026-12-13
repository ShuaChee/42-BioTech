#!/usr/bin/env python3
"""
Regression tests for analyze.py.   python tests/test_analyze.py   (about 1 minute)

Tolerance on the colony radius: 1 px of the image. At ~12.2 px/mm that is 0.082 mm.
Reason: the radius cannot be known better than the pixel size it is measured with; anything above
1 px is a real change of behaviour. Coverage is not compared to a truth (it includes the contaminant
by design); only the colony radius is.

What the tests check (each one is a bug or a weak spot found in the 2026-12-13 review):
  1. colony radius vs truth (realistic background, irregular colony, soft edge)   - accuracy
  2. tracking: a contaminant appears and outgrows the colony; the colony stays the colony
  3. merge: colony grows into another object -> track "merged" + warning
  4. hours stay evenly spaced through the change to winter time 25.10.2026 (DST bug)
  5. one row per photo even if saving the debug image fails (SCHRODINGER-001)
  6. bad rows and duplicate names in log.csv produce warnings, not silence
  7. reference against itself: no growth
"""
import csv
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))
import analyze            # noqa: E402
import gen_synthetic      # noqa: E402

FAILS = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def run(tmp, merge=False, **kw):
    d = Path(tmp) / ("merge" if merge else "separate")
    truth = gen_synthetic.make(d, merge=merge)
    rows, meta = analyze.analyse(d, ref_path=d / "ref.jpg", out_dir=d / "res", debug=False, **kw)
    return d, truth, rows, meta


def main():
    tmp = tempfile.mkdtemp(prefix="bioscan_test_")
    try:
        print("1-2, 4: separate contaminant")
        d, truth, rows, meta = run(tmp)
        px = meta["params"]["px_per_mm"]
        tol = 1.0 / px
        errs = [float(r["colony_radius_mm"]) - t["col_r_px"] / px for r, t in zip(rows, truth)]
        check(all(abs(e) <= tol for e in errs), f"radius error within 1 px ({tol:.3f} mm): "
              f"{min(errs):+.3f} .. {max(errs):+.3f} mm")
        check(all(r["track"] != "merged" for r in rows), "no false merge")
        check(rows[-1]["extra_objects"] >= 1, "contaminant counted as extra object")
        hrs = [r["hours"] for r in rows]
        steps = {round(b - a, 3) for a, b in zip(hrs, hrs[1:])}
        check(steps == {0.5}, f"hours evenly spaced through DST change: steps {sorted(steps)}")

        print("3: merge")
        d2, truth2, rows2, meta2 = run(tmp, merge=True)
        check(any(r["track"] == "merged" for r in rows2), "merge detected")
        check(any("merged" in w for w in meta2["warnings"]), "merge warning in meta.json")

        print("5: SCHRODINGER-001")
        def boom(*a, **k):
            raise OSError("disk full (simulated)")
        rows3, _ = analyze.analyse(d, ref_path=d / "ref.jpg", out_dir=d / "res3", debug=True, _save_debug=boom)
        names = [r["file"] for r in rows3]
        check(len(names) == len(set(names)) == len(truth), "exactly one row per photo")
        check(all(str(r["status"]).startswith("ok (debug image failed") for r in rows3),
              "measurement kept, debug failure noted in status")

        print("6: log.csv problems are reported")
        log = d / "log.csv"
        lines = log.read_text().splitlines()
        first = lines[1].split(",")
        dup = first.copy()
        dup[2] = str(int(first[2]) + 60)
        lines += [",".join(dup), "999,/img/broken.jpg,not_a_number,,,,,,"]
        log.write_text("\n".join(lines) + "\n")
        _, meta4 = analyze.analyse(d, ref_path=d / "ref.jpg", out_dir=d / "res4", debug=False)
        check(any("listed again" in w for w in meta4["warnings"]), "duplicate name warned")
        check(any("unreadable" in w for w in meta4["warnings"]), "bad row warned")

        print("7: reference against itself")
        d5 = Path(tmp) / "self"
        d5.mkdir()
        shutil.copy(d / "ref.jpg", d5 / "000001_20261213_182340.jpg")
        rows5, _ = analyze.analyse(d5, ref_path=d / "ref.jpg", out_dir=d5 / "res", debug=False)
        check(rows5[0]["coverage_pct"] < 0.05 and rows5[0]["objects"] == 0,
              f"no growth on the reference itself (coverage {rows5[0]['coverage_pct']} %)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
