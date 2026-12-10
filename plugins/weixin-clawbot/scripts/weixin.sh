#!/usr/bin/env bash
set -euo pipefail
PLUGIN_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NODE_BIN="${HOME}/Library/Application Support/Antigravity/bin/agy-node"
if [ ! -x "$NODE_BIN" ]; then
  NODE_BIN="$(command -v node || echo "${HOME}/.local/node/bin/node")"
fi
exec "$NODE_BIN" "$PLUGIN_ROOT/node_modules/weixin-mcp/dist/cli.js" "$@"
