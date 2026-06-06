#!/usr/bin/env bash
set -euo pipefail

repo_dir="$(cd "$(dirname "$0")" && pwd)"
agent_src="$repo_dir/launchagents/com.raza.deckd.plist"
agent_dst="$HOME/Library/LaunchAgents/com.raza.deckd.plist"

mkdir -p "$HOME/Library/LaunchAgents" "$HOME/.streamdeck-mcp"
cp "$agent_src" "$agent_dst"
"$repo_dir/helpers/build-deck-type.sh"
if [[ ! -x "$repo_dir/.venv/bin/python" ]]; then
  uv venv "$repo_dir/.venv"
fi
uv pip install --python "$repo_dir/.venv/bin/python" -e "$repo_dir"
"$repo_dir/.venv/bin/python" "$repo_dir/deckd.py" --write-default-config

launchctl bootout "gui/$(id -u)" "$agent_dst" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$agent_dst"
launchctl kickstart -k "gui/$(id -u)/com.raza.deckd"
