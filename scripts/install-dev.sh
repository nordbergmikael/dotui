#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLUGIN_ID="io.github.nordbergmikael.dotui"
TARGET_DIR="${HOME}/.config/omarchy/plugins/${PLUGIN_ID}"
RESTART=0

for arg in "$@"; do
  case "$arg" in
    --restart) RESTART=1 ;;
  esac
done

mkdir -p "${TARGET_DIR}"

rsync -a --delete \
  --exclude '.git/' \
  --exclude 'tests/' \
  --exclude '__pycache__/' \
  --exclude '*.pyc' \
  --exclude 'backend/dotui-meter' \
  "${REPO_DIR}/" "${TARGET_DIR}/"

if command -v gcc >/dev/null 2>&1 && pkg-config --exists libpipewire-0.3; then
  # shellcheck disable=SC2046
  gcc -O2 -Wall -Wextra "${TARGET_DIR}/backend/dotui_meter.c" \
    $(pkg-config --cflags --libs libpipewire-0.3) -lm \
    -o "${TARGET_DIR}/backend/dotui-meter"
fi

omarchy plugin validate "${TARGET_DIR}"

if (( RESTART )); then
  omarchy restart shell
else
  omarchy-shell shell rescanPlugins >/dev/null
fi

echo "Installed ${PLUGIN_ID} to ${TARGET_DIR}"
if ! omarchy plugin list --json 2>/dev/null | jq -e --arg id "${PLUGIN_ID}" 'any(.[]; .id == $id and .enabled == true)' >/dev/null 2>&1; then
  echo "Enable it with: omarchy plugin enable ${PLUGIN_ID} --section right"
fi
