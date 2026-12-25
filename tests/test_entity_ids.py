# SPDX-License-Identifier: AGPL-3.0-only
"""Entity ids start over with each new match (bots.restart_ids), Nov 1.

next_id (characters and objects, one counter as on the official server) ran
on for the server's whole life: Europe passed 0x10000, 26 h
after a restart, while the official server's ids stayed small (0x5xx) in
every match. The first player into a new match now starts them over, and
what the last match kept under those ids goes too.
"""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import drones, login_flow, matchstate  # noqa: E402

bots = login_flow.bots
REPLAY = Path(_REPLAY_17)
BASE = bots.ENTITY_BASE


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


def _player(launch: bytes, slot: int) -> matchstate.Player:
    return matchstate.Player(launch, 90 + slot, f"p{slot}",
                             matchstate.FIRST_ENTITY + 0x10 * slot, slot)


class RestartIds(unittest.TestCase):
    def setUp(self):
        matchstate.MATCH.players.clear()

    def tearDown(self):
        matchstate.MATCH.players.clear()
        for e in (0x10003, 0x10004, matchstate.FIRST_ENTITY, matchstate.FIRST_ENTITY + 0x10):
            for table in (bots._PIDS, bots._DROPS, bots._PLAYERS, bots._DAMAGE, bots._RENAMED):
                table.pop(e, None)

    def test_ids_start_over_and_the_last_matchs_state_goes(self):
        old, drop, me = 0x10003, 0x10004, matchstate.FIRST_ENTITY
        with bots._STATE["lock"]:
            bots._STATE["serial"] = bots._STATE["object"] = 0x10005
            bots._PIDS[old] = 7                         # a respawned player of the last match
            bots._PLAYERS[old] = {"team": 0}
            bots._DROPS[drop] = old                     # and its drop
            bots._PLAYERS[me] = {"team": 1}             # a slot's own id stays
            bots._DAMAGE[me] = {old: 1.0, 0x2C8: 1.0}   # hits by that old character
            bots._RENAMED[me + 0x10] = old
            fired = []
            bots._STATE["timers"].append((0.0, lambda: fired.append(1)))
        matchstate.MATCH.players[b"A" * 16] = _player(b"A" * 16, 0)   # the joiner
        self.assertTrue(bots.restart_ids())
        self.assertEqual(bots.next_id(), BASE + 1)
        self.assertNotIn(old, bots._PIDS)
        self.assertNotIn(old, bots._PLAYERS)
        self.assertNotIn(drop, bots._DROPS)
        self.assertIn(me, bots._PLAYERS)
        self.assertEqual(bots._DAMAGE[me], {0x2C8: 1.0})
        self.assertNotIn(me + 0x10, bots._RENAMED)
        bots.run_timers()
        self.assertEqual(fired, [])                     # the last match's timers are gone

    def test_an_old_grenades_id_no_longer_takes_a_drones_states(self):
        """Nov 1 review: thrown_by (object -> thrower) outlived the restart,
        so a drone given an id an earlier match's grenade had was taken for
        that grenade: its 99 01 states were swallowed (thrower != sender)."""
        old, me = 0x2001, matchstate.FIRST_ENTITY
        with bots._STATE["lock"]:
            bots._note_thrown_by(old, me + 0x10)      # last match: someone else's grenade
            bots._STATE.setdefault("contact_seen", {})[old] = 1.0
        matchstate.MATCH.players[b"A" * 16] = _player(b"A" * 16, 0)
        self.assertTrue(bots.restart_ids())
        self.assertNotIn(old, bots._STATE["thrown_by"])
        self.assertNotIn(old, bots._STATE["contact_seen"])
        drone = bots.new_object()
        self.assertEqual(drone, old)                  # the same id again
        sent = []
        state = b"\x99\x01" + struct.pack("<II", drone, 3)
        self.assertFalse(bots.thrown_object_state(state, me, sent.extend))   # left for drones
        self.assertEqual(sent, [])

    def test_an_item_nobody_took_is_not_the_next_matchs_magazine(self):
        """Dec 23: 53 items lay there at the end of a Cyborg match and 97 in Battle Royale; the next match's kill drops with
        their numbers were taken as a grenade, a sight or a drone, and gave no ammo."""
        with bots._STATE["lock"]:
            bots._STATE["serial"] = bots._STATE["object"] = BASE
        saved = bots.DROPS
        self.addCleanup(setattr, bots, "DROPS", saved)
        self.addCleanup(bots._DROPS.clear)
        self.addCleanup(bots._DROP_ITEMS.clear)
        bots.DROPS = True
        bots.place_item(5012, (0.0, 0.0, 0.0))
        self.assertTrue(bots.restart_ids())
        self.assertEqual(bots._DROP_ITEMS, {})
        bots._DROP_ITEMS[BASE + 1] = 5012                          # and even if one were left
        drop = struct.unpack_from("<I", bots.kill_drop(0x2C8, matchstate.FIRST_ENTITY, pos=[0.0, 0.0, 0.0])[0], 14)[0]
        self.assertEqual(drop, BASE + 1)
        self.assertEqual(bots.drop_item_of(drop), bots.DROP_ITEM)

    # kept from match to match on purpose: by player, by map, or cleared by their own mode's start
    KEPT = {"_STATS", "_STREAKS", "_NAV", "_GRID", "_FIRE", "_SPLASH_USE", "EXTRAS"}

    def test_no_table_keeps_an_old_number(self):
        """A new table by entity or object belongs into restart_ids, or in KEPT."""
        key = BASE + 0x700
        kept = {id(v) for v in bots._STATE.values() if isinstance(v, dict)}
        tables = {n: t for n, t in vars(bots).items() if isinstance(t, dict) and id(t) in kept and n not in self.KEPT}
        self.assertIn("_DROP_ITEMS", tables)
        self.assertGreater(len(tables), 20)
        for t in tables.values():
            t[key] = key
        try:
            self.assertTrue(bots.restart_ids())
            self.assertEqual([n for n, t in tables.items() if key in t], [])
        finally:
            for t in tables.values():
                t.pop(key, None)

    def test_not_while_someone_else_is_in_the_match(self):
        with bots._STATE["lock"]:
            bots._STATE["serial"] = bots._STATE["object"] = 0x3000
        for i, lid in enumerate((b"A" * 16, b"B" * 16)):
            matchstate.MATCH.players[lid] = _player(lid, i)
        self.assertFalse(bots.restart_ids())
        self.assertEqual(bots.next_id(), 0x3001)

    def test_drone_state_of_old_ids_goes(self):
        with drones._lock:
            drones._P[0x10003] = {"slots": []}
            drones._P[matchstate.FIRST_ENTITY] = {"slots": []}
        drones.forget_above(BASE)
        self.assertNotIn(0x10003, drones._P)
        self.assertIn(matchstate.FIRST_ENTITY, drones._P)
        drones.leave(matchstate.FIRST_ENTITY)


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class JoinRestartsIds(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        bots._PLAYERS.clear()
        bots._STATE["finished"] = False
        self.handler = login_flow.make_login_handler(None)

    def tearDown(self):
        matchstate.MATCH.players.clear()
        bots._PLAYERS.clear()

    def _join(self, lid: bytes, account: int):
        s = FakeSession(lid, account)
        login_flow._match_mode[lid] = 1
        list(self.handler(s, Frame(0, bytes.fromhex("770000000000000000030000000000"))))
        return s

    def test_the_first_player_in_starts_the_ids_over(self):
        with bots._STATE["lock"]:
            bots._STATE["serial"] = bots._STATE["object"] = 0x10000
        self._join(b"E" * 16, 3)
        self.assertLess(bots._STATE["serial"], BASE + 0x100)
        ids = [e for e in bots._STATE["bots"] if e > BASE]
        self.assertTrue(all(e < BASE + 0x100 for e in ids), [hex(e) for e in ids])

    def test_a_second_player_keeps_them(self):
        self._join(b"E" * 16, 3)
        with bots._STATE["lock"]:
            bots._STATE["serial"] = bots._STATE["object"] = 0x3000
        self._join(b"F" * 16, 4)
        self.assertGreaterEqual(bots._STATE["serial"], 0x3000)


if __name__ == "__main__":
    unittest.main()
