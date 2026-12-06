#!/usr/bin/env bash
# Met le site à jour depuis GitHub. À lancer en root : bash /opt/vinyles/deploy/update.sh
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"

git -C "$APP_DIR" pull --ff-only
"$APP_DIR/venv/bin/pip" install --quiet -r "$APP_DIR/requirements.txt"
systemctl restart vinyles
systemctl --no-pager --lines=5 status vinyles
