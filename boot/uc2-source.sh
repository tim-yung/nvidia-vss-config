#!/bin/bash
# Point current.mp4 at clear, blocked, or staging, then restart ffmpeg only.
# The RTSP path stays pine-busy. The sensor name is qew-garden-city-skyway.
# After ffmpeg restarts, MediaMTX is briefly empty and DeepStream keeps a dead
# source. Wait until the path answers, then remove and add that one source.
# Does not run dev-profile.sh up.
set -euo pipefail

dir="${UC2_DIR:-/home/ubuntu/uc2}"
camera="${UC2_CAMERA:-qew-garden-city-skyway}"

if [ "$#" -ne 1 ]; then
  echo "usage: uc2-source.sh clear|blocked|staging" >&2
  exit 1
fi

name="$1"
case "$name" in
  clear|blocked|staging) ;;
  *)
    echo "usage: uc2-source.sh clear|blocked|staging" >&2
    exit 1
    ;;
esac

if [ ! -f "${dir}/${name}.mp4" ]; then
  echo "missing ${dir}/${name}.mp4" >&2
  exit 1
fi

ln -sfn "${name}.mp4" "${dir}/current.mp4"
if ! systemctl restart pine-busy-loop.service; then
  sudo -n systemctl restart pine-busy-loop.service
fi

if [ -n "${UC2_REATTACH_CMD:-}" ]; then
  "$UC2_REATTACH_CMD" "$name"
  exit 0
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

# DeepStream starts a cone incident as soon as it sees frames. The verifier
# gives up if VIOS has no recording yet, and that incident stays failed.
# Wait until the recording timeline has caught up, then attach.
stream="${UC2_STREAM_ID:-a060e9c0-d8b1-4994-b70e-056a2a602033}"
recorded=0
for _ in $(seq 1 90); do
  if python3 - "$stream" << 'PY'
import json, sys, urllib.request
from datetime import datetime, timezone

stream_id = sys.argv[1]
with urllib.request.urlopen(
    f"http://127.0.0.1:30888/vst/api/v1/storage/{stream_id}/timelines",
    timeout=8,
) as response:
    rows = json.load(response)
if not rows:
    raise SystemExit(1)
end = str(rows[-1].get("endTime") or "").replace("Z", "+00:00")
closed = datetime.fromisoformat(end)
if closed.tzinfo is None:
    closed = closed.replace(tzinfo=timezone.utc)
if (datetime.now(timezone.utc) - closed).total_seconds() < 8:
    raise SystemExit(0)
raise SystemExit(1)
PY
  then
    recorded=1
    break
  fi
  sleep 1
done
if [ "$recorded" -ne 1 ]; then
  echo "VIOS has no recent recording for ${stream}" >&2
  exit 1
fi

UC2_CAMERA="$camera" python3 - << 'PY'
import json, os, urllib.request

camera = os.environ["UC2_CAMERA"]

def get(url):
    with urllib.request.urlopen(url, timeout=8) as response:
        return json.load(response)

def post(url, payload):
    data = json.dumps(payload).encode()
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=20) as response:
        body = response.read().decode()
    if "SUCCESS" not in body:
        raise SystemExit(body.strip() or "stream change failed")
    print(body.strip())

streams = get("http://127.0.0.1:30888/vst/api/v1/sensor/streams")
url = ""
for group in streams:
    for rows in group.values():
        if rows and rows[0].get("url"):
            url = rows[0]["url"]
if not url:
    raise SystemExit("VIOS returned no live url")

info = get("http://127.0.0.1:9010/api/v1/stream/get-stream-info")
current = [
    row.get("camera_id")
    for row in info.get("stream-info", {}).get("stream-info", [])
    if row.get("camera_id")
]
for camera_id in current:
    post(
        "http://127.0.0.1:9010/api/v1/stream/remove",
        {"key": "sensor", "value": {"camera_id": camera_id, "change": "camera_remove"}, "headers": {"source": "vst"}},
    )
post(
    "http://127.0.0.1:9010/api/v1/stream/add",
    {"key": "sensor", "value": {
        "camera_id": camera,
        "camera_name": camera,
        "camera_url": url,
        "change": "camera_add",
        "metadata": {"codec": "h264", "framerate": 24},
    }, "headers": {"source": "vst"}},
)
PY
