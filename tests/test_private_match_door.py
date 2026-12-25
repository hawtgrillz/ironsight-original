# SPDX-License-Identifier: AGPL-3.0-only
"""A custom room's match takes the people of its room only (Dec 24, security audit: the password was asked for the room, not here)."""
import os
import sys
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class Door(unittest.TestCase):
    def setUp(self):
        self.ms, self.log = {}, []
        now = time.monotonic()
        self.room = {"id": 5, "status": lf.custom_rooms.STATUS_PLAYING, "members": {1: {}, 2: {}}}
        host = types.SimpleNamespace(launch_id=b"1" * 16, account_id=1, entity=1025, team=1, session=None)
        for obj, name, fn in ((lf, "match_settings", lambda: self.ms), (lf, "rooms_on", lambda: True), (lf, "_match_over", lambda: False),
                              (lf.custom_rooms, "get", lambda rid: self.room if rid == 5 else None),
                              (lf, "_log_event", lambda ev, **kw: self.log.append((ev, kw.get("account")))),
                              (lf.matchstate, "MATCH", lf.matchstate.Match(players={host.launch_id: host}))):
            p = mock.patch.object(obj, name, fn)
            p.start()
            self.addCleanup(p.stop)
        for d, new in ((lf._ROOM_MATCH, {"room": 5, "members": [1, 2], "at": now - 300.0}), (lf._COMING, {})):
            p = mock.patch.dict(d, new, clear=True)
            p.start()
            self.addCleanup(p.stop)

    def may(self, aid, launch=None):
        return lf._may_enter(types.SimpleNamespace(launch_id=launch or bytes([aid]) * 16, account_id=aid))

    def test_a_stranger_stays_out(self):
        self.assertFalse(self.may(9))
        self.assertEqual(self.log, [("private_match_refused", 9)])

    def test_the_rooms_people_come_in(self):
        self.assertTrue(self.may(1, b"1" * 16))                       # in it already
        self.assertTrue(self.may(2))
        self.room["members"][3] = {}                                  # joined the room later ...
        self.assertTrue(self.may(3))
        del self.room["members"][3], self.room["members"][2]          # ... and is back after a crash took them out of the room
        self.assertTrue(self.may(3, b"new launch 3 ..."))
        self.assertTrue(self.may(2, b"new launch 2 ..."))
        self.assertEqual(self.log, [])

    def test_whom_the_server_sent(self):
        lf._COMING[9] = time.monotonic()
        self.assertTrue(self.may(9))
        lf._COMING[9] = lf._ROOM_MATCH["at"] - lf.SENT_BEFORE_ROOM_S - 1.0      # long before this match: for another one
        self.assertFalse(self.may(9))

    def test_open_matches_and_off(self):
        self.ms = {"private_match_door": False}
        self.assertTrue(self.may(9))
        self.ms = {}
        lf._ROOM_MATCH.clear()                                        # Quick Play
        self.assertTrue(self.may(9))
        self.assertEqual(self.log, [])


if __name__ == "__main__":
    unittest.main()
