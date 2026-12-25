# SPDX-License-Identifier: AGPL-3.0-only
"""Maps the game doesn't pair with a mode, on our servers (match_settings "more_mode_maps", Dec 23): off by default; in
the map vote and, by "!map <name>", in a room; six start points a side on the two Duel maps."""
import math
import struct
import unittest
from pathlib import Path
import sys
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import custom_rooms as cr, login_flow as lf  # noqa: E402
from test_room_join import A, B, Base, enter, start  # noqa: E402

GG = {1005, 1006, 1008, 1011, 1013, 1014, 1015, 1016, 1020}
PAIRS = {2: {1020}, 25: {1023, 1026}, 55: GG, 56: GG}


def chat(text):
    return b"\x00\x00" + lf._chat_wstr(text)


def lines(out):
    return [m for m in out if m[:1] == lf._server_line("x")[:1]]


def voted(mode, settings, rounds=60):
    with mock.patch.object(lf, "match_settings", lambda: dict(settings)):
        return {m for _ in range(rounds) for m in lf.vote_maps(mode, count=50)}


class Lists(unittest.TestCase):
    def test_off_by_default(self):
        for mode, maps in PAIRS.items():
            for settings in ({}, {"more_mode_maps": False}):
                self.assertFalse(voted(mode, settings) & maps, mode)

    def test_on_they_are_in_the_vote_beside_the_games_own(self):
        for mode, maps in PAIRS.items():
            on = voted(mode, {"more_mode_maps": True})
            follows = {1027} if mode == 56 else set()                   # Gun Deathmatch: all of Free For All's
            self.assertEqual(on, voted(mode, {}) | maps | follows, mode)

    def test_some_of_them(self):
        self.assertEqual(voted(55, {"more_mode_maps": {"55": [1006, 1021]}}) & GG, {1006})
        self.assertFalse(voted(56, {"more_mode_maps": {"55": [1006]}}) & GG)

    def test_other_modes_keep_their_lists(self):
        for mode in (1, 5, 14, 53, 61):
            self.assertEqual(voted(mode, {"more_mode_maps": True}), voted(mode, {}))

    def test_paloo_in_free_for_all_and_team_snipers_maps_need_no_setting(self):
        self.assertIn(1027, voted(2, {}))
        self.assertEqual(voted(61, {}), voted(1, {}))

    def test_the_server_has_what_each_pair_needs(self):
        for mode, maps in PAIRS.items():
            for m in maps:
                self.assertTrue(lf.map_fits_mode(mode, m), (mode, m))


class DuelStarts(unittest.TestCase):
    def test_six_a_side_apart_from_each_other(self):
        for m in lf.DUEL_MAP_IDS:
            sp = lf.map_spawns(m, 25)
            for side in ("team_a", "team_b"):
                pts = sp[side]
                self.assertEqual(len(pts), 6)
                self.assertGreater(min(math.dist(p, q) for i, p in enumerate(pts) for q in pts[:i]), 160)
            self.assertGreater(min(math.dist(p, q) for p in sp["team_a"] for q in sp["team_b"]), 3000)
            base = lf._bsn_spawns()[str(m)]["base"]
            self.assertEqual((sp["team_a"][0], sp["team_b"][0]), (base["1"][0], base["0"][0]))


class RoomMap(Base):
    settings = dict(Base.settings, more_mode_maps=True)

    def setUp(self):
        super().setUp()
        _out, self.room = self.make()
        lf.room_enter(self.s[B], enter(self.room["id"]), start, "Bravo")
        cr.update(A, mode=lf.GUNGAME)
        for s in self.s.values():
            s.got.clear()

    def say(self, aid, text):
        return lf.chat_command(self.s[aid], chat(text), lambda s: lf._account_handle[s.account_id])

    def test_the_master_picks_one_by_name(self):
        for name, m in (("!map cloud 9", 1005), ("!map Biolab", 1015), ("!map discovery", 1016), ("!map mart", 1006)):
            self.s[B].got.clear()
            out = self.say(A, name)
            self.assertEqual((cr.room_of(A)["map"], cr.room_of(A)["mode"]), (m, lf.GUNGAME))
            self.assertEqual(struct.unpack_from("<I", out[0], 3 + out[0][2] + 1)[0], m)
            self.assertTrue(lines(out))
            self.assertTrue(any(x[:1] == b"\x39" for x in self.s[B].got))

    def test_only_the_master_and_only_the_modes_maps(self):
        was = self.room["map"]
        self.say(B, "!map mart")
        self.say(A, "!map airport duel")
        self.assertEqual(cr.room_of(A)["map"], was)
        cr.update(A, mode=25)
        self.say(A, "!map airport duel")
        self.assertEqual(cr.room_of(A)["map"], 1026)
        cr.update(A, mode=2)
        self.say(A, "!map paloo")                                      # the game's Quick Play has it, its room menu not
        self.assertEqual((cr.room_of(A)["map"], cr.room_of(A)["mode"]), (1027, 2))

    def test_an_unknown_name_lists_them(self):
        self.settings = dict(self.settings, unused_maps=True)
        out = self.say(A, "!map nowhere")
        self.assertTrue(any("Cloud 9" in m.decode("utf-16-le", "ignore") or "Cloud 9".encode("utf-16-le") in m for m in out))

    def test_its_match_starts_there(self):
        self.say(A, "!map ironwork")
        lf.room_user_setting(self.s[B], b"\x3c\x01\x01")
        self.assertEqual(lf.room_start(self.s[A], start), [start(A)])
        self.assertEqual(self.maps[-1], 1008)
        self.say(A, "!map mart")                                       # not while it is on
        self.assertEqual(cr.room_of(A)["map"], 1008)

    def test_a_room_on_titan_stays_there_for_capture_the_flag(self):
        for was, now in ((1001, 1001), (1005, 1006)):                  # the game's room menu has Titan for it, not Cloud 9
            cr.update(A, mode=1, map=was)
            self.say(A, "!mode ctf")
            self.assertEqual((cr.room_of(A)["mode"], cr.room_of(A)["map"]), (53, now))

    def test_off_it_is_ordinary_chat(self):
        self.settings = dict(self.settings, more_mode_maps=False)
        self.say(A, "!map mart")
        self.assertEqual(cr.room_of(A)["map"], self.room["map"])


if __name__ == "__main__":
    unittest.main()
