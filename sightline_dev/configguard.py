# SPDX-License-Identifier: AGPL-3.0-only
"""Keep the game's config.ini login identity set to ``local``.

The retail client blanks ``[login] id=`` every time it logs in, and the
launcher refuses to start the next session unless it reads ``id=local``.
When the server runs on the same PC as the game, this watcher puts the value
back a moment after the game clears it.
"""

from __future__ import annotations

from pathlib import Path
import threading

from .eventlog import EventLog

DEFAULT_GAME_CONFIG = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\Ironsight_wpg\config.ini"
)
POLL_SECONDS = 2.0


def restore_identity(data: bytes) -> bytes | None:
    """Return fixed bytes if the [login] id is blank, else None."""

    lines = data.split(b"\n")
    in_login = False
    changed = False
    for i, line in enumerate(lines):
        body = line.rstrip(b"\r")
        if body.startswith(b"[") and body.endswith(b"]"):
            in_login = body.strip().lower() == b"[login]"
        elif in_login and body.strip().lower() == b"id=":
            ending = line[len(body):]
            lines[i] = b"id=local" + ending
            changed = True
    return b"\n".join(lines) if changed else None


class ConfigGuard:
    def __init__(self, path: str | Path, log: EventLog, interval: float = POLL_SECONDS) -> None:
        self.path = Path(path)
        self._log = log
        self._interval = interval
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._failed = False

    def start(self) -> "ConfigGuard":
        self._thread.start()
        return self

    def close(self) -> None:
        self._stop.set()
        self._thread.join(2)

    def check_once(self) -> bool:
        try:
            data = self.path.read_bytes()
            fixed = restore_identity(data)
            if fixed is None:
                self._failed = False
                return False
            self.path.write_bytes(fixed)
        except OSError as exc:
            if not self._failed:  # log once, not every poll
                self._log.write("config_restore_failed", path=str(self.path),
                                error=type(exc).__name__)
                self._failed = True
            return False
        self._failed = False
        self._log.write("config_restored", path=str(self.path))
        return True

    def _loop(self) -> None:
        while not self._stop.wait(self._interval):
            self.check_once()
