# SPDX-License-Identifier: AGPL-3.0-only
"""Counters for three kinds of mistake that ran for weeks because no log line said so (Dec 22):

- the same message over and over: a dropped launcher made a player's game report the same object 350 times a second, 536,000
  lines in one match. A connection that gets or sends more than FLOOD_N of one message (its first KEY_BYTES bytes the same)
  within WINDOW_S writes "msg_flood" (way, op, how many, those first bytes), again only every AGAIN_S. While it lasts the
  log keeps every FLOOD_KEEP-th of those lines ("log_flood_cap": false = all of them).
- a request our rules take but answer with nothing (refused, unknown item, wrong moment): "quiet_requests", the count of
  each kind (its first byte or two) every QUIET_EVERY_S, no account and no content.
- an entry that says it has parts and names none (a gun on the ground or picked up, b1 / b5): "empty_entry", the gun, at
  most once an hour each. The official server never sent one.

Match setting "traffic_watch": false = none of it."""
from __future__ import annotations

import struct
import time

WINDOW_S, FLOOD_N, AGAIN_S, KEY_BYTES, FLOOD_KEEP = 10.0, 400, 60.0, 5, 100      # 5: the op and its first u32
QUIET_EVERY_S, EMPTY_EVERY_S = 600.0, 3600.0
MAX_KEYS = 512
# sent all the time by design: pings, positions, heartbeats, states
STEADY = frozenset((0x07, 0xAB, 0xC7, 0x84, 0xCE, 0xC9))
# the game's own habit, every frame for as long as it lasts: PlayerAssist (25,355 in 118 official recordings, never
# answered). Its lines are thinned out like a flood's, without a msg_flood
HABIT = frozenset((0xE0,))
S: dict = {"on": True, "cap": True, "quiet": {}, "quiet_at": None, "empty": {}}


def settings(st: dict) -> None:
    S["on"] = st.get("traffic_watch", True) is not False
    S["cap"] = st.get("log_flood_cap", True) is not False


class Watch:
    """One connection's messages."""

    def __init__(self, write, **who) -> None:
        self._write, self._who = write, who
        self._n: dict = {}
        self._start = 0.0
        self._said: dict = {}

    def _flood(self, way: str, payload: bytes, now: float) -> bool:
        """True: this line may stay out of the log."""
        if not payload or payload[0] in STEADY:
            return False
        if now - self._start >= WINDOW_S or len(self._n) > MAX_KEYS:
            self._start, self._n = now, {}
        key = (way, bytes(payload[:KEY_BYTES]))
        n = self._n[key] = self._n.get(key, 0) + 1
        if n < FLOOD_N:
            return False
        if payload[0] in HABIT:
            return n % FLOOD_KEEP != 0
        said = self._said.get(key)
        if said is None or now - said[0] >= AGAIN_S:
            if len(self._said) > MAX_KEYS:
                self._said.clear()
            total = (said[1] if said else 0) + 1
            self._said[key] = [now, total]
            self._write("msg_flood", way=way, op=payload[0], key=key[1].hex(), n=n,
                        within_s=round(now - self._start, 1), times=total, **self._who)
        return n % FLOOD_KEEP != 0

    def note(self, way: str, payload: bytes, now: float | None = None) -> bool:
        """A message in ("in") or out ("out"). True: leave its line out of the log."""
        if not S["on"]:
            return False
        try:
            now = time.monotonic() if now is None else now
            if way == "out":
                empty_entry(self._write, payload, now)
            return self._flood(way, payload, now) and S["cap"]
        except Exception:
            return False


def empty_entry(write, payload: bytes, now: float) -> bool:
    """A b1 00 (gun on the ground) or b5 (gun picked up) with the "has parts" byte 1 and five empty places."""
    if len(payload) < 25 or payload[0] not in (0xB1, 0xB5):
        return False
    if payload[0] == 0xB1 and payload[1] != 0:
        return False
    at = 2 if payload[0] == 0xB1 else 6
    if payload[at + 12:at + 23] != b"\x01" + b"\xff\xff" * 5:
        return False
    gun = struct.unpack_from("<H", payload, at)[0]
    key = (payload[0], gun)
    if now - S["empty"].get(key, -EMPTY_EVERY_S) >= EMPTY_EVERY_S:
        S["empty"][key] = now
        write("empty_entry", op=payload[0], gun=gun)
    return True


def quiet(write, payload: bytes, now: float | None = None) -> None:
    """A request with a rule of ours that got no answer at all."""
    if not S["on"] or not payload or payload[0] in STEADY or payload[0] in HABIT:
        return
    now = time.monotonic() if now is None else now
    if S["quiet_at"] is None:
        S["quiet_at"] = now
    # a match message's second byte is mostly part of an object's number (b3, 9d ...), a lobby one's its kind
    key = bytes(payload[:2] if payload[0] < 0x80 or payload[0] == 0xF9 else payload[:1]).hex()
    if len(S["quiet"]) < MAX_KEYS or key in S["quiet"]:
        S["quiet"][key] = S["quiet"].get(key, 0) + 1
    if now - S["quiet_at"] >= QUIET_EVERY_S:
        counts, S["quiet"], S["quiet_at"] = S["quiet"], {}, now
        top = dict(sorted(counts.items(), key=lambda kv: -kv[1])[:40])
        write("quiet_requests", minutes=round(QUIET_EVERY_S / 60), kinds=len(counts), counts=top)
