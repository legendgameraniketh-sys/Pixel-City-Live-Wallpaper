"""A tiny process that starts the wallpaper's host again if it ever crashes. It knows nothing about worlds."""
from __future__ import annotations

import logging
import subprocess
import sys
import time

from ..config import ROOT

log = logging.getLogger(__name__)
FINE, WRONG_WORDS, GIVE_UP, CRASHED = 0, 2, 4, 5      # exit codes of the host; any other one means it was killed
LIMIT, WITHIN = 5, 600.0                              # so many crashes in so many seconds are too many


def again(arguments: list[str]) -> list[str]:
    """For a second start: open the world that was just created instead of creating another one."""
    out, skip = [], False
    for a in arguments:
        if skip:
            skip = False
        elif a == "--seed":
            skip = True
        elif a != "--new" and not a.startswith("--seed="):
            out.append(a)
    return out


def _host(arguments: list[str]) -> int:
    # Without working output streams Python ends with code 120 even after a proper quit, so it gets some.
    return subprocess.call([sys.executable, "-m", "pixel_city", *arguments, "--host"], cwd=ROOT,
                           creationflags=0x08000000, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def keep(arguments: list[str], run=_host, sleep=time.sleep, now=time.monotonic) -> int:
    crashes: list[float] = []
    while True:
        code = run(arguments)
        if code in (FINE, WRONG_WORDS, GIVE_UP):
            return code
        crashes = [t for t in crashes if now() - t < WITHIN] + [now()]
        log.error("the world's process ended with code %s (%d times lately)", code, len(crashes))
        if len(crashes) >= LIMIT:
            return CRASHED
        sleep(3 * 2 ** (len(crashes) - 1))            # Windows may be shutting down: do not fight it
        arguments = again(arguments)
