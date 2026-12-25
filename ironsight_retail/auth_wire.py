# SPDX-License-Identifier: AGPL-3.0-only
"""What a sign-in answer is made of: what players may know of their account, and the launch they were given.

The answer is JSON. Reading is as strict as writing: a field that is missing or wrong is a ValueError.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from .relay_identity import credential_from_dict, credential_to_dict

__all__ = ["MAX_AUTH_REQUEST_BYTES", "PlayerAccountSnapshot", "credential_from_dict", "credential_to_dict"]

MAX_AUTH_REQUEST_BYTES = 8192                # a question or an answer: one line of JSON
SCHEMA_VERSION = 1
MAX_NAME = 64                                # characters
_U32, _U64 = 1 << 32, 1 << 64
_NUMBERS = ("account_id", "player_id", "profile_id")


def one_line(text) -> bool:
    """Text that can't end a line or a string early."""
    return isinstance(text, str) and not any(c in text for c in "\r\n\0")


def _number(value, limit: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value < limit


@dataclass(frozen=True, slots=True)
class PlayerAccountSnapshot:
    """An account as its player may see it, at one moment."""

    account_id: int
    player_id: int
    profile_id: int
    handle: str
    wallet: Mapping[str, int]

    def __post_init__(self) -> None:
        for name in _NUMBERS:
            if not _number(getattr(self, name), _U32):
                raise ValueError(f"{name} must be a whole number of 32 bits")
        if not one_line(self.handle) or not 1 <= len(self.handle) <= MAX_NAME:
            raise ValueError(f"handle must be 1 to {MAX_NAME} characters on one line")
        if not isinstance(self.wallet, Mapping):
            raise ValueError("wallet must map names to amounts")
        wallet = dict(self.wallet)
        for name, amount in wallet.items():
            if not isinstance(name, str) or not 1 <= len(name) <= MAX_NAME:
                raise ValueError(f"a wallet name must be 1 to {MAX_NAME} characters")
            if not _number(amount, _U64):
                raise ValueError(f"wallet: {name!r} must be a whole number of 64 bits")
        object.__setattr__(self, "wallet", MappingProxyType(wallet))      # a copy of our own, for reading only

    @classmethod
    def from_account(cls, account) -> PlayerAccountSnapshot:
        """From anything that has these five as attributes."""
        return cls(*(getattr(account, name) for name in (*_NUMBERS, "handle", "wallet")))

    def to_public_dict(self) -> dict:
        return {"schema_version": SCHEMA_VERSION, **{name: getattr(self, name) for name in _NUMBERS},
                "handle": self.handle, "wallet": dict(self.wallet)}

    @classmethod
    def from_public_dict(cls, data) -> PlayerAccountSnapshot:
        """to_public_dict's way back."""
        return cls(*_fields(data, *_NUMBERS, "handle", "wallet"))


def _fields(data, *names: str) -> list:
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    if not _number(data.get("schema_version"), _U32) or data["schema_version"] != SCHEMA_VERSION:
        raise ValueError("a schema version other than 1")
    missing = [name for name in names if name not in data]
    if missing:
        raise ValueError("missing: " + ", ".join(missing))
    return [data[name] for name in names]
