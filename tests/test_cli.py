"""The command line by both routes, with tests/fake_docker.py standing in for Docker and
tests/fake_worker.py for the worker under Wine (no Wine needed)."""
import hashlib
import io
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

import conftest
from r2x import __version__, cli, record, response
from r2x.notice import DISCLAIMER
from r2x.settings import Settings
from r2x.cli import (build_parser, expand_inputs, join_pair_values, main, overall_status,
                     record_path, report_path, UsageError, windows_to_wsl)
from r2x.display import Display
from r2x.progress import Event
from r2x.stages import PEAK, parse_stages
from r2x.views import ALL as ALL_VIEWS, parse_views

HERE = Path(__file__).parent
FAKE_DOCKER = f'"{sys.executable}" "{HERE / "fake_docker.py"}"'
FAKE_WORKER = f'"{sys.executable}" "{HERE / "fake_worker.py"}"'


def parse(*argv):
    return build_parser().parse_args(join_pair_values(["solve", *argv]))


# -- arguments ----------------------------------------------------------------------------------
def test_version(capsys):
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--version"])
    assert __version__ in capsys.readouterr().out


def test_defaults():
    a = parse("a.r2t", "b.rsp")
    assert a.inputs == ["a.r2t", "b.rsp"] and a.stage == PEAK and a.parallel == 1
    assert a.out is None and not (a.stdout or a.overwrite or a.quiet or a.report)
    assert a.units is None and a.initial is None and a.image == cli.DEFAULT_IMAGE
    assert cli.DEFAULT_IMAGE == f"ghcr.io/maczout/r2x:{__version__}"
    assert a.views == ALL_VIEWS


def test_options():
    a = parse("a.r2t", "--stage", "peak,0-5", "--out", "res", "-p", "4", "-q", "--overwrite",
              "--units", "US", "--factors", "csa", "--initial", "-2000,0,0", "--increment",
              "0,-1.5,1", "--more-detail", "3")
    assert a.stage == parse_stages("peak,0-5") and a.out == Path("res") and a.parallel == 4
    assert a.quiet and a.overwrite and a.units == "us" and a.factors == "csa"
    assert a.initial == (-2000.0, 0.0, 0.0) and a.increment == (0.0, -1.5, 1.0)
    assert a.more_detail == 3 and parse("x.r2t").more_detail == 0
    assert parse("x.r2t", "--more-detail", "MAX").more_detail == "max"
    assert parse("--initial=-5,1,2", "x.r2t").initial == (-5.0, 1.0, 2.0)
    assert parse("x.r2t", "--increment", "0,0,0").increment == (0, 0, 0)   # the initial load alone
    assert parse("x.r2t", "--views", "No-Shear,cracking").views == parse_views("cracking,no-shear")


@pytest.mark.parametrize("argv, message", [
    (["--stage", "30-20"], "runs backwards"),
    (["--stage", "x"], "'x'"),
    (["--stage", "1,,2"], "empty item"),
    (["-p", "0"], "1 or more"),
    (["--parallel", "two"], "1 or more"),
    (["--initial", "5"], "expected N,M,V"),
    (["--increment", "0,1"], "add V, e.g. 0,1,0"),
    (["--initial", "-2000,0"], "add V, e.g. -2000,0,0"),
    (["--more-detail", "-1"], "whole number of presses"),
    (["--more-detail", "some"], "whole number of presses"),
    (["--units", "imperial"], "invalid choice"),
    (["--views", "mohr"], "'mohr' in 'mohr': use all, or any of general"),
    (["--views", ""], "an empty item"),
    (["--stag", "all"], "unrecognized arguments"),       # no abbreviations
])
def test_usage_errors_exit_2(argv, message, capsys):
    with pytest.raises(SystemExit) as e:
        parse("a.r2t", *argv)
    assert e.value.code == 2 and message in capsys.readouterr().err


def test_help_matches_spec(capsys):
    """`r2x solve --help` is the text in the user guide (docs/guide.md), plus a note of its
    own."""
    spec = (HERE.parent / "docs" / "guide.md").read_text(encoding="utf-8")
    spec = spec[spec.index("```\nusage: r2x solve") + 4:]
    spec = spec[:spec.index("```")]
    with pytest.raises(SystemExit):
        build_parser().parse_args(["solve", "--help"])
    text = capsys.readouterr().out
    for note in ("With several inputs, the most serious: 1, then 2, then 3.\n",):
        assert note in text
        text = text.replace(note, "")
    assert text == spec


def test_windows_to_wsl():
    assert windows_to_wsl(r"C:\Users\maczo\cases\Liping LB1.rsp") == \
        "/mnt/c/Users/maczo/cases/Liping LB1.rsp"
    assert windows_to_wsl(r"D:\x") == "/mnt/d/x"
    with pytest.raises(UsageError):
        windows_to_wsl(r"\\wsl$\Ubuntu\home\x.r2t")


def test_expand_inputs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for n in ("b.r2t", "a.r2t", "c.rsp"):
        Path(n).write_text("x")
    assert [p.name for p in expand_inputs(["*.r2t"])] == ["a.r2t", "b.r2t"]
    assert [p.name for p in expand_inputs(["c.rsp", "*.rsp"])] == ["c.rsp"]   # no duplicates
    with pytest.raises(UsageError):
        expand_inputs(["*.xyz"])
    with pytest.raises(UsageError):
        expand_inputs(["missing.r2t"])


def test_record_path_without_input():
    assert record_path(None, None) == Path("newbeam.r2x.txt")
    assert record_path(None, Path("res")) == Path("res/newbeam.r2x.txt")


def test_report_path():
    assert report_path(Path("res/Newbeam.r2x.txt")) == Path("res/Newbeam.r2x.html")
    assert report_path(Path("a.r2x.txt.r2x.txt")) == Path("a.r2x.txt.r2x.html")


def test_record_path():
    assert record_path(Path("cases/Newbeam.r2t"), None) == Path("cases/Newbeam.r2x.txt")
    assert record_path(Path("cases/Newbeam.r2t"), Path("res")) == Path("res/Newbeam.r2x.txt")


def test_overall_status():
    assert overall_status([]) == 0 and overall_status([0, 0]) == 0
    assert overall_status([0, 3]) == 3 and overall_status([3, 2, 0]) == 2
    assert overall_status([3, 2, 1, 0]) == 1


# -- running, through the fake docker -----------------------------------------------------------
@pytest.fixture
def cases(tmp_path, monkeypatch):
    monkeypatch.setenv("R2X_DOCKER", FAKE_DOCKER)
    monkeypatch.delenv("FAKE_DOCKER_MODE", raising=False)
    d = tmp_path / "cases"
    d.mkdir()
    for name, text in [("beam", "ok"), ("bad", "fail"), ("scope", "outofscope"), ("crash", "crash"),
                       ("noout", "noout"), ("noreport", "noreport"), ("slow1", "slow"),
                       ("slow2", "slow"), ("hang", "hang")]:
        (d / f"{name}.r2t").write_text(text)
    return d


def r2x(*argv):
    """Run r2x in a subprocess: returns (exit status, stdout bytes, stderr text)."""
    env = dict(os.environ, PYTHONPATH=str(HERE.parent / "src"))
    p = subprocess.run([sys.executable, "-m", "r2x.cli", *argv], capture_output=True, env=env)
    return p.returncode, p.stdout, p.stderr.decode()


def test_solve_writes_record_next_to_input(cases):
    status, out, err = r2x("solve", str(cases / "beam.r2t"))
    rec = record.read(cases / "beam.r2x.txt")
    assert status == 0 and out == b""
    assert rec.stages() == [7] and rec.header["input-name"] == "beam.r2t"
    assert f"[beam] solved: 10 stages, peak 7 -> {cases / 'beam.r2x.txt'}" in err
    assert "\r" not in err                     # no spinner when stderr is not a terminal


def test_views_reach_the_worker(cases):
    """--views goes into the container's command line; the fake worker writes it back."""
    status, _, _ = r2x("solve", str(cases / "beam.r2t"))
    assert status == 0 and record.read(cases / "beam.r2x.txt").header["views"] == \
        "general,cracking,reinforcement,no-shear"
    status, _, _ = r2x("solve", str(cases / "beam.r2t"), "--views", "no-shear,general",
                       "--overwrite")
    assert status == 0 and record.read(cases / "beam.r2x.txt").header["views"] == \
        "general,no-shear"


def test_stage_and_out(cases, tmp_path):
    status, _, _ = r2x("solve", str(cases / "beam.r2t"), "--stage", "all",
                       "--out", str(tmp_path / "res" / "deep"))
    assert status == 0
    assert record.read(tmp_path / "res" / "deep" / "beam.r2x.txt").stages() == list(range(10))


def test_existing_record_needs_overwrite(cases):
    (cases / "beam.r2x.txt").write_text("old")
    status, _, err = r2x("solve", str(cases / "beam.r2t"))
    assert status == 2 and "beam.r2x.txt exists; use --overwrite to replace" in err
    assert (cases / "beam.r2x.txt").read_text() == "old"
    status, _, _ = r2x("solve", str(cases / "beam.r2t"), "--overwrite")
    assert status == 0 and record.read(cases / "beam.r2x.txt").stages() == [7]


@pytest.mark.parametrize("name, status, message", [
    ("bad", 1, "[bad] failed: Response shows a dialog 'Invalid File'"),
    ("scope", 3, "[scope] out of scope: an analysis r2x does not cover"),
    ("crash", 1, "[crash] failed: exit status 1: Traceback (most recent call last): / "
                 "RuntimeError: boom"),
    ("noout", 1, "[noout] failed: the container finished but wrote no noout.r2x.txt"),
])
def test_failures(cases, name, status, message):
    code, _, err = r2x("solve", str(cases / f"{name}.r2t"))
    assert code == status and message in err
    assert not (cases / f"{name}.r2x.txt").exists()


def test_report(cases, tmp_path):
    code, _, err = r2x("solve", str(cases / "beam.r2t"), "--report", "--stage", "all")
    assert code == 0, err
    assert record.read(cases / "beam.r2x.txt").stages() == list(range(10))
    assert (cases / "beam.r2x.html").read_text(encoding="utf-8").startswith("<!doctype html>")
    assert f"-> {cases / 'beam.r2x.txt'}, beam.r2x.html (" in err
    # an existing report is a result too
    (cases / "beam.r2x.txt").unlink()
    code, _, err = r2x("solve", str(cases / "beam.r2t"), "--report")
    assert code == 2 and "beam.r2x.html exists" in err
    code, _, _ = r2x("solve", str(cases / "beam.r2t"))          # no report asked for: no clash
    assert code == 0
    code, _, _ = r2x("solve", str(cases / "beam.r2t"), "--report", "--overwrite",
                     "--out", str(tmp_path / "res"))
    assert code == 0 and (tmp_path / "res" / "beam.r2x.html").exists()
    code, _, err = r2x("solve", str(cases / "noreport.r2t"), "--report")
    assert code == 1 and "wrote no noreport.r2x.html" in err


def test_stage_past_last_is_a_usage_error(cases):
    code, _, err = r2x("solve", str(cases / "beam.r2t"), "--stage", "12")
    assert code == 2 and "[beam] usage error: stage 12 is past the last stage, 9" in err


def test_several_inputs_and_summary(cases):
    code, _, err = r2x("solve", str(cases / "beam.r2t"), str(cases / "scope.r2t"),
                       str(cases / "bad.r2t"), "-p", "3")
    assert code == 1
    assert "r2x: 1 of 3 solved, 1 failed, 1 out of scope" in err
    code, _, err = r2x("solve", str(cases / "beam.r2t"), str(cases / "scope.r2t"), "--overwrite")
    assert code == 3


def test_glob_and_parallel(cases):
    code, _, err = r2x("solve", str(cases / "slow*.r2t"), "--parallel", "2")
    assert code == 0 and "r2x: 2 of 2 solved" in err
    assert (cases / "slow1.r2x.txt").exists() and (cases / "slow2.r2x.txt").exists()


def test_quiet_shows_errors_only(cases):
    code, _, err = r2x("solve", str(cases / "beam.r2t"), str(cases / "scope.r2t"), "-q")
    assert code == 3 and err.strip().splitlines() == [
        "[scope] out of scope: an analysis r2x does not cover"]


def test_stdout(cases):
    code, out, err = r2x("solve", str(cases / "beam.r2t"), "--stdout", "--stage", "0,9")
    assert code == 0 and record.decode(out).stages() == [0, 9]
    assert b"\r\n" in out and "-> stdout" in err
    assert sorted(p.name for p in cases.iterdir()) == sorted(
        p.name for p in cases.iterdir() if not p.name.endswith(".r2x.txt"))   # no files
    code, out, err = r2x("solve", str(cases / "bad.r2t"), "--stdout")
    assert code == 1 and out == b""


@pytest.mark.parametrize("argv, message", [
    (["slow*.r2t", "--stdout"], "--stdout takes one input; 2 given"),
    (["beam.r2t", "--stdout", "--out", "x"], "--out does not apply"),
    (["beam.r2t", "--stdout", "--report"], "--report does not apply"),
    (["nothing*.r2t"], "no files match"),
    (["beam.r2t", str(Path(".") / "beam.r2t"), "be*.r2t"], ""),  # same file thrice: once
])
def test_command_line_problems(cases, monkeypatch, argv, message):
    monkeypatch.chdir(cases)
    code, out, err = r2x("solve", *argv)
    if message:
        assert code == 2 and message in err and out == b""
    else:
        assert code == 0


def test_main_in_process(cases, capsys):
    assert main(["solve", str(cases / "beam.r2t"), "-q"]) == 0
    assert main(["solve", str(cases / "beam.r2t")]) == 2
    assert "exists" in capsys.readouterr().err


def test_no_input_means_a_new_section(cases, monkeypatch):
    monkeypatch.chdir(cases)
    code, _, err = r2x("solve", "--factors", "csa")
    rec = record.read(cases / "newbeam.r2x.txt")
    assert code == 0 and rec.header["input-name"] == "File > New"
    assert rec.header["factors"] == "csa" and "[newbeam] solved" in err
    code, _, err = r2x("solve")
    assert code == 2 and "use --overwrite" in err
    code, out, _ = r2x("solve", "--stdout")
    assert code == 0 and record.decode(out).header["input-name"] == "File > New"
    code, _, _ = r2x("solve", "--out", "res")
    assert code == 0 and (cases / "res" / "newbeam.r2x.txt").exists()


def test_settings_reach_the_worker(cases):
    code, out, err = r2x("solve", str(cases / "beam.r2t"), "--stdout", "--units", "US",
                         "--factors", "csa", "--initial", "-2000,0,0", "--increment",
                         "0,-1.5,2", "--more-detail", "max")
    assert code == 0, err
    h = record.decode(out).header
    assert (h["units"], h["factors"], h["initial"], h["increment"], h["more-detail"]) == (
        "us", "csa", "-2000,0,0", "0,-1.5,2", "max")
    code, out, _ = r2x("solve", str(cases / "beam.r2t"), "--stdout")
    h = record.decode(out).header
    assert "units" not in h and h["more-detail"] == "0"   # nothing given, nothing passed


def test_health(cases):
    code, out, _ = r2x("health")
    assert code == 0 and b"r2x client" in out and b'"r2x_version": "fake"' in out
    assert b"Response-2000: " in out and b'"response_dir": "' in out    # mounted
    assert " ".join(DISCLAIMER.split()[:4]).encode() in out           # the disclaimer


# -- the Wine route: the worker on this machine --------------------------------------------------
@pytest.fixture
def wine_cases(cases, wine_route, monkeypatch):
    """The cases by the Wine route, with a stand-in for the worker; Docker is not to be found."""
    monkeypatch.setenv("R2X_WORKER", FAKE_WORKER)
    return cases


def test_stdout_by_the_wine_route_is_what_docker_gives(cases, monkeypatch):
    """r2's one call, `r2x solve FILE [options] --stdout`, by both routes: the same record."""
    argv = ["solve", str(cases / "beam.r2t"), "--stage", "all", "--views", "all", "--increment",
            "0,1,1", "--stdout"]
    code, by_docker, err = r2x(*argv)
    assert code == 0, err
    monkeypatch.setenv("R2X_RESPONSE_DIR", os.environ["R2X_RESPONSE"])
    monkeypatch.setenv("R2X_WORKER", FAKE_WORKER)
    monkeypatch.setenv("R2X_DOCKER", "/nowhere/docker")
    code, by_wine, err = r2x(*argv)
    assert code == 0, err
    assert by_wine == by_docker and record.decode(by_wine).stages() == list(range(10))
    assert record.decode(by_wine).header["increment"] == "0,1,1"


def test_stdout_passes_the_workers_progress_on(wine_cases):
    """With stderr not a terminal, a program running r2x sees where the solve is."""
    code, out, err = r2x("solve", str(wine_cases / "beam.r2t"), "--stage", "0,9", "--stdout")
    assert code == 0, err
    assert err.splitlines() == ["r2x: solving", "r2x: solved: 10 stages, peak 7",
                                "r2x: stage 0 (1/2)", "r2x: stage 9 (2/2)",
                                "[beam] solved: 10 stages, peak 7 -> stdout (" +
                                err.splitlines()[-1].split("(")[-1]]
    code, out, err = r2x("solve", str(wine_cases / "beam.r2t"), "--stdout", "-q")
    assert code == 0 and err == "" and out


def test_files_and_a_report_by_the_wine_route(wine_cases, tmp_path):
    code, out, err = r2x("solve", str(wine_cases / "beam.r2t"), "--report", "--out",
                         str(tmp_path / "res"))
    assert code == 0, err
    assert out == b"" and err.startswith("[beam] solved: 10 stages, peak 7 -> ")
    assert record.read(tmp_path / "res" / "beam.r2x.txt").stages() == [7]
    assert (tmp_path / "res" / "beam.r2x.html").is_file()


@pytest.mark.parametrize("name, status, message", [
    ("bad", 1, "[bad] failed: Response shows a dialog 'Invalid File'"),
    ("scope", 3, "[scope] out of scope: an analysis r2x does not cover"),
    ("crash", 1, "[crash] failed: exit status 1: Traceback"),
    ("noout", 1, "[noout] failed: the worker finished but wrote no noout.r2x.txt"),
])
def test_failures_by_the_wine_route(wine_cases, name, status, message):
    code, out, err = r2x("solve", str(wine_cases / f"{name}.r2t"), "--stdout")
    assert code == status and message in err and out == b""


def test_no_input_by_the_wine_route(wine_cases, monkeypatch):
    monkeypatch.chdir(wine_cases)
    code, out, err = r2x("solve", "--stdout")
    assert code == 0 and record.decode(out).header["input-name"] == "File > New"


def test_several_inputs_by_the_wine_route_go_one_at_a_time(wine_cases):
    t = time.monotonic()
    code, _, err = r2x("solve", str(wine_cases / "slow*.r2t"), "-p", "2")
    assert code == 0 and "r2x: 2 of 2 solved" in err
    assert "r2x: note: under Wine on this machine, inputs are solved one at a time" in err
    assert time.monotonic() - t > 2          # each takes a second: not at once


def test_the_route_can_be_set_once_with_setup(unlinked, cases, monkeypatch):
    """r2x's own setting, for where $R2X_RESPONSE_DIR is not set: r2x setup --route wine."""
    monkeypatch.setenv("R2X_WORKER", FAKE_WORKER)
    monkeypatch.setenv("R2X_DOCKER", "/nowhere/docker")
    code, out, err = r2x("setup", "--response", str(unlinked), "--allow-unverified")
    assert code == 2 and "cannot run '/nowhere/docker'" in err       # the Docker route
    code, out, err = r2x("setup", "--route", "wine")
    saved = json.loads(Path(os.environ["R2X_CONFIG"]).read_text())
    assert saved == {"response": str(unlinked.resolve()), "allow_unverified": True,
                     "route": "wine"}
    # the unverified build that setup allowed is allowed in the worker too
    code, out, err = r2x("solve", str(cases / "beam.r2t"), "--stdout")
    assert code == 0 and record.decode(out).stages() == [7], err
    code, out, err = r2x("setup", "--route", "docker")
    assert r2x("solve", str(cases / "beam.r2t"), "--stdout")[0] == 1   # Docker again: not here


def test_an_unverified_build_needs_allowing_by_the_wine_route_too(unlinked, cases, monkeypatch):
    monkeypatch.setenv("R2X_RESPONSE_DIR", str(unlinked))
    monkeypatch.setenv("R2X_WORKER", FAKE_WORKER)
    code, _, err = r2x("solve", str(cases / "beam.r2t"), "--stdout")
    assert code == 2 and "--allow-unverified" in err
    monkeypatch.setenv("R2X_ALLOW_UNVERIFIED", "1")
    assert r2x("solve", str(cases / "beam.r2t"), "--stdout")[0] == 0
    monkeypatch.setenv("R2X_RESPONSE_DIR", str(unlinked / "nowhere"))
    code, _, err = r2x("solve", str(cases / "beam.r2t"), "--stdout")
    assert code == 2 and "no folder" in err and "$R2X_RESPONSE_DIR names it" in err


# -- r2x health --quick: ready or not, with nothing run -----------------------------------------
@pytest.fixture
def tripwire(tmp_path, monkeypatch):
    """A docker that records being run: health --quick must not run it."""
    ran = tmp_path / "docker-ran"
    script = tmp_path / "docker"
    script.write_text(f"#!/bin/sh\necho ran >> '{ran}'\nexit 1\n")
    script.chmod(0o755)
    monkeypatch.setenv("R2X_DOCKER", str(script))
    return ran


def programs(folder: Path, *names: str) -> str:
    """A PATH with only these programs on it."""
    folder.mkdir()
    for name in names:
        (folder / name).write_text("#!/bin/sh\nexit 1\n")
        (folder / name).chmod(0o755)
    return str(folder)


@pytest.mark.skipif(os.name == "nt", reason="uses shell scripts as programs")
def test_health_quick_by_the_docker_route(tripwire):
    code, out, err = r2x("health", "--quick")
    assert code == 0, err
    assert out.decode().splitlines() == [
        f"r2x: {__version__}", f"response: {os.environ['R2X_RESPONSE']}",
        "linked-in: $R2X_RESPONSE",
        "response-exe: " + ("verified" if conftest.REAL else "not verified, allowed"),
        "route: docker", f"image: ghcr.io/maczout/r2x:{__version__}", "ready: yes"]
    assert err == "" and not tripwire.exists()                # nothing was run


@pytest.mark.skipif(os.name == "nt", reason="uses shell scripts as programs")
def test_health_quick_by_the_wine_route(tripwire, wine_route, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))                 # no helper built yet
    monkeypatch.setenv("PATH", programs(tmp_path / "bin", "wine", "wineserver", "Xvfb",
                                        "i686-w64-mingw32-gcc"))
    code, out, err = r2x("health", "--quick")
    assert code == 0, err
    lines = out.decode().splitlines()
    assert lines[1:3] == [f"response: {os.environ['R2X_RESPONSE_DIR']}",
                          "linked-in: $R2X_RESPONSE_DIR"]
    assert lines[-2:] == ["route: wine", "ready: yes"] and not any("image" in l for l in lines)
    # what the route needs and is not here: status 1, and which
    monkeypatch.setenv("PATH", programs(tmp_path / "less", "wine"))
    code, out, err = r2x("health", "--quick")
    assert code == 1 and out.decode().splitlines()[-2:] == ["route: wine", "ready: no"]
    assert "r2x: not ready: Wine on this machine needs wineserver, Xvfb, i686-w64-mingw32-gcc" \
        in err
    assert not tripwire.exists()


@pytest.mark.skipif(os.name == "nt", reason="uses shell scripts as programs")
def test_health_quick_when_not_ready(unlinked, tripwire, monkeypatch):
    code, out, err = r2x("health", "--quick")                 # not linked
    assert code == 2 and out.decode().splitlines() == [f"r2x: {__version__}", "ready: no"]
    assert "r2x: not ready: Response-2000 is not linked: r2x setup --response FOLDER" in err
    monkeypatch.setenv("R2X_RESPONSE", str(unlinked))         # a build that is not verified
    code, out, err = r2x("health", "--quick")
    assert code == 2 and b"response-exe: not verified\n" in out and b"ready: no" in out
    assert "--allow-unverified" in err
    monkeypatch.setenv("R2X_ALLOW_UNVERIFIED", "1")
    monkeypatch.setenv("R2X_DOCKER", "/nowhere/docker")       # linked, and no docker
    code, out, err = r2x("health", "--quick")
    assert code == 1 and b"route: docker" in out and b"ready: no" in out
    assert "needs /nowhere/docker, not found on this machine" in err
    assert not tripwire.exists()
    assert not Path(os.environ["R2X_CONFIG"]).exists()        # and nothing was written


# -- an interrupt ends quietly --------------------------------------------------------------------
def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def stop_a_solve(cases, tmp_path, stop: int, *options) -> tuple[int, bytes, str, int]:
    """Start `r2x solve hang.r2t`, stop it once its worker is solving, and return r2x's exit
    status, stdout, stderr and the worker's process ID."""
    pid_file = tmp_path / "worker.pid"
    env = dict(os.environ, PYTHONPATH=str(HERE.parent / "src"), FAKE_WORKER_PID=str(pid_file))
    p = subprocess.Popen([sys.executable, "-m", "r2x.cli", "solve", str(cases / "hang.r2t"),
                          *options], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    for _ in range(200):
        if pid_file.is_file() and pid_file.read_text():
            break
        time.sleep(0.05)
    worker = int(pid_file.read_text())
    assert alive(worker)
    p.send_signal(stop)
    out, err = p.communicate(timeout=20)
    return p.returncode, out, err.decode(), worker


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
@pytest.mark.parametrize("route", ["docker", "wine"])
@pytest.mark.parametrize("stop", [signal.SIGTERM, signal.SIGINT])
def test_an_interrupt_ends_quietly(cases, tmp_path, monkeypatch, route, stop):
    """SIGTERM is how r2 stops a kernel; SIGINT is Ctrl+C. No traceback, the worker gone
    (which shuts down its Wine and Xvfb: tests/test_cli_wine.py), no record, status 1."""
    if route == "wine":
        monkeypatch.setenv("R2X_RESPONSE_DIR", os.environ["R2X_RESPONSE"])
        monkeypatch.setenv("R2X_WORKER", FAKE_WORKER)
    code, out, err, worker = stop_a_solve(cases, tmp_path, stop, "--stdout")
    assert code == 1 and out == b""
    assert err.splitlines()[-1] == "r2x: stopped" and "Traceback" not in err
    assert "failed" not in err                      # one line says it, not one per input too
    assert not alive(worker)


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
def test_an_interrupt_with_several_inputs_leaves_no_record(cases, tmp_path):
    code, out, err, worker = stop_a_solve(cases, tmp_path, signal.SIGTERM,
                                          str(cases / "slow*.r2t"), "-p", "3")
    assert code == 1 and err.splitlines()[-1] == "r2x: stopped" and "Traceback" not in err
    assert not alive(worker) and not (cases / "hang.r2x.txt").exists()


def test_ctrl_c_on_the_command_line_stops_without_a_traceback(monkeypatch, capsys):
    def interrupted(a):
        raise KeyboardInterrupt
    monkeypatch.setattr(cli, "cmd_health", interrupted)
    assert cli.main(["health"]) == 1
    assert capsys.readouterr().err == "r2x: stopped\n"


def test_display_passes_progress_on_when_asked():
    out = io.StringIO()
    with Display(out, live=False, echo=True) as d:
        job = d.add("beam")
        d.start(job)
        for e in (Event("note", "creating Wine prefix (first run only)"), Event("solving"),
                  Event("solved", count=10, stage=7), Event("stage", stage=7, done=1, total=1)):
            d.event(job, e)
        d.finish(job, 0, where="stdout")
    lines = out.getvalue().splitlines()
    assert lines[:4] == ["r2x: note: creating Wine prefix (first run only)", "r2x: solving",
                         "r2x: solved: 10 stages, peak 7", "r2x: stage 7 (1/1)"]
    assert lines[4].startswith("[beam] solved: 10 stages, peak 7 -> stdout") and len(lines) == 5


# -- linking Response-2000 (r2x setup) ----------------------------------------------------------
@pytest.fixture
def unlinked(cases, tmp_path, monkeypatch):
    """No folder linked yet, and a Response folder with an r2k.exe that is not a verified build."""
    monkeypatch.delenv("R2X_RESPONSE", raising=False)
    monkeypatch.delenv("R2X_ALLOW_UNVERIFIED", raising=False)
    folder = tmp_path / "My Response"
    folder.mkdir()
    (folder / "r2k.exe").write_bytes(b"another build")
    (folder / "Response.ini").write_text("[Recent File List]\n")
    return folder


def test_not_linked_is_a_usage_error(unlinked, cases):
    code, _, err = r2x("solve", str(cases / "beam.r2t"))
    assert code == 2 and "Response-2000 is not linked: r2x setup --response FOLDER" in err
    code, out, _ = r2x("health")
    assert code == 0 and b"Response-2000: not linked" in out


def test_setup_refuses_an_unverified_build(unlinked, cases):
    code, _, err = r2x("setup", "--response", str(unlinked))
    assert code == 2 and "is not a build of Response-2000 that r2x has been checked" in err
    assert "--allow-unverified" in err and not Path(os.environ["R2X_CONFIG"]).exists()
    code, _, err = r2x("setup", "--response", str(unlinked.parent / "nowhere"))
    assert code == 2 and "no folder" in err
    code, _, err = r2x("setup", "--response", str(cases))
    assert code == 2 and "has no r2k.exe" in err


def test_setup_links_and_solves_with_the_folder_mounted(unlinked, cases):
    code, out, err = r2x("setup", "--response", str(unlinked), "--allow-unverified")
    assert code == 0, err
    assert b"r2k.exe NOT verified" in out and b"allowed (--allow-unverified)" in out
    assert b"image ghcr.io/maczout/r2x:" in out and b": here" in out
    saved = json.loads(Path(os.environ["R2X_CONFIG"]).read_text())
    assert saved == {"response": str(unlinked.resolve()), "allow_unverified": True}
    code, out, err = r2x("solve", str(cases / "beam.r2t"), "--stdout")
    assert code == 0, err
    code, out, _ = r2x("health")
    assert f'"response_dir": "{unlinked.resolve()}"'.encode() in out


def test_setup_pulls_a_missing_image(unlinked, cases, monkeypatch):
    monkeypatch.setenv("FAKE_DOCKER_NO_IMAGE", "1")
    code, out, _ = r2x("setup", "--response", str(unlinked), "--allow-unverified")
    assert code == 0 and b"pulling it" in out and b"fake pull ghcr.io/maczout/r2x:" in out


def test_an_unverified_build_needs_allowing_every_run(unlinked, cases, monkeypatch):
    monkeypatch.setenv("R2X_RESPONSE", str(unlinked))
    code, _, err = r2x("solve", str(cases / "beam.r2t"))
    assert code == 2 and "--allow-unverified" in err
    monkeypatch.setenv("R2X_ALLOW_UNVERIFIED", "1")
    assert r2x("solve", str(cases / "beam.r2t"))[0] == 0


def test_container_command_mounts_response_read_only(tmp_path):
    program = response.read_program(response_folder(tmp_path))
    link = cli.response_mounts(program, allow_unverified=True)
    assert link == ["-v", f"{program.folder.resolve()}:/opt/response:ro",
                    "-e", "R2X_ALLOW_UNVERIFIED=1"]
    cmd = cli.container_command(None, tmp_path / "x.r2x.txt", PEAK, Settings(), "img",
                                link=link)
    after = cmd.index("none") + 1                       # --network none, then the link
    assert cmd[after:after + 4] == link and cmd.index("img") > after + 4


def response_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "Response"
    folder.mkdir()
    for name, data in [("r2k.exe", b"exe"), ("owl.DLL", b"dll"), ("rebar.dat", b"bars"),
                       ("r3g.dtd", b"dtd"), ("Response.ini", b"recent"), ("Newbeam.r2t", b"x"),
                       ("Marshall.rsp", b"y")]:
        (folder / name).write_bytes(data)
    return folder


def test_program_files_are_the_ones_response_reads(tmp_path):
    program = response.read_program(response_folder(tmp_path))
    assert sorted(program.hashes) == ["owl.DLL", "r2k.exe", "r3g.dtd", "rebar.dat"]
    assert not program.verified
    # SHA-256 of sha256sum's lines, sorted by name: reproducible outside r2x
    lines = "".join(f"{response.sha256(tmp_path / 'Response' / n)}  {n}\n"
                    for n in ["owl.DLL", "r2k.exe", "r3g.dtd", "rebar.dat"])
    assert program.files_sha256 == hashlib.sha256(lines.encode()).hexdigest()
    (tmp_path / "Response" / "Response.ini").write_bytes(b"other recent files")
    assert response.read_program(tmp_path / "Response").files_sha256 == program.files_sha256
    assert "rebar.dat" in program.differences() and "msvcp140.dll (missing)" in \
        program.differences()


# -- the status line ----------------------------------------------------------------------------
def test_display_live():
    s = io.StringIO()
    d = Display(s, live=True)
    a, b = d.add("Newbeam"), d.add("Cm4")
    d.start(a)
    d.event(a, Event("solving"))
    d.start(b)
    d.event(a, Event("solved", count=60, stage=56))
    d.event(a, Event("stage", stage=56, done=1, total=1))
    d.tick()
    assert d.status_line() == "/ 0/2 done  [Newbeam] stage 56 (1/1), 0 s  [Cm4] starting, 0 s"
    d.finish(a, 0, where="Newbeam.r2x.txt")
    d.finish(b, 3, "an analysis r2x does not cover")
    d.summary()
    d._clear()
    text = s.getvalue()
    lines = [seg.rsplit("\r", 1)[-1] for seg in text.split("\n")]
    assert lines[0].startswith("[Newbeam] solved: 60 stages, peak 56 -> Newbeam.r2x.txt (")
    assert lines[1] == "[Cm4] out of scope: an analysis r2x does not cover"
    assert lines[2] == "r2x: 1 of 2 solved, 1 out of scope"
    assert text.endswith("\n") or text.rstrip(" \r").endswith("\n")
    assert "\x1b" not in text                   # no escape codes


def test_display_shows_stages_solved_so_far():
    d = Display(io.StringIO(), live=True)
    j = d.add("Cm4")
    d.start(j)
    for e, shown in ((Event("solving"), "solving"), (Event("solving", count=1), "solving: 1 stage"),
                     (Event("solving", count=12), "solving: 12 stages"),
                     (Event("refining", count=80, done=1), "more detail 1: 80 stages")):
        d.event(j, e)
        assert d.status_line().endswith(f"[Cm4] {shown}, 0 s")


def test_display_not_live_has_no_carriage_returns():
    s = io.StringIO()
    d = Display(s, live=False)
    j = d.add("x")
    d.start(j)
    d.event(j, Event("stage", stage=1, done=1, total=2))
    d.event(j, Event("note", "trying again"))
    d.tick()
    d.finish(j, 1, "boom")
    assert s.getvalue() == "[x] note: trying again\n[x] failed: boom\n"


@pytest.mark.skipif(os.name == "nt", reason="uses a pseudo-terminal")
def test_spinner_on_a_terminal(cases):
    """With stderr on a terminal, a status line is drawn and cleared."""
    import pty
    import select
    master, slave = pty.openpty()
    env = dict(os.environ, PYTHONPATH=str(HERE.parent / "src"), COLUMNS="100")
    p = subprocess.Popen([sys.executable, "-m", "r2x.cli", "solve", str(cases / "slow1.r2t")],
                         stdout=subprocess.DEVNULL, stderr=slave, env=env)
    os.close(slave)
    chunks = []
    while True:
        r, _, _ = select.select([master], [], [], 10)
        if not r:
            break
        try:
            data = os.read(master, 4096)
        except OSError:
            break
        if not data:
            break
        chunks.append(data)
    assert p.wait() == 0
    os.close(master)
    text = b"".join(chunks).decode()
    assert "[slow1] solving" in text and "\r" in text
    assert "[slow1] solved: 10 stages, peak 7 ->" in text
