#!/bin/bash
# Install the host units that bring the Pine file back after a reboot.
# Run once, as root, after Docker and the VSS containers exist.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
install -d /home/ubuntu
if [ ! -f /home/ubuntu/pine-busy.mp4 ]; then
  install -m 644 "$ROOT/media/pine-busy.mp4" /home/ubuntu/pine-busy.mp4
fi
install -m 755 "$ROOT/boot/pine-busy-attach.sh" /usr/local/bin/pine-busy-attach.sh
install -m 755 "$ROOT/boot/scene-control.py" /usr/local/bin/scene-control.py
install -m 755 "$ROOT/boot/adelaide-church-publish.py" /usr/local/bin/adelaide-church-publish.py
install -m 755 "$ROOT/boot/toronto-gardiner-publish.py" /usr/local/bin/toronto-gardiner-publish.py
install -m 644 "$ROOT/boot/pine-busy-loop.service" /etc/systemd/system/pine-busy-loop.service
install -m 644 "$ROOT/boot/pine-busy-attach.service" /etc/systemd/system/pine-busy-attach.service
install -m 644 "$ROOT/boot/scene-control.service" /etc/systemd/system/scene-control.service
install -m 644 "$ROOT/boot/adelaide-church-loop.service" /etc/systemd/system/adelaide-church-loop.service
install -m 644 "$ROOT/boot/toronto-gardiner-loop.service" /etc/systemd/system/toronto-gardiner-loop.service
systemctl daemon-reload
systemctl enable docker pine-busy-loop.service pine-busy-attach.service scene-control.service adelaide-church-loop.service toronto-gardiner-loop.service
