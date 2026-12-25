# SPDX-License-Identifier: AGPL-3.0-only
"""Front Line (frn.py): gamemode_frn.lua / .trg on Downtown, on the Secure Point state."""

from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from sightline_dev import login_flow  # noqa: E402

scp = login_flow.scp
frn = login_flow.frn
bots = login_flow.bots

DOWNTOWN = 1021


def names(msgs):
    return [m[2:2 + m[1]].decode() for m in msgs if m[0] == 0x98]


def obj(msg):
    """(key hex, team, owner, state, score, user_data, enabled, entities) of a c4 or a 98."""
    if msg[0] == 0x98:
        body = msg[2 + msg[1] + 4:]
    else:
        body = msg[1:]
    key = body[:8].hex()
    team = body[8]
    owner, _z, state, _f, score, user = struct.unpack_from("<IIIIiI", body, 9)
    enabled = body[33]
    n = struct.unpack_from("<I", body, 34)[0]
    ents = {body[38 + 9 * i:46 + 9 * i].hex(): body[46 + 9 * i] for i in range(n)}
    return key, team, owner, state, score, user, enabled, ents


class Base(unittest.TestCase):
    def setUp(self):
        self._lock = login_flow._scp_lock         # keep the background scp_pump out
        self._lock.acquire()
        self.addCleanup(self._lock.release)
        bots._PLAYERS.clear()
        bots._PIDS.clear()
        bots._STATE["bots"] = {}
        bots._STATE["live_at"] = 0.0
        self._pool = bots._STATE.get("spawn_pool")
        self.t = 5000.0
        self.first = scp.start_match(DOWNTOWN, now=self.t, win=1, mode=frn.MODE)

    def tearDown(self):
        scp.reset()
        bots._STATE["objective"] = None
        bots._STATE["paused"] = False
        bots._STATE["finished"] = False
        bots._STATE["spawn_pool"] = self._pool
        bots._PLAYERS.clear()
        bots._PIDS.clear()

    def run_until(self, seconds, step=0.25):
        out = []
        end = self.t + seconds
        while self.t < end - 1e-9:
            self.t += step
            out += scp.tick([], lambda e, p: [], lambda m: None, now=self.t)
        return out

    def put(self, ent, team, site, pid, dx=0.0):
        c = frn.zone_centre(site)
        bots._PLAYERS[ent] = {"team": team, "dead": False, "pos": [c[0] + dx, c[1] - 75, c[2]]}
        bots._PIDS[ent] = pid

    def leave(self, ent):
        bots._PLAYERS[ent]["pos"] = [0.0, 0.0, 0.0]


class Start(Base):
    def test_opening_messages(self):
        out = self.first
        self.assertEqual([m[0] for m in out], [0xC4, 0xC4, 0xC4, 0x98])
        a, b, st = obj(out[0]), obj(out[1]), obj(out[2])
        self.assertEqual(a[0], "000000004032ce50")
        self.assertEqual(b[0], "000000404032ce50")
        self.assertEqual((a[6], b[6]), (0, 0))                       # both points off
        self.assertEqual(set(a[7].values()), {0})                    # dom_eff_a.. off
        self.assertEqual(len(a[7]), 4)
        self.assertEqual(st[0], "c02348e414019394")                  # start_scp, as Secure Point's
        self.assertEqual(st[1:7], (1, 0, 0, frn.ROUND_MS, frn.STAGE_MS, 1))
        self.assertEqual(st[7], {"00406243443e8294": 1, "40406243443e8294": 0,
                                 "000090136144c084": 0, "001090136144c084": 0})
        self.assertEqual(names(out), ["init_start_scp_trg"])
        self.assertEqual(obj(out[3])[4], frn.ROUND_MS)
        # the 98 carries no entity list
        self.assertEqual(len(out[3]), 2 + out[3][1] + 4 + 38)
        self.assertTrue(frn.active())
        self.assertEqual(scp.mode_info()[1], 3)
        self.assertEqual(struct.unpack_from("<I", scp.mode_info(), 10)[0], frn.ROUND_MS)

    def test_point_a_opens_20s_in(self):
        self.assertEqual(self.run_until(19.75), [])
        out = self.run_until(0.5)
        self.assertEqual(names(out), ["ck_complete_gen_trigger", "init_dom_a"])
        st = [obj(m) for m in out if m[0] == 0xC4 and m[1:9] == frn.START_SCP_KEY][0]
        self.assertEqual(st[7]["000090136144c084"], 1)               # target_a
        self.assertEqual(st[7]["00406243443e8294"], 0)               # scp_rdy_a off
        a = [obj(m) for m in out if m[0] == 0xC4 and m[1:9] == frn.KEYS["a"]][0]
        self.assertEqual(a[6], 1)
        self.assertEqual(bots._STATE["objective"], frn.zone_centre("a"))


class Capture(Base):
    def setUp(self):
        super().setUp()
        self.run_until(20.25)
        self.assertEqual(scp.S["site"], "a")

    def test_attacker_fills_it_defender_stops_it(self):
        self.put(0x401, 0, "a", 77)
        out = self.run_until(0.5)
        self.assertEqual(names(out)[:2], ["start_dom_a", "check_dom_a"])
        self.assertEqual(obj([m for m in out if m[0] == 0x98][0])[2], 77)      # user_index
        self.run_until(4.5)
        z = scp.S["zones"]["a"]
        self.assertAlmostEqual(z["score"], 5000, delta=300)                    # 1 x 1000 a second
        self.put(0x402, 1, "a", 78, dx=50)                                    # a defender in
        before = z["score"]
        out = self.run_until(3.0)
        self.assertEqual(z["score"], before)
        self.assertNotIn("check_dom_a", names(out))
        self.assertNotIn("check_recovery_score_dom_a", names(out))             # still being taken

    def test_three_attackers_double_speed(self):
        for i in range(3):
            self.put(0x401 + i, 0, "a", 70 + i, dx=40 * i)
        self.run_until(5.0)
        self.assertAlmostEqual(scp.S["zones"]["a"]["score"], 10000, delta=600)

    def test_leaving_cancels_then_recovers(self):
        self.put(0x401, 0, "a", 77)
        self.run_until(4.0)
        self.leave(0x401)
        out = self.run_until(0.5)
        self.assertIn("cancel_dom_a", names(out))
        score = scp.S["zones"]["a"]["score"]
        out = self.run_until(0.5)
        self.assertNotIn("check_recovery_score_dom_a", names(out))             # 1.5 s after the last fill
        out = self.run_until(2.0)
        self.assertIn("check_recovery_score_dom_a", names(out))
        self.assertLess(scp.S["zones"]["a"]["score"], score)
        self.assertEqual((score - scp.S["zones"]["a"]["score"]) % frn.RECOVERY_PER_TICK, 0)

    def test_drone_points_while_filling(self):
        got = []
        with mock.patch.object(frn, "_points", lambda ent, pts: got.append((ent, pts)) or []):
            self.put(0x401, 0, "a", 77)
            self.run_until(3.0)
        self.assertEqual(got, [(0x401, 10)] * 3)                               # +10 a second

    def test_whole_match_attack_wins(self):
        for i in range(3):
            self.put(0x401 + i, 0, "a", 70 + i, dx=40 * i)
        out = self.run_until(21.0)
        n = names(out)
        self.assertIn("check_complete_dom_a", n)
        self.assertEqual(n[-1], "start_regen_dom_trg")
        self.assertEqual(scp.S["zones"]["a"]["team_id"], 0)
        st = obj([m for m in out if m[0] == 0x98][-1])
        play = st[4]
        self.assertEqual(st[5], frn.STAGE_MS * 2)                              # the limit + 300 s
        self.assertGreater(play, 20000)
        self.assertEqual(frn.team_spawns()["team_b"], frn._bsn(DOWNTOWN)["base"]["0"])
        out = self.run_until(20.5)
        self.assertEqual(names(out), ["ck_complete_regen_trg", "init_dom_b"])
        self.assertEqual(obj([m for m in out if m[0] == 0x98][0])[2], 1)       # stage 2
        self.assertEqual(frn.team_spawns()["team_b"], frn._bsn(DOWNTOWN)["base_extra"]["0"])
        self.assertEqual(bots._STATE["spawn_pool"]["team_b"], frn._bsn(DOWNTOWN)["base_extra"]["0"])
        for i in range(3):
            self.put(0x401 + i, 0, "b", 70 + i, dx=40 * i)
        out = self.run_until(21.0)
        self.assertIn("check_complete_dom_b", names(out))
        self.assertEqual(scp.S["score"], {0: 1, 1: 0})
        # the round result (c6), END_SECONDS, then the victory screen and 3b 10 (Dec 17: the default again after the
        # missing highlight; an earlier change's end is "frn_score_end", test_snd_official_end.FrontLine)
        self.assertEqual(scp.S["phase"], "ended")
        tail = [m for m in out if m[0] in (0x3B, 0xC6, 0x3E)]
        self.assertEqual([m[:2] for m in tail[-3:]], [b"\x3e\x01", b"\x3b\x0c", b"\xc6\x00"])
        self.assertEqual(tail[-1][11], 0)
        out = self.run_until(6.0)
        self.assertEqual(out, [b"\x3b\x0e", b"\x3b\x10"])
        self.assertEqual(scp.finish_game_msg(0)[1:9], struct.pack("<II", 1, 0))
        self.assertEqual(scp.finish_game_msg(1)[-1], 1)                        # EDEN lost


class LateJoin(Base):
    def test_join_states_follow_the_stage(self):
        self.assertEqual(names(scp.join_state(triggers=True)), [])                          # nothing open yet
        self.run_until(20.25)
        self.assertEqual(names(scp.join_state(triggers=True)), ["ck_complete_gen_trigger"])
        for i in range(3):
            self.put(0x401 + i, 0, "a", 70 + i, dx=40 * i)
        self.run_until(21.0)
        self.assertEqual(names(scp.join_state(triggers=True)), ["ck_complete_gen_trigger", "start_regen_dom_trg"])
        self.run_until(20.5)
        self.assertEqual(names(scp.join_state(triggers=True)),
                         ["ck_complete_gen_trigger", "start_regen_dom_trg", "ck_complete_regen_trg"])
        self.assertEqual(sum(1 for m in scp.join_state(triggers=True) if m[0] == 0xC4), 3)
        self.assertEqual(names(scp.join_state()), [])                           # the round start's: states only


class Timeout(Base):
    def test_defence_wins_when_time_runs_out(self):
        out = self.run_until(299.5, step=0.5)
        self.assertEqual(scp.S["phase"], "live")
        out = self.run_until(1.0, step=0.5)
        self.assertIn("ck_timeout_game_trg", names(out))
        self.assertEqual(scp.S["score"], {0: 0, 1: 1})

    def test_extra_time_while_something_is_on_the_point(self):
        self.run_until(290.0, step=0.5)
        self.put(0x401, 0, "a", 77)
        self.run_until(10.0, step=0.5)                                         # past the limit
        self.leave(0x401)
        out = self.run_until(5.0, step=0.5)
        self.assertEqual(scp.S["phase"], "live")                               # extra time
        self.assertNotIn("ck_timeout_game_trg", names(out))
        out = self.run_until(30.0, step=0.5)                                   # the score goes back to 0
        self.assertIn("ck_timeout_game_trg", names(out))
        self.assertEqual(scp.S["winner"], 1)


class Wiring(unittest.TestCase):
    def setUp(self):
        self._ms = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", self._ms)

    def test_off_by_default_plays_team_deathmatch(self):
        login_flow.match_settings = lambda: {}
        self.assertEqual(login_flow.custom_room_mode({"c": 3}), 1)
        self.assertEqual(login_flow.pick_quick_mode([3]), 1)

    def test_on(self):
        login_flow.match_settings = lambda: {"front_line": True}
        self.assertEqual(login_flow.custom_room_mode({"c": 3}), 3)
        self.assertEqual(login_flow.pick_quick_mode([3]), 3)

    def test_downtown_only(self):
        self.assertTrue(login_flow.map_fits_mode(3, DOWNTOWN))
        self.assertFalse(login_flow.map_fits_mode(3, 1020))
        self.assertTrue(frn.has_map(DOWNTOWN))

    def test_spawns(self):
        sp = login_flow._map_spawns(DOWNTOWN, 3)
        b = frn._bsn(DOWNTOWN)
        self.assertEqual(sp["team_a"], b["base"]["1"])                         # EDEN defends
        self.assertEqual(sp["team_b"], b["base"]["0"])                         # NAF's start
        self.assertNotIn("all", sp)

    def test_spawn_facing(self):
        # Downtown has no recordings: its spawn points' own yaw (downtown.bsn)
        self.assertEqual(login_flow.spawn_yaw(DOWNTOWN, [-4800, -250, 7725]), 180.0)      # NAF start
        self.assertEqual(login_flow.spawn_yaw(DOWNTOWN, [10295, 17, -4269]), 90.0)        # EDEN


REPLAY = Path(_REPLAY_17)


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class FrnMatch(unittest.TestCase):
    """The whole opening and round start of a Front Line match on Downtown."""

    def setUp(self):
        from ironsight_retail.protocol import Frame
        from sightline_dev import matchstate
        self._lock = login_flow._scp_lock
        self._lock.acquire()
        self.addCleanup(self._lock.release)
        # (frn_on, not match_settings: set_map writes the settings to disk)
        on = mock.patch.object(login_flow, "frn_on", lambda: True)
        on.start()
        self.addCleanup(on.stop)
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        bots._PLAYERS.clear()

        class S:
            def __init__(self, lid, acc):
                self.launch_id, self.account_id, self.pushed = lid, acc, []
                self.push = self.pushed.append
        self.s = S(b"R" * 16, 6)
        login_flow._match_mode[self.s.launch_id] = 3
        self._quick, self._map = login_flow._last_quick_mode, login_flow.current_map()
        login_flow._last_quick_mode = 3
        login_flow.set_map(DOWNTOWN)
        h = login_flow.make_login_handler(None)
        list(h(self.s, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        self.p = matchstate.MATCH.by_launch(self.s.launch_id)

    def tearDown(self):
        from sightline_dev import matchstate
        scp.reset()
        login_flow._round_started.discard(self.s.launch_id)
        login_flow._match_mode.pop(self.s.launch_id, None)
        login_flow._round_clock.pop(self.s.launch_id, None)
        matchstate.MATCH.players.clear()
        bots._PLAYERS.clear()
        bots._STATE["objective"] = None
        login_flow._last_quick_mode = self._quick
        login_flow.set_map(self._map)            # the map the other tests expect

    def test_round_start(self):
        rs = login_flow.round_start(self.s)
        self.assertTrue(frn.active(), (login_flow.match_mode(self.s), login_flow.current_map()))
        self.assertIn(b"\x3b\x0a", rs)
        d0 = [m for m in rs if m[:1] == b"\xd0"]
        self.assertTrue(d0 and d0[0][1] == 3)
        self.assertIn("init_start_scp_trg", names(rs))
        self.assertEqual(sum(1 for m in rs if m[:1] == b"\xc4"), 3)
        self.assertEqual(bots._STATE["objective"], frn.zone_centre("a"))


if __name__ == "__main__":
    unittest.main()
