# SPDX-License-Identifier: AGPL-3.0-only
"""Reload sightline_dev.login_flow whenever its file changes on disk.

Lets the reply rules be updated while the server and game keep running.
A broken edit is logged and the previous rules stay active.

Every lane has its own HotHandler, but they share one module, so the reload
itself is done once under a process-wide lock. (Two lanes reloading at the
same moment used to race: one could rebuild its rules from the half-executed
module and keep the old ones.)
"""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
import threading

_LOCK = threading.Lock()
_STATE = {"module": None, "mtime": None, "generation": 0}


# (Dec 24) Python translates login_flow.py (43,000 lines) before it can load it, and nothing else in the process runs
# meanwhile: 4 seconds in which no player's packet was read. one server, Dec 23, an update during a match: about 85 %
# of three players' packets were lost and each stood still for the others. Another process translates it first now, and
# the old rules go on until that is done; loading the finished file stops the others for about 0.1 s.
_COMPILE = ("import compileall, os, sys\nif hasattr(os, 'nice'): os.nice(10)\n"
            "compileall.compile_dir(sys.argv[1], maxlevels=0, quiet=2)")
COMPILE_SECONDS = 120


def _translate(folder: str, mtime) -> None:
    """A thread's work: the folder's .pyc files are new; then the reload may come. When it can't be done, it comes as ever."""
    try:
        subprocess.run([sys.executable, "-I", "-c", _COMPILE, folder], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=COMPILE_SECONDS)
    except Exception:
        pass
    _STATE["translated"] = mtime


def _ready(path: str, mtime) -> bool:
    if _STATE.get("translated") == mtime:
        return True
    if _STATE.get("translating") != mtime:
        _STATE["translating"] = mtime
        threading.Thread(target=_translate, args=(os.path.dirname(os.path.abspath(path)), mtime), daemon=True,
                         name="translate-rules").start()
    return False


def _current_module(log):
    """Return (module, generation), reloading login_flow if its file changed."""

    with _LOCK:
        if _STATE["module"] is None:
            from . import login_flow
            _STATE["module"] = login_flow
            _STATE["mtime"] = os.path.getmtime(login_flow.__file__)
        module = _STATE["module"]
        try:
            mtime = os.path.getmtime(module.__file__)
        except OSError:
            mtime = _STATE["mtime"]
        if mtime != _STATE["mtime"] and _ready(module.__file__, mtime):
            _STATE["mtime"] = mtime
            try:
                module = importlib.reload(module)
                module.make_login_handler  # must exist after a good reload
                _STATE["module"] = module
                _STATE["generation"] += 1
                log.write("rules_reloaded")
            except Exception as exc:  # keep the old rules
                log.write("rules_reload_failed", error=f"{type(exc).__name__}: {exc}")
        return _STATE["module"], _STATE["generation"]


class HotHandler:
    def __init__(self, store, log) -> None:
        self._store = store
        self._log = log
        self._lock = threading.Lock()
        module, self._generation = _current_module(log)
        self._handler = module.make_login_handler(store)

    def __call__(self, session, frame):
        module, generation = _current_module(self._log)
        if generation != self._generation:
            with self._lock:
                if generation != self._generation:
                    try:
                        self._handler = module.make_login_handler(self._store)
                    except Exception as exc:
                        self._log.write("rules_reload_failed",
                                        error=f"{type(exc).__name__}: {exc}")
                    self._generation = generation
        return self._handler(session, frame)

    def closed(self, session) -> None:
        module, _generation = _current_module(self._log)
        hook = getattr(module, "on_disconnect", None)
        if hook is not None:
            hook(session)


class HotUDPHandler:
    """UDP counterpart: calls login_flow.udp_handler(session, datagram) if defined."""

    def __init__(self, log) -> None:
        self._log = log

    def __call__(self, session, datagram):
        module, _generation = _current_module(self._log)
        handler = getattr(module, "udp_handler", None)
        if handler is None:
            return ()
        return handler(session, datagram)
