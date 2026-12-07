#!/usr/bin/env python3
"""Playlist writer and scene-control HTTP checks. No ffmpeg and no GPU."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path


def _load():
    path = Path(__file__).with_name("scene-control.py")
    spec = importlib.util.spec_from_file_location("scene_control", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


scene_control = _load()


class Clock:
    def __init__(self, moment: float) -> None:
        self.moment = moment

    def __call__(self) -> float:
        return self.moment


def _fail(message: str) -> None:
    raise AssertionError(message)


def _clips(directory: Path) -> None:
    for name in ("clear", "blocked", "staging"):
        (directory / f"{name}.mp4").write_bytes(f"{name}-bytes".encode())
    os.symlink("clear.mp4", directory / "current.mp4")


def test_bad_name_and_missing_file_leave_the_link() -> None:
    with tempfile.TemporaryDirectory() as raw:
        directory = Path(raw)
        _clips(directory)
        clock = Clock(3.0)
        control = scene_control.SceneControl(directory, clock)
        before = control.status()
        try:
            control.request("nope")
        except scene_control.SceneRejected:
            pass
        else:
            _fail("bad name was accepted")
        if os.readlink(directory / "current.mp4") != "clear.mp4":
            _fail("bad name changed current.mp4")
        if control.status() != before:
            _fail("bad name changed playing or pending")

        (directory / "staging.mp4").unlink()
        before = control.status()
        try:
            control.request("staging")
        except scene_control.SceneRejected:
            pass
        else:
            _fail("missing file was accepted")
        if os.readlink(directory / "current.mp4") != "clear.mp4":
            _fail("missing file changed current.mp4")
        if control.status() != before:
            _fail("missing file changed playing or pending")


def test_request_latches_until_the_next_segment() -> None:
    with tempfile.TemporaryDirectory() as raw:
        directory = Path(raw)
        _clips(directory)
        clear = directory / "clear.mp4"
        clear_inode = clear.stat().st_ino
        clear_bytes = clear.read_bytes()
        clock = Clock(3.0)
        control = scene_control.SceneControl(directory, clock)

        status = control.request("staging")
        if status["playing"] != "clear" or status["pending"] != "staging":
            _fail(f"first request did not latch playing and set pending: {status}")
        if status["seconds_remaining"] != 7 or status["seconds_remaining"] > 10:
            _fail(f"seconds_remaining at 3s was {status['seconds_remaining']}")
        link = directory / "current.mp4"
        if not link.is_symlink() or os.readlink(link) != "staging.mp4":
            _fail("accepted name did not retarget current.mp4 with a symlink")
        if link.stat().st_ino != (directory / "staging.mp4").stat().st_ino:
            _fail("current.mp4 copied bytes instead of linking the clip")
        if clear.stat().st_ino != clear_inode or clear.read_bytes() != clear_bytes:
            _fail("retarget rewrote clear.mp4")

        clock.moment = 6.0
        status = control.request("blocked")
        if status["playing"] != "clear" or status["pending"] != "blocked":
            _fail(f"second request changed playing: {status}")
        if status["seconds_remaining"] != 4 or status["seconds_remaining"] > 10:
            _fail(f"seconds_remaining at 6s was {status['seconds_remaining']}")
        if os.readlink(link) != "blocked.mp4":
            _fail("second request did not retarget the symlink")
        if (directory / "blocked.mp4").read_bytes() != b"blocked-bytes":
            _fail("retarget rewrote blocked.mp4")

        clock.moment = 10.0
        status = control.status()
        if status["playing"] != "blocked" or status["pending"] != "blocked":
            _fail(f"next segment did not latch the pending scene: {status}")
        if status["seconds_remaining"] != 10 or status["seconds_remaining"] > 10:
            _fail(f"seconds_remaining at the boundary was {status['seconds_remaining']}")

        for moment in (0.0, 0.2, 4.0, 9.9, 10.0, 14.5, 20.0, 25.5):
            clock.moment = moment
            remaining = control.status()["seconds_remaining"]
            if not isinstance(remaining, int) or remaining < 0 or remaining > 10:
                _fail(f"seconds_remaining at {moment} was {remaining}")


def _call(url: str, method: str, token: str | None, body: dict | None = None) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body).encode()
    headers = {}
    if token is not None:
        headers["Authorization"] = token
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            return response.status, json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            payload = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            payload = {}
        return exc.code, payload


def _serve(directory: Path, clock: Clock, token: str):
    control = scene_control.SceneControl(directory, clock)
    server = scene_control.SceneHTTPServer(("127.0.0.1", 0), control, token)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, control


def test_http_requires_the_token_and_rejects_a_bad_scene() -> None:
    with tempfile.TemporaryDirectory() as raw:
        directory = Path(raw)
        _clips(directory)
        clock = Clock(6.0)
        server, _control = _serve(directory, clock, "secret")
        try:
            port = server.server_address[1]
            url = f"http://127.0.0.1:{port}/scene"
            before = os.readlink(directory / "current.mp4")

            missing, _payload = _call(url, "POST", None, {"scene": "staging"})
            if missing != 401:
                _fail(f"missing token returned {missing}")
            if os.readlink(directory / "current.mp4") != before:
                _fail("missing token changed current.mp4")

            wrong, _payload = _call(url, "POST", "Bearer other", {"scene": "staging"})
            if wrong != 401:
                _fail(f"wrong token returned {wrong}")
            if os.readlink(directory / "current.mp4") != before:
                _fail("wrong token changed current.mp4")

            unauthenticated, _payload = _call(url, "GET", None)
            if unauthenticated != 401:
                _fail(f"unauthenticated status returned {unauthenticated}")

            bad, _payload = _call(url, "POST", "Bearer secret", {"scene": "nope"})
            if bad != 400:
                _fail(f"bad scene returned {bad}")
            if os.readlink(directory / "current.mp4") != before:
                _fail("bad scene changed current.mp4")

            code, status = _call(url, "POST", "Bearer secret", {"scene": "blocked"})
            if code != 200:
                _fail(f"accepted scene returned {code}")
            if status.get("playing") != "clear" or status.get("pending") != "blocked":
                _fail(f"POST /scene status was {status}")
            if not isinstance(status.get("seconds_remaining"), int) or status["seconds_remaining"] > 10:
                _fail(f"POST seconds_remaining was {status.get('seconds_remaining')}")
            if os.readlink(directory / "current.mp4") != "blocked.mp4":
                _fail("accepted POST did not retarget the symlink")

            code, status = _call(url, "GET", "Bearer secret")
            if code != 200:
                _fail(f"GET /scene returned {code}")
            if set(status) != {"playing", "pending", "seconds_remaining"}:
                _fail(f"GET /scene fields were {sorted(status)}")
            if status["playing"] != "clear" or status["pending"] != "blocked":
                _fail(f"GET /scene did not report the latched scene: {status}")
        finally:
            server.shutdown()
            server.server_close()


def test_unset_token_exits_before_listening() -> None:
    env = os.environ.copy()
    env.pop("SCENE_CONTROL_TOKEN", None)
    script = Path(__file__).with_name("scene-control.py")
    completed = subprocess.run(
        [sys.executable, str(script), "--host", "127.0.0.1", "--port", "1"],
        env=env,
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    if completed.returncode == 0:
        _fail("unset token started the process")
    if "SCENE_CONTROL_TOKEN" not in completed.stderr:
        _fail(f"unset token did not refuse to start: {completed.stderr!r} {completed.stdout!r}")
    if "Permission denied" in completed.stderr or "Address already in use" in completed.stderr:
        _fail("unset token tried to listen")


def test_ensure_creates_a_missing_link_and_leaves_an_existing_one() -> None:
    script = Path(__file__).with_name("scene-control.py")
    env = os.environ.copy()
    env.pop("SCENE_CONTROL_TOKEN", None)

    def run_ensure(directory: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(script), "--ensure", "--dir", str(directory)],
            env=env,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )

    with tempfile.TemporaryDirectory() as raw:
        directory = Path(raw)
        (directory / "clear.mp4").write_bytes(b"clear-bytes")
        created = run_ensure(directory)
        if created.returncode != 0:
            _fail(f"--ensure failed without a token: {created.stderr}")
        link = directory / "current.mp4"
        if not link.is_symlink() or os.readlink(link) != "clear.mp4":
            _fail("--ensure did not create current.mp4 as a symlink to clear.mp4")
        if (directory / "clear.mp4").read_bytes() != b"clear-bytes":
            _fail("--ensure rewrote clear.mp4")

        again = run_ensure(directory)
        if again.returncode != 0 or os.readlink(link) != "clear.mp4":
            _fail("--ensure changed an existing clear symlink")

        link.unlink()
        os.symlink("blocked.mp4", link)
        left = run_ensure(directory)
        if left.returncode != 0 or os.readlink(link) != "blocked.mp4":
            _fail("--ensure replaced an existing symlink")


def main() -> None:
    test_bad_name_and_missing_file_leave_the_link()
    test_request_latches_until_the_next_segment()
    test_http_requires_the_token_and_rejects_a_bad_scene()
    test_unset_token_exits_before_listening()
    test_ensure_creates_a_missing_link_and_leaves_an_existing_one()
    print("ok")


if __name__ == "__main__":
    main()
