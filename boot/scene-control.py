#!/usr/bin/env python3
"""Choose the next segment of the already-running Queen Elizabeth Way publish.

The writer retargets /home/ubuntu/uc2/current.mp4 with a symlink. It does not
copy the mp4, restart ffmpeg, or talk to DeepStream.
"""

from __future__ import annotations

import argparse
import hmac
import json
import math
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

SCENES = ("clear", "blocked", "staging")
SEGMENT_SECONDS = 10
DEFAULT_DIR = Path("/home/ubuntu/uc2")


class SceneRejected(ValueError):
    """The name is not one of the three scenes, or that clip is missing."""


class SceneControl:
    """Latch the open segment, and point current.mp4 at the next one."""

    def __init__(self, directory: Path | str, clock: Callable[[], float]) -> None:
        self.directory = Path(directory)
        self.clock = clock
        self.playing: str | None = None
        self.pending: str | None = None
        self._index: int | None = None
        self._lock = threading.Lock()

    def status(self) -> dict[str, object]:
        with self._lock:
            self._latch()
            return self._status()

    def request(self, scene: str) -> dict[str, object]:
        with self._lock:
            self._latch()
            if scene not in SCENES:
                raise SceneRejected(scene)
            source = self.directory / f"{scene}.mp4"
            if not source.is_file():
                raise SceneRejected(scene)
            self._retarget(scene)
            self.pending = scene
            return self._status()

    def _elapsed(self) -> float:
        value = float(self.clock())
        if value < 0:
            return 0.0
        return value

    def _segment_index(self) -> int:
        return math.floor(self._elapsed() / SEGMENT_SECONDS)

    def _seconds_remaining(self) -> int:
        offset = self._elapsed() % SEGMENT_SECONDS
        # Whole seconds left in this 10-second segment. Exactly 10 only at the boundary.
        remaining = math.floor(SEGMENT_SECONDS - offset + 1e-9)
        if remaining > SEGMENT_SECONDS:
            remaining = SEGMENT_SECONDS
        if remaining < 0:
            remaining = 0
        return int(remaining)

    def _link_scene(self) -> str | None:
        link = self.directory / "current.mp4"
        if not link.is_symlink():
            return None
        scene = Path(os.readlink(link)).name
        if scene.endswith(".mp4"):
            scene = scene[: -len(".mp4")]
        if scene in SCENES:
            return scene
        return None

    def _latch(self) -> None:
        index = self._segment_index()
        if self._index == index and self.playing is not None:
            if self.pending is None:
                self.pending = self.playing
            return
        target = self._link_scene()
        if target is not None:
            self.playing = target
            self.pending = target
        elif self.pending is None:
            self.pending = self.playing
        self._index = index

    def _status(self) -> dict[str, object]:
        pending = self.playing if self.pending is None else self.pending
        return {
            "playing": self.playing,
            "pending": pending,
            "seconds_remaining": self._seconds_remaining(),
        }

    def _retarget(self, scene: str) -> None:
        link = self.directory / "current.mp4"
        temporary = self.directory / f".current.mp4.{os.getpid()}.tmp"
        if temporary.is_symlink() or temporary.exists():
            temporary.unlink()
        os.symlink(f"{scene}.mp4", temporary)
        try:
            os.replace(temporary, link)
        except Exception:
            if temporary.is_symlink() or temporary.exists():
                temporary.unlink()
            raise


TOKEN_ENV = "SCENE_CONTROL_TOKEN"
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8092


def loop_seconds() -> float:
    """Seconds since qew-garden-city-loop became active."""
    try:
        completed = subprocess.run(
            [
                "systemctl",
                "show",
                "qew-garden-city-loop.service",
                "-p",
                "ActiveEnterTimestampMonotonic",
                "--value",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
        usec = int((completed.stdout or "").strip() or "0")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        usec = 0
    if usec > 0:
        return time.clock_gettime(time.CLOCK_MONOTONIC) - (usec / 1_000_000)
    origin = getattr(loop_seconds, "origin", None)
    if origin is None:
        origin = time.monotonic()
        setattr(loop_seconds, "origin", origin)
    return time.monotonic() - origin


class SceneHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        return

    def _json(self, code: int, payload: dict[str, object]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        expected = f"Bearer {self.server.token}"
        presented = self.headers.get("Authorization", "")
        if len(presented) != len(expected):
            return False
        return hmac.compare_digest(presented, expected)

    def do_GET(self) -> None:
        if self.path.split("?", 1)[0] != "/scene":
            self._json(404, {"error": "not found"})
            return
        if not self._authorized():
            self._json(401, {"error": "unauthorized"})
            return
        self._json(200, self.server.control.status())

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        if path != "/scene":
            self._json(404, {"error": "not found"})
            return
        if not self._authorized():
            self._json(401, {"error": "unauthorized"})
            return
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode() or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._json(400, {"error": "bad scene"})
            return
        scene = body.get("scene") if isinstance(body, dict) else None
        if not isinstance(scene, str):
            self._json(400, {"error": "bad scene"})
            return
        try:
            status = self.server.control.request(scene)
        except SceneRejected:
            self._json(400, {"error": "bad scene"})
            return
        self._json(200, status)


class SceneHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], control: SceneControl, token: str) -> None:
        super().__init__(address, SceneHandler)
        self.control = control
        self.token = token


def ensure_current(directory: Path) -> None:
    """Point current.mp4 at clear.mp4 only when the link is absent."""
    link = directory / "current.mp4"
    if link.is_symlink() or link.exists():
        return
    os.symlink("clear.mp4", link)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scene control for the Queen Elizabeth Way publish")
    parser.add_argument("--ensure", action="store_true")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--dir", default=str(DEFAULT_DIR))
    args = parser.parse_args(argv)
    if args.ensure:
        ensure_current(Path(args.dir))
        return 0
    token = os.environ.get(TOKEN_ENV)
    if token is None or token.strip() == "":
        print("SCENE_CONTROL_TOKEN is not set", file=sys.stderr)
        return 1
    control = SceneControl(Path(args.dir), loop_seconds)
    server = SceneHTTPServer((args.host, args.port), control, token)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
