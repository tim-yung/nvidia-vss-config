#!/bin/bash
# Keep one DeepStream source on the Queen Elizabeth Way camera.
# The MediaMTX path stays pine-busy. The sensor name is the street.
for _ in $(seq 1 60); do
  curl -sf -m 3 http://127.0.0.1:9010/api/v1/stream/get-stream-info >/dev/null \
    && curl -sf -m 3 http://127.0.0.1:30888/vst/api/v1/sensor/streams >/dev/null \
    && break
  sleep 5
done
python3 - << 'PY'
import json, subprocess, time, urllib.request

def get(url):
    with urllib.request.urlopen(url, timeout=8) as response:
        return json.load(response)

def post(url, payload):
    data = json.dumps(payload).encode()
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return response.read().decode()[:160]

def sensor_state():
    try:
        rows = get("http://127.0.0.1:30888/vst/api/v1/sensor/list")
    except Exception:
        return "missing"
    for row in rows:
        if row.get("name") == "qew-garden-city-skyway":
            return row.get("state") or "missing"
    return "missing"

# Online is decided only when the sensor service starts. A start that
# happens before the file is publishing leaves play broken for the whole boot.
if sensor_state() != "online":
    subprocess.run(["docker", "restart", "vss-vios-sensor"], check=False)
    for _ in range(20):
        time.sleep(2)
        if sensor_state() == "online":
            break

def ids():
    info = get("http://127.0.0.1:9010/api/v1/stream/get-stream-info")
    rows = info.get("stream-info", {}).get("stream-info", [])
    return [row.get("camera_id") for row in rows]

def live_url():
    streams = get("http://127.0.0.1:30888/vst/api/v1/sensor/streams")
    return streams[0][list(streams[0])[0]][0]["url"]

added = False
for _ in range(12):
    try:
        current = ids()
    except Exception as error:
        print("stream info", error)
        time.sleep(5)
        continue
    for camera_id in current:
        if camera_id and camera_id != "qew-garden-city-skyway":
            print("remove", camera_id, post(
                "http://127.0.0.1:9010/api/v1/stream/remove",
                {"key": "sensor", "value": {"camera_id": camera_id, "change": "camera_remove"}, "headers": {"source": "vst"}},
            ))
    if not added:
        try:
            url = live_url()
        except Exception as error:
            print("live url", error)
            url = ""
        if url and "qew-garden-city-skyway" not in current:
            print("add", post(
                "http://127.0.0.1:9010/api/v1/stream/add",
                {"key": "sensor", "value": {
                    "camera_id": "qew-garden-city-skyway",
                    "camera_name": "qew-garden-city-skyway",
                    "camera_url": url,
                    "change": "camera_add", "metadata": {"codec": "h264", "framerate": 30},
                }, "headers": {"source": "vst"}},
            ))
            added = True
        elif "qew-garden-city-skyway" in current:
            added = True
    time.sleep(5)
print("qew-garden-city-skyway-present", added, "state", sensor_state())
PY
