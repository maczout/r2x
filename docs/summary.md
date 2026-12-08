# r2x in brief

r2x runs Response-2000 from the command line, under Wine, and writes what Response exports as
one raw record. Response-2000 itself is never part of r2x: each user links their own copy.

- **Its place:** r2's optional kernel, pinned at `v0.9.1`, and the reference that r2c is
  measured against.
- **Its state:** stable. No work is planned; `docs/status.md` says so in a little more detail.
- **Its own view:** the screenshot report of a solve (`r2x solve --report`), which stays a
  direct view within r2x.
- **Where to read:** using it, `docs/guide.md`; how it works and how it is released,
  `docs/internals.md`; why it is as it is, `docs/history.md`.
