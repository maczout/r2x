"""A stand-in for r2x's worker, for testing the command line's Wine route without Wine:

    R2X_WORKER="python tests/fake_worker.py" R2X_RESPONSE_DIR=FOLDER r2x solve ...

It takes the worker's own command line, (INPUT | --new) RECORD [options], and imitates the
worker as tests/fake_docker.py does in its fake mode: the input's text decides what happens.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from fake_docker import fake_worker


def main(argv: list[str]) -> int:
    if not os.environ.get("R2X_RESPONSE_DIR"):
        raise SystemExit("fake worker: $R2X_RESPONSE_DIR is not set")
    from r2x.response import read_program
    if not read_program(os.environ["R2X_RESPONSE_DIR"]).verified and \
            os.environ.get("R2X_ALLOW_UNVERIFIED") != "1":
        print("r2x: failed: not a build of Response-2000 that r2x has been checked against",
              file=sys.stderr)
        return 1
    inp = None if argv[0] == "--new" else Path(argv[0])
    out = Path(argv[1])
    rest = argv[2:]
    value = lambda key, default=None: rest[rest.index(key) + 1] if key in rest else default
    settings = {}
    for i, arg in enumerate(rest):
        for key in ("units", "factors", "initial", "increment", "more-detail"):
            if arg == f"--{key}":
                settings[key] = rest[i + 1]
            elif arg.startswith(f"--{key}="):
                settings[key] = arg.split("=", 1)[1]
    report = Path(value("--report")) if "--report" in rest else None
    return fake_worker(inp, out, value("--stage", "peak"), settings, report,
                       value("--views", "all"))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
