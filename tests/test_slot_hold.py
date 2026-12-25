# SPDX-License-Identifier: AGPL-3.0-only
"""Second report (Nov 18): after a seven-player
Team Deathmatch ended on worker 1, one of its players searched Hide and Seek
and took the worker; the six who searched Team Deathmatch again waited in
their rooms for a slot, four of them a full minute. Also a search that
waited 24 s for this process's ended match while a worker's Team Deathmatch
had room, and the wait line cut off at 127 characters.

login_flow._worker_held / _worker_over_status / _worker_match_to_join /
_server_lines / _other_mode_wait_text."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402

TDM, HIDE, SNIPER = 1, 14, 61


class Router:
    def __init__(self):
        self.st = {}

    def ready(self):
        return sorted(self.st.items())


def ended(mode=TDM, n=6, over_s=8.0):
    return {"mode": None, "map": 1001, "over": True, "active": 0, "players": [],
            "over_s": over_s, "results": {"mode": mode, "n": n}}


def playing(mode, n, map_id=1025):
    return {"mode": mode, "map": map_id, "over": False, "active": n, "players": []}


class Base(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        self.router = Router()
        for name, value in (("match_settings", lambda: dict(self.settings)),
                            ("_router", lambda: self.router),
                            ("_party_placement", lambda aid, mode: (False, None)),
                            ("_p0_match", lambda launch, aid: (True, SNIPER)),
                            ("_private_match_here", lambda launch: False),
                            ("_match_full", lambda launch, aid: 0)):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        saved = dict(lf._WORKER_RESERVED)
        self.addCleanup(lambda: (lf._WORKER_RESERVED.clear(), lf._WORKER_RESERVED.update(saved)))
        lf._WORKER_RESERVED.clear()
        saved_seen = dict(lf._WORKER_OVER_SEEN)
        self.addCleanup(lambda: (lf._WORKER_OVER_SEEN.clear(), lf._WORKER_OVER_SEEN.update(saved_seen)))
        lf._WORKER_OVER_SEEN.clear()


class Held(Base):
    def test_kept_for_its_players_mode(self):
        self.assertTrue(lf._worker_held(ended(TDM), HIDE))
        self.assertFalse(lf._worker_held(ended(TDM), TDM))

    def test_not_kept_after_the_hold(self):
        self.assertFalse(lf._worker_held(ended(TDM, over_s=31.0), HIDE))

    def test_not_kept_for_one_player(self):
        self.assertFalse(lf._worker_held(ended(TDM, n=1), HIDE))

    def test_not_kept_without_results_or_while_playing(self):
        st = ended(TDM)
        del st["results"]
        self.assertFalse(lf._worker_held(st, HIDE))
        self.assertFalse(lf._worker_held(playing(TDM, 6), HIDE))
        self.assertFalse(lf._worker_held({}, HIDE))
        self.assertFalse(lf._worker_held(None, HIDE))

    def test_setting_turns_it_off(self):
        self.settings["worker_after_end_hold_seconds"] = 0
        self.assertFalse(lf._worker_held(ended(TDM), HIDE))
        self.settings["worker_after_end_hold_seconds"] = "x"
        self.assertTrue(lf._worker_held(ended(TDM), HIDE))


class Pick(Base):
    def test_another_mode_waits_for_the_held_worker(self):
        self.router.st = {1: ended(TDM), 2: playing(2, 2, 1024), 3: playing(18, 1, 1005)}
        self.assertIsNone(lf._worker_for(b"h" * 8, 228, HIDE))

    def test_its_players_get_it(self):
        self.router.st = {1: ended(TDM), 2: playing(2, 2, 1024), 3: playing(18, 1, 1005)}
        self.assertEqual(lf._worker_for(b"t" * 8, 327, TDM), (1, None))

    def test_another_free_worker_is_used_first(self):
        self.router.st = {1: ended(TDM), 2: ended(TDM, n=0, over_s=200.0), 3: playing(18, 1, 1005)}
        self.router.st[2]["results"] = {}
        self.assertEqual(lf._worker_for(b"h" * 8, 228, HIDE), (2, None))

    def test_after_the_hold_anyone_gets_it(self):
        self.router.st = {1: ended(TDM, over_s=45.0), 2: playing(2, 2, 1024)}
        self.assertEqual(lf._worker_for(b"h" * 8, 228, HIDE), (1, None))


class JoinInsteadOfWaiting(Base):
    def setUp(self):
        super().setUp()
        lf._p0_match = lambda launch, aid: (False, None)        # this process's match is over

    def test_a_worker_match_of_this_mode_with_room(self):
        self.router.st = {1: playing(TDM, 7, 1001)}
        self.assertTrue(lf._worker_match_to_join(b"x" * 8, 228, TDM))

    def test_none_of_this_mode(self):
        self.router.st = {1: playing(HIDE, 2, 1016)}
        self.assertFalse(lf._worker_match_to_join(b"x" * 8, 228, TDM))

    def test_full(self):
        self.router.st = {1: playing(TDM, 12, 1001)}
        self.assertFalse(lf._worker_match_to_join(b"x" * 8, 228, TDM))

    def test_setting_off(self):
        self.router.st = {1: playing(TDM, 7, 1001)}
        self.settings["after_end_join_worker"] = False
        self.assertFalse(lf._worker_match_to_join(b"x" * 8, 228, TDM))


class OverStatus(unittest.TestCase):
    def setUp(self):
        saved = dict(lf._WORKER_OVER_AT)
        self.addCleanup(lambda: (lf._WORKER_OVER_AT.clear(), lf._WORKER_OVER_AT.update(saved)))
        lf._WORKER_OVER_AT.clear()

    def test_counts_from_the_first_decided_status(self):
        st = {}
        lf._worker_over_status(st, True)
        self.assertLess(st["over_s"], 1.0)
        lf._WORKER_OVER_AT["at"] -= 12
        st = {}
        lf._worker_over_status(st, True)
        self.assertGreaterEqual(st["over_s"], 12.0)
        lf._worker_over_status({}, False)
        self.assertNotIn("at", lf._WORKER_OVER_AT)


class Lines(unittest.TestCase):
    def test_split_keeps_every_word_within_the_limit(self):
        text = lf._other_mode_wait_text(SNIPER, TDM)
        lines = lf._split_chat_text(text)
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(len(x) <= lf.SERVER_LINE_MAX for x in lines))
        self.assertEqual(" ".join(lines).split(), text.split())

    def test_short_text_is_one_line(self):
        self.assertEqual(lf._split_chat_text("Hello there. Bye."), ["Hello there. Bye."])

    def test_long_word(self):
        lines = lf._split_chat_text("x" * 300)
        self.assertEqual([len(x) for x in lines], [127, 127, 46])

    def test_no_match_match(self):
        text = lf._other_mode_wait_text(SNIPER, TDM)
        self.assertNotIn("Match match", text)
        self.assertTrue(text.startswith("A Team Sniper Match is on"))
        self.assertIn("Your Team Deathmatch starts", text)
        self.assertNotIn("leave the room", text)

    def test_server_lines_are_chat_messages(self):
        out = lf._server_lines(lf._other_mode_wait_text(SNIPER, TDM))
        self.assertGreater(len(out), 1)
        self.assertTrue(all(m[:1] == b"\x2b" for m in out))

    def test_no_server_line_is_cut(self):
        # every plain-text _server_line call fits in a chat line
        import ast
        tree = ast.parse(Path(lf.__file__).read_text(encoding="utf-8"))
        long = []
        for n in ast.walk(tree):
            if (isinstance(n, ast.Call) and getattr(n.func, "id", None) == "_server_line" and n.args
                    and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)
                    and len(n.args[0].value) > lf.SERVER_LINE_MAX):
                long.append(n.lineno)
        self.assertEqual(long, [])
        for name in ("UDP_SILENT_LINE", "UDP_NEVER_LINE", "SLOT_WAIT_GAVE_UP_LINE", "AFTER_END_WAIT_LINE"):
            self.assertTrue(all(len(x) <= lf.SERVER_LINE_MAX for x in lf._split_chat_text(getattr(lf, name))))


if __name__ == "__main__":
    unittest.main()
