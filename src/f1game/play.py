"""Start the game: `uv run python -m f1game.play`.

Builds the screen if it is missing or out of date, starts the server and opens a browser.
"""

import argparse
import shutil
import subprocess
import threading
import webbrowser
from pathlib import Path

import uvicorn

from f1game.api.app import DATABASE, create_app
from f1game.models.config import ROOT

WEB = ROOT / "web"


def out_of_date() -> bool:
    built = WEB / "dist" / "index.html"
    if not built.exists():
        return True
    sources = [WEB / "index.html", WEB / "package-lock.json", *(WEB / "src").rglob("*")]
    return any(p.stat().st_mtime > built.stat().st_mtime for p in sources)


def build() -> None:
    npm = shutil.which("npm")
    if npm is None:
        raise SystemExit(
            "Node.js is needed to build the screen. Install it from https://nodejs.org"
        )
    print("Building the screen. This takes a minute the first time.")
    installed, locked = WEB / "node_modules" / ".package-lock.json", WEB / "package-lock.json"
    if not installed.exists() or installed.stat().st_mtime < locked.stat().st_mtime:
        subprocess.run([npm, "ci"], cwd=WEB, check=True)
    subprocess.run([npm, "run", "build"], cwd=WEB, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Play the game in your browser.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser")
    parser.add_argument("--saves", type=Path, default=DATABASE, help="where races are saved")
    args = parser.parse_args()
    if out_of_date():
        build()
    address = f"http://127.0.0.1:{args.port}"
    print(f"Playing at {address}. Press Ctrl+C here to stop.")
    if not args.no_browser:
        threading.Timer(1.0, webbrowser.open, [address]).start()
    uvicorn.run(create_app(args.saves), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
