# SPDX-License-Identifier: AGPL-3.0-only
"""A respawn into another loadout (Nov 21, a player 'Wrong emote played').

Official: a player who picked another loadout while dead came back with
ResurrectionChangeCharacter bc <u32 entity> <u8> <u8 loadout> <u8 loadout>
<block> (128 of 129), whose handler fills the game's F5-F7 emote keys from
that loadout; 8d (ours, always) leaves them as they were. match_settings
"respawn_class_bc".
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

bots = login_flow.bots
REPLAY = Path(_REPLAY_17)


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class RespawnClass(unittest.TestCase):
    def setUp(self):
        self.setUp_renamed()
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        bots._PLAYERS.clear()
        bots._STATE["finished"] = False
        self.handler = login_flow.make_login_handler(None)
        self.a = FakeSession(b"R" * 16, 3)
        login_flow._match_mode[self.a.launch_id] = 1
        list(self.handler(self.a, Frame(0, bytes.fromhex("770000000000000000030000000000"))))   # loadout 1
        self.p = matchstate.MATCH.by_launch(self.a.launch_id)

    def setUp_renamed(self):
        self._renamed = dict(bots._RENAMED)

    def tearDown(self):
        # the respawns renamed the player's entity (0x4b1 -> ...): later tests use 0x4b1 again
        bots._RENAMED.clear()
        bots._RENAMED.update(self._renamed)
        matchstate.MATCH.players.clear()
        bots._PLAYERS.clear()
        login_flow._set_active_loadout(3, 0)
        login_flow._LIFE_LO.pop(3, None)

    def _respawn(self, settings):
        sent = []
        with mock.patch.object(login_flow, "match_settings", return_value=settings):
            login_flow._respawn_everywhere(self.p.entity, push=lambda p, msgs: sent.append((p, list(msgs))))
        own = next(msgs for p, msgs in sent if p is self.p)
        return own

    def test_enter_game_notes_the_class(self):
        self.assertEqual(login_flow._LIFE_LO.get(3), 0)

    def test_another_loadout_picked_while_dead_comes_back_with_bc(self):
        login_flow._set_active_loadout(3, 5)                   # F6 on the death screen
        own = self._respawn({"respawn_class_bc": True})
        self.assertEqual(own[0][:1], b"\xbc")
        ent, _u8, lo1, lo2 = struct.unpack_from("<IBBB", own[0], 1)
        self.assertEqual((ent, lo1, lo2), (self.p.entity, 5, 5))
        self.assertEqual(own[1][:1], b"\xbd")                    # then the bd, as official (bc -> bd)
        self.assertEqual(own[0][8:], own[1][10:])               # the same block
        self.assertEqual(login_flow._LIFE_LO[3], 5)

    def test_the_same_loadout_is_an_8d(self):
        own = self._respawn({"respawn_class_bc": True})
        self.assertEqual(own[0][:1], b"\x8d")

    def test_off_by_default(self):
        login_flow._set_active_loadout(3, 5)
        own = self._respawn({})
        self.assertEqual(own[0][:1], b"\x8d")
        self.assertEqual(login_flow._LIFE_LO[3], 5)              # still noted

    def test_a_class_change_at_a_spawn_is_noted(self):
        """A player: loadout 10 at a spawn (92 00), then loadout 6 on the
        death screen: the respawn is a class change again."""
        login_flow._set_active_loadout(3, 9)
        login_flow._swap_class(self.p, 9)
        self.assertEqual(login_flow._LIFE_LO[3], 9)
        login_flow._set_active_loadout(3, 5)
        own = self._respawn({"respawn_class_bc": True})
        self.assertEqual(own[0][:1], b"\xbc")
        self.assertEqual(own[0][6:8], bytes([5, 5]))


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class LoadoutKeysOnThePodium(unittest.TestCase):
    """An emote key on the podium also sends 92 05 <4-6>."""
    setUp_renamed = RespawnClass.setUp_renamed
    setUp = RespawnClass.setUp
    tearDown = RespawnClass.tearDown

    def _press(self, settings):
        login_flow._finished.add(self.a.launch_id)
        self.addCleanup(login_flow._finished.discard, self.a.launch_id)
        with mock.patch.object(login_flow, "match_settings", return_value=settings):
            return login_flow.change_character_slot(self.a, b"\x92\x05\x04")

    def test_ignored_once_the_match_is_over(self):
        self.assertEqual(self._press({"class_keys_after_end_ignored": True}), [])
        self.assertEqual(login_flow._entry_loadout(3), 0)          # still loadout 1

    def test_as_before_without_the_setting(self):
        self._press({})
        self.assertEqual(login_flow._entry_loadout(3), 4)


if __name__ == "__main__":
    unittest.main()
