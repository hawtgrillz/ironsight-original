# SPDX-License-Identifier: AGPL-3.0-only
"""Drone records and drone challenges (Oct 26, the owner).

- Records > Drones (0x14017c040) reads each drone item's block: u32 16 =
  kills, 19 = calls, 20 = total score. The server never filled it.
- Nothing reported drone_use or destroy_drone, and the "tactical" challenges
  (Tactical Drone Trial, Spy Game...) were never active.
"""
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import progress as pg, weaponrec as wr, login_flow as lf, drones  # noqa: E402

AID = 4343
STALKER, SPY, HELLBIRD = 24, 1, 11


def fields(b: bytes):
    v = struct.unpack("<24I", b)
    return {"kills": v[16], "calls": v[19], "score": v[20]}


class Counting(unittest.TestCase):
    def setUp(self):
        wr.drop(AID)
        self.addCleanup(wr.drop, AID)

    def test_calls_kills_and_score(self):
        wr.drone_call(AID, HELLBIRD, uid=0x10000123)
        wr.drone_call(AID, HELLBIRD)
        wr.drone_kill(AID, HELLBIRD, 100)
        wr.drone_kill(AID, HELLBIRD, 100)
        wr.drone_call(AID, STALKER)
        out = wr.take_drones(AID)
        self.assertEqual(out[str(HELLBIRD)], {"calls": 2, "kills": 2, "score": 200, "uid": 0x10000123})
        self.assertEqual(out[str(STALKER)]["calls"], 1)
        self.assertEqual(wr.take_drones(AID), {})            # taken once

    def test_block_layout(self):
        b = wr.drone_block({"calls": 4, "kills": 9, "score": 950})
        self.assertEqual(len(b), wr.BLOCK_SIZE)
        self.assertEqual(fields(b), {"kills": 9, "calls": 4, "score": 950})
        self.assertEqual(wr.drone_block(None), bytes(96))

    def test_block_word_14_is_twice_the_calls(self):
        # every official drone block (331 in the recordings) had u32 14 = 2 x calls (Dec 18)
        v = struct.unpack("<24I", wr.drone_block({"calls": 92, "kills": 66, "score": 1150}))
        self.assertEqual(v[14], 184)
        self.assertEqual([i for i, x in enumerate(v) if x], [14, 16, 19, 20])

    def test_merge_adds_up(self):
        st = {}
        self.assertEqual(wr.merge_drones(st, {str(HELLBIRD): {"calls": 1, "kills": 3, "score": 300}}), [HELLBIRD])
        wr.merge_drones(st, {str(HELLBIRD): {"calls": 2, "kills": 1, "score": 100, "uid": 77}})
        self.assertEqual(st["drone_rec"][str(HELLBIRD)], {"calls": 3, "kills": 4, "score": 400, "uid": 77})
        self.assertEqual(wr.merge_drones(st, {"x": {"calls": 1}, "5": "no"}), [])


class Challenges(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.st = pg.Store(os.path.join(self.tmp.name, "progress.json")).get(7)
        self.chal = pg.data()["_challenges"]

    def test_drone_challenges_are_active(self):
        active = pg.active_challenges(self.st)
        self.assertIn(20010, active)        # Tactical Drone Trial I: use a Stalker Drone
        self.assertIn(44000, active)        # Spy Game I: use a Spy Drone 20 times
        self.assertIn(113, active)          # Creating a Clean Environment I: destroy 5 drones

    def test_use_matches_the_drone(self):
        stalker = self.chal[20010]
        self.assertEqual(pg._matches(stalker, "drone_use", {"drone": STALKER, "attack": 0}), 1)
        self.assertEqual(pg._matches(stalker, "drone_use", {"drone": SPY, "attack": 0}), 0)
        self.assertEqual(pg._matches(stalker, "kill", {"gun": 1}), 0)

    def test_tactical_or_offensive(self):
        tactical, offensive = self.chal[90118], self.chal[90119]
        self.assertEqual(pg._matches(tactical, "drone_use", {"drone": STALKER, "attack": 0}), 1)
        self.assertEqual(pg._matches(tactical, "drone_use", {"drone": HELLBIRD, "attack": 1}), 0)
        self.assertEqual(pg._matches(offensive, "drone_use", {"drone": HELLBIRD, "attack": 1}), 1)

    def test_destroy_with_the_gun(self):
        emp = self.chal[90117]               # destroy 5 drones with the EMP Launcher or MSGL
        self.assertEqual(pg._matches(emp, "destroy_drone", {"gun": 198}), 1)
        self.assertEqual(pg._matches(emp, "destroy_drone", {"gun": 1}), 0)
        self.assertEqual(pg._matches(self.chal[113], "destroy_drone", {"gun": 1}), 1)

    def test_record_moves_and_finishes(self):
        moved = []
        for _ in range(3):
            moved += pg.record(self.st, "drone_use", {"drone": STALKER, "attack": 0})
        done = [m for m in moved if m[1] == 20010 and m[4]]
        self.assertEqual(len(done), 1)
        self.assertIn(20010, self.st["challenges"]["done"])
        self.assertIn(20011, pg.active_challenges(self.st))     # the next in the chain

    def test_the_award_keeps_the_drone_record(self):
        out = pg.apply_match(self.st, {"mode": 1, "score": 100,
                                       "drone_stats": {str(HELLBIRD): {"calls": 1, "kills": 2, "score": 200}}})
        self.assertEqual(out["drone_rec_drones"], [HELLBIRD])
        self.assertEqual(self.st["drone_rec"][str(HELLBIRD)]["kills"], 2)


class Items(unittest.TestCase):
    def setUp(self):
        self.saved = lf.progress_state
        self.slots = lf._load_json_cached(lf.UNLOCK_SLOTS_PATH, {})["slots"]
        self.spy = [lf._ITEM_UID_BASE + i for i, s in enumerate(self.slots)
                    if len(s) == 4 and s[0] == lf.DRONE_TYPE and s[3] == SPY]
        rec = {str(SPY): {"calls": 5, "kills": 0, "score": 250, "uid": self.spy[-1]}}
        lf.progress_state = lambda aid, cached_only=False: {"drone_rec": rec}

    def tearDown(self):
        lf.progress_state = self.saved

    def test_the_item_called_last_carries_the_record(self):
        self.assertGreater(len(self.spy), 1)                 # the Spy Drone has several items
        blocks = lf._record_blocks(AID, self.spy)
        self.assertEqual(list(blocks), [self.spy[-1]])
        self.assertEqual(fields(blocks[self.spy[-1]]), {"kills": 0, "calls": 5, "score": 250})

    def test_after_a_match(self):
        saved = lf._SENT_ITEMS.get(b"d" * 8)
        lf._SENT_ITEMS[b"d" * 8] = set(self.spy)
        self.addCleanup(lambda: lf._SENT_ITEMS.pop(b"d" * 8, None) if saved is None
                        else lf._SENT_ITEMS.__setitem__(b"d" * 8, saved))
        frames = lf.weapon_record_frames(AID, [], b"d" * 8, drones_used=[SPY])
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0][:1], b"\xb7")
        self.assertEqual(struct.unpack_from("<Q", frames[0], 1)[0], self.spy[-1])


class Hooks(unittest.TestCase):
    def test_hooks_are_wired(self):
        self.assertIs(drones._KEPT.get("use_hook"), lf._drone_used)
        self.assertIs(lf.bots._STATE.get("record_hook"), lf._record_kill)

    def test_a_drone_kill_goes_on_the_drone(self):
        wr.drop(AID)
        self.addCleanup(wr.drop, AID)

        class P:
            account_id = AID
            entity = 0x5151
        saved = lf._kill_player
        lf._kill_player = lambda e: P if e == P.entity else None
        self.addCleanup(setattr, lf, "_kill_player", saved)
        with drones._lock:
            drones._OBJ[0x7A7A] = {"owner": P.entity, "drone": HELLBIRD, "slot": 0, "item": 0, "uid": 0}
        self.addCleanup(drones._OBJ.pop, 0x7A7A, None)
        lf._record_kill(0x9999, P.entity, 9115, False, [], via=0x7A7A)
        self.assertEqual(wr.take_drones(AID)[str(HELLBIRD)]["kills"], 1)
        self.assertEqual(wr.take(AID), {})                     # not a gun kill

    def test_a_firefly_blast_kill_goes_on_the_firefly(self):
        """Oct 27, a player: Firefly kills never showed in the drone records.
        A self-destructing drone's object is gone when its blast kills."""
        wr.drop(AID)
        self.addCleanup(wr.drop, AID)

        class P:
            account_id = AID
            entity = 0x5152
        saved = lf._kill_player
        lf._kill_player = lambda e: P if e == P.entity else None
        self.addCleanup(setattr, lf, "_kill_player", saved)
        lf._record_kill(0x9998, P.entity, 9105, False, [])          # the Firefly's gun, no object
        self.assertEqual(wr.take_drones(AID)["17"]["kills"], 1)
        self.assertEqual(wr.take(AID), {})


if __name__ == "__main__":
    unittest.main()
