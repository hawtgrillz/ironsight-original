# SPDX-License-Identifier: AGPL-3.0-only
"""A joiner never gets an id another character had in the match (Nov 15).

A player's Observatory replay: a player joined as 0x4d1 at 17.6 s and left
at 141.8 s; a player joined into the same slot at 154.3 s and was handed the
slot's id 0x4d1 again. On a player's screen they had no name and stood still on
their spawn while their kills counted. The official server never reused an id:
358 leaves and 1,296 AddPlayers in 125 recorded matches, every joiner's id
the next on the counter, and the 17 players who came back got a new one.
bots.fresh_join_entity gives the slot's id the first time in a match and a
counter id after that ("fresh_join_entity").
"""

from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import login_flow, matchstate  # noqa: E402
try:  # the round thread off while this module drives the match by hand
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

bots = login_flow.bots
REPLAY = Path(_REPLAY_17)
ENTER = bytes.fromhex("770000000000000000010000000000")


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class FreshJoinEntity(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        bots._PLAYERS.clear()
        bots._STATE["finished"] = False
        bots._STATE["score"] = {0: 0, 1: 0}
        self.handler = login_flow.make_login_handler(None)
        self.a = FakeSession(b"A" * 16, 1)
        self.b = FakeSession(b"B" * 16, 2)
        self.join(self.a)
        self.join(self.b)
        self.pb = matchstate.MATCH.by_launch(self.b.launch_id)

    def tearDown(self):
        matchstate.MATCH.players.clear()

    def join(self, s):
        login_flow._match_mode[s.launch_id] = 1          # Team Deathmatch
        self.addCleanup(login_flow._match_mode.pop, s.launch_id, None)
        return list(self.handler(s, Frame(0, ENTER)))

    def test_the_slots_own_id_the_first_time(self):
        self.assertEqual(self.pb.entity, matchstate.FIRST_ENTITY + 0x10 * self.pb.slot)

    def test_a_joiner_after_a_leaver_gets_a_new_id(self):
        old = self.pb.entity
        login_flow.leave_match(self.b)
        self.assertIsNone(matchstate.MATCH.by_launch(self.b.launch_id))
        self.a.pushed.clear()
        c = FakeSession(b"C" * 16, 3)
        out = self.join(c)
        pc = matchstate.MATCH.by_launch(c.launch_id)
        self.assertEqual(pc.slot, self.pb.slot)                 # the leaver's slot
        self.assertNotEqual(pc.entity, old)                     # not the leaver's id
        self.assertGreater(pc.entity, bots.ENTITY_BASE)
        enter = next(p for p in out if p[0] == 0x77)
        self.assertEqual(struct.unpack_from("<I", enter, 16)[0], pc.entity)
        adds = [p for p in self.a.pushed if p[0] == 0xAF]
        self.assertTrue(adds)
        self.assertTrue(all(struct.pack("<I", old) not in p for p in adds))
        self.assertTrue(any(struct.pack("<I", pc.entity) in p for p in adds))

    def test_a_player_coming_back_gets_a_new_id(self):
        old = self.pb.entity
        c = FakeSession(b"C" * 16, 2)                           # B's account, a new game launch
        self.join(c)
        pc = matchstate.MATCH.by_launch(c.launch_id)
        self.assertNotEqual(pc.entity, old)

    def test_a_new_match_starts_with_the_slots_ids(self):
        login_flow.leave_match(self.b)
        login_flow.leave_match(self.a)
        matchstate.MATCH.players.clear()
        self.join(self.a)
        pa = matchstate.MATCH.by_launch(self.a.launch_id)
        self.assertEqual(pa.entity, matchstate.FIRST_ENTITY + 0x10 * pa.slot)

    def test_setting_off_keeps_the_slots_id(self):
        old = self.pb.entity
        login_flow.leave_match(self.b)
        real = login_flow.match_settings

        def settings():
            s = dict(real())
            s["fresh_join_entity"] = False
            return s
        with mock.patch.object(login_flow, "match_settings", settings):
            c = FakeSession(b"C" * 16, 3)
            self.join(c)
        self.assertEqual(matchstate.MATCH.by_launch(c.launch_id).entity, old)


if __name__ == "__main__":
    unittest.main()
