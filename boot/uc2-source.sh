#!/bin/bash
# Point current.mp4 at clear, blocked, or staging, then restart ffmpeg only.
# The RTSP path and the sensor name stay pine-busy. Does not run dev-profile.sh up.
set -euo pipefail

dir="${UC2_DIR:-/home/ubuntu/uc2}"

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
systemctl restart pine-busy-loop.service
