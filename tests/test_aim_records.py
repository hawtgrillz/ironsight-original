# SPDX-License-Identifier: AGPL-3.0-only
"""Aimed shots in Weapon Records (Dec 17: the aimed share is always 0 %). The first byte of the player's own movement
state, bit 0x02, says "aiming". A trial behind
"aim_records" (counting) and "aim_bit_log" (an "aim_bit" event per shot), both off by default."""
import os
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import login_flow as lf, weaponrec as wr  # noqa: E402
import test_weaponrec as twr  # noqa: E402  (its in-game harness, borrowed: not its tests)

AK, AID = 1, 4243
HIP, AIMED = 8, 10           # the official state bytes (8: 81% of states, 10: 57% of shots)


def fields(b: bytes) -> dict:
    v = struct.unpack("<21I2fI", b)
    return {"hits": list(v[0:7]), "aimed_hits": list(v[7:14]), "shots": v[14], "aimed_shots": v[15],
            "hip_dist": v[21], "aimed_dist": v[22]}


class Record(unittest.TestCase):
    def setUp(self):
        wr.drop(AID)
        self.addCleanup(wr.drop, AID)

    def test_aimed_shots_and_hits_are_a_subset(self):
        for i in range(10):                           # each hit comes before its shot
            if i == 0:
                wr.hit(AID, AK, 0, 1000.0)            # a hip-fire head shot
            elif i >= 4:
                wr.hit(AID, AK, 2, 3000.0, aimed=i >= 6)
            wr.shot(AID, AK, aimed=i >= 6)            # 4 aimed
        row = wr.take(AID)[str(AK)]
        self.assertEqual((row["shots"], row["aimed_shots"]), (10, 4))
        self.assertEqual(row["hits"], [1, 0, 6, 0, 0, 0, 0])
        self.assertEqual(row["aimed_hits"], [0, 0, 4, 0, 0, 0, 0])
        st = {}
        wr.merge(st, {str(AK): row})
        f = fields(wr.block(st["weapon_rec"][str(AK)]))
        self.assertEqual((f["shots"], f["aimed_shots"], f["hits"], f["aimed_hits"]),
                         (10, 4, [1, 0, 6, 0, 0, 0, 0], [0, 0, 4, 0, 0, 0, 0]))
        self.assertAlmostEqual(f["aimed_dist"], 3000.0)
        self.assertAlmostEqual(f["hip_dist"], (1000.0 + 2 * 3000.0) / 3, places=2)

    def test_nothing_aimed_goes_out_and_shows_as_before(self):
        for _ in range(3):
            wr.shot(AID, AK)
        wr.hit(AID, AK, 2, 1500.0)
        row = wr.take(AID)[str(AK)]
        self.assertFalse(set(wr.AIMED_FIELDS) & set(row))         # the rows (main link, PUG stats) as before
        st = {}
        wr.merge(st, {str(AK): row})
        self.assertFalse(set(wr.AIMED_FIELDS) & set(st["weapon_rec"][str(AK)]))
        f = fields(wr.block(st["weapon_rec"][str(AK)]))
        self.assertEqual((f["aimed_shots"], f["aimed_hits"], f["aimed_dist"]), (0, [0] * 7, 0.0))
        self.assertAlmostEqual(f["hip_dist"], 1500.0)

    def test_an_old_record_takes_aimed_numbers_on(self):
        st = {"weapon_rec": {str(AK): {"hits": [1, 0, 0, 0, 0, 0, 0], "shots": 50, "kills": 0, "deaths": 0,
                                       "assists": 0, "headshots": 0, "dist": 900.0, "dist_n": 1, "seconds": 0}}}
        wr.merge(st, {str(AK): {"hits": [0, 0, 1, 0, 0, 0, 0], "shots": 2, "aimed_shots": 2,
                                "aimed_hits": [0, 0, 1, 0, 0, 0, 0], "dist": 2000.0, "dist_n": 1,
                                "adist": 2000.0, "adist_n": 1}})
        f = fields(wr.block(st["weapon_rec"][str(AK)]))
        self.assertEqual((f["shots"], f["aimed_shots"], f["aimed_hits"][2]), (52, 2, 1))
        self.assertAlmostEqual((f["hip_dist"], f["aimed_dist"]), (900.0, 2000.0))

    def test_bad_aimed_numbers_never_exceed_the_totals(self):
        f = fields(wr.block({"hits": [1, 0, 0, 0, 0, 0, 0], "shots": 3, "aimed_shots": 9,
                             "aimed_hits": [5, 5, 0, 0, 0, 0, 0], "dist": 100.0, "dist_n": 1,
                             "adist": 900.0, "adist_n": 4}))
        self.assertEqual((f["aimed_shots"], f["aimed_hits"][:2]), (3, [1, 0]))
        self.assertAlmostEqual(f["aimed_dist"], 100.0)


@unittest.skipUnless(twr.REPLAY.exists(), "needs the recorded replay")
class Shots(unittest.TestCase):
    """The game's own F1 / 90 and the shooter's own state reach the record."""
    BOT = twr.Wiring.BOT
    setUp = twr.Wiring.setUp
    tearDown = twr.Wiring.tearDown

    def on(self, **kw):
        self.settings = dict(kw)
        lf.match_settings = lambda: dict(self.settings)

    def state(self, byte, age=0.0):
        lf.bots._PLAYERS[self.ent]["aim_state"] = (byte, 0x00, time.monotonic() - age)

    def ten_and_ten(self, logged):
        with mock.patch.object(lf, "_log_event", lambda kind, **f: logged.append((kind, f))):
            for byte in [HIP] * 10 + [AIMED] * 10:
                self.state(byte)
                lf.ammo_fired(self.ent, twr.fire(self.ent, 0))
            self.state(AIMED)
            lf._record_hit(self.player, twr.hitinfo(self.BOT, self.ent, self.gun))
        return wr.take(Sess.account_id)[str(self.gun)]

    def test_off_by_default_nothing_aimed_nothing_logged(self):
        logged = []
        row = self.ten_and_ten(logged)
        self.assertEqual(row["shots"], 20)
        self.assertNotIn("aimed_shots", row)
        self.assertFalse([k for k, _f in logged if k == "aim_bit"])

    def test_ten_hip_then_ten_aimed(self):
        self.on(aim_records=True, aim_bit_log=True)
        logged = []
        row = self.ten_and_ten(logged)
        self.assertEqual((row["shots"], row["aimed_shots"], row["aimed_hits"][0]), (20, 10, 1))
        lines = [f for k, f in logged if k == "aim_bit"]
        self.assertEqual([f["aim"] for f in lines], [False] * 10 + [True] * 10)
        self.assertEqual([f["state"] for f in lines], [HIP] * 10 + [AIMED] * 10)
        self.assertTrue(all(f["account"] == Sess.account_id and f["gun"] == self.gun for f in lines))

    def test_the_log_alone_counts_nothing_aimed(self):
        self.on(aim_bit_log=[Sess.account_id])
        logged = []
        row = self.ten_and_ten(logged)
        self.assertNotIn("aimed_shots", row)
        lines = [f for k, f in logged if k == "aim_bit"]
        self.assertEqual(len(lines), 20)
        self.assertFalse(any(f["counted"] for f in lines))
        self.on(aim_bit_log=[1])                           # someone else listed
        logged = []
        self.ten_and_ten(logged)
        self.assertFalse(logged)

    def test_a_stale_state_isnt_aimed(self):
        self.on(aim_records=True)
        self.state(AIMED, age=lf.AIM_STATE_MAX_AGE + 0.1)
        lf.ammo_fired(self.ent, twr.fire(self.ent, 0))
        lf.bots._PLAYERS[self.ent].pop("aim_state")
        lf.ammo_fired(self.ent, twr.fire(self.ent, 0))
        row = wr.take(Sess.account_id)[str(self.gun)]
        self.assertEqual(row["shots"], 2)
        self.assertNotIn("aimed_shots", row)

    def test_unlimited_ammo_counts_aimed_too(self):
        self.on(aim_records=True)
        lf.bots._STATE["unlimited_ammo"] = True
        self.addCleanup(lf.bots._STATE.pop, "unlimited_ammo", None)
        lf.bots.reset_ammo(self.ent)
        self.state(AIMED)
        lf.ammo_fired(self.ent, twr.fire(self.ent, 0))
        self.assertEqual(wr.take(Sess.account_id)[str(self.gun)]["aimed_shots"], 1)

    def test_the_movement_packet_keeps_the_state_byte(self):
        import test_udp_echo as tue
        saved_lane = getattr(lf.lanes, "ACTIVE_UDP_LANE", None)
        lf.lanes.ACTIVE_UDP_LANE = tue.Lane()
        self.addCleanup(setattr, lf.lanes, "ACTIVE_UDP_LANE", saved_lane)

        class S:
            account_id, launch_id = Sess.account_id, Sess.launch_id

            def push(self, m):
                pass
        self.player.session = S()
        b2 = bytearray(tue.BLOCK2)
        b2[0], b2[1] = AIMED, 0x10
        struct.pack_into("<3h", b2, 9, 100, 0, 0)
        lf.udp_handler(S(), tue.dgram(b"\x84\x01\x02" + struct.pack("<I", self.ent) + bytes(b2)))
        aiming, byte, move, age = lf.aim_now(self.ent)
        self.assertEqual((aiming, byte, move), (True, AIMED, 0x10))
        self.assertLess(age, 250)


Sess = twr.Sess


class Protection(unittest.TestCase):
    def test_a_throw_still_ends_it(self):
        self.assertEqual(lf.PROTECTION_ENDING_SUBACTIONS, (0x17,))      # the throw's release (official: 6 of 66)


if __name__ == "__main__":
    unittest.main()
