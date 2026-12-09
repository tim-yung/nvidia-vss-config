#!/bin/bash
# Reattach the Queen Elizabeth Way camera, and keep every other online
# VIOS sensor on the detector. The MediaMTX path is qew-garden-city-skyway.
# A reboot gives containers new addresses. The stored RTSP URLs still name
# the previous boot, so rewrite them to container names and let the sensor
# store the current addresses before the camera is added back.
set -euo pipefail

stream_id="${UC2_STREAM_ID:-a060e9c0-d8b1-4994-b70e-056a2a602033}"
camera="${UC2_CAMERA:-qew-garden-city-skyway}"

# The publisher is enabled, and one boot still left it stopped. Start it here.
if ! systemctl is-active --quiet qew-garden-city-loop.service; then
  systemctl start qew-garden-city-loop.service || sudo -n systemctl start qew-garden-city-loop.service
fi
ready=0
for _ in $(seq 1 30); do
  if timeout 4 ffprobe -v error -rtsp_transport tcp -select_streams v:0 \
    -show_entries stream=codec_name -of csv=p=0 \
    "rtsp://127.0.0.1:8554/qew-garden-city-skyway" >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
done
if [ "$ready" -ne 1 ]; then
  echo "qew-garden-city-skyway is not publishing" >&2
  exit 1
fi

for _ in $(seq 1 60); do
  curl -sf -m 3 http://127.0.0.1:9010/api/v1/stream/get-stream-info >/dev/null \
    && curl -sf -m 3 http://127.0.0.1:30888/vst/api/v1/sensor/list >/dev/null \
    && docker inspect mediamtx >/dev/null 2>&1 \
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

def sensor_catalog():
    rows = get("http://127.0.0.1:30888/vst/api/v1/sensor/list")
    by_id = {row.get("sensorId"): row for row in rows}
    catalog = []
    for entry in get("http://127.0.0.1:30888/vst/api/v1/sensor/streams"):
        if not isinstance(entry, dict):
            continue
        for sensor_id, items in entry.items():
            if not items:
                continue
            item = items[0]
            row = by_id.get(sensor_id, {})
            catalog.append({
                "name": item.get("name") or row.get("name"),
                "url": item.get("url"),
                "fps": (item.get("metadata") or {}).get("framerate"),
                "state": row.get("state"),
            })
    return catalog

def live_url():
    for sensor in sensor_catalog():
        if sensor.get("name") == camera and sensor.get("url"):
            return sensor["url"]
    raise RuntimeError("no live url for " + camera)

def add_named(name, url, fps):
    try:
        rate = int(float(fps))
    except (TypeError, ValueError):
        rate = 30
    print("add", name, post(
        "http://127.0.0.1:9010/api/v1/stream/add",
        {"key": "sensor", "value": {
            "camera_id": name,
            "camera_name": name,
            "camera_url": url,
            "change": "camera_add",
            "metadata": {"codec": "h264", "framerate": rate},
        }, "headers": {"source": "vst"}},
    ))

def container_ip(name):
    return subprocess.check_output(
        ["docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", name],
        text=True,
    ).strip()

def rewrite_urls():
    # Stop first. A running sensor writes its in-memory URLs back on restart
    # and would erase the rows written below.
    subprocess.run(["docker", "stop", "vss-vios-sensor"], check=False)
    sql = (
        "UPDATE sensor_streams SET "
        "stream_live_url = 'rtsp://mediamtx:8554/qew-garden-city-skyway', "
        f"stream_proxy_url = 'rtsp://vss-vios-streamprocessing:30554/live/{stream_id}', "
        f"stream_replay_url = 'rtsp://vss-vios-streamprocessing:30564/vod/{stream_id}' "
        f"WHERE stream_id = '{stream_id}';"
    )
    subprocess.run(
        ["docker", "exec", "-i", "vss-vios-postgres", "psql", "-U", "vst", "-d", "nvcentralizedb", "-c", sql],
        check=False,
    )
    # A stop-start gives MediaMTX a new address. VIOS stores that address, so
    # every other sensor keeps pointing at the previous boot. Keep the path
    # and replace the host with the container name.
    sql_hosts = (
        "UPDATE sensor_streams SET stream_live_url = "
        "regexp_replace(stream_live_url, '^rtsp://[^/]+', 'rtsp://mediamtx:8554') "
        "WHERE stream_live_url LIKE 'rtsp://%' "
        "AND stream_live_url NOT LIKE 'rtsp://mediamtx:%';"
    )
    subprocess.run(
        ["docker", "exec", "-i", "vss-vios-postgres", "psql", "-U", "vst", "-d", "nvcentralizedb", "-c", sql_hosts],
        check=False,
    )
    subprocess.run(["docker", "start", "vss-vios-sensor"], check=False)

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
    kept = {sensor.get("name") for sensor in sensor_catalog() if sensor.get("name")}
    kept.add(camera)
    for camera_id in current:
        if camera_id not in kept:
            remove(camera_id)
    if not added and fresh:
        if camera in current:
            remove(camera)
        add_named(camera, fresh, 30)
        added = True
    if added:
        try:
            present = set(camera_ids())
            for sensor in sensor_catalog():
                name = sensor.get("name")
                url = sensor.get("url")
                if sensor.get("state") != "online" or not name or not url or name in present:
                    continue
                if urlsplit(url).hostname != wanted_ip:
                    continue
                add_named(name, url, sensor.get("fps"))
        except Exception as error:
            print("other sensors", error)
    time.sleep(5)
print("qew-garden-city-skyway-present", added, "state", sensor_state())
PY
