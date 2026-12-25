# SPDX-License-Identifier: AGPL-3.0-only
"""The round modes' countdown and breaks, the kit modes' blocks and Cyborg's clock as in the original's recordings
(Dec 22, our own checks): match settings round_start_countdown, round_break_official, mode_kit_roles and
cyborg_clock_at_live, each off by default."""

import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import cyborg, login_flow as lf, scp, snd  # noqa: E402
from sightline_dev.testpaths import REPLAY_17  # noqa: E402
try:
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

bots = lf.bots
SPAS = 191


class P:
    def __init__(self, entity):
        self.entity = entity


class WithSettings(unittest.TestCase):
    def setUp(self):
        self.ms = {}
        p = mock.patch.object(lf, "match_settings", lambda: self.ms)
        p.start()
        self.addCleanup(p.stop)
        saved = dict(bots._STATE)
        self.addCleanup(lambda: (bots._STATE.clear(), bots._STATE.update(saved)))


class Rounds(WithSettings):
    def setUp(self):
        super().setUp()
        bots._STATE["bots"] = {0x2001: {"hp": 100, "team": 0, "block": None},
                               0x2002: {"hp": 100, "team": 1, "block": None}}
        bots._PLAYERS.clear()
        bots._PLAYERS[0x401] = {"hp": 100, "team": 0, "dead": False}
        bots._STATE["live_at"] = 0.0
        self.players = [P(0x401)]
        self.addCleanup(snd.reset)
        self.addCleanup(scp.reset)

    def tick(self, mod, now):
        return mod.tick(self.players, lambda e, pos=None: [b"\x8d" + struct.pack("<BI", 0, e)], lambda m: None, now)

    def next_round(self, mod, t):
        """(seconds from the result to the 3b 0b, from there to the 3b 0a); t: when the round ended."""
        mod.S.update(phase="ended", ended_at=t)
        new = None
        for i in range(1, 400):
            now = t + i * 0.05
            out = self.tick(mod, now)
            if new is None and b"\x3b\x0b" in out:
                new = now
            if b"\x3b\x0a" in out:
                return round(new - t, 1), round(now - new, 1)
        self.fail("no next round")

    def test_search_and_destroy_breaks(self):
        for on, same, swap, ready in ((False, 6.0, 6.0, 1.5), (True, 6.0, 10.0, 0.4)):
            self.ms = {"round_break_official": on}
            snd.start_match(self.players, now=0.0, win=4)          # the sides change every 2 rounds
            first = self.next_round(snd, 100.0)
            second = self.next_round(snd, 200.0)
            for got, want in ((first, (same, ready)), (second, (swap, ready))):
                self.assertAlmostEqual(got[0], want[0], delta=0.11)
                self.assertAlmostEqual(got[1], want[1], delta=0.11)

    def test_secure_point_breaks(self):
        for on, same, swap, ready in ((False, 5.0, 5.0, 1.5), (True, 5.0, 10.0, 0.4)):
            self.ms = {"round_break_official": on}
            scp.start_match(1006, now=0.0)
            first = self.next_round(scp, 100.0)
            second = self.next_round(scp, 200.0)
            for got, want in ((first, (same, ready)), (second, (swap, ready))):
                self.assertAlmostEqual(got[0], want[0], delta=0.11)
                self.assertAlmostEqual(got[1], want[1], delta=0.11)

    def test_no_c5_0a_in_round_one(self):
        for on in (False, True):
            self.ms = {"round_start_countdown": on}
            snd.start_match(self.players, now=0.0, countdown=4)
            live = self.tick(snd, 4.01)
            self.assertEqual(live[0], b"\x3b\x0a")
            self.assertEqual(b"\xc5\x0a" in live, not on)

    def test_the_countdown_setting(self):
        self.assertEqual(lf._snd_start_countdown(), 0.0)
        self.ms = {"round_start_countdown": True}
        self.assertEqual(lf._snd_start_countdown(), 0.0)            # (without countdown_live_wait: as before)
        self.ms["countdown_live_wait"] = True
        self.assertEqual(lf._snd_start_countdown(), lf.COUNTDOWN_LIVE_SECONDS)
        bots._STATE["pug_match"] = True
        self.assertEqual(lf._snd_start_countdown(), 10.0)              # a PUG match keeps its own

    def test_the_games_first_message_does_not_make_it_live(self):
        """The game's f3 (loaded) was answered 45 + 3b 0a at once, in the middle of the countdown."""
        class Session:
            launch_id = b"first message"
        for on in (False, True):
            self.ms = {"round_start_countdown": on, "countdown_live_wait": True}
            lf._need_sent.discard(Session.launch_id)
            self.addCleanup(lf._need_sent.discard, Session.launch_id)
            with mock.patch.object(lf, "match_mode", lambda s: 5):
                snd.start_match(self.players, countdown=4)
                self.assertEqual(b"\x3b\x0a" in lf.need_no_players(Session()), not on)

    def test_secure_point_waits_for_the_countdown(self):
        asked = []

        class Session:
            launch_id, account_id = b"L", 5

            def push(self, m):
                pass
        with mock.patch.object(lf, "_live_after_countdown",
                               lambda s, mode, after=(), info_of=None: asked.append((mode, info_of)) or True), \
                mock.patch.object(lf, "current_map", lambda: 1006):
            out = lf.scp_round_start(False, 5, 5, Session())
            self.assertIn(b"\x3b\x0a", out)                            # off: live at once, as before
            self.assertEqual(asked, [])
            self.ms = {"round_start_countdown": True, "countdown_live_wait": True}
            out = lf.scp_round_start(False, 5, 5, Session())
        self.assertEqual(out[:2], [b"\x94\x04", b"\x3b\x09"])
        self.assertNotIn(b"\x3b\x0a", out)
        self.assertEqual(asked, [(5, scp.mode_info)])
        # the clock stands at 0 until the round runs, never below
        self.assertEqual(struct.unpack_from("<i", scp.mode_info(), 14)[0], 0)


@unittest.skipUnless(Path(REPLAY_17).exists(), "needs the recorded replay")
class KitBlocks(WithSettings):
    ENT = 0x0BAD0001

    def setUp(self):
        super().setUp()
        p = mock.patch.object(lf, "REPLAY_PATH", str(REPLAY_17))
        p.start()
        self.addCleanup(p.stop)
        d = lf._recorded_block()
        self.d = dict(d, weapons=list(d["weapons"]))
        self.d["weapons"][0] = [(SPAS, 0xFFFF, 0), 1, [None] * 5]
        bots._STATE["bots"] = {self.ENT: {"id": 0x7F000001, "block": lf.build_loadout_block(self.d), "af": None,
                                          "ent_at": None, "hp": 100.0, "team": 0, "pos": [0.0, 0.0, 0.0]}}

    @staticmethod
    def role(d):
        n = d["tail"][33]
        return d["tail"][34:34 + n], d["tail"][34 + n]

    def bot(self):
        b = next(iter(bots._STATE["bots"].values()))
        return b, lf.parse_loadout_block(b["block"], 0)[0]

    def test_off_nothing_changes(self):
        before = bots._STATE["bots"][self.ENT]["block"]
        self.assertEqual(lf._kit_bots(70), 0)
        self.assertEqual(bots._STATE["bots"][self.ENT]["block"], before)
        self.assertNotIn("hold_slot", bots._STATE["bots"][self.ENT])

    def test_the_shotgun_role(self):
        self.ms = {"mode_kit_roles": True}
        d = lf._force_mode_weapon(self.d, 70)
        self.assertEqual(d["weapons"][1][0][0], SPAS)
        self.assertEqual([i for i in range(9) if d["weapons"][i]], [1])   # (slot 9: the empty one, as recorded)
        self.assertEqual(self.role(d), (b"shotgun_player", 1))
        self.assertEqual(lf.parse_loadout_block(lf.build_loadout_block(d), 0)[0]["weapons"][1][0][0], SPAS)

    def test_a_shotgun_bot_and_its_next_life(self):
        self.ms = {"mode_kit_roles": True}
        self.assertEqual(lf._kit_bots(70), 1)
        b, d = self.bot()
        self.assertEqual(b["hold_slot"], 1)
        self.assertEqual(self.role(d), (b"shotgun_player", 1))
        bots.resurrect(self.ENT)
        b, d = self.bot()
        self.assertEqual(b["hold_slot"], 1)
        self.assertEqual((d["weapons"][0], d["weapons"][1][0][0]), (None, SPAS))

    def test_other_modes_end_it(self):
        self.ms = {"mode_kit_roles": True}
        lf._kit_bots(70)
        self.assertEqual(lf._kit_bots(1), 0)
        self.assertIsNone(bots._STATE["kit_mode"])


class CyborgClock(WithSettings):
    def first(self, on):
        """The live_at the clock was asked with, before the match is live and after."""
        self.ms = {"cyborg_clock_at_live": on}
        cyborg.reset(True)
        self.addCleanup(cyborg.reset)
        cyborg.S["loot"] = True
        bots._STATE.update(finished=False, bots={})
        got = []
        with mock.patch.object(cyborg, "first_due", lambda now, live: got.append(live) or False), \
                mock.patch.object(lf, "_cyborg_sides", lambda: ([], [])), \
                mock.patch.object(lf.time, "monotonic", lambda: self.now):
            for self.now in (1000.0, 1005.0):
                bots._STATE["live_at"] = 1030.0 if self.now < 1004 else 1004.0
                lf._cyborg_tick()
        return got

    def test_the_fallback_does_not_start_it(self):
        self.assertEqual(self.first(False)[:2], [1030.0, 1004.0])
        self.assertEqual(self.first(True)[:2], [None, 1004.0])


if __name__ == "__main__":
    unittest.main()
