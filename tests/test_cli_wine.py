"""End-to-end through the command line, by both routes. The Docker route has the real worker
under Wine in place of Docker (tests/fake_docker.py in wine mode); the Wine route is the real
one, as r2 uses it where there is no Docker. Runs where test_worker_wine.py runs."""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from r2x import __version__, record

from test_worker_wine import (CHARTS, NO_SHEAR_KEYS, PREFIX, REF, RESPONSE,  # noqa: F401
                              assert_matches, pytestmark, reference_sections)

HERE = Path(__file__).parent


def r2x(*argv, cwd=None):
    env = dict(os.environ, PYTHONPATH=str(HERE.parent / "src"), FAKE_DOCKER_MODE="wine",
               R2X_DOCKER=f'"{sys.executable}" "{HERE / "fake_docker.py"}"')
    p = subprocess.run([sys.executable, "-m", "r2x.cli", *argv], capture_output=True, env=env,
                       cwd=cwd)
    return p.returncode, p.stdout, p.stderr.decode()


def test_stdout_matches_references():
    """--views reaches the worker: No Shear alone is exactly the hand-captured case."""
    code, out, err = r2x("solve", str(REF / "newbeam" / "input.r2t"), "--stdout", "--views",
                         "no-shear")
    assert code == 0, err
    assert record.decode(out).sections == reference_sections("newbeam", [56], NO_SHEAR_KEYS)


def test_report_through_the_command_line(tmp_path):
    code, _, err = r2x("solve", str(REF / "newbeam" / "input.r2t"), "--report", "--out",
                       str(tmp_path))
    assert code == 0, err
    assert_matches(record.read(tmp_path / "input.r2x.txt"), "newbeam")
    page = (tmp_path / "input.r2x.html").read_text(encoding="utf-8")
    assert page.count("data:image/png;base64,") == 3 + 4       # inputs, then each view


def test_parallel_with_a_shear_input(tmp_path):
    shear = Path(RESPONSE) / "dm-n1n.rsp"
    if not shear.is_file():
        pytest.skip("no dm-n1n.rsp in the Response folder")
    code, _, err = r2x("solve", str(REF / "newbeam" / "input.r2t"), str(shear), "-p", "2",
                       "--out", str(tmp_path), "--more-detail", "1")
    assert code == 0, err
    assert "[dm-n1n] solved: " in err and "r2x: 2 of 2 solved" in err
    assert record.read(tmp_path / "dm-n1n.r2x.txt").header["more-detail"] == "1"
    newbeam = record.read(tmp_path / "input.r2x.txt")
    assert newbeam.header["stage-count"] == "116" and newbeam.header["peak-stage"] == "112"


def test_no_input(tmp_path):
    code, out, err = r2x("solve", "--stdout", cwd=tmp_path)
    assert code == 0, err
    rec = record.decode(out)
    assert rec.header["input-name"] == "File > New" and rec.header["peak-stage"] == "56"
    assert rec.control("moment_phi") == (REF / "newbeam/control/moment_phi.txt").read_bytes()


# -- the Wine route: r2's calls where there is no Docker ------------------------------------------
def by_wine(*argv, cwd=None, env=None):
    """r2x as r2 runs it under Wine directly: $R2X_RESPONSE_DIR set (the wine_route fixture),
    no docker anywhere."""
    env = dict(os.environ, PYTHONPATH=str(HERE.parent / "src"), **(env or {}))
    p = subprocess.run([sys.executable, "-m", "r2x.cli", *argv], capture_output=True, env=env,
                       cwd=cwd)
    return p.returncode, p.stdout, p.stderr.decode()


def test_solve_to_stdout_by_both_routes_is_the_same_record(wine_route, tmp_path, monkeypatch):
    """`r2x solve FILE [options] --stdout`: the record by the Wine route is the reference's
    exports, and byte for byte what the worker writes and what the Docker route gives."""
    argv = ["solve", str(REF / "newbeam" / "input.r2t"), "--stdout", "--views", "no-shear"]
    code, out, err = by_wine(*argv)
    assert code == 0, err
    assert record.decode(out).sections == reference_sections("newbeam", [56], NO_SHEAR_KEYS)
    assert "r2x: solved: 60 stages, peak 56" in err and "r2x: stage 56 (1/1)" in err
    assert "[input] solved: 60 stages, peak 56 -> stdout" in err
    # the worker itself, to a file, as r2 called it until 0.9.1
    worker = subprocess.run([sys.executable, "-m", "r2x.worker", argv[1],
                             str(tmp_path / "w.r2x.txt"), "--views", "no-shear"],
                            capture_output=True,
                            env=dict(os.environ, PYTHONPATH=str(HERE.parent / "src")))
    assert worker.returncode == 0, worker.stderr.decode()
    assert (tmp_path / "w.r2x.txt").read_bytes() == out
    monkeypatch.setenv("R2X_RESPONSE", os.environ["R2X_RESPONSE_DIR"])    # the Docker route
    monkeypatch.delenv("R2X_RESPONSE_DIR")
    code, docker_out, err = r2x(*argv)
    assert code == 0, err
    assert docker_out == out


def test_health_by_the_wine_route(wine_route):
    code, out, err = by_wine("health", "--quick")
    assert code == 0, err
    assert out.decode().splitlines() == [f"r2x: {__version__}", f"response: {RESPONSE}",
                                         "linked-in: $R2X_RESPONSE_DIR",
                                         "response-exe: verified", "route: wine", "ready: yes"]
    code, out, err = by_wine("health")
    assert code == 0, err
    text = out.decode()
    assert "runs Response by: Wine on this machine" in text and "r2k.exe verified" in text
    found = json.loads(text[text.index("{"):])
    assert found["r2x_version"] == __version__ and found["wine_version"].startswith("wine-")
    assert found["response_verified"] is True
    code, out, err = by_wine("setup")
    assert code == 0 and b"Wine on this machine (no image needed)" in out


def of_prefix(prefix: Path) -> list[str]:
    """The processes started for a Wine prefix (Response, Wine's own, Xvfb, the helper): those
    with the prefix in their environment."""
    found = []
    for p in Path("/proc").iterdir():
        if p.name.isdigit() and int(p.name) != os.getpid():
            try:
                if str(prefix).encode() in (p / "environ").read_bytes():
                    found.append((p / "cmdline").read_bytes().replace(b"\0", b" ").decode())
            except OSError:
                pass
    return found


@pytest.mark.parametrize("what", ["r2x solve", "the worker"])
@pytest.mark.parametrize("stop", [signal.SIGTERM, signal.SIGINT])
def test_an_interrupt_leaves_no_wine_or_xvfb_behind(wine_route, tmp_path, what, stop):
    """Stopped while it pages through the stages: no traceback, status 1, no record, and
    nothing of Response, Wine or Xvfb left running."""
    prefix = tmp_path / "prefix"              # a prefix of its own, to tell its processes by
    if (PREFIX / "system.reg").exists():
        shutil.copytree(PREFIX, prefix, symlinks=True)
    out = tmp_path / "out.r2x.txt"
    source = str(REF / "newbeam" / "input.r2t")
    cmd = [sys.executable, "-m", "r2x.cli", "solve", source, "--stage", "all", "--stdout"] \
        if what == "r2x solve" else \
        [sys.executable, "-m", "r2x.worker", source, str(out), "--stage", "all"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         env=dict(os.environ, PYTHONPATH=str(HERE.parent / "src"),
                                  R2X_WINEPREFIX=str(prefix)))
    seen = []
    for line in p.stderr:                     # until it is paging through the stages
        seen.append(line)
        if line.startswith("r2x: stage 3 "):
            break
    assert of_prefix(prefix), "".join(seen)   # Response is running
    p.send_signal(stop)
    rest_out, rest_err = p.communicate(timeout=60)
    err = "".join(seen) + rest_err
    assert p.returncode == 1 and "Traceback" not in err
    assert err.splitlines()[-1] == ("r2x: stopped" if what == "r2x solve"
                                    else "r2x: failed: stopped")
    assert rest_out == "" and not out.exists()
    deadline = time.monotonic() + 10          # Wine's own processes end a moment after it
    while of_prefix(prefix) and time.monotonic() < deadline:
        time.sleep(0.2)
    assert of_prefix(prefix) == []
