#!/bin/bash
# A bad name leaves current.mp4 unchanged. A known name records the POST.
set -euo pipefail

root="$(cd "$(dirname "$0")" && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

mkdir -p "$tmp/uc2" "$tmp/bin"
ln -s clear.mp4 "$tmp/uc2/current.mp4"

cat > "$tmp/bin/curl" << 'EOF'
#!/bin/bash
printf '%s\n' "$*" >> "${CURL_LOG:?}"
EOF
chmod +x "$tmp/bin/curl"

cat > "$tmp/bin/systemctl" << 'EOF'
#!/bin/bash
printf '%s\n' "$*" >> "${SYSTEMCTL_LOG:?}"
EOF
chmod +x "$tmp/bin/systemctl"

export PATH="$tmp/bin:${PATH}"
export CURL_LOG="$tmp/curl.log"
export SYSTEMCTL_LOG="$tmp/systemctl.log"
export SCENE_CONTROL_TOKEN="test-token"
unset SCENE_CONTROL_URL
: > "$CURL_LOG"
: > "$SYSTEMCTL_LOG"

fail() {
  echo "$1" >&2
  exit 1
}

if grep -E -q 'systemctl|ffprobe|dev-profile|pine-busy-attach' "$root/scene-control.sh"; then
  fail "scene-control.sh restarts ffmpeg, waits on VIOS, or reattaches"
fi

set +e
"$root/scene-control.sh" nope >/dev/null 2>&1
status=$?
set -e
if [ "$status" -eq 0 ]; then
  fail "bad name should exit non-zero"
fi
if [ "$(readlink "$tmp/uc2/current.mp4")" != "clear.mp4" ]; then
  fail "bad name changed current.mp4"
fi
if [ -s "$CURL_LOG" ]; then
  fail "bad name posted"
fi
if [ -s "$SYSTEMCTL_LOG" ]; then
  fail "bad name ran systemctl"
fi

"$root/scene-control.sh" blocked
if ! grep -F '{"scene":"blocked"}' "$CURL_LOG" >/dev/null; then
  fail "known name did not record the POST"
fi
if ! grep -F 'http://127.0.0.1:8092/scene' "$CURL_LOG" >/dev/null; then
  fail "known name did not use the default scene control URL"
fi
if ! grep -F 'Bearer test-token' "$CURL_LOG" >/dev/null; then
  fail "known name did not send SCENE_CONTROL_TOKEN"
fi
if [ -s "$SYSTEMCTL_LOG" ]; then
  fail "known name ran systemctl"
fi
if [ "$(readlink "$tmp/uc2/current.mp4")" != "clear.mp4" ]; then
  fail "client changed current.mp4"
fi

export SCENE_CONTROL_URL="http://127.0.0.1:18092"
"$root/scene-control.sh" clear
"$root/scene-control.sh" staging
if ! grep -F '{"scene":"clear"}' "$CURL_LOG" >/dev/null; then
  fail "clear was not posted"
fi
if ! grep -F '{"scene":"staging"}' "$CURL_LOG" >/dev/null; then
  fail "staging was not posted"
fi
if ! grep -F 'http://127.0.0.1:18092/scene' "$CURL_LOG" >/dev/null; then
  fail "SCENE_CONTROL_URL was not used"
fi
if [ -s "$SYSTEMCTL_LOG" ]; then
  fail "a known name ran systemctl"
fi

echo "ok"
