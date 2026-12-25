# SPDX-License-Identifier: AGPL-3.0-only
"""Secure Point: zone messages byte for byte against the replays, capture and rounds."""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402
try:  # the round thread off: it pumps (and resets) the match state these tests set up by hand
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

scp = login_flow.scp
bots = login_flow.bots

# 09.rep (Mart)
C4_ON = bytes.fromhex("c400000000403e8254060000000000000000000000000000000000000000000000000100000000")
GEN = bytes.fromhex("981467656e5f646f6d696e6174696f6e5f706f696e7400000000")
START_A = bytes.fromhex("980b73746172745f646f6d5f61f48d0b0000000000403e825406f48d0b000000000001000000"
                        "0100000000000000000000000100000000")
CHECK_A = bytes.fromhex("980b636865636b5f646f6d5f610000000000000000403e825406f48d0b000000000001000000"
                        "0100000003020000000000000100000000")
CANCEL_A = bytes.fromhex("980c63616e63656c5f646f6d5f61f48d0b0000000000403e8254060000000000000000000000"
                         "000000000015060000000000000100000000")
COMPLETE_C = bytes.fromhex("9814636865636b5f636f6d706c6574655f646f6d5f630000000000000080403e825401cbb3"
                           "26000000000002000000020000008c77feff010000000100000000")


class Messages(unittest.TestCase):
    def setUp(self):
        scp.S.clear()
        scp.S.update(phase="live", map=1006, site="a")

    def tearDown(self):
        scp.reset()      # a live match left behind would run in the background thread

    def test_bytes(self):
        z = {"enabled": True}
        self.assertEqual(b"\xc4" + scp.obj_state("a", z), C4_ON)
        self.assertEqual(scp.trigger("gen_domination_point", 0, b""), GEN)
        z.update(state=1, flag=1, owner=0x0B8DF4, user_data=0)
        scp.S["zone"] = z
        self.assertEqual(scp._t("start_dom", 0x0B8DF4), START_A)
        z["score"] = 515
        self.assertEqual(scp._t("check_dom", 0), CHECK_A)
        z.update(state=0, flag=0, owner=0, user_data=0, score=1557)
        self.assertEqual(scp._t("cancel_dom", 0x0B8DF4), CANCEL_A)
        scp.S["site"] = "c"
        z.update(team_id=1, owner=0x26B3CB, state=2, flag=2, score=-100468, user_data=1)
        self.assertEqual(scp._t("check_complete_dom", 0), COMPLETE_C)

    def test_sides(self):
        # official c5 before rounds 2-5: 00 00, 01 01, 01 00, 00 01
        self.assertEqual([scp.side(r) for r in range(1, 6)], [0, 0, 1, 1, 0])

    def test_markers(self):
        # official 85.rep: zone a's eff entity lit when it starts
        m = scp.markers(scp.EFF["a"])
        self.assertEqual(len(m), 219)
        self.assertEqual(m[:39], bytes.fromhex("c4c02348e414019394" "06" + "00" * 24 + "01" "14000000"))
        lit = [i for i in range(20) if m[47 + 9 * i]]
        self.assertEqual(lit, [0])
        self.assertEqual(m[39:48], bytes.fromhex("00401605413e8294" "01"))
        self.assertEqual([i for i in range(20) if scp.markers(scp.RDY["c"])[47 + 9 * i]], [5])
        self.assertEqual([i for i in range(20) if scp.markers(None)[47 + 9 * i]], [])

    def test_zone_data(self):
        for m in (1001, 1006, 1028, 1020):
            self.assertTrue(scp.has_map(m), m)
        z = scp.SCP_MAPS["1028"]["zones"]["b"]
        # a position the replays recorded inside Gas Station's zone b
        self.assertTrue(scp._inside("b", [-900, 1, -1190]) if scp.S.update(map=1028) is None else False)
        self.assertFalse(scp._inside("b", [z["pos"][0] + 500, 1, z["pos"][2]]))

    def test_a_turned_zone_turns_the_bsn_way(self):
        # Nov 13, a player (Airport, the point in the plane): zone b turned 22
        # degrees; the .bsn's world = pos + rotate(-yaw)(local)
        import math
        scp.S.update(map=1017)
        z = scp.SCP_MAPS["1017"]["zones"]["b"]
        self.assertEqual(z["yaw"], 22.0)

        def corner(yaw):
            a = math.radians(yaw)
            lx = lz = 370.0                                   # near a corner, inside
            return [z["pos"][0] + lx * math.cos(a) + lz * math.sin(a), z["pos"][1] - 75,
                    z["pos"][2] - lx * math.sin(a) + lz * math.cos(a)]
        self.assertTrue(scp._inside("b", corner(-22.0)))
        self.assertFalse(scp._inside("b", corner(22.0)))


class Capture(unittest.TestCase):
    def setUp(self):
        # the server's background round thread (scp_pump) resets an SCP match
        # with no players; hold its lock so it can't run mid-test
        from sightline_dev import login_flow
        self._lock = login_flow._scp_lock
        self._lock.acquire()
        self.addCleanup(self._lock.release)
        bots._PLAYERS.clear()
        bots._PIDS.clear()
        bots._STATE["bots"] = {}
        bots._STATE["live_at"] = 0.0
        self.t = 1000.0
        scp.start_match(1006, now=self.t)
        self.centre = scp.zone_centre("a")

    def tearDown(self):
        scp.reset()
        bots._STATE["objective"] = None

    def run_until(self, seconds, step=0.5):
        out = []
        end = self.t + seconds
        while self.t < end:
            self.t += step
            out += scp.tick([], lambda e, p: [], lambda m: None, now=self.t)
        return out

    def names(self, msgs):
        return [m[2:2 + m[1]].decode() for m in msgs if m[0] == 0x98]

    def test_zone_appears_after_20s(self):
        self.assertEqual(self.run_until(19.0), [])
        out = self.run_until(1.5)
        self.assertIn("gen_domination_point", self.names(out))
        self.assertEqual(bots._STATE["objective"], scp.zone_centre())

    def test_capture_and_round(self):
        self.run_until(20.5)
        site = scp.S["site"]
        c = scp.zone_centre(site)
        bots._PLAYERS[0x401] = {"team": 1, "dead": False, "pos": [c[0], c[1] - 100, c[2]]}
        bots._PIDS[0x401] = 77
        out = self.run_until(1.0)
        self.assertEqual(self.names(out)[0], f"start_dom_{site}")
        self.assertLess(scp.S["zone"]["score"], 0)           # EDEN pushes it negative
        out = self.run_until(101.0)
        names = self.names(out)
        self.assertIn(f"check_complete_dom_{site}", names)
        self.assertIn(b"\x3b\x0c", out)
        self.assertEqual(scp.S["score"], {0: 0, 1: 1})
        te = next(m for m in out if m[0] == 0x3E)
        self.assertEqual(len(te), 25)
        self.assertEqual(struct.unpack_from("<II", te, 5), (0, 1))
        # the game adds the round itself on check_complete: the absolute
        # score comes after it, then the round end and its result
        i_cc = next(i for i, m in enumerate(out) if m[0] == 0x98 and b"check_complete" in m[:30])
        self.assertLess(i_cc, out.index(te))
        fr = out[out.index(b"\x3b\x0c") + 1]
        self.assertEqual(fr, b"\xc6" + struct.pack("<BII", 1, 0, 1) + bytes([0, 0, 0, 2]))
        nxt = scp.S["next_site"]
        out = self.run_until(7.0)
        self.assertIn(b"\x3b\x0b", out)
        self.assertIn(b"\xc5\x00\x00", out)               # round 2: same sides
        self.assertIn(b"\x3b\x0a", out)
        self.assertEqual(scp.S["round"], 2)
        self.assertIsNone(scp.S["site"])
        # the next zone is picked now and its marker lit, after the map reset
        self.assertEqual(scp.S["next_site"], nxt) if nxt else None
        self.assertNotEqual(scp.S["next_site"], site)
        marks = [m for m in out if m[:9] == b"\xc4" + scp.START_SCP_KEY]
        self.assertTrue(marks)
        last = marks[-1]
        self.assertEqual([i for i in range(20) if last[47 + 9 * i]], [scp.RDY[scp.S["next_site"]]])
        out = self.run_until(21.0)
        self.assertEqual(scp.S["site"] if scp.S["site"] else None, scp.S["site"])
        gen_marks = [m for m in out if m[:9] == b"\xc4" + scp.START_SCP_KEY]
        self.assertEqual([i for i in range(20) if gen_marks[-1][47 + 9 * i]], [scp.EFF[scp.S["site"]]])

    def test_capture_points(self):
        """Oct 26, a player: official +10 a second while capturing, +250 for
        taking the zone (RewardInfo cd 38/0x3d), on the score."""
        pops = []
        saved = bots._STATE.get("capture_reward_hook")
        bots._STATE["capture_reward_hook"] = lambda ent, msg: pops.append((ent, msg))
        self.addCleanup(bots._STATE.__setitem__, "capture_reward_hook", saved)
        bots._STATS.clear()
        self.run_until(20.5)
        c = scp.zone_centre(scp.S["site"])
        bots._PLAYERS[0x401] = {"team": 1, "dead": False, "pos": [c[0], c[1] - 100, c[2]]}
        bots._PIDS[0x401] = 77
        self.run_until(10.0)
        tens = [m for e, m in pops if struct.unpack_from("<IHHI", m, 1) == (38, 0x3D, 0, 10)]
        self.assertIn(len(tens), (9, 10))
        self.assertEqual(len(tens[0]), 37)
        self.run_until(95.0)
        self.assertTrue([m for e, m in pops if struct.unpack_from("<I", m, 9)[0] == 250])
        score = bots._STATS[("pid", 77)]["score"]
        self.assertGreaterEqual(score, 250 + 10 * 95)
        # ContributionPoint ad carries the objective points after the score
        # (official 00.rep: 10, 20, 30 with each tick); Oct 27, a player: "+0"
        ad = bots.contribution(0x401)[0]
        _pid, _u8, sc, objective = struct.unpack_from("<IBHI", ad, 1)
        self.assertEqual(sc, min(score, 0xFFFF))
        self.assertEqual(objective, bots._STATS[("pid", 77)]["objective"])
        self.assertGreaterEqual(objective, 250 + 10 * 95)
        # then the drone slots with the new points (official d2 + c9 right
        # after each tick; Oct 27, a player: the drone ticker still said +0)
        out = scp._capture_points(0x401, 10)
        self.assertEqual([m[:1] for m in out], [b"\xad", b"\xd2"])

    def test_leave_and_conflict(self):
        self.run_until(20.5)
        site = scp.S["site"]
        c = scp.zone_centre(site)
        bots._PLAYERS[0x401] = {"team": 1, "dead": False, "pos": [c[0], c[1], c[2]]}
        bots._PIDS[0x401] = 77
        self.run_until(2.0)
        bots._STATE["bots"][0x2001] = {"team": 0, "hp": 100, "pos": [c[0] + 50, c[1], c[2]], "id": 99}
        out = self.run_until(0.5)
        self.assertIn(f"conflict_dom_{site}", self.names(out))
        held = scp.S["zone"]["score"]
        self.run_until(2.0)
        self.assertEqual(scp.S["zone"]["score"], held)        # no progress while contested
        bots._PLAYERS[0x401]["pos"] = [c[0] + 3000, c[1], c[2]]
        out = self.names(self.run_until(0.5))
        self.assertIn(f"cancel_conflict_dom_{site}", out)
        self.assertIn(f"intercept_dom_{site}", out)
        self.assertEqual(scp.S["zone"]["user_data"], 0)
        bots._STATE["bots"][0x2001]["pos"] = [c[0] + 3000, c[1], c[2]]
        out = self.names(self.run_until(0.5))
        self.assertEqual(out[:2], [f"cancel_dom_{site}", f"leave_user_dom_{site}"])

    def test_timeout(self):
        self.run_until(20.5)
        scp.S["zone"]["score"] = 1234
        out = self.run_until(160.0)
        self.assertIn(b"\x3b\x0c", out)
        self.assertEqual(scp.S["score"][0], 1)
        # the new team score (3e, team 0 = 1) comes before the round end,
        # the round result (won on time) after it
        i3e = next(i for i, m in enumerate(out) if isinstance(m, bytes) and m[:1] == b"\x3e")
        self.assertLess(i3e, out.index(b"\x3b\x0c"))
        self.assertEqual(struct.unpack_from("<II", out[i3e], 5), (1, 0))
        fr = out[out.index(b"\x3b\x0c") + 1]
        self.assertEqual(fr[:11], b"\xc6" + struct.pack("<BII", 0, 1, 0) + bytes([4]))

    def test_a_team_out_of_respawns_loses_the_round(self):
        # a custom room's Respawn limit (login_flow.room_team_out): NAF all down for good -> EDEN's round
        self.run_until(20.5)
        had, old = "room_team_out" in bots._STATE, bots._STATE.get("room_team_out")

        def restore():
            if had:
                bots._STATE["room_team_out"] = old
            else:
                bots._STATE.pop("room_team_out", None)
        self.addCleanup(restore)
        bots._STATE["room_team_out"] = lambda: None
        self.assertNotIn(b"\x3b\x0c", self.run_until(2.0))
        bots._STATE["room_team_out"] = lambda: 0
        out = self.run_until(0.5)
        self.assertIn(b"\x3b\x0c", out)
        self.assertEqual(scp.S["score"].get(1), 1)
        fr = out[out.index(b"\x3b\x0c") + 1]
        self.assertEqual(fr[:2], b"\xc6\x01")

    def test_draw_on_time(self):
        self.run_until(20.5)
        scp.S["zone"]["score"] = 0
        out = self.run_until(160.0)
        fr = out[out.index(b"\x3b\x0c") + 1]
        self.assertEqual(fr[:11], b"\xc6" + struct.pack("<BII", 6, 0, 0) + bytes([4]))

    def test_match_end(self):
        scp.S["score"] = {0: 2, 1: 0}
        self.run_until(20.5)
        scp.S["zone"]["score"] = 5
        out = self.run_until(160.0 + 5.5 + 5.0)
        self.assertIn(b"\x3b\x0e", out)
        self.assertIn(b"\x3b\x10", out)
        # each player's own team first, then 0 won / 1 lost (team 0 won 3-0)
        self.assertEqual(scp.finish_game_msg(0), b"\x51" + struct.pack("<IIBIB", 3, 0, 0, 0, 0))
        self.assertEqual(scp.finish_game_msg(1), b"\x51" + struct.pack("<IIBIB", 0, 3, 1, 0, 1))


    def test_rounds_start_in_the_team_bases(self):
        """Oct 27, a player (Mart, Gas Station): a report. Official: each team at its own
        six points, ~100 m from the other."""
        import math

        class P:
            def __init__(self, entity):
                self.entity = entity
        bots._PLAYERS[0x401] = {"team": 1, "dead": False, "pos": [0, 0, 0]}
        bots._PLAYERS[0x402] = {"team": 0, "dead": False, "pos": [0, 0, 0]}
        for ent, team in ((0x2001, 0), (0x2002, 0), (0x2003, 1)):
            bots._STATE["bots"][ent] = {"team": team, "hp": 0, "pos": [5, 5, 5], "spawn": [5, 5, 5], "block": None}
        got = {}
        scp._next_round([P(0x401), P(0x402)], lambda e, pos: got.__setitem__(e, pos) or [], lambda m: None, self.t)
        base = {t: scp.start_points(t) for t in (0, 1)}
        self.assertEqual(len(base[0]), 6)
        self.assertIn(got[0x401], base[1])
        self.assertIn(got[0x402], base[0])
        self.assertIn(bots._STATE["bots"][0x2001]["spawn"], base[0])
        self.assertIn(bots._STATE["bots"][0x2003]["spawn"], base[1])
        self.assertNotEqual(bots._STATE["bots"][0x2001]["spawn"], got[0x402])   # no two on one point
        apart = math.dist(got[0x401][::2], got[0x402][::2]) / 100
        self.assertGreater(apart, 50)

    def test_match_won_on_time_shows_its_last_round(self):
        """Oct 27, a player: Secure Point won 3-0 on Mart, the board
        showed EDEN 2. The board's round score comes only from c6, and the
        last round (won on time) had none. (Dec 17: now behind
        "scp_official_match_end": false; the default is the official end.)"""
        from unittest import mock
        p = mock.patch.object(login_flow, "match_settings", return_value={"scp_official_match_end": False})
        p.start()
        self.addCleanup(p.stop)
        scp.S["score"] = {0: 0, 1: 2}
        self.run_until(20.5)
        scp.S["zone"]["score"] = -5                 # leaning to EDEN (1)
        out = self.run_until(160.0)
        i = out.index(b"\x3b\x0c")
        self.assertEqual(out[i + 1][:11], b"\xc6" + struct.pack("<BII", 1, 0, 3) + bytes([4]))
        # Oct 31, a player: the round result (the score tally) gets its
        # time before the victory screen, which then comes with 3b 10 and
        # FinishGame 0.4 s later, as after a capture
        self.assertNotIn(b"\x3b\x0e", out)
        ended, seen = scp.S["ended_at"], {}
        for _ in range(80):
            for m in self.run_until(0.1, step=0.1):
                seen.setdefault(m, self.t)
        self.assertAlmostEqual(seen[b"\x3b\x0e"] - ended, scp.ROUND_RESTART_SECONDS, delta=0.15)
        self.assertAlmostEqual(seen[b"\x3b\x10"] - seen[b"\x3b\x0e"], scp.FINAL_SCREEN_SECONDS, delta=0.15)

    def test_final_screen_setting(self):
        """Nov 2: "scp_final_seconds" lengthens the winning round's
        victory screen before 3b 10 + FinishGame (a trial); off, official."""
        from unittest import mock
        self.assertEqual(scp.final_screen_seconds(), scp.FINAL_SCREEN_SECONDS)
        for val, want in ((5, 5.0), ("2.5", 2.5), (99, 15.0), (-1, 0.0), ("x", scp.FINAL_SCREEN_SECONDS)):
            with mock.patch.object(login_flow, "match_settings", return_value={"scp_final_seconds": val}):
                self.assertEqual(scp.final_screen_seconds(), want, val)
        scp.S["score"] = {0: 0, 1: 2}
        with mock.patch.object(login_flow, "match_settings", return_value={"scp_final_seconds": 5}):
            scp._end_round(1, 100.0, scp.REASON_NONE)
            self.assertEqual(scp.S["finish_at"], 100.0 + scp.FINAL_CAPTURE_SECONDS + 5.0)
            scp.tick([], None, None, now=100.0 + scp.FINAL_CAPTURE_SECONDS)
            self.assertEqual(scp.S["finish_at"], 100.0 + scp.FINAL_CAPTURE_SECONDS + 5.0)

    def test_match_won_by_capture_ends_as_official(self):
        """A capture adds its round on the game's side (check_complete_dom):
        no round result; the victory screen half a second later, as official
        (86.rep: 515 ms). At once, the game skipped the capture's add_score
        and the tally showed one round short (Nov 3).
        (Dec 17, follow-up: by default the last round's score c6, with
        its board timer off, goes just before the 3b 0e; see
        test_scp_last_round_score.py.)"""
        scp.S["score"] = {0: 0, 1: 2}
        out = scp._end_round(1, 0.0, scp.REASON_NONE)
        self.assertEqual(out[1:], [])
        self.assertEqual(scp.tick([], None, None, now=0.2), [])
        end = scp.tick([], None, None, now=scp.FINAL_CAPTURE_SECONDS)
        self.assertEqual([m for m in end if m[:1] != b"\xc6"], [b"\x3b\x0c", b"\x3b\x0e"])
        self.assertEqual(end[1][:1] + end[1][11:12], b"\xc6\x01")
        self.assertEqual(scp.tick([], None, None, now=scp.FINAL_CAPTURE_SECONDS + 0.1), [])
        self.assertEqual(scp.tick([], None, None, now=scp.FINAL_CAPTURE_SECONDS + scp.FINAL_SCREEN_SECONDS),
                         [b"\x3b\x10"])

    def test_capture_win_without_the_round_end_step(self):
        """Dec 16, a player: "scp_capture_end_round": false leaves the 3b 0c out of a
        capture win's end, as Team Deathmatch's (3b 0e, then 3b 10 + FinishGame); timings unchanged."""
        from unittest import mock
        scp.S["score"] = {0: 0, 1: 2}
        with mock.patch.object(login_flow, "match_settings", return_value={"scp_capture_end_round": False}):
            scp._end_round(1, 0.0, scp.REASON_NONE)
            end = scp.tick([], None, None, now=scp.FINAL_CAPTURE_SECONDS)
            self.assertEqual([m for m in end if m[:1] != b"\xc6"], [b"\x3b\x0e"])     # (+ the score c6 first)
            self.assertEqual(scp.tick([], None, None, now=scp.FINAL_CAPTURE_SECONDS + scp.FINAL_SCREEN_SECONDS),
                             [b"\x3b\x10"])

    def test_match_won_by_capture_with_its_round_result(self):
        """Nov 21, a player (Bio Lab): a 3-0 capture win showed 2-0
        on the score bar and the tally. The round score is c6's alone (the
        capture's add_score writes another field), so "scp_last_round_result"
        gives the winning capture its round result as a win on time has."""
        from unittest import mock
        scp.S["score"] = {0: 0, 1: 2}
        scp.S.update(site="b", zone={"state": 2, "team_id": 1})
        with mock.patch.object(login_flow, "match_settings", return_value={"scp_last_round_result": True,
                                                                          "scp_official_match_end": False}):
            self.assertTrue(scp.last_round_result())
            out = scp._end_round(1, 0.0, scp.REASON_NONE)
            self.assertEqual(out[0], scp.team_score_msg())
            self.assertEqual(out[1], b"\x3b\x0c")
            self.assertEqual(out[2][:11], b"\xc6" + struct.pack("<BII", 1, 0, 3) + bytes([scp.REASON_NONE]))
            self.assertEqual(scp.S["phase"], "ended")
            self.assertNotIn(b"\x3b\x0e", scp.tick([], None, None, now=scp.ROUND_RESTART_SECONDS - 0.1))
            self.assertIn(b"\x3b\x0e", scp.tick([], None, None, now=scp.ROUND_RESTART_SECONDS))
            self.assertEqual(scp.tick([], None, None, now=scp.ROUND_RESTART_SECONDS + scp.FINAL_SCREEN_SECONDS),
                             [b"\x3b\x10"])
        with mock.patch.object(login_flow, "match_settings", return_value={}):
            self.assertFalse(scp.last_round_result())          # off: as before (official)


class VoteMaps(unittest.TestCase):
    def test_vote(self):
        seen = set()
        for _ in range(40):
            seen.update(login_flow.vote_maps(14))
        self.assertTrue(seen)
        for m in seen:
            self.assertTrue(scp.has_map(m))
        for m in seen:                        # every voted map has a reset to send
            self.assertTrue(len(scp.SCP_MAPS[str(m)].get("reset") or []) >= 30
                            or login_flow._tdm_maps().get(str(m), {}).get("reset"), m)





class PistolMatch(unittest.TestCase):
    """Oct 26: Pistol Match (64) is Secure Point with pistols, first to 2
    round wins, no drones (gamemode_pst.lua; 12 official replays: d0 with
    mode 64, FinishGame 2-0 / 2-1). Ours played it as Free For All."""

    def tearDown(self):
        scp.reset()

    def test_runs_as_secure_point(self):
        self.assertIn(64, login_flow.SCP_MODES)
        self.assertIn(64, login_flow.NO_DRONE_MODES)
        self.assertEqual(login_flow.BOT_WEAPON_PROFILE[64], "pistol")
        self.assertEqual(login_flow.pick_quick_mode([64]), 64)
        self.assertEqual(login_flow.score_limit(64), 2)
        scp.start_match(1005, now=0.0, win=2, mode=64)
        self.assertEqual(scp.mode_info()[:2], b"\xd0\x40")          # official d0 40 ...
        scp.start_match(1005, now=0.0)
        self.assertEqual(scp.mode_info()[:2], b"\xd0\x0e")          # Secure Point: d0 0e

    def test_pistol_match_capture_tick(self):
        """Dec 8: gamemode_pst.lua DEF_VALUE_ADD_CAPTURE_POINT = 20 a second (Secure Point's DEF_VALUE_ADD_DRONE_POINT 10)."""
        scp.start_match(1005, now=0.0, win=2, mode=64)
        self.assertEqual(scp._tick_points(), 20)
        scp.start_match(1005, now=0.0)
        self.assertEqual(scp._tick_points(), 10)


if __name__ == "__main__":
    unittest.main()
