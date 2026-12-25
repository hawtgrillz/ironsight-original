# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 23: a new account's first look at the Equipment page on the Original's settings: the game's three ready-made
loadouts ("game_loadouts"), three of the ten loadouts open and the others for CHIPs (progression "loadout_slots"), and the
start's plain attachments in the inventory. Patches only inside each test."""
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sightline_dev import login_flow as lf, progress as pr  # noqa: E402

ORIGINAL = json.loads((ROOT / "sightline_dev" / "original_settings.json").read_text(encoding="utf-8"))
AID = 990123


class S:
    account_id, launch_id = AID, b"n" * 16


def split_info(m):
    """CharacterInfo 27 -> (picked, [open character loadouts], [names of the open weapon loadouts or None])."""
    o, chars, names = 2, [], []
    for _ in range(10):
        chars.append(m[o] == 1)
        o += 1
        if chars[-1]:
            o += 8 * 11
            for _e in range(4):
                o += 16 if any(m[o:o + 8]) else 8
    for _ in range(10):
        on = m[o] == 1
        o += 1
        names.append(None)
        if on:
            n = m[o]
            names[-1] = m[o + 1:o + 1 + n].decode("utf-16-le")
            o += 1 + n + 8 * 16
    return m[1], chars, names


class NewAccount(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.match = dict(ORIGINAL)
        self.prog = dict(pr.settings(), **ORIGINAL["progression"])
        for obj, name, value in ((lf, "EQUIP_PATH", os.path.join(d, "equips.json")), (pr, "settings", lambda: self.prog),
                                 (pr, "_match_settings", lambda: self.match), (lf, "match_settings", lambda: self.match),
                                 (lf, "_progress_view", lambda a, *k, **w: self.st if a == AID else None),
                                 (lf, "progress_state", lambda a, *k, **w: self.st if a == AID else None),
                                 (pr, "STORE", pr.Store(os.path.join(d, "progress.json"))),
                                 (lf, "_owned_uids", lambda a, *k: {lf._uid_of_item(i) for i in pr.owned_items(self.st)
                                                                   if lf._uid_of_item(i)})):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        lf._SAVED_EQUIPS.clear()
        self.addCleanup(lf._SAVED_EQUIPS.clear)

    @property
    def st(self):
        return pr.STORE.get(AID)

    def kit(self, lo):
        """(character, guns and throwables by slot, main gun's attachments, gear, emotes) as a match gives them."""
        d = lf.apply_equips({"drones": [None] * 3}, AID, lo)
        item = lambda r: r[1] if r else None      # noqa: E731
        w = d["weapons"]
        return (item(d["char"]), [item(w[i][0]) for i in range(5)], [item(r) for r in w[0][2] if r],
                {i: item(g) for i, g in enumerate(d["gear"]) if g}, [item(e) for e in d["emotes"] if e])

    def test_three_different_loadouts(self):
        self.assertEqual(lf.fill_game_loadouts(AID), 3)
        emotes = [10529, 10505, 10510]
        self.assertEqual(self.kit(0), (6510, [112, 2009, 5001, 5006, 2501], [3002, 3103], {}, emotes))
        self.assertEqual(self.kit(1), (6500, [504, 2005, 5002, 5007, 2501], [3002, 3103],
                                       {0: 15023, 1: 15014, 4: 15003, 5: 15018, 6: 15020, 8: 15008, 9: 15001}, emotes))
        self.assertEqual(self.kit(2), (6512, [1001, 2001, 5005, 5014, 2501], [3015, 3102], {}, emotes))
        drones = [lf._item_info(struct.unpack_from("<Q", f, 3)[0])[2] for f in lf.saved_equips(AID) if f[:2] == b"\x55\x0c"]
        self.assertEqual(drones, [5501, 5505, 5539])
        self.assertEqual(lf.fill_game_loadouts(AID), 0)                  # once

    def test_what_a_player_changed_stays(self):
        gun = lf._uid_of_item(112)
        with open(lf.EQUIP_PATH, "w", encoding="utf-8") as fh:
            json.dump({str(AID): {"1:0:0": lf._equip_reply(0, 1, 0, gun).hex()}}, fh)
        self.assertEqual(lf.fill_game_loadouts(AID), 2)
        self.assertEqual(self.kit(1)[1][0], 112)

    def test_a_rental_that_ran_out(self):
        lf.fill_game_loadouts(AID)
        self.st["timed"] = {}
        lf._SAVED_EQUIPS.clear()
        self.assertEqual(self.kit(2)[1], [1001, 2001, 5001, 5006, 2501])

    def test_three_open_then_chips(self):
        lf.fill_game_loadouts(AID)
        lo, chars, names = split_info(lf.character_info(AID))
        self.assertEqual((lo, chars), (0, [True] * 3 + [False] * 7))
        self.assertEqual(names, ["Loadout 1", "Loadout 2", "Loadout 3"] + [None] * 7)
        self.assertEqual({f[2] for f in lf.default_equips(AID)}, {0, 1, 2})
        prices = lf.user_custom_setting(S, b"\xa3\x04")[0]
        self.assertEqual(struct.unpack_from("<20I", prices, 2), sum(((i, 50 if i > 2 else 0) for i in range(10)), ()))
        out = lf.user_custom_setting(S, b"\xa3\x00")
        self.assertEqual((out[0][:1], self.st.get("loadouts")), (lf._server_line("x")[:1], 3))      # no CHIPs yet
        self.st["chips"] = 60
        out = lf.user_custom_setting(S, b"\xa3\x00")
        self.assertEqual(out[0][:3], b"\xa3\x01\x03")
        self.assertEqual(out[0][4:4 + out[0][3]].decode("utf-16-le"), "Loadout 4")
        self.assertEqual({f[2] for f in out if f[:2] == b"\x55\x00"}, {3})
        self.assertEqual(out[-1][:1], b"\x29")
        self.assertEqual((self.st["chips"], self.st["loadouts"]), (10, 4))
        self.assertEqual(split_info(lf.character_info(AID))[1], [True] * 4 + [False] * 6)
        self.assertEqual(self.kit(3)[:2], (6500, [117, 2001, 5001, 5006, 2501]))

    def test_all_ten_bought(self):
        self.st.update(chips=1000, loadouts=9)
        self.assertTrue(lf.user_custom_setting(S, b"\xa3\x00"))
        self.assertEqual(lf.user_custom_setting(S, b"\xa3\x00"), [])
        self.assertEqual((self.st["chips"], pr.open_loadouts(self.st)), (950, 10))
        self.assertEqual(lf.user_custom_setting(S, b"\xa3\x04"), [b"\xa3\x05" + bytes(80)])

    def test_an_account_from_before_keeps_its_ten(self):
        for k in ("loadouts", "ready_loadouts"):
            self.st.pop(k)
        self.assertEqual(lf.fill_game_loadouts(AID), 0)
        self.assertEqual(split_info(lf.character_info(AID))[1], [True] * 10)
        self.assertEqual(self.kit(2)[1], [112, 2001, 5001, 5006, 2501])

    def test_off(self):
        self.match, self.prog = {}, dict(self.prog, loadout_slots=10, gear_free=1)
        self.assertFalse({"loadouts", "ready_loadouts"} & set(self.st))
        self.assertEqual(lf.user_custom_setting(S, b"\xa3\x04"), [b"\xa3\x05" + bytes(80)])
        self.assertEqual(lf.user_custom_setting(S, b"\xa3\x00"), [])

    def test_start_attachments_wait_for_the_level(self):
        own = pr.owned_items(self.st)
        self.assertTrue({3002, 3003, 3010, 3014, 3015} <= own)
        self.assertFalse(pr.attachment_allowed(self.st, 5, 3003))        # K2C, ACOG: weapon level 5
        gun = lambda i: lf._uid_of_item(i)      # noqa: E731
        self.assertTrue(lf._attachment_ok(self.st, gun(504), gun(3002)))  # the MP5's own Holo, at any level
        self.assertFalse(lf._attachment_ok(self.st, gun(504), gun(3003)))


if __name__ == "__main__":
    unittest.main()
