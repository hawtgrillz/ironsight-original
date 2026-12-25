# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 24, a player: in Search and Destroy whoever joined in mid-round played at once. The official
server held them until the next round "snd_join_dead" makes a joiner of a live round sit it out."""

from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402
try:
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

snd = login_flow.snd
bots = login_flow.bots

ENT = 0x401


class Sess:
    account_id = 77
    launch_id = 9


class Me:
    entity = ENT


class JoinDead(unittest.TestCase):
    def setUp(self):
        saved_players, saved_stats = dict(bots._PLAYERS), dict(bots._STATS)
        saved_timers = list(bots._STATE["timers"])
        saved_s = dict(snd.S)
        saved_finished = bots._STATE.get("finished")
        self.addCleanup(lambda: (bots._PLAYERS.clear(), bots._PLAYERS.update(saved_players),
                                 bots._STATS.clear(), bots._STATS.update(saved_stats),
                                 bots._STATE["timers"].__setitem__(slice(None), saved_timers),
                                 snd.S.clear(), snd.S.update(saved_s),
                                 bots._STATE.__setitem__("finished", saved_finished)))
        bots._PLAYERS.clear()
        bots._PLAYERS[ENT] = {"hp": 100.0, "team": 1, "dead": False}
        bots._STATE["finished"] = False
        bots._STATE["timers"][:] = []
        snd.S.update(round=3, phase="live", carrier=None)
        self.recorded = []
        p = [mock.patch.object(snd, "active", lambda: True),
             mock.patch.object(login_flow.matchstate.MATCH, "by_launch", lambda lid: Me()),
             mock.patch.object(login_flow, "_log_event", lambda *a, **k: None),
             mock.patch.object(login_flow, "_broadcast", lambda msgs: self.sent.extend(msgs))]
        for x in p:
            x.start()
            self.addCleanup(x.stop)
        self.sent = []

    def _settings(self, on):
        return mock.patch.object(login_flow, "match_settings", lambda: {"snd_join_dead": True} if on else {})

    def _fire(self):
        for _due, fn in list(bots._STATE["timers"]):
            fn()

    def test_joiner_of_a_live_round_sits_it_out(self):
        bots._STATS[bots._stat_key(ENT)] = {"kills": 2, "deaths": 1, "score": 200}
        hook_calls = []
        bots._STATE["record_hook"], saved = (lambda *a: hook_calls.append(a)), bots._STATE.get("record_hook")
        self.addCleanup(bots._STATE.__setitem__, "record_hook", saved)
        with self._settings(True):
            login_flow._snd_join_dead_later(Sess())
            self.assertEqual(len(bots._STATE["timers"]), 1)
            self._fire()
        self.assertTrue(bots._PLAYERS[ENT]["dead"])
        self.assertEqual(bots._PLAYERS[ENT]["hp"], 0.0)
        kill = [m for m in self.sent if m[:2] == b"\xae\x00"]
        self.assertEqual(len(kill), 1)
        self.assertEqual(struct.unpack_from("<I", kill[0], 14)[0], login_flow.WORLD_KILL_FLAG)
        self.assertEqual(bots._STATS[bots._stat_key(ENT)]["deaths"], 1)     # no death added
        self.assertEqual(hook_calls, [])                                      # nor in weapon records
        self.assertIs(bots._STATE["record_hook"].__class__, (lambda: 0).__class__)

    def test_player_who_came_with_the_match_plays(self):
        # Dec 5, a player: players who loaded with the room's Start were killed when the first loader put round 1 live
        with self._settings(True):
            login_flow._snd_join_dead_later(Sess(), late_open=False)
        self.assertEqual(bots._STATE["timers"], [])
        self.assertFalse(bots._PLAYERS[ENT].get("dead"))

    def test_joining_path_passes_the_opening_kind(self):
        src = open(login_flow.__file__, encoding="utf-8").read()
        self.assertIn("_snd_join_dead_later(session, bool(_late_opening.get(session.account_id)))", src)

    def test_off_by_default(self):
        with self._settings(False):
            login_flow._snd_join_dead_later(Sess())
        self.assertEqual(bots._STATE["timers"], [])

    def test_prepare_phase_plays_the_round(self):
        snd.S["phase"] = "prepare"
        with self._settings(True):
            login_flow._snd_join_dead_later(Sess())
        self.assertEqual(bots._STATE["timers"], [])

    def test_round_moved_on_before_the_timer(self):
        with self._settings(True):
            login_flow._snd_join_dead_later(Sess())
            snd.S["round"] = 4
            self._fire()
        self.assertFalse(bots._PLAYERS[ENT]["dead"])
        self.assertEqual(self.sent, [])

    def test_already_dead_is_left_alone(self):
        with self._settings(True):
            login_flow._snd_join_dead_later(Sess())
            bots._PLAYERS[ENT]["dead"] = True
            self._fire()
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
