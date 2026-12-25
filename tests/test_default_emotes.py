# SPDX-License-Identifier: AGPL-3.0-only
"""Default emotes (Nov 3: emotes only play when both players have
some equipped; the official loadouts came with a default set, ours were
blank). Once per account, empty F5-F7 slots get the first emotes the
loadout doesn't already hold."""
import json
import os
import struct
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


def emote_uids():
    slots = lf._load_json_cached(lf.UNLOCK_SLOTS_PATH, {}).get("slots", [])
    return [lf._ITEM_UID_BASE + i for i, s in enumerate(slots) if len(s) == 4 and s[0] == lf.EMOTE_TYPE]


class DefaultEmotes(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "equips.json")
        self.emotes = [u for u in emote_uids() if u not in lf.locked_for(8)]
        a, b = self.emotes[0], self.emotes[1]
        saved = {
            # loadout 1: the player's own pick in slot 1 (the first default emote)
            "1:9:1": lf._equip_reply(0, 1, 1, a).hex(),
            # loadout 2: all three set
            "2:9:0": lf._equip_reply(0, 2, 0, self.emotes[5]).hex(),
            "2:9:1": lf._equip_reply(0, 2, 1, self.emotes[6]).hex(),
            "2:9:2": lf._equip_reply(0, 2, 2, self.emotes[7]).hex(),
            "0:2": "5500" + "00" * 18,
        }
        with open(self.path, "w") as fh:
            json.dump({"8": saved, "_active": {"8": 0}}, fh)
        self.b = b
        for p in (mock.patch.object(lf, "EQUIP_PATH", self.path),
                  mock.patch.object(lf, "_owned_uids", lambda aid: None),
                  mock.patch.object(lf, "_log_event", lambda *a, **k: None)):
            p.start()
            self.addCleanup(p.stop)

    def slots(self, lo):
        mine = json.load(open(self.path))["8"]
        out = {}
        for s in range(4):
            v = mine.get(f"{lo}:9:{s}")
            if v:
                out[s] = struct.unpack_from("<Q", bytes.fromhex(v), 4)[0]
        return out

    def test_empty_slots_get_defaults_once(self):
        a, b, c, d = self.emotes[:4]
        n = lf.fill_default_emotes(8)
        self.assertEqual(self.slots(0), {0: a, 1: b, 2: c})          # a blank loadout
        self.assertEqual(self.slots(1), {0: b, 1: a, 2: c})          # no emote twice in a loadout
        self.assertEqual(self.slots(2), {0: self.emotes[5], 1: self.emotes[6], 2: self.emotes[7]})
        self.assertEqual(n, 3 + 2 + 3 * 7)
        # CharacterInfo and the match loadout carry them
        self.assertEqual(lf._loadout_emotes(8)[0][:3], [a, b, c])
        # a slot the player empties later stays empty
        data = json.load(open(self.path))
        data["8"].pop("0:9:2")
        with open(self.path, "w") as fh:
            json.dump(data, fh)
        self.assertEqual(lf.fill_default_emotes(8), 0)
        self.assertEqual(self.slots(0), {0: a, 1: b})

    def test_setting_off(self):
        with mock.patch.object(lf, "match_settings", lambda: {"default_emotes": False}):
            self.assertEqual(lf.fill_default_emotes(8), 0)
        self.assertEqual(self.slots(0), {})

    def test_other_saved_entries_untouched(self):
        lf.fill_default_emotes(8)
        data = json.load(open(self.path))
        self.assertEqual(data["8"]["0:2"], "5500" + "00" * 18)
        self.assertEqual(data["_active"], {"8": 0})
        self.assertEqual(data["_emote_defaults"], {"8": 1})
        keys = [k for k, _v in lf._load_equips_items(data, 8)]
        self.assertNotIn("_emote_defaults", keys)


if __name__ == "__main__":
    unittest.main()
