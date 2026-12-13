#!/usr/bin/env python3
"""Deploy worker/dist/worker.js to Cloudflare Workers through the REST API.

    CF_WORKERS_TOKEN=... python3 scripts/deploy_worker.py

The token needs "Workers Scripts: Edit" on the account. The worker is uploaded as
one ES module plus a metadata part, then its workers.dev subdomain is enabled.
"""
import json
import os
import pathlib
import sys
import urllib.error
import urllib.request
import uuid

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "worker" / "dist" / "worker.js"
API = "https://api.cloudflare.com/client/v4"
NAME = os.environ.get("WORKER_NAME", "subnet-sentinel")
TOKEN = os.environ.get("CF_WORKERS_TOKEN", "")
ACCOUNT = os.environ.get("CF_ACCOUNT_ID", "2b3a099c7743c0f90f4c2a947a6e6d9b")


def call(method, path, data=None, content_type="application/json", raw=False):
    headers = {"Authorization": f"Bearer {TOKEN}"}
    body = None
    if data is not None:
        body = data if raw else json.dumps(data).encode()
        headers["Content-Type"] = content_type
    req = urllib.request.Request(API + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            txt = r.read().decode()
    except urllib.error.HTTPError as e:
        txt = e.read().decode()
        print(f"HTTP {e.code} on {method} {path}\n{txt[:2000]}")
        sys.exit(1)
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        return {"raw": txt}


def main() -> None:
    if not TOKEN:
        sys.exit("CF_WORKERS_TOKEN is empty")
    if not SCRIPT.exists():
        sys.exit(f"{SCRIPT} missing - run scripts/build_worker.py first")

    script = SCRIPT.read_bytes()
    print(f"uploading {SCRIPT.name} ({len(script) / 1024:.1f} KB) as {NAME}")

    metadata = {
        "main_module": "worker.js",
        "compatibility_date": "2026-12-01",
        "observability": {"enabled": True},
    }
    boundary = "----sentinel" + uuid.uuid4().hex
    parts = []

    def add(name, value, filename=None, ctype="application/json"):
        head = f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"'
        if filename:
            head += f'; filename="{filename}"'
        head += f"\r\nContent-Type: {ctype}\r\n\r\n"
        parts.append(head.encode() + (value if isinstance(value, bytes) else value.encode()) + b"\r\n")

    add("metadata", json.dumps(metadata))
    add("worker.js", script, filename="worker.js", ctype="application/javascript+module")
    body = b"".join(parts) + f"--{boundary}--\r\n".encode()

    res = call(
        "PUT",
        f"/accounts/{ACCOUNT}/workers/scripts/{NAME}",
        body,
        content_type=f"multipart/form-data; boundary={boundary}",
        raw=True,
    )
    print("script:", res.get("success"), res.get("errors") or "")

    res = call("POST", f"/accounts/{ACCOUNT}/workers/scripts/{NAME}/subdomain", {"enabled": True})
    print("workers.dev subdomain:", res.get("success"), res.get("errors") or "")

    sub = call("GET", f"/accounts/{ACCOUNT}/workers/subdomain")
    subdomain = (sub.get("result") or {}).get("subdomain")
    url = f"https://{NAME}.{subdomain}.workers.dev" if subdomain else "(unknown subdomain)"
    print("live at:", url)


if __name__ == "__main__":
    main()
