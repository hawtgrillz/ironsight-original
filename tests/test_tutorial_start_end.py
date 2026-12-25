# SPDX-License-Identifier: AGPL-3.0-only
"""The Tutorial from the Mission menu and "!tutorial" (22 01), its end (22 02: results with 102 GP for the Rewards page; 22 03:
left), and AI Team Deathmatch (Easy) by the game's own file. Self-contained: every patch restored."""
import os
import struct
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import progress as pg  # noqa: E402

AID = 7
TILE = bytes.fromhex("4100010901000000036e6165") + bytes(9)          # Quick Play, only mode 9 ticked
ON = {"tutorial_menu": True, "tutorial_results": True, "tutorial_replay": True}


class Session:
    account_id, launch_id = AID, b"L" * 16


IN_A_MATCH = lf._in_a_match


class Worker:
    """The router of a server with one match worker that had the player's last match."""
    players: list = []
    assigned, accounts = {Session.launch_id: 1}, {Session.launch_id: Session.account_id}

    @staticmethod
    def ready():
        return [(1, {"mode": 50, "players": Worker.players})]


class Tutorial(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.settings, self.pushed, self.st = dict(ON), [], pg.new_state()
        self.st["gp"] = 1000
        for name, value in (("match_settings", lambda: dict(self.settings)),
                            ("TUTORIAL_PATH", os.path.join(tmp.name, "tutorial_replay.json")),
                            ("progress_change", lambda aid, op, args: {"result": lf._tutorial_clear_main(self.st, args.get("gp", 0))}),
                            ("_push_aid", lambda aid, msgs: self.pushed.extend(msgs)), ("wallet_msg", lambda aid: b"wallet"),
                            ("_in_a_match", lambda launch: False), ("_tutorial_bg", lambda fn: fn())):
            p = mock.patch.object(lf, name, value)
            p.start()
            self.addCleanup(p.stop)
        for d in (lf._TUTORIAL_OFFERED, lf._TUTORIAL_LOADED):
            p = mock.patch.dict(d, {}, clear=True)
            p.start()
            self.addCleanup(p.stop)

    def results(self):
        return [m for m in self.pushed if m[:1] == b"\xe1"]

    def play(self, s=Session):
        self.assertEqual(lf.tutorial_quick_play(s, TILE), [b"\x4c\x01\x00", b"\x22\x01"])
        lf.tutorial_loading(s)

    def test_the_tile(self):
        self.play()
        for p in (b"\x41\x00\x01\x01", b"\x41\x00\x02\x09\x01", b"\x41"):                  # another mode, two, none
            self.assertEqual(lf.tutorial_quick_play(Session, p), [])
        with mock.patch.object(lf, "_in_a_match", lambda launch: True):
            self.assertEqual(lf.tutorial_quick_play(Session, TILE), [])
        with mock.patch.object(lf.custom_rooms, "room_of", lambda aid: {"id": 1}):
            self.assertEqual(lf.tutorial_quick_play(Session, TILE), [])
        self.settings.pop("tutorial_menu")
        self.assertEqual(lf.tutorial_quick_play(Session, TILE), [])

    def test_back_from_a_match_on_a_worker(self):
        """The connection stays with the worker after a match: only its list says who still plays or looks at the results."""
        with mock.patch.object(lf, "_in_a_match", IN_A_MATCH), \
                mock.patch.object(lf, "_router", lambda: Worker):
            for players, there in (([{"a": Session.account_id, "l": "aa"}], True),
                                   ([{"a": Session.account_id, "l": "aa", "fin": 1}], True), ([], False)):
                Worker.players = players
                self.assertEqual(lf._in_a_match(Session.launch_id), there)
                self.assertEqual(bool(lf.tutorial_quick_play(Session, TILE)), not there)

    def test_not_a_custom_room_any_more(self):
        """A game that was in a custom room before never respawned in the Tutorial: 4c with a result other than 0 (it
        would open the matching screen with 0) ahead of the start."""
        self.assertEqual(lf.TUTORIAL_KIND_MSG[:1], b"\x4c")
        self.assertNotEqual(lf.TUTORIAL_KIND_MSG[1], 0)
        self.settings["tutorial_respawn"] = False
        self.assertEqual(lf.tutorial_quick_play(Session, TILE), [b"\x22\x01"])

    def test_the_first_finish_pays(self):
        self.play()
        self.assertEqual(lf.tutorial_answer(Session, b"\x22\x02"), [])           # not 22 00 yet: the game is still in it
        e1 = self.results()[0]
        self.assertEqual(e1[:6], b"\xe1" + struct.pack("<I", 2) + b"\x09")
        self.assertEqual(struct.unpack_from("<I", e1, 6)[0], AID)
        self.assertEqual([struct.unpack_from("<I", e1, 10 + o)[0] for o in (0x1A, 0x26, 0x32)], [102, 0, 102])
        self.assertEqual(self.st["gp"], 1102)
        self.assertIn(lf.TUTORIAL_CHALLENGE, self.st["challenges"]["done"])
        self.assertIn(b"wallet", self.pushed)
        self.assertEqual(lf.tutorial_answer(Session, b"\x22\x03"), [b"\x22\x00"])
        self.pushed.clear()
        self.play()                                                              # again: the page, no GP
        self.assertEqual(lf.tutorial_answer(Session, b"\x22\x02"), [])
        self.assertEqual(struct.unpack_from("<I", self.results()[0], 10 + 0x1A)[0], 0)
        self.assertEqual(self.st["gp"], 1102)

    def test_only_what_this_server_started(self):
        self.assertEqual(lf.tutorial_answer(Session, b"\x22\x02"), [])
        self.assertEqual((self.pushed, self.st["gp"]), ([], 1000))

    def test_late_results_are_left_out(self):
        self.play()
        with mock.patch.object(lf, "TUTORIAL_RESULTS_S", -1.0):
            lf.tutorial_answer(Session, b"\x22\x02")
        self.assertEqual((self.results(), self.st["gp"]), ([], 1102))

    def test_off_as_before(self):
        self.play()
        self.settings = {"tutorial_replay": True}
        self.assertEqual(lf.tutorial_answer(Session, b"\x22\x02"), [b"\x22\x00"])
        self.assertEqual((self.results(), self.st["gp"]), ([], 1000))
        self.assertIn(lf.TUTORIAL_CHALLENGE, self.st["challenges"]["done"])

    def test_left_by_the_menu_or_an_older_game(self):
        self.play()
        self.assertEqual(lf.tutorial_answer(Session, b"\x22\x03"), [b"\x22\x00"])
        self.assertNotIn(lf.TUTORIAL_CHALLENGE, self.st["challenges"]["done"])
        self.settings["tutorial_clear_after"] = 200
        self.play()
        lf._TUTORIAL_LOADED[AID] = time.monotonic() - 190
        lf.tutorial_answer(Session, b"\x22\x03")
        self.assertNotIn(lf.TUTORIAL_CHALLENGE, self.st["challenges"]["done"])
        self.play()
        lf._TUTORIAL_LOADED[AID] = time.monotonic() - 220
        self.assertEqual(lf.tutorial_answer(Session, b"\x22\x03"), [b"\x22\x00"])
        self.assertIn(lf.TUTORIAL_CHALLENGE, self.st["challenges"]["done"])
        self.assertEqual(self.results(), [])

    def test_the_command(self):
        out = lf.tutorial_lines(Session)
        self.assertEqual(out[:2], [b"\x4c\x01\x00", b"\x22\x01"])
        self.assertIn(str(AID), lf._load_json(lf.TUTORIAL_PATH, {}))                 # an older game: at the next login
        lf.tutorial_loading(Session)
        lf.tutorial_answer(Session, b"\x22\x03")
        self.assertNotIn(str(AID), lf._load_json(lf.TUTORIAL_PATH, {}))              # played: not once more
        self.settings.pop("tutorial_menu")
        self.assertEqual([m[:1] for m in lf.tutorial_lines(Session)].count(b"\x22"), 0)


class EasyBots(unittest.TestCase):
    def test_the_file_aim(self):
        with mock.patch.dict(bots._STATE, {"modifier": "bot_easy", "easy_bots_by_file": True}):
            mods, bot, d = bots._easy_mods(), {}, {"hit": 0.18}
            hit = lambda dist, t: round(bots._npc_mod_diff(bot, d, mods, 1, dist, t)["hit"], 3)   # noqa: E731
            self.assertEqual([hit(1500, 10.0), hit(1500, 10.75), hit(1500, 12.0), hit(300, 12.0)], [0.05, 0.125, 0.2, 0.5])
            bots._STATE["modifier"] = "bot_normal"
            self.assertIsNone(bots._easy_mods())
            bots._STATE.update(modifier="bot_easy", easy_bots_by_file=False)
            self.assertIsNone(bots._easy_mods())


if __name__ == "__main__":
    unittest.main()
