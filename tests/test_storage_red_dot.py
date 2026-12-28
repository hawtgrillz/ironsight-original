# SPDX-License-Identifier: AGPL-3.0-only
"""The red dot on the lobby's Storage button (Dec 26): on with nothing in Storage, and Receive All didn't put it out. `Game` below
is the game's own rule (0x1402ca7f0, 0x1402ccc50, 0x140206270), fed with what the server really sends."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402

BOX, ITEM = 90013003, 1013001


class Game:
    def __init__(self):
        self.entries, self.dot, self.page = {}, False, False          # storage uid -> marked new

    def lobby(self):
        self.dot = False
        self.look()

    def look(self):
        self.dot = self.dot or any(self.entries.values())             # it only ever puts it on

    def open_page(self):
        """True: the game says 6c 4d."""
        self.page = True
        if not any(self.entries.values()):
            return False                                              # an empty page doesn't put it out
        self.entries = dict.fromkeys(self.entries, False)
        self.dot = False
        return True

    def get(self, msgs):
        for m in msgs:
            if m[:2] == b"\xdd\x03":
                if m[2] == 0:
                    self.entries.clear()
                o = 3
                while o < len(m):
                    _goods, suid = struct.unpack_from("<IQ", m, o)
                    new = m[o + 64]
                    o += 65
                    o += 1 + m[o]
                    o += 1 + m[o]
                    self.entries.setdefault(suid, bool(new))
                if self.page:
                    self.open_page()
            elif m[:2] == b"\xdd\x01" or (m[:2] == b"\xdd\x02" and m[2]):
                self.dot = not self.page
            elif m[:2] == b"\xac\x06":
                self.look()
                self.entries.pop(struct.unpack_from("<Q", m, 2)[0], None)
        self.look()


class RedDot(unittest.TestCase):
    def setUp(self):
        self.settings, self.storage, self.game = {}, [], Game()
        self.s = mock.Mock(account_id=7, launch_id=b"x" * 16)
        self.s.push = lambda m: self.game.get([m])
        state = lambda *_a, **_k: {"storage": [dict(e) for e in self.storage]}
        for name, value in (("match_settings", lambda: dict(self.settings)), ("progress_state", state),
                            ("progress_change", self.change), ("wallet_msg", lambda *_a: None), ("_log_progress", mock.Mock()),
                            ("_arrived_frames", lambda *_a: []), ("_goods_locked", lambda *_a: False),
                            ("_storage_resync_later", mock.Mock()), ("STORAGE_CLEAR_SECONDS", 3600.0),
                            ("_box_prize", lambda aid, suid, *_a: b"\xac\x0f" + struct.pack("<Q", suid))):
            p = mock.patch.object(lf, name, value)
            p.start()
            self.addCleanup(p.stop)
        lf._STORAGE_SEEN.pop(7, None)
        self.addCleanup(lf._STORAGE_SEEN.pop, 7, None)

    def file(self, suid, goods=ITEM):
        self.storage.append({"goods": goods, "suid": suid})
        return self.storage[-1]

    def change(self, _aid, op, args):
        if op == "receive":
            e = next((e for e in self.storage if e["suid"] == args["suid"]), None)
            self.storage = [x for x in self.storage if x is not e]
            return {"result": {"ok": bool(e), "box": e if e and e["goods"] == BOX else None}, "state": {"storage": self.storage}}
        if op == "funding":
            return {"result": {"ok": True, "storage": self.file(0x400, BOX)}}
        return {"result": {"ok": True, "storage": self.file(0x500, args["goods"])}}

    def receive(self, suid):
        self.game.get(lf.receive_storage(self.s, b"\xb7" + struct.pack("<QI", suid, 0) + b"\0"))

    def shown(self):
        if self.game.open_page():
            lf.storage_shown(self.s)

    def test_a_purchase_doesnt_light_it(self):
        out = lf._purchase_receipt(self.s, ITEM)
        self.game.get(out)
        self.assertFalse(self.game.dot)
        self.settings["storage_new_once"] = False                     # as before: on, and it stays on
        self.game.get(lf._purchase_receipt(self.s, ITEM))
        self.game.get(lf.storage_frames([], keep=False))
        self.game.open_page()
        self.assertTrue(self.game.dot)

    def test_nor_a_box_opened_where_it_was_bought_or_claimed(self):
        self.game.get(lf.supply_claim(self.s, b"\x19\x0c" + struct.pack("<I", 1)))
        self.receive(0x400)
        self.assertEqual((self.game.dot, self.storage), (False, []))

    def test_a_reward_lights_it_until_the_page_has_shown_it(self):
        self.game.get(lf.storage_frames([self.file(1)], keep=True) + lf.storage_notice([self.storage[0]]))
        self.assertTrue(self.game.dot)
        self.shown()
        self.assertFalse(self.game.dot)
        self.game.page = False
        self.game.get(lf.storage_lobby(7))                            # back from a match: the whole list again
        self.game.lobby()
        self.assertFalse(self.game.dot)
        self.game.get(lf.storage_frames([self.file(2)], keep=True))   # another one
        self.assertTrue(self.game.dot)
        self.game.get(lf.storage_lobby(7))
        self.game.lobby()
        self.assertTrue(self.game.dot)

    def test_receive_all_puts_out_a_dot_that_was_on(self):
        for n in (1, 2, 3):
            self.file(n)
        self.game.get(lf.storage_lobby(7))
        self.shown()
        self.game.dot = True                                          # however it came
        for n in (1, 2):
            self.receive(n)
        self.assertTrue(self.game.dot)
        self.receive(3)
        self.assertEqual((self.game.dot, self.game.entries), (False, {}))

    def test_a_box_as_the_last_one_sends_no_dd_01(self):
        self.file(1, BOX)
        out = lf.receive_storage(self.s, b"\xb7" + struct.pack("<QI", 1, 0) + b"\0")
        self.assertNotIn(b"\xdd\x01", out)

    def test_what_is_gone_is_forgotten(self):
        lf._storage_seen(7, 1, 2, 3)
        self.file(3)
        lf.storage_shown(self.s)
        self.assertEqual(lf._STORAGE_SEEN[7], {3})


if __name__ == "__main__":
    unittest.main()
