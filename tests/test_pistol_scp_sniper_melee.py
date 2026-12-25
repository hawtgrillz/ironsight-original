# SPDX-License-Identifier: AGPL-3.0-only
"""Three wishes (Dec 17), each behind a match setting that the test server turns on:
  - "pistol_scp_capture_points": Pistol Match's capture points a second (the game's own 20) as Secure Point's 10;
    its capture speed is already Secure Point's (the same rate by head count, the same 500 ms updates);
  - "pistol_scp_rounds": Pistol Match to 3 round wins (the game's own 2) as Secure Point;
  - "sniper_melee_hits": in the sniper modes the game swings the Claw Knife but sends no hit; the server resolves the
    swing itself, through the same path as a game's Melee 91."""
import struct
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
try:  # the round thread off
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

scp, bots = lf.scp, lf.bots


class Settings(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        p = mock.patch.object(lf, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)
        self.saved = dict(scp.S)
        self.addCleanup(lambda: (scp.S.clear(), scp.S.update(self.saved)))


class PistolPoints(Settings):
    def test_the_games_own_by_default(self):
        scp.S["mode"] = 64
        self.assertEqual(scp._tick_points(), 20)
        scp.S["mode"] = 14
        self.assertEqual(scp._tick_points(), 10)

    def test_as_secure_point(self):
        self.settings["pistol_scp_capture_points"] = 10
        scp.S["mode"] = 64
        self.assertEqual(scp._tick_points(), 10)
        self.settings["pistol_scp_capture_points"] = 0          # out of range: the game's own
        self.assertEqual(scp._tick_points(), 20)


class CaptureSpeed(unittest.TestCase):
    """The zone fills as fast in Pistol Match as in Secure Point, alone and with a second capturer."""

    def fill(self, mode, players):
        lock = lf._scp_lock
        lock.acquire()
        try:
            bots._PLAYERS.clear()
            bots._PIDS.clear()
            bots._STATE["bots"] = {}
            bots._STATE["live_at"] = 0.0
            t = 1000.0
            scp.start_match(1006, now=t, mode=mode)
            for _ in range(42):                      # past the zone's 20 s
                t += 0.5
                scp.tick([], lambda e, p: [], lambda m: None, now=t)
            c = scp.zone_centre(scp.S["site"])
            for i in range(players):
                bots._PLAYERS[0x401 + i] = {"team": 1, "dead": False, "hp": 100.0, "pos": [c[0] + 20 * i, c[1] - 100, c[2]]}
                bots._PIDS[0x401 + i] = 77 + i
            for _ in range(10):
                t += 0.5
                scp.tick([], lambda e, p: [], lambda m: None, now=t)
            return scp.S["zone"]["score"]
        finally:
            scp.reset()
            bots._PLAYERS.clear()
            lock.release()

    def test_same_as_secure_point(self):
        for n in (1, 2):
            self.assertEqual(self.fill(64, n), self.fill(14, n), n)


class PistolRounds(Settings):
    def test_the_games_own_by_default(self):
        self.assertEqual(lf.score_limit(64), 2)
        self.assertEqual(lf.score_limit(14), 3)

    def test_three_as_secure_point(self):
        self.settings["pistol_scp_rounds"] = 3
        self.assertEqual(lf.score_limit(64), 3)
        self.assertEqual(lf.room_goal(64, 2), 3)                 # the room shows it too
        self.settings["pistol_scp_rounds"] = 9                    # out of range: the game's own
        self.assertEqual(lf.score_limit(64), 2)

    def test_a_rooms_own_choice_first(self):
        self.settings.update(pistol_scp_rounds=3, room_objective_goal=True)
        self.assertEqual(lf.room_goal(64, 5), 5)


class P:
    def __init__(self, lid, aid, ent):
        self.launch_id, self.account_id, self.entity = lid, aid, ent


class SniperMelee(Settings):
    ME, BOT = 0x4F1, 0x2011

    def setUp(self):
        super().setUp()
        saved_players, saved_bots = dict(bots._PLAYERS), bots._STATE.get("bots")
        self.addCleanup(lambda: (bots._PLAYERS.clear(), bots._PLAYERS.update(saved_players)))
        self.addCleanup(bots._STATE.__setitem__, "bots", saved_bots)
        for k in ("finished", "kill_hook"):
            self.addCleanup(bots._STATE.__setitem__, k, bots._STATE.get(k))
        bots._STATE["finished"] = False
        bots._STATE["kill_hook"] = None
        bots._PLAYERS.clear()
        # facing +z (yaw 0: forward is (-sin, cos))
        bots._PLAYERS[self.ME] = {"team": 1, "dead": False, "hp": 100.0, "pos": [0, 0, 0], "yaw": 0}
        bots._STATE["bots"] = {}

    def bot_at(self, x, z, team=0):
        bots._STATE["bots"] = {self.BOT: {"hp": 100.0, "team": team, "pos": [x, 0, z], "block": None,
                                                   "id": struct.pack("<I", 0x7711)}}

    def test_reach_and_facing(self):
        self.bot_at(0, 150)
        self.assertEqual(lf.sniper_melee_target(self.ME, 1, False)[0], self.BOT)     # in front, in reach
        self.bot_at(0, -150)
        self.assertIsNone(lf.sniper_melee_target(self.ME, 1, False))                # behind
        self.bot_at(0, 400)
        self.assertIsNone(lf.sniper_melee_target(self.ME, 1, False))                # too far
        self.bot_at(0, 150, team=1)
        self.assertIsNone(lf.sniper_melee_target(self.ME, 1, False))                # a teammate
        self.assertEqual(lf.sniper_melee_target(self.ME, 1, True)[0], self.BOT)     # Sniper Solo: everyone

    def test_the_hit_is_a_claw_knifes(self):
        m = lf.sniper_melee_msg(self.BOT, self.ME, [0, 0, 0], True, 197)
        hit = bots.melee_as_hit(m)
        self.assertEqual(struct.unpack_from("<IIH", hit, 1), (self.BOT, self.ME, 197))

    def test_a_heavy_swing_lands_on_the_bot(self):
        self.settings["sniper_melee_hits"] = True
        self.bot_at(0, 150)
        me = P(9401, 41, self.ME)
        with mock.patch.object(lf, "pvp_hit", lambda s, h, **_k: False), \
                mock.patch.object(lf, "_broadcast", lambda msgs: None), \
                mock.patch.object(lf, "_log_event", lambda *a, **k: None):
            self.assertTrue(lf._sniper_melee_hit(None, me, 61, 3, time.monotonic() - 0.3))
        self.assertLess(bots._STATE["bots"][self.BOT]["hp"], 100.0)

    def test_the_games_own_hit_stands(self):
        self.bot_at(0, 150)
        me = P(9402, 42, self.ME)
        at = time.monotonic()
        lf._sniper_melee_seen[9402] = at + 0.1
        self.addCleanup(lf._sniper_melee_seen.pop, 9402, None)
        self.assertFalse(lf._sniper_melee_hit(None, me, 61, 3, at))
        self.assertEqual(bots._STATE["bots"][self.BOT]["hp"], 100.0)

    def test_only_sniper_modes_and_only_with_the_setting(self):
        me = P(9403, 43, self.ME)
        swing = b"\xf3" + struct.pack("<IBB", self.ME, bots.SUB_MELEE, 3)
        started = []
        with mock.patch.object(lf, "_player_of", lambda s: me), \
                mock.patch.object(lf.threading, "Timer", lambda *a, **k: started.append(a) or mock.Mock()), \
                mock.patch.dict(lf._match_mode, {9403: 61}):
            lf._sniper_melee_swing(None, swing)
            self.assertEqual(started, [])                              # setting off
            self.settings["sniper_melee_hits"] = True
            lf._sniper_melee_swing(None, swing)
            self.assertEqual(len(started), 1)
            self.assertAlmostEqual(started[0][0], bots.KNIFE_HIT_AFTER[3])
            lf._match_mode[9403] = 1                                   # Team Deathmatch: the game's own 91
            lf._sniper_melee_swing(None, swing)
            self.assertEqual(len(started), 1)


if __name__ == "__main__":
    unittest.main()
