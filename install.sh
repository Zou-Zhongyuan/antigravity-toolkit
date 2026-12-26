#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
SKILLS_DEST="${HOME}/.gemini/config/skills"
PLUGINS_DEST="${HOME}/.gemini/config/plugins"
BIN_DEST="${HOME}/.local/bin"

usage() {
  cat <<EOF
Usage: ./install.sh [--all | docx-builder | visual-progress | weixin-clawbot | geminidock | autoupdate]
EOF
}

install_docx_builder() {
  mkdir -p "${SKILLS_DEST}/docx-builder"
  rm -rf "${SKILLS_DEST}/docx-builder"
  cp -R "${ROOT_DIR}/skills/docx-builder" "${SKILLS_DEST}/docx-builder"
  chmod +x "${SKILLS_DEST}/docx-builder/scripts/docx_builder.py"
  echo "Installed skill: docx-builder -> ${SKILLS_DEST}/docx-builder"
}

install_visual_progress() {
  mkdir -p "${SKILLS_DEST}/visual-progress"
  rm -rf "${SKILLS_DEST}/visual-progress"
  cp -R "${ROOT_DIR}/skills/visual-progress" "${SKILLS_DEST}/visual-progress"
  echo "Installed skill: visual-progress -> ${SKILLS_DEST}/visual-progress"
}

install_weixin_clawbot() {
  mkdir -p "${PLUGINS_DEST}/weixin-clawbot"
  rm -rf "${PLUGINS_DEST}/weixin-clawbot"
  cp -R "${ROOT_DIR}/plugins/weixin-clawbot" "${PLUGINS_DEST}/weixin-clawbot"
  chmod +x "${PLUGINS_DEST}/weixin-clawbot/scripts/weixin.sh" "${PLUGINS_DEST}/weixin-clawbot/scripts/wechat-files.py"
  if command -v npm >/dev/null 2>&1; then
    (cd "${PLUGINS_DEST}/weixin-clawbot" && npm ci --omit=dev || npm install --omit=dev)
  else
    echo "Warning: npm not found; run 'npm ci --omit=dev' inside ${PLUGINS_DEST}/weixin-clawbot"
  fi
  echo "Installed plugin: weixin-clawbot -> ${PLUGINS_DEST}/weixin-clawbot"
}

install_geminidock() {
  mkdir -p "${PLUGINS_DEST}/geminidock"
  rm -rf "${PLUGINS_DEST}/geminidock"
  cp -R "${ROOT_DIR}/plugins/geminidock" "${PLUGINS_DEST}/geminidock"
  chmod +x "${PLUGINS_DEST}/geminidock/scripts/guard_no_poll.py"
  python3 - "${PLUGINS_DEST}/geminidock/mcp_config.json" "${HOME}" <<'PY'
import sys
from pathlib import Path
p = Path(sys.argv[1])
p.write_text(p.read_text(encoding="utf-8").replace("${HOME}", sys.argv[2]), encoding="utf-8")
PY
  echo "Installed plugin: geminidock -> ${PLUGINS_DEST}/geminidock"
}

install_autoupdate() {
  mkdir -p "${BIN_DEST}"
  cp "${ROOT_DIR}/tools/agy-plugin-autoupdate/agy-plugin-autoupdate.py" "${BIN_DEST}/agy-plugin-autoupdate.py"
  chmod +x "${BIN_DEST}/agy-plugin-autoupdate.py"
  echo "Installed tool: agy-plugin-autoupdate.py -> ${BIN_DEST}/agy-plugin-autoupdate.py"
}

if [ $# -eq 0 ]; then
  usage
  exit 0
fi

for target in "$@"; do
  case "$target" in
    --all)
      install_docx_builder
      install_visual_progress
      install_weixin_clawbot
      install_geminidock
      install_autoupdate
      ;;
    docx-builder)
      install_docx_builder
      ;;
    visual-progress)
      install_visual_progress
      ;;
    weixin-clawbot)
      install_weixin_clawbot
      ;;
    geminidock)
      install_geminidock
      ;;
    autoupdate)
      install_autoupdate
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown component: $target" >&2
      usage
      exit 1
      ;;
  esac
done
