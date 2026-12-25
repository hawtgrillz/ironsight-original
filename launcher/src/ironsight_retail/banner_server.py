# SPDX-License-Identifier: AGPL-3.0-only
"""Serve the lobby banners to the game, on this PC only.

At start-up ironsight.exe downloads its lobby and shop banners (BannerDownload,
0x14014C710) from a fixed address of Wiple's, dead since the shutdown:
GET http://ironsight-staging.koreacentral.cloudapp.azure.com:65081/banner.aspx?id=lobby
(and ?id=shop). The launcher's change of the program puts 127.0.0.1 in its place, and this answers there, on 127.0.0.1 and ::1, from
client/banners in the launcher package. The game
reads JSON {"promotion": {"item": [{"m_img": <image URL>, "url": <link>}]}},
downloads every image to <game>/banner/banner_m<i>.jpg (banner_s<i> for the
shop), saves the links and the count in ini/ironsight_local.ini [BannerLink],
and the lobby rotates them; clicking one opens its link. With no items the game
shows its own default banner, as it does now.

Only the files the manifest names are served, only on 127.0.0.1. The banners
are cosmetic: anything wrong here leaves the default banner and never touches
the relays.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import socket
import threading
from urllib.parse import parse_qs, urlsplit

BANNER_HOST = "127.0.0.1"
BANNER_PORT = 65081                     # the port in the game's banner address
MANIFEST = "banners.json"
MAX_IMAGE_BYTES = 1 << 20
MAX_ITEMS = 10                          # the shop shows up to 10, the lobby fewer
_IMAGE_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}\.jpg")
_LINK = re.compile(r"https://[A-Za-z0-9.-]+(?:/[A-Za-z0-9._~/%-]*)?")


def load_banners(root: Path) -> tuple[dict, dict]:
    """The validated manifest: ({"lobby": [...], "shop": [...]}, {name: bytes})."""
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    if type(manifest) is not dict or manifest.get("schema_version") != 1:
        raise ValueError("unknown banner manifest")
    lists, images = {}, {}
    for kind in ("lobby", "shop"):
        entries = manifest.get(kind, [])
        if type(entries) is not list or len(entries) > MAX_ITEMS:
            raise ValueError(f"bad {kind} banner list")
        items = []
        for entry in entries:
            if type(entry) is not dict or set(entry) != {"image", "link"}:
                raise ValueError("bad banner entry")
            name, link = entry["image"], entry["link"]
            if type(name) is not str or not _IMAGE_NAME.fullmatch(name):
                raise ValueError("bad banner image name")
            if type(link) is not str or len(link) > 200 or not _LINK.fullmatch(link):
                raise ValueError("bad banner link")
            if name not in images:
                data = (root / name).read_bytes()
                if not 0 < len(data) <= MAX_IMAGE_BYTES or data[:3] != b"\xff\xd8\xff":
                    raise ValueError("banner images must be JPEG files under 1 MB")
                images[name] = data
            items.append((name, link))
        lists[kind] = items
    return lists, images


def promotion(items, host=BANNER_HOST, port=BANNER_PORT) -> bytes:
    """The game's banner list for one kind (lobby or shop)."""
    return json.dumps({"promotion": {"item": [
        {"m_img": f"http://{host}:{port}/banner/{name}", "url": link} for name, link in items
    ]}}, separators=(",", ":")).encode("ascii")


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "IronsightBanners"
    sys_version = ""

    def do_GET(self):  # noqa: N802 (http.server naming)
        url = urlsplit(self.path)
        lists, images = self.server.banners
        body, kind = None, "application/json"
        if url.path.lower() == "/banner.aspx":
            which = parse_qs(url.query).get("id", [""])[0].lower()
            if which in lists:
                body = promotion(lists[which], port=self.server.server_address[1])
        elif url.path.startswith("/banner/"):
            body, kind = images.get(url.path[len("/banner/"):]), "image/jpeg"
        if body is None:
            body, kind = b"not found", "text/plain"
            self.send_response(404)
        else:
            self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def log_message(self, *args):       # quiet: the relay's console is hidden
        pass


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


class _Server6(_Server):
    address_family = socket.AF_INET6

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):       # Windows: nobody else on this port
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class BannerServer:
    def __init__(self, root: Path, host=BANNER_HOST, port=BANNER_PORT):
        banners = load_banners(Path(root))
        self._servers = [_Server((host, port), _Handler)]
        port = self._servers[0].server_address[1]
        if host == BANNER_HOST:
            # "localhost" can resolve to ::1 first; answer there too (best effort)
            try:
                self._servers.append(_Server6(("::1", port), _Handler))
            except OSError:
                pass
        for server in self._servers:
            server.banners = banners
        self._threads = [threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.25},
                                          name="lobby-banners", daemon=True) for server in self._servers]

    @property
    def port(self):
        return self._servers[0].server_address[1]

    def start(self):
        for thread in self._threads:
            thread.start()
        return self

    def close(self):
        for server in self._servers:
            server.shutdown()
            server.server_close()


def start_banner_server(root, host=BANNER_HOST, port=BANNER_PORT):
    """Serve the banners in `root`; None if there are none or the port is taken."""
    try:
        return BannerServer(root, host, port).start()
    except (OSError, ValueError, TypeError, UnicodeError):
        return None
