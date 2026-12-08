# r2x status

**r2x is r2's optional kernel, pinned at `v0.9.1`. It is stable: nothing is in hand.**

Updated 2026-12-08.

- **What it is for:** the reference that r2c is measured against. It runs Response-2000 itself
  (each user's own copy, never in this repository or the image) and gives r2 the raw record.
- **Released:** the tag `v0.9.1` on `main`, and the image `ghcr.io/maczout/r2x:0.9.1`. r2 pins
  the tag. A change here means a new version and r2 moving its pin
  (`docs/internals.md`, *Releasing*).
- **What r2 calls:** `r2x solve ... --stdout` and `r2x health --quick`, by Docker or by Wine
  (`docs/internals.md`, *The two routes, and what r2 calls*).
- **The screenshot report** (`r2x solve --report`) stays, as a direct view within r2x:
  Response's own screens, for checking by eye. r2 does not use it.
- **Tests:** `docs/internals.md`, *Tests*. The full run needs Wine and a linked Response.
- **Open:** nothing. How 0.9.1 was reached, with the convergence test and the state at
  release, is in `docs/history.md` (*The kernel r2 pins (0.9.1)*); 0.5.0, parked and never
  released on its own, is there too (*Linking and parking (0.5.0)*).
