# SPDX-License-Identifier: AGPL-3.0-only
"""Call sign changes in the chat (Oct 28: "!name NewName" for GP, until the
shop's own Change Call Sign item works)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev.store import AccountStore  # noqa: E402


class S:
    def __init__(self, aid):
        self.account_id = aid
        self.launch_id = b"N" * 16


def said(msgs):
    out = []
    for m in msgs:
        if m[:1] == b"\x2b":
            # 2b <kind> <wstr "Server"> <wstr text> 00
            n1 = m[2]                      # byte counts
            o = 3 + n1
            n2 = m[o]
            out.append(m[o + 1:o + 1 + n2].decode("utf-16le"))
    return " | ".join(out)


class NameChange(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = AccountStore(os.path.join(self.tmp.name, "a.db"))
        self.a = self.store.register("alice", "pw-alice", "Alice")
        self.b = self.store.register("bob", "pw-bob", "Bob")
        self.saved = (lf._KEEP.get("store"), lf.progress_state, lf.progress_change, lf.match_settings,
                      lf.wallet_msg)
        lf._KEEP["store"] = self.store
        self.gp = {self.a.account_id: 150}
        self.calls = []

        def change(aid, op, args):
            self.calls.append(op)
            if op == "name_change":
                if self.gp[aid] < args["price"]:
                    return {"result": {"ok": False, "reason": "gp"}}
                self.gp[aid] -= args["price"]
                return {"result": {"ok": True}}
            if op == "name_change_undo":
                self.gp[aid] += args["price"]
                return {"result": {"ok": True}}
            return {"result": {}}
        lf.progress_state = lambda aid, **kw: {"gp": self.gp.get(aid, 0)}
        lf.progress_change = change
        lf.match_settings = lambda: {}
        lf.wallet_msg = lambda aid: None

    def tearDown(self):
        (lf._KEEP["store"], lf.progress_state, lf.progress_change, lf.match_settings,
         lf.wallet_msg) = self.saved
        self.store.close()
        self.tmp.cleanup()

    def cmd(self, text, aid=None):
        s = S(aid or self.a.account_id)
        return said(lf.name_change_lines(s, text, lambda _s: self.store.get_account(s.account_id).handle))

    def test_renames_for_100_gp(self):
        out = self.cmd("/name Alicia")
        self.assertIn("now Alicia", out)
        self.assertEqual(self.store.get_account(self.a.account_id).handle, "Alicia")
        self.assertEqual(self.gp[self.a.account_id], 50)
        # the login name is unchanged
        self.assertIsNotNone(self.store.login("alice", "pw-alice"))

    def test_taken_reserved_bad_and_broke(self):
        self.assertIn("already taken", self.cmd("/name bob"))          # any case
        self.assertIn("reserved", self.cmd("/name Zorv."))
        self.assertIn("reserved", self.cmd("/name ZorvPlayer"))
        self.assertIn("no spaces", self.cmd("/name two words"))
        self.assertEqual(self.gp[self.a.account_id], 150)              # none of those cost anything
        self.gp[self.a.account_id] = 99
        self.assertIn("costs 100 GP", self.cmd("/name Alicia"))
        self.assertEqual(self.store.get_account(self.a.account_id).handle, "Alice")
        self.assertIn("!name NewName", self.cmd("/name"))

    def test_refund_when_the_name_goes_meanwhile(self):
        real = lf._handle_taken
        lf._handle_taken = lambda store, h, but=None: False          # it looked free...
        self.store.rename(self.b.account_id, "Alicia")               # ...then someone took it
        try:
            out = self.cmd("/name Alicia")
        finally:
            lf._handle_taken = real
        self.assertIn("already taken", out)
        self.assertEqual(self.gp[self.a.account_id], 150)
        self.assertEqual(self.calls[-1], "name_change_undo")

    def test_chat_command_routes_it(self):
        s = S(self.a.account_id)
        payload = b"\x2b\x00" + lf._chat_wstr("!name Alicia") + b"\x00"
        out = lf.chat_command(s, payload, lambda _s: self.store.get_account(self.a.account_id).handle)
        self.assertIn("now Alicia", said(out))


class Regional(unittest.TestCase):
    """On a regional server the main server renames and charges (Oct 29,
    ".": every !name said "not in a match")."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.main = AccountStore(os.path.join(self.tmp.name, "main.db"))
        self.here = AccountStore(os.path.join(self.tmp.name, "eu.db"))
        for st in (self.main, self.here):
            self.a = st.register("alice", "pw-alice", "Alice")
            self.b = st.register("bob", "pw-bob", "Bob")
        self.saved = (lf._KEEP.get("store"), lf._KEEP.get("progress_remote"), lf.progress_state,
                      lf.progress_change, lf.match_settings, lf.wallet_msg)
        lf._KEEP["store"] = self.here
        lf._KEEP["progress_remote"] = object()
        self.st = {"gp": 150}
        self.ops = []

        def change(aid, op, args):              # the main server's side
            self.ops.append(op)
            lf._KEEP["store"] = self.main
            try:
                return {"result": lf._rename_main(aid, self.st, args)}
            finally:
                lf._KEEP["store"] = self.here
        lf.progress_state = lambda aid, **kw: self.st
        lf.progress_change = change
        lf.match_settings = lambda: {}
        lf.wallet_msg = lambda aid: None

    def tearDown(self):
        (lf._KEEP["store"], lf._KEEP["progress_remote"], lf.progress_state, lf.progress_change,
         lf.match_settings, lf.wallet_msg) = self.saved
        self.main.close()
        self.here.close()
        self.tmp.cleanup()

    def cmd(self, text):
        s = S(self.a.account_id)
        return said(lf.name_change_lines(s, text, lambda _s: self.here.get_account(s.account_id).handle))

    def test_renamed_on_the_main_server(self):
        out = self.cmd("/name Alicia")
        self.assertIn("now Alicia", out)
        self.assertNotIn("not in a match", out)
        self.assertEqual(self.ops, ["rename"])
        self.assertEqual(self.main.get_account(self.a.account_id).handle, "Alicia")
        self.assertEqual(self.here.get_account(self.a.account_id).handle, "Alicia")
        self.assertEqual(self.st["gp"], 50)

    def test_refusals_come_back(self):
        self.assertIn("already taken", self.cmd("/name bob"))
        self.assertIn("reserved", self.cmd("/name Zorv."))
        self.assertEqual(self.st["gp"], 150)
        self.st["gp"] = 10
        self.assertIn("costs 100 GP", self.cmd("/name Alicia"))
        self.assertEqual(self.main.get_account(self.a.account_id).handle, "Alice")
        self.assertIn("rename", lf.REGION_PROGRESS_OPS)


class ProgressSide(unittest.TestCase):
    def test_price_and_cooldown(self):
        from sightline_dev import progress as pg
        st = {"gp": 250}
        self.assertEqual(pg.name_change(st, 100, 86400, now=1000.0), (True, ""))
        self.assertEqual(st["gp"], 150)
        ok, why = pg.name_change(st, 100, 86400, now=2000.0)
        self.assertFalse(ok)
        self.assertTrue(why.startswith("wait:"))
        self.assertEqual(pg.name_change(st, 100, 86400, now=1000.0 + 86401), (True, ""))
        pg.name_change_undo(st, 100)
        self.assertEqual(st["gp"], 150)


class StoreTicket(unittest.TestCase):
    """The store's Change Call Sign (goods 94043001): bought for
    GP into Storage, used there with the game's call sign box, whose name
    comes back as b7 <u64 storage uid> <u32 0> <wstr8 name>."""
    SUID = 0x30000007

    def setUp(self):
        from sightline_dev import progress as pg
        self.pg = pg
        self.tmp = tempfile.TemporaryDirectory()
        self.store = AccountStore(os.path.join(self.tmp.name, "a.db"))
        self.a = self.store.register("alice", "pw-alice", "Alice")
        self.b = self.store.register("bob", "pw-bob", "Bob")
        self.saved = (lf._KEEP.get("store"), lf._KEEP.get("progress_remote"), lf.progress_state,
                      lf.progress_change, lf.match_settings, lf.wallet_msg)
        lf._KEEP["store"] = self.store
        lf._KEEP.pop("progress_remote", None)
        self.st = {"gp": 0, "storage": [{"suid": self.SUID, "goods": pg.CALLSIGN_TICKET, "source": 0, "t": 1}]}

        def change(aid, op, args):
            self.assertEqual(op, "rename")
            return {"result": lf._rename_main(aid, self.st, args)}
        lf.progress_state = lambda aid, **kw: self.st
        lf.progress_change = change
        lf.match_settings = lambda: {}
        lf.wallet_msg = lambda aid: None
        lf._account_handle[self.a.account_id] = "Alice"

    def tearDown(self):
        (lf._KEEP["store"], lf._KEEP["progress_remote"], lf.progress_state, lf.progress_change,
         lf.match_settings, lf.wallet_msg) = self.saved
        if lf._KEEP.get("progress_remote") is None:
            lf._KEEP.pop("progress_remote", None)
        lf._account_handle.pop(self.a.account_id, None)
        self.store.close()
        self.tmp.cleanup()

    def use(self, name=None):
        import struct
        p = b"\xb7" + struct.pack("<QI", self.SUID, 0)
        if name is not None:
            data = name.encode("utf-16-le")
            p += bytes([len(data)]) + data
        elif name is None:
            p = p[:9]
        return lf.receive_storage(S(self.a.account_id), p)

    def test_used_with_a_name_renames_and_is_used_up(self):
        import struct
        out = self.use("Alicia")
        self.assertEqual(self.store.get_account(self.a.account_id).handle, "Alicia")
        self.assertEqual(self.st["storage"], [])
        self.assertEqual(self.st["gp"], 0)                      # the item paid
        self.assertIn(b"\xac\x14\x0c" + "Alicia".encode("utf-16-le"), out)   # the game's own copy of the name
        self.assertIn(b"\xac\x06" + struct.pack("<Q", self.SUID), out)
        self.assertIn("now Alicia", said(out))
        self.assertIn("renamed_at", self.st)

    def test_a_refused_name_keeps_the_item(self):
        out = self.use("bob")
        self.assertIn(lf.game_message(lf.CALLSIGN_IN_USE), out)          # the call sign box: "already in use"
        self.assertFalse(any(m[:2] == b"\xac\x06" for m in out))
        self.assertEqual(len(self.st["storage"]), 1)
        out = self.use("Zorv.")
        self.assertIn(lf.game_message(lf.CALLSIGN_FORBIDDEN), out)
        out = self.use("a")
        self.assertIn(lf.game_message(lf.CALLSIGN_TOO_SHORT), out)
        self.assertEqual(self.store.get_account(self.a.account_id).handle, "Alice")
        self.assertEqual(len(self.st["storage"]), 1)

    def test_once_a_day_like_the_command(self):
        import time
        self.st["renamed_at"] = time.time() - 600
        out = self.use("Alicia")
        self.assertIn("again in about", said(out))
        self.assertEqual(len(self.st["storage"]), 1)
        self.assertEqual(self.store.get_account(self.a.account_id).handle, "Alice")

    def test_a_plain_receive_keeps_it(self):
        for out in (self.use(None), self.use("")):
            self.assertFalse(any(m[:2] == b"\xac\x06" for m in out))
            self.assertIn("stays in Storage", said(out))
        self.assertEqual(len(self.st["storage"]), 1)
        self.assertEqual(self.pg.receive(self.st, self.SUID)["ok"], False)
        self.assertEqual(len(self.st["storage"]), 1)

    def test_bought_for_the_command_price(self):
        st = {"gp": 150}
        ok, why, entry = self.pg.buy_ticket(st, self.pg.CALLSIGN_TICKET, 100, now=1000.0)
        self.assertTrue(ok, why)
        self.assertEqual(st["gp"], 50)
        self.assertEqual(entry["goods"], self.pg.CALLSIGN_TICKET)
        self.assertIs(self.pg.ticket_entry(st, entry["suid"]), entry)
        self.assertEqual(self.pg.buy_ticket(st, self.pg.CALLSIGN_TICKET, 100)[:2], (False, "gp"))
        self.assertEqual(self.pg.buy_ticket(st, 1011001, 0)[:2], (False, "not for sale"))
        # a gift files it in Storage too
        self.assertEqual(self.pg._storable(self.pg.CALLSIGN_TICKET), (self.pg.CALLSIGN_TICKET, "ticket", 1))

    def test_the_command_also_updates_the_games_copy(self):
        lf.progress_state = lambda aid, **kw: None             # no progress here: free
        out = lf.name_change_lines(S(self.a.account_id), "!name Alicia",
                                   lambda s: self.store.get_account(s.account_id).handle)
        self.assertIn(b"\xac\x14\x0c" + "Alicia".encode("utf-16-le"), out)


if __name__ == "__main__":
    unittest.main()


class LauncherSafeNames(unittest.TestCase):
    """Oct 31 (from support): an account made with the call sign
    "*-Bandai-*" signed in, but the launcher refused every Play ("The
    authenticated player profile identity is invalid": it takes only
    [A-Za-z0-9_.-], 1-16). Such names are changed to ones it takes, and
    !name no longer gives out brackets."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = AccountStore(os.path.join(self.tmp.name, "a.db"))
        self.bad = self.store.register("bandai", "pw-bandai", "*-Bandai-*")
        self.saved = (lf._KEEP.get("store"), lf._KEEP.get("progress_remote", "absent"))
        lf._KEEP["store"] = self.store
        lf._KEEP.pop("progress_remote", None)

    def tearDown(self):
        lf._KEEP["store"] = self.saved[0]
        if self.saved[1] != "absent":
            lf._KEEP["progress_remote"] = self.saved[1]
        self.store.close()
        self.tmp.cleanup()

    def test_a_bad_name_is_fixed_at_sign_in(self):
        aid = self.bad.account_id
        self.assertIsNone(lf.auth_gate(aid, "*-Bandai-*", {}))
        self.assertEqual(self.store.get_account(aid).handle, "-Bandai-")
        self.assertIsNone(lf.fix_launcher_handle(aid, "-Bandai-"))      # fine now: nothing to do

    def test_taken_and_empty_names(self):
        other = self.store.register("other", "pw-other", "-Bandai-")
        self.assertEqual(lf.launcher_safe_handle(self.store, self.bad.account_id, "*-Bandai-*"), "-Bandai-2")
        self.assertEqual(lf.launcher_safe_handle(self.store, 7, "***"), "Player7")
        self.assertEqual(lf.launcher_safe_handle(self.store, 7, "Ok_Name.1"), "Ok_Name.1")
        self.assertEqual(lf.launcher_safe_handle(self.store, 7, "Ñandú Long Name Here"), "andLongNameHere")
        self.assertTrue(other.account_id)

    def test_name_command_takes_no_brackets(self):
        self.assertIsNotNone(lf.name_problem("[Clan]Tester"))
        self.assertIsNone(lf.name_problem("Tester-Clan"))
