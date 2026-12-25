# SPDX-License-Identifier: AGPL-3.0-only
"""A tester's PC test, Dec 18: the bots' fire tally (bot_fire_stats: shots, hits, blasts and kills per weapon,
logged once a minute), and !mode refused while the room master plays the room's match (room_mode_in_match)."""
import os
import sys
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
from test_bot_ai import BotCase, make_bot  # noqa: E402

A, B = 0x2801, 0x2802


class FireTally(BotCase):
    def setUp(self):
        super().setUp()
        saved = dict(bots._GRENADES)
        saved_fire = {k: dict(v) for k, v in bots._FIRE.items()}
        saved_at, saved_hook = bots._STATE.get("fire_stats_at"), bots._STATE.get("fire_stats_hook")
        saved_prof = bots._STATE.get("weapon_profile")

        def back():
            bots._GRENADES.clear(); bots._GRENADES.update(saved)
            bots._FIRE.clear(); bots._FIRE.update(saved_fire)
            bots._STATE["fire_stats_at"], bots._STATE["fire_stats_hook"] = saved_at, saved_hook
            bots.set_weapon_profile(saved_prof)
        self.addCleanup(back)
        bots._FIRE.clear()
        bots._STATE["fire_stats_at"] = None

    def duel(self, profile, seconds, hit=True):
        bots.set_weapon_profile(profile)
        a = make_bot(A, 0, (0, 0, 0))
        b = make_bot(B, 1, (0, 0, 800), yaw=0x8000)
        bots._STATE["bots"] = {A: a, B: b}
        clock = [time.monotonic()]
        bots._STATE["live_at"] = clock[0] - 5
        with mock.patch.object(bots.time, "monotonic", lambda: clock[0]), \
                mock.patch("random.random", lambda: 0.0 if hit else 0.999):
            end = clock[0] + seconds
            while clock[0] < end:
                bots.combat_tick(lambda m: None, lambda m: None, lambda e: [])
                bots.run_timers()
                clock[0] += 0.05
        return dict(bots._FIRE)

    def test_rockets_are_counted_and_score(self):
        st = self.duel("rocket", 12.0).get(249) or {}
        self.assertGreater(st.get("shots", 0), 0)
        self.assertEqual(st.get("hits"), st.get("shots"))                # every roll a hit (random 0)
        self.assertGreater(st.get("blast_hurt", 0), 0)                   # the rounds' blasts hurt the other bot
        self.assertGreater(st.get("kills", 0), 0)                        # 200 within 2 m: a kill
        self.assertEqual(st.get("cm", 0) // st["shots"], 800)

    def test_snowballs_are_counted(self):
        st = self.duel("snowball", 8.0).get(252) or {}
        self.assertGreater(st.get("shots", 0), 3)
        self.assertGreater(st.get("kills", 0), 0)                        # 35 a hit: three make a kill

    def test_misses_count_no_hits(self):
        st = self.duel("snowball", 4.0, hit=False).get(252) or {}
        self.assertGreater(st.get("shots", 0), 0)
        self.assertEqual(st.get("hits", 0), 0)

    def test_logged_once_a_minute(self):
        got = []
        bots._STATE["fire_stats_hook"] = got.append
        bots.fire_note(249, "shots", 3)
        bots._fire_stats_due(100.0)                    # starts the minute
        bots._fire_stats_due(150.0)
        self.assertEqual(got, [])
        bots._fire_stats_due(160.5)
        self.assertEqual(got, [{249: {"shots": 3}}])
        bots._fire_stats_due(170.0)
        self.assertEqual(len(got), 1)

    def test_the_log_line_and_its_setting(self):
        lines = []
        with mock.patch.object(lf, "_log_event", lambda ev, **kw: lines.append((ev, kw))):
            lf._bot_fire_stats({249: {"shots": 4, "hits": 1}})
            with mock.patch.object(lf, "match_settings", lambda: {"log_bot_fire_stats": False}):
                lf._bot_fire_stats({249: {"shots": 4}})
        self.assertEqual(len(lines), 1)
        ev, kw = lines[0]
        self.assertEqual(ev, "bot_fire_stats")
        self.assertEqual(kw["weapons"], {"249": {"shots": 4, "hits": 1}})


class ModeInMatch(unittest.TestCase):
    AID = 7001

    def setUp(self):
        self.session = types.SimpleNamespace(account_id=self.AID, launch_id=b"L28")
        self.room = {"id": 5, "master": self.AID, "map": 1006, "max": 8, "score": 0, "sub_type": 3,
                     "status": 1, "name": "R", "password": "", "settings": b""}
        self.patches = [mock.patch.object(lf, "rooms_on", lambda: True),
                        mock.patch.object(lf, "_pug_room_locked", lambda s: None),
                        mock.patch.object(lf.custom_rooms, "room_of", lambda aid: self.room),
                        mock.patch.object(lf, "room_setting", lambda s, p, raw=False: [b"SET"]),
                        mock.patch.object(lf, "_router", lambda: None)]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        saved = set(lf._finished)
        self.addCleanup(lambda: (lf._finished.clear(), lf._finished.update(saved)))
        lf._finished.discard(b"L28")

    def run_mode(self, in_match, **kw):
        real = lf.match_settings
        player = types.SimpleNamespace(launch_id=b"L28", account_id=self.AID) if in_match else None
        with mock.patch.object(lf.matchstate.MATCH, "by_launch", lambda launch: player), \
                mock.patch.object(lf, "match_settings", lambda: dict(real(), **kw)):
            return lf.room_mode_lines(self.session, "!mode snowball")

    def refused(self, out):
        return lf._server_line("The room's match is on: use !mode in the room between matches.") in out

    def test_refused_in_the_rooms_match(self):
        out = self.run_mode(True)
        self.assertTrue(self.refused(out))
        self.assertNotIn(b"SET", out)

    def test_between_matches_as_before(self):
        out = self.run_mode(False)
        self.assertFalse(self.refused(out))
        self.assertIn(b"SET", out)
        lf._finished.add(b"L28")                       # on the results: the match is over for them
        out = self.run_mode(True)
        self.assertIn(b"SET", out)

    def test_setting_true_as_before(self):
        out = self.run_mode(True, room_mode_in_match=True)
        self.assertIn(b"SET", out)

    def test_a_worker_match(self):
        self.room["status"] = lf.custom_rooms.STATUS_PLAYING
        router = types.SimpleNamespace(worker_of=lambda launch: 1)
        saved = set(lf._exit_seen)
        self.addCleanup(lambda: (lf._exit_seen.clear(), lf._exit_seen.update(saved)))
        lf._exit_seen.discard(b"L28")
        with mock.patch.object(lf, "_router", lambda: router):
            self.assertTrue(self.refused(self.run_mode(False)))
            lf._exit_seen.add(b"L28")                  # back in the lobby (ExitGame)
            self.assertFalse(self.refused(self.run_mode(False)))


if __name__ == "__main__":
    unittest.main()
