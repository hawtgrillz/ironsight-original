# SPDX-License-Identifier: AGPL-3.0-only
"""Where on this PC the game finds each region's match server.

A lobby server tells the game "127.0.0.1, port ..." for a match, and means the relay of that region. It has the same
table, so these numbers can't change on one side only.
"""
from __future__ import annotations

from types import MappingProxyType
from typing import NamedTuple

LOOPBACK = "127.0.0.1"
PRIMARY_PORT = 443                           # the lobby server: signing in, lobby
CHANNEL_PORT = 30444                         # the lobby server: channel


class LocalEndpoint(NamedTuple):
    host: str
    tcp_port: int
    udp_port: int


REGIONAL_NATIVE_GAMEPLAY_ENDPOINTS = MappingProxyType({
    key: LocalEndpoint(LOOPBACK, tcp, udp) for key, tcp, udp in (
        ("nae", 30447, 30449),
        ("deu", 30448, 30450),
        ("bug", 30451, 30452),
        ("beu", 30453, 30454),
        ("sea", 30455, 30456),
        ("pna", 30457, 30458),
        ("peu", 30459, 30460),
    )})
