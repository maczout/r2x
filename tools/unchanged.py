"""python tools/unchanged.py reference OUT [--worker CMD] [--response-dir DIR]
python tools/unchanged.py compare BEFORE AFTER

Is r2x's raw output unchanged? For a release that must not change what r2x captures (0.9.1:
docs/briefs/0.9.1.md, Convergence test).

reference  solves r2x's own reference cases (tests/reference, and Response's Marshall.rsp and
           Cm4.rsp) with every stage and every view, one at a time, into OUT/NAME.r2x.txt.
           Run it once with the worker as it was (--worker "python -m r2x.worker" with
           PYTHONPATH at the earlier source) and once as it is, then compare the two folders.
compare    sets every NAME.r2x.txt in AFTER beside the one in BEFORE: they must be the same
           bytes, apart from the r2x-version line. A record missing from BEFORE is reported.
           Exit status 0 when every record is unchanged, 1 otherwise.

The development captures (r2c's archive) are recaptured with r2c's own tools/capture.py and
compared the same way: compare ARCHIVE NEW_ARCHIVE.

Needs what the Wine tests need ($R2X_RESPONSE_DIR, wine, Xvfb, mingw-w64). Two runs at once
need a Wine prefix each (--worker "python -m r2x.worker --prefix DIR").
"""

from __future__ import annotations

import argparse
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REF = ROOT / "tests" / "reference"
VERSION = re.compile(rb"^r2x-version: [^\r\n]*", re.M)

# (name, input: a path under tests/reference, a file of Response's own, or None for File > New;
# the worker's options). The cases of tests/test_worker_wine.py, with every stage.
CASES = [
    ("newbeam", "newbeam/input.r2t", []),
    ("newbeam-axial", "newbeam-axial/saved.r2t", []),
    ("newbeam-axial-flags", "newbeam-axial/input.r2t", ["--initial=-2000,0,0"]),
    ("newbeam-axial-only", "newbeam-axial-only/saved.r2t", []),
    ("newbeam-axial-only-flags", "newbeam-axial-only/input.r2t", ["--increment=-1,0,0"]),
    ("newbeam-csa", "newbeam-csa/saved.r2t", []),
    ("newbeam-csa-flags", "newbeam-csa/input.r2t", ["--factors", "csa"]),
    ("newbeam-us", "newbeam-us/input.r2t", ["--units", "us"]),
    ("newbeam-filenew", None, []),
    ("newbeam-shear", "newbeam-shear/saved.r2t", []),
    ("newbeam-shear-flags", "newbeam-shear/input.r2t", ["--increment=0,1,1"]),
    ("newbeam-shear-only", "newbeam-shear-only/saved.r2t", []),
    ("newbeam-moredetail", "newbeam-moredetail/input.r2t", ["--more-detail", "2"]),
    ("newbeam-axial-shear", "newbeam-axial-shear/input.r2t",
     ["--initial=-1000,0,0", "--increment=0,1,1"]),
    ("newbeam-nmv", "newbeam-nmv/input.r2t", ["--increment=-1,1,1"]),
    ("marshall", "Response:Marshall.rsp", []),
    ("cm4", "Response:Cm4.rsp", []),
    ("dm-n1n", "Response:dm-n1n.rsp", []),
]


def without_version(data: bytes) -> bytes:
    """The record with its r2x-version line's value taken out (the header's second line)."""
    out, n = VERSION.subn(b"r2x-version: -", data, count=1)
    if n != 1 or not data.split(b"\n", 2)[1].startswith(b"r2x-version: "):
        raise ValueError("no r2x-version line where the header has it")
    return out


def reference(a) -> int:
    worker = shlex.split(a.worker)
    a.out.mkdir(parents=True, exist_ok=True)
    failed = 0
    for name, source, options in CASES:
        if source is None:
            inp = ["--new"]
        elif source.startswith("Response:"):
            inp = [str(Path(a.response_dir) / source.split(":", 1)[1])]
        else:
            inp = [str(REF / source)]
        if source is not None and not Path(inp[0]).is_file():
            print(f"{name}: no {inp[0]}: skipped", flush=True)
            continue
        out = a.out / f"{name}.r2x.txt"
        cmd = [*worker, *inp, str(out), "--stage", "all", "--views", "all", *options,
               "--response-dir", str(a.response_dir)]
        t = time.monotonic()
        p = subprocess.run(cmd, capture_output=True, text=True)
        took = time.monotonic() - t
        if p.returncode != 0 or not out.is_file():
            failed += 1
            print(f"{name}: FAILED (exit {p.returncode}) {p.stderr.strip()[-300:]}", flush=True)
        else:
            print(f"{name}: {took:.0f} s, {out.stat().st_size} bytes", flush=True)
    return 1 if failed else 0


def compare(a) -> int:
    after = sorted(a.after.glob("*.r2x.txt"))
    same, differ, missing = 0, [], []
    for new in after:
        old = a.before / new.name
        if not old.is_file():
            missing.append(new.name)
            continue
        x, y = old.read_bytes(), new.read_bytes()
        if without_version(x) == without_version(y):
            same += 1
        else:
            differ.append(new.name)
            xs, ys = without_version(x).split(b"\n"), without_version(y).split(b"\n")
            first = next((i for i, (p, q) in enumerate(zip(xs, ys)) if p != q),
                         min(len(xs), len(ys)))
            n = sum(p != q for p, q in zip(xs, ys)) + abs(len(xs) - len(ys))
            print(f"DIFFERS {new.name}: {n} lines, the first at line {first + 1}:")
            print(f"    before: {xs[first][:120]!r}" if first < len(xs) else "    before: (ends)")
            print(f"    after:  {ys[first][:120]!r}" if first < len(ys) else "    after:  (ends)")
    for name in missing:
        print(f"NOT IN BEFORE {name}")
    versions = {VERSION.search(p.read_bytes()).group().decode() for p in after}
    print(f"{len(after)} records in {a.after} ({', '.join(sorted(versions))}): {same} unchanged "
          f"apart from the r2x-version line, {len(differ)} differ, {len(missing)} not in "
          f"{a.before}")
    return 0 if after and not differ and not missing else 1


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("reference")
    r.add_argument("out", type=Path)
    r.add_argument("--worker", default=f"{sys.executable} -m r2x.worker")
    r.add_argument("--response-dir", default=os.environ.get("R2X_RESPONSE_DIR"))
    r.set_defaults(func=reference)
    c = sub.add_parser("compare")
    c.add_argument("before", type=Path)
    c.add_argument("after", type=Path)
    c.set_defaults(func=compare)
    a = p.parse_args()
    if a.command == "reference" and not a.response_dir:
        p.error("--response-dir or $R2X_RESPONSE_DIR is required")
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
