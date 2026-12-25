# SPDX-License-Identifier: AGPL-3.0-only
"""Battle Royale (Solo), mode 45 (brm.py): the barrier (the game's fd
message), the damage outside it, the loot, one life, the last one standing."""

from pathlib import Path
import random
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import brm  # noqa: E402
from sightline_dev import login_flow, matchstate  # noqa: E402

REPLAY = Path(_REPLAY_17)


class Barrier(unittest.TestCase):
    def setUp(self):
        brm.reset(True, 1021)
        self.addCleanup(brm.reset)

    def test_the_maps_own_sizes_and_centres(self):
        self.assertEqual(brm.map_info(1021)["size"], 25000)
        self.assertEqual([round(v) for v in brm.map_info(1011)["centre"]], [-769, 39, 6393])
        self.assertEqual(brm.map_info(1022)["size"], 20000)

    def test_five_steps_60_then_50_percent_slowing_down(self):
        p = brm.plan(1021, rng=random.Random(1))
        self.assertEqual(len(p), 5)
        self.assertEqual([round(st["r1"]) for st in p], [15000, 7500, 3750, 1875, 938])
        self.assertEqual([round(st["speed"]) for st in p], [450, 360, 288, 230, 184])
        self.assertEqual(p[0]["close_at"], 30.0)
        self.assertAlmostEqual(p[0]["end_at"], 30.0 + 10000 / 450.0)
        self.assertAlmostEqual(p[1]["at"], p[0]["end_at"])
        self.assertAlmostEqual(p[4]["damage"], 5 * 1.2 ** 4)
        for st in p:                                                # the next circle inside this one
            d = ((st["c1"][0] - st["c0"][0]) ** 2 + (st["c1"][2] - st["c0"][2]) ** 2) ** 0.5
            self.assertLessEqual(d, st["r0"] - st["r1"] + 1e-6)

    def test_the_circle_waits_then_closes(self):
        brm.start(100.0, 1021, rng=random.Random(2))
        st = brm.S["plan"][0]
        c, r, dmg = brm.circle(120.0)
        self.assertEqual((r, dmg), (25000.0, 5.0))
        half = 100.0 + (st["close_at"] + st["end_at"]) / 2
        self.assertAlmostEqual(brm.circle(half)[1], 20000.0, places=3)
        self.assertAlmostEqual(brm.circle(100.0 + st["end_at"] + 1)[1], 15000.0, places=3)
        far = (c[0] + 30000.0, 0.0, c[2])
        self.assertEqual(brm.outside(far, 120.0), 5.0)
        self.assertEqual(brm.outside(c, 120.0), 0.0)

    def test_the_messages_are_the_games_layout(self):
        brm.start(100.0, 1021, rng=random.Random(3))
        first = brm.due_msgs(100.0)
        self.assertEqual(len(first), 1)
        m = first[0]
        self.assertEqual(m[:2], b"\xfd\x01")
        self.assertEqual(len(m), 2 + 16 + 12)
        r0, r1, speed, wait = struct.unpack_from("<IIII", m, 2)
        self.assertEqual((r0, r1, speed, wait), (25000, 15000, 450, 30000))
        self.assertEqual(brm.due_msgs(110.0), [])
        self.assertEqual(len(brm.due_msgs(100.0 + brm.S["plan"][1]["at"])), 1)
        self.assertEqual(brm.standing_msg(938, (1, 2, 3)), b"\xfd\x00" + struct.pack("<I3h", 938, 1, 2, 3))

    def test_the_last_one_standing_and_the_clock(self):
        self.assertIsNone(brm.decide([("pid", 1, 0, 0), ("pid", 2, 0, 0)][:0] + [(("pid", 1), 0, 50), (("pid", 2), 1, 20)]))
        self.assertEqual(brm.decide([(("pid", 2), 1, 20)]), ("pid", 2))
        brm.reset(True, 1021)
        self.assertEqual(brm.at_time([(("pid", 1), 2, 10.0), (("pid", 3), 2, 90.0), (("pid", 4), 1, 100.0)]),
                         ("pid", 3))

    def test_loot_on_distinct_points(self):
        pts = [[i * 100, 0, 0] for i in range(30)]
        guns, mags = brm.loot_plan(pts, 12, 6, rng=random.Random(4))
        self.assertEqual((len(guns), len(mags)), (12, 6))
        spots = [tuple(p) for _g, p in guns] + [tuple(p) for p in mags]
        self.assertEqual(len(set(spots)), 18)
        self.assertTrue(all(g in brm.LOOT_GUNS for g, _p in guns))


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id, self.account_id = launch_id, account_id
        self.pushed = []
        self.push = self.pushed.append


@unittest.skipUnless(REPLAY.exists() and brm.DATA, "needs the recorded replay")
class InTheMatch(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        settings = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", settings)
        login_flow.match_settings = lambda: dict(settings(), brm_royale=True, raw_modes=True)
        current = login_flow.current_map
        self.addCleanup(setattr, login_flow, "current_map", current)
        login_flow.current_map = lambda: 1021                      # Downtown
        matchstate.MATCH.players.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        self.addCleanup(brm.reset)
        b = login_flow.bots
        saved = {k: b._STATE.get(k) for k in ("finished", "live_at")}
        saved_bots = dict(b._STATE["bots"])
        saved_info = dict(login_flow._MATCH_INFO)
        login_flow._MATCH_INFO.clear()
        saved_timers = list(b._STATE["timers"])
        saved_rules = (b.PLAYER_RESPAWN_SECONDS, b.BOT_RESPAWN_SECONDS, b.SPAWN_PROTECT_SECONDS,
                       b.RESPAWN_DELAY_SECONDS, b._STATE.get("no_regen"), b.RESPAWN)

        def restore():
            for k, v in saved.items():
                if v is None:
                    b._STATE.pop(k, None)
                else:
                    b._STATE[k] = v
            b._STATE["bots"].clear()
            b._STATE["bots"].update(saved_bots)
            b._PLAYERS.clear()
            for t in (login_flow._round_clock, login_flow._round_started):
                t.clear()
            login_flow._MATCH_INFO.clear()
            login_flow._MATCH_INFO.update(saved_info)
            b._STATE["timers"][:] = saved_timers
            (b.PLAYER_RESPAWN_SECONDS, b.BOT_RESPAWN_SECONDS, b.SPAWN_PROTECT_SECONDS,
             b.RESPAWN_DELAY_SECONDS, b._STATE["no_regen"], b.RESPAWN) = saved_rules
        self.addCleanup(restore)
        b._PLAYERS.clear()
        b._STATE["finished"] = False
        for t in (login_flow._round_clock, login_flow._round_started):
            t.clear()
        self.handler = login_flow.make_login_handler(None)
        self.a = FakeSession(b"R" * 16, 41)
        login_flow._match_mode[self.a.launch_id] = brm.MODE
        self.addCleanup(login_flow._match_mode.pop, self.a.launch_id, None)
        self.out = list(self.handler(self.a, Frame(0, bytes.fromhex("770000000000000000370000000000"))))
        self.pa = matchstate.MATCH.by_launch(self.a.launch_id)
        login_flow._round_clock[self.a.launch_id] = time.monotonic()

    def sent(self):
        return [m for msgs in self.a.pushed for m in (msgs if isinstance(msgs, list) else [msgs])
                if isinstance(m, (bytes, bytearray))]

    def test_a_knife_the_barrier_the_loot(self):
        self.assertTrue(brm.active())
        enter = next(m for m in self.out if m[:1] == b"\x77")
        d, _ = login_flow.parse_loadout_block(enter, 23)
        self.assertEqual([i for i, w in enumerate(d["weapons"]) if w and i != 9], [4])   # the knife only
        self.assertIn(b"royal_player", enter)
        login_flow.bots._STATE["live_at"] = time.monotonic()
        self.a.pushed.clear()
        with mock.patch.object(login_flow, "_brm_bots_seek", lambda now: []):    # (a bot beside a gun takes it at once)
            login_flow._brm_tick()
        sent = self.sent()
        self.assertTrue(any(m[:2] == b"\xfd\x01" for m in sent))
        guns = [m for m in sent if m[:2] == b"\xb1\x00"]
        mags = [m for m in sent if m[:2] == b"\xb1\x06"]
        self.assertGreaterEqual(len(guns), 12)
        self.assertGreaterEqual(len(mags), 6)
        bots = login_flow.bots._STATE["bots"]
        self.assertTrue(bots and all(b["melee_only"] for b in bots.values()))
        # a gun off the floor: one magazine
        obj = struct.unpack_from("<I", guns[0], 2 + 13)[0]
        got = login_flow.bots.pickup_weapon(self.pa.entity, b"\xb3" + struct.pack("<I", obj))
        b5 = next(m for m in got if m[:1] == b"\xb5")
        gun = struct.unpack_from("<H", b5, 6)[0]
        mag, reserve = struct.unpack_from("<HH", b5, len(b5) - 4)
        self.assertEqual((mag, reserve), (login_flow.bots.GUNS[gun]["mag"], 0))
        self.assertFalse(login_flow.bots.RESPAWN)                  # one life

    def test_bots_start_with_their_knife_only(self):
        """Nov 13, a player's report"""
        bots = login_flow.bots._STATE["bots"]
        self.assertTrue(bots)
        for b in bots.values():
            d, _ = login_flow.parse_loadout_block(b["block"], 0)
            self.assertEqual([i for i, w in enumerate(d["weapons"]) if w and i != 9], [4])
            self.assertIn(b"royal_player", b["block"])
            self.assertEqual(b["hold_slot"], 4)
            if b.get("af") is not None and b.get("ent_at") is not None:
                self.assertIn(b"royal_player", b["af"])
        # finding a gun later: into slot 0 and in hand
        ent, b = next(iter(bots.items()))
        b["arm_at"] = 0.0
        b["hp"] = 100.0
        out = login_flow._brm_arm(time.monotonic())
        self.assertTrue(any(m[:1] == b"\xb5" and struct.unpack_from("<I", m, 1)[0] == ent for m in out))
        # slot 0, or slot 1 for a sidearm drawn from a loot_gun_pool (Dec 17; a pool another test set)
        self.assertIn(b["hold_slot"], (0, 1))

    def test_bots_go_and_get_a_gun(self):
        """Nov 15, a player's report"""
        lb = login_flow.bots
        login_flow.bots._STATE["live_at"] = time.monotonic()
        login_flow._brm_tick()                                    # the loot goes down
        bots = lb._STATE["bots"]
        ent, b = next(iter(bots.items()))
        self.assertGreater(b["arm_at"] - time.monotonic(), login_flow.BR_ARM_FALLBACK[0] - 1)
        b["hp"] = 100.0
        obj, p, _d = lb.loot_gun_near(b["pos"], 1e9, rise=1e9)
        # far off: on its way, and no fight with an enemy 10 m away
        b["pos"] = [p[0] + 1000.0, p[1], p[2]]
        # the nearest gun from there (the loot is random: another one may lie
        # closer than the one it was moved away from)
        obj, p, _d = lb.loot_gun_near(b["pos"], login_flow.BR_SEEK_GUN_CM)
        others = [e for e in bots if e != ent]
        for e in others:
            bots[e]["melee_only"] = False                          # only this one looks
        login_flow._brm_bots_seek(time.monotonic())
        self.assertEqual(b["seek_gun"], obj)
        self.assertEqual(b["focus"], list(p))
        bp = b["pos"]                                              # an enemy 10 m off the bot
        lb._PLAYERS[0x7F01] = {"pos": [bp[0], bp[1], bp[2] + 1000.0], "team": 1 - b.get("team", 0),
                               "t": time.monotonic(), "hp": 100}
        self.addCleanup(lb._PLAYERS.pop, 0x7F01, None)
        self.assertIsNone(lb._targets(b, time.monotonic(), 5000.0))
        # there: picked up, in hand, off the ground
        b["pos"] = [p[0] + 50.0, p[1], p[2]]
        out = login_flow._brm_bots_seek(time.monotonic())
        self.assertEqual([m[:1] for m in out][:4], [b"\xb5", b"\xb4", b"\x9c", b"\x85"])
        self.assertTrue(all(m[:1] == b"\xf3" for m in out[4:]) and len(out) > 4)   # the draw's sub actions (Nov 28)
        self.assertEqual(struct.unpack_from("<II", out[1], 1), (ent, obj))
        self.assertFalse(b["melee_only"])
        self.assertNotIn("seek_gun", b)
        self.assertNotIn("arm_at", b)
        self.assertNotIn(obj, lb._WEAPON_DROPS)

    def test_outside_hurts_and_the_last_one_wins(self):
        now = time.monotonic()
        login_flow.bots._STATE["live_at"] = now - 5.0
        login_flow._brm_tick()
        c, r, _d = brm.circle(now)
        me = login_flow.bots._PLAYERS[self.pa.entity]
        me.update(pos=[c[0] + r + 500.0, c[1], c[2]], hp=100.0, dead=False, protected_until=0)
        brm.S["tick_at"] = 0.0
        login_flow._brm_tick()
        self.assertLess(me["hp"], 100.0)
        for b in login_flow.bots._STATE["bots"].values():
            b["hp"] = 0
        brm.S.pop("winner", None)
        login_flow._brm_tick()
        self.assertEqual(brm.S["winner"], ("pid", self.a.account_id))
        self.assertTrue(login_flow._score_reached(brm.MODE))
        self.assertEqual(login_flow._ffa_mvp(brm.MODE), self.a.account_id)


if __name__ == "__main__":
    unittest.main()
