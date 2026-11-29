# r2x status

**The work in hand: r2x 0.9.1, the kernel r2 pins.** The owner's brief is
[`docs/briefs/0.9.1.md`](briefs/0.9.1.md). Branch `0.9.1`, from `park` (`4a26728`).

Updated 2026-11-29.

## Where it stands

- **Built and committed:** the three removals, the two routes, `r2x health --quick`, the quiet
  interrupt, version 0.9.1, the documents.
- **Tests:** the full run passes under Wine: 305 passed, 7 skipped (2026-11-29, this machine,
  `R2X_WINEPREFIX` of its own). The skips are three define cases with no `hand.r2t` yet and
  four Tier A cases not captured on Windows yet, as at `park`.
- **Not done here, by the brief:** building and publishing the image, the tag.
- **Not checked here: the real image.** This machine has no Docker. The Docker route is tested
  with a stand-in for `docker` that runs the real worker under Wine (`tests/fake_docker.py`),
  so `docker run` itself, and an interrupt passed into a real container, are still to be seen
  on the release machine (below).

## The convergence test

<!-- convergence:begin -->
In progress: see the end of this section once the re-run of r2c's archive has finished.
<!-- convergence:end -->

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

## Open questions for the owner

1. **Kept, though r2 does not use them, because nothing in the brief names them:** `spike/`
   and `docs/wine-spike.md` (the Wine spike before 0.1.0), `tools/tier_c.py` with
   `tests/test_tier_c.py` and `docs/risk-register.md` (the first verification pass),
   `tools/dialogs.py` and `tools/define_survey.py` (they made `docs/r2k-dialogs.txt` and
   `docs/dialogs.md`, which r2's interface page points to), `tests/reference/capture.ps1`.
   Say which of them should go.
2. **In the worker's define step**, `--screen` (open and save with no dialog) and `--report`
   were the session's. They are kept because r2x's own Wine tests use `--screen` to have
   Response re-save a file, and the brief keeps the step. They can go if the step should be
   cut to what r2's `make_define_cases.py` passes.
