#!/usr/bin/env bash
# Registered as the Sprite's http service. Secrets live outside the application directory.
set -euo pipefail
CONFIG_FILE="$HOME/.config/signdesk/env"
if [[ ! -r "$CONFIG_FILE" ]]; then
  echo "Missing SignDesk configuration file." >&2
  exit 1
fi
set -a
source "$CONFIG_FILE"
set +a
mkdir -p "$HOME/data"
export SIGNDESK_MODE=live
export SIGNDESK_SECURE_COOKIES=1
export SIGNDESK_COUNTER_FILE="$HOME/data/signdesk-usage.json"
cd "$HOME/signdesk"
exec python3 app.py --host 0.0.0.0 --port 8080
