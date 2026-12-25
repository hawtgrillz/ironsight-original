# SPDX-License-Identifier: AGPL-3.0-only
"""Small thread-per-connection TLS server shared by auth and the TCP lanes."""

from __future__ import annotations

import os
import socket
import ssl
import threading
import time
from typing import Callable

FULL_REPORT_SECONDS = 10.0
# (Dec 21, the public release) The part of a port's connections one address may hold at once: 0 = no limit.
# run_server.py sets it from match_settings "connection_limits" (on in original_settings.json), so one address can't
# take every place and keep the others out. This PC itself isn't counted.
PER_ADDRESS_SHARE = 0.0


class ThreadedTLSServer:
    def __init__(
        self,
        host: str,
        port: int,
        cert_path: str,
        key_path: str,
        handler: Callable[[ssl.SSLSocket, tuple], None],
        *,
        max_connections: int = 128,
        handshake_timeout: float = 8.0,
        on_error: Callable[[Exception], None] | None = None,
        on_full: Callable[[int], None] | None = None,
    ) -> None:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(str(cert_path), str(key_path))
        self._context = context
        self._handler = handler
        self._handshake_timeout = handshake_timeout
        self._on_error = on_error or (lambda exc: None)
        # Every slot taken: the connection is refused. Said once in a while
        # (Nov 9: 128 slots held by old match
        # connections, every login and match join refused without a word)
        self._on_full = on_full or (lambda refused: None)
        self._refused = 0
        self._full_said = 0.0
        self.max_connections = max_connections
        self._slots = threading.BoundedSemaphore(max_connections)
        self._per_address = max(1, int(max_connections * PER_ADDRESS_SHARE)) if PER_ADDRESS_SHARE > 0 else 0
        self._held: dict[str, int] = {}
        self._closed = threading.Event()
        self._open: set[socket.socket] = set()
        self._open_lock = threading.Lock()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name != "nt":      # (on Windows it lets a second program take a port that is in use)
            self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((host, port))
        self._sock.listen(128)
        self.host, self.port = self._sock.getsockname()[:2]
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)

    def start(self) -> "ThreadedTLSServer":
        self._thread.start()
        return self

    def _accept_loop(self) -> None:
        while not self._closed.is_set():
            try:
                raw, peer = self._sock.accept()
            except OSError:
                if self._closed.is_set() or self._sock.fileno() < 0:
                    break
                time.sleep(0.05)     # one connection gone before it was taken (Windows): the next ones still count
                continue
            if not self._take_place(peer[0]):
                raw.close()
                continue
            if not self._slots.acquire(blocking=False):
                self._give_place(peer[0])
                raw.close()
                self._refused += 1
                now = time.monotonic()
                if now - self._full_said >= FULL_REPORT_SECONDS:
                    self._full_said = now
                    try:
                        self._on_full(self._refused)
                    except Exception:
                        pass
                continue
            try:
                threading.Thread(target=self._serve, args=(raw, peer), daemon=True).start()
            except (RuntimeError, MemoryError):
                # no more threads right now: this one is refused, the next ones still count (the loop ended here, and the port
                # took nobody any more until a restart)
                self._give_place(peer[0])
                self._slots.release()
                raw.close()
                time.sleep(0.05)

    def _take_place(self, ip: str) -> bool:
        if not self._per_address or ip.startswith("127."):
            return True
        with self._open_lock:
            n = self._held.get(ip, 0)
            if n >= self._per_address:
                return False
            self._held[ip] = n + 1
            return True

    def _give_place(self, ip: str) -> None:
        with self._open_lock:
            n = self._held.get(ip, 0)
            if n > 1:
                self._held[ip] = n - 1
            else:
                self._held.pop(ip, None)

    def _serve(self, raw: socket.socket, peer: tuple) -> None:
        conn: socket.socket = raw
        try:
            raw.settimeout(self._handshake_timeout)
            conn = self._context.wrap_socket(raw, server_side=True)
            with self._open_lock:
                self._open.add(conn)
            self._handler(conn, peer)
        except (OSError, ssl.SSLError, EOFError):
            pass
        except Exception as exc:  # handler bug: report, never crash the server
            self._on_error(exc)
        finally:
            with self._open_lock:
                self._open.discard(conn)
            try:
                conn.close()
            except OSError:
                pass
            self._give_place(peer[0])
            self._slots.release()

    def close(self) -> None:
        self._closed.set()
        try:
            self._sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self._sock.close()
        with self._open_lock:
            for conn in list(self._open):
                try:
                    conn.close()
                except OSError:
                    pass
        self._thread.join(2)
