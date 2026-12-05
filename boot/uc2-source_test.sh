#!/bin/bash
# A bad name leaves current.mp4 unchanged. A known name points it at that file.
set -euo pipefail

root="$(cd "$(dirname "$0")" && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

mkdir -p "$tmp/uc2" "$tmp/bin"
for name in clear blocked staging; do
  printf '%s\n' "$name" > "$tmp/uc2/${name}.mp4"
done
ln -s clear.mp4 "$tmp/uc2/current.mp4"

cat > "$tmp/bin/systemctl" << 'EOF'
#!/bin/bash
printf '%s\n' "$*" >> "${UC2_SYSTEMCTL_LOG:?}"
EOF
chmod +x "$tmp/bin/systemctl"

cat > "$tmp/bin/reattach" << 'EOF'
#!/bin/bash
printf '%s\n' "$*" >> "${UC2_REATTACH_LOG:?}"
EOF
chmod +x "$tmp/bin/reattach"

export UC2_DIR="$tmp/uc2"
export UC2_SYSTEMCTL_LOG="$tmp/systemctl.log"
export UC2_REATTACH_CMD="$tmp/bin/reattach"
export UC2_REATTACH_LOG="$tmp/reattach.log"
export PATH="$tmp/bin:${PATH}"
: > "$UC2_SYSTEMCTL_LOG"
: > "$UC2_REATTACH_LOG"

fail() {
  echo "$1" >&2
  exit 1
}

set +e
"$root/uc2-source.sh" nope
status=$?
set -e
if [ "$status" -eq 0 ]; then
  fail "bad name should exit non-zero"
fi
if [ "$(readlink "$tmp/uc2/current.mp4")" != "clear.mp4" ]; then
  fail "bad name changed current.mp4"
fi
if [ -s "$UC2_SYSTEMCTL_LOG" ]; then
  fail "bad name restarted ffmpeg"
fi
if [ -s "$UC2_REATTACH_LOG" ]; then
  fail "bad name reattached DeepStream"
fi

"$root/uc2-source.sh" blocked
if [ "$(readlink "$tmp/uc2/current.mp4")" != "blocked.mp4" ]; then
  fail "known name did not point current.mp4 at blocked.mp4"
fi
if [ "$(cat "$UC2_SYSTEMCTL_LOG")" != "restart pine-busy-loop.service" ]; then
  fail "ffmpeg restart was not the pine-busy loop unit"
fi

"$root/uc2-source.sh" clear
if [ "$(readlink "$tmp/uc2/current.mp4")" != "clear.mp4" ]; then
  fail "known name did not point current.mp4 at clear.mp4"
fi

"$root/uc2-source.sh" staging
if [ "$(readlink "$tmp/uc2/current.mp4")" != "staging.mp4" ]; then
  fail "known name did not point current.mp4 at staging.mp4"
fi

restarts="$(grep -c . "$UC2_SYSTEMCTL_LOG")"
if [ "$restarts" -ne 3 ]; then
  fail "expected 3 ffmpeg restarts, got $restarts"
fi
if [ "$(cat "$UC2_REATTACH_LOG")" != $'blocked\nclear\nstaging' ]; then
  fail "reattach was not called once per clip"
fi

echo "ok"
