#!/bin/bash
# POST clear, blocked, or staging to the scene control.
# Does not restart ffmpeg, wait on VIOS, or change the DeepStream camera.
set -euo pipefail

if [ "$#" -ne 1 ]; then
  echo "usage: scene-control.sh clear|blocked|staging" >&2
  exit 1
fi

name="$1"
case "$name" in
  clear|blocked|staging) ;;
  *)
    echo "usage: scene-control.sh clear|blocked|staging" >&2
    exit 1
    ;;
esac

if [ -z "${SCENE_CONTROL_TOKEN:-}" ]; then
  echo "SCENE_CONTROL_TOKEN is not set" >&2
  exit 1
fi

base="${SCENE_CONTROL_URL:-http://127.0.0.1:8092}"
url="${base%/}/scene"

curl --silent --show-error --fail \
  --request POST \
  --header "Authorization: Bearer ${SCENE_CONTROL_TOKEN}" \
  --header "Content-Type: application/json" \
  --data "{\"scene\":\"${name}\"}" \
  "$url"
