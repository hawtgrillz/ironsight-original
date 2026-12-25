# SPDX-License-Identifier: AGPL-3.0-only
"""One UDP port on this PC that leads to a region's match server.

Each of the game's packets goes out encrypted in one packet of ours, and each answer comes back as the game's own
(relay_identity.py). One relay serves one game at a time, and only packets that belong to it are passed on:

* From this PC, any program could send to the port. The game's first packet of a match has a form that can be known
  (is_join_packet), and from then on its sender is the only one. The game opens a new socket for every match, so another
  sender takes over with such a packet, or when the one before has been silent.
* From outside, only packets of the server's address arrive at all, and only those with the right key, for this relay,
  that weren't here before.

Everything else is dropped and counted; the counts are in a small file that helps when a player can't connect.
"""
from __future__ import annotations

import collections
import datetime
import json
import logging
import os
import select
import socket
import threading
import time
from dataclasses import dataclass, field

from .relay_identity import (LaunchAuthenticationError, LaunchCredential, LaunchCredentialError, RelayDirection,
                             SequenceReplayWindow, UDPEnvelopeMode, build_udp_aead_context, encode_udp_datagram,
                             verify_udp_datagram)
from .state_dir import state_dir
from .tcp_forwarder import check_listen_host, check_port, is_near, take_port, where

log = logging.getLogger(__name__)

STEP = 0.2                                   # s: how often the relay looks whether it should stop
SILENT = 2.0                                 # s without a packet, and another sender may take over
LOOK_AGAIN = 5.0                             # s after the server's name couldn't be looked up
AT_ONCE = 64                                 # packets from one side before the other has its turn
BUFFER = 1 << 20                             # bytes Windows keeps for us while we are busy
STATUS_EVERY, STATUS_AFTER_REFUSAL = 30.0, 2.0       # s
KEPT_REFUSALS = 24
LARGEST = 65535


def is_join_packet(packet: bytes) -> bool:
    """The game's first packet of a match."""
    return (len(packet) == 27 and packet[0] & 3 == 3 and packet[1:3] == b"\x18\x00" and any(packet[3:11])
            and packet[11] & 3 == 3 and packet[12:14] == b"\x0d\x00" and packet[14] == 0x78)


@dataclass(frozen=True, slots=True)
class UDPForwarderConfig:
    """One relay: from where, to where, and how it proves whose packets they are."""

    target_host: str
    target_port: int
    listen_host: str = "127.0.0.1"
    listen_port: int = 30445                 # 0: any free one (tests)
    launch_credential: LaunchCredential | None = field(default=None, repr=False)     # None: as they are (tests)
    udp_envelope_mode: UDPEnvelopeMode = UDPEnvelopeMode.ENCRYPTED_V2
    allow_public_target: bool = False
    client_idle_timeout: float = 120.0       # s
    require_join_association: bool = True    # False: the first sender may start with any packet (tests)
    fresh_upstream_per_match: bool = True    # a new socket to the server for every match too

    def __post_init__(self) -> None:
        check_port("target_port", self.target_port)
        check_port("listen_port", self.listen_port, 0)
        check_listen_host(self.listen_host)
        if self.udp_envelope_mode != UDPEnvelopeMode.ENCRYPTED_V2:
            raise ValueError("packets are sent encrypted only")
        if not is_near(self.target_host) and not self.allow_public_target:
            raise ValueError("this server is on the internet: that has to be allowed")
        if self.allow_public_target and self.launch_credential is None:
            raise ValueError("nothing goes to the internet unencrypted: a sign-in is missing")
        if self.launch_credential is not None and time.time() >= self.launch_credential.expires_at:
            raise ValueError("the sign-in has expired")
        idle = self.client_idle_timeout
        if isinstance(idle, bool) or not isinstance(idle, (int, float)) or not idle > 0:
            raise ValueError("client_idle_timeout is a number of seconds over 0")


@dataclass(slots=True)
class UDPStats:
    """What happened so far, in packets."""

    joined: bool = False                     # a game is known
    client_to_target: int = 0
    target_to_client: int = 0
    rejected_local: int = 0                  # not this game's
    rejected_server: int = 0                 # not this server's, not for us, or here before
    orphan_server: int = 0                   # right, but no game is there for them
    reassociated: int = 0                    # another sender took over
    upstream_rebinds: int = 0
    unsent: int = 0                          # Windows or the network didn't take them


class _Status:
    """udp-relay-<port>.json, written on a thread of its own: a slow disk must not hold up a match."""

    def __init__(self, relay: UDPForwarder) -> None:
        self.relay, self.started = relay, _now()
        self.wanted, self.over = threading.Event(), threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True, name="udp-status")

    def _run(self) -> None:
        while not self.over.is_set():
            self.write()
            if not self.over.wait(STATUS_AFTER_REFUSAL):
                self.wanted.wait(STATUS_EVERY - STATUS_AFTER_REFUSAL)
            self.wanted.clear()

    def end(self) -> None:
        self.over.set()
        self.wanted.set()
        self.thread.join(1.0)
        self.write()

    def write(self) -> None:
        try:
            folder, relay = state_dir(), self.relay
            if not folder or relay.bound_address is None:
                return
            stats = relay.stats
            doc = {"v": 1, "listen_port": relay.bound_address[1], "started": self.started, "updated": _now(),
                   **{name: getattr(stats, name) for name in UDPStats.__slots__},
                   "running": not self.over.is_set(), "error": relay.error, "rejected": list(relay.refused)}
            doc.update(relay.ask_extras("status") or {})
            path = os.path.join(folder, f"udp-relay-{relay.bound_address[1]}.json")
            with open(path + ".new", "w", encoding="utf-8") as fh:
                json.dump(doc, fh)
            os.replace(path + ".new", path)
        except (OSError, ValueError, TypeError, RuntimeError):
            pass                             # (it only helps to find faults; the next one may work)


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


class UDPForwarder:
    """The relay of one port. serve_forever() runs it on the caller's thread, shutdown() ends that from another one.

    extras: optional, an object that may look at the packets and add some. Times are time.monotonic()'s.
        from_game(packet, now)      a packet of the game went out
        from_server(packet, now)    False: don't give it to the game
        new_match()                 another sender took over
        due(now), next_due()        packets to send to the server now; when the next ones are, or None
        status()                    more fields for the status file (asked on another thread)
    A fault in it is noted once and never stops the relay."""

    def __init__(self, config: UDPForwarderConfig, extras=None) -> None:
        self.config, self.extras = config, extras
        self.stats = UDPStats()
        self.error: str | None = None
        self.refused: collections.deque = collections.deque(maxlen=KEPT_REFUSALS)
        self.bound_address: tuple[str, int] | None = None
        self.stopping = threading.Event()
        self._ready, self._done = threading.Event(), threading.Event()
        self._began = time.monotonic()
        self._epoch = os.urandom(16)         # this relay's run: answers carry it back
        self._sent = 0                       # the last packet number; never starts again within a run
        self._window = SequenceReplayWindow()
        launch = config.launch_credential
        self._keys = {way: build_udp_aead_context(launch, way) for way in RelayDirection} if launch else None
        self._local: socket.socket | None = None
        self._server: socket.socket | None = None        # None: its name can't be looked up; tried again when needed
        self._target, self._try_again = None, 0.0
        self._game = None                    # the address the game sends from
        self._from_game = self._any = 0.0    # the last packet from it; the last one either way
        self._told: set[str] = set()         # what the notes have already
        self._status = _Status(self)

    # ---- the outside

    def serve_forever(self) -> None:
        try:
            self._local = take_port(socket.SOCK_DGRAM, self.config.listen_host, self.config.listen_port)
            _prepare(self._local)
            self.bound_address = self._local.getsockname()[:2]
            self._new_flow()
            self._status.thread.start()
            self._ready.set()
            while not self.stopping.is_set():
                self._turn()
        except Exception as exc:
            self.error = where(exc)[:200]
            log.error("udp %d: ended: %s", self.config.listen_port, self.error)
            raise
        finally:
            self._done.set()
            for sock in (self._local, self._server):
                if sock is not None:
                    sock.close()
            if self._status.thread.is_alive():
                self._status.end()
            log.info("udp %d: closed, %d packets to the server, %d to the game", self.config.listen_port,
                     self.stats.client_to_target, self.stats.target_to_client)

    def wait_until_ready(self, seconds: float) -> bool:
        """True once the port is open; False if it couldn't be opened, or not in this time."""
        until = time.monotonic() + seconds
        while not self._ready.is_set() and not self._done.is_set() and time.monotonic() < until:
            self._ready.wait(0.02)
        return self._ready.is_set() and not self._done.is_set()

    def shutdown(self) -> None:
        self.stopping.set()

    # ---- one turn

    def _turn(self) -> None:
        wait, due = STEP, self.ask_extras("next_due")
        if due is not None:
            wait = min(wait, max(0.0, due - time.monotonic()))
        ready = select.select([sock for sock in (self._local, self._server) if sock is not None], [], [], wait)[0]
        if self._server is not None and self._server in ready:       # (first: a packet of the game may replace this socket)
            self._drain(self._server, self._server_packet)
        if self._local in ready:
            self._drain(self._local, self._game_packet)
        if self.extras is not None:
            for packet in self.ask_extras("due", time.monotonic()) or ():
                self._send(packet)

    def _drain(self, sock: socket.socket, take) -> None:
        for _ in range(AT_ONCE):
            try:
                packet, address = sock.recvfrom(LARGEST)
            except BlockingIOError:
                return
            except OSError as exc:           # Windows says here that an earlier packet found nobody
                self._tell(f"receiving: {type(exc).__name__}")
                continue
            take(packet, address)

    # ---- from the game

    def _game_packet(self, packet: bytes, address) -> None:
        now = time.monotonic()
        if address != self._game and not self._take_over(packet, address, now):
            return
        self._from_game = self._any = now
        if self._send(packet):
            self.ask_extras("from_game", packet, now)

    def _take_over(self, packet: bytes, address, now: float) -> bool:
        """May this sender be the game from now on?"""
        join = is_join_packet(packet)
        if self._game is None:
            if self.config.require_join_association and not join:
                self._refuse("before join", packet, local=True)
                return False
            log.info("udp %d: the game is there", self.config.listen_port)
        else:
            idle = now - self._any >= self.config.client_idle_timeout
            if not join and now - self._from_game < SILENT and not idle:
                self._refuse("other sender", packet, local=True)
                return False
            self.stats.reassociated += 1
            log.info("udp %d: another match%s", self.config.listen_port, "" if join else " (without a join packet)")
            if self.config.fresh_upstream_per_match:
                self._new_flow()
            self.ask_extras("new_match")
        self._game, self.stats.joined = address, True
        return True

    def _new_flow(self) -> bool:
        """Another socket to the server: some lines let the old one's packets through for one match only. One region
        that can't be found must not keep the player from the others, so that is no error."""
        try:
            fresh = self._to_server()
        except OSError as exc:
            self._try_again = time.monotonic() + LOOK_AGAIN
            self._tell(f"no socket to the server: {type(exc).__name__}")
            return False
        old, self._server = self._server, fresh
        if old is not None:
            old.close()
            self.stats.upstream_rebinds += 1
        return True


    def _to_server(self) -> socket.socket:
        if self._target is None:
            self._target = socket.getaddrinfo(self.config.target_host, self.config.target_port, type=socket.SOCK_DGRAM)[0]
        family, kind, proto, _name, address = self._target
        return self._connected(family, kind, proto, address)

    @staticmethod
    def _connected(family: int, kind: int, proto: int, address) -> socket.socket:
        sock = socket.socket(family, kind, proto)
        try:
            sock.connect(address)            # from here on, packets of anybody else don't arrive
            _prepare(sock)
        except BaseException:
            sock.close()
            raise
        return sock

    def _send(self, packet: bytes) -> bool:
        if self._server is None and (time.monotonic() < self._try_again or not self._new_flow()):
            self.stats.unsent += 1
            return False
        try:
            if self._keys is not None:
                self._sent += 1
                way = RelayDirection.CLIENT_TO_SERVER
                packet = encode_udp_datagram(self.config.launch_credential, self._sent, way, packet, mode=self.config.udp_envelope_mode,
                                             nonce_epoch=self._epoch, aead_context=self._keys[way])
            self._server.send(packet)
        except LaunchCredentialError:
            self._refuse("invalid launch", packet, local=True)
            return False
        except (OSError, ValueError) as exc:         # nobody there, no network, too long
            self.stats.unsent += 1
            self._tell(f"sending: {type(exc).__name__}")
            return False
        self.stats.client_to_target += 1
        return True

    # ---- from the server

    def _server_packet(self, packet: bytes, _address) -> None:
        now, plain = time.monotonic(), packet
        if self._keys is not None:
            way = RelayDirection.SERVER_TO_CLIENT
            try:
                got = verify_udp_datagram(packet, self.config.launch_credential, expected_mode=self.config.udp_envelope_mode,
                                          expected_direction=way, aead_context=self._keys[way])
            except LaunchAuthenticationError:
                return self._refuse("not the server's", packet)
            except LaunchCredentialError:
                return self._refuse("invalid launch", packet)
            if got.nonce_epoch != self._epoch:
                return self._refuse("another run's", got.payload)
            if not self._window.accept(got.sequence):
                return self._refuse("repeated", got.payload)
            plain = got.payload
        if self._game is None:
            self.stats.orphan_server += 1
            return
        self._any = now
        if self.ask_extras("from_server", plain, now) is False:
            return
        try:
            self._local.sendto(plain, self._game)
        except OSError as exc:
            self.stats.unsent += 1
            self._tell(f"to the game: {type(exc).__name__}")
            return
        self.stats.target_to_client += 1

    # ---- beside

    def _refuse(self, why: str, packet: bytes, local: bool = False) -> None:
        """Dropped. A few bytes are kept: they tell what kind of packet it was, not what it said."""
        if local:
            self.stats.rejected_local += 1
        else:
            self.stats.rejected_server += 1
        self.refused.append({"t": round(time.monotonic() - self._began, 1), "why": why, "size": len(packet),
                             "head": packet[:3].hex(), "inner": packet[11:15].hex()})
        self._tell(f"refused: {why}")
        self._status.wanted.set()

    def _tell(self, what: str) -> None:
        """Into the notes, each thing once: some of them come with every packet."""
        if what not in self._told:
            self._told.add(what)
            log.warning("udp %d: %s (noted once)", self.config.listen_port, what)

    def ask_extras(self, name: str, *args):
        if self.extras is None:
            return None
        try:
            return getattr(self.extras, name)(*args)
        except Exception as exc:
            self._tell(f"extras, {name}: {where(exc)}")
            return None


def _prepare(sock: socket.socket) -> None:
    sock.setblocking(False)
    for option in (socket.SO_RCVBUF, socket.SO_SNDBUF):
        try:
            sock.setsockopt(socket.SOL_SOCKET, option, BUFFER)
        except OSError:
            pass
