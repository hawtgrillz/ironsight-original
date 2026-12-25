# SPDX-License-Identifier: AGPL-3.0-only
"""Match workers' progress and shared calls (Nov 15, a player's Free For All
daily; the North America export): a worker on the main server asks the main
process for them over its link instead of keeping its own copy of
data/progress.json (each of its awards was written over by the main
process's next save); a regional worker hands the lobby the new copy.
login_flow._worker_rpc / _serve_worker_rpc / _WorkerProgress /
_WorkerShared / _install_worker_progress / _worker_hand_state."""

from pathlib import Path
import json
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402

# the real ones, as loaded (another test's patch left behind can't change them here)
REAL = {name: getattr(lf, name) for name in ("progress_change", "progress_state", "progress_apply")}


def off_main(fn, *args):
    """Run fn in a thread (a worker's RPC refuses the link's own thread)."""
    box = {}

    def run():
        try:
            box["out"] = fn(*args)
        except Exception as exc:          # noqa: BLE001
            box["exc"] = exc
    t = threading.Thread(target=run)
    t.start()
    t.join(10)
    if "exc" in box:
        raise box["exc"]
    return box.get("out")


class Client:
    """A worker's link: requests are answered by `answer(what, body)`."""

    def __init__(self, answer):
        self.answer, self.sent = answer, []

    def send(self, kind, header=None, payload=b""):
        self.sent.append((kind, header, payload))
        if kind == lf.K_PROG_RPC:
            body = self.answer(header["what"], json.loads(payload))
            if body is not None:
                threading.Thread(target=lf._worker_rpc_answer,
                                 args=({"id": header["id"]}, json.dumps(body).encode())).start()
        return True


class Base(unittest.TestCase):
    def setUp(self):
        self.saved = {k: lf._KEEP.get(k) for k in ("progress_remote",)}
        self.saved_shared = lf.shared.remote()
        self.saved_client = lf._WORKER["client"]
        for name in ("WORKER_INDEX", "match_settings", "_router") + tuple(REAL):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
        for name, fn in REAL.items():
            setattr(lf, name, fn)
        self.settings = {}
        lf.match_settings = lambda: dict(self.settings)
        self.addCleanup(self.restore)

    def restore(self):
        for k, v in self.saved.items():
            if v is None:
                lf._KEEP.pop(k, None)
            else:
                lf._KEEP[k] = v
        lf.shared.set_remote(self.saved_shared)
        lf._WORKER["client"] = self.saved_client


class Install(Base):
    def test_a_main_server_worker_asks_the_main_process(self):
        lf._KEEP.pop("progress_remote", None)
        lf.shared.set_remote(None)
        lf.WORKER_INDEX = 1
        lf._install_worker_progress()
        self.assertIsInstance(lf._KEEP["progress_remote"], lf._WorkerProgress)
        self.assertIsInstance(lf.shared.remote(), lf._WorkerShared)
        lf._KEEP["progress_remote"].put(7, {"rev": 3})
        lf._install_worker_progress()                       # a reload keeps the copies
        self.assertEqual(lf._KEEP["progress_remote"].cached(7), {"rev": 3})

    def test_a_regional_worker_keeps_the_main_server(self):
        regional, shared_remote = object(), (lambda *a: None)
        lf._KEEP["progress_remote"] = regional
        lf.shared.set_remote(shared_remote)
        lf.WORKER_INDEX = 2
        lf._install_worker_progress()
        self.assertIs(lf._KEEP["progress_remote"], regional)
        self.assertIs(lf.shared.remote(), shared_remote)

    def test_the_main_process_itself_is_left_alone(self):
        lf._KEEP.pop("progress_remote", None)
        lf.shared.set_remote(None)
        lf.WORKER_INDEX = 0
        lf._install_worker_progress()
        self.assertIsNone(lf._KEEP.get("progress_remote"))
        self.assertIsNone(lf.shared.remote())

    def test_setting_off(self):
        lf._KEEP.pop("progress_remote", None)
        lf.shared.set_remote(None)
        lf.WORKER_INDEX = 1
        lf._install_worker_progress()
        self.settings = {"worker_progress_rpc": False}
        lf._install_worker_progress()
        self.assertIsNone(lf._KEEP.get("progress_remote"))
        self.assertIsNone(lf.shared.remote())


class WorkerSide(Base):
    def setUp(self):
        super().setUp()
        lf.WORKER_INDEX = 1
        self.asked = []

        def answer(what, body):
            self.asked.append((what, body))
            if what == "progress_call":
                return {"state": {"rev": 9, "xp": 500}, "result": {"xp": 100, "gp": 400}}
            if what == "progress_state":
                return {"state": {"rev": 8, "xp": 400}}
            if what == "shared":
                return {"result": ["clan", 3]}
            return {"error": "?"}
        self.client = Client(answer)
        lf._WORKER["client"] = self.client
        self.wp = lf._WorkerProgress()

    def test_a_match_award_is_the_main_processs(self):
        out = off_main(self.wp.call, 7, "match", {"mode": 2, "won": True})
        self.assertEqual(out["result"], {"xp": 100, "gp": 400})
        self.assertEqual(self.asked, [("progress_call", {"a": 7, "op": "match", "args": {"mode": 2, "won": True}})])
        self.assertEqual(self.wp.cached(7), {"rev": 9, "xp": 500})

    def test_a_copy_is_asked_for_once_then_kept(self):
        self.assertEqual(off_main(self.wp.state, 7), {"rev": 8, "xp": 400})
        self.assertEqual(off_main(self.wp.state, 7), {"rev": 8, "xp": 400})
        self.assertEqual([w for w, _b in self.asked], ["progress_state"])

    def test_an_older_copy_doesnt_replace_a_newer(self):
        self.wp.put(7, {"rev": 10})
        self.wp.put(7, {"rev": 9}, newer_only=True)
        self.assertEqual(self.wp.cached(7), {"rev": 10})

    def test_no_answer_the_award_fails_cleanly(self):
        self.client.answer = lambda what, body: None
        saved = lf.WORKER_RPC_TIMEOUT
        lf.WORKER_RPC_TIMEOUT = 0.2
        self.addCleanup(setattr, lf, "WORKER_RPC_TIMEOUT", saved)
        out = off_main(lambda: self.wp.call(7, "match", {}))
        self.assertIsNone(out["state"])
        self.assertFalse(out["result"]["ok"])
        self.assertEqual(lf._WORKER_RPC["wait"], {})            # nothing left waiting

    def test_never_from_the_links_own_thread(self):
        with self.assertRaises(lf.shared.Unreachable):
            lf._worker_rpc("progress_state", {"a": 7})           # unittest runs on the main thread
        self.assertEqual(self.client.sent, [])

    def test_shared_calls(self):
        self.assertEqual(off_main(lf._WorkerShared(), "clans", "clan_of", [7], {}), ["clan", 3])
        self.assertEqual(self.asked, [("shared", {"module": "clans", "fn": "clan_of", "args": [7], "kwargs": {}})])

    def test_an_error_answer_is_unreachable(self):
        self.client.answer = lambda what, body: {"error": "boom"}
        with self.assertRaises(lf.shared.Unreachable):
            off_main(lf._WorkerShared(), "clans", "clan_of", [7], {})

    def test_the_reply_arrives_through_worker_message(self):
        self.client.answer = lambda what, body: None
        box = {}
        t = threading.Thread(target=lambda: box.setdefault("out", lf._worker_rpc("progress_state", {"a": 7}, 5)))
        t.start()
        for _ in range(200):
            if self.client.sent:
                break
            threading.Event().wait(0.01)
        rid = self.client.sent[0][1]["id"]
        lf.worker_message(lf.K_PROG_REPLY, {"id": rid}, json.dumps({"state": {"rev": 1}}).encode())
        t.join(5)
        self.assertEqual(box["out"], {"state": {"rev": 1}})


class Link:
    def __init__(self):
        self.sent = []

    def send(self, kind, header=None, payload=b""):
        self.sent.append((kind, header, json.loads(payload)))
        return True


class MainSide(Base):
    def setUp(self):
        super().setUp()
        lf.WORKER_INDEX = 0
        self.link = Link()
        router = type("R", (), {"links": {2: self.link}})()
        lf._router = lambda: router
        lf._KEEP.pop("progress_remote", None)

    def test_a_progress_change_is_done_here(self):
        calls = []
        self.addCleanup(setattr, lf, "progress_apply", lf.progress_apply)
        lf.progress_apply = lambda a, op, args: calls.append((a, op, args)) or {"state": {"rev": 4}, "result": {"xp": 1}}
        lf._serve_worker_rpc(2, {"id": 11, "what": "progress_call"},
                             json.dumps({"a": 7, "op": "match", "args": {"mode": 2}}).encode())
        self.assertEqual(calls, [(7, "match", {"mode": 2})])
        self.assertEqual(self.link.sent, [(lf.K_PROG_REPLY, {"id": 11}, {"state": {"rev": 4}, "result": {"xp": 1}})])

    def test_a_shared_call(self):
        seen = []
        self.addCleanup(setattr, lf.shared, "serve", lf.shared.serve)
        lf.shared.serve = lambda region, m, fn, a, k: seen.append((region, m, fn, a, k)) or {"ok": 1}
        lf._serve_worker_rpc(2, {"id": 12, "what": "shared"},
                             json.dumps({"module": "ratings", "fn": "get", "args": [7], "kwargs": {}}).encode())
        self.assertEqual(seen, [("w2", "ratings", "get", [7], {})])
        self.assertEqual(self.link.sent[0][2], {"result": {"ok": 1}})

    def test_a_failure_is_an_error_answer(self):
        self.addCleanup(setattr, lf, "progress_apply", lf.progress_apply)

        def boom(*a):
            raise RuntimeError("disk")
        lf.progress_apply = boom
        lf._serve_worker_rpc(2, {"id": 13, "what": "progress_call"}, json.dumps({"a": 7, "op": "x"}).encode())
        self.assertIn("error", self.link.sent[0][2])

    def test_dispatched_off_the_links_thread(self):
        done = threading.Event()
        self.addCleanup(setattr, lf, "_serve_worker_rpc", lf._serve_worker_rpc)
        lf._serve_worker_rpc = lambda *a: done.set()
        lf.worker_router_message(2, lf.K_PROG_RPC, {"id": 1, "what": "progress_state"}, b"{}")
        self.assertTrue(done.wait(5))


class Regional(Base):
    """Europe: the worker's award reaches the main server (its own
    ProgressRemote); the lobby's copy is now the one it brought back."""

    def test_the_worker_hands_the_lobby_the_new_copy(self):
        class Remote:
            def __init__(self):
                self.puts = []

            def call(self, aid, op, args):
                return {"state": {"rev": 21, "daily": {"count": {"90120": 2}}}, "result": {"xp": 5}}

            def put(self, aid, st, newer_only=False):
                self.puts.append((aid, st, newer_only))
        worker_remote = Remote()
        lf._KEEP["progress_remote"] = worker_remote
        lf.WORKER_INDEX = 1
        client = Client(lambda *a: None)
        lf._WORKER["client"] = client
        out = lf.progress_change(7, "match", {"mode": 2})
        self.assertEqual(out["result"], {"xp": 5})
        (kind, header, payload), = client.sent
        self.assertEqual((kind, header), (lf.K_PROG_STATE, {"a": 7}))
        # the lobby (the main process) takes it
        lobby_remote = Remote()
        lf._KEEP["progress_remote"] = lobby_remote
        lf.WORKER_INDEX = 0
        lf.worker_router_message(1, kind, header, payload)
        self.assertEqual(lobby_remote.puts, [(7, {"rev": 21, "daily": {"count": {"90120": 2}}}, True)])

    def test_a_main_server_worker_sends_no_copy(self):
        lf.WORKER_INDEX = 1
        client = Client(lambda what, body: {"state": {"rev": 2}, "result": {}})
        lf._WORKER["client"] = client
        lf._KEEP["progress_remote"] = lf._WorkerProgress()
        off_main(lf.progress_change, 7, "match", {})
        self.assertEqual([k for k, _h, _p in client.sent], [lf.K_PROG_RPC])


if __name__ == "__main__":
    unittest.main()
