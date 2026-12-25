# SPDX-License-Identifier: AGPL-3.0-only
"""Thread-safe JSON-lines event log. Never receives keys or passwords."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import threading
import time


class EventLog:
    CHECK_EVERY = 2000          # lines between two looks at the file's size

    def __init__(self, path: str | Path | None = None, echo: bool = False, max_mb: float = 0) -> None:
        """max_mb (match_settings "events_max_mb", Dec 21, the public release): past that size the file becomes
        <name>.old, in place of the one before, and a new one starts. 0 = it only grows (our servers, which rotate
        it themselves)."""
        self._lock = threading.Lock()
        self._path, self._max, self._lines = path, int(float(max_mb or 0) * 1024 * 1024), 0
        self._file = open(path, "a", encoding="utf-8") if path else None
        self._echo = echo
        self.events: list[dict] = []  # kept in memory for tests and inspection
        self._keep = path is None

    def write(self, event: str, **fields: object) -> None:
        record = {"t": round(time.time(), 3), "ev": event, **fields}
        line = json.dumps(record, separators=(",", ":"), default=str)
        with self._lock:
            if self._keep:
                self.events.append(record)
            if self._file:
                try:
                    if self._file.closed:          # _roll couldn't open the new file (too many open files, a full disk)
                        self._file = open(self._path, "a", encoding="utf-8")
                    self._file.write(line + "\n")
                    self._file.flush()
                    self._lines += 1
                    if self._max and self._lines % self.CHECK_EVERY == 0:
                        self._roll()
                except OSError:
                    pass         # a full disk costs log lines, not the match (it ended everyone's connection)
            if self._echo:
                print(line, file=sys.stderr, flush=True)

    def _roll(self) -> None:
        """(the lock is held) A match worker writes to the same file: whoever finds it too big moves it, and the
        others find theirs moved and go on in the new one. Where it can't be moved (Windows, a worker has it open)
        it goes on in the same file."""
        try:
            moved = not os.path.exists(self._path) or not os.path.samestat(os.stat(self._path), os.fstat(self._file.fileno()))
            if not moved and os.path.getsize(self._path) < self._max:
                return
            self._file.close()
            if not moved:
                os.replace(self._path, str(self._path) + ".old")
        except OSError:
            pass
        finally:
            if self._file.closed:
                self._file = open(self._path, "a", encoding="utf-8")

    def close(self) -> None:
        with self._lock:
            if self._file:
                self._file.close()
                self._file = None
