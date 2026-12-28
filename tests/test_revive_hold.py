# SPDX-License-Identifier: AGPL-3.0-only
"""Reviving by holding F: CharacterResurrection 8D
01/02/03 from the reviver's game, echoed to everyone (the "Reviving" bar,
the kill feed's revive line); see login_flow's REVIVE_* notes."""

from pathlib import Path
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import login_flow  # noqa: E402
from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
from test_knock_down import KnockDown, A, B, ENEMY  # noqa: E402

bots = login_flow.bots
IA, IB, IE = 31, 32, 33                      # the account ids: what the game's own 8D 01/02/03 carry (from the server: entities)


def standing_up(msgs, frame_between: bool) -> bool:
    """What the knocked player's own game makes of these messages (0x140313a10, 0x14030ef40, 0x1400c7b70, 0x1400cede0):
    True = up, in first person."""
    flags, state, camera = 2, 0x40, 7                                  # knocked, lying, third person

    def frame():
        nonlocal flags, state, camera
        if flags & 0x10:
            flags, state = (flags & ~0x10) | 0x20, 0x42
        if state != 0x40 and flags & 0x20:
            flags, camera = flags & ~0x20, 0
    for m in msgs:
        if m[:1] == b"\xb9" and m[5] == 5:
            flags = 0                                                 # set up anew; the lying state is kept
        elif m[:2] == b"\x8d\x01":
            flags = (flags & ~2) | 0x10
        if frame_between:
            frame()
    frame()
    return state != 0x40 and camera == 0


class ReviveHold(KnockDown):
    def setUp(self):
        super().setUp()
        self.sb, self.sa, self.se = object(), object(), object()
        who = {self.sb: self.b, self.sa: self.a, self.se: self.e}
        pt = mock.patch.object(login_flow, "_player_of", lambda s: who.get(s))
        pt.start()
        self.patches.append(pt)
        self.hit(self.a)
        bots._PLAYERS[B]["pos"] = [100.0, 0.0, 50.0]
        self.sent.clear()

    def send(self, s, sub, *ids):
        return login_flow.respawn_request(s, b"\x8d" + bytes([sub]) + struct.pack("<%dI" % len(ids), *ids))

    # (the parent's tests run here too, with A already knocked; skip them)
    def run(self, result=None):
        if not self._testMethodName.startswith("test_hold"):
            return None
        return super().run(result)

    def test_hold_as_the_real_game_sends_it(self):
        """The bytes of a real hold on a knocked bot (Dec 23, our own test): the ids are account ids, a first 8D 01 comes right
        behind the 8D 02, the full hold's 3.0 s later, and 8D 03 when the key is let go."""
        self.settings["knock_stand_revive"] = False
        self.b.account_id = 2
        bot = bots._STATE["bots"][990] = {"id": bytes.fromhex("5fc10500"), "hp": 100.0, "max_hp": 100.0, "team": 1, "pos": [100.0, 0.0, 199.0],
                                          "knocked": {"t": 0.0, "by": ENEMY, "weapon": 1}}
        t = time.monotonic()
        for at, raw in ((0.0, "8d02020000005fc10500"), (0.001, "8d015fc10500"), (3.001, "8d015fc10500"), (4.03, "8d03020000005fc10500")):
            self.assertEqual(at < 4.0, bool(bot["knocked"]))
            with mock.patch.object(login_flow.time, "monotonic", lambda: t + at):
                login_flow.respawn_request(self.sb, bytes.fromhex(raw))
        self.assertIsNone(bot["knocked"])
        self.assertEqual(self.sent[0], b"\x8d\x02" + struct.pack("<II", B, 990))
        self.assertEqual({bots.revived_msg(990, bot["hp"]), b"\x8d\x01" + struct.pack("<II", B, 990)}, set(self.sent[1:]))
        self.assertTrue(bots._PLAYERS[A]["knocked"])                  # the other one down beside them stays down

    def test_hold_in_search_and_destroy_hardcore(self):
        """The same bytes in Search and Destroy Hardcore (60), whose lab runs hung on our own test's own key, not on the mode."""
        self.settings["knock_stand_revive"] = False
        self.b.account_id = 2
        self.settings["knock_down_modes"] = [60]
        for p in (self.a, self.b, self.e):
            login_flow._match_mode[p.launch_id] = 60
        bot = bots._STATE["bots"][990] = {"id": bytes.fromhex("5fc10500"), "hp": 100.0, "max_hp": 100.0, "team": 1, "pos": [100.0, 0.0, 199.0],
                                          "knocked": {"t": 0.0, "by": ENEMY, "weapon": 1}}
        t = time.monotonic()
        for at, raw in ((0.0, "8d02020000005fc10500"), (0.001, "8d015fc10500"), (3.001, "8d015fc10500"), (4.03, "8d03020000005fc10500")):
            self.assertEqual(at < 4.0, bool(bot["knocked"]))
            with mock.patch.object(login_flow.time, "monotonic", lambda: t + at):
                login_flow.respawn_request(self.sb, bytes.fromhex(raw))
        self.assertIsNone(bot["knocked"])
        self.assertEqual(self.sent[0], b"\x8d\x02" + struct.pack("<II", B, 990))
        self.assertEqual({bots.revived_msg(990, bot["hp"]), b"\x8d\x01" + struct.pack("<II", B, 990)}, set(self.sent[1:]))
        self.assertTrue(bots._PLAYERS[A]["knocked"])                  # the other one down beside them stays down

    def test_hold_start_echoes_the_bar(self):
        self.assertEqual(self.send(self.sb, 2, IB, IA), [])
        self.assertEqual(self.sent, [b"\x8d\x02" + struct.pack("<II", B, A)])
        self.assertIn(B, bots._PLAYERS[A]["knocked"]["holds"])

    def test_hold_stop_closes_the_bar(self):
        self.send(self.sb, 2, IB, IA)
        self.send(self.sb, 3, IB, IA)
        self.assertEqual(self.sent[-1], b"\x8d\x03" + struct.pack("<II", B, A))
        self.assertNotIn(B, bots._PLAYERS[A]["knocked"]["holds"])
        self.send(self.sb, 3, IB, IA)                                   # nothing open: nothing sent
        self.assertEqual(len(self.sent), 2)

    def test_hold_done_revives_with_the_line(self):
        t = time.monotonic()
        with mock.patch.object(login_flow.time, "monotonic", lambda: t):
            self.send(self.sb, 2, IB, IA)
        with mock.patch.object(login_flow.time, "monotonic", lambda: t + 3.0):
            self.send(self.sb, 1, IA)
        self.assertIn(b"\x8d\x01" + struct.pack("<II", B, A), self.sent)
        self.assertEqual(self.sent[-1], bots.revived_msg(A, 30.0))
        self.assertFalse(bots._PLAYERS[A].get("knocked"))
        self.assertAlmostEqual(bots._PLAYERS[A]["hp"], 30.0)

    def test_hold_done_too_early_or_without_start_is_ignored(self):
        self.send(self.sb, 1, IA)                                     # no start
        t = time.monotonic()
        with mock.patch.object(login_flow.time, "monotonic", lambda: t):
            self.send(self.sb, 2, IB, IA)
        with mock.patch.object(login_flow.time, "monotonic", lambda: t + 1.0):
            self.send(self.sb, 1, IA)
        self.assertTrue(bots._PLAYERS[A]["knocked"])
        self.assertNotIn(bots.revived_msg(A, 30.0), self.sent)

    def test_hold_rules(self):
        self.send(self.se, 2, IE, IA)                               # an enemy
        self.send(self.sb, 2, IE, IA)                               # someone else's id
        bots._PLAYERS[B]["pos"] = [2000.0, 0.0, 0.0]
        self.send(self.sb, 2, IB, IA)                                   # too far
        self.assertEqual(self.sent, [])
        self.send(self.sb, 2, IB, IB)                                   # not knocked / self
        self.assertEqual(self.sent, [])

    def test_hold_respawn_sub_0_still_respawns(self):
        with mock.patch.object(bots, "request_respawn", lambda e: self.sent.append(("respawn", e))):
            self.b.launch_id = self.b.launch_id
            s = type("S", (), {"launch_id": self.b.launch_id})()
            login_flow.respawn_request(s, b"\x8d\x00")
        self.assertIn(("respawn", B), self.sent)

    def test_hold_bleed_out_closes_open_bars(self):
        self.send(self.sb, 2, IB, IA)
        bots._PLAYERS[B]["pos"] = [5000.0, 0.0, 0.0]                  # walked off: no stand revive
        t = time.monotonic()
        for i in range(40):
            login_flow._knock_tick(t + i)
            if bots._PLAYERS[A].get("dead"):
                break
        self.assertTrue(bots._PLAYERS[A]["dead"])
        self.assertIn(b"\x8d\x03" + struct.pack("<II", B, A), self.sent)

    def test_hold_stand_revive_also_sends_the_line(self):
        t = time.monotonic()
        login_flow._knock_tick(t)
        login_flow._knock_tick(t + 3.2)
        self.assertIn(b"\x8d\x01" + struct.pack("<II", B, A), self.sent)
        self.assertLess(self.sent.index(b"\x8d\x01" + struct.pack("<II", B, A)),
                        self.sent.index(bots.revived_msg(A, 30.0)))

    def test_hold_stands_up_whatever_the_frames(self):
        """"revive_stand_up": kind 5 first, then 8D 01, so the player gets up in first person, in one frame or two."""
        def revive():
            bots._PLAYERS[A]["knocked"] = {"t": 0.0, "by": ENEMY, "weapon": 1}
            return login_flow._knock_revive(A, bots._PLAYERS[A], B)
        old = revive()
        self.assertFalse(standing_up(old, False))                      # both in one frame: wiped, still lying
        self.settings["revive_stand_up"] = True
        new = revive()
        self.assertEqual(new, [bots.revived_msg(A, 30.0), b"\x8d\x01" + struct.pack("<II", B, A)])
        self.assertEqual([standing_up(new, f) for f in (False, True)], [True, True])

    def test_hold_stand_revive_off_needs_the_hold(self):
        self.settings["knock_stand_revive"] = False
        t = time.monotonic()
        login_flow._knock_tick(t)
        login_flow._knock_tick(t + 3.2)
        self.assertTrue(bots._PLAYERS[A]["knocked"])

    def test_hold_nor_stand_by_someone_knocked_themselves(self):
        bots._PLAYERS[B]["knocked"] = {"t": 0.0, "by": ENEMY, "weapon": 5, "revive": {}, "sent": 0.0}
        self.assertEqual(login_flow._knock_revivers(A, bots._PLAYERS[A], bots._PLAYERS[A]["team"]), [])
        self.send(self.sb, 2, IB, IA)
        self.send(self.sb, 1, IA)
        self.assertEqual(self.sent, [])
        self.assertTrue(bots._PLAYERS[A]["knocked"])

    def test_hold_setting_off(self):
        self.settings["knock_revive_hold"] = False
        self.send(self.sb, 2, IB, IA)
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
