"""r2x command line: solves each input with r2x's worker and keeps its raw record.

Using it is in docs/guide.md, and the decisions behind it in docs/history.md. The worker runs
once per input, by one of two routes (r2x/config.py; docs/internals.md, The two routes):

- Docker: in r2x's image, with `docker` (inside WSL on Windows: `wsl --exec docker ...`);
- Wine: on this machine, under Wine directly (`python -m r2x.worker`), where
  $R2X_RESPONSE_DIR names Response's folder or `r2x setup --route wine` was given.

Standard library only.

Response-2000 is the user's own: `r2x setup --response FOLDER` links its program folder once
(r2x/config.py). The Docker route mounts it read-only at /opt/response.

Environment:
  R2X_RESPONSE_DIR     Response-2000's program folder, run under Wine on this machine
  R2X_IMAGE            image name (default ghcr.io/maczout/r2x:VERSION, this client's version)
  R2X_DOCKER           command that runs docker, e.g. "sudo docker" (default: see above)
  R2X_WSL_DISTRO       WSL distribution with Docker (default: WSL's default distribution)
  R2X_RESPONSE         Response-2000's program folder, instead of the one setup linked
  R2X_ALLOW_UNVERIFIED 1: run a build of r2k.exe that r2x has not been checked against
  R2X_CONFIG           the settings file, instead of the usual place (r2x/config.py)
  R2X_WORKER           command that runs the worker under Wine (default: this Python's
                       `python -m r2x.worker`); for tests
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from r2x import __version__, config, progress
from r2x.display import Display, Job
from r2x.notice import DISCLAIMER
from r2x.progress import FAILED, OUT_OF_SCOPE, SOLVED, USAGE
from r2x.response import (ALLOW_ENV, Program, ResponseError, read_program,
                          unverified_message)
from r2x.settings import FACTORS, UNITS, Settings, parse_loads, parse_more_detail
from r2x.stages import StageError, StageSpec, parse_stages
from r2x.stop import quiet_stop
from r2x.views import ViewError, format_views, parse_views

DEFAULT_IMAGE = f"ghcr.io/maczout/r2x:{__version__}"   # the published image, this version
RECORD_SUFFIX = ".r2x.txt"
REPORT_SUFFIX = ".r2x.html"
NEW_NAME = "newbeam"     # record name without an input: Response's name for a new section


class UsageError(Exception):
    """A problem with the command line, found before anything runs (exit status 2)."""


# -- docker -------------------------------------------------------------------------------------
def wsl_prefix() -> list[str]:
    distro = os.environ.get("R2X_WSL_DISTRO")
    return ["wsl"] + (["-d", distro] if distro else []) + ["--exec"]


def docker_command() -> list[str]:
    if os.environ.get("R2X_DOCKER"):
        return shlex.split(os.environ["R2X_DOCKER"])
    return wsl_prefix() + ["docker"] if os.name == "nt" else ["docker"]


def windows_to_wsl(path: str, automount: str = "/mnt") -> str:
    """C:\\Users\\x\\a b.r2t -> /mnt/c/Users/x/a b.r2t (WSL's default drive mounts)."""
    p = PureWindowsPath(path)
    if not p.drive or not p.drive.endswith(":") or len(p.drive) != 2:
        raise UsageError(f"cannot map {path} into WSL (only drive-letter paths are supported)")
    return f"{automount}/{p.drive[0].lower()}/" + "/".join(p.parts[1:])


def docker_path(p: Path) -> str:
    """Path as the Docker daemon sees it."""
    p = p.resolve()
    if os.name == "nt" and not os.environ.get("R2X_DOCKER"):
        return windows_to_wsl(str(p))
    return str(p)


# -- Response-2000, linked ------------------------------------------------------------------------
NOT_LINKED = ("Response-2000 is not linked: r2x setup --response FOLDER, where FOLDER is its "
              "program folder (the one with r2k.exe)")


@dataclass
class Linked:
    """The linked Response-2000 and the route the worker runs by (r2x/config.py)."""
    program: Program
    allow_unverified: bool
    route: str = config.DOCKER      # config.WINE or config.DOCKER
    source: str = ""                # where the folder came from, for messages


def read_link() -> Linked:
    """The linked program folder, read and hashed. Raises UsageError if there is none."""
    try:
        link = config.link()
    except ValueError as e:
        raise UsageError(str(e))
    if link.folder is None:
        raise UsageError(NOT_LINKED)
    try:
        program = read_program(link.folder)
    except (ResponseError, OSError) as e:
        if link.source == f"${config.WORKER_ENV}":
            raise UsageError(f"{e} (${config.WORKER_ENV} names it)")
        raise UsageError(f"{e} (linked in {link.source}; r2x setup --response FOLDER links "
                         f"another)")
    return Linked(program, link.allow_unverified, link.route, link.source)


def linked() -> Linked:
    """The linked program folder, checked: an unverified r2k.exe is refused unless allowed."""
    link = read_link()
    if not link.program.verified and not link.allow_unverified:
        raise UsageError(unverified_message(link.program))
    return link


def linked_program() -> tuple[Program, bool]:
    """The linked program folder, checked, and whether an unverified r2k.exe is allowed."""
    link = linked()
    return link.program, link.allow_unverified


def response_mounts(program: Program, allow_unverified: bool) -> list[str]:
    """docker run options that give the container the program folder, read-only."""
    allow = ["-e", f"{ALLOW_ENV}=1"] if allow_unverified and not program.verified else []
    return ["-v", f"{docker_path(program.folder)}:/opt/response:ro", *allow]


def linked_mounts() -> list[str]:
    return response_mounts(*linked_program())


def wine_env(link: Linked) -> dict[str, str]:
    """The worker's environment under Wine directly: Response's folder, and an unverified
    r2k.exe allowed if the link allows it (as docker run -e does on the other route)."""
    env = dict(os.environ, **{config.WORKER_ENV: str(link.program.folder)})
    if link.allow_unverified and not link.program.verified:
        env[ALLOW_ENV] = "1"
    return env


def route_missing(route: str) -> list[str]:
    """What the route needs and this machine does not have, looked for and not run."""
    if route == config.DOCKER:
        docker = docker_command()[0]
        return [] if shutil.which(docker) else [docker]
    missing = [name for name in ("wine", "wineserver", "Xvfb") if not shutil.which(name)]
    from r2x.worker.runner import default_cache, helper_path     # standard library only
    if not helper_path(default_cache()).is_file() and not shutil.which("i686-w64-mingw32-gcc"):
        missing.append("i686-w64-mingw32-gcc (mingw-w64, to build r2x's helper)")
    return missing


def describe_route(route: str, image: str) -> str:
    if route == config.WINE:
        return "Wine on this machine"
    return f"Docker ({' '.join(docker_command())}), image {image}"


# -- inputs and outputs -------------------------------------------------------------------------
def expand_inputs(patterns: list[str]) -> list[Path]:
    """Expand globs here: PowerShell and cmd pass *.r2t through unexpanded."""
    out: list[Path] = []
    for pat in patterns:
        matches = sorted(glob.glob(pat)) if glob.has_magic(pat) else [pat]
        if not matches:
            raise UsageError(f"no files match {pat}")
        for m in matches:
            p = Path(m)
            if not p.is_file():
                raise UsageError(f"not a file: {m}")
            if p.resolve() not in [q.resolve() for q in out]:
                out.append(p)
    return out


def job_name(inp: Path | None) -> str:
    return inp.stem if inp is not None else NEW_NAME


def record_path(inp: Path | None, out: Path | None) -> Path:
    """Where the input's raw record goes (docs/raw-format.md); without an input, the current
    folder."""
    folder = out if out else (inp.parent if inp is not None else Path("."))
    return folder / f"{job_name(inp)}{RECORD_SUFFIX}"


def report_path(record: Path) -> Path:
    """The report goes next to the record: NAME.r2x.html."""
    return record.with_name(record.name.removesuffix(RECORD_SUFFIX) + REPORT_SUFFIX)


def overall_status(statuses: list[int]) -> int:
    """The most serious outcome: failed, then usage error, then out of scope, then solved."""
    for s in (FAILED, USAGE, OUT_OF_SCOPE):
        if s in statuses:
            return s
    return SOLVED


# -- one input ----------------------------------------------------------------------------------
def worker_options(stages: StageSpec, settings: Settings, views=None,
                   more_detail: int | str = 0) -> list[str]:
    """The worker's options for one solve, the same by either route."""
    return ["--stage", str(stages), *(["--views", format_views(views)] if views else []),
            *settings.args(), *(["--more-detail", str(more_detail)] if more_detail else [])]


def container_command(inp: Path | None, record: Path, stages: StageSpec, settings: Settings,
                      image: str, report: Path | None = None, views=None,
                      more_detail: int | str = 0, link: list[str] = ()) -> list[str]:
    """docker run for one input; without an input the worker defines a new section (--new).
    The report, if any, goes in the record's folder; link mounts Response (linked_mounts)."""
    mounts = ["-v", f"{docker_path(inp)}:/in/{inp.name}:ro"] if inp is not None else []
    worker_input = [f"/in/{inp.name}"] if inp is not None else ["--new"]
    return docker_command() + [
        "run", "--rm", "--pull", "never", "--network", "none", *link, *mounts,
        "-v", f"{docker_path(record.parent)}:/out",
        image, "python", "-m", "r2x.worker", *worker_input, f"/out/{record.name}",
        *worker_options(stages, settings, views, more_detail),
        *(["--report", f"/out/{report.name}"] if report is not None else []),
    ]


def worker_command() -> list[str]:
    """The worker on this machine: this Python's, unless $R2X_WORKER names another command."""
    if os.environ.get("R2X_WORKER"):
        return shlex.split(os.environ["R2X_WORKER"])
    return [sys.executable, "-m", "r2x.worker"]


def wine_command(inp: Path | None, record: Path, stages: StageSpec, settings: Settings,
                 report: Path | None = None, views=None,
                 more_detail: int | str = 0) -> list[str]:
    """The worker on this machine, under Wine directly, for one input (run with wine_env)."""
    return [*worker_command(), *([str(inp)] if inp is not None else ["--new"]),
            str(record), *worker_options(stages, settings, views, more_detail),
            *(["--report", str(report)] if report is not None else [])]


def solve_command(link: Linked, inp: Path | None, record: Path, stages: StageSpec,
                  settings: Settings, image: str, report: Path | None = None, views=None,
                  more_detail: int | str = 0) -> tuple[list[str], dict[str, str] | None]:
    """The worker's command for one input by the link's route, and its environment (None: this
    process's)."""
    if link.route == config.WINE:
        return wine_command(inp, record, stages, settings, report, views, more_detail), \
            wine_env(link)
    mounts = response_mounts(link.program, link.allow_unverified)
    return container_command(inp, record, stages, settings, image, report, views, more_detail,
                             mounts), None


# The workers running now, so that an interrupt can stop them (stop_workers).
_running: list[subprocess.Popen] = []
_running_lock = threading.Lock()
_stopping = threading.Event()
STOPPED = "stopped"
STOP_GRACE = 30.0       # seconds a stopped worker gets to shut Response down before it is killed


def stop_workers() -> None:
    """Stop every worker still running. Each shuts down its Response, Wine and Xvfb and ends
    (r2x.worker: SIGTERM is its quiet stop, and `docker run` passes it on to the container);
    one that has not ended after STOP_GRACE is killed."""
    _stopping.set()
    with _running_lock:
        procs = list(_running)
    for proc in procs:
        if proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    def kill_the_rest():
        for proc in procs:
            if proc.poll() is None:
                proc.kill()
    timer = threading.Timer(STOP_GRACE, kill_the_rest)
    timer.daemon = True
    timer.start()


def end_worker(proc: subprocess.Popen) -> None:
    """Stop one worker and wait until it has ended, killing it after STOP_GRACE."""
    if proc.poll() is None:
        try:
            proc.terminate()
        except OSError:
            pass
    try:
        proc.wait(STOP_GRACE)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def run_worker(cmd: list[str], env: dict[str, str] | None, record: Path, image: str,
               display: Display, job: Job, report: Path | None = None) -> tuple[int, str]:
    """Solve one input with its own worker; return its exit status and, if it failed, why."""
    display.start(job)
    try:
        with _running_lock:         # with stop_workers: a worker is started and listed, or not
            if _stopping.is_set():
                return FAILED, STOPPED
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                    errors="replace", env=env)
            _running.append(proc)
    except FileNotFoundError:
        if env is not None:                      # the worker itself, under Wine here
            return FAILED, f"cannot run {cmd[0]!r}"
        hint = "is WSL installed?" if os.name == "nt" else "is Docker installed?"
        return FAILED, f"cannot run {cmd[0]!r} ({hint})"
    reason, other = "", []
    try:
        for line in proc.stderr:
            e = progress.parse(line)
            if e is None:
                if line.strip():
                    other.append(line.rstrip())
            elif e.kind in ("failed", "usage", "out-of-scope"):
                reason = e.text
            elif e.kind != "wrote":
                display.event(job, e)
        code = proc.wait()
    except KeyboardInterrupt:      # in the main thread (one input): stop this worker first
        _stopping.set()
        end_worker(proc)
        raise
    finally:
        with _running_lock:
            _running.remove(proc)
    if _stopping.is_set():
        return FAILED, STOPPED
    if code == SOLVED:
        for path in (record, report):
            if path is not None and not path.is_file():
                what = "worker" if env is not None else "container"
                return FAILED, f"the {what} finished but wrote no {path.name}"
        return SOLVED, ""
    if code in (FAILED, USAGE, OUT_OF_SCOPE) and reason:
        return code, reason
    detail = " / ".join(other[-3:]) if other else "no message"
    if "Unable to find image" in detail or "No such image" in detail:
        return FAILED, f"no image {image} here: r2x setup pulls it"
    return FAILED, f"exit status {code}: {detail}"


# -- commands -----------------------------------------------------------------------------------
def settings_from(a) -> Settings:
    return Settings(a.units, a.factors, a.initial, a.increment)


def check_solve_args(a) -> None:
    for flag in ("out", "report"):
        if a.stdout and getattr(a, flag):
            raise UsageError(f"--stdout writes no files, so --{flag} does not apply")


def cmd_solve(a) -> int:
    check_solve_args(a)
    inputs: list[Path | None] = expand_inputs(a.inputs) if a.inputs else [None]
    live = sys.stderr.isatty()
    link = linked()
    if a.stdout:
        if len(inputs) != 1:
            raise UsageError(f"--stdout takes one input; {len(inputs)} given")
        return solve_to_stdout(inputs[0], a, live, link)

    records = [record_path(i, a.out) for i in inputs]
    reports = [report_path(r) if a.report else None for r in records]
    clash = sorted({str(r) for r in records if records.count(r) > 1})
    if clash:
        raise UsageError(f"several inputs would write {clash[0]}")
    existing = [p for p in records + reports if p is not None and p.exists()]
    if existing and not a.overwrite:
        more = f" and {len(existing) - 1} more" if len(existing) > 1 else ""
        raise UsageError(f"{existing[0]}{more} exist{'' if more else 's'}; use --overwrite to "
                         "replace")
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
    for p in existing:
        p.unlink()

    # Under Wine directly the workers share one Wine prefix, whose clipboard carries the
    # exports: one at a time. In Docker each container has its own.
    parallel = 1 if link.route == config.WINE else a.parallel
    if parallel != a.parallel and len(inputs) > 1 and not a.quiet:
        print("r2x: note: under Wine on this machine, inputs are solved one at a time",
              file=sys.stderr)

    with Display(sys.stderr, live, a.quiet) as display:
        jobs = [display.add(job_name(i)) for i in inputs]

        def solve(k: int) -> int:
            cmd, env = solve_command(link, inputs[k], records[k], a.stage, settings_from(a),
                                     a.image, reports[k], a.views, a.more_detail)
            status, reason = run_worker(cmd, env, records[k], a.image, display, jobs[k],
                                        reports[k])
            if not _stopping.is_set():      # a stop is said once, not once per input
                where = str(records[k]) + (f", {reports[k].name}" if reports[k] else "")
                display.finish(jobs[k], status, reason, where)
            return status

        with ThreadPoolExecutor(max_workers=parallel) as pool:
            try:
                statuses = list(pool.map(solve, range(len(inputs))))
            except KeyboardInterrupt:
                stop_workers()      # before the pool waits for them
                raise
        display.summary()
    return overall_status(statuses)


def solve_to_stdout(inp: Path | None, a, live: bool, link: Linked) -> int:
    """Solve into a temporary folder, then copy the record's bytes to stdout unchanged.

    With stderr not a terminal, the worker's progress lines are passed on as they come
    (r2x/progress.py: `r2x: stage 12 (13/60)`), so a program that runs r2x can show where the
    solve is."""
    with tempfile.TemporaryDirectory(prefix="r2x-") as tmp:
        record = Path(tmp) / f"{job_name(inp)}{RECORD_SUFFIX}"
        with Display(sys.stderr, live, a.quiet, echo=not live) as display:
            job = display.add(job_name(inp))
            cmd, env = solve_command(link, inp, record, a.stage, settings_from(a), a.image,
                                     views=a.views, more_detail=a.more_detail)
            status, reason = run_worker(cmd, env, record, a.image, display, job)
            if not _stopping.is_set():
                display.finish(job, status, reason, "stdout")
        if status == SOLVED:
            # The binary buffer, so that Windows cannot rewrite the record's line endings.
            try:
                with open(record, "rb") as f:
                    shutil.copyfileobj(f, sys.stdout.buffer)
                sys.stdout.buffer.flush()
            except BrokenPipeError:
                os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
                return FAILED
    return status


def describe_link() -> Linked | None:
    """r2x health's and setup's lines on the linked Response; the link, if it is usable."""
    try:
        link = read_link()
    except UsageError as e:
        text = str(e)
        print("Response-2000: not linked (r2x setup --response FOLDER)" if text == NOT_LINKED
              else f"Response-2000: {text}")
        return None
    program = link.program
    allowed = "; allowed (--allow-unverified)" if link.allow_unverified and not \
        program.verified else ""
    print(f"Response-2000: {program.folder} (linked in {link.source})")
    print(f"  {program.describe()}{allowed}")
    return link


def cmd_health(a) -> int:
    if a.quick:
        return quick_health(a)
    try:
        route = config.link().route
    except ValueError:
        route = config.DOCKER
    print(f"r2x client {__version__}; runs Response by: {describe_route(route, a.image)}")
    print(textwrap.fill(DISCLAIMER, 78))
    link = describe_link()
    if route == config.WINE:
        # The worker's versions on this machine. With no usable link, Response's are null.
        from r2x.worker import info                         # standard library only
        try:
            found = info.versions(link.program.folder if link else None)
        except FileNotFoundError:
            print("cannot run 'wine'", file=sys.stderr)
            return FAILED
        print(json.dumps(found, indent=2))
        return SOLVED
    mounts = response_mounts(link.program, link.allow_unverified) if link else []
    cmd = docker_command() + ["run", "--rm", "--pull", "never", "--network", "none", *mounts,
                              a.image, "python", "-m", "r2x.worker.info"]
    try:
        code = subprocess.run(cmd).returncode
    except FileNotFoundError:
        print(f"cannot run {cmd[0]!r}", file=sys.stderr)
        return FAILED
    if code != 0:
        print(f"r2x: the image did not run: is it here? (r2x setup pulls {a.image})",
              file=sys.stderr)
        return FAILED
    return SOLVED


def quick_health(a) -> int:
    """r2x health --quick: whether r2x is ready to solve here, and by which route.

    It reads r2x's settings and Response's program folder and looks for the route's programs
    on PATH. It runs nothing and pulls nothing, so it does not say whether the Docker image is
    here (r2x health runs it; r2x setup pulls it). On stdout, `key: value` lines, as many as
    could be found out, ending with `ready: yes` or `ready: no`; why not, on stderr.
    Exit status: 0 ready, 2 not linked to a usable Response-2000, 1 the route's programs are
    missing."""
    def not_ready(status: int, why: str) -> int:
        print("ready: no")
        print(f"r2x: not ready: {why}", file=sys.stderr)
        return status

    print(f"r2x: {__version__}")
    try:
        link = read_link()
    except UsageError as e:
        return not_ready(USAGE, str(e))
    program = link.program
    print(f"response: {program.folder}")
    print(f"linked-in: {link.source}")
    print("response-exe: " + ("verified" if program.verified else
                              "not verified, allowed" if link.allow_unverified else
                              "not verified"))
    print(f"route: {link.route}")
    if link.route == config.DOCKER:
        print(f"image: {a.image}")
    if not program.verified and not link.allow_unverified:
        return not_ready(USAGE, unverified_message(program))
    missing = route_missing(link.route)
    if missing:
        return not_ready(FAILED, f"{describe_route(link.route, a.image)} needs "
                                 f"{', '.join(missing)}, not found on this machine")
    print("ready: yes")
    return SOLVED


def image_present(image: str) -> bool:
    cmd = docker_command() + ["image", "inspect", "--format", "{{.Id}}", image]
    try:
        return subprocess.run(cmd, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode == 0
    except FileNotFoundError:
        hint = "is WSL installed?" if os.name == "nt" else "is Docker installed?"
        raise UsageError(f"cannot run {docker_command()[0]!r} ({hint})")


def cmd_setup(a) -> int:
    """Link Response-2000's program folder (once) and set the route; then, for Docker, make
    sure the image is here."""
    if a.response is not None or a.route is not None:
        try:
            settings = config.load()
        except ValueError:
            settings = {}            # a damaged settings file is replaced
        if a.response is not None:
            try:
                program = read_program(a.response)
            except (ResponseError, OSError) as e:
                raise UsageError(str(e))
            if not program.verified and not a.allow_unverified:
                raise UsageError(unverified_message(program))
            settings["response"] = str(program.folder.resolve())
            settings["allow_unverified"] = bool(a.allow_unverified)
        elif a.allow_unverified:
            raise UsageError("--allow-unverified goes with --response FOLDER")
        if a.route is not None:
            settings["route"] = a.route
        path = config.save(settings)
        print(f"r2x: linked Response-2000 in {path}" if a.response is not None else
              f"r2x: route set in {path}")
    elif a.allow_unverified:
        raise UsageError("--allow-unverified goes with --response FOLDER")
    link = describe_link()
    if link is None:
        return USAGE
    if link.route == config.WINE:
        missing = route_missing(config.WINE)
        if missing:
            print(f"r2x: Wine on this machine needs {', '.join(missing)}, not found",
                  file=sys.stderr)
            return FAILED
        print("runs Response by: Wine on this machine (no image needed)")
        return SOLVED
    if image_present(a.image):
        print(f"image {a.image}: here")
        return SOLVED
    print(f"image {a.image}: pulling it (about 1.3 GB, once)")
    if subprocess.run(docker_command() + ["pull", a.image]).returncode != 0:
        print(f"r2x: could not pull {a.image}", file=sys.stderr)
        return FAILED
    return SOLVED


# -- arguments ----------------------------------------------------------------------------------
SOLVE_DESCRIPTION = """\
Run a full sectional response in Response-2000 1.9.7 and capture the data
from its control charts and detail views.

Scope: axial load, moment and shear. Not interaction diagrams or member
response.
r2x never edits the input file. Options override the input. Options you
leave out keep the input's value, or Response's start-up default if the
input has none."""

SOLVE_EPILOG = """\
Results (NAME is the input file name, or newbeam without one):
  NAME.r2x.txt          Raw record: exported chart data, byte for byte, with
                        versions, input SHA-256 and the settings in effect.
  NAME.r2x.html         Report (--report only).

Exit status: 0 solved · 1 failed · 2 usage error · 3 out of scope
With several inputs, the most serious: 1, then 2, then 3.

Examples:
  r2x solve
  r2x solve beam.r2t --report
  r2x solve beam.r2t --stage all
  r2x solve beam.r2t --views cracking,no-shear
  r2x solve beam.r2t --increment 0,1,1 --more-detail 2
  r2x solve col.rsp --units si --initial -2000,0,0 --increment 0,1,0
  r2x solve cases\\*.r2t --out results --parallel 4
  r2x solve beam.r2t --stdout | py parse.py

""" + textwrap.fill(DISCLAIMER, 78)


class HelpFormatter(argparse.RawTextHelpFormatter):
    """Help laid out as in docs/guide.md: `-p, --parallel N`, `INPUT ...`, on any Python 3.10+."""

    def __init__(self, prog):
        super().__init__(prog, max_help_position=24, width=80)

    def _format_action_invocation(self, action):
        if not action.option_strings:
            return f"{action.metavar} ..." if action.nargs in ("*", "+") else action.metavar
        names = ", ".join(action.option_strings)
        if action.nargs == 0:
            return names
        return f"{names} {self._format_args(action, action.dest.upper())}"


def stage_spec(text: str) -> StageSpec:
    try:
        return parse_stages(text)
    except StageError as e:
        raise argparse.ArgumentTypeError(str(e))


def views_spec(text: str):
    try:
        return parse_views(text)
    except ViewError as e:
        raise argparse.ArgumentTypeError(str(e))


def loads(text: str) -> tuple[float, float, float]:
    try:
        return parse_loads(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e))


def more_detail_spec(text: str) -> int | str:
    try:
        return parse_more_detail(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e))


def positive_int(text: str) -> int:
    try:
        n = int(text)
    except ValueError:
        n = 0
    if n < 1:
        raise argparse.ArgumentTypeError(f"{text!r}: expected a whole number, 1 or more")
    return n


def join_pair_values(argv: list[str]) -> list[str]:
    """--initial -2000,0,0 -> --initial=-2000,0,0, so argparse does not take -2000,0,0 for an
    option."""
    out, it = [], iter(argv)
    for arg in it:
        if arg in ("--initial", "--increment"):
            value = next(it, None)
            out.append(arg if value is None else f"{arg}={value}")
        else:
            out.append(arg)
    return out


def add_solve_options(s: argparse.ArgumentParser):
    """r2x solve's options."""
    g = s.add_argument_group("Analysis")
    g.add_argument("--units", choices=UNITS, type=str.lower,
                   help="Units for loads and results.\n"
                        "Default: input's, else si.\n"
                        "  si     kN    kN·m    mm   MPa\n"
                        "  us     kip   kip·ft  in   psi, ksi\n"
                        "  kgcm   ton   ton·m   cm   kg/cm2, t/cm2")
    g.add_argument("--factors", choices=FACTORS, type=str.lower,
                   help="Material reduction factors.\n"
                        "Default: input's, else none.")
    g.add_argument("--initial", type=loads, metavar="N,M,V",
                   help="Initial load, in the units in effect.\n"
                        "Default: input's, else 0,0,0.")
    g.add_argument("--increment", type=loads, metavar="N,M,V",
                   help="Load increment; only signs and ratio matter.\n"
                        "0,0,0 solves the initial load alone.\n"
                        "Default: input's, else 0,1,0.\n"
                        "N: tension positive. M: compression on top positive.")
    g.add_argument("--more-detail", type=more_detail_spec, default=0, metavar="N",
                   help="Refine the solve N times (more load stages), or\n"
                        "max: until Response refines no further.\n"
                        "Default: 0.")

    g = s.add_argument_group("Output")
    g.add_argument("--stage", type=stage_spec, default=stage_spec("peak"), metavar="STAGES",
                   help="Stages for the detail views: peak, all, or numbers\n"
                        "and ranges (0,10,20-30 or peak,0-5). 0 is the\n"
                        "initial load. Control charts always cover every\n"
                        "stage. Default: peak.")
    g.add_argument("--views", type=views_spec, default=views_spec("all"), metavar="VIEWS",
                   help="Detail views: all, or any of general, cracking,\n"
                        "reinforcement, no-shear. Default: all.")
    g.add_argument("--report", action="store_true",
                   help="Also write an HTML report: screenshots of the\n"
                        "inputs and of the peak stage. Default: off.")
    g.add_argument("--out", type=Path, metavar="DIR",
                   help="Folder for results. Default: next to each input.")
    g.add_argument("--stdout", action="store_true",
                   help="Write the raw record to stdout and no files. One\n"
                        "input only; not with --report.")
    g.add_argument("--overwrite", action="store_true",
                   help="Replace existing results. Default: stop if any\n"
                        "exist.")

    g = s.add_argument_group("Running")
    g.add_argument("-p", "--parallel", type=positive_int, default=1, metavar="N",
                   help="Solve up to N inputs at once. Default: 1.")
    g.add_argument("-q", "--quiet", action="store_true", help="Errors only. Default: off.")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="r2x", description="Run Response-2000 from the command line.",
                                epilog=DISCLAIMER)
    p.add_argument("--version", action="version", version=f"r2x {__version__}")
    p.add_argument("--image", default=os.environ.get("R2X_IMAGE", DEFAULT_IMAGE),
                   help=f"container image (default: $R2X_IMAGE or {DEFAULT_IMAGE})")
    sub = p.add_subparsers(dest="command", metavar="{solve,setup,health}", required=True)

    s = sub.add_parser("solve", help="solve inputs and capture their exported data",
                       usage="r2x solve [INPUT ...] [options]", description=SOLVE_DESCRIPTION,
                       epilog=SOLVE_EPILOG, formatter_class=HelpFormatter, add_help=False,
                       allow_abbrev=False)
    s.add_argument("-h", "--help", action="help", help=argparse.SUPPRESS)

    g = s.add_argument_group("Input")
    g.add_argument("inputs", nargs="*", metavar="INPUT",
                   help=".rsp or .r2t files; globs allowed (cases\\*.r2t).\n"
                        "Default: a new section, Response's default (Newbeam).")

    add_solve_options(s)
    s.set_defaults(func=cmd_solve)

    setup = sub.add_parser("setup", help="link your Response-2000 and get the image (once)",
                           usage="r2x setup [--response FOLDER] [--allow-unverified] "
                                 "[--route {docker,wine}]",
                           description="Link your own copy of Response-2000 (its program "
                                       "folder, the one with r2k.exe) and pull the image if it "
                                       "is not here. With no options: check both.")
    setup.add_argument("--response", type=Path, metavar="FOLDER",
                       help="Response-2000's program folder")
    setup.add_argument("--allow-unverified", action="store_true",
                       help="link it even if r2k.exe is not a build r2x has been checked "
                            "against; every record says so")
    setup.add_argument("--route", choices=config.ROUTES,
                       help="how Response is run: docker (r2x's image; the default) or wine "
                            "(Wine on this machine, which needs no image). Where "
                            "$R2X_RESPONSE_DIR names Response's folder, it is wine")
    setup.set_defaults(func=cmd_setup)

    health = sub.add_parser("health", help="show the linked Response-2000 and the worker's "
                                           "r2x and Wine versions",
                            description="Show the linked Response-2000, the route Response is "
                                        "run by, and the worker's r2x and Wine versions.")
    health.add_argument("--quick", action="store_true",
                        help="only say whether r2x is ready to solve and by which route: "
                             "nothing is run and no image is pulled. Exit status 0 ready, "
                             "2 not linked to a usable Response-2000, 1 the route's programs "
                             "are missing")
    health.set_defaults(func=cmd_health)
    return p


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    a = build_parser().parse_args(join_pair_values(argv))
    _stopping.clear()
    # An interrupt (Ctrl+C, SIGTERM, SIGHUP): no traceback, and no worker left behind. Each
    # worker shuts its Response, Wine and Xvfb down; a record is written under a temporary name
    # until it is complete, so nothing is left half done. The status is a failure's.
    with quiet_stop() as stop:
        try:
            return a.func(a)
        except UsageError as e:
            print(f"r2x: {e}", file=sys.stderr)
            return USAGE
        except KeyboardInterrupt:
            return stopped()
        except Exception:
            if stop.stopped:
                return stopped()
            raise


def stopped() -> int:
    stop_workers()
    print("r2x: stopped", file=sys.stderr)
    return FAILED


if __name__ == "__main__":
    raise SystemExit(main())
