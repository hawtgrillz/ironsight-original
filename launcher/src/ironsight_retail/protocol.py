# SPDX-License-Identifier: AGPL-3.0-only
"""The game's messages on its TCP connections (the same both ways).

    1 byte   flags, normally 0
    2 bytes  length of the body, little endian, 1 to 8192
    n bytes  the body; its first byte is the message's number

This runs for every message of every player, so it is kept short.
"""
from __future__ import annotations

import struct
from typing import NamedTuple

HEADER = struct.Struct("<BH")
MAX_BODY = 8192


class Frame(NamedTuple):
    """One message."""

    flags: int
    payload: bytes

    @property
    def opcode(self) -> int | None:
        """The message's number; None if there is no body."""
        return self.payload[0] if self.payload else None


def encode_frame(payload, *, flags: int = 0) -> bytes:
    """A message as it goes over the wire."""
    if isinstance(payload, int):
        raise TypeError("a message body is bytes, not a number")      # (bytes(5) would be five zeros)
    body = bytes(payload)
    if not 1 <= len(body) <= MAX_BODY:
        raise ValueError(f"a message body has 1 to {MAX_BODY} bytes, not {len(body)}")
    if not 0 <= flags <= 255:
        raise ValueError(f"the flags are one byte, not {flags}")
    return HEADER.pack(flags, len(body)) + body


class FrameDecoder:
    """Cuts one connection's stream into messages. The stream may arrive in any pieces."""

    __slots__ = ("_rest",)

    def __init__(self) -> None:
        self._rest = b""                 # the start of a message that isn't complete yet: never more than one message

    def feed(self, data) -> list[Frame]:
        """The messages that are complete now, in order. ValueError: this isn't the game's stream, give it up."""
        if type(data) is not bytes:
            data = bytes(memoryview(data))
        if self._rest:
            data = self._rest + data
        frames, at, end = [], 0, len(data)
        while end - at >= 3:
            flags, size = HEADER.unpack_from(data, at)
            if not 1 <= size <= MAX_BODY:
                raise ValueError(f"a message header says {size} bytes")
            body = at + 3
            if end - body < size:
                break
            at = body + size
            frames.append(Frame(flags, data[body:at]))
        self._rest = data[at:]
        return frames
