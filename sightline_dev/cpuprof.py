# SPDX-License-Identifier: AGPL-3.0-only
"""What this process spends its CPU on, sampled (Dec 16).

Every SAMPLE_SECONDS a background thread reads each of this process's
threads' state from /proc/self/task/<tid>/stat; the threads found running
("R": under the GIL, about the one holding it) have their innermost few
sightline_dev frames tallied, by thread kind. Once a minute login_flow logs
the tally ("cpu_top": samples, running, the top stacks, and each thread
kind's share of the CPU from the threads' own utime+stime).
match_settings "cpu_sampler": false stops it.
"""

from __future__ import annotations

import os
import re
import sys
import threading
import time

from . import matchstate

SAMPLE_SECONDS = 0.2
STACK_DEPTH = 5
TOP = 10
_NUM = re.compile(r"[-_ ]?\d+")

_ST = matchstate.__dict__.setdefault("CPUPROF", {
    "thread": None, "counts": {}, "samples": 0, "running": 0,
    "since": time.monotonic(), "on": True, "cpu": None,
})


def _kind(name: str) -> str:
    return _NUM.sub("", name or "?")[:30]


def stack_key(frame, depth: int = STACK_DEPTH) -> str:
    names = []
    f = frame
    while f is not None and len(names) < depth:
        fn = f.f_code.co_filename.replace("\\", "/")
        if "sightline_dev/" in fn and not fn.endswith("/cpuprof.py"):
            names.append(f"{fn.rsplit('/', 1)[-1][:-3]}.{f.f_code.co_name}:{f.f_lineno}")
        f = f.f_back
    if not names and frame is not None:     # outside our code (a library): its own innermost frame
        names.append(f"{os.path.basename(frame.f_code.co_filename)}.{frame.f_code.co_name}")
    return " < ".join(names) or "?"


def _task_stat(tid: int):
    """(state, utime+stime ticks) of one of this process's threads, or None."""
    try:
        with open(f"/proc/self/task/{tid}/stat", encoding="ascii") as fh:
            f = fh.read().rsplit(")", 1)[1].split()
        return f[0], int(f[11]) + int(f[12])
    except (OSError, IndexError, ValueError):
        return None


def sample() -> None:
    me = threading.get_native_id()
    frames = sys._current_frames()
    _ST["samples"] += 1
    counts = _ST["counts"]
    for t in threading.enumerate():
        tid = getattr(t, "native_id", None)
        if tid is None or tid == me:
            continue
        st = _task_stat(tid)
        if st is None or st[0] != "R":
            continue
        _ST["running"] += 1
        fr = frames.get(t.ident)
        key = _kind(t.name) + ": " + (stack_key(fr) if fr is not None else "?")
        counts[key] = counts.get(key, 0) + 1


def thread_cpu() -> dict:
    """Each thread kind's CPU since the last call, ticks (utime + stime)."""
    now = {}
    for t in threading.enumerate():
        tid = getattr(t, "native_id", None)
        st = _task_stat(tid) if tid is not None else None
        if st is not None:
            now[tid] = (_kind(t.name), st[1])
    prev = _ST.get("cpu") or {}
    _ST["cpu"] = now
    out: dict = {}
    for tid, (kind, ticks) in now.items():
        if tid in prev and ticks > prev[tid][1]:
            out[kind] = out.get(kind, 0) + ticks - prev[tid][1]
    return out


def take(top: int = TOP) -> dict:
    now = time.monotonic()
    secs = max(0.001, now - _ST["since"])
    hz = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
    kinds = thread_cpu()
    out = {"samples": _ST["samples"], "running": _ST["running"], "secs": round(secs, 1),
           "top": [[k, n] for k, n in sorted(_ST["counts"].items(), key=lambda kv: -kv[1])[:top]],
           "kind_pct": [[k, round(100.0 * v / hz / secs, 1)]
                        for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])[:top] if v > 0]}
    _ST.update(samples=0, running=0, counts={}, since=now)
    return out


def start(interval: float = SAMPLE_SECONDS) -> None:
    t = _ST.get("thread")
    if t is not None and t.is_alive():
        return

    def run():
        while True:
            try:
                if _ST.get("on", True):
                    sample()
            except Exception:
                pass
            time.sleep(interval)
    t = threading.Thread(target=run, name="cpuprof", daemon=True)
    _ST["thread"] = t
    thread_cpu()
    t.start()


def due(now: float | None = None, every: float = 60.0) -> bool:
    now = time.monotonic() if now is None else now
    return now - _ST["since"] >= every
