#!/usr/bin/env python3
"""Publish the Adelaide St E & Church St still as a 2 fps RTSP stream.

The City file is one PNG every few minutes. This process holds the last good
frame and repeats it until the file changes, so the RTSP session stays up.
"""

import hashlib
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

STILL_URL = "https://opendata.toronto.ca/transportation/tmc/rescucameraimages/CameraImages/loc8012.jpg"
UNAVAILABLE_SHA256 = "219fb8f96bc14ccee80afc742835d31c45c2c158d4213cd3db810389afcedcbb"
WIDTH = 320
HEIGHT = 240
FPS = 2
FRAME_BYTES = WIDTH * HEIGHT * 3
RTSP_URL = "rtsp://127.0.0.1:8554/adelaide-st-e-church-st"
SENSOR_NAME = "adelaide-st-e-church-st"
SENSOR_URL = "rtsp://pine-mediamtx:8554/adelaide-st-e-church-st"
CITY_ID = "8012"
POLL_SECONDS = 15
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def choose_frame(body, previous):
    """Return the next RGB frame. An unusable body keeps previous."""
    digest = hashlib.sha256(body).hexdigest()
    if digest == UNAVAILABLE_SHA256 or not body.startswith(PNG_MAGIC):
        return previous
    rgb = png_to_rgb(body)
    if rgb is None:
        return previous
    return rgb


def png_to_rgb(body):
    """Decode one PNG to 320x240 RGB. Any other size is refused."""
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "image2pipe", "-i", "pipe:0",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
        input=body, capture_output=True, check=False,
    )
    if proc.returncode != 0 or len(proc.stdout) != FRAME_BYTES:
        return None
    return proc.stdout


class Still:
    def __init__(self):
        self.frame = None
        self.etag = None
        self._lock = threading.Lock()

    def current(self):
        with self._lock:
            return self.frame

    def poll_once(self):
        headers = {"Cache-Control": "no-cache"}
        if self.etag:
            headers["If-None-Match"] = self.etag
        request = urllib.request.Request(STILL_URL, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                body = response.read()
                etag = response.headers.get("ETag")
                modified = response.headers.get("Last-Modified")
        except urllib.error.HTTPError as error:
            if error.code == 304:
                return
            print(f"still fetch failed status={error.code}", flush=True)
            return
        except Exception as error:
            print(f"still fetch failed error={error}", flush=True)
            return
        digest = hashlib.sha256(body).hexdigest()
        retrieved = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        print(
            f"still etag={etag} last_modified={modified} sha256={digest} retrieved_at={retrieved}",
            flush=True,
        )
        with self._lock:
            nxt = choose_frame(body, self.frame)
            if nxt is None:
                print("still has no usable frame yet", flush=True)
            elif nxt is self.frame:
                print("still kept the previous frame", flush=True)
            else:
                self.frame = nxt
                self.etag = etag


def poll_loop(still, stop):
    while not stop.is_set():
        still.poll_once()
        stop.wait(POLL_SECONDS)


def publish(still, stop):
    while still.current() is None and not stop.is_set():
        stop.wait(1)
    frame = still.current()
    if frame is None:
        return 1
    proc = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "warning",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS),
         "-i", "pipe:0", "-an",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast", "-tune", "zerolatency",
         "-g", str(FPS * 2), "-keyint_min", str(FPS * 2), "-bf", "0",
         "-f", "rtsp", "-rtsp_transport", "tcp", RTSP_URL],
        stdin=subprocess.PIPE,
    )
    try:
        while not stop.is_set():
            frame = still.current() or frame
            try:
                proc.stdin.write(frame)
                proc.stdin.flush()
            except BrokenPipeError:
                return proc.wait()
            if proc.poll() is not None:
                return proc.returncode
            stop.wait(1 / FPS)
    finally:
        if proc.stdin:
            proc.stdin.close()
        if proc.poll() is None:
            proc.wait(timeout=10)
    return 0


def register_if_missing():
    import json
    try:
        with urllib.request.urlopen("http://127.0.0.1:30888/vst/api/v1/sensor/list", timeout=8) as response:
            sensors = json.load(response)
    except Exception as error:
        print(f"sensor list failed error={error}", flush=True)
        return
    for row in sensors:
        if row.get("name") == SENSOR_NAME:
            print(f"sensor exists name={SENSOR_NAME}", flush=True)
            return
    bodies = [
        {"sensorUrl": SENSOR_URL, "name": SENSOR_NAME, "hardwareId": CITY_ID,
         "location": "Adelaide St E & Church St", "manufacturer": "City of Toronto",
         "hardware": "RESCU still 320x240", "tags": "arterial"},
        {"sensorUrl": SENSOR_URL, "name": SENSOR_NAME, "hardwareId": CITY_ID,
         "manufacturer": "City of Toronto", "hardware": "RESCU still 320x240"},
        {"sensorUrl": SENSOR_URL, "name": SENSOR_NAME, "hardwareId": CITY_ID},
    ]
    for body in bodies:
        data = json.dumps(body).encode()
        request = urllib.request.Request(
            "http://127.0.0.1:30888/vst/api/v1/sensor/add",
            data=data, headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                print(response.read().decode()[:200], flush=True)
                return
        except urllib.error.HTTPError as error:
            detail = error.read().decode()[:200]
            print(f"sensor add failed status={error.code} body={detail}", flush=True)
            if error.code not in (400, 422):
                return


def run_self_test():
    previous = b"\x01" * FRAME_BYTES
    unavailable = urllib.request.urlopen(
        "https://opendata.toronto.ca/transportation/tmc/rescucameraimages/CameraImages/loc8007.jpg",
        timeout=20,
    ).read()
    if hashlib.sha256(unavailable).hexdigest() != UNAVAILABLE_SHA256:
        raise SystemExit("fixture is not the City unavailable card")
    kept = choose_frame(unavailable, previous)
    if kept is not previous:
        raise SystemExit("unavailable card replaced the previous frame")
    if choose_frame(b"not-a-png", previous) is not previous:
        raise SystemExit("non-png replaced the previous frame")
    print("self-test ok")


def register_when_publishing(still, stop):
    while still.current() is None and not stop.is_set():
        stop.wait(1)
    if still.current() is None:
        return
    stop.wait(5)
    if not stop.is_set():
        register_if_missing()


def main():
    if "--self-test" in sys.argv:
        run_self_test()
        return
    still = Still()
    stop = threading.Event()
    threading.Thread(target=poll_loop, args=(still, stop), daemon=True).start()
    if "--no-register" not in sys.argv:
        threading.Thread(target=register_when_publishing, args=(still, stop), daemon=True).start()
    raise SystemExit(publish(still, stop))


if __name__ == "__main__":
    main()
