# SPDX-License-Identifier: AGPL-3.0-only
"""Shared state for the one running match.

Kept in its own module because ``login_flow`` is hot-reloaded: reloading it
must not forget who is in the match.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import threading

FIRST_ENTITY = 0x4B1  # entity id the recorded opening uses for the local player


@dataclass
class Player:
    launch_id: bytes
    account_id: int
    handle: str
    entity: int
    slot: int
    session: object = None  # TCP session of the match link (has .push)
    udp_counter: int = 0


@dataclass
class Match:
    lock: threading.RLock = field(default_factory=threading.RLock)
    players: dict = field(default_factory=dict)  # launch_id -> Player

    def join(self, launch_id: bytes, account_id: int, handle: str, session) -> tuple[Player, list[Player]]:
        """Add (or re-add) a player. Returns the player and everyone else."""
        with self.lock:
            old = self.players.pop(launch_id, None)
            used = {p.slot for p in self.players.values()}
            slot = old.slot if old is not None and old.slot not in used else next(
                i for i in range(64) if i not in used)
            entity = FIRST_ENTITY if slot == 0 else FIRST_ENTITY + 0x10 * slot
            player = Player(launch_id, account_id, handle, entity, slot, session)
            others = list(self.players.values())
            self.players[launch_id] = player
            return player, others

    def leave(self, launch_id: bytes) -> tuple[Player | None, list[Player]]:
        with self.lock:
            player = self.players.pop(launch_id, None)
            return player, list(self.players.values())

    def by_session(self, session) -> Player | None:
        with self.lock:
            for p in self.players.values():
                if p.session is session:
                    return p
            return None

    def by_launch(self, launch_id: bytes) -> Player | None:
        with self.lock:
            return self.players.get(launch_id)

    def others(self, launch_id: bytes) -> list[Player]:
        with self.lock:
            return [p for p in self.players.values() if p.launch_id != launch_id]


MATCH = Match()
