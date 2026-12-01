#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLUGIN_ID="nordbergmikael.spotui"
TARGET_DIR="${HOME}/.config/omarchy/plugins/${PLUGIN_ID}"

mkdir -p "${TARGET_DIR}"

rsync -a --delete \
  --exclude '.git/' \
  --exclude 'tests/' \
  --exclude '__pycache__/' \
  --exclude '*.pyc' \
  "${REPO_DIR}/" "${TARGET_DIR}/"

omarchy plugin validate "${TARGET_DIR}"
omarchy-shell shell rescanPlugins >/dev/null

echo "Installed ${PLUGIN_ID} to ${TARGET_DIR}"
if ! omarchy plugin list --json 2>/dev/null | jq -e --arg id "${PLUGIN_ID}" 'any(.[]; .id == $id and .enabled == true)' >/dev/null 2>&1; then
  echo "Enable it with: omarchy plugin enable ${PLUGIN_ID} --section right"
fi
