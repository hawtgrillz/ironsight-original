# SPDX-License-Identifier: AGPL-3.0-only
"""Whose connection is this? And: the match packets, encrypted.

At sign-in the server gives a player's launcher a launch: a public number and a secret key, good for one start of the
game. The game itself knows nothing of it. The launcher's relays stand between game and server and prove with the key
that a connection belongs to that launch.

TCP: the relay opens a TLS connection and sends 78 bytes, once. After them comes the game's own stream, untouched.

    0   4   mark
    4   1   version, 1
    5   1   lane: which of the game's connections it is
    6   16  the launch's number
    22  8   when it was made, Unix seconds
    30  16  random, new for each connection (the server takes each only once)
    46  32  HMAC-SHA-256 of all before it, with the launch's key

UDP: every packet of the match travels in one packet of ours, 62 bytes longer.

    0   4   mark
    4   1   mode, 2: encrypted
    5   1   direction
    6   16  the launch's number
    22  16  the sender's random part, the same for all of its packets
    38  8   the packet's number, from 1
    46  n   the game's packet, encrypted (ChaCha20-Poly1305)
    46+n 16 the encryption's check value; it covers bytes 0 to 45 too

Numbers are big endian here, unlike the game's. In every function `now` is the time to go by, in Unix seconds; left out,
it is the clock's.
"""
from __future__ import annotations

import enum
import hashlib
import hmac
import json
import math
import os
import re
import stat
import struct
import time
from dataclasses import dataclass, field
from typing import NamedTuple

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

# ---------------------------------------------------------------------------
# Errors and names


class RelayIdentityError(ValueError):
    """Something about a launch or its proof isn't right."""


class LaunchCredentialError(RelayIdentityError):
    """The launch itself: wrong, unreadable or expired."""


class LaunchAuthenticationError(RelayIdentityError):
    """A connection or packet that doesn't prove it belongs to the launch."""


class RelayLane(enum.IntEnum):
    """Which of the game's connections."""

    PRIMARY = 1                  # signing in, and the match
    CHANNEL = 2                  # the lobby

    @property
    def wire_name(self) -> str:
        return self.name.lower()

    @classmethod
    def from_name(cls, text: str) -> RelayLane:
        """wire_name's way back."""
        for lane in cls:
            if lane.wire_name == text:
                return lane
        raise ValueError(f"unknown lane {text!r}")


class RelayDirection(enum.IntEnum):
    CLIENT_TO_SERVER = 1
    SERVER_TO_CLIENT = 2


class UDPEnvelopeMode(enum.IntEnum):
    ENCRYPTED_V2 = 2             # (1 was signed but readable; nobody uses it any more)


_LANES = {int(lane): lane for lane in RelayLane}
_DIRECTIONS = {int(direction): direction for direction in RelayDirection}

# ---------------------------------------------------------------------------
# The launch

ID_BYTES = 16
KEY_BYTES = 32
RANDOM_BYTES = 16
_NO_ID, _NO_RANDOM = bytes(ID_BYTES), bytes(RANDOM_BYTES)


@dataclass(frozen=True, slots=True)
class LaunchCredential:
    """One start of the game by a signed-in player. The key never shows when this is printed."""

    launch_id: bytes
    relay_key: bytes = field(repr=False)
    expires_at: int                          # Unix seconds; from this second on it is no longer good
    schema_version: int = 1

    def __post_init__(self) -> None:
        for name, size in (("launch_id", ID_BYTES), ("relay_key", KEY_BYTES)):
            value = getattr(self, name)
            if not isinstance(value, bytes) or len(value) != size or not any(value):
                raise LaunchCredentialError(f"{name} must be {size} bytes, not all zero")
        if not _whole(self.expires_at) or self.expires_at < 1:
            raise LaunchCredentialError("expires_at must be a whole number of seconds from 1 on")
        if not _whole(self.schema_version) or self.schema_version != 1:
            raise LaunchCredentialError("only schema version 1 is known")


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _clock(now) -> float:
    if now is None:
        return time.time()
    if isinstance(now, bool) or not isinstance(now, (int, float)):
        raise TypeError("the time is a number of seconds")
    if not math.isfinite(now) or now < 0:
        raise ValueError(f"not a time: {now}")
    return now


def _still_good(credential: LaunchCredential, now) -> None:
    if now >= credential.expires_at:
        raise LaunchCredentialError("this launch has expired")


# The launch as JSON: in the sign-in's answer, and in the file the launcher keeps for its relays.

_ID_TEXT, _KEY_TEXT = re.compile("[0-9a-f]{32}"), re.compile("[0-9a-f]{64}")
_FIELDS = ("schema_version", "launch_id", "relay_key", "expires_at")
MAX_CREDENTIAL_FILE = 4096
_LINK = 0x400                                # Windows: a link or junction (FILE_ATTRIBUTE_REPARSE_POINT)


def credential_to_dict(credential: LaunchCredential) -> dict:
    """The launch with its key: only for the encrypted answer and for the player's own file."""
    return {"schema_version": credential.schema_version, "launch_id": credential.launch_id.hex(),
            "relay_key": credential.relay_key.hex(), "expires_at": credential.expires_at}


def credential_from_dict(data) -> LaunchCredential:
    """credential_to_dict's way back; LaunchCredentialError if a field is missing or wrong."""
    if not isinstance(data, dict) or any(name not in data for name in _FIELDS):
        raise LaunchCredentialError("a launch has the fields " + ", ".join(_FIELDS))
    for name, form in (("launch_id", _ID_TEXT), ("relay_key", _KEY_TEXT)):
        if not isinstance(data[name], str) or not form.fullmatch(data[name]):
            raise LaunchCredentialError(f"{name} isn't in the form it should have")
    return LaunchCredential(launch_id=bytes.fromhex(data["launch_id"]), relay_key=bytes.fromhex(data["relay_key"]),
                            expires_at=data["expires_at"], schema_version=data["schema_version"])


def single_fields(pairs: list) -> dict:
    """For json.loads(object_pairs_hook=...): a field that comes twice is an error, not the last one's value."""
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("a field comes twice")
    return found


def is_plain_file(path) -> bool:
    """An ordinary file: no folder, no link."""
    found = os.lstat(path)
    return stat.S_ISREG(found.st_mode) and not getattr(found, "st_file_attributes", 0) & _LINK


def load_launch_credential(path, *, now=None, require_unexpired: bool = True) -> LaunchCredential:
    """The launch from the launcher's file. The error never says what stood in it."""
    doc = None
    try:
        if is_plain_file(path):
            with open(path, "rb") as fh:
                raw = fh.read(MAX_CREDENTIAL_FILE + 1)
            if len(raw) <= MAX_CREDENTIAL_FILE:
                doc = json.loads(raw.decode("utf-8"), object_pairs_hook=single_fields)
    except OSError as exc:
        raise LaunchCredentialError(f"the sign-in file can't be read ({type(exc).__name__})") from None
    except (ValueError, RecursionError):
        doc = None
    if not isinstance(doc, dict) or set(doc) != set(_FIELDS):
        raise LaunchCredentialError("the sign-in file isn't one")
    credential = credential_from_dict(doc)
    if require_unexpired:
        _still_good(credential, _clock(now))
    return credential


# ---------------------------------------------------------------------------
# TCP: the first 78 bytes

_PREFACE = struct.Struct(">4sBB16sQ16s")
_PREFACE_MARK = b"SLTP"
_PREFACE_VERSION = 1
_SIGNED = _PREFACE.size                      # the HMAC covers these
TCP_PREFACE_SIZE = _SIGNED + hashlib.sha256().digest_size
MAX_CLOCK_SKEW = 3600


class TCPPreface(NamedTuple):
    """What the first bytes of a connection say."""

    lane: RelayLane
    launch_id: bytes
    timestamp: int
    nonce: bytes


def _proof(key: bytes, data: bytes) -> bytes:
    return hmac.digest(key, data, "sha256")


def encode_tcp_preface(credential: LaunchCredential, lane: RelayLane, *, timestamp: int | None = None,
                       nonce: bytes | None = None) -> bytes:
    """The bytes a relay sends first on a new connection."""
    lane = RelayLane(lane)
    if timestamp is None:
        timestamp = int(time.time())
    elif not _whole(timestamp) or not 1 <= timestamp < 1 << 64:
        raise ValueError("the time is a whole number of seconds from 1 on")
    _still_good(credential, timestamp)
    if nonce is None:
        nonce = os.urandom(RANDOM_BYTES)
    nonce = bytes(memoryview(nonce))
    if len(nonce) != RANDOM_BYTES or nonce == _NO_RANDOM:
        raise ValueError(f"the random part is {RANDOM_BYTES} bytes, not all zero")
    signed = _PREFACE.pack(_PREFACE_MARK, _PREFACE_VERSION, lane, credential.launch_id, timestamp, nonce)
    return signed + _proof(credential.relay_key, signed)


def parse_tcp_preface(data) -> TCPPreface:
    """Read without checking the proof: the server has to know the launch before it can look up its key."""
    if len(data) != TCP_PREFACE_SIZE:
        raise LaunchAuthenticationError(f"a connection starts with {TCP_PREFACE_SIZE} bytes, not {len(data)}")
    mark, version, lane, launch_id, timestamp, nonce = _PREFACE.unpack_from(data)
    if mark != _PREFACE_MARK or version != _PREFACE_VERSION:
        raise LaunchAuthenticationError("this connection doesn't start as a relay's")
    if lane not in _LANES:
        raise LaunchAuthenticationError(f"unknown lane {lane}")
    if launch_id == _NO_ID or not timestamp or nonce == _NO_RANDOM:
        raise LaunchAuthenticationError("a part of the connection's first bytes is empty")
    return TCPPreface(_LANES[lane], launch_id, timestamp, nonce)


def verify_tcp_preface(data, credential: LaunchCredential, *, expected_lane: RelayLane | None = None, now=None,
                       max_clock_skew: int = 30) -> TCPPreface:
    """Read and check. Whether the random part was used before is for the caller to know."""
    if not _whole(max_clock_skew) or not 0 <= max_clock_skew <= MAX_CLOCK_SKEW:
        raise ValueError(f"max_clock_skew is 0 to {MAX_CLOCK_SKEW} whole seconds")
    now = _clock(now)
    preface = parse_tcp_preface(data)
    _still_good(credential, now)
    if preface.launch_id != credential.launch_id:
        raise LaunchAuthenticationError("the connection is another launch's")
    if not hmac.compare_digest(_proof(credential.relay_key, bytes(data[:_SIGNED])), bytes(data[_SIGNED:])):
        raise LaunchAuthenticationError("the connection's proof is wrong")
    if expected_lane is not None and preface.lane != expected_lane:
        raise LaunchAuthenticationError(f"the connection is for {preface.lane.wire_name}, not for this port")
    if preface.timestamp >= credential.expires_at:
        raise LaunchAuthenticationError("the connection's proof is from after the launch's end")
    if abs(math.floor(now) - preface.timestamp) > max_clock_skew:       # (its time is in whole seconds)
        raise LaunchAuthenticationError("the connection's proof is too old or from the future")
    return preface


# ---------------------------------------------------------------------------
# UDP: each packet once

class SequenceReplayWindow:
    """Remembers which packet numbers of one stream came already: the highest, and which of the 63 below it."""

    __slots__ = ("_top", "_marks")
    WIDTH = 64
    _ALL = (1 << WIDTH) - 1

    def __init__(self) -> None:
        self._top = 0
        self._marks = 0                       # bit n: the number n below the highest was here

    def accept(self, number: int) -> bool:
        """True the first time a number comes, False if it was here or is too far behind to tell."""
        if number < 1:
            raise ValueError(f"packet numbers start at 1, not {number}")
        ahead = number - self._top
        if ahead > 0:
            self._marks = (self._marks << ahead & self._ALL | 1) if ahead < self.WIDTH else 1
            self._top = number
            return True
        bit = 1 << -ahead if -ahead < self.WIDTH else 0
        if not bit or self._marks & bit:
            return False
        self._marks |= bit
        return True


# ---------------------------------------------------------------------------
# UDP: the packets

_ENVELOPE = struct.Struct(">4sBB16s16sQ")
_ENVELOPE_MARK = b"SLUD"
_HEAD = _ENVELOPE.size
_TAG = 16
_COUNTER = struct.Struct(">Q")
_KEY_LABEL = b"sightline-retail/udp-envelope/v2/"      # part of the encryption: other words, other keys
MAX_UDP_BYTES = 65535
MAX_UDP_PAYLOAD = MAX_UDP_BYTES - _HEAD - _TAG


class UDPDatagram(NamedTuple):
    """One packet. From parse_udp_datagram the payload is still encrypted, from verify_udp_datagram it is the game's."""

    mode: UDPEnvelopeMode
    direction: RelayDirection
    launch_id: bytes
    sequence: int
    nonce_epoch: bytes
    payload: bytes


class UDPAEADContext:
    """The keys of one launch in one direction, ready to use. Making them takes much longer than using them."""

    __slots__ = ("launch_id", "direction", "_relay_key", "_cipher", "_nonce_key")

    def __init__(self, credential: LaunchCredential, direction: RelayDirection) -> None:
        self.launch_id, self.direction = credential.launch_id, RelayDirection(direction)
        self._relay_key = credential.relay_key
        keys = HKDF(algorithm=SHA256(), length=64, salt=credential.launch_id,
                    info=_KEY_LABEL + bytes([self.direction])).derive(credential.relay_key)
        self._cipher, self._nonce_key = ChaCha20Poly1305(keys[:32]), keys[32:]

    def __repr__(self) -> str:
        return f"<UDPAEADContext {self.launch_id.hex()} {self.direction.name}>"

    def belongs_to(self, credential: LaunchCredential) -> bool:
        return self.launch_id == credential.launch_id and self._relay_key == credential.relay_key

    def _nonce(self, epoch: bytes, sequence: int) -> bytes:
        return _proof(self._nonce_key, epoch + _COUNTER.pack(sequence))[:12]

    def encrypt(self, epoch: bytes, sequence: int, payload: bytes, head: bytes) -> bytes:
        return self._cipher.encrypt(self._nonce(epoch, sequence), payload, head)

    def decrypt(self, epoch: bytes, sequence: int, payload: bytes, head: bytes) -> bytes:
        """InvalidTag: something was changed."""
        return self._cipher.decrypt(self._nonce(epoch, sequence), payload, head)


def build_udp_aead_context(credential: LaunchCredential, direction: RelayDirection) -> UDPAEADContext:
    """Make a launch's keys for one direction once, for the two functions below."""
    _still_good(credential, time.time())
    return UDPAEADContext(credential, direction)


def _context(given: UDPAEADContext | None, credential: LaunchCredential, direction: RelayDirection) -> UDPAEADContext:
    if given is None:
        return UDPAEADContext(credential, direction)
    if not given.belongs_to(credential) or given.direction != direction:
        raise ValueError("these keys are another launch's or the other direction's")
    return given


def encode_udp_datagram(credential: LaunchCredential, sequence: int, direction: RelayDirection, payload, *,
                        mode: UDPEnvelopeMode = UDPEnvelopeMode.ENCRYPTED_V2, nonce_epoch: bytes | None = None,
                        aead_context: UDPAEADContext | None = None, now=None) -> bytes:
    """A game packet, encrypted. Never use a number twice with the same nonce_epoch and direction."""
    _still_good(credential, _clock(now))
    if mode != UDPEnvelopeMode.ENCRYPTED_V2:
        raise ValueError("only encrypted packets are sent")
    if not 1 <= sequence < 1 << 64:
        raise ValueError(f"a packet's number is from 1 on, not {sequence}")
    if nonce_epoch is None or len(nonce_epoch) != RANDOM_BYTES:
        raise ValueError(f"nonce_epoch is {RANDOM_BYTES} random bytes")
    if len(payload) > MAX_UDP_PAYLOAD:
        raise ValueError(f"a game packet has at most {MAX_UDP_PAYLOAD} bytes, not {len(payload)}")
    context, epoch = _context(aead_context, credential, direction), bytes(nonce_epoch)
    head = _ENVELOPE.pack(_ENVELOPE_MARK, mode, context.direction, credential.launch_id, epoch, sequence)
    return head + context.encrypt(epoch, sequence, bytes(payload), head)


def parse_udp_datagram(data, *, expected_mode: UDPEnvelopeMode = UDPEnvelopeMode.ENCRYPTED_V2) -> UDPDatagram:
    """Read without checking: the server has to know the launch before it can look up its key."""
    if not _HEAD + _TAG <= len(data) <= MAX_UDP_BYTES:
        raise LaunchAuthenticationError(f"not a relay's packet: {len(data)} bytes")
    mark, mode, direction, launch_id, epoch, sequence = _ENVELOPE.unpack_from(data)
    if mark != _ENVELOPE_MARK:
        raise LaunchAuthenticationError("not a relay's packet")
    if mode != expected_mode or mode != UDPEnvelopeMode.ENCRYPTED_V2:
        raise LaunchAuthenticationError(f"a packet of mode {mode}")
    if direction not in _DIRECTIONS:
        raise LaunchAuthenticationError(f"a packet of direction {direction}")
    if launch_id == _NO_ID or not sequence:
        raise LaunchAuthenticationError("a packet without a launch or number")
    return UDPDatagram(UDPEnvelopeMode.ENCRYPTED_V2, _DIRECTIONS[direction], launch_id, sequence, epoch,
                       bytes(data[_HEAD:]))


def verify_udp_datagram(data, credential: LaunchCredential, *,
                        expected_mode: UDPEnvelopeMode = UDPEnvelopeMode.ENCRYPTED_V2,
                        expected_direction: RelayDirection | None = None, aead_context: UDPAEADContext | None = None,
                        now=None) -> UDPDatagram:
    """Read, check and decrypt. Whether the number was here before is for the caller to know (SequenceReplayWindow)."""
    now = _clock(now)
    packet = parse_udp_datagram(data, expected_mode=expected_mode)
    _still_good(credential, now)
    if packet.launch_id != credential.launch_id:
        raise LaunchAuthenticationError("the packet is another launch's")
    if expected_direction is None:           # with keys at hand, only what they are for can be right
        expected_direction = packet.direction if aead_context is None else aead_context.direction
    if packet.direction != expected_direction:
        raise LaunchAuthenticationError("the packet goes the other way")
    context = _context(aead_context, credential, packet.direction)
    try:
        plain = context.decrypt(packet.nonce_epoch, packet.sequence, packet.payload, bytes(data[:_HEAD]))
    except InvalidTag:
        raise LaunchAuthenticationError("the packet was changed on the way") from None
    return packet._replace(payload=plain)
