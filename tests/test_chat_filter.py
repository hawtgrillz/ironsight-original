# SPDX-License-Identifier: AGPL-3.0-only
"""Racial slurs in chat (Nov 21, the owner; their picks: warn, 1 h mute,
24 h mute + the admins told, strikes clear after 30 days). chat_filter.find, the Strikes ladder, and the game's chat:
a line with a slur never goes out, the sender is warned or muted; swearing and ordinary words are left alone."""
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import chat_filter as cf  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

BAD = ["nigger", "you n1gg3r", "N I G G A", "n.i.g.g.a lol", "niiiigggaaaa", "ni99a", "fuckin niggas", "chinks everywhere",
       "dirty spic", "ching chong", "kike", "you're a c00n", "ñigga", "nıgga", "porch monkey", "go away paki",
       "sandniggers", "wtfniggawtf", "n!gger", "niqqa", "gooks", "NIGGA", "n-i-g-g-a"]
GOOD = ["Nigeria is a country", "Niger river", "raccoon", "cocoon", "tycoon", "spice", "despicable", "conspicuous",
        "think", "gg ez", "fuck you", "shit team", "bhenchod", "chutiya", "bsdk", "noob", "niggling issue",
        "big gun", "night", "ninja", "I kinda", "bigger", "trigger happy", "Pakistan", "squad", "spicy",
        "negative", "nice gg", "n i c e", "good game guys", "can i gg", "gonna go now", "kick him", "snigger"]


class Find(unittest.TestCase):
    def test_slurs_are_found(self):
        for t in BAD:
            self.assertIsNotNone(cf.find(t), t)

    def test_swearing_and_ordinary_words_are_not(self):
        for t in GOOD:
            self.assertIsNone(cf.find(t), t)

    def test_extra_words(self):
        self.assertIsNone(cf.find("you are a zorp"))
        self.assertIsNotNone(cf.find("you are a zorp", extra=["zorp"]))

    def test_mute_words(self):
        self.assertEqual(cf.mute_words(3600), "1 hour")
        self.assertEqual(cf.mute_words(86400), "24 hours")
        self.assertEqual(cf.mute_words(600), "10 minutes")


class Ladder(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.s = cf.Strikes(os.path.join(self.dir.name, "s.json"))

    def tearDown(self):
        self.dir.cleanup()

    def test_warn_then_hour_then_day_and_flag(self):
        t = 1_000_000.0
        self.assertEqual(self.s.record("acct:1", t), (1, "warn", 0, False))
        self.assertEqual(self.s.muted("acct:1", t), 0)
        self.assertEqual(self.s.record("acct:1", t + 10), (2, "mute", 3600, False))
        self.assertAlmostEqual(self.s.muted("acct:1", t + 10), 3600, delta=1)
        self.assertEqual(self.s.record("acct:1", t + 20), (3, "mute", 86400, True))
        self.assertEqual(self.s.record("acct:1", t + 30)[3], True)
        self.assertEqual(self.s.count("acct:1", t + 30), 4)

    def test_strikes_clear_after_30_days_and_persist(self):
        t = 1_000_000.0
        self.s.record("acct:2", t)
        again = cf.Strikes(self.s.path)                 # read back from the file
        self.assertEqual(again.count("acct:2", t + 1), 1)
        self.assertEqual(again.record("acct:2", t + 31 * 86400)[0], 1)    # the old one no longer counts

    def test_mute_unmute(self):
        self.s.mute("acct:3", 120, now=0)
        self.assertGreater(self.s.muted("acct:3", now=60), 0)
        self.assertTrue(self.s.unmute("acct:3"))
        self.assertEqual(self.s.muted("acct:3", now=60), 0)
        self.assertFalse(self.s.unmute("acct:3"))


class S:
    def __init__(self, aid):
        self.account_id = aid
        self.launch_id = bytes([aid % 256]) * 16


class GameChat(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.saved = {k: getattr(lf, k) for k in ("match_settings", "_chat_strikes", "_log_event", "_channel_sessions")}
        self.settings = {}
        self.events = []
        lf.match_settings = lambda: dict(self.settings)
        lf._chat_strikes = cf.Strikes(os.path.join(self.dir.name, "strikes.json"))
        lf._log_event = lambda ev, **f: self.events.append((ev, f))
        lf._channel_sessions = lambda: []
        lf._chat_last.clear()

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(lf, k, v)
        self.dir.cleanup()

    def _say(self, sess, text):
        payload = b"\x2a" + bytes([0]) + lf._chat_wstr(text) + lf._chat_wstr("")
        lf._chat_last.clear()
        return lf.relay_chat(sess, payload, lambda s: "Tester")

    def _texts(self, out):
        got = []
        for m in out:
            try:
                got.append(m.decode("utf-16le", "ignore"))
            except Exception:
                pass
        return " ".join(got)

    def test_clean_chat_goes_out(self):
        out = self._say(S(7), "gg ez fuck this map")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0][0], 0x2B)          # the sender's own line: it went out
        self.assertEqual(self.events, [])

    def test_slur_blocked_warned_then_muted(self):
        me = S(8)
        out = self._say(me, "you n1gga")
        self.assertNotIn(0x2B, [m[0] for m in out if m[:1] == b"\x2b" and m[1] != 6])
        self.assertIn("warning", self._texts(out).lower())
        self.assertEqual(self.events[-1][0], "chat_slur")
        self.assertEqual(self.events[-1][1]["action"], "warn")
        out = self._say(me, "nigga")
        self.assertIn("1 hour", self._texts(out))
        out = self._say(me, "hello everyone")             # muted: even a clean line stays home
        self.assertIn("muted", self._texts(out).lower())
        self.assertEqual(len(self.events), 2)

    def test_off_with_the_setting(self):
        self.settings["chat_filter"] = False
        out = self._say(S(9), "nigga")
        self.assertEqual(len(out), 1)
        self.assertEqual(self.events, [])

    def test_admin_mute_unmute_strikes(self):
        saved = {k: getattr(lf, k) for k in ("chat_admin", "_account_id_by_handle", "_friend_name")}
        try:
            lf.chat_admin = lambda s, h=None: s.account_id == 1
            lf._account_id_by_handle = lambda n: 42 if n.lower() == "bad" else None
            lf._friend_name = lambda a: "Bad"
            self.assertIn("Only the admins", self._texts(lf.mod_lines(S(5), "!mute Bad")))
            self.assertIn("muted for 30 minutes", self._texts(lf.mod_lines(S(1), "!mute Bad 30")))
            self.assertGreater(lf._chat_strikes.muted("acct:42"), 0)
            self.assertIn("0 slur strike", self._texts(lf.mod_lines(S(1), "!strikes bad")))
            self.assertIn("can chat again", self._texts(lf.mod_lines(S(1), "!unmute Bad")))
            self.assertIn("no player called", self._texts(lf.mod_lines(S(1), "!unmute nobody")))
        finally:
            for k, v in saved.items():
                setattr(lf, k, v)

    def test_names(self):
        self.assertEqual(lf.name_problem("xXniggaXx"), "that name isn't allowed")
        self.assertIsNone(lf.name_problem("Raccoon_77"))


class OtherLanguages(unittest.TestCase):
    """(Dec 21) "Buenas tardes" got a player warned: words that are everyday words elsewhere."""
    def test_everyday_words_of_other_languages(self):
        from sightline_dev import chat_filter as cf
        for t in ("Buenas tardes", "boa tarde", "trop tard mdr", "je suis en retard", "en retard", "hola soy Kike", "on se voit plus tard",
                  "paki abot po", "hvilket fag er det", "d\u00e1rky pro v\u00e1s", "I love spices"):
            self.assertIsNone(cf.find(t), t)

    def test_still_found_as_a_slur(self):
        from sightline_dev import chat_filter as cf
        for t in ("you are a retard", "ur a fag", "dirty paki", "stop being a tard", "kys noob", "you darky"):
            self.assertIsNotNone(cf.find(t), t)


if __name__ == "__main__":
    unittest.main()
