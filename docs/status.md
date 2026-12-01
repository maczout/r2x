# r2x status

**The work in hand: r2x 0.9.1, the kernel r2 pins.** The owner's brief is
[`docs/briefs/0.9.1.md`](briefs/0.9.1.md). Branch `0.9.1`, from `park` (`4a26728`).

Updated 2026-11-30.

## Where it stands

- **The convergence test is met**, with the owner's decision of 2026-11-30 on the six records
  that differed (*The convergence test*, below).
- **Built and committed:** the three removals, the two routes, `r2x health --quick`, the quiet
  interrupt, version 0.9.1, the documents.
- **Tests:** the full run passes under Wine: 300 passed, 7 skipped (2026-11-30, this machine,
  `R2X_WINEPREFIX` of its own), after the last removals. The skips are three define cases with
  no `hand.r2t` yet and four Tier A cases not captured on Windows yet, as at `park`.
- **Not done here, by the brief:** building and publishing the image, the tag.
- **Not checked here: the real image.** This machine has no Docker. The Docker route is tested
  with a stand-in for `docker` that runs the real worker under Wine (`tests/fake_docker.py`),
  so `docker run` itself, and an interrupt passed into a real container, are still to be seen
  on the release machine (below).

## The convergence test

Run 2026-11-29 on this machine, with the worker of commit `ad41ffc` (the worker's code has not
changed since). Compared with `python tools/unchanged.py compare BEFORE AFTER`: the same
bytes, apart from the `r2x-version` line.

**1. r2x's reference cases: unchanged.** 18 solves with every stage and every view (the cases
of `tests/reference`, by `saved.r2t` and by options, and Response's Marshall, Cm4 and dm-n1n),
by the worker at `park` and by 0.9.1: 18 of 18 records the same bytes.

**2. r2c's archive: 176 of 182 unchanged; 6 differ, and the owner is asked.** Recaptured with
r2c's `tools/capture.py`, one at a time, in 3 h 55 min (`/home/maczo/archive-k2`, beside the
archive it is compared with, `/home/maczo/archive`). 177 match r2c's fixtures.

The six were then repeated with the worker at `park` (twice) and with 0.9.1 (until it gave the
archive's bytes, six tries at most). None of them is repeated by the old worker either:

| Case | Archive | The re-run | `park`, twice | 0.9.1, repeated |
|---|---|---|---|---|
| `igirder-mv` | 15 stages | 25 stages | the archive's bytes; 25 stages | 25 stages; **the archive's bytes** |
| `igirder-fc45-m2v` | 43 stages | 42 stages | the archive's bytes; 43 stages, other bytes | **the archive's bytes** at the first |
| `newbeam-st150-m15v` | 68 stages | 61 stages | the archive's bytes, twice | **the archive's bytes** at the first |
| `cm4-m3v` | 136 stages | 132 stages | 104; 136, other bytes | 122, 136, 138, 136, 118, 117: never the archive's |
| `newbeam-mv-md2` | 130 stages | 130, other bytes | 130, other bytes, each its own | 130, six times, each its own |
| `newbeam-cmod1-n500-m` | 55 stages | one byte less in one section (`stage/0/shear_stress`) | the re-run's bytes, twice | the re-run's bytes, six times |

- **Five have shear in the increment**, and Response does not repeat them run to run, under
  either worker: another number of stages, or other steps near the peak. r2c's notes already
  say so ("a few shear cases give another number of stages on another run"). For three of them
  0.9.1 gave the archive's bytes on a repeat. For `cm4-m3v` and `newbeam-mv-md2` no run of
  either worker gave the same record twice.
- **`newbeam-cmod1-n500-m`** differs from the archive by one character in one export, and
  `park` gives today exactly what 0.9.1 gives: the difference is between then and now, not
  between the workers. Not looked into further.
- The worker's capturing code is as it was: since `park`, `export.py`, `session.py`,
  `identify.py`, `prefix.py` and `helper.c` are untouched, and `runner.py` and `__main__.py`
  changed only in how a run is stopped and cleaned up.
- The repeats, case by case: `/home/maczo/archive-k2/repeats-of-differing-cases.txt`.

**The owner's decision, 2026-11-30:** the six are accepted as Response's own variation. It is
recorded as such in `docs/risk-register.md` (S4, *Repeat*), `docs/guide.md` (*What has been
verified*) and `docs/history.md`. So the archive's captures are each one run of Response:
a recapture of these six, by any version of r2x, need not give the archive's bytes.

**3. r2's calls by both routes.** Tests cover each (`docs/internals.md`, *Tests*) and the full
run passes. By Wine: for real. By Docker: with the stand-in only (above).


## What r2 can drop, and what it should know

For r2's session that moves the pin (`docs/internals.md`, *The two routes, and what r2 calls*,
has the contract):

- **One solve:** `r2x solve FILE [options] --stage all --views all --stdout`, by either route.
  r2's worker route (`kernels.py`: `R2_R2X_WORKER`, the `--response-dir` call, the temporary
  output file) can go. Measured 2026-11-29: r2 at its current commit solves Newbeam through
  0.9.1 by its worker route and by `r2x solve --stdout` alone, and the two records are the
  same bytes.
- **One readiness check:** `r2x health --quick`: exit status 0 ready, 2 not linked, 1 the
  route's programs are missing; `route: wine` or `route: docker` on stdout; the reason on
  stderr. r2's copy of `config.py`'s logic (`_r2x_link`) can go.
- **Stopping:** r2's `proc.terminate()` now ends r2x cleanly on Linux. The last line on stderr
  is `r2x: stopped`, the status 1. On Windows `terminate()` still cannot tell the container:
  r2 would need to send Ctrl+Break there, or stop the container itself.
- **Progress:** with `--stdout` and stderr not a terminal, r2x passes on the worker's lines
  (`r2x: solving: 12 stages`, `r2x: stage 12 (13/60)`), which r2's `classify` already reads.
- **Existing results** need `--overwrite`; r2 uses `--stdout`, so nothing changes for it.
- **One prefix, one solve at a time.** By the Wine route two r2x solves at once in one Wine
  prefix break each other. If r2 ever runs two, each needs its own `R2X_WINEPREFIX`.
- **r2's pin** (`pyproject.toml`) names `4a26728`. It moves to the 0.9.1 tag once the owner has
  tagged it. r2's define tools call `python -m r2x.worker define`, which is unchanged.

## For the owner, on the release machine

`docs/internals.md`, *Releasing*, as before. Three things to look at there that could not be
looked at here:

1. `docker build`: the Dockerfile now installs the `worker` extra (fontTools) in place of
   `server`. Nothing else in it changed but `R2X_DATA`, which only the server read.
2. `r2x health --quick`, `r2x health` and a solve with `--stdout` through the real image.
3. Ctrl+C during a solve through the real image: `r2x: stopped`, and `docker ps` empty
   afterwards.

## Decided by the owner, 2026-11-30

- **Dropped**, each in a commit of its own: `spike/` and `docs/wine-spike.md`; `tools/tier_c.py`
  and `tests/test_tier_c.py`; `tools/dialogs.py` and `tools/define_survey.py`;
  `tests/reference/capture.ps1`; `--report` on the worker's define step (with the report's
  define page).
- **Kept:** `docs/dialogs.md`, `docs/r2k-dialogs.txt`, `docs/risk-register.md`, and `--screen`
  on the worker's define step (Response opens a file and saves it, with no dialog).
- These came after the convergence runs. None of them touches a solve: of the worker, only the
  define step's code changed (`worker/define.py`), with two descriptions (`views.py`,
  `worker/dialogs.py`). The full test run was repeated afterwards (above).

## Open

Nothing is waiting on the owner but the release itself: the image, the tag, and the three
checks on the release machine (above).
