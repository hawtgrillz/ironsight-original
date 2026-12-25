# SPDX-License-Identifier: AGPL-3.0-only
"""The original Demolition (dem.py): three sites at once from the 2019
script, on the Secure Point state (!mode demolition2019 where
"demolition_mode" is on, with the launcher that lists mode 72); these check
the script's rules."""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402
from sightline_dev import dem  # noqa: E402

scp = login_flow.scp
bots = login_flow.bots
MAP = next(int(m) for m in sorted(scp.SCP_MAPS) if scp.has_map(m))


def names(msgs):
    return [m[2:2 + m[1]].decode() for m in msgs if m[0] == 0x98]


class Base(unittest.TestCase):
    def setUp(self):
        self._lock = login_flow._scp_lock         # keep the background scp_pump out
        self._lock.acquire()
        self.addCleanup(self._lock.release)
        bots._PLAYERS.clear()
        bots._PIDS.clear()
        bots._STATE["bots"] = {}
        bots._STATE["live_at"] = 0.0
        self.t = 9000.0
        self.first = scp.start_match(MAP, now=self.t, win=20, mode=dem.MODE)

    def tearDown(self):
        scp.reset()
        bots._STATE["objective"] = None
        bots._STATE["objectives"] = {}
        bots._STATE["paused"] = False
        bots._STATE["finished"] = False
        bots._PLAYERS.clear()
        bots._PIDS.clear()

    def run_until(self, seconds, step=0.25):
        out = []
        end = self.t + seconds
        while self.t < end - 1e-9:
            self.t += step
            out += scp.tick([], lambda e, p: [], lambda m: None, now=self.t)
        return out

    def put(self, ent, team, site, pid):
        c = scp.zone_centre(site)
        bots._PLAYERS[ent] = {"team": team, "dead": False, "pos": [c[0], c[1] - 75, c[2]]}
        bots._PIDS[ent] = pid


class Flow(Base):
    def test_start_and_the_sites_10s_in(self):
        self.assertTrue(dem.active())
        self.assertEqual([m[0] for m in self.first], [0xC4] * 4)
        self.assertEqual(names(self.run_until(9.5)), [])
        out = self.run_until(1.0)
        self.assertEqual(names(out), ["ck_complete_gen_trigger", "init_start_scp_trg",
                                      "init_dom_a", "init_dom_b", "init_dom_c"])
        for s in dem.SITES:
            self.assertTrue(scp.S["zones"][s]["enabled"])
        # a 98 on start_scp carries no entity list (38 bytes)
        t = next(m for m in out if m[0] == 0x98 and b"init_start_scp_trg" in m)
        self.assertEqual(len(t), 2 + t[1] + 4 + 38)

    def test_one_player_takes_a_site_in_20s_and_it_scores(self):
        self.run_until(10.5)
        self.put(0x4B1, dem.NAF, "a", 7)
        out = self.run_until(0.5)
        self.assertIn("start_dom_a", names(out))
        out = self.run_until(20.5)
        self.assertIn("check_complete_dom_a", names(out))
        self.assertEqual(scp.S["zones"]["a"]["team_id"], dem.NAF)
        self.assertEqual(scp.S["zones"]["a"]["score"], 0)
        before = scp.S["score"][dem.NAF]
        out = self.run_until(3.0)
        self.assertIn("do_dom_a", names(out))
        self.assertEqual(scp.S["score"][dem.NAF] - before, 3 * 3)
        self.assertTrue(any(m[0] == 0x3E for m in out))

    def test_contested_site_doesnt_move_and_recovers(self):
        self.run_until(10.5)
        self.put(0x4B1, dem.NAF, "b", 7)
        self.run_until(5.0)
        score = scp.S["zones"]["b"]["score"]
        self.assertGreater(score, 0)
        self.put(0x2001, dem.EDEN, "b", 8)          # both sides: nobody takes it
        self.run_until(2.0)
        self.assertEqual(scp.S["zones"]["b"]["score"], score)
        bots._PLAYERS.clear()                        # empty: cancelled, then back to 0
        out = self.run_until(3.0)
        self.assertIn("cancel_dom_b", names(out))
        self.assertIn("check_recovery_score_dom_b", names(out))
        self.assertEqual(scp.S["zones"]["b"]["score"], 0)


class Finish(Base):
    def test_final_stage_and_the_win(self):
        self.run_until(10.5)
        for i, s in enumerate(dem.SITES):
            scp.S["zones"][s].update(team_id=dem.NAF, score=0, state=0)
        scp.S["score"][dem.NAF] = scp.S["goal"] - 3
        out = self.run_until(1.25)
        self.assertEqual(scp.S["score"][dem.NAF], scp.S["goal"] - 1)        # capped at the goal - 1
        out += self.run_until(0.5)
        self.assertIn("ck_complete_half_goal_trg_naf", names(out))
        self.assertEqual(scp.S["stage"][dem.NAF], dem.SECOND)
        out = self.run_until(6.0)
        self.assertIn("ck_finish_game_trg_naf", names(out))
        self.assertEqual(scp.S["score"][dem.NAF], scp.S["goal"])
        self.assertEqual(scp.S["winner"], dem.NAF)
        out = self.run_until(6.0)
        self.assertIn(b"\x3b\x0e", out)
        self.assertEqual(scp.final_scores()[0], scp.S["goal"])


    def test_both_in_the_final_stage_respawns_wait_20s(self):
        saved = (bots.RESPAWN_DELAY_SECONDS, bots.PLAYER_RESPAWN_SECONDS, bots.BOT_RESPAWN_SECONDS)
        self.addCleanup(lambda: (setattr(bots, "RESPAWN_DELAY_SECONDS", saved[0]),
                                 setattr(bots, "PLAYER_RESPAWN_SECONDS", saved[1]),
                                 setattr(bots, "BOT_RESPAWN_SECONDS", saved[2])))
        bots.RESPAWN_DELAY_SECONDS = bots.PLAYER_RESPAWN_SECONDS = bots.BOT_RESPAWN_SECONDS = 10.0
        self.run_until(10.5)
        scp.S["score"][dem.NAF] = scp.S["goal"] - 1
        out = self.run_until(0.5)
        self.assertEqual(bots.PLAYER_RESPAWN_SECONDS, 10.0)              # one team only: no wait
        scp.S["score"][dem.EDEN] = scp.S["goal"] - 1
        out = self.run_until(0.5)
        self.assertIn("ck_complete_all_half_goal_trg", names(out))
        self.assertEqual((bots.RESPAWN_DELAY_SECONDS, bots.PLAYER_RESPAWN_SECONDS, bots.BOT_RESPAWN_SECONDS),
                         (20.0, 20.0, 20.0))
        bots.PLAYER_RESPAWN_SECONDS = 10.0                                # a player joins: the rules again
        self.run_until(0.5)
        self.assertEqual(bots.PLAYER_RESPAWN_SECONDS, 20.0)

if __name__ == "__main__":
    unittest.main()


class Clock(Base):
    def test_the_hud_clock_is_the_match_pair(self):
        """d0 as Team Deathmatch's: u32 match ms (60 min), i32 elapsed, then
        no respawn waits (Dec 12: the round pair left the HUD at 0:00)."""
        msg = scp.mode_info(now=self.t + 30)
        self.assertEqual(msg[:2], b"\xd0" + bytes([dem.MODE]))
        limit, el = struct.unpack_from("<Ii", msg, 2)
        self.assertEqual((limit, el), (dem.LIMIT_MS, 30000))
        self.assertEqual(msg[10:], bytes(28))
        self.assertEqual(len(msg), len(login_flow.bot_mode_info(1, 0)))

    def test_secure_point_keeps_its_round_pair(self):
        scp.reset()
        scp.start_match(MAP, now=self.t, win=3, mode=14)
        msg = scp.mode_info(now=self.t)
        self.assertEqual(struct.unpack_from("<IiIi", msg, 2), (0, 0, scp.ROUND_MS, 0))


class Goals(Base):
    def test_each_team_goes_for_a_site_it_doesnt_hold(self):
        """(Dec 12) once blue held all three, every bot ran to A: red never took one back."""
        for s in dem.SITES:
            dem.S["zones"][s]["team_id"] = dem.NAF
        dem._objective()
        goals = bots._STATE["objectives"]
        self.assertIn(goals[dem.EDEN]["pos"], [scp.zone_centre(s) for s in dem.SITES])
        dem.S["zones"][dem.SITES[1]]["team_id"] = dem.NONE
        dem._objective()
        self.assertEqual(bots._STATE["objectives"][dem.EDEN]["pos"], scp.zone_centre(dem.SITES[1]))
        self.assertEqual(bots._STATE["objectives"][dem.NAF]["pos"], scp.zone_centre(dem.SITES[1]))

    def test_red_attacks_a_blue_site_not_its_own(self):
        z = dem.S["zones"]
        z[dem.SITES[0]]["team_id"], z[dem.SITES[1]]["team_id"], z[dem.SITES[2]]["team_id"] = dem.EDEN, dem.NAF, dem.NAF
        dem._objective()
        self.assertEqual(bots._STATE["objectives"][dem.EDEN]["pos"], scp.zone_centre(dem.SITES[2]))
        self.assertEqual(bots._STATE["objectives"][dem.NAF]["pos"], scp.zone_centre(dem.SITES[0]))

    def test_the_end_clears_them(self):
        dem._objective()
        dem._finish(dem.NAF, self.t, scp.REASON_NONE)
        self.assertEqual(bots._STATE["objectives"], {})

