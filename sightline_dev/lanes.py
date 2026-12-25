# SPDX-License-Identifier: AGPL-3.0-only
"""Game-side listeners: TCP lanes (TLS + launch preface) and the UDP lane.

Both validate the launch credential issued by the auth service, then hand the
unwrapped retail bytes to a ``FrameHandler``. The default handler only logs, so
running the real game against it records exactly which opcodes it sends.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
import queue
import select
import socket
import ssl
import struct
import threading
import time
from typing import Callable, Iterable

from ironsight_retail.protocol import Frame, FrameDecoder, encode_frame
from ironsight_retail.relay_identity import (
    LaunchAuthenticationError,
    LaunchCredential,
    RelayDirection,
    RelayIdentityError,
    RelayLane,
    SequenceReplayWindow,
    TCP_PREFACE_SIZE,
    UDPAEADContext,
    UDPEnvelopeMode,
    build_udp_aead_context,
    encode_udp_datagram,
    parse_tcp_preface,
    parse_udp_datagram,
    verify_tcp_preface,
    verify_udp_datagram,
)

from . import trafficwatch
from .eventlog import EventLog
from .store import AccountStore
from .tlsserver import ThreadedTLSServer

MAX_LOGGED_HEX_BYTES = 4096


class RejectLog:
    """(Dec 21, the public release) Refused connections and datagrams in the event log, at most PER_PEER a minute for
    one address and PER_MINUTE for all: anyone can send those without an account (a datagram's address can be made
    up too), and each one was a line on the disk. How many weren't written is said once a minute."""
    PER_PEER, PER_MINUTE = 20, 300

    def __init__(self, log) -> None:
        self._log, self._lock = log, threading.Lock()
        self._start, self._all, self._peers, self._left = 0.0, 0, {}, 0

    def write(self, event: str, peer: str, **fields) -> None:
        now = time.monotonic()
        left = 0
        with self._lock:
            if now - self._start >= 60.0:
                left, self._start, self._all, self._peers, self._left = self._left, now, 0, {}, 0
            n = self._peers.get(peer, 0)
            say = n < self.PER_PEER and self._all < self.PER_MINUTE
            if say:
                self._peers[peer] = n + 1
                self._all += 1
            else:
                self._left += 1
        if left:
            self._log.write("rejects_not_logged", count=left)
        if say:
            self._log.write(event, peer=peer, **fields)
GREETING_GRACE_SECONDS = 0.5
# Game launches that have been to this server's lobby (a channel connection).
# Only those can open a match connection, which speaks first (EnterGame 77);
# a launch that hasn't is logging in and waits for the greeting. Oct 25
# logs: all 34 match connections came after the launch's channel
# connection, all 13 logins before one. Every login waited out the 0.5 s
# grace for nothing.
CHANNEL_LAUNCHES: "OrderedDict[bytes, None]" = OrderedDict()
CHANNEL_LAUNCHES_LIMIT = 50000
TCP_IDLE_SECONDS = 3600.0
# Heartbeat (Oct 27, a player's group). The official server sent a one-byte 07 on its
# connections every 30-40 s (18,276 of them in 135.6 h of recordings) and the
# game answers each with a 07 of its own (OnRecv case 07, 0x1402d6894). Ours
# sent nothing: a lobby (channel) connection carries nothing through a whole
# match, and some players' networks drop a TCP connection idle for a few
# minutes. At the match's end the game sent its results request (e1) into the
# dead connection, the relay gave up ~20 s later, and the game said
# "Disconnected from the server" and closed (OnDisconnect 0x1402d7f90, the
# channel link: msg0010031, Confirm quits). 25 of that group's 30 lost results
# had the lobby connection idle 284-744 s. Now a lane with nothing to send
# for HEARTBEAT_SECONDS sends 07.
HEARTBEAT_SECONDS = 30.0
HEARTBEAT = b"\x07"
HEARTBEAT_LANES = ("channel", "primary")
# and the kernel notices a dead connection in minutes, not the 2-hour default
KEEPALIVE = (("TCP_KEEPIDLE", 30), ("TCP_KEEPINTVL", 10), ("TCP_KEEPCNT", 6),
             ("TCP_USER_TIMEOUT", 60000))
# The match (primary) connection of each game launch, for measuring the
# player's real ping (Oct 22: every player showed a fixed 30 ms).
LAUNCH_SOCKETS: dict = {}
# Connections a lane takes at once (each holds a slot until it closes). It
# was the TLS server's 128, and the old match connections of players who
# had played several matches stayed open (one account held 6): Nov 9, all 128 primary slots were taken and every login and
# every match join was refused without a word, until two players quit.
LANE_MAX_CONNECTIONS = 1024
# One match connection per account: a new one (EnterGame 77 first) closes
# the account's older match connections, of this launch or an earlier one,
# once the new one's EnterGame has been handled (the player's match record
# then has the new connection, so the old one's close drops nobody).
SUPERSEDE_MATCH_CONNECTIONS = True
MATCH_CONNS: dict = {}          # account id -> (conn, close function)
MATCH_CONNS_LOCK = threading.Lock()
ENTER_GAME = 0x77
# Outgoing UDP is logged one datagram in this many (0 = none, 1 = all, for
# protocol comparisons). login_flow sets it from match_settings.json
# "udp_log_every" on the fly, so it changes without a restart.
UDP_SENT_LOG_EVERY = 30
# Accounts logged in full, to look into a report (Nov 22): every datagram sent to them is logged, not one in UDP_SENT_LOG_EVERY.
# login_flow sets it from match_settings.json "watch_accounts". Log only.
WATCH_ACCOUNTS: frozenset = frozenset()


# The ping shown (Nov 9, the owner): the
# kernel's smoothed round trip of the match connection runs ~15 ms above the
# connection's own minimum for nearly every player (the net lines: rtt_ms vs
# min_rtt_ms), because the player's Windows holds back its ACKs of our
# sparse TCP frames (delayed ACK) and each held-back ACK counts as network
# time. The shown ping takes PING_DELACK_MS off the smoothed time, never
# going under the connection's minimum (login_flow sets it from
# match_settings "ping_delack_ms"; 0: the smoothed time as before).
PING_DELACK_MS = 15.0


def tcp_rtt_ms(launch_id: bytes):
    """The player's ping from their match connection's TCP_INFO (Linux:
    tcpi_rtt, smoothed, at offset 68; tcpi_min_rtt at 148; microseconds):
    the smoothed time less PING_DELACK_MS, at least the minimum; or None."""
    conn = LAUNCH_SOCKETS.get(launch_id)
    if conn is None or not hasattr(socket, "TCP_INFO"):
        return None
    try:
        info = conn.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, 152)
        srtt = struct.unpack_from("<I", info, 68)[0] / 1000.0
        if len(info) < 152 or PING_DELACK_MS <= 0:
            return srtt
        least = struct.unpack_from("<I", info, 148)[0] / 1000.0
        if least <= 0:
            return srtt
        return max(min(least, srtt), srtt - PING_DELACK_MS)
    except (OSError, struct.error, ValueError):
        return None


SEND_WINDOW_BYTES = 16 * 1024      # at most this much per SEND_WINDOW_SECONDS to one player
SEND_WINDOW_SECONDS = 0.01
MAX_SEND_BACKLOG = 5000    # frames waiting to go out before a connection is dropped

def tune_socket(conn) -> None:
    """Options for an accepted match connection: keepalive (notice players whose connection died without closing),
    no Nagle (send each game frame at once: with Nagle a small frame waited for the ACK of the previous one, and
    Windows delays ACKs up to 200 ms: choppy movement and hitlag over the internet, Oct 22, first match on the rented
    server; loopback/LAN hid it)."""
    try:
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        for opt, value in KEEPALIVE:
            if hasattr(socket, opt):
                conn.setsockopt(socket.IPPROTO_TCP, getattr(socket, opt), value)
    except OSError:
        pass
    try:
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
# How far a player's PC clock may be from ours. The preface is HMAC-signed
# with the launch's own key and arrives inside TLS, and its nonce is
# remembered (below), so the clock check is only a second line against
# replay. 30 s (the library default) turned away players whose Windows clock
# had drifted: they sat on the title screen with a spinner (Oct 24: players, about 40 s slow, Windows time sync failing in China).
LANE_CLOCK_SKEW_SECONDS = 3600
# nonces are kept for the whole window a preface could be accepted in
_NONCE_MEMORY_SECONDS = 2 * LANE_CLOCK_SKEW_SECONDS + 120
_NONCE_MEMORY_LIMIT = 50000


@dataclass(slots=True)
class Session:
    launch_id: bytes
    account_id: int
    lane: str
    peer: tuple
    # Send a payload (opcode first) to this client at any time, from any
    # thread. Set by the lane; used to push messages to other players.
    push: Callable[[bytes], None] | None = None


# The running UDP lane, so rules can push datagrams to other players.
ACTIVE_UDP_LANE: "UDPLane | None" = None

# Several matches on one server (workers.py): the main process's Router, which
# takes the match link and UDP of a game launch it handed to a match worker.
# None in a server without workers, and in the workers themselves.
ROUTER = None


# A handler returns zero or more reply payloads (each starting with its opcode
# byte for TCP; raw retail datagrams for UDP).
TCPFrameHandler = Callable[[Session, Frame], Iterable[bytes]]
UDPDatagramHandler = Callable[[Session, bytes], Iterable[bytes]]


def log_only_tcp(session: Session, frame: Frame) -> Iterable[bytes]:
    return ()


def log_only_udp(session: Session, payload: bytes) -> Iterable[bytes]:
    return ()


# (Dec 23, the security audit) A new password ends the account's sign-ins in the database; whoever was in the game with the
# old one played on until they left. The open connections of each launch are looked at every ENDED_LOOK_SECONDS now, and cut
# when it was ended before its time (store.launch_ended). A database that can't be read cuts nobody.
ENDED_LOOK_SECONDS = 20.0
_OPEN: dict = {}                 # (store, launch id) -> [expires_at, open connections, log]
_OPEN_LOCK = threading.Lock()
_open_thread = None


def _launch_open(store, launch_id: bytes, conn, log) -> None:
    global _open_thread
    if not hasattr(store, "launch_ended"):
        return
    try:
        found = getattr(store, "lookup_launch_local", store.lookup_launch)(launch_id)
    except Exception:
        return
    if found is None:
        return
    with _OPEN_LOCK:
        _OPEN.setdefault((store, launch_id), [found[0].expires_at, [], log])[1].append(conn)
        if _open_thread is None:
            _open_thread = threading.Thread(target=_look_loop, daemon=True, name="ended-launches")
            _open_thread.start()


def _launch_closed(store, launch_id: bytes, conn) -> None:
    with _OPEN_LOCK:
        rec = _OPEN.get((store, launch_id))
        if rec is not None:
            rec[1][:] = [c for c in rec[1] if c is not conn]
            if not rec[1]:
                del _OPEN[(store, launch_id)]


def _look_loop() -> None:
    while True:
        time.sleep(ENDED_LOOK_SECONDS)
        look_for_ended()


def look_for_ended() -> int:
    """Cut the connections of launches that were ended; how many launches."""
    with _OPEN_LOCK:
        now_open = [(store, launch, rec[0], list(rec[1]), rec[2]) for (store, launch), rec in _OPEN.items()]
    n = 0
    for store, launch, expires_at, conns, log in now_open:
        try:
            if not store.launch_ended(launch, expires_at):
                continue
        except Exception:
            continue
        n += 1
        log.write("launch_ended", launch=launch.hex()[:8], connections=len(conns))
        udp = ACTIVE_UDP_LANE
        if udp is not None and udp._store is store:
            udp.forget(launch)
        for conn in conns:
            cut(conn)
    return n


def cut(conn) -> None:
    """Shut a lane connection down (both ways) from any thread. Not
    SSLSocket.shutdown: that drops the TLS layer first, so the connection's
    reader then read the ciphertext still in the socket as game frames and
    logged tcp_bad_frame ("declared payload exceeds limit", 17 03 03 ...: a
    TLS record header) for every player cut by a send error, a full backlog
    or a ban (Oct 30, TLS two-way test under load; Oct 29). With
    the TLS layer kept, the reader gets the end of the stream instead."""
    try:
        if isinstance(conn, socket.socket):     # SSLSocket included: skip its override
            socket.socket.shutdown(conn, socket.SHUT_RDWR)
        else:
            conn.shutdown(socket.SHUT_RDWR)
    except (OSError, ValueError):
        pass


# A connection says whose it is within this many seconds, however it comes: one byte every 9 s held its place 12 minutes
PREFACE_SECONDS = 15.0


def _read_exact(sock: socket.socket, size: int, seconds: float = PREFACE_SECONDS) -> bytes:
    data = bytearray()
    until = time.monotonic() + seconds
    while len(data) < size:
        if time.monotonic() > until:
            raise EOFError
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise EOFError
        data.extend(chunk)
    return bytes(data)


class _TLSIO:
    """One TLS connection used from two threads (the lane's reader and its
    sender). OpenSSL must not read and write the same connection at the same
    time: under two-way load the reader sometimes got EAGAIN
    (BlockingIOError) and dropped a healthy player, and records could be
    corrupted (TLS stress test, Oct 21). The socket is non-blocking and
    every TLS call runs under one lock; waiting happens outside it."""

    def __init__(self, conn: ssl.SSLSocket) -> None:
        self.conn = conn
        self.lock = threading.Lock()
        conn.setblocking(False)

    def _wait(self, want_write: bool, timeout: float) -> None:
        try:
            if want_write:
                select.select([], [self.conn], [], timeout)
            else:
                select.select([self.conn], [], [], timeout)
        except (OSError, ValueError):   # closed meanwhile: the next TLS call reports it
            time.sleep(min(timeout, 0.05))

    def recv(self, timeout: float) -> bytes | None:
        """Up to 64 KB; b"" when the peer closed; None after `timeout` s of silence."""
        deadline = time.monotonic() + timeout
        while True:
            with self.lock:
                try:
                    return self.conn.recv(65536)
                except ssl.SSLWantWriteError:
                    want_write = True
                except (ssl.SSLWantReadError, BlockingIOError, InterruptedError):
                    want_write = False
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            self._wait(want_write, min(left, 1.0))

    def sendall(self, data: bytes, timeout: float = 30.0) -> None:
        view = memoryview(data)
        deadline = time.monotonic() + timeout
        while view:
            with self.lock:
                try:
                    sent = self.conn.send(view)
                    view = view[sent:]
                    continue
                except ssl.SSLWantReadError:
                    want_write = False
                except (ssl.SSLWantWriteError, BlockingIOError, InterruptedError):
                    want_write = True
            if time.monotonic() > deadline:
                raise TimeoutError("send timed out")
            self._wait(want_write, 0.5)


class TCPLane:
    def __init__(
        self,
        store: AccountStore,
        lane: RelayLane,
        cert_path: str,
        key_path: str,
        host: str,
        port: int,
        log: EventLog,
        handler: TCPFrameHandler = log_only_tcp,
        greeting: bytes | None = None,
    ) -> None:
        self._store = store
        self._lane = lane
        # Payload (opcode first) sent as soon as a launch is verified. The
        # retail login server speaks first: opcode 0x26 sub 0 makes the client
        # answer with its version (found in ironsight.exe's login dispatcher).
        self._greeting = greeting
        self._log = log
        self._rejects = RejectLog(log)
        self._handler = handler
        self._seen: OrderedDict[tuple[bytes, bytes], float] = OrderedDict()
        self._seen_lock = threading.Lock()
        self._server = ThreadedTLSServer(
            host,
            port,
            cert_path,
            key_path,
            self._serve,
            on_error=lambda exc: log.write(
                "tcp_error", lane=lane.wire_name, error=type(exc).__name__
            ),
            max_connections=LANE_MAX_CONNECTIONS,
            on_full=lambda refused: log.write(
                "tcp_full", lane=lane.wire_name, refused=refused, limit=LANE_MAX_CONNECTIONS
            ),
        )
        self.host, self.port = self._server.host, self._server.port

    def start(self) -> "TCPLane":
        self._server.start()
        return self

    def close(self) -> None:
        self._server.close()

    def _fresh_nonce(self, launch_id: bytes, nonce: bytes) -> bool:
        now = time.time()
        with self._seen_lock:
            while self._seen and (
                len(self._seen) > _NONCE_MEMORY_LIMIT
                or next(iter(self._seen.values())) < now - _NONCE_MEMORY_SECONDS
            ):
                self._seen.popitem(last=False)
            key = (launch_id, nonce)
            if key in self._seen:
                return False
            self._seen[key] = now
            return True

    def _serve(self, conn: ssl.SSLSocket, peer: tuple) -> None:
        name = self._lane.wire_name
        conn.settimeout(10.0)
        tune_socket(conn)
        try:
            wire = _read_exact(conn, TCP_PREFACE_SIZE)
            preface = parse_tcp_preface(wire)
            # a regional server's store may ask the main server about a
            # launch it doesn't know (regionlink.MirrorStore), per address
            lookup_for = getattr(self._store, "lookup_launch_for", None)
            found = (lookup_for(preface.launch_id, peer[0]) if lookup_for is not None
                     else self._store.lookup_launch(preface.launch_id))
            if found is None:
                raise LaunchAuthenticationError("unknown launch")
            credential, account_id = found
            verify_tcp_preface(wire, credential, expected_lane=self._lane, max_clock_skew=LANE_CLOCK_SKEW_SECONDS)
            if not self._fresh_nonce(preface.launch_id, preface.nonce):
                raise LaunchAuthenticationError("replayed preface")
        except (RelayIdentityError, EOFError, ValueError) as exc:
            # the reason too (Oct 24: a player stuck on Connect, the log
            # only said LaunchAuthenticationError: clock skew or unknown launch?)
            # how far off the player's clock is (+ = ahead of ours), when the
            # preface could be read
            try:
                clock = int(parse_tcp_preface(wire).timestamp - time.time())
            except Exception:
                clock = None
            self._rejects.write("tcp_rejected", lane=name, peer=peer[0], error=type(exc).__name__,
                                reason=str(exc)[:80], clock_offset_s=clock)
            return
        io = _TLSIO(conn)
        self._session(conn, io, preface.launch_id, account_id, peer)

    def _session(self, conn, io, launch_id: bytes, account_id, peer: tuple) -> None:
        """A checked connection's life."""
        name = self._lane.wire_name
        session = Session(launch_id, account_id, name, peer)
        if self._lane == RelayLane.PRIMARY:
            LAUNCH_SOCKETS[launch_id] = conn
        elif self._lane == RelayLane.CHANNEL:
            CHANNEL_LAUNCHES[launch_id] = None
            while len(CHANNEL_LAUNCHES) > CHANNEL_LAUNCHES_LIMIT:
                CHANNEL_LAUNCHES.popitem(last=False)
        launch = launch_id.hex()[:8]
        # Outgoing frames go through a queue and one sender thread per
        # connection, so a slow or half-dead player (full send buffer) never
        # blocks the thread that pushed to it (the shared UDP thread, timers,
        # other players' handlers). Too much backlog = the player is gone.
        outq: queue.Queue = queue.Queue()
        alive = [True]

        beat = HEARTBEAT_SECONDS if name in HEARTBEAT_LANES else None

        watch = trafficwatch.Watch(self._log.write, lane=name, launch=launch)

        def sender() -> None:
            window_start, window_bytes = time.monotonic(), 0
            while True:
                try:
                    payload = outq.get(timeout=beat)
                except queue.Empty:
                    try:
                        io.sendall(encode_frame(HEARTBEAT, flags=0))
                    except OSError as exc:
                        self._log.write("tcp_send_error", lane=name, launch=launch,
                                        error=f"heartbeat: {type(exc).__name__}: {exc}"[:200])
                        alive[0] = False
                        cut(conn)
                        return
                    continue
                if payload is None:
                    return
                # Pace bursts (the match opening and map reset are 50-150 KB
                # in a few ms). The launcher's TLS relay buffers at most 64 KB
                # of server data; if that fills while the game is sending (its
                # 85/93 at join) the relay gives up ("cannot progress within
                # relay buffer limits") and the game shows "Disconnected"
                # (Oct 21 Mart and 10:03 Outpost joins).
                now = time.monotonic()
                if now - window_start >= SEND_WINDOW_SECONDS:
                    window_start, window_bytes = now, 0
                elif window_bytes >= SEND_WINDOW_BYTES:
                    time.sleep(max(0.0, SEND_WINDOW_SECONDS - (now - window_start)))
                    window_start, window_bytes = time.monotonic(), 0
                window_bytes += len(payload) + 3
                try:
                    frame = encode_frame(payload, flags=int(getattr(payload, "frame_flags", 0)) & 0xFF)
                except Exception as exc:
                    # a frame we can't encode (empty, too long): drop it and
                    # keep the connection; this used to end the sender thread
                    # silently and the lane closed once the backlog filled
                    self._log.write("tcp_send_dropped", lane=name, launch=launch,
                                    opcode=payload[0] if payload else -1, length=len(payload),
                                    error=f"{type(exc).__name__}: {exc}")
                    continue
                try:
                    io.sendall(frame)
                except OSError as exc:
                    self._log.write("tcp_send_error", lane=name, launch=launch,
                                    error=f"{type(exc).__name__}: {exc}"[:200])
                    alive[0] = False
                    cut(conn)
                    return
                if watch.note("out", payload):
                    continue                       # the same message again and again (msg_flood says so)
                if getattr(payload, "frame_flags", 0):
                    self._log.write("tcp_sent", lane=name, launch=launch, opcode=payload[0],
                                    hex=payload[:MAX_LOGGED_HEX_BYTES].hex(), flags=int(payload.frame_flags))
                else:
                    self._log.write("tcp_sent", lane=name, launch=launch, opcode=payload[0],
                                    hex=payload[:MAX_LOGGED_HEX_BYTES].hex())

        threading.Thread(target=sender, daemon=True, name=f"send-{name}-{launch}").start()

        def push(payload: bytes) -> None:
            if not alive[0]:
                raise OSError("connection closed")
            if outq.qsize() > MAX_SEND_BACKLOG:
                alive[0] = False
                self._log.write("tcp_backlog_drop", lane=name, launch=launch, pending=outq.qsize())
                cut(conn)
                raise OSError("send backlog")
            outq.put(payload)

        session.push = push
        _launch_open(self._store, launch_id, conn, self._log)
        self._log.write("tcp_open", lane=name, launch=launch, account=account_id, peer=peer[0])
        decoder = FrameDecoder()
        pending = b""
        if self._greeting:
            # Login connections wait for the server to speak first; match
            # (game server) connections speak first with EnterGame (0x77).
            # Only greet when the client stays silent for a moment, or at
            # once when this launch hasn't been to the lobby here yet (a
            # login: see CHANNEL_LAUNCHES).
            if launch_id in CHANNEL_LAUNCHES:
                try:
                    pending = io.recv(GREETING_GRACE_SECONDS) or b""
                except OSError:
                    pending = b""
            if pending:
                self._log.write("tcp_client_first", lane=name, launch=launch)
            else:
                try:
                    io.sendall(encode_frame(self._greeting))
                except OSError:
                    pass
                self._log.write("tcp_sent", lane=name, launch=launch, opcode=self._greeting[0],
                                hex=self._greeting.hex())
        # A match link (EnterGame 77 first) of a launch the lobby handed to a
        # match worker goes to that worker, frames both ways (workers.py)
        relay = None
        first = self._lane == RelayLane.PRIMARY and ROUTER is not None
        # the first frame of a primary connection says whether it is a match
        # connection (EnterGame 77): then it replaces the account's older one
        first_frame = [self._lane == RelayLane.PRIMARY]

        def close_me() -> None:
            alive[0] = False
            cut(conn)

        def relay_push(payload) -> None:
            if payload is None:          # the worker closed it
                alive[0] = False
                cut(conn)
                return
            push(payload)
        try:
            while True:
                data = pending or io.recv(TCP_IDLE_SECONDS)
                pending = b""
                if not data:   # closed (b"") or silent for TCP_IDLE_SECONDS (None)
                    break
                for frame in decoder.feed(data):
                    if not watch.note("in", frame.payload):
                        self._log.write(
                            "tcp_frame",
                            lane=name,
                            launch=launch,
                            account=session.account_id,
                            flags=frame.flags,
                            opcode=frame.opcode,
                            length=len(frame.payload),
                            hex=frame.payload[:MAX_LOGGED_HEX_BYTES].hex(),
                        )
                    if first:
                        first = False
                        try:
                            relay = ROUTER.tcp_route(session, frame, relay_push)
                        except Exception as exc:
                            self._log.write("worker_route_error", lane=name, launch=launch,
                                            error=f"{type(exc).__name__}: {exc}"[:200])
                        if relay is not None:
                            self._log.write("worker_relay", launch=launch, account=account_id,
                                            worker=getattr(relay.link, "index", None))
                    if relay is not None:
                        relay.frame(frame)
                    else:
                        for reply in self._handler(session, frame):
                            push(reply)
                    if first_frame[0]:
                        first_frame[0] = False
                        if frame.opcode == ENTER_GAME and SUPERSEDE_MATCH_CONNECTIONS:
                            self._supersede(account_id, conn, close_me, name, launch)
        except ValueError as exc:
            self._log.write("tcp_bad_frame", lane=name, launch=launch, error=str(exc))
        except (OSError, TimeoutError) as exc:
            if not isinstance(exc, TimeoutError) and alive[0]:
                self._log.write("tcp_read_error", lane=name, launch=launch,
                                error=f"{type(exc).__name__}: {exc}"[:200])
        finally:
            outq.put(None)
            session.push = None
            _launch_closed(self._store, launch_id, conn)
            closed = getattr(self._handler, "closed", None)
            if relay is not None:
                # the worker has the player; this process's rules never saw
                # this connection
                closed = None
                try:
                    relay.close()
                except Exception:
                    pass
            if closed is not None:
                try:
                    closed(session)
                except Exception as exc:  # never let cleanup kill the lane
                    self._log.write("tcp_close_hook_failed", lane=name, error=type(exc).__name__)
            if LAUNCH_SOCKETS.get(launch_id) is conn:
                LAUNCH_SOCKETS.pop(launch_id, None)
            with MATCH_CONNS_LOCK:
                mine = MATCH_CONNS.get(account_id)
                if mine is not None and mine[0] is conn:
                    MATCH_CONNS.pop(account_id, None)
            self._log.write("tcp_close", lane=name, launch=launch)

    def _supersede(self, account_id, conn, close_me, name: str, launch: str) -> None:
        """This match connection is the account's one now; the one before
        (an earlier match's, still open) is closed."""
        with MATCH_CONNS_LOCK:
            old = MATCH_CONNS.get(account_id)
            MATCH_CONNS[account_id] = (conn, close_me)
        if old is None or old[0] is conn:
            return
        self._log.write("tcp_superseded", lane=name, launch=launch, account=account_id)
        try:
            old[1]()
        except Exception:
            pass


# One launch can reach the UDP lane through several launcher relays: the
# launcher runs one UDP relay per game region (North America direct, Europe
# through the relay server), each with its own random nonce epoch and
# sequence numbers, and a player may play one match on each. Every epoch gets
# its own replay window; datagrams with an epoch never seen before are taken
# up to MAX_UDP_ROUTES epochs per launch (Oct 24: before, any second epoch
# was refused, so a match on the second region would have had no UDP).
MAX_UDP_ROUTES = 8


@dataclass(slots=True)
class _UDPRoute:
    window: SequenceReplayWindow = field(default_factory=SequenceReplayWindow)
    addr: tuple | None = None


@dataclass(slots=True)
class _UDPState:
    credential: LaunchCredential
    account_id: int
    rx: UDPAEADContext
    tx: UDPAEADContext
    routes: dict = field(default_factory=dict)   # nonce epoch -> _UDPRoute
    # (epoch, address) of the latest accepted datagram: pushes go there.
    # One tuple, so a push from another thread never pairs one relay's
    # epoch with another relay's address.
    out: tuple | None = None
    # Never the same number twice for one launch, after a restart of the server either: the launch and the relay's epoch
    # are still the same ones then, and a number used again is the same encryption again (and the relay drops it as
    # "repeated"). So the clock, not 1. (1,024 numbers a millisecond: no server sends that many. A u64 lasts 500,000 years.)
    next_sequence: int = field(default_factory=lambda: max(1, int(time.time() * 1000)) << 10)


class UDPLane:
    def __init__(
        self,
        store: AccountStore,
        host: str,
        port: int,
        log: EventLog,
        handler: UDPDatagramHandler = log_only_udp,
    ) -> None:
        self._store = store
        self._log = log
        self._rejects = RejectLog(log)
        self._handler = handler
        self._states: dict[bytes, _UDPState] = {}
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind((host, port))
        self.host, self.port = self._sock.getsockname()[:2]
        self._closed = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        # sequence numbers are part of each datagram's nonce: never hand out
        # one twice, whichever thread sends
        self._seq_lock = threading.Lock()

    def _next_sequence(self, state: _UDPState) -> int:
        with self._seq_lock:
            seq = state.next_sequence
            state.next_sequence += 1
            return seq

    def start(self) -> "UDPLane":
        global ACTIVE_UDP_LANE
        ACTIVE_UDP_LANE = self
        self._thread.start()
        return self

    def push(self, launch_id: bytes, payload: bytes) -> bool:
        """Send a game datagram to a client whose address is known."""
        state = self._states.get(launch_id)
        out = state.out if state is not None else None
        if out is None:
            return False
        epoch, addr = out
        seq = self._next_sequence(state)
        wire = encode_udp_datagram(
            state.credential,
            seq,
            RelayDirection.SERVER_TO_CLIENT,
            payload,
            mode=UDPEnvelopeMode.ENCRYPTED_V2,
            nonce_epoch=epoch,
            aead_context=state.tx,
        )
        try:
            self._send(launch_id, wire, addr)
        except OSError:
            return False
        every = UDP_SENT_LOG_EVERY
        if state.account_id in WATCH_ACCOUNTS or (every and (seq + 1) % every == 0):
            self._log.write("udp_sent", launch=launch_id.hex()[:8], sequence=seq,
                            length=len(payload), hex=payload[:MAX_LOGGED_HEX_BYTES].hex(), pushed=True)
        return True

    def _send(self, launch_id: bytes, wire: bytes, addr) -> None:
        self._sock.sendto(wire, addr)
    def close(self) -> None:
        self._closed.set()
        try:
            self._sock.shutdown(socket.SHUT_RDWR)       # wakes the reader; closing alone doesn't on Linux, so the join took its 2 s
        except OSError:
            pass                                        # (it says "not connected" and wakes it all the same)
        try:
            self._sock.close()
        except OSError:
            pass
        self._thread.join(2)

    def forget(self, launch_id: bytes) -> None:
        """This launch was ended: its packets are strangers' from now on."""
        state = self._states.pop(launch_id, None)

    def _state_for(self, launch_id: bytes) -> _UDPState | None:
        state = self._states.get(launch_id)
        if state is not None and state.credential.expires_at <= time.time():
            del self._states[launch_id]
            state = None
        if state is None:
            # never a network call on the UDP thread: a game always opens its
            # match TCP lane (which can fetch the launch) before sending UDP
            local = getattr(self._store, "lookup_launch_local", self._store.lookup_launch)
            found = local(launch_id)
            if found is None:
                return None
            credential, account_id = found
            state = _UDPState(
                credential=credential,
                account_id=account_id,
                rx=build_udp_aead_context(credential, RelayDirection.CLIENT_TO_SERVER),
                tx=build_udp_aead_context(credential, RelayDirection.SERVER_TO_CLIENT),
            )
            self._states[launch_id] = state
        return state

    def _loop(self) -> None:
        while not self._closed.is_set():
            try:
                data, addr = self._sock.recvfrom(65535)
            except ConnectionError:
                # Windows (Dec 21, the public release): a datagram we sent to a game that has closed comes back as an
                # error on the next recvfrom (WinError 10054). The loop ended there, so on a PC's own server nobody's
                # movement or hits arrived any more after the first player quit, until a restart.
                continue
            except OSError:
                if self._closed.is_set() or self._sock.fileno() < 0:
                    break
                time.sleep(0.05)
                continue
            if not data and self._closed.is_set():
                break
            try:
                self._datagram(data, addr)
            except Exception as exc:  # never let one packet stop the lane
                self._log.write("udp_error", error=type(exc).__name__)

    def _datagram(self, data: bytes, addr: tuple) -> None:
        try:
            outer = parse_udp_datagram(data, expected_mode=UDPEnvelopeMode.ENCRYPTED_V2)
            state = self._state_for(outer.launch_id)
            if state is None:
                raise LaunchAuthenticationError("unknown launch")
            envelope = verify_udp_datagram(
                data,
                state.credential,
                expected_mode=UDPEnvelopeMode.ENCRYPTED_V2,
                expected_direction=RelayDirection.CLIENT_TO_SERVER,
                aead_context=state.rx,
            )
        except (RelayIdentityError, ValueError) as exc:
            self._rejects.write("udp_rejected", peer=addr[0], error=type(exc).__name__)
            return
        epoch = envelope.nonce_epoch
        route = state.routes.get(epoch)
        if route is None:
            if len(state.routes) >= MAX_UDP_ROUTES:
                self._rejects.write("udp_rejected", peer=addr[0], error="TooManyRoutes")
                return
            route = _UDPRoute()
            if state.routes:
                # a second launcher relay (another region) for this launch
                self._log.write("udp_route", launch=envelope.launch_id.hex()[:8],
                                account=state.account_id, routes=len(state.routes) + 1)
            state.routes[epoch] = route
        if not route.window.accept(envelope.sequence):
            self._log.write("udp_replay", sequence=envelope.sequence)
            return
        route.addr = addr
        state.out = (epoch, addr)
        launch = envelope.launch_id.hex()[:8]
        self._log.write(
            "udp_datagram",
            launch=launch,
            account=state.account_id,
            sequence=envelope.sequence,
            length=len(envelope.payload),
            hex=envelope.payload[:MAX_LOGGED_HEX_BYTES].hex(),
        )
        router = ROUTER
        if router is not None:
            link = router.udp_route(envelope.launch_id)
            if link is not None:
                # this launch plays in a match worker (workers.py)
                router.udp_in(link, envelope.launch_id, state.account_id, addr, envelope.payload)
                return
        session = Session(envelope.launch_id, state.account_id, "udp", addr)
        for payload in self._handler(session, envelope.payload):
            # replies go back the way this datagram came
            seq = self._next_sequence(state)
            wire = encode_udp_datagram(
                state.credential,
                seq,
                RelayDirection.SERVER_TO_CLIENT,
                payload,
                mode=UDPEnvelopeMode.ENCRYPTED_V2,
                nonce_epoch=epoch,
                aead_context=state.tx,
            )
            self._send(envelope.launch_id, wire, addr)
            every = UDP_SENT_LOG_EVERY
            # sample (1 = log all); every one for an account on close watch
            if state.account_id in WATCH_ACCOUNTS or (every and (seq + 1) % every == (2 % every)):
                self._log.write("udp_sent", launch=launch, sequence=seq,
                                length=len(payload), hex=payload[:MAX_LOGGED_HEX_BYTES].hex())
