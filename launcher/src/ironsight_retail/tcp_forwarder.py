# SPDX-License-Identifier: AGPL-3.0-only
"""One TCP port on this PC that leads to the server.

The game connects here. For each of its connections the relay opens one to the server, over TLS, says whose it is
(relay_identity.py, the first 78 bytes) and then passes everything on, both ways, as it is.

Each connection has one thread with both sockets in it, and neither of them ever blocks. With a thread for each way, the
two would share the TLS connection, and one that waits to read could keep the other from writing: with a lot to say on
both sides, as at the start of a match, both would wait for ever.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import itertools
import logging
import os
import re
import select
import socket
import ssl
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field

from .relay_identity import LaunchCredential, RelayIdentityError, RelayLane, encode_tcp_preface

log = logging.getLogger(__name__)

STEP = 0.2                                   # s: how often a waiting thread looks whether it should stop
CHUNK = 64 * 1024
MAX_WAITING = 256 * 1024                     # bytes taken from one side that the other hasn't taken yet
_HEX64 = re.compile("[0-9a-fA-F]{64}")


class Stopped(Exception):
    """The relay is being closed."""


def where(exc: BaseException) -> str:
    """A fault for the notes: what and at which line, without the text, which could name a folder or an address."""
    lines = traceback.extract_tb(exc.__traceback__)
    return type(exc).__name__ + (f" at {os.path.basename(lines[-1].filename)} line {lines[-1].lineno}" if lines else "")


# ---------------------------------------------------------------------------
# Settings

def check_port(name: str, port, lowest: int = 1) -> None:
    if isinstance(port, bool) or not isinstance(port, int) or not lowest <= port <= 65535:
        raise ValueError(f"{name} is a whole number from {lowest} to 65535")


def check_listen_host(host) -> None:
    try:
        good = ipaddress.ip_address(host).is_loopback
    except ValueError:
        good = False
    if not good:
        raise ValueError("a relay listens on this PC only (127.0.0.1)")


def is_near(host) -> bool:
    """On this PC or in a private network. A name could be anywhere, so it isn't."""
    if not isinstance(host, str) or not host.strip() or re.search(r"[\s\0/]", host):
        raise ValueError("the server's address is missing or wrong")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host.lower() == "localhost"
    if address.is_unspecified or address.is_multicast:
        raise ValueError("the server's address is no single computer's")
    return address.is_loopback or address.is_private


@dataclass(frozen=True, slots=True)
class ForwarderConfig:
    """One relay: from where, to where, and how it proves whose connections they are."""

    target_host: str
    target_port: int
    listen_host: str = "127.0.0.1"
    listen_port: int = 443                   # 0: any free one (tests)
    launch_credential: LaunchCredential | None = field(default=None, repr=False)
    relay_lane: RelayLane | None = None
    tls_certificate_sha256: tuple[str, ...] = ()     # empty: no TLS (tests, or a server on this PC)
    tls_server_name: str | None = None
    allow_public_target: bool = False
    connect_timeout: float = 10.0            # s, for the connection and TLS together

    def __post_init__(self) -> None:
        check_port("target_port", self.target_port)
        check_port("listen_port", self.listen_port, 0)
        check_listen_host(self.listen_host)
        near = is_near(self.target_host)
        if isinstance(self.tls_certificate_sha256, (str, bytes)):
            raise ValueError("tls_certificate_sha256 is a list")
        pins = tuple(self.tls_certificate_sha256)
        if not all(isinstance(pin, str) and _HEX64.fullmatch(pin) for pin in pins):
            raise ValueError("a certificate's SHA-256 is 64 hex digits")
        pins = tuple(pin.lower() for pin in pins)
        if len(set(pins)) != len(pins):
            raise ValueError("a certificate is named twice")
        object.__setattr__(self, "tls_certificate_sha256", pins)
        if self.tls_server_name is not None and (not pins or not isinstance(self.tls_server_name, str) or not self.tls_server_name):
            raise ValueError("a TLS server name needs a certificate")
        if not near and not self.allow_public_target:
            raise ValueError("this server is on the internet: that has to be allowed")
        if self.allow_public_target and not pins:
            raise ValueError("a server on the internet needs its certificate")
        if (self.launch_credential is None) != (self.relay_lane is None):
            raise ValueError("a sign-in and its lane come together")
        if self.launch_credential is not None:
            object.__setattr__(self, "relay_lane", RelayLane(self.relay_lane))
            if time.time() >= self.launch_credential.expires_at:
                raise ValueError("the sign-in has expired")
        if isinstance(self.connect_timeout, bool) or not isinstance(self.connect_timeout, (int, float)) or not self.connect_timeout > 0:
            raise ValueError("connect_timeout is a number of seconds over 0")


def take_port(kind: int, host: str, port: int) -> socket.socket:
    """A socket of our own on that port. Windows would otherwise let a second program listen on it as well."""
    sock = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, kind)
    try:
        if sys.platform == "win32":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        elif kind == socket.SOCK_STREAM:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
    except BaseException:
        sock.close()
        raise
    return sock


# ---------------------------------------------------------------------------
# To the server

def _wait(sock, reading: bool, writing: bool, until: float, stop: threading.Event) -> None:
    while not stop.is_set():
        left = until - time.monotonic()
        if left <= 0:
            raise TimeoutError("the server took too long")
        ready = select.select([sock] if reading else [], [sock] if writing else [], [sock] if writing else [], min(left, STEP))
        if any(ready):
            return
    raise Stopped


def _connect(config: ForwarderConfig, until: float, stop: threading.Event) -> socket.socket:
    """A plain connection. A name with several addresses: one after the other, each with its share of the time."""
    addresses = socket.getaddrinfo(config.target_host, config.target_port, type=socket.SOCK_STREAM)
    error: OSError = ConnectionError("no address")
    for at, (family, kind, proto, _name, address) in enumerate(addresses):
        now = time.monotonic()
        share = now + (until - now) / (len(addresses) - at)
        try:
            sock = socket.socket(family, kind, proto)
        except OSError as exc:
            error = exc
            continue
        try:
            sock.setblocking(False)
            sock.connect_ex(address)         # (it can't be done yet: _wait says when, SO_ERROR says how)
            _wait(sock, False, True, share, stop)
            code = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
            if code:
                raise OSError(code, "the connection was refused")
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            return sock
        except OSError as exc:
            sock.close()
            error = exc
        except BaseException:
            sock.close()
            raise
    raise error


def _tls(config: ForwarderConfig) -> ssl.SSLContext:
    """TLS 1.2 or newer. No authority and no host name is asked: _check_certificate compares the certificate itself."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def _check_certificate(config: ForwarderConfig, certificate: bytes | None) -> None:
    found = hashlib.sha256(certificate or b"").hexdigest()
    if not any([hmac.compare_digest(found, pin) for pin in config.tls_certificate_sha256]):
        raise ssl.SSLError("the server has another certificate")


class _Plain:
    """One end of a connection that is being passed on. recv and send raise BlockingIOError when they would wait."""

    def __init__(self, sock: socket.socket) -> None:
        sock.setblocking(False)
        self.sock = sock

    def fileno(self) -> int:
        return self.sock.fileno()

    def recv(self, size: int) -> bytes:
        return self.sock.recv(size)

    def send(self, data) -> int:
        return self.sock.send(data)

    def flush(self) -> bool:
        """True when nothing is left that was given to send()."""
        return True

    def end(self) -> bool:
        """Tell the other side that nothing more comes; it may still send. False: not possible yet."""
        try:
            self.sock.shutdown(socket.SHUT_WR)
        except OSError:
            pass                             # it is gone altogether
        return True


class _Tls(_Plain):
    """The same over TLS. The TLS part works on two buffers in memory instead of on the socket, because only so it can
    say "nothing more comes" and go on reading: ssl.SSLSocket can do that only for both ways at once."""

    def __init__(self, sock: socket.socket, context: ssl.SSLContext, name: str | None) -> None:
        super().__init__(sock)
        self._in, self._out, self._rest = ssl.MemoryBIO(), ssl.MemoryBIO(), b""
        self._tls = context.wrap_bio(self._in, self._out, server_hostname=name)

    def handshake(self, until: float, stop: threading.Event) -> bytes | None:
        """The server's certificate."""
        while True:
            try:
                self._tls.do_handshake()
                self.flush_all(until, stop)
                return self._tls.getpeercert(binary_form=True)
            except ssl.SSLWantReadError:
                self.flush_all(until, stop)
                _wait(self.sock, True, False, until, stop)
                self._fill()

    def _fill(self) -> None:
        data = self.sock.recv(CHUNK)
        if data:
            self._in.write(data)
        else:
            self._in.write_eof()

    def recv(self, size: int) -> bytes:
        while True:
            try:
                return self._tls.read(size)
            except ssl.SSLWantReadError:
                self._fill()                 # BlockingIOError: nothing there
            except (ssl.SSLZeroReturnError, ssl.SSLEOFError):
                return b""

    def send(self, data) -> int:
        if not self.flush():
            raise BlockingIOError
        sent = self._tls.write(data)
        self.flush()
        return sent

    def flush(self) -> bool:
        while True:
            self._rest = self._rest or self._out.read()
            if not self._rest:
                return True
            try:
                self._rest = self._rest[self.sock.send(self._rest):]
            except BlockingIOError:
                return False

    def flush_all(self, until: float, stop: threading.Event) -> None:
        while not self.flush():
            _wait(self.sock, False, True, until, stop)

    def end(self) -> bool:
        if self._in.pending or self._tls.pending():
            return False                     # what came must be read first: unwrap() would stumble over it
        try:
            self._tls.unwrap()
        except ssl.SSLError:
            pass                             # it would like to hear the other side's end now; recv() will
        self.flush()
        return True


def _first_bytes(config: ForwarderConfig, lane: RelayLane | None) -> bytes:
    return b"" if config.launch_credential is None else encode_tcp_preface(config.launch_credential, lane)


def _open(config: ForwarderConfig, stop: threading.Event) -> _Plain:
    """A connection to the server, up to where the game's bytes begin: TLS, the certificate compared, whose it is said.
    Nothing at all is sent to a server with another certificate."""
    until = time.monotonic() + config.connect_timeout
    sock = _connect(config, until, stop)
    try:
        if not config.tls_certificate_sha256:
            end, first = _Plain(sock), memoryview(_first_bytes(config, config.relay_lane))
            while first:
                _wait(sock, False, True, until, stop)
                first = first[end.send(first):]
            return end
        end = _Tls(sock, _tls(config), config.tls_server_name)
        _check_certificate(config, end.handshake(until, stop))
        first = _first_bytes(config, config.relay_lane)
        if first:
            end.send(first)
            end.flush_all(until, stop)
        return end
    except BaseException:
        sock.close()
        raise


# ---------------------------------------------------------------------------
# Passing on

class _Way:
    """One direction of a connection: what was taken from one side and not yet given to the other."""

    __slots__ = ("source", "sink", "waiting", "ended", "closed", "count")

    def __init__(self, source: _Plain, sink: _Plain) -> None:
        self.source, self.sink, self.waiting = source, sink, bytearray()
        self.ended = self.closed = False     # the source has said its last; the sink has been told
        self.count = 0

    def move(self, reading: set, writing: set) -> bool:
        """Take and give what is possible right now. True if anything moved; the two sets say what to wait for."""
        moved = False
        if not self.ended and len(self.waiting) < MAX_WAITING:
            try:
                data = self.source.recv(CHUNK)
                self.waiting += data
                self.count += len(data)
                self.ended, moved = not data, True
            except BlockingIOError:
                reading.add(self.source)
        if self.waiting:
            try:
                sent = self.sink.send(self.waiting)
                del self.waiting[:sent]
                moved = moved or sent > 0
            except BlockingIOError:
                pass
        if self.ended and not self.waiting and not self.closed:
            self.closed = self.sink.end()
            moved = moved or self.closed
        if not self.sink.flush() or self.waiting:
            writing.add(self.sink)
        return moved


def pass_on(game: _Plain, server: _Plain, stop: threading.Event) -> tuple[int, int]:
    """Both ways until both have ended. Returns the bytes to the server and to the game."""
    up, down = _Way(game, server), _Way(server, game)
    try:
        while not stop.is_set():
            reading, writing = set(), set()
            moved = [way.move(reading, writing) for way in (up, down)]
            if up.closed and down.closed and not writing:
                break
            if not any(moved):
                if reading or writing:
                    select.select(list(reading), list(writing), [], STEP)
                else:
                    stop.wait(0.01)
    except OSError as exc:
        exc.add_note(f"{up.count} bytes to the server, {down.count} to the game")
        raise
    return up.count, down.count


class TCPForwarder:
    """The relay of one port. serve_forever() runs it on the caller's thread, shutdown() ends that from another one.

    handler: optional. It gets each new connection of the game first, as handler(game_socket, forwarder), on a thread of
    its own. True: it has taken the connection, and closes it itself. False: it is passed on as usual."""

    def __init__(self, config: ForwarderConfig, handler=None) -> None:
        self.config, self.handler = config, handler
        self.stopping = threading.Event()
        self.bound_address: tuple[str, int] | None = None
        self._ready, self._done = threading.Event(), threading.Event()       # listening; will never (again) be
        self._open: set[threading.Thread] = set()
        self._change = threading.Condition()
        self._numbers = itertools.count(1)

    def open_upstream(self, lane: RelayLane | None = None) -> socket.socket:
        """For a handler: a new connection to the server, for this lane or the relay's own, up to where the game's bytes
        begin. The socket blocks, as a new one does."""
        config, until = self.config, time.monotonic() + self.config.connect_timeout
        sock = _connect(config, until, self.stopping)
        try:
            sock.settimeout(max(0.1, until - time.monotonic()))
            if config.tls_certificate_sha256:
                sock = _tls(config).wrap_socket(sock, server_hostname=config.tls_server_name)
                _check_certificate(config, sock.getpeercert(binary_form=True))
            sock.sendall(_first_bytes(config, config.relay_lane if lane is None else lane))
            sock.settimeout(None)
            return sock
        except BaseException:
            sock.close()
            raise

    def serve_forever(self) -> None:
        try:
            with take_port(socket.SOCK_STREAM, self.config.listen_host, self.config.listen_port) as listener:
                listener.listen(32)
                listener.setblocking(False)
                self.bound_address = listener.getsockname()[:2]
                self._ready.set()
                while not self.stopping.is_set():
                    if not select.select([listener], [], [], STEP)[0]:
                        continue
                    try:
                        game, _address = listener.accept()
                    except OSError:
                        continue             # it hung up before it was its turn
                    self._start(game)
        finally:
            self._done.set()
            self.stopping.set()
            self.wait_for_idle(1.0)

    def _start(self, game: socket.socket) -> None:
        thread = threading.Thread(target=self._connection, args=(game, next(self._numbers)), daemon=True,
                                  name=f"tcp-{self.config.listen_port}")
        with self._change:
            self._open.add(thread)
        thread.start()

    def _connection(self, game: socket.socket, number: int) -> None:
        began, port = time.monotonic(), self.config.listen_port
        taken = False
        try:
            game.setblocking(True)
            game.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            taken = self.handler is not None and bool(self.handler(game, self))
            if taken:
                return
            server = _open(self.config, self.stopping)
            with server.sock:
                log.info("port %d connection %d: open after %.1f s", port, number, time.monotonic() - began)
                up, down = pass_on(_Plain(game), server, self.stopping)
            log.info("port %d connection %d: ended after %.1f s, %d bytes to the server, %d to the game", port, number,
                     time.monotonic() - began, up, down)
        except Stopped:
            pass
        except (OSError, RelayIdentityError) as exc:
            log.warning("port %d connection %d: broken after %.1f s: %s", port, number, time.monotonic() - began,
                        "; ".join([type(exc).__name__, *getattr(exc, "__notes__", ())]))
        except Exception as exc:             # a fault of ours: this connection only
            log.error("port %d connection %d: failed: %s", port, number, where(exc))
        finally:
            if not taken:
                game.close()
            with self._change:
                self._open.discard(threading.current_thread())
                self._change.notify_all()

    def wait_until_ready(self, seconds: float) -> bool:
        """True once the port is open; False if it couldn't be opened, or not in this time."""
        until = time.monotonic() + seconds
        while not self._ready.is_set() and not self._done.is_set() and time.monotonic() < until:
            self._ready.wait(0.02)
        return self._ready.is_set() and not self._done.is_set()

    def wait_for_idle(self, seconds: float) -> bool:
        """True once no connection is open."""
        with self._change:
            return self._change.wait_for(lambda: not self._open, seconds)

    def shutdown(self) -> None:
        self.stopping.set()
