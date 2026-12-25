# SPDX-License-Identifier: AGPL-3.0-only
"""(a player: after a match the lobby model showed a broken leg, a
broken gun, a gun missing the Cobra sight its slot listed): with
"equips_after_match" the way back to the lobby carries the active loadout's
equips once more, before EnterLobby; otherwise nothing changes."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

AID = 987123
REPLAY = _REPLAY_17


def eq(lo, slot, uid):
    return lf._equip_reply(0, lo, slot, uid).hex()


class Again(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        saved = lf.EQUIP_PATH
        self.addCleanup(setattr, lf, "EQUIP_PATH", saved)
        lf.EQUIP_PATH = os.path.join(tmp.name, "equips.json")
        char, gun = 0x100000C9, 0x10000001
        data = {str(AID): {"0:2": eq(0, 0xFF, char), "0:0:0": eq(0, 0xFF, gun),
                           "1:2": eq(1, 0xFF, char), "1:0:0": eq(1, 0xFF, gun)},
                "_active": {str(AID): 1}}
        json.dump(data, open(lf.EQUIP_PATH, "w"))
        lf._JSON_CACHE.pop(lf.EQUIP_PATH, None)

    def test_only_the_loadout_in_use(self):
        out = lf.lobby_loadout_again(AID)
        equips = [m for m in out if m[:2] == b"\x55\x00"]
        self.assertTrue(equips)
        self.assertEqual({m[2] for m in equips}, {1})

    def parts_case(self, setting=None):
        """Nov 19, a player: the MP5 in Loadout 8 (index 7) and in Loadout
        1 too; Loadout 8's silencer and barrel, Loadout 1's own scope (a gun
        outside the default kits: those hold 0x10000001 in the loadouts
        never set up)."""
        char, gun = 0x100000C9, 0x10000002
        # (Dec 23) one of each kind the gun takes: two of a kind on a gun count once now (part_in_one_slot)
        slots = lf._load_json_trusted(lf.UNLOCK_SLOTS_PATH, {})["slots"]
        parts = [lf._ITEM_UID_BASE + i for i, x in enumerate(slots) if len(x) == 4 and x[0] == lf.ATTACHMENT_TYPE]
        sil, bar, scope = (next(u for u in parts if lf._accessory_slot(u) == kind and not lf._mount_denied(gun, u))
                           for kind in (7, 8, 3))
        data = {str(AID): {"0:2": eq(0, 0xFF, char), "0:0:0": eq(0, 0xFF, gun),
                           "7:2": eq(7, 0xFF, char), "7:0:0": eq(7, 0xFF, gun),
                           f"att:7:{gun:x}:0": lf._attach_reply(gun, 0, sil).hex(),
                           f"att:7:{gun:x}:1": lf._attach_reply(gun, 1, bar).hex(),
                           f"att:0:{gun:x}:3": lf._attach_reply(gun, 3, scope).hex()},
                "_active": {str(AID): 7}}
        json.dump(data, open(lf.EQUIP_PATH, "w"))
        lf._JSON_CACHE.pop(lf.EQUIP_PATH, None)
        saved_ms, saved_f = lf.match_settings, lf._equip_filter
        self.addCleanup(setattr, lf, "match_settings", saved_ms)
        self.addCleanup(setattr, lf, "_equip_filter", saved_f)
        extra = {} if setting is None else {"after_match_parts_to": setting}
        lf.match_settings = lambda: dict(saved_ms(), **extra)
        lf._equip_filter = lambda _aid, out: list(out)          # no item checks for the made-up parts
        return gun, (sil, bar, scope), lf.lobby_loadout_again(AID)

    def test_parts_stay_on_this_loadout_when_an_earlier_one_holds_the_gun(self):
        gun, (sil, bar, scope), out = self.parts_case()
        ops = [m[0] for m in out]
        # the gun leaves Loadout 1 (57), Loadout 8's parts go on (the first holder now), then Loadout 1 gets its gun
        # and its own scope back
        first_part = ops.index(0x56)
        self.assertIn(0x57, ops[:first_part])
        self.assertEqual(out[ops.index(0x57)][1:9], gun.to_bytes(8, "little"))
        after = out[first_part:]
        put = [int.from_bytes(m[10:18], "little") for m in after if m[0] == 0x56]
        self.assertEqual(put[:2], [sil, bar])
        back = next(i for i, m in enumerate(after) if m[:2] == b"\x55\x00")
        self.assertEqual(after[back][2], 0)
        self.assertEqual(int.from_bytes(after[back + 1][10:18], "little"), scope)
        self.assertEqual(put, [sil, bar, scope])

    def test_off_sends_the_plain_parts(self):
        gun, (sil, bar, scope), out = self.parts_case(setting=False)
        self.assertNotIn(0x57, [m[0] for m in out])
        self.assertEqual([int.from_bytes(m[10:18], "little") for m in out if m[0] == 0x56], [sil, bar])

    def test_a_gun_in_no_earlier_loadout_needs_no_removal(self):
        gun, (sil, bar, scope), out = self.parts_case()
        lf._JSON_CACHE.pop(lf.EQUIP_PATH, None)
        data = json.load(open(lf.EQUIP_PATH))
        mine = data[str(AID)]
        for k in ("0:0:0", f"att:0:{gun:x}:3"):
            mine.pop(k)
        json.dump(data, open(lf.EQUIP_PATH, "w"))
        lf._JSON_CACHE.pop(lf.EQUIP_PATH, None)
        out = lf.lobby_loadout_again(AID)
        self.assertNotIn(0x57, [m[0] for m in out])
        self.assertEqual([int.from_bytes(m[10:18], "little") for m in out if m[0] == 0x56], [sil, bar])

    @unittest.skipUnless(os.path.exists(REPLAY), "needs the recording the lobby data comes from")
    def test_on_the_way_back_before_enter_lobby(self):
        saved_rp = lf.REPLAY_PATH
        self.addCleanup(setattr, lf, "REPLAY_PATH", saved_rp)
        lf.REPLAY_PATH = REPLAY

        class S:
            launch_id, account_id = b"Q" * 16, AID
        s = S()
        for k in (lf._lobby_sent, lf._results_lobby, lf._finished):
            k.discard(s.launch_id)
            self.addCleanup(k.discard, s.launch_id)
        saved = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", saved)
        lf._lobby_sent.add(s.launch_id)
        lf._finished.add(s.launch_id)
        lf.match_settings = lambda: dict(saved(), equips_after_match=True)
        back = lf.enter_lobby_reply(s)
        ops = [m[0] for m in back]
        self.assertIn(0x55, ops)
        self.assertLess(ops.index(0x55), ops.index(0x2E))
        lf._results_lobby.discard(s.launch_id)
        lf.match_settings = lambda: dict(saved(), equips_after_match=False)
        self.assertNotIn(0x55, [m[0] for m in lf.enter_lobby_reply(s)])

    def test_after_leaving_a_match_early(self):
        class S:
            launch_id, account_id = b"R" * 16, AID
        s = S()
        for k in (lf._lobby_sent, lf._results_lobby, lf._finished, lf._LOADOUT_DUE):
            k.discard(s.launch_id)
            self.addCleanup(k.discard, s.launch_id)
        saved = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", saved)
        lf._lobby_sent.add(s.launch_id)
        on = lambda: dict(saved(), equips_after_match=True, custom_rooms=False)   # noqa: E731
        lf.match_settings = on
        self.assertEqual(lf.enter_lobby_reply(s), [b"\x2e"])          # the lobby's own requests: as before
        lf._note_left_match(s)                                        # Exit in the match, then ExitGame
        lf.exit_game(s)
        ops = [m[0] for m in lf.enter_lobby_reply(s)]
        self.assertIn(0x55, ops)
        self.assertEqual(ops[-1], 0x2E)
        self.assertEqual(lf.enter_lobby_reply(s), [b"\x2e"])          # once
        for off in ({"equips_after_match": False}, {"equips_after_leave": False}):
            lf.match_settings = lambda off=off: dict(on(), **off)
            lf._note_left_match(s)
            lf.exit_game(s)
            self.assertEqual(lf.enter_lobby_reply(s), [b"\x2e"], off)


if __name__ == "__main__":
    unittest.main()
