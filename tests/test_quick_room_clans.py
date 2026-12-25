# SPDX-License-Identifier: AGPL-3.0-only
"""Quick Play's lists carry the players' clan tags (Nov 15; only the custom rooms'
lists sent them) and, before the match starts, their own levels."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


def records(msg):
    """(name, clan, team, state, level) of every record in a 3d UserList."""
    out, i = [], 1
    while i < len(msg):
        n = msg[i]                                  # u8 byte count, UTF-16 (login_flow._wstr)
        name = msg[i + 1:i + 1 + n].decode("utf-16-le")
        i += 1 + n
        n = msg[i]
        clan = msg[i + 1:i + 1 + n].decode("utf-16-le")
        i += 1 + n
        team, state, level = struct.unpack_from("<BBH", msg, i)
        i += 4 + 1 + 11
        out.append((name, clan, team, state, level))
    return out


class QuickRoomClans(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        for p in (mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(lf, "_clan_tag_for_match", lambda aid: {71: "player-c3a165", 72: ""}.get(aid, "")),
                  mock.patch.object(lf, "_level_of", lambda aid: {71: 52, 72: 67}.get(aid, 1)),
                  mock.patch.dict(lf._account_handle, {71: "player-a40d08", 72: "-.x.-"})):
            p.start()
            self.addCleanup(p.stop)

    def test_the_waiting_list(self):
        msg = lf.room_users("player-a40d08", ["player-a40d08", "-.x.-", "nobody"], 1)[0]
        recs = records(msg)
        self.assertEqual(recs[0][:2] + recs[0][4:], ("player-a40d08", "player-c3a165", 52))
        self.assertEqual(recs[1][:2] + recs[1][4:], ("-.x.-", "", 67))
        self.assertEqual(recs[2][:2] + recs[2][4:], ("nobody", "", 1))
        self.assertTrue(any(r[0].startswith("[BOT] ") and r[1] == "" for r in recs))
        self.settings["quick_room_clans"] = False
        recs = records(lf.room_users("player-a40d08", ["player-a40d08"], 1)[0])
        self.assertEqual(recs[0][1:2] + recs[0][4:], ("", 1))

    def test_a_match_under_way(self):
        entries = [("player-a40d08", 1, 2, 52, "player-c3a165"), ("[BOT] Noah", 0, 1, 1, ""),
                   ("Old", 0, 1, 9)]                                      # an older worker: four fields
        msg = lf._running_room_msgs("-.x.-", 72, 0, entries, "player-a40d08")[0]
        recs = records(msg)
        self.assertEqual([(r[0], r[1], r[4]) for r in recs],
                         [("-.x.-", "", 67), ("player-a40d08", "player-c3a165", 52), ("[BOT] Noah", "", 1), ("Old", "", 9)])


if __name__ == "__main__":
    unittest.main()
