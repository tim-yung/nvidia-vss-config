#!/usr/bin/env python3
"""Publish eight Gardiner corridor stills as 2 fps RTSP streams.

These cameras sit on the Gardiner Expressway rehabilitation and the Lake Shore
sections beside it. Each process holds the last good frame and repeats it, so
the RTSP session stays up between City file updates.
"""

import hashlib
import json
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

UNAVAILABLE_SHA256 = "219fb8f96bc14ccee80afc742835d31c45c2c158d4213cd3db810389afcedcbb"
FPS = 2
POLL_SECONDS = 15
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
STILL_URL = "https://opendata.toronto.ca/transportation/tmc/rescucameraimages/CameraImages/loc{city_id}.jpg"

# West-to-east along the Gardiner work, then the two Lake Shore cameras
# beside the same corridor. Five of these stills are 1920x1080.
CAMERAS = [
    {"city_id": "9208", "name": "gardiner-dufferin-st",
     "location": "F G Gardiner Expy E and Dufferin St", "tags": "gardiner"},
    {"city_id": "9207", "name": "gardiner-strachan-ave",
     "location": "F G Gardiner Expy E and Strachan Ave", "tags": "gardiner"},
    {"city_id": "9206", "name": "gardiner-bathurst-st",
     "location": "F G Gardiner Expy E and Bathurst St", "tags": "gardiner"},
    {"city_id": "9205", "name": "gardiner-spadina-ave",
     "location": "F G Gardiner Expy E and Spadina Ave", "tags": "gardiner"},
    {"city_id": "9202", "name": "gardiner-lower-jarvis-st",
     "location": "F G Gardiner Expy and Lower Jarvis St", "tags": "gardiner"},
    {"city_id": "9221", "name": "gardiner-don-valley-pkwy",
     "location": "F G Gardiner Expy W and Don Valley Parkway N", "tags": "gardiner"},
    {"city_id": "9335", "name": "lake-shore-jameson-ave",
     "location": "Lake Shore Blvd W and Jameson Ave", "tags": "lake-shore"},
    {"city_id": "9326", "name": "lake-shore-cherry-st",
     "location": "Lake Shore Blvd E and Cherry St", "tags": "lake-shore"},
]


def png_size(body):
    if not body.startswith(PNG_MAGIC) or len(body) < 24:
        return None
    width, height = struct.unpack(">II", body[16:24])
    if width <= 0 or height <= 0 or width % 2 or height % 2:
        return None
    return width, height


def png_to_rgb(body, width, height):
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "image2pipe", "-i", "pipe:0",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
        input=body, capture_output=True, check=False,
    )
    expected = width * height * 3
    if proc.returncode != 0 or len(proc.stdout) != expected:
        return None
    return proc.stdout


class Still:
    def __init__(self, camera):
        self.camera = camera
        self.frame = None
        self.size = None
        self.etag = None
        self._lock = threading.Lock()

    def current(self):
        with self._lock:
            return self.frame, self.size

    def poll_once(self):
        headers = {"Cache-Control": "no-cache"}
        if self.etag:
            headers["If-None-Match"] = self.etag
        request = urllib.request.Request(STILL_URL.format(city_id=self.camera["city_id"]), headers=headers)
        name = self.camera["name"]
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = response.read()
                etag = response.headers.get("ETag")
                modified = response.headers.get("Last-Modified")
        except urllib.error.HTTPError as error:
            if error.code == 304:
                return
            print(f"{name} still fetch failed status={error.code}", flush=True)
            return
        except Exception as error:
            print(f"{name} still fetch failed error={error}", flush=True)
            return
        digest = hashlib.sha256(body).hexdigest()
        retrieved = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        print(
            f"{name} still etag={etag} last_modified={modified} sha256={digest} retrieved_at={retrieved}",
            flush=True,
        )
        if digest == UNAVAILABLE_SHA256 or png_size(body) is None:
            print(f"{name} still kept the previous frame", flush=True)
            return
        width, height = png_size(body)
        with self._lock:
            if self.size is not None and self.size != (width, height):
                print(f"{name} still size changed from {self.size[0]}x{self.size[1]} to {width}x{height}", flush=True)
                return
        rgb = png_to_rgb(body, width, height)
        if rgb is None:
            print(f"{name} still kept the previous frame", flush=True)
            return
        with self._lock:
            self.frame = rgb
            self.size = (width, height)
            self.etag = etag


def poll_loop(still, stop):
    while not stop.is_set():
        still.poll_once()
        stop.wait(POLL_SECONDS)


def publish(still, stop):
    name = still.camera["name"]
    while True:
        frame, size = still.current()
        if frame is not None or stop.is_set():
            break
        stop.wait(1)
    if frame is None:
        return 1
    width, height = size
    url = f"rtsp://127.0.0.1:8554/{name}"
    proc = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "warning",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(FPS),
         "-i", "pipe:0", "-an",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast", "-tune", "zerolatency",
         "-g", str(FPS * 2), "-keyint_min", str(FPS * 2), "-bf", "0",
         "-f", "rtsp", "-rtsp_transport", "tcp", url],
        stdin=subprocess.PIPE,
    )
    print(f"{name} publishing {width}x{height} at {FPS} fps", flush=True)
    try:
        while not stop.is_set():
            nxt, _ = still.current()
            frame = nxt or frame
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


def register_if_missing(still):
    camera = still.camera
    _, size = still.current()
    hardware = "RESCU still"
    if size:
        hardware = f"RESCU still {size[0]}x{size[1]}"
    try:
        with urllib.request.urlopen("http://127.0.0.1:30888/vst/api/v1/sensor/list", timeout=8) as response:
            sensors = json.load(response)
    except Exception as error:
        print(f"{camera['name']} sensor list failed error={error}", flush=True)
        return
    for row in sensors:
        if row.get("name") == camera["name"]:
            print(f"sensor exists name={camera['name']}", flush=True)
            return
    sensor_url = f"rtsp://pine-mediamtx:8554/{camera['name']}"
    bodies = [
        {"sensorUrl": sensor_url, "name": camera["name"], "hardwareId": camera["city_id"],
         "location": camera["location"], "manufacturer": "City of Toronto",
         "hardware": hardware, "tags": camera["tags"]},
        {"sensorUrl": sensor_url, "name": camera["name"], "hardwareId": camera["city_id"],
         "manufacturer": "City of Toronto", "hardware": hardware},
        {"sensorUrl": sensor_url, "name": camera["name"], "hardwareId": camera["city_id"]},
    ]
    for body in bodies:
        data = json.dumps(body).encode()
        request = urllib.request.Request(
            "http://127.0.0.1:30888/vst/api/v1/sensor/add",
            data=data, headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                print(f"{camera['name']} {response.read().decode()[:200]}", flush=True)
                return
        except urllib.error.HTTPError as error:
            detail = error.read().decode()[:200]
            print(f"{camera['name']} sensor add failed status={error.code} body={detail}", flush=True)
            if error.code not in (400, 422):
                return


def register_when_publishing(still, stop):
    while still.current()[0] is None and not stop.is_set():
        stop.wait(1)
    if still.current()[0] is None:
        return
    stop.wait(5)
    if not stop.is_set():
        register_if_missing(still)


def run_self_test():
    body = urllib.request.urlopen(
        "https://opendata.toronto.ca/transportation/tmc/rescucameraimages/CameraImages/loc8007.jpg",
        timeout=20,
    ).read()
    if hashlib.sha256(body).hexdigest() != UNAVAILABLE_SHA256:
        raise SystemExit("fixture is not the City unavailable card")
    if png_size(body) is not None:
        raise SystemExit("unavailable card was accepted as a frame")
    good = urllib.request.urlopen(
        STILL_URL.format(city_id="9221"), timeout=30,
    ).read()
    if png_size(good) != (320, 240):
        raise SystemExit(f"9221 size {png_size(good)}")
    if png_to_rgb(good, 320, 240) is None:
        raise SystemExit("9221 did not decode")
    print("self-test ok")


def publish_forever(still, stop):
    while not stop.is_set():
        code = publish(still, stop)
        if stop.is_set():
            return
        print(f"{still.camera['name']} ffmpeg exited status={code}, retrying", flush=True)
        stop.wait(2)


def main():
    if "--self-test" in sys.argv:
        run_self_test()
        return
    stop = threading.Event()
    threads = []
    for camera in CAMERAS:
        still = Still(camera)
        threads.append(threading.Thread(target=poll_loop, args=(still, stop), daemon=True))
        if "--no-register" not in sys.argv:
            threads.append(threading.Thread(target=register_when_publishing, args=(still, stop), daemon=True))
        threads.append(threading.Thread(target=publish_forever, args=(still, stop), name=camera["name"]))
    for thread in threads:
        thread.start()
    try:
        while any(thread.is_alive() for thread in threads if not thread.daemon):
            time.sleep(1)
    except KeyboardInterrupt:
        stop.set()
    raise SystemExit(0)


if __name__ == "__main__":
    main()
