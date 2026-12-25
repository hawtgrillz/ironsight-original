# SPDX-License-Identifier: AGPL-3.0-only
"""A name twice in a room list (Nov 20, a player's loading screen: an empty
row at level 91 and a garbled one under "[BOT] Ava"). The game's record reader
(0x1401041A0) treats a name it already holds as an update and reads only the
clan, team, state and level of it, so every later record was read 12 bytes
off. The repeat is left out of the list now."""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402


def read_wstr(p, o, cap):
    n = p[o]
    return p[o + 1:o + 1 + min(n, cap)].decode("utf-16-le", "replace"), o + 1 + n


def client_rows(p):
    """The game's reading of a UserList body (0x1401046E0 -> 0x1401041A0)."""
    o, rows = 0, []
    while o < len(p):
        try:
            name, o = read_wstr(p, o, 0x22)
            held = next((r for r in rows if r["name"] == name), None)
            clan, o = read_wstr(p, o, 0x22)
            team, state, level = p[o], p[o + 1], struct.unpack_from("<H", p, o + 2)[0]
        except (IndexError, struct.error):
            break                                  # the message ran out mid-record
        o += 4
        if held is not None:
            held.update(clan=clan, team=team, level=level)      # an update: the record's tail isn't read
            continue
        _text, o = read_wstr(p, o, 0xC9)
        o += 11
        rows.append({"name": name, "clan": clan, "team": team, "level": level})
    return rows


ENTRIES = [("-player-455bea-", 0, 1, 152, "TestClanNames"), ("[BOT] Ava", 0, 1, 1, ""), ("[BOT] Mason", 1, 1, 1, ""),
           ("[BOT] Ava", 1, 1, 1, ""), ("[BOT] Noah", 0, 1, 1, ""), ("[BOT] Lucas", 1, 1, 1, "")]


class UniqueNames(unittest.TestCase):
    def setUp(self):
        for name in ("match_settings", "_log_event"):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
        self.settings = {}
        lf.match_settings = lambda: dict(self.settings)
        self.logs = []
        lf._log_event = lambda ev, **kw: self.logs.append((ev, kw))

    def rows(self):
        msgs = lf._running_room_msgs("Neko", 9, 1, ENTRIES, "-player-455bea-")
        self.assertEqual(msgs[0][:1], b"\x3d")
        return client_rows(msgs[0][1:])

    def test_the_old_list_went_wrong_after_the_repeat(self):
        self.settings["room_unique_names"] = False
        names = [r["name"] for r in self.rows()]
        self.assertNotIn("[BOT] Noah", names)
        self.assertIn("", names)

    def test_every_row_reads_right(self):
        rows = self.rows()
        self.assertEqual([r["name"] for r in rows],
                         ["Neko", "-player-455bea-", "[BOT] Ava", "[BOT] Mason", "[BOT] Noah", "[BOT] Lucas"])
        self.assertEqual(rows[1]["level"], 152)
        self.assertEqual(self.logs[-1], ("room_name_twice", {"dropped": 1}))

    def test_no_repeat_no_change(self):
        recs = [lf._room_user("A", 1, 1, 1), lf._room_user("B", 0, 1, 1)]
        self.assertEqual(lf._unique_room_names(recs), recs)
        self.assertEqual(self.logs, [])


if __name__ == "__main__":
    unittest.main()
