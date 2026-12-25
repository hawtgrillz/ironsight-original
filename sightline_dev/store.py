# SPDX-License-Identifier: AGPL-3.0-only
"""SQLite account and launch-credential store."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import json
from pathlib import Path
import secrets
import sqlite3
import threading
import time
from typing import Mapping

from ironsight_retail.relay_identity import LaunchCredential

# (Dec 23, the security audit) 600,000 rounds for every password set from now on. How many a hash was made with is in its
# salt: 20 bytes, the first four the number; 16 bytes: one from before, 200,000. A new column would have locked out whoever
# resets a password by writing salt and hash (an older copy of this file).
PBKDF2_ROUNDS = 600_000
OLD_ROUNDS = 200_000
# A launch credential is the game session: the player's relay stops opening
# new connections once it expires, so a game left open past it got
# "Disconnected from the server" on the next match (Oct 22, after 6 h).
# 24 h covers a long play session; signing in again issues a new one.
CREDENTIAL_TTL_SECONDS = 24 * 3600
# Exact shape required by the launcher (Start-RetailLab.ps1): these six keys,
# u32 values, display_level u16.
DEFAULT_WALLET = {"level": 1, "xp": 0, "display_level": 1, "gp": 0, "chips": 0, "cash": 0}
_MAX_U32 = (1 << 32) - 1


class AccountError(ValueError):
    """Safe-to-report account failure."""


@dataclass(frozen=True, slots=True)
class Account:
    """Matches the ``AccountSnapshotSource`` protocol in ``auth_wire``."""

    account_id: int
    player_id: int
    profile_id: int
    handle: str
    wallet: Mapping[str, int]


def _new_salt() -> bytes:
    return PBKDF2_ROUNDS.to_bytes(4, "big") + secrets.token_bytes(16)


def _rounds(salt: bytes) -> int:
    return int.from_bytes(salt[:4], "big") if len(salt) == 20 else OLD_ROUNDS


def _hash_password(password: str, salt: bytes) -> bytes:
    """Always PBKDF2_ROUNDS' worth of work: how long an answer takes must not say whether an account is an older one."""
    rounds = _rounds(salt)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
    if rounds < PBKDF2_ROUNDS:
        hashlib.pbkdf2_hmac("sha256", b"x", salt, PBKDF2_ROUNDS - rounds)
    return digest


def _clean(value: object, label: str, low: int, high: int) -> str:
    if (
        type(value) is not str
        or not low <= len(value) <= high
        or any(ch in "\r\n\x00" for ch in value)
    ):
        raise AccountError(f"{label} is invalid")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:       # half a character (JSON "\ud800"): SQLite can't store it, after it began to write
        raise AccountError(f"{label} is invalid") from None
    return value


class AccountStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS accounts(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              username TEXT NOT NULL UNIQUE COLLATE NOCASE,
              handle TEXT NOT NULL UNIQUE COLLATE NOCASE,
              salt BLOB NOT NULL,
              pw_hash BLOB NOT NULL,
              wallet TEXT NOT NULL,
              created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS credentials(
              launch_id TEXT PRIMARY KEY,
              relay_key TEXT NOT NULL,
              expires_at INTEGER NOT NULL,
              account_id INTEGER NOT NULL REFERENCES accounts(id)
            );
            """
        )
        self._db.commit()

    # accounts -------------------------------------------------------------

    def register(self, username: object, password: object, handle: object) -> Account:
        name = _clean(username, "username", 3, 64)
        nick = _clean(handle, "handle", 1, 64)
        for value, label in ((name, "username"), (nick, "handle")):
            if not value.isprintable():       # colour codes and the like, shown in the owner's window (not asked at a sign-in:
                raise AccountError(f"{label} is invalid")      # an account that has them already goes on)
        pw = _clean(password, "password", 1, 1024)
        if len(pw.encode("utf-8")) > 1024:
            raise AccountError("password is invalid")
        salt = _new_salt()
        digest = _hash_password(pw, salt)
        with self._lock:
            try:
                cur = self._db.execute(
                    "INSERT INTO accounts(username, handle, salt, pw_hash, wallet,"
                    " created_at) VALUES(?,?,?,?,?,?)",
                    (name, nick, salt, digest, json.dumps(DEFAULT_WALLET), int(time.time())),
                )
                self._db.commit()
            except sqlite3.IntegrityError as exc:
                self._db.rollback()
                raise AccountError("username or handle is taken") from exc
            except BaseException:
                self._db.rollback()      # a transaction left open keeps an old view of the file: see issue_credential
                raise
            return self._account(cur.lastrowid)

    def login(self, username: object, password: object) -> Account | None:
        name = _clean(username, "username", 1, 64)
        pw = _clean(password, "password", 1, 1024)
        with self._lock:
            row = self._db.execute(
                "SELECT id, salt, pw_hash FROM accounts WHERE username = ?", (name,)
            ).fetchone()
        # Hash even for unknown users so timing does not reveal them.
        salt = bytes(row[1]) if row else PBKDF2_ROUNDS.to_bytes(4, "big") + bytes(16)
        digest = _hash_password(pw, salt)
        if row is None or not hmac.compare_digest(digest, row[2]):
            return None
        with self._lock:
            return self._account(row[0])

    def get_account(self, account_id: int) -> Account:
        with self._lock:
            return self._account(account_id)

    def _account(self, account_id: int) -> Account:
        row = self._db.execute(
            "SELECT handle, wallet FROM accounts WHERE id = ?", (account_id,)
        ).fetchone()
        if row is None or account_id > _MAX_U32:
            raise AccountError("account is unavailable")
        return Account(
            account_id=account_id,
            player_id=account_id,
            profile_id=account_id,
            handle=row[0],
            wallet={k: int(json.loads(row[1]).get(k, v)) for k, v in DEFAULT_WALLET.items()},
        )

    # admin (run_server.py list-accounts / reset-password) -------------------

    def list_accounts(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, username, handle, created_at FROM accounts ORDER BY id"
            ).fetchall()
        return [{"id": r[0], "username": r[1], "handle": r[2], "created_at": r[3]} for r in rows]

    def reset_password(self, username: object, password: object) -> int:
        """Give an account a new password and end its current sessions (a running server cuts them: launch_ended).
        Returns the account id. Passwords are stored only as salted PBKDF2
        hashes, so an old password can't be shown, only replaced."""
        name = _clean(username, "username", 1, 64)
        pw = _clean(password, "password", 6, 1024)
        salt = _new_salt()
        digest = _hash_password(pw, salt)
        with self._lock:
            row = self._db.execute("SELECT id FROM accounts WHERE username = ?", (name,)).fetchone()
            if row is None:
                raise AccountError("no account with that name")
            try:
                self._db.execute("UPDATE accounts SET salt = ?, pw_hash = ? WHERE id = ?", (salt, digest, row[0]))
                self._db.execute("DELETE FROM credentials WHERE account_id = ?", (row[0],))
                self._db.commit()
            except BaseException:
                self._db.rollback()
                raise
        return row[0]

    def rename(self, account_id: int, handle: object) -> str:
        """A new in-game name (call sign) for an account; unique, whatever
        the case. Raises AccountError when it is taken or invalid. The
        sessions stay: the game shows the new name from its next login."""
        nick = _clean(handle, "handle", 1, 64)
        if not nick.isprintable():
            raise AccountError("handle is invalid")
        with self._lock:
            try:
                cur = self._db.execute("UPDATE accounts SET handle = ? WHERE id = ?", (nick, int(account_id)))
                if cur.rowcount != 1:
                    self._db.rollback()
                    raise AccountError("account is unavailable")
                self._db.commit()
            except sqlite3.IntegrityError as exc:
                self._db.rollback()
                raise AccountError("handle is taken") from exc
            except BaseException:
                self._db.rollback()
                raise
        return nick

    def handle_taken(self, handle: str, but: int | None = None) -> bool:
        with self._lock:
            row = self._db.execute("SELECT id FROM accounts WHERE handle = ?", (str(handle),)).fetchone()
        return row is not None and row[0] != but

    # launch credentials ---------------------------------------------------

    def issue_credential(
        self, account_id: int, ttl: int = CREDENTIAL_TTL_SECONDS
    ) -> LaunchCredential:
        launch_id = secrets.token_bytes(16)
        while not any(launch_id):
            launch_id = secrets.token_bytes(16)
        credential = LaunchCredential(
            launch_id=launch_id,
            relay_key=secrets.token_bytes(32),
            expires_at=int(time.time()) + ttl,
        )
        with self._lock:
            for again in (True, False):
                try:
                    self._db.execute("DELETE FROM credentials WHERE expires_at < ?", (int(time.time()),))
                    self._db.execute(
                        "INSERT INTO credentials(launch_id, relay_key, expires_at, account_id)"
                        " VALUES(?,?,?,?)",
                        (launch_id.hex(), credential.relay_key.hex(), credential.expires_at, account_id),
                    )
                    self._db.commit()
                    break
                except sqlite3.OperationalError:
                    # "database is locked" for good, once another program (reset-password) wrote to the file while a
                    # transaction was open here: nobody could sign in until a restart. A rollback ends it.
                    self._db.rollback()
                    if not again:
                        raise
        return credential

    def lookup_launch(self, launch_id: bytes) -> tuple[LaunchCredential, int] | None:
        """Return the unexpired credential and its account id, or None."""

        with self._lock:
            row = self._db.execute(
                "SELECT relay_key, expires_at, account_id FROM credentials"
                " WHERE launch_id = ?",
                (bytes(launch_id).hex(),),
            ).fetchone()
        if row is None or row[1] <= time.time():
            return None
        return (
            LaunchCredential(
                launch_id=bytes(launch_id),
                relay_key=bytes.fromhex(row[0]),
                expires_at=row[1],
            ),
            row[2],
        )

    def launch_ended(self, launch_id: bytes, expires_at: int) -> bool:
        """Was this sign-in ended before its time (a new password, an account that was shut)? One that only grew old
        wasn't: whoever plays past it plays on."""
        if expires_at <= time.time():
            return False
        with self._lock:
            row = self._db.execute("SELECT 1 FROM credentials WHERE launch_id = ?", (bytes(launch_id).hex(),)).fetchone()
        return row is None and expires_at > time.time()

    def close(self) -> None:
        with self._lock:
            self._db.close()
