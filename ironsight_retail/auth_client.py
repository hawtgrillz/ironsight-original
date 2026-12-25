# SPDX-License-Identifier: AGPL-3.0-only
"""Signing in, from the player's side: a class for programs, and a command line for the launcher's windows.

One TLS connection for each question: one line of JSON there, one line back. The server's certificate is known by its
SHA-256 alone. Anyone can run a server without buying a certificate, and nobody else can pass for it: until the hash is
right, not a byte of the question is sent.

Errors never hold a password, token or key, so that they can be shown and logged. The launcher's windows read the text
of an error to choose their own words for it: AuthClientError lists the texts. None of them has brackets, because a
window shows what stands in the last pair of them.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import socket
import ssl
import sys
import time
from pathlib import Path
from typing import NamedTuple

from .auth_wire import (MAX_AUTH_REQUEST_BYTES, MAX_NAME, PlayerAccountSnapshot, credential_from_dict,
                        credential_to_dict, one_line)
from .relay_identity import LaunchCredential

DEFAULT_PORT = 30446
PLAYER_TIMEOUT = 25.0                        # s: a player on a slow line would rather wait
MAX_PASSWORD_BYTES = 1024
ACCESS_FILE = "current-player-access.json"

UNAVAILABLE = "authentication service is unavailable"
UNREADABLE = "authentication service returned an invalid response"
ANOTHER_SERVER = "the server's certificate is not the expected one"
REFUSED = "authentication failed"
# steps of a sign-in with Discord that the window has to show
DISCORD_STEPS = frozenset((
    "discord_new_player", "discord_choose_account", "discord_confirm_required", "discord_mismatch",
    "discord_signin_invalid", "discord_signup_required", "discord_confirm_unavailable", "handle_taken",
    "handle_invalid", "registration_closed", "account_banned"))
_TOKEN = re.compile(r"[A-Za-z0-9._~-]{16,200}")
_LINK_CODE, _CHANNEL = re.compile("[A-Z0-9]{4}-[A-Z0-9]{4}"), re.compile("[a-z0-9-]{1,40}")


class AuthClientError(RuntimeError):
    """Not signed in. The texts, for whoever shows them:

    authentication service is unavailable                   no connection, or no answer
    authentication service returned an invalid response     an answer that can't be read
    the server's certificate is not the expected one
    too many sign-in attempts, try again in <n> minutes
    discord link required: <code> <channel>
    discord step: <what> <JSON>
    authentication failed                                   anything else; the server doesn't say what
    """


class _Unavailable(AuthClientError):
    """The question may or may not have arrived: worth another try."""


def _own_pins() -> frozenset[str]:
    """The sign-in certificates of the servers this launcher belongs to (client/product.json). A Discord token goes to
    these and to nobody else. No such file, as on a server: none."""
    try:
        path = Path(__file__).resolve().parents[2] / "client" / "product.json"
        pins = json.loads(path.read_text(encoding="utf-8-sig"))["own_sign_in_certificates"]
        return frozenset(pin.upper() for pin in pins if re.fullmatch("[0-9a-fA-F]{64}", pin))
    except (OSError, ValueError, LookupError, TypeError):
        return frozenset()


OUR_AUTH_PINS = _own_pins()


class SignedIn(NamedTuple):
    """A player who is signed in, and their launch."""

    profile: PlayerAccountSnapshot
    credential: LaunchCredential
    access: dict                             # {"test_servers": true or false}, or empty if the server didn't say


class AuthClient:
    """Asks one server. Nothing is connected until one of login(), register() and discord()."""

    def __init__(self, host: str, port: int, certificate_sha256: str | bytes, *, timeout: float = 8.0,
                 link_aware: bool = False, own_keys: bool = False) -> None:
        """link_aware: the caller can show a player how to link a Discord account. Without it the server lets them in
        and says it in the lobby. own_keys: this player has keys of their own in the game's settings. The server then
        doesn't let the game ask a new account to select a control type, which sets all keys to standard."""
        if not one_line(host) or not host.strip():
            raise ValueError("the server's address is missing")
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError("a port is a whole number from 1 to 65535")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout < math.inf:
            raise ValueError("the timeout is a number of seconds over 0")
        self.host, self.port, self.timeout = host, port, float(timeout)
        self._certificate = _fingerprint(certificate_sha256)
        self._always = {name: True for name, on in (("link_aware", link_aware), ("own_keys", own_keys)) if on}

    def __repr__(self) -> str:
        return f"<AuthClient {self.host}:{self.port}>"

    def login(self, username: str, password: str, discord_token: str | None = None) -> SignedIn:
        question = {"action": "login", "username": _name("username", username), "password": _password(password)}
        if discord_token is not None:
            question["discord_token"] = self._token(discord_token)
        return self._twice(question, question)

    def register(self, username: str, password: str, handle: str) -> SignedIn:
        login = {"action": "login", "username": _name("username", username), "password": _password(password)}
        return self._twice({**login, "action": "register", "handle": _name("handle", handle)}, login)

    def discord(self, discord_token: str, *, handle: str | None = None, username: str | None = None) -> SignedIn:
        """Sign in with Discord: with an in-game name for a new account, with an account name to choose one of several."""
        question = {"action": "discord", "discord_token": self._token(discord_token)}
        if handle is not None:
            question["handle"] = _name("handle", handle)
        if username is not None:
            question["username"] = _name("username", username)
        return self._once(question)

    def _token(self, token) -> str:
        if self._certificate.hex().upper() not in OUR_AUTH_PINS:
            raise AuthClientError("this server is not one of ours: a Discord sign-in is not sent to it")
        if not isinstance(token, str) or not _TOKEN.fullmatch(token):
            raise ValueError("the Discord sign-in isn't in the form it should have")
        return token

    # ---- question and answer

    def _twice(self, question: dict, again: dict) -> SignedIn:
        """Without an answer, once more as a login: a registration may have arrived all the same."""
        try:
            return self._once(question)
        except _Unavailable as exc:
            first = exc
        try:
            return self._once(again)
        except AuthClientError:
            raise first from None

    def _once(self, question: dict) -> SignedIn:
        answer = self._request({**question, **self._always})
        if not isinstance(answer, dict) or not isinstance(answer.get("ok"), bool):
            raise AuthClientError(UNREADABLE)
        if not answer["ok"]:
            raise AuthClientError(_reason(answer))
        try:
            test_servers = answer.get("test_servers")
            return SignedIn(PlayerAccountSnapshot.from_public_dict(answer.get("profile")),
                            credential_from_dict(answer.get("credential")),
                            {"test_servers": test_servers} if isinstance(test_servers, bool) else {})
        except ValueError:
            pass
        raise AuthClientError(UNREADABLE)

    def _request(self, document: dict) -> dict:
        """The only place that sends anything: one question, one answer, all of it within the timeout."""
        line = json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
        if len(line) > MAX_AUTH_REQUEST_BYTES:
            raise ValueError("name and password are too long together")
        until = time.monotonic() + self.timeout
        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout) as plain:
                plain.settimeout(_left(until))
                with _tls().wrap_socket(plain) as conn:
                    certificate = conn.getpeercert(binary_form=True) or b""
                    if not hmac.compare_digest(hashlib.sha256(certificate).digest(), self._certificate):
                        raise AuthClientError(ANOTHER_SERVER)
                    conn.settimeout(_left(until))
                    conn.sendall(line)
                    answer = _read_line(conn, until)
        except OSError as exc:                       # (TLS errors and timeouts are OSErrors too)
            raise _Unavailable(UNAVAILABLE) from exc
        return _object(answer)


def _tls() -> ssl.SSLContext:
    """TLS 1.2 or newer. No authority and no host name is asked: _request compares the certificate itself."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def _left(until: float) -> float:
    left = until - time.monotonic()
    if left <= 0:
        raise TimeoutError("the server took too long")
    return left


def _read_line(conn: ssl.SSLSocket, until: float) -> bytes:
    got = bytearray()
    while b"\n" not in got:
        if len(got) >= MAX_AUTH_REQUEST_BYTES:
            raise AuthClientError(UNREADABLE)
        conn.settimeout(_left(until))
        more = conn.recv(MAX_AUTH_REQUEST_BYTES - len(got))
        if not more and not got:
            raise _Unavailable(UNAVAILABLE)
        if not more:
            raise AuthClientError(UNREADABLE)
        got += more
    return bytes(got[:got.index(b"\n")])


def _object(line: bytes) -> dict:
    try:
        answer = json.loads(line.decode("utf-8"))
    except (ValueError, RecursionError):             # (raised below: the error would hold the answer, and with it the key)
        answer = None
    if not isinstance(answer, dict):
        raise AuthClientError(UNREADABLE)
    return answer


# ---------------------------------------------------------------------------
# Why not

def _reason(answer: dict) -> str:
    error = answer.get("error")
    if error == "too_many_attempts":
        wait = answer.get("retry_after")
        known = isinstance(wait, (int, float)) and not isinstance(wait, bool) and 0 <= wait < 1e9
        return f"too many sign-in attempts, try again in {max(1, math.ceil(wait / 60)) if known else 10} minutes"
    if error == "discord_link_required":
        code, channel = answer.get("link_code"), answer.get("link_channel")
        if isinstance(code, str) and isinstance(channel, str) and _LINK_CODE.fullmatch(code) and _CHANNEL.fullmatch(channel):
            return f"discord link required: {code} {channel}"
    if isinstance(error, str) and error in DISCORD_STEPS:
        return f"discord step: {error} {json.dumps(_discord_details(answer), separators=(',', ':'))}"
    return REFUSED


def _discord_details(answer: dict) -> dict:
    """What the window needs for the step, and nothing else of the answer."""
    details = {name: answer[name][:most] for name, most in (("discord_name", 32), ("why", 120))
               if isinstance(answer.get(name), str)}
    if isinstance(answer.get("accounts"), list):
        details["accounts"] = [{name: account[name][:MAX_NAME] for name in ("username", "handle")}
                               for account in answer["accounts"][:10]
                               if isinstance(account, dict) and all(isinstance(account.get(n), str) for n in ("username", "handle"))]
    return details


# ---------------------------------------------------------------------------
# What a player typed

def _fingerprint(value) -> bytes:
    if isinstance(value, str) and re.fullmatch("[0-9a-fA-F]{64}", value):
        return bytes.fromhex(value)
    if isinstance(value, (bytes, bytearray)) and len(value) == 32:
        return bytes(value)
    raise ValueError("the certificate's SHA-256 is 64 hex digits or 32 bytes")


def _name(what: str, text) -> str:
    if not one_line(text) or not 1 <= len(text) <= MAX_NAME or _utf8_length(text) is None:
        raise ValueError(f"the {what} must be 1 to {MAX_NAME} characters on one line")
    return text


def _password(text) -> str:
    if not one_line(text) or not text or (_utf8_length(text) or MAX_PASSWORD_BYTES + 1) > MAX_PASSWORD_BYTES:
        raise ValueError(f"the password must be 1 to {MAX_PASSWORD_BYTES} bytes on one line")
    return text


def _utf8_length(text: str) -> int | None:
    """None: half a character, which can't be sent."""
    try:
        return len(text.encode("utf-8"))
    except UnicodeEncodeError:
        return None


# ---------------------------------------------------------------------------
# The command line, for the launcher's windows

def save_json(path, document: dict) -> None:
    """Whole or not at all: written beside its place and moved there. On Windows the player's own folder keeps others
    out, elsewhere the file's rights do."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    beside = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    try:
        with open(os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(document, fh, ensure_ascii=False)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        for left in range(9, -1, -1):                # a virus scanner may hold the old file for a moment
            try:
                os.replace(beside, path)
                break
            except PermissionError:
                if not left:
                    raise
                time.sleep(0.1)
    finally:
        beside.unlink(missing_ok=True)


def _save(result: SignedIn, credential_path: str | None, profile_path: str | None) -> None:
    if credential_path:
        save_json(credential_path, credential_to_dict(result.credential))
    if not profile_path:
        return
    save_json(profile_path, result.profile.to_public_dict())
    access = Path(profile_path).with_name(ACCESS_FILE)
    try:
        if result.access:
            save_json(access, result.access)
        else:
            access.unlink(missing_ok=True)
    except OSError:
        pass                                         # only which servers the window lists


class _Parser(argparse.ArgumentParser):
    def error(self, message):                        # one line, as every other reason
        raise ValueError(message)


def _arguments(argv) -> argparse.Namespace:
    parser = _Parser(prog="auth_client", description="Sign a player in and save what the launcher needs for the start.")
    parser.add_argument("action", choices=("login", "register", "discord"))
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--cert-sha256", required=True)
    parser.add_argument("--username")
    parser.add_argument("--handle")
    parser.add_argument("--password-stdin", action="store_true", help="the password is the first line of the input")
    parser.add_argument("--discord-token-stdin", action="store_true", help="the Discord sign-in is the next line of the input")
    parser.add_argument("--own-keys", action="store_true", help="the player has keys of their own: the game doesn't ask for a control type")
    parser.add_argument("--credential-output")
    parser.add_argument("--profile-output")
    args = parser.parse_args(argv)
    if args.password_stdin and not args.username:
        parser.error("--password-stdin needs --username")
    if args.password_stdin and args.action == "register" and not args.handle:
        parser.error("register with --password-stdin needs --handle")
    if args.action == "discord" and not args.discord_token_stdin:
        parser.error("discord needs --discord-token-stdin")
    return args


def _input_lines():
    """The lines of the standard input as they are asked for. Some consoles put a UTF-8 mark before the first."""
    first = True
    while True:
        raw = sys.stdin.buffer.readline(MAX_AUTH_REQUEST_BYTES)
        if not raw:
            raise ValueError("the input ended too early")
        if first:
            raw = raw.removeprefix(b"\xef\xbb\xbf")
        first = False
        try:
            line = raw.decode("utf-8")
        except UnicodeDecodeError:
            line = None                              # (the error would hold the password)
        if line is None:
            raise ValueError("the input isn't UTF-8")
        yield line.removesuffix("\n").removesuffix("\r")


def _sign_in(args: argparse.Namespace) -> SignedIn:
    client, lines = AuthClient(args.host, args.port, args.cert_sha256, timeout=PLAYER_TIMEOUT, link_aware=True,
                               own_keys=args.own_keys), _input_lines()
    username, password = args.username, None
    if args.action != "discord":
        if args.password_stdin:
            password = next(lines)
        else:
            username = username or input("Account name: ")
            password = getpass.getpass("Password: ")
    token = next(lines) if args.discord_token_stdin else None
    if args.action == "discord":
        return client.discord(token, handle=args.handle, username=username)
    if args.action == "register":
        return client.register(username, password, args.handle or input("In-game name: "))
    return client.login(username, password, token)


def main(argv=None) -> int:
    try:
        args = _arguments(argv)
        result = _sign_in(args)
        _save(result, args.credential_output, args.profile_output)
    except (AuthClientError, ValueError, EOFError) as exc:
        reason = str(exc) or "no input"
    except OSError as exc:
        reason = f"could not write the sign-in files: {type(exc).__name__}"
    except KeyboardInterrupt:
        reason = "stopped"
    else:
        print(f"Authenticated as {result.profile.handle}. The sign-in is saved for the next start of the game.", flush=True)
        return 0
    print(" ".join(reason.split()), file=sys.stderr, flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
