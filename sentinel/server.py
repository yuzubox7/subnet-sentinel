"""A tiny static server for local development of the dashboard."""

from __future__ import annotations

import functools
import http.server
import socketserver
from pathlib import Path

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".mp4": "video/mp4",
    ".ico": "image/x-icon",
}


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, site: Path, data: Path, **kwargs):
        self.site = site
        self.data = data
        super().__init__(*args, directory=str(site), **kwargs)

    def translate_path(self, path: str) -> str:
        clean = path.split("?", 1)[0].split("#", 1)[0]
        if clean.startswith("/data/"):
            return str(self.data / clean[len("/data/") :])
        return super().translate_path(path)

    def guess_type(self, path):
        suffix = Path(path).suffix.lower()
        return CONTENT_TYPES.get(suffix, super().guess_type(path))

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):  # quieter
        return


def serve(site: Path, data: Path, port: int = 8787) -> None:
    handler = functools.partial(Handler, site=Path(site), data=Path(data))
    with socketserver.ThreadingTCPServer(("127.0.0.1", port), handler) as httpd:
        print(f"serving {site} + {data} on http://127.0.0.1:{port}")
        httpd.serve_forever()
