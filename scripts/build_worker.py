#!/usr/bin/env python3
"""Inline the static site into a single deployable Worker module.

    python3 scripts/build_worker.py

Writes worker/dist/worker.js. The snapshot JSON is *not* embedded: the worker
proxies the `data` branch and caches it at the edge, so a deploy stays small and
the data can refresh without redeploying.
"""
import hashlib
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
SRC = ROOT / "worker" / "src" / "worker.js"
OUT = ROOT / "worker" / "dist" / "worker.js"

TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


def main() -> None:
    assets = {}
    for path in sorted(SITE.rglob("*")):
        if path.is_dir() or path.name.startswith("."):
            continue
        rel = "/" + path.relative_to(SITE).as_posix()
        suffix = path.suffix.lower()
        if suffix not in TYPES:
            continue
        assets[rel] = {"type": TYPES[suffix], "body": path.read_text(encoding="utf-8")}
        print(f"  {rel:<24} {path.stat().st_size / 1024:8.1f} KB")

    source = SRC.read_text(encoding="utf-8")
    build = hashlib.sha1(
        "".join(a["body"] for a in assets.values()).encode() + source.encode()
    ).hexdigest()[:10]

    out = source.replace("__ASSETS__", json.dumps(assets)).replace("__BUILD__", build)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(out, encoding="utf-8")
    print(f"worker/dist/worker.js  {OUT.stat().st_size / 1024:.1f} KB  build {build}")


if __name__ == "__main__":
    main()
