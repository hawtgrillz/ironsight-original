# SPDX-License-Identifier: AGPL-3.0-only
"""Pinned-TLS account service: one JSON line in, one JSON line out."""

from __future__ import annotations

import json
import ssl
import sys
import threading
import time

from ironsight_retail.auth_wire import (
    MAX_AUTH_REQUEST_BYTES,
    PlayerAccountSnapshot,
    credential_to_dict,
)

from .eventlog import EventLog
from .store import AccountError, AccountStore
from .tlsserver import ThreadedTLSServer

FAILURE_DELAY_SECONDS = 0.25
_FAIL = b'{"ok":false}\n'

# Limits (Oct 28, the owner's security pass). A wrong password only cost a quarter
# of a second, so a player's password could be guessed over and over. Now:
# wrong passwords from one address, wrong passwords for one account name
# (from anywhere), and new accounts from one address are limited; past a
# limit the answer is {"ok": false, "error": "too_many_attempts",
# "retry_after": s} (older launchers show any refusal as a
# wrong password). Connections from this machine itself aren't limited.
IP_FAILS, IP_WINDOW = 10, 600
NAME_FAILS, NAME_WINDOW = 20, 3600
IP_REGISTERS, REGISTER_WINDOW = 5, 3600
IP_REGISTER_TRIES = 30        # refused ones too: each costs the server a password hash
IP_SIGN_INS, SIGN_INS_WINDOW = 60, 600       # right ones too: each costs a password hash and leaves a session for a day
HASHING = threading.BoundedSemaphore(2)      # password hashes at once: a flood of sign-ins can't take every core
MIN_NEW_PASSWORD = 8          # new accounts (as many as the launcher asks for)
LOCAL_PEERS = frozenset({"127.0.0.1", "::1"})
MAX_KEYS = 20000
# (Dec 21, the public release: anyone can read this) A sign-in counts before its password is checked and is taken
# back when it was right, so many at once can't slip past the limits. An address that signed in to an account keeps
# getting in (KNOWN_WINDOW) when strangers' wrong passwords have used up that name's limit. A request must be
# complete REQUEST_SECONDS after it began, so a drip of single bytes can't hold a connection.
KNOWN_WINDOW = 30 * 24 * 3600
REQUEST_SECONDS = 15.0


class Limits:
    """Recent events per key in a window; thread-safe, bounded."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seen: dict = {}

    def _recent(self, key, window: float, now: float) -> list:
        times = [t for t in self._seen.get(key, ()) if now - t < window]
        if times:
            self._seen[key] = times
        else:
            self._seen.pop(key, None)
        return times

    def wait(self, checks, now: float) -> float:
        """Seconds until every (key, limit, window) is under its limit; 0 = go."""
        with self._lock:
            longest = 0.0
            for key, limit, window in checks:
                times = self._recent(key, window, now)
                if len(times) >= limit:
                    longest = max(longest, window - (now - times[-limit]))
            return longest

    def _add(self, key, now: float) -> None:
        if key not in self._seen and len(self._seen) >= MAX_KEYS:
            for k in list(self._seen)[:MAX_KEYS // 10]:
                del self._seen[k]
        self._seen.setdefault(key, []).append(now)

    def note(self, key, now: float) -> None:
        with self._lock:
            self._add(key, now)

    def clear(self, key) -> None:
        with self._lock:
            self._seen.pop(key, None)

    def take(self, checks, now: float) -> float:
        """wait(), and when it is 0 every key counted at once, under one lock."""
        with self._lock:
            longest = 0.0
            for key, limit, window in checks:
                times = self._recent(key, window, now)
                if len(times) >= limit:
                    longest = max(longest, window - (now - times[-limit]))
            if not longest:
                for key, _limit, _window in checks:
                    self._add(key, now)
            return longest

    def give_back(self, key, now: float) -> None:
        with self._lock:
            times = self._seen.get(key)
            if times and now in times:
                times.remove(now)
                if not times:
                    del self._seen[key]

    def seen(self, key, window: float, now: float) -> bool:
        with self._lock:
            return bool(self._recent(key, window, now))


def _too_many(seconds: float) -> bytes:
    return json.dumps({"ok": False, "error": "too_many_attempts", "retry_after": int(seconds) + 1},
                      separators=(",", ":")).encode("utf-8") + b"\n"


def _auth_gate(account, request: dict):
    """login_flow.auth_gate, looked up at each sign-in (login_flow reloads
    with every deploy; this module only with a restart). None: go on."""
    flow = sys.modules.get("sightline_dev.login_flow")
    gate = getattr(flow, "auth_gate", None)
    if gate is None:
        return None
    try:
        return gate(account.account_id, account.handle, request)
    except Exception:
        return None


def _ok_extras(account) -> dict:
    """login_flow.auth_ok_extras: more top-level fields for a sign-in's
    answer (Nov 19: "test_servers"), never the three it has."""
    hook = _flow_hook("auth_ok_extras")
    if hook is None:
        return {}
    try:
        more = hook(account.account_id, account.handle)
    except Exception:
        return {}
    if not isinstance(more, dict):
        return {}
    return {k: v for k, v in more.items()
            if isinstance(k, str) and k not in ("ok", "profile", "credential")
            and isinstance(v, (bool, int, str))}


def _flow_hook(name: str):
    """A sign-in step that lives in login_flow (reloaded with every deploy),
    or None while it isn't loaded."""
    return getattr(sys.modules.get("sightline_dev.login_flow"), name, None)


def _reply(document: dict) -> bytes:
    return json.dumps(document, separators=(",", ":")).encode("utf-8") + b"\n"


def _read_line(conn: ssl.SSLSocket, limit: int) -> bytes | None:
    data = bytearray()
    until = time.monotonic() + REQUEST_SECONDS
    while len(data) <= limit:
        if time.monotonic() > until:
            return None
        chunk = conn.recv(4096)
        if not chunk:
            return None
        newline = chunk.find(b"\n")
        if newline >= 0:
            data.extend(chunk[:newline])
            return bytes(data) if len(data) <= limit else None
        data.extend(chunk)
    return None


class AuthServer:
    def __init__(
        self,
        store: AccountStore,
        cert_path: str,
        key_path: str,
        host: str,
        port: int,
        log: EventLog,
        *,
        registration_open: bool = True,
    ) -> None:
        self._store = store
        self._log = log
        self._limits = Limits()
        self._registration_open = registration_open
        self._server = ThreadedTLSServer(
            host,
            port,
            cert_path,
            key_path,
            self._handle,
            on_error=lambda exc: log.write("auth_error", error=type(exc).__name__),
        )
        self.host, self.port = self._server.host, self._server.port

    def start(self) -> "AuthServer":
        self._server.start()
        return self

    def close(self) -> None:
        self._server.close()

    def _handle(self, conn: ssl.SSLSocket, peer: tuple) -> None:
        conn.settimeout(8.0)
        line = _read_line(conn, MAX_AUTH_REQUEST_BYTES)
        reply = self._process(line, peer)
        if reply is None:
            time.sleep(FAILURE_DELAY_SECONDS)
            conn.sendall(_FAIL)
        else:
            conn.sendall(reply)

    def _process(self, line: bytes | None, peer: tuple) -> bytes | None:
        try:
            request = json.loads(line.decode("utf-8")) if line else None
            if type(request) is not dict:
                raise ValueError("request must be an object")
            action = request.get("action")
            username = request.get("username")
            password = request.get("password")
            ip = str(peer[0])
            name_key = ("name", str(username).lower()[:64])
            limited = ip not in LOCAL_PEERS
            now = time.monotonic()
            if action == "register":
                if not self._registration_open:
                    raise AccountError("registration is closed")
                if limited:
                    # counted before the account is made (many at once slipped past the limit), given back if it isn't
                    wait = self._limits.take([(("reg", ip), IP_REGISTERS, REGISTER_WINDOW),
                                              (("regtry", ip), IP_REGISTER_TRIES, REGISTER_WINDOW)], now)
                    if wait:
                        self._log.write("auth_limited", action=action, peer=ip)
                        return _too_many(wait)
                account = None
                try:
                    if type(password) is not str or len(password) < MIN_NEW_PASSWORD:
                        raise AccountError("password is too short")
                    check = _flow_hook("auth_register_check")
                    refusal = check(request) if check is not None else None
                    if refusal is not None:      # new accounts come through Discord
                        self._log.write("auth_register_refused", error=refusal.get("error"), peer=ip)
                        return _reply(refusal)
                    with HASHING:
                        account = self._store.register(username, password, request.get("handle"))
                finally:
                    if limited and account is None:
                        self._limits.give_back(("reg", ip), now)
            elif action == "login":
                known_key = ("known", ip, name_key[1])
                counted = []
                if limited:
                    counted = [(("ip", ip), IP_FAILS, IP_WINDOW), (("signin", ip), IP_SIGN_INS, SIGN_INS_WINDOW)]
                    if not self._limits.seen(known_key, KNOWN_WINDOW, now):
                        counted.append((name_key, NAME_FAILS, NAME_WINDOW))
                    wait = self._limits.take(counted, now)
                    if wait:
                        self._log.write("auth_limited", action=action, peer=ip)
                        return _too_many(wait)
                with HASHING:
                    account = self._store.login(username, password)
                if account is None:
                    self._log.write("auth_failed", action=action, peer=peer[0])
                    return None
                if limited:
                    self._limits.give_back(("ip", ip), now)
                    self._limits.clear(known_key)
                    self._limits.note(known_key, now)
                self._limits.clear(name_key)
                # the second step (Nov 2, the owner: a password alone isn't
                # enough): login_flow.auth_password_check asks for the
                # account's Discord too while "password_needs_discord" is on
                check = _flow_hook("auth_password_check")
                second = check(account, request) if check is not None else None
                if second is not None:
                    self._log.write("auth_second_step", error=second.get("error"),
                                    account=account.account_id, peer=ip)
                    return _reply(second)
            elif action == "discord":
                # Sign in with Discord (Nov 2): login_flow.auth_discord checks
                # the Discord sign-in with Discord, then gives the linked
                # account, or makes one with the call sign the player chose
                new = bool(request.get("handle"))
                if limited:
                    wait = self._limits.wait([(("ip", ip), IP_FAILS, IP_WINDOW)], now)
                    if new and not wait:         # counted first, as above
                        wait = self._limits.take([(("reg", ip), IP_REGISTERS, REGISTER_WINDOW),
                                                  (("regtry", ip), IP_REGISTER_TRIES, REGISTER_WINDOW)], now)
                    if wait:
                        self._log.write("auth_limited", action=action, peer=ip)
                        return _too_many(wait)
                hook = _flow_hook("auth_discord")
                if hook is None:
                    raise ValueError("unknown action")
                account, document = None, None
                try:
                    account, document = hook(self._store, request, registration_open=self._registration_open)
                finally:
                    if limited and new and not (account is not None and (document or {}).get("created")):
                        self._limits.give_back(("reg", ip), now)
                if account is None:
                    error = (document or {}).get("error")
                    self._log.write("auth_discord", error=error, peer=ip)
                    if limited and error in ("discord_signin_invalid", "account_unavailable"):
                        self._limits.note(("ip", ip), now)
                    return _reply(document) if document else None
            elif action == "devkey":
                # a key in place of a password, for a test account (login_flow.auth_devkey; off without "dev_keys")
                if limited:
                    wait = self._limits.wait([(("ip", ip), IP_FAILS, IP_WINDOW)], now)
                    if wait:
                        self._log.write("auth_limited", action=action, peer=ip)
                        return _too_many(wait)
                hook = _flow_hook("auth_devkey")
                if hook is None:
                    raise ValueError("unknown action")
                account, document = hook(self._store, request)
                if account is None:
                    self._log.write("auth_devkey", error=(document or {}).get("error"), peer=ip)
                    if limited:
                        self._limits.note(("ip", ip), now)
                    return None
            else:
                raise ValueError("unknown action")
            gate = _auth_gate(account, request)
            if gate is not None:
                # not linked to Discord yet (login_flow.auth_gate): the code
                # to post, for a launcher that can show it; no launch
                self._log.write("auth_link_required", action=action, account=account.account_id, peer=peer[0])
                return json.dumps(gate, separators=(",", ":")).encode("utf-8") + b"\n"
            credential = self._store.issue_credential(account.account_id)
            snapshot = PlayerAccountSnapshot.from_account(account)
        except (AccountError, ValueError, UnicodeDecodeError) as exc:
            self._log.write("auth_rejected", error=type(exc).__name__, peer=peer[0])
            return None
        self._log.write(
            "auth_ok",
            action=action,
            account=account.account_id,
            launch=credential.launch_id.hex()[:8],
            peer=peer[0],
        )
        document = {
            "ok": True,
            "profile": snapshot.to_public_dict(),
            "credential": credential_to_dict(credential),
        }
        document.update(_ok_extras(account))
        return json.dumps(document, separators=(",", ":")).encode("utf-8") + b"\n"
