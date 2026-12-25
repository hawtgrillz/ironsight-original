# SPDX-License-Identifier: AGPL-3.0-only
"""Several matches at once on one server (Nov 1, the owner).

The server's main process keeps everything it has always done: sign-in, the
lobby, chat, parties, rooms, and its own match. Match workers are more
processes of the same server code on the same machine (run_server.py serve
--match-workers N starts them), each playing one match of its own (bots,
map, mode, clock, scores: all of that is per process). Players never connect
to a worker and the launcher doesn't change: when the lobby sends a player
into a worker's match, it tells the worker who is coming (mode, region, name,
map), sends the usual StartGame, and relays that game launch's match link
(the second primary-lane connection, which opens with EnterGame 77) and its
UDP to the worker over a local socket, after its own TLS, preface and UDP
checks. The worker answers through the same socket; the main process sends
it on. The worker reports its match (who is in it, mode, map, finished) every
couple of seconds, and each player's results when the match ends, so the
lobby can fill matches, pick a free worker, and answer the results request
that comes in on the lobby connection.

Local socket messages: u32 length (of the rest), u8 kind, u16 header length,
a JSON header, then raw bytes (a frame, a datagram).
"""

from __future__ import annotations

import hmac
import json
import os
import queue
import secrets
import socket
import struct
import subprocess
import sys
import threading
import time

from ironsight_retail.protocol import Frame

# main process -> worker
K_OPEN, K_TCP, K_CLOSE, K_UDP, K_CTX, K_EXIT, K_CALL = 1, 2, 3, 4, 5, 6, 7
# worker -> main process
K_HELLO, K_OUT, K_CUT, K_UDP_OUT, K_STATUS, K_RESULT, K_E1, K_FINISHED, K_PUSH = 10, 11, 12, 13, 14, 15, 16, 17, 18

STATUS_EVERY = 2.0
STATUS_STALE = 10.0           # a worker silent this long isn't offered
RESPAWN_DELAY = 5.0
MAX_MESSAGE = 4 * 1024 * 1024
HOP_EVERY = 60.0              # s between "hop" lines
# Bumped (with WorkerClient.CODE_VERSION) when WorkerClient changes: a
# worker still running an older class restarts itself once it has no match
# (login_flow.worker_status).
CODE_VERSION = 2
# Windows' Python has no Unix sockets: there (a test program on one's own PC) the link is a TCP one on 127.0.0.1, its first
# message carrying a random key that only this server's own workers get (in their environment).
LINK_KEY = "IRONSIGHT_WORKER_KEY"


def _use_tcp() -> bool:
    return not hasattr(socket, "AF_UNIX") or os.environ.get("IRONSIGHT_WORKER_TCP") == "1"


def _stamp() -> float:
    """time.monotonic() for the "t" header field: one clock (CLOCK_MONOTONIC)
    for every process on the machine, so main and worker can compare."""
    return round(time.monotonic(), 5)


class HopStats:
    """How long a player's packets spend on the extra hop of a worker match
    (Nov 5: players; hit registration was the same in worker and main
    matches, 98.2% for players under 70 ms, but nothing measured the hop).

    in_tcp / in_udp: from the main process sending a frame or datagram on
    until the worker starts on it (the socket, plus everything queued before
    it: a worker handles its messages one at a time). busy_tcp / busy_udp:
    the worker's own time on it. out_tcp / out_udp: from the worker sending
    an answer on until the main process passes it to the player's socket.
    Logged as "hop" every HOP_EVERY seconds with n, p50, p95, p99, max (ms)."""

    CAP = 20000

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.samples: dict = {}
        self.since = time.monotonic()

    def add(self, name: str, ms: float) -> None:
        if ms < 0:
            ms = 0.0
        with self.lock:
            s = self.samples.setdefault(name, [])
            if len(s) < self.CAP:
                s.append(ms)

    def since_stamp(self, name: str, header: dict, now: float | None = None) -> None:
        t = header.get("t")
        if isinstance(t, (int, float)):
            self.add(name, ((time.monotonic() if now is None else now) - t) * 1000.0)

    def due(self, now: float | None = None) -> bool:
        return (time.monotonic() if now is None else now) - self.since >= HOP_EVERY

    def take(self) -> dict:
        with self.lock:
            samples, self.samples = self.samples, {}
            self.since = time.monotonic()
        out = {}
        for name, s in sorted(samples.items()):
            if not s:
                continue
            s.sort()
            n = len(s)
            out[name] = {"n": n, "p50": round(s[n // 2], 2), "p95": round(s[min(n - 1, int(n * 0.95))], 2),
                         "p99": round(s[min(n - 1, int(n * 0.99))], 2), "max": round(s[-1], 2)}
        return out


def pack(kind: int, header: dict | None = None, payload: bytes = b"") -> bytes:
    h = json.dumps(header or {}, separators=(",", ":")).encode()
    body = struct.pack("<BH", kind, len(h)) + h + bytes(payload)
    return struct.pack("<I", len(body)) + body


def _read_exact(sock, n: int) -> bytes:
    data = bytearray()
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise EOFError
        data.extend(chunk)
    return bytes(data)


def read_message(sock):
    """(kind, header, payload); EOFError when the other side closed."""
    size = struct.unpack("<I", _read_exact(sock, 4))[0]
    if size < 3 or size > MAX_MESSAGE:
        raise EOFError("bad message size")
    body = _read_exact(sock, size)
    kind, hlen = struct.unpack_from("<BH", body)
    header = json.loads(body[3:3 + hlen] or b"{}")
    return kind, header, body[3 + hlen:]


class _Link:
    """One connected worker, as the main process sees it."""

    def __init__(self, router: "Router", index: int, sock) -> None:
        self.router = router
        self.index = index
        self.sock = sock
        self.lock = threading.Lock()
        self.status: dict = {}
        self.status_at = 0.0
        self.alive = True
        self.relays: dict = {}          # conn id -> push(payload) of the player's match link
        self.hops = HopStats()

    def send(self, kind: int, header: dict | None = None, payload: bytes = b"") -> bool:
        if not self.alive:
            return False
        data = pack(kind, header, payload)
        try:
            with self.lock:
                self.sock.sendall(data)
            return True
        except OSError:
            self.alive = False
            return False

    def fresh(self) -> bool:
        return self.alive and time.monotonic() - self.status_at < STATUS_STALE


# Called (main process) with the match link's session when the player's game
# sends LeaveGame 83 into a worker's match: login_flow keeps a room's early
# leaver out of the room it would otherwise go back to (room_back_after_match).
ON_LEAVE = None


class _TCPRelay:
    """A player's match link, relayed to a worker."""

    def __init__(self, link: _Link, conn_id: int, session) -> None:
        self.link, self.conn_id, self.session = link, conn_id, session

    def frame(self, frame) -> None:
        if frame.payload[:1] == b"\x83" and ON_LEAVE is not None:
            try:
                ON_LEAVE(self.session)
            except Exception:
                pass
        self.link.send(K_TCP, {"c": self.conn_id, "f": int(frame.flags), "t": _stamp()}, frame.payload)

    def close(self) -> None:
        self.link.relays.pop(self.conn_id, None)
        self.link.send(K_CLOSE, {"c": self.conn_id})


class Router:
    """Main process: starts the workers, hands launches to them, relays."""

    def __init__(self, count: int, sock_path: str, worker_argv: list, log=None) -> None:
        self.count = int(count)
        self.sock_path = sock_path
        self.worker_argv = list(worker_argv)
        self.log = log
        self.links: dict = {}               # worker index -> _Link
        self.assigned: dict = {}            # launch id (bytes) -> worker index
        self.accounts: dict = {}            # launch id (bytes) -> account id, for unassign_account
        self.procs: dict = {}               # worker index -> Popen
        self._conn_ids = 0
        self._lock = threading.Lock()
        self._closed = False
        # set by login_flow: on_message(index, kind, header, payload) for
        # results, e1, finished and lobby pushes; udp_push(launch, payload)
        self.on_message = None
        self.udp_push = None

    # -- lifecycle ---------------------------------------------------------
    def start(self) -> "Router":
        self.key = ""
        if _use_tcp():
            self.key = secrets.token_hex(32)
            self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.server.bind(("127.0.0.1", 0))
            self.sock_path = f"tcp:{self.server.getsockname()[1]}"
        else:
            try:
                os.unlink(self.sock_path)
            except OSError:
                pass
            self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.server.bind(self.sock_path)
            os.chmod(self.sock_path, 0o600)
        self.server.listen(16)
        threading.Thread(target=self._accept, daemon=True, name="workers-accept").start()
        for i in range(1, self.count + 1):
            self._spawn(i)
        threading.Thread(target=self._watch, daemon=True, name="workers-watch").start()
        return self

    def close(self) -> None:
        self._closed = True
        for p in self.procs.values():
            try:
                p.terminate()
            except OSError:
                pass
        for p in self.procs.values():
            try:
                p.wait(5)
            except Exception:
                try:
                    p.kill()
                except OSError:
                    pass
        try:
            self.server.close()
            os.unlink(self.sock_path)
        except OSError:
            pass

    def _spawn(self, index: int) -> None:
        argv = self.worker_argv + ["--worker-index", str(index), "--worker-socket", self.sock_path]
        env = dict(os.environ, IRONSIGHT_WORKER=str(index), PYTHONUNBUFFERED="1")
        if getattr(self, "key", ""):
            env[LINK_KEY] = self.key
        self.procs[index] = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL)
        self._log("worker_started", worker=index, pid=self.procs[index].pid)

    def _watch(self) -> None:
        while not self._closed:
            time.sleep(RESPAWN_DELAY)
            for i, p in list(self.procs.items()):
                if p.poll() is not None and not self._closed:
                    self._log("worker_exited", worker=i, code=p.returncode)
                    link = self.links.pop(i, None)
                    if link is not None:
                        link.alive = False
                    self._drop_worker(i)
                    self._spawn(i)

    def _drop_worker(self, index: int) -> None:
        for launch, w in list(self.assigned.items()):
            if w == index:
                self.assigned.pop(launch, None)
                self.accounts.pop(launch, None)

    def _accept(self) -> None:
        while not self._closed:
            try:
                sock, _ = self.server.accept()
            except OSError:
                return
            try:
                threading.Thread(target=self._serve, args=(sock,), daemon=True, name="worker-link").start()
            except (RuntimeError, MemoryError):          # no more threads right now: the next ones still count
                sock.close()
                time.sleep(0.05)

    def _serve(self, sock) -> None:
        try:
            kind, header, _p = read_message(sock)
        except (EOFError, OSError, ValueError):
            sock.close()
            return
        if kind != K_HELLO or not hmac.compare_digest(str(header.get("k") or ""), getattr(self, "key", "")):
            sock.close()
            return
        if getattr(self, "key", ""):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        index = int(header.get("w", 0))
        link = _Link(self, index, sock)
        old = self.links.get(index)
        if old is not None:
            old.alive = False
        self.links[index] = link
        self._log("worker_ready", worker=index, pid=header.get("pid"))
        try:
            while True:
                kind, header, payload = read_message(sock)
                self._from_worker(link, kind, header, payload)
        except (EOFError, OSError, ValueError):
            pass
        finally:
            link.alive = False
            for push in list(link.relays.values()):
                try:
                    push(None)
                except Exception:
                    pass
            link.relays.clear()
            if self.links.get(index) is link:
                self.links.pop(index, None)
                self._drop_worker(index)
            self._log("worker_link_closed", worker=index)

    def _from_worker(self, link: _Link, kind: int, header: dict, payload: bytes) -> None:
        if link.hops.due():
            hops = link.hops.take()
            if hops:
                self._log("hop", worker=link.index, side="main", **hops)
        if kind == K_OUT:
            push = link.relays.get(header.get("c"))
            if push is not None:
                link.hops.since_stamp("out_tcp", header)
                try:
                    push(_Payload.of(payload, int(header.get("f", 0))))
                except Exception:
                    pass
        elif kind == K_CUT:
            push = link.relays.get(header.get("c"))
            if push is not None:
                try:
                    push(None)
                except Exception:
                    pass
        elif kind == K_UDP_OUT:
            if self.udp_push is not None:
                link.hops.since_stamp("out_udp", header)
                try:
                    self.udp_push(bytes.fromhex(header["l"]), payload)
                except Exception:
                    pass
        elif kind == K_STATUS:
            link.status = header
            link.status_at = time.monotonic()
        elif self.on_message is not None:
            try:
                self.on_message(link.index, kind, header, payload)
            except Exception as exc:
                self._log("worker_message_error", worker=link.index, kind=kind,
                          error=f"{type(exc).__name__}: {exc}"[:200])

    def _log(self, ev: str, **fields) -> None:
        if self.log is not None:
            try:
                self.log.write(ev, **fields)
            except Exception:
                pass

    # -- lobby side ------------------------------------------------------------
    def ready(self) -> list:
        """Index and last status of every worker that is up."""
        return [(i, dict(l.status)) for i, l in sorted(self.links.items()) if l.fresh()]

    def assign(self, launch_id: bytes, index: int, ctx: dict) -> bool:
        link = self.links.get(index)
        if link is None or not link.fresh():
            return False
        if not link.send(K_CTX, dict(ctx, l=launch_id.hex())):
            return False
        for old in [l for l, a in self.accounts.items() if a == ctx.get("a") and l != launch_id]:
            self.assigned.pop(old, None)         # an earlier launch of this account
            self.accounts.pop(old, None)
        self.assigned[launch_id] = index
        self.accounts[launch_id] = ctx.get("a")
        while len(self.assigned) > 5000:
            gone = next(iter(self.assigned))
            self.assigned.pop(gone, None)
            self.accounts.pop(gone, None)
        self._log("worker_assign", worker=index, launch=launch_id.hex()[:8], account=ctx.get("a"),
                  mode=ctx.get("mode"), map=ctx.get("map"))
        return True

    def unassign(self, launch_id: bytes) -> None:
        self.assigned.pop(launch_id, None)
        self.accounts.pop(launch_id, None)

    def unassign_account(self, account_id) -> None:
        for launch in [l for l, a in self.accounts.items() if a == account_id]:
            self.unassign(launch)

    def worker_of(self, launch_id: bytes):
        return self.assigned.get(launch_id)

    def tell(self, launch_id: bytes, kind: int, header: dict | None = None, payload: bytes = b"") -> bool:
        index = self.assigned.get(launch_id)
        link = self.links.get(index) if index is not None else None
        return link is not None and link.send(kind, dict(header or {}, l=launch_id.hex()), payload)

    # -- lanes side ------------------------------------------------------------
    def tcp_route(self, session, frame, push):
        """A relay for this primary-lane connection when it is the match link
        (EnterGame 77 first) of a launch handed to a worker, else None."""
        if frame.opcode != 0x77:
            return None
        index = self.assigned.get(session.launch_id)
        link = self.links.get(index) if index is not None else None
        if link is None or not link.alive:
            return None
        with self._lock:
            self._conn_ids += 1
            conn_id = self._conn_ids
        link.relays[conn_id] = push
        link.send(K_OPEN, {"c": conn_id, "l": session.launch_id.hex(), "a": session.account_id,
                           "p": str(session.peer[0]) if session.peer else ""})
        return _TCPRelay(link, conn_id, session)

    def udp_route(self, launch_id: bytes):
        index = self.assigned.get(launch_id)
        link = self.links.get(index) if index is not None else None
        return link if link is not None and link.alive else None

    def udp_in(self, link: _Link, launch_id: bytes, account_id: int, addr, payload: bytes) -> None:
        link.send(K_UDP, {"l": launch_id.hex(), "a": account_id, "p": [addr[0], addr[1]] if addr else None,
                          "t": _stamp()}, payload)


class _Payload(bytes):
    """A frame payload with the frame flags the lane's sender reads."""
    frame_flags = 0

    @classmethod
    def of(cls, data: bytes, flags: int):
        p = cls(data)
        p.frame_flags = flags
        return p


# ---------------------------------------------------------------------------
# Worker side


class _WorkerSession:
    """What the match rules see of a relayed connection (lanes.Session's fields)."""
    __slots__ = ("launch_id", "account_id", "lane", "peer", "push", "__weakref__")

    def __init__(self, launch_id, account_id, lane, peer, push) -> None:
        self.launch_id, self.account_id, self.lane, self.peer, self.push = launch_id, account_id, lane, peer, push


class PipeUDP:
    """lanes.ACTIVE_UDP_LANE in a worker: pushes go back through the main process."""

    def __init__(self, client: "WorkerClient") -> None:
        self.client = client

    def push(self, launch_id: bytes, payload: bytes) -> bool:
        return self.client.send(K_UDP_OUT, {"l": launch_id.hex(), "t": _stamp()}, payload)


class WorkerClient:
    """A match worker's end of the local socket."""

    # login_flow reloads this module with itself, but a running worker keeps
    # the class it started with: the instance's class says which code it runs
    CODE_VERSION = 2

    def __init__(self, index: int, sock_path: str, tcp_handler, udp_handler, log=None) -> None:
        self.index = int(index)
        self.sock_path = sock_path
        self.tcp_handler = tcp_handler
        self.udp_handler = udp_handler
        self.log = log
        self.lock = threading.Lock()
        self.sessions: dict = {}            # conn id -> _WorkerSession
        self.sock = None
        self.on_message = None              # login_flow: ctx, exit, call
        self.status_fn = None               # login_flow: () -> dict
        self.hops = HopStats()
        # Each match link on its own thread and the UDP on another, as in the
        # main process (lanes: a thread per connection). Before (Nov 8:
        # Nov 7 16-22 UTC, 643 hop lines) one thread took every message in
        # turn, so a slow frame (a player joining: 300-600 ms, almost every
        # minute in worker 1) held everyone's movement and shots behind it:
        # in_udp p99 47 ms, spikes to 1.4 s. False = the old way.
        self.threaded = True
        self._conn_q: dict = {}             # conn id -> its queue (threaded)
        self._udp_q = None

    def connect(self, timeout: float = 30.0) -> "WorkerClient":
        deadline = time.monotonic() + timeout
        while True:
            tcp = self.sock_path.startswith("tcp:")
            s = socket.socket(socket.AF_INET if tcp else socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                s.connect(("127.0.0.1", int(self.sock_path[4:])) if tcp else self.sock_path)
                if tcp:
                    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                break
            except OSError:
                s.close()
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.2)
        self.sock = s
        key = os.environ.get(LINK_KEY, "") if self.sock_path.startswith("tcp:") else ""
        self.send(K_HELLO, {"w": self.index, "pid": os.getpid(), **({"k": key} if key else {})})
        return self

    def send(self, kind: int, header: dict | None = None, payload: bytes = b"") -> bool:
        data = pack(kind, header, payload)
        try:
            with self.lock:
                self.sock.sendall(data)
            return True
        except (OSError, AttributeError):
            return False

    def run(self) -> None:
        """Serve until the main process goes away (then this worker exits)."""
        threading.Thread(target=self._status_loop, daemon=True, name="worker-status").start()
        if self.threaded:
            self._udp_q = queue.SimpleQueue()
            threading.Thread(target=self._queue_loop, args=(None, self._udp_q), daemon=True,
                             name="worker-udp").start()
        try:
            while True:
                kind, header, payload = read_message(self.sock)
                if self.threaded:
                    self._dispatch(kind, header, payload)
                else:
                    self._safe(kind, header, payload)
        except (EOFError, OSError, ValueError):
            pass

    def _safe(self, kind: int, header: dict, payload: bytes) -> None:
        try:
            self._message(kind, header, payload)
        except Exception as exc:
            self._log("worker_error", kind=kind, error=f"{type(exc).__name__}: {exc}"[:200])

    def _dispatch(self, kind: int, header: dict, payload: bytes) -> None:
        """(threaded) A match link's open, frames and close go to its own
        thread, in order; datagrams to the UDP thread; the rest (ctx, exit,
        call) are done here at once, so a ctx is in before its player's
        frames."""
        if kind == K_UDP:
            self._udp_q.put((kind, header, payload))
            return
        if kind in (K_OPEN, K_TCP, K_CLOSE):
            c = header.get("c")
            q = self._conn_q.get(c)
            if q is None:
                if kind != K_OPEN:
                    self._safe(kind, header, payload)     # no such link (any more): nothing to do
                    return
                q = queue.SimpleQueue()
                self._conn_q[c] = q
                threading.Thread(target=self._queue_loop, args=(c, q), daemon=True,
                                 name=f"worker-link-{c}").start()
            q.put((kind, header, payload))
            return
        self._safe(kind, header, payload)

    def _queue_loop(self, conn_id, q) -> None:
        """One link's messages (conn_id) or the datagrams (None), in order;
        a link's thread ends with the link."""
        while True:
            kind, header, payload = q.get()
            self._safe(kind, header, payload)
            if conn_id is not None and (kind == K_CLOSE or conn_id not in self.sessions):
                if self._conn_q.get(conn_id) is q:
                    self._conn_q.pop(conn_id, None)
                return

    def _status_loop(self) -> None:
        while True:
            st = {}
            if self.status_fn is not None:
                try:
                    st = self.status_fn() or {}
                except Exception as exc:
                    st = {"error": f"{type(exc).__name__}: {exc}"[:200]}
            st["w"] = self.index
            if not self.send(K_STATUS, st):
                return
            if self.hops.due():
                hops = self.hops.take()
                if hops:
                    self._log("hop", side="worker", **hops)
            time.sleep(STATUS_EVERY)

    def _message(self, kind: int, header: dict, payload: bytes) -> None:
        if kind == K_OPEN:
            conn_id = header["c"]

            def push(p, conn_id=conn_id):
                if conn_id not in self.sessions:
                    raise OSError("connection closed")
                self.send(K_OUT, {"c": conn_id, "f": int(getattr(p, "frame_flags", 0)), "t": _stamp()}, p)
            self.sessions[conn_id] = _WorkerSession(bytes.fromhex(header["l"]), int(header["a"]), "primary",
                                                    (header.get("p") or "", 0), push)
        elif kind == K_TCP:
            sess = self.sessions.get(header["c"])
            if sess is None:
                return
            start = time.monotonic()
            self.hops.since_stamp("in_tcp", header, start)
            frame = Frame(int(header.get("f", 0)), payload)
            try:
                for reply in self.tcp_handler(sess, frame):
                    sess.push(reply)
            except ConnectionAbortedError:
                self.sessions.pop(header["c"], None)
                self.send(K_CUT, {"c": header["c"]})
                self._closed(sess)
            finally:
                self.hops.add("busy_tcp", (time.monotonic() - start) * 1000.0)
        elif kind == K_CLOSE:
            sess = self.sessions.pop(header["c"], None)
            if sess is not None:
                self._closed(sess)
        elif kind == K_UDP:
            start = time.monotonic()
            self.hops.since_stamp("in_udp", header, start)
            launch = bytes.fromhex(header["l"])
            addr = tuple(header["p"]) if header.get("p") else ("", 0)
            sess = _WorkerSession(launch, int(header["a"]), "udp", addr, None)
            client = self
            try:
                for reply in self.udp_handler(sess, payload):
                    client.send(K_UDP_OUT, {"l": header["l"], "t": _stamp()}, reply)
            finally:
                self.hops.add("busy_udp", (time.monotonic() - start) * 1000.0)
        elif self.on_message is not None:
            self.on_message(kind, header, payload)

    def _closed(self, sess) -> None:
        closed = getattr(self.tcp_handler, "closed", None)
        if closed is not None:
            try:
                closed(sess)
            except Exception as exc:
                self._log("tcp_close_hook_failed", lane="primary", error=type(exc).__name__)

    def _log(self, ev: str, **fields) -> None:
        if self.log is not None:
            try:
                self.log.write(ev, worker=self.index, **fields)
            except Exception:
                pass


def worker_index() -> int:
    """This process's worker number (0 = the main process)."""
    try:
        return int(os.environ.get("IRONSIGHT_WORKER") or 0)
    except ValueError:
        return 0


def python() -> str:
    return sys.executable
