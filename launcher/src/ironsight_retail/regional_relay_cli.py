# SPDX-License-Identifier: AGPL-3.0-only
"""The launcher's relay program: one process with everything the game connects to on this PC.

    python -m ironsight_retail.regional_relay_cli --catalog client/ironsight-endpoints.json
        --launch-credential-file FILE [--profile Public] [--information-region KEY] [--manifest-only]

It prints one line of JSON, the plan: which local port leads where. With --manifest-only that is all; otherwise the line
comes once every port is open. It ends on a signal, when a relay fails, and 30 seconds after the game is gone.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import logging
import logging.handlers
import os
import re
import signal
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .regional_endpoints import CHANNEL_PORT, LOOPBACK, PRIMARY_PORT, REGIONAL_NATIVE_GAMEPLAY_ENDPOINTS
from .regional_relay import RegionalRelayService, RelaysNotStarted
from .relay_identity import (LaunchCredential, LaunchCredentialError, RelayLane, is_plain_file, load_launch_credential,
                             single_fields)
from .state_dir import state_dir
from .tcp_forwarder import ForwarderConfig, where
from .udp_forwarder import UDPForwarderConfig

log = logging.getLogger("ironsight_retail.relays")

MAX_CATALOG = 64 * 1024
GAME = "ironsight.exe"
LOOK_EVERY, GAME_GONE = 5.0, 30.0            # s
NOTES, MAX_NOTES = "relay-notes.log", 512 * 1024

# ---------------------------------------------------------------------------
# The catalogue: client/ironsight-endpoints.json. IronsightEndpointProfiles.psm1 checks the same.

_PROFILE = {"enabled", "auth_host", "auth_port", "auth_certificate_sha256", "transport_security", "default_region",
            "information", "regions"}
_INFORMATION = {"host", "primary_tcp_port", "channel_tcp_port", "tcp_certificate_sha256", "tls_server_name"}
_REGION = _INFORMATION | {"enabled", "display_name", "gameplay_udp_port"}
_KEY, _HEX64 = re.compile("[a-z][a-z0-9_]{0,31}"), re.compile("[0-9a-fA-F]{64}")
_HOST_NAME = re.compile(r"(?=.{1,253}\Z)[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*")


@dataclass(frozen=True, slots=True)
class ServerAddress:
    """A lobby or match server: the two TCP ports share its certificates."""

    host: str
    primary_port: int
    channel_port: int
    certificates: tuple[str, ...]
    tls_name: str | None


@dataclass(frozen=True, slots=True)
class Region:
    key: str
    name: str
    server: ServerAddress
    udp_port: int


@dataclass(frozen=True, slots=True)
class RelayConfiguration:
    profile: str
    information_region: str | None           # the lobby is on this region's server; None: on the information server
    lobby: ServerAddress
    regions: tuple[Region, ...]
    credential: LaunchCredential


def _need(good, what: str) -> None:
    if not good:
        raise ValueError(f"the server list is wrong: {what}")


def _fields(data, names: set, what: str, optional: frozenset = frozenset()) -> dict:
    _need(isinstance(data, dict), f"{what} is no object")
    _need(names - optional <= set(data) <= names, f"{what} has other fields than it should")
    return data


def _host(host, what: str, loopback: bool) -> str:
    _need(isinstance(host, str) and host, f"{what} has no address")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        _need(_HOST_NAME.fullmatch(host) and not re.fullmatch(r"[0-9.]+", host), f"{what} has a wrong address")
        _need(loopback or host.lower() != "localhost", f"{what} is on this PC")
        return host
    _need(not address.is_unspecified and not address.is_multicast, f"{what} has a wrong address")
    _need(loopback or not address.is_loopback, f"{what} is on this PC")
    return host


def _port(port, what: str) -> int:
    _need(isinstance(port, int) and not isinstance(port, bool) and 1 <= port <= 65535, f"{what} has a wrong port")
    return port


def _server(data: dict, what: str, loopback: bool) -> ServerAddress:
    pins = data["tcp_certificate_sha256"]
    _need(isinstance(pins, list) and 1 <= len(pins) <= 8 and all(isinstance(p, str) and _HEX64.fullmatch(p) for p in pins),
          f"{what} has wrong certificates")
    pins = tuple(pin.lower() for pin in pins)
    _need(len(set(pins)) == len(pins), f"{what} names a certificate twice")
    name = data.get("tls_server_name")
    _need("tls_server_name" not in data or isinstance(name, str) and _HOST_NAME.fullmatch(name), f"{what} has a wrong TLS name")
    primary, channel = _port(data["primary_tcp_port"], what), _port(data["channel_tcp_port"], what)
    _need(primary != channel, f"{what} has one port twice")
    return ServerAddress(_host(data["host"], what, loopback), primary, channel, pins, name)


def _loopback_allowed(catalog: Path) -> bool:
    """client/product.json, beside the catalogue: may this launcher's server be on this PC?"""
    try:
        return json.loads(catalog.with_name("product.json").read_text(encoding="utf-8-sig"))["loopback_server"] is True
    except (OSError, ValueError, LookupError, TypeError):
        return False


def read_catalog(path, profile: str | None) -> tuple[str, ServerAddress, dict[str, Region]]:
    """The profile's name, its lobby server, and its regions that are switched on."""
    path = Path(path)
    _need(is_plain_file(path), "it is no ordinary file")
    with open(path, "rb") as fh:
        raw = fh.read(MAX_CATALOG + 1)
    _need(len(raw) <= MAX_CATALOG, "it is too long")
    try:
        doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=single_fields)
    except RecursionError:
        doc = None
    _fields(doc, {"schema_version", "default_profile", "profiles"}, "it")
    _need(doc["schema_version"] == 4 and doc["schema_version"] is not True, "it is of another version")
    _need(doc["default_profile"] == "Public", "it has another default")
    profiles = _fields(doc["profiles"], {"Public"}, "profiles")
    name = profile or doc["default_profile"]
    _need(name in profiles, "there is no such profile")
    data, loopback = _fields(profiles[name], _PROFILE, name), _loopback_allowed(path)
    _need(data["enabled"] is True, f"{name} is switched off")
    _need(data["transport_security"] == "tls-aead-v2", f"{name} has another encryption")
    _host(data["auth_host"], "the sign-in", loopback)
    auth_port = _port(data["auth_port"], "the sign-in")
    _need(isinstance(data["auth_certificate_sha256"], str) and _HEX64.fullmatch(data["auth_certificate_sha256"]), "the sign-in has a wrong certificate")
    lobby = _server(_fields(data["information"], _INFORMATION, "information"), "information", loopback)
    regions = data["regions"]
    _need(isinstance(regions, dict) and 1 <= len(regions) <= 8, "there must be 1 to 8 regions")
    on = {}
    for key, region in regions.items():
        what = f"a region ({len(on) + 1})"
        _need(_KEY.fullmatch(key) and key in REGIONAL_NATIVE_GAMEPLAY_ENDPOINTS, f"{what} is unknown")
        what = f"region {key}"
        _fields(region, _REGION, what, frozenset({"tls_server_name"}))
        _need(isinstance(region["enabled"], bool), f"{what} is neither on nor off")
        title = region["display_name"]
        _need(isinstance(title, str) and 1 <= len(title) <= 64 and title.isascii() and title.isprintable(), f"{what} has a wrong name")
        server, udp = _server(region, what, loopback), _port(region["gameplay_udp_port"], what)
        _need(len({auth_port, server.primary_port, server.channel_port, udp}) == 4, f"{what} has one port twice")
        if region["enabled"]:
            on[key] = Region(key, title, server, udp)
    _need(data["default_region"] in on if isinstance(data["default_region"], str) else False, "the default region isn't on")
    return name, lobby, on


def load_configuration(catalog_path, credential_path, *, profile: str | None = None,
                       information_region: str | None = None) -> RelayConfiguration:
    """Everything the relays need to know. ValueError or OSError if anything is wrong; the server list comes first."""
    name, lobby, regions = read_catalog(catalog_path, profile)
    if information_region is not None:
        _need(information_region in regions, "there is no such region")
        lobby = regions[information_region].server
    credential = load_launch_credential(credential_path)
    return RelayConfiguration(name, information_region, lobby, tuple(regions.values()), credential)


# ---------------------------------------------------------------------------
# The plan

def relay_settings(conf: RelayConfiguration) -> tuple[list[ForwarderConfig], list[UDPForwarderConfig]]:
    def tcp(port: int, server: ServerAddress, target_port: int, lane: RelayLane) -> ForwarderConfig:
        return ForwarderConfig(target_host=server.host, target_port=target_port, listen_host=LOOPBACK, listen_port=port,
                               launch_credential=conf.credential, relay_lane=lane, tls_certificate_sha256=server.certificates,
                               tls_server_name=server.tls_name, allow_public_target=True)

    tcps = [tcp(PRIMARY_PORT, conf.lobby, conf.lobby.primary_port, RelayLane.PRIMARY),
            tcp(CHANNEL_PORT, conf.lobby, conf.lobby.channel_port, RelayLane.CHANNEL)]
    udps = []
    for region in conf.regions:
        here = REGIONAL_NATIVE_GAMEPLAY_ENDPOINTS[region.key]
        tcps.append(tcp(here.tcp_port, region.server, region.server.primary_port, RelayLane.PRIMARY))
        udps.append(UDPForwarderConfig(target_host=region.server.host, target_port=region.udp_port, listen_host=here.host,
                                       listen_port=here.udp_port, launch_credential=conf.credential, allow_public_target=True,
                                       fresh_upstream_per_match=os.environ.get("IRONSIGHT_RELAY_SAME_FLOW") != "1"))
    return tcps, udps


def plan(conf: RelayConfiguration) -> dict:
    """What leads where, for the launcher. No secret is in it."""
    tcps, udps = relay_settings(conf)

    def tcp(config: ForwarderConfig) -> dict:
        return {"listen_host": config.listen_host, "listen_port": config.listen_port, "target_host": config.target_host,
                "target_port": config.target_port, "certificate_sha256": list(config.tls_certificate_sha256),
                "tls_server_name": config.tls_server_name}

    regions = {region.key: {"tcp": tcp(t), "udp": {"listen_host": u.listen_host, "listen_port": u.listen_port,
                                                   "target_host": u.target_host, "target_port": u.target_port,
                                                   "transport_security": "encrypted-v2"}}
               for region, t, u in zip(conf.regions, tcps[2:], udps)}
    return {"schema_version": 1, "profile": conf.profile, "information_region": conf.information_region,
            "primary": tcp(tcps[0]), "channel": tcp(tcps[1]), "regions": regions}


def _service(conf: RelayConfiguration) -> RegionalRelayService:
    tcps, udps = relay_settings(conf)
    more = {}
    return RegionalRelayService(tcps, udps, **more)


# ---------------------------------------------------------------------------
# Notes

def take_notes() -> logging.Handler | None:
    """relay-notes.log, new for each run. Without a folder there are none."""
    logging.raiseExceptions = False
    folder = state_dir()
    if not folder:
        return None
    path = os.path.join(folder, NOTES)
    try:
        for old in (path, path + ".1"):
            if os.path.exists(old):
                os.unlink(old)
        handler = logging.handlers.RotatingFileHandler(path, maxBytes=MAX_NOTES, backupCount=1, encoding="utf-8")
    except OSError:
        return None
    handler.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d %(levelname)s %(message)s", "%H:%M:%S"))
    notes = logging.getLogger("ironsight_retail")
    notes.addHandler(handler)
    notes.setLevel(logging.INFO)
    return handler


# ---------------------------------------------------------------------------
# Is the game still there?

def game_runs() -> bool | None:
    """None: can't be told."""
    if sys.platform != "win32":
        return None
    try:
        return GAME in _windows_programs()
    except OSError:
        return None


def _windows_programs() -> set[str]:
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):           # PROCESSENTRY32W
        _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD), ("heap", ctypes.c_size_t),
                    ("module", wintypes.DWORD), ("threads", wintypes.DWORD), ("parent", wintypes.DWORD),
                    ("priority", wintypes.LONG), ("flags", wintypes.DWORD), ("name", wintypes.WCHAR * 260)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    for call in (kernel.Process32FirstW, kernel.Process32NextW):
        call.argtypes = (wintypes.HANDLE, ctypes.POINTER(Entry))
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    listing = kernel.CreateToolhelp32Snapshot(0x2, 0)
    if listing in (None, wintypes.HANDLE(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry, names = Entry(size=ctypes.sizeof(Entry)), set()
        more = kernel.Process32FirstW(listing, ctypes.byref(entry))
        while more:
            names.add(entry.name.lower())
            more = kernel.Process32NextW(listing, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(listing)
    if not names:
        raise OSError("no list of programs")
    return names


class GameWatch:
    """Says when the relays aren't needed any more: 30 s after the game was last seen, and never before it was."""

    def __init__(self, look=game_runs) -> None:
        self._look, self._seen, self._next = look, None, 0.0

    def over(self, now: float) -> bool:
        if now < self._next:
            return False
        self._next = now + LOOK_EVERY
        runs = self._look()
        if runs:
            self._seen = now
        elif runs is None and self._seen is not None:
            self._seen = now                 # it can't be told: as if it were there
        return self._seen is not None and now - self._seen >= GAME_GONE


# ---------------------------------------------------------------------------
# The program

def _arguments(argv) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="regional_relay_cli", description="What the game connects to on this PC.")
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--launch-credential-file", required=True)
    parser.add_argument("--profile", default=None)
    parser.add_argument("--information-region", default=None)
    parser.add_argument("--manifest-only", action="store_true")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = _arguments(argv)
    try:
        conf = load_configuration(args.catalog, args.launch_credential_file, profile=args.profile,
                                  information_region=args.information_region)
        lines = plan(conf)
    except (ValueError, OSError) as exc:
        text = str(exc) if isinstance(exc, (LaunchCredentialError, ValueError)) else type(exc).__name__
        print("The relays can't start: " + " ".join(text.split()), file=sys.stderr, flush=True)
        return 2
    if args.manifest_only:
        print(json.dumps(lines), flush=True)
        return 0
    return _run(conf, lines, Path(args.catalog).resolve().parent)


def _run(conf: RelayConfiguration, lines: dict, client: Path) -> int:
    take_notes()
    end = threading.Event()
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: end.set())
    banners, service = _banner_server(client / "banners"), None
    try:
        service = _service(conf)
        service.start()
        log.info("ready: %d regions", len(conf.regions))
        print(json.dumps({**lines, "ready": True}), flush=True)
        watch = None if os.environ.get("IRONSIGHT_RELAY_KEEP") == "1" else GameWatch()
        while not end.wait(0.5):
            if service.failed():
                log.error("a relay has ended: all are closed")
                return 1
            if watch is not None and watch.over(time.monotonic()):
                log.info("the game is gone: closed")
                return 0
        log.info("told to end")
        return 0
    except Exception as exc:
        why = str(exc) if isinstance(exc, RelaysNotStarted) else where(exc)
        log.error("not started: %s", why)
        print("The relays can't start: " + why, file=sys.stderr, flush=True)
        return 1
    finally:
        if service is not None:
            service.close()
        if banners is not None:
            banners.close()


def _banner_server(folder: Path):
    """The lobby's pictures. The game runs without them, so a fault here stops nothing."""
    try:
        from .banner_server import start_banner_server
        return start_banner_server(folder)
    except Exception as exc:
        log.warning("no banners: %s", where(exc))
        return None


if __name__ == "__main__":
    sys.exit(main())
