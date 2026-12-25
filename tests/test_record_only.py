# SPDX-License-Identifier: AGPL-3.0-only
"""The owner's own b1 03 for an Observer / Orca / Metal Reaper goes in a
frame flagged 0x80: the game records it in its replay but doesn't apply it
(an applied one built a second copy of the drone, and a second d1)."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from ironsight_retail.protocol import encode_frame  # noqa: E402
from sightline_dev import drones  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402


class Sess:
    def __init__(self):
        self.pushed = []
        self.push = self.pushed.append


class P:
    launch_id = b"r" * 8
    account_id = 77
    entity = 0x501

    def __init__(self):
        self.session = Sess()


class RecordOnly(unittest.TestCase):
    def setUp(self):
        saved = lf.match_settings
        self.settings = {"owner_b1_delay_ms": 0}
        lf.match_settings = lambda: dict(self.settings)
        self.addCleanup(setattr, lf, "match_settings", saved)

    def test_the_owner_gets_it_record_only(self):
        p = P()
        b1 = b"\xb1\x03" + bytes(60)
        lf._owner_field_object_later(p, [b1])
        sent = p.session.pushed
        self.assertEqual(sent, [b1])
        self.assertEqual(getattr(sent[0], "frame_flags", 0), lf.RECORD_ONLY)
        self.assertEqual(encode_frame(sent[0], flags=sent[0].frame_flags)[:1], b"\x80")

    def test_it_can_be_switched_off(self):
        self.settings["owner_b1_record_only"] = False
        p = P()
        lf._owner_field_object_later(p, [b"\xb1\x03" + bytes(60)])
        self.assertEqual(getattr(p.session.pushed[0], "frame_flags", 0), 0)

    def test_only_the_listed_drones(self):
        # Nov 1: the Reaper (14) record-only, the Orca carrier (23)
        # applied, as the caller's game needs it to build the carrier
        self.settings["owner_b1_record_only"] = [7, 14]
        p = P()
        orca = b"\xb1\x03" + struct.pack("<H", 23) + bytes(58)
        reaper = b"\xb1\x03" + struct.pack("<H", 14) + bytes(58)
        lf._owner_field_object_later(p, [orca, reaper])
        sent = p.session.pushed
        self.assertEqual(sent, [orca, reaper])
        self.assertEqual(getattr(sent[0], "frame_flags", 0), 0)
        self.assertEqual(getattr(sent[1], "frame_flags", 0), lf.RECORD_ONLY)

    def test_an_empty_list_is_none(self):
        self.settings["owner_b1_record_only"] = []
        p = P()
        lf._owner_field_object_later(p, [b"\xb1\x03" + struct.pack("<H", 14) + bytes(58)])
        self.assertEqual(getattr(p.session.pushed[0], "frame_flags", 0), 0)

    def test_the_flag_survives_a_restamp(self):
        p = P()
        ae = lf.FramedPayload(b"\xae\x00" + bytes(40), 0x80)
        lf._push_tcp(p, [ae])
        self.assertEqual(p.session.pushed[0].frame_flags, 0x80)

    def test_the_lanes_frame_carries_the_flag(self):
        self.assertEqual(lf.lanes.encode_frame(lf.FramedPayload(b"\xb1\x03xy", 0x80), flags=0)[:1], b"\x80")
        self.assertEqual(lf.lanes.encode_frame(b"\xb1\x03xy", flags=0)[:1], b"\x00")

    def test_a_second_d1_is_noted(self):
        drones.reset()
        drones._OBJ[0x7101] = {"owner": 0x501, "slot": 0, "drone": 7, "called": True, "announced": True}
        d1 = b"\xd1" + struct.pack("<I", 0x7101) + bytes(60)
        self.assertEqual(drones.second_activation(0x501, d1), 7)
        self.assertIsNone(drones.second_activation(0x501, d1))       # noted once
        self.assertIsNone(drones.second_activation(0x502, d1))       # not the owner


class ReplayCopy(unittest.TestCase):
    """The drones whose b1 03 never goes to the owner get a
    record-only copy, so the end-of-match highlight has them."""

    def setUp(self):
        saved = lf.match_settings
        self.settings = {"owner_b1_replay_copy": True}
        lf.match_settings = lambda: dict(self.settings)
        self.addCleanup(setattr, lf, "match_settings", saved)

    def stalker(self):
        return b"\xb1\x03" + struct.pack("<H", drones.STALKER) + bytes(58)

    def test_off_sends_nothing(self):
        self.settings["owner_b1_replay_copy"] = False
        p = P()
        lf._owner_replay_copy(p, [self.stalker()])
        self.assertEqual(p.session.pushed, [])

    def test_on_sends_it_record_only(self):
        p = P()
        b1 = self.stalker()
        lf._owner_replay_copy(p, [b1, b"\xc9\x00" + bytes(8)])
        self.assertEqual(p.session.pushed, [b1])
        self.assertEqual(p.session.pushed[0].frame_flags, lf.RECORD_ONLY)
        self.assertEqual(lf.lanes.encode_frame(p.session.pushed[0], flags=0)[:1], b"\x80")

    def test_not_after_the_match(self):
        p = P()
        lf._finished.add(p.launch_id)
        self.addCleanup(lf._finished.discard, p.launch_id)
        lf._owner_replay_copy(p, [self.stalker()])
        self.assertEqual(p.session.pushed, [])

    def test_the_d1_path_sends_it(self):
        p = P()
        b1 = self.stalker()
        patches = [
            (lf, "_player_of", lambda s: p),
            (drones, "activated", lambda ent, payload: []),
            (drones, "announce_active", lambda ent, payload: [b1]),
            (drones, "owner_sees_field_object", lambda payload: False),
            (lf.matchstate.MATCH, "others", lambda launch: []),
        ]
        for obj, name, fn in patches:
            self.addCleanup(setattr, obj, name, getattr(obj, name))
            setattr(obj, name, fn)
        lf.drone_msg(p.session, b"\xd1" + struct.pack("<I", 0x7101) + bytes(60))
        copies = [m for m in p.session.pushed if getattr(m, "frame_flags", 0) == lf.RECORD_ONLY]
        self.assertEqual(copies, [b1])


if __name__ == "__main__":
    unittest.main()
