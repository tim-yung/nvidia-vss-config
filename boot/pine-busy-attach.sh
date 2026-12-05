#!/bin/bash
# Keep one DeepStream source on the Queen Elizabeth Way camera.
# The MediaMTX path stays pine-busy. The sensor name is the street.
# A reboot gives containers new addresses. The stored RTSP URLs still name
# the previous boot, so rewrite them to container names and let the sensor
# store the current addresses before the camera is added back.
set -euo pipefail

stream_id="${UC2_STREAM_ID:-a060e9c0-d8b1-4994-b70e-056a2a602033}"
camera="${UC2_CAMERA:-qew-garden-city-skyway}"

# The publisher is enabled, and one boot still left it stopped. Start it here.
if ! systemctl is-active --quiet pine-busy-loop.service; then
  systemctl start pine-busy-loop.service || sudo -n systemctl start pine-busy-loop.service
fi
ready=0
for _ in $(seq 1 30); do
  if timeout 4 ffprobe -v error -rtsp_transport tcp -select_streams v:0 \
    -show_entries stream=codec_name -of csv=p=0 \
    "rtsp://127.0.0.1:8554/pine-busy" >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
done
if [ "$ready" -ne 1 ]; then
  echo "pine-busy is not publishing" >&2
  exit 1
fi

for _ in $(seq 1 60); do
  curl -sf -m 3 http://127.0.0.1:9010/api/v1/stream/get-stream-info >/dev/null \
    && curl -sf -m 3 http://127.0.0.1:30888/vst/api/v1/sensor/list >/dev/null \
    && docker inspect pine-mediamtx >/dev/null 2>&1 \
    && docker inspect vss-vios-streamprocessing >/dev/null 2>&1 \
    && docker inspect vss-vios-postgres >/dev/null 2>&1 \
    && break
  sleep 5
done

export UC2_STREAM_ID="$stream_id"
export UC2_CAMERA="$camera"
python3 - << 'PY'
import json, os, subprocess, time, urllib.request
from urllib.parse import urlsplit

stream_id = os.environ["UC2_STREAM_ID"]
camera = os.environ["UC2_CAMERA"]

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
        if row.get("name") == camera:
            return row.get("state") or "missing"
    return "missing"

def live_url():
    streams = get("http://127.0.0.1:30888/vst/api/v1/sensor/streams")
    return streams[0][list(streams[0])[0]][0]["url"]

def container_ip(name):
    return subprocess.check_output(
        ["docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", name],
        text=True,
    ).strip()

def rewrite_urls():
    sql = (
        "UPDATE sensor_streams SET "
        "stream_live_url = 'rtsp://pine-mediamtx:8554/pine-busy', "
        f"stream_proxy_url = 'rtsp://vss-vios-streamprocessing:30554/live/{stream_id}', "
        f"stream_replay_url = 'rtsp://vss-vios-streamprocessing:30564/vod/{stream_id}' "
        f"WHERE stream_id = '{stream_id}';"
    )
    subprocess.run(
        ["docker", "exec", "-i", "vss-vios-postgres", "psql", "-U", "vst", "-d", "nvcentralizedb", "-c", sql],
        check=False,
    )
    subprocess.run(["docker", "restart", "vss-vios-sensor"], check=False)

rewrite_urls()
wanted_ip = container_ip("vss-vios-streamprocessing")
fresh = ""
for _ in range(30):
    time.sleep(2)
    if sensor_state() != "online":
        continue
    try:
        fresh = live_url()
    except Exception as error:
        print("live url", error)
        continue
    if urlsplit(fresh).hostname == wanted_ip:
        break
print("proxy", fresh)

def camera_ids():
    info = get("http://127.0.0.1:9010/api/v1/stream/get-stream-info")
    rows = info.get("stream-info", {}).get("stream-info", [])
    return [row.get("camera_id") for row in rows if row.get("camera_id")]

def remove(camera_id):
    print("remove", camera_id, post(
        "http://127.0.0.1:9010/api/v1/stream/remove",
        {"key": "sensor", "value": {"camera_id": camera_id, "change": "camera_remove"}, "headers": {"source": "vst"}},
    ))

added = False
for _ in range(12):
    try:
        current = camera_ids()
    except Exception as error:
        print("stream info", error)
        time.sleep(5)
        continue
    for camera_id in current:
        if camera_id != camera:
            remove(camera_id)
    if not added and fresh:
        if camera in current:
            remove(camera)
        print("add", post(
            "http://127.0.0.1:9010/api/v1/stream/add",
            {"key": "sensor", "value": {
                "camera_id": camera,
                "camera_name": camera,
                "camera_url": fresh,
                "change": "camera_add",
                "metadata": {"codec": "h264", "framerate": 30},
            }, "headers": {"source": "vst"}},
        ))
        added = True
    time.sleep(5)
print("qew-garden-city-skyway-present", added, "state", sensor_state())
PY
