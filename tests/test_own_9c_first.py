# SPDX-License-Identifier: AGPL-3.0-only
"""After a change of weapon the player's own 9c goes before the 85 echo
(Nov 5). Official: 9c first, the 85 ~14 ms later
(11,973 of 14,239 switches in 200 recordings)."""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402


class Me:
    entity = 0x2C01
    launch_id = b"\x05" * 16


class OwnNineCFirst(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        self.me = Me()
        for name, value in (("_player_of", lambda session: self.me),
                            ("match_settings", lambda: dict(self.settings)),
                            ("_ammo_tracking", lambda: True),
                            ("ammo_weapon_change", lambda ent, slot: None)):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        self.addCleanup(setattr, bots, "ammo_sync", bots.ammo_sync)
        bots.ammo_sync = lambda ent, slot: [b"\x9c" + struct.pack("<I", ent) + bytes([slot])]

    def test_9c_then_85(self):
        out = lf.own_weapon_echo(object(), b"\x85\x01\x00")
        self.assertEqual([m[0] for m in out], [0x9C, 0x85])
        self.assertEqual(out[1], b"\x85" + struct.pack("<I", Me.entity) + b"\x01\x00")

    def test_switch(self):
        self.settings["own_9c_first"] = False
        out = lf.own_weapon_echo(object(), b"\x85\x01\x00")
        self.assertEqual([m[0] for m in out], [0x85, 0x9C])


    def test_a_carrier_call_holds_the_switch_back_to_any_slot(self):
        """Nov 10, a player: with the secondary out the
        switch back after an Orca call is 85 01; its echo has to wait for the
        call's d1 too, as 85 00's did."""
        from sightline_dev import drones
        held = []
        self.addCleanup(setattr, drones, "hold_own_echo", drones.hold_own_echo)
        drones.hold_own_echo = lambda ent, msgs: held.append(msgs) or True
        self.assertEqual(lf.own_weapon_echo(object(), b"\x85\x01\x00"), [])
        self.assertEqual(len(held), 1)
        self.settings["carrier_echo_any_slot"] = False
        self.assertTrue(lf.own_weapon_echo(object(), b"\x85\x01\x00"))
        self.assertEqual(lf.own_weapon_echo(object(), b"\x85\x00\x00"), [])

    def test_grenade_slot_without_9c_when_off(self):
        """Dec 4 (the owner): the official server sent no own 9c when a grenade or tactical was taken out."""
        lf._ammo_pending.discard(Me.launch_id)
        self.settings["own_9c_throwables"] = False
        self.assertEqual([m[0] for m in lf.own_weapon_echo(object(), b"\x85\x02\x00")], [0x85])
        self.assertEqual([m[0] for m in lf.own_weapon_echo(object(), b"\x85\x03\x00")], [0x85])
        self.assertEqual([m[0] for m in lf.own_weapon_echo(object(), b"\x85\x00\x00")], [0x9C, 0x85])

    def test_the_recording_gets_the_9c_the_game_does_not_act_on(self):
        """Dec 23: the Highlight plays a throw only with the count before the switch; "own_9c_throwables_replay"."""
        lf._ammo_pending.discard(Me.launch_id)
        self.settings.update(own_9c_throwables=False, own_9c_throwables_replay=True)
        for slot in (2, 3):
            out = lf.own_weapon_echo(object(), bytes([0x85, slot, 0]))
            self.assertEqual([(m[0], getattr(m, "frame_flags", 0)) for m in out], [(0x9C, lf.RECORD_ONLY), (0x85, 0)])
            self.assertEqual(out[0], b"\x9c" + struct.pack("<I", Me.entity) + bytes([slot]))
        out = lf.own_weapon_echo(object(), b"\x85\x00\x00")                       # a gun's stays live
        self.assertEqual([(m[0], getattr(m, "frame_flags", 0)) for m in out], [(0x9C, 0), (0x85, 0)])
        lf._ammo_pending.add(Me.launch_id)                                          # and so does a respawn's first
        self.addCleanup(lf._ammo_pending.discard, Me.launch_id)
        out = lf.own_weapon_echo(object(), b"\x85\x02\x00")
        self.assertEqual([(m[0], getattr(m, "frame_flags", 0)) for m in out], [(0x9C, 0), (0x85, 0)])

    def test_grenade_slot_with_9c_by_default(self):
        lf._ammo_pending.discard(Me.launch_id)
        self.assertEqual([m[0] for m in lf.own_weapon_echo(object(), b"\x85\x02\x00")], [0x9C, 0x85])

    def test_after_a_respawn_the_first_one_still_gets_it(self):
        self.settings["own_9c_throwables"] = False
        lf._ammo_pending.add(Me.launch_id)
        self.addCleanup(lf._ammo_pending.discard, Me.launch_id)
        self.assertEqual([m[0] for m in lf.own_weapon_echo(object(), b"\x85\x02\x00")], [0x9C, 0x85])


if __name__ == "__main__":
    unittest.main()
