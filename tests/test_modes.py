# SPDX-License-Identifier: AGPL-3.0-only
"""Team Deathmatch variants: Team Sniper, Pistol / Shotgun TDM, Sniper Solo."""

from pathlib import Path
import struct
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import login_flow, matchstate  # noqa: E402
try:  # the round thread off while this module drives SND by hand
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

bots = login_flow.bots
drones = login_flow.drones
REPLAY = Path(_REPLAY_17)


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


class PickMode(unittest.TestCase):
    def setUp(self):
        matchstate.MATCH.players.clear()
        login_flow._QP.pop("room", None)
        login_flow._last_quick_mode = None

    def test_single(self):
        self.assertEqual(login_flow.pick_quick_mode([61]), 61)
        self.assertEqual(login_flow.pick_quick_mode([70]), 70)
        self.assertEqual(login_flow.pick_quick_mode([5]), 5)

    def test_unplayable_plays_a_stand_in(self):
        self.assertEqual(login_flow.pick_quick_mode([23]), 1)        # Resource Takeover -> TDM
        self.assertEqual(login_flow.pick_quick_mode([55]), 2)        # Gungame -> Free For All
        self.assertEqual(login_flow.pick_quick_mode([29]), 17)       # Mission -> AI TDM
        self.assertEqual(login_flow.pick_quick_mode([123]), 1)       # anything else -> TDM
        self.assertEqual(login_flow.pick_quick_mode([]), login_flow.RECORDED_MODE)

    def test_several_ticked(self):
        self.addCleanup(setattr, login_flow, "_last_quick_at", login_flow._last_quick_at)
        login_flow._last_quick_at = 0.0
        login_flow._last_quick_mode = 1                                    # TDM, long ago
        seen = {login_flow.pick_quick_mode([23, 61, 1]) for _ in range(200)}
        self.assertEqual(seen, {61, 1})                                    # a random playable one
        login_flow._last_quick_at = time.time()                            # someone just queued TDM
        self.assertEqual(login_flow.pick_quick_mode([61, 1]), 1)
        login_flow._last_quick_at = time.time() - login_flow.QUICK_GROUP_SECONDS - 1
        self.assertEqual({login_flow.pick_quick_mode([61, 1]) for _ in range(200)}, {61, 1})

    def test_a_running_match_of_a_ticked_mode_is_joined(self):
        self.addCleanup(setattr, login_flow, "_last_quick_at", login_flow._last_quick_at)
        login_flow._last_quick_at = 0.0
        login_flow._QP["room"] = {"mode": 2, "done": False}               # FFA counting down
        self.addCleanup(login_flow._QP.pop, "room", None)
        self.assertEqual({login_flow.pick_quick_mode([1, 2]) for _ in range(50)}, {2})

    def test_rules(self):
        for mode, score in ((61, 70), (67, 70), (70, 70), (71, 25)):
            self.assertEqual(login_flow.score_limit(mode) if "score_limit" not in login_flow.match_settings()
                             else score, score)
            self.assertIn(mode, login_flow.TEST_MODES)
        self.assertIn(71, login_flow.FFA_MODES)
        self.assertNotIn(61, login_flow.FFA_MODES)

    def test_vote_maps(self):
        # since Nov 11 the one-gun modes vote among every Team
        # Deathmatch map; "tdm_map_modes": [] keeps them to the game's lists
        for mode in (61, 67, 70, 71):
            maps = login_flow.vote_maps(mode)
            self.assertTrue(maps)
            allowed = set(login_flow.mode_rule(mode)["maps"]) | set(login_flow.mode_rule(1)["maps"])
            self.assertTrue(set(maps) <= allowed, (mode, maps))
        from unittest import mock
        settings = login_flow.match_settings
        with mock.patch.object(login_flow, "match_settings", lambda: dict(settings(), tdm_map_modes=[])):
            for mode in (61, 67, 70, 71):
                self.assertTrue(set(login_flow.vote_maps(mode)) <= set(login_flow.mode_rule(mode)["maps"]), mode)


class BotWeapons(unittest.TestCase):
    def tearDown(self):
        bots.set_weapon_profile(None)

    def test_profiles(self):
        bots.set_weapon_profile("sniper")
        self.assertEqual(bots.bot_weapon(), 124)
        self.assertEqual(bots._combat_diff()["damage"], 100.0)
        bots.set_weapon_profile("shotgun")
        self.assertEqual(bots.bot_weapon(), 191)
        self.assertLessEqual(bots._combat_diff()["sight"], 1400.0)
        bots.set_weapon_profile("nonsense")
        self.assertEqual(bots.bot_weapon(), bots.BOT_WEAPON)

    def test_attack_carries_weapon(self):
        bots.set_weapon_profile("sniper")
        bf = bots._bot_attack(0x401, 0x2001, [0, 0, 0], [100, 0, 0], 50.0)
        self.assertEqual(struct.unpack_from("<H", bf, 18)[0], 124)


class SndClassic(unittest.TestCase):
    def test_mode_lists(self):
        self.assertIn(59, login_flow.SND_MODES)
        self.assertIn(59, login_flow.NO_DRONE_MODES)
        self.assertEqual(login_flow.pick_quick_mode([59]), 59)

    def test_vote_only_snd_maps(self):
        for _ in range(20):
            for m in login_flow.vote_maps(59):
                self.assertIn(str(m), login_flow.snd.MAP_RESET)

    def test_mode_info_byte(self):
        snd = login_flow.snd
        snd.start_match([], map_id=1017, mode=59)
        try:
            self.assertEqual(snd.mode_info()[:2], b"\xd0\x3b")
        finally:
            snd.reset()


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class VariantMatch(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        bots._PLAYERS.clear()
        bots._STATE["finished"] = False
        bots._STATE["score"] = {0: 0, 1: 0}
        self.handler = login_flow.make_login_handler(None)

    def join(self, mode, lid=b"S" * 16):
        s = FakeSession(lid, 7)
        # (Dec 17) the join's entry time and mode stayed behind for this launch id: other tests use the same ids,
        # and once 25 s had passed the background thread's _reap_silent took their player out as never heard
        # (udp_never_out: finished + RemovePlayer; test_reaper_double, test_other_mode_wait flaky in the full run)
        self.addCleanup(lambda: ([d.pop(lid, None) for d in (login_flow._entered_at, login_flow._udp_seen,
                                                             login_flow._match_mode, login_flow._round_clock)],
                                 login_flow._finished.discard(lid), login_flow._udp_never_out.discard(lid)))
        login_flow._match_mode[s.launch_id] = mode
        out = list(self.handler(s, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        return s, out, matchstate.MATCH.by_launch(s.launch_id)

    def test_team_sniper(self):
        _s, out, p = self.join(61)
        enter = next(m for m in out if m[0] == 0x77)
        self.assertEqual(enter[11], 61)                     # EnterGame carries the mode
        self.assertNotIn(p.entity, drones._P)               # no scorestreaks
        self.assertEqual(bots.bot_weapon(), 124)

    def test_snd_classic(self):
        _s, out, p = self.join(59, b"C" * 16)
        enter = next(m for m in out if m[0] == 0x77)
        self.assertEqual(enter[11], 59)
        self.assertNotIn(p.entity, drones._P)
        for m in out:
            if m[0] == 0xD0:
                self.assertEqual(m[1], 59)

    def test_free_for_all_puts_everyone_on_their_own_team(self):
        """Oct 24 (a player): in Free For All Tab showed two teams. Official:
        each player's own team number in EnterGame (2, 5)."""
        _s, out, p = self.join(2, b"F" * 16)
        enter = next(m for m in out if m[0] == 0x77)
        self.assertGreaterEqual(enter[23], 2)
        self.assertGreaterEqual(login_flow.player_team(p), 2)

    def test_free_for_all_starts_everyone_apart(self):
        """Oct 25 (a player, Outpost, "Mexican standoff"): the player and three
        bots started on neighbouring points of one map half."""
        import math
        from unittest import mock

        def start_of_block(msg, at):
            _d, end = login_flow.parse_loadout_block(msg, at)
            return struct.unpack_from("<3f", msg, end - 35 + 8)

        def start_of(enter):
            return start_of_block(enter, 23)

        def apart(a, b):
            return math.hypot(a[0] - b[0], a[2] - b[2])
        settings = dict(login_flow.match_settings(), bots_per_team=3, map=1011)
        with mock.patch.object(login_flow, "current_map", lambda: 1011), \
                mock.patch.object(login_flow, "match_settings", lambda: settings), \
                mock.patch.object(bots, "BOTS_ENABLED", True):
            login_flow._last_quick_mode = 2
            try:
                for _round in range(5):
                    matchstate.MATCH.players.clear()
                    bots._PLAYERS.clear()
                    bots._STATE["bots"] = {}
                    bots._STATE["finished"] = False
                    _s, out, p = self.join(2, b"G" * 16)
                    me = start_of(next(m for m in out if m[0] == 0x77))
                    starts = [b["pos"] for b in bots._STATE["bots"].values()]
                    self.assertGreaterEqual(len(starts), 2)
                    for b in starts:
                        self.assertGreater(apart(me, b), bots.SPAWN_SAFE_DISTANCE)
                    closest = min(apart(a, b) for i, a in enumerate(starts) for b in starts[i + 1:])
                    self.assertGreater(closest, 1000)
                    # a second player joining before the first has moved
                    # starts away from the first one's spot too
                    s2 = FakeSession(b"H" * 16, 8)
                    login_flow._match_mode[s2.launch_id] = 2
                    out2 = list(self.handler(s2, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
                    other = start_of(next(m for m in out2 if m[0] == 0x77))
                    self.assertGreater(apart(me, other), bots.SPAWN_SAFE_DISTANCE)
                    # and the first player is told the same spot in its AddPlayer
                    added = [m for m in _s.pushed if m[0] == 0xAF]
                    if added:
                        ent_at = login_flow._parse_add_player(added[-1])
                        self.assertEqual(start_of_block(added[-1], ent_at + 4), other)
            finally:
                login_flow._last_quick_mode = None
                matchstate.MATCH.players.clear()

    def test_tdm_keeps_drones_and_rifles(self):
        _s, _out, p = self.join(1, b"T" * 16)
        self.assertIn(p.entity, drones._P)
        self.assertEqual(bots.bot_weapon(), bots.BOT_WEAPON)


class Spawns(unittest.TestCase):
    def test_shared_lists_split_and_pick(self):
        login_flow._last_quick_mode = 14
        sp = login_flow.map_spawns(1015)          # Bio Lab: both teams' lists are the same points
        self.assertIn("all", sp)
        self.assertFalse({tuple(p) for p in sp["team_a"]} & {tuple(p) for p in sp["team_b"]})
        bots._PLAYERS.clear()
        bots._STATE["bots"] = {}
        bots._PLAYERS[1] = {"team": 0, "dead": False, "pos": [235, 312, 6648]}
        for _ in range(10):
            p = bots.pick_spawn(1, sp["all"])
            self.assertGreater(abs(p[0] - 235) + abs(p[2] - 6648), 1500)
        bots._PLAYERS.clear()

    def tearDown(self):
        login_flow._last_quick_mode = None

    def test_bsn_bases_for_tdm(self):
        import math
        login_flow._last_quick_mode = 1
        for map_id in (1024, 1028, 1021, 1015, 1006):    # Station / Gas Station / Downtown have no TDM replay
            sp = login_flow.map_spawns(map_id)
            bsn = login_flow._bsn_spawns()[str(map_id)]
            self.assertEqual(sp["team_a"], bsn["base"]["1"])
            self.assertEqual(sp["team_b"], bsn["base"]["0"])
            self.assertGreaterEqual(len(sp["all"]), 6)
            ca = [sum(p[i] for p in sp["team_a"]) / len(sp["team_a"]) for i in (0, 2)]
            cb = [sum(p[i] for p in sp["team_b"]) / len(sp["team_b"]) for i in (0, 2)]
            self.assertGreater(math.hypot(ca[0] - cb[0], ca[1] - cb[1]), 3000, map_id)

    def test_bsn_bases_are_the_snd_spawns(self):
        bsn = login_flow._bsn_spawns()
        n = 0
        for map_id, m in login_flow.snd.SND_MAPS.items():
            sd = m.get("spawns", {}).get("0", {})
            if sd.get("0") and map_id in bsn:
                for t in "01":
                    self.assertEqual(sorted(map(tuple, sd[t])), sorted(map(tuple, bsn[map_id]["base"][t])), map_id)
                n += 1
        self.assertGreaterEqual(n, 10)

    def test_snd_without_replay_uses_bases(self):
        login_flow._last_quick_mode = 5
        sp = login_flow.map_spawns(1022)
        self.assertEqual(sp["team_b"], login_flow._bsn_spawns()["1022"]["base"]["0"])

    def test_ffa_everywhere(self):
        login_flow._last_quick_mode = 2
        sp = login_flow.map_spawns(1024)
        bsn = login_flow._bsn_spawns()["1024"]
        self.assertEqual(len(sp["all"]), len({tuple(p) for p in bsn["respawn"] + bsn["ffa"]}))

    def test_no_spawn_in_marts_closed_parking_lot(self):
        """Oct 26, a player: spawned behind Mart's north gate with no way out.
        No official player ever went there; TDM and FFA leave it out."""
        def behind_gate(sp):
            return [p for v in sp.values() if isinstance(v, list) for p in v
                    if isinstance(p, list) and p[2] > 6100]
        for mode in (1, 2):
            login_flow._last_quick_mode = mode
            sp = login_flow.map_spawns(1006)
            self.assertFalse(behind_gate(sp), mode)
            self.assertGreaterEqual(len(sp.get("all") or []), 12)      # Mart's shared group without the Missions' points
        self.assertTrue(any(p[2] > 6100 for p in login_flow._bsn_spawns()["1006"]["ffa"]))

    def test_every_pvp_map_has_spawns(self):
        login_flow._last_quick_mode = 1
        for name, map_id in login_flow.PVP_MAPS.items():
            if map_id != login_flow.RECORDED_MAP:
                self.assertTrue(login_flow.map_spawns(map_id)["team_a"], name)


if __name__ == "__main__":
    unittest.main()


class DuelHasNoDrones(unittest.TestCase):
    """Nov 4, a player: no drone hotbar in Duels (official: drone_delay 10 min,
    no drone called in 43 Duel recordings)."""

    def test_duel_is_a_no_drone_mode(self):
        from sightline_dev import login_flow
        self.assertIn(login_flow.DUEL, login_flow.NO_DRONE_MODES)


class DuelIntro(unittest.TestCase):
    """Nov 4, a player's report. Official: 3b 08 (VS view), 6 s, 94 03
    + 3b 09, 3 s, d0 + 3b 0a + d0."""

    class Session:
        def __init__(self):
            self.launch_id = b"D" * 16
            self.account_id = 4242
            self.pushed = []
            self.push = self.pushed.append

    def setUp(self):
        import threading
        from sightline_dev import login_flow, matchstate
        self.lf = login_flow
        self.timers = []
        real = threading.Timer
        test = self

        class FakeTimer:
            def __init__(self, delay, fn):
                self.delay, self.fn, self.daemon = delay, fn, False
                test.timers.append(self)

            def start(self):
                pass
        login_flow.threading.Timer = FakeTimer
        self.addCleanup(setattr, login_flow.threading, "Timer", real)
        self.s = self.Session()
        saved_players = dict(matchstate.MATCH.players)
        matchstate.MATCH.players.clear()
        self.addCleanup(lambda: (matchstate.MATCH.players.clear(), matchstate.MATCH.players.update(saved_players)))
        login_flow._match_mode[self.s.launch_id] = login_flow.DUEL
        login_flow._round_started.discard(self.s.launch_id)
        login_flow._finished.discard(self.s.launch_id)
        self.addCleanup(lambda: [d.pop(self.s.launch_id, None) for d in (login_flow._round_clock, login_flow._match_mode)])
        self.addCleanup(login_flow._round_started.discard, self.s.launch_id)

    def test_vs_view_then_countdown_then_live(self):
        import time
        t0 = time.monotonic()
        out = self.lf.round_start(self.s)
        self.assertEqual(out, [b"\x3b\x08"])
        self.assertEqual(len(self.timers), 2)
        (a, b) = sorted(self.timers, key=lambda t: t.delay)
        self.assertAlmostEqual(a.delay, 6.0, delta=0.5)
        self.assertAlmostEqual(b.delay, 9.0, delta=0.5)
        a.fn()
        self.assertEqual(self.s.pushed, [b"\x94\x03", b"\x3b\x09"])
        b.fn()
        later = self.s.pushed[2:]
        self.assertEqual(later[1], b"\x3b\x0a")
        self.assertEqual(later[0][:1], b"\xd0")
        self.assertEqual(later[2][:1], b"\xd0")
        # the Duel's clock starts at 3b 0a
        self.assertGreater(self.lf._round_clock[self.s.launch_id], t0 + 8.5)

    def test_off_switch_keeps_the_old_start(self):
        real = self.lf.match_settings
        self.lf.match_settings = lambda: dict(real(), duel_intro=False)
        self.addCleanup(setattr, self.lf, "match_settings", real)
        out = self.lf.round_start(self.s)
        self.assertIn(b"\x3b\x0a", out)
        self.assertEqual(self.timers, [])

    def test_first_sub_action_doesnt_go_live_during_the_intro(self):
        # Nov 4, a player: the game's first f3 got 45 + 3b 0a in
        # the same instant as the 3b 08, and the VS screen lost the opponent
        self.lf._need_sent.discard(self.s.launch_id)
        self.addCleanup(self.lf._need_sent.discard, self.s.launch_id)
        self.assertEqual(self.lf.round_start(self.s), [b"\x3b\x08"])
        self.assertEqual(self.lf.need_no_players(self.s), [])
        self.assertEqual(self.lf.need_no_players(self.s), [])
        # other modes keep it
        self.lf._match_mode[self.s.launch_id] = 1
        self.lf._need_sent.discard(self.s.launch_id)
        self.assertEqual(self.lf.need_no_players(self.s)[-1], b"\x3b\x0a")
