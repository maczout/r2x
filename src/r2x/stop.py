"""Stopping quietly: an interrupt ends a run with its clean-up done and no traceback.

Ctrl+C at a terminal reaches Python as KeyboardInterrupt. A program that runs r2x (r2, a shell
script) stops it with SIGTERM instead, which by default ends Python at once: nothing is cleaned
up, and Wine and Xvfb stay behind. Inside `quiet_stop()`, SIGINT, SIGTERM and SIGHUP all raise
KeyboardInterrupt, once: after the first, more of them are ignored until the block ends, so the
clean-up that the first one started is not itself interrupted. Standard library only.
"""

from __future__ import annotations

import signal
from contextlib import contextmanager
from typing import Iterator

SIGNALS = tuple(getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP")
                if hasattr(signal, name))


class Stop:
    stopped = False      # whether a signal has asked the run to stop


@contextmanager
def quiet_stop() -> Iterator[Stop]:
    state, old = Stop(), {}

    def stop(signum, frame):
        if state.stopped:
            return
        state.stopped = True
        raise KeyboardInterrupt

    try:
        for s in SIGNALS:
            old[s] = signal.signal(s, stop)
    except ValueError:       # not the main thread (a test): signals stay as they were
        pass
    try:
        yield state
    finally:
        for s, handler in old.items():
            signal.signal(s, handler)
