#!/usr/bin/env python3
"""Copy the static site into docs/ for GitHub Pages.

    python3 scripts/build_pages.py

GitHub Pages serves /docs on main. The page there reads its snapshot from the
`data` branch over raw.githubusercontent.com, so publishing a snapshot never
touches main. The demo video and screenshots that live in docs/ are left alone.
"""
import json
import pathlib
import shutil

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
DOCS = ROOT / "docs"
DATA_BASE = "https://raw.githubusercontent.com/yuzubox7/subnet-sentinel/data/"

COPIES = ["index.html", "app.js", "styles.css"]


def main() -> None:
    DOCS.mkdir(exist_ok=True)
    for name in COPIES:
        shutil.copy2(SITE / name, DOCS / name)
        print(f"  docs/{name}")
    (DOCS / "config.json").write_text(json.dumps({"data": DATA_BASE}) + "\n")
    print("  docs/config.json ->", DATA_BASE)
    (DOCS / ".nojekyll").write_text("")
    print("done - commit docs/ to publish")


if __name__ == "__main__":
    main()
