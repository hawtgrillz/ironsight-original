# SPDX-License-Identifier: AGPL-3.0-only
"""Who holds the bots' lock, sampled (Nov 12: in tonight's busiest
worker minutes the players' movement still waited p99 52-73 ms before the
worker got to it, and those minutes also had TCP frames of 0.5-0.9 s; the
1 ms GIL switch didn't change it, so a long hold of bots._STATE["lock"] by
one frame is the suspect).

A background thread looks at the lock every SAMPLE_SECONDS. When it is held,
it notes the holder thread's innermost few sightline_dev frames (from
sys._current_frames()). login_flow logs the tally once a minute per process
("lock_held": samples, how many found it held, the top holding stacks), so a
busy match shows what keeps the lock and for how long (share of samples x
the minute). Nothing here takes the lock: repr(RLock) shows its owner.
match_settings "lock_sampler": false stops the sampling.
"""

from __future__ import annotations

import re
import sys
import threading
import time

from . import matchstate

SAMPLE_SECONDS = 0.02
LOG_EVERY = 60.0
STACK_DEPTH = 4
TOP = 8

_ST = matchstate.__dict__.setdefault("LOCKPROF", {
    "thread": None, "counts": {}, "samples": 0, "held": 0,
    "since": time.monotonic(), "on": True,
})
_OWNER = re.compile(r"owner=(\d+)")


def stack_key(frame, depth: int = STACK_DEPTH) -> str:
    """The innermost `depth` frames of our own code, innermost first."""
    names = []
    f = frame
    while f is not None and len(names) < depth:
        fn = f.f_code.co_filename.replace("\\", "/")
        if "sightline_dev/" in fn and not fn.endswith("/lockprof.py"):
            names.append(f"{fn.rsplit('/', 1)[-1][:-3]}.{f.f_code.co_name}:{f.f_lineno}")
        f = f.f_back
    return " < ".join(names) or "?"


def sample(lock) -> None:
    r = repr(lock)
    _ST["samples"] += 1
    if not r.startswith("<locked"):
        return
    _ST["held"] += 1
    m = _OWNER.search(r)
    frame = sys._current_frames().get(int(m.group(1))) if m else None
    key = stack_key(frame) if frame is not None else "?"
    counts = _ST["counts"]
    counts[key] = counts.get(key, 0) + 1


def take(top: int = TOP) -> dict:
    """The tally since the last take, and a fresh start."""
    now = time.monotonic()
    out = {"samples": _ST["samples"], "held": _ST["held"], "secs": round(now - _ST["since"], 1),
           "top": [[k, n] for k, n in sorted(_ST["counts"].items(), key=lambda kv: -kv[1])[:top]]}
    _ST.update(samples=0, held=0, counts={}, since=now)
    return out


def start(get_lock, interval: float = SAMPLE_SECONDS) -> None:
    """The sampler thread, once per process."""
    t = _ST.get("thread")
    if t is not None and t.is_alive():
        return

    def run():
        while True:
            try:
                if _ST.get("on", True):
                    sample(get_lock())
            except Exception:
                pass
            time.sleep(interval)
    t = threading.Thread(target=run, name="lockprof", daemon=True)
    _ST["thread"] = t
    t.start()


def due(now: float | None = None) -> bool:
    now = time.monotonic() if now is None else now
    return now - _ST["since"] >= LOG_EVERY
