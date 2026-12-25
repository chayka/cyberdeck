#!/usr/bin/env bash
# Install the keyboard battery indicator as a systemd --user service.
#   bash install-indicator.sh [--uninstall]     (as your normal user, no sudo)

set -euo pipefail

if [[ $EUID -eq 0 ]]; then
  echo "Run this as your normal user, without sudo." >&2
  exit 1
fi

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNIT="cyberdeck-keyboard.service"
UNIT_DIR="$HOME/.config/systemd/user"

if [[ "${1:-}" == "--uninstall" ]]; then
  systemctl --user disable --now "$UNIT" || true
  rm -f "$UNIT_DIR/$UNIT"
  systemctl --user daemon-reload
  echo "Removed $UNIT"
  exit 0
fi

mkdir -p "$UNIT_DIR"
cat > "$UNIT_DIR/$UNIT" <<EOF
[Unit]
Description=Cyberdeck keyboard battery top-bar indicator
PartOf=graphical-session.target
After=graphical-session.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 "$HERE/indicator.py"
Restart=on-failure
RestartSec=5

[Install]
WantedBy=graphical-session.target
EOF

systemctl --user daemon-reload
systemctl --user enable "$UNIT"
# restart, not start, so re-running picks up code changes.
systemctl --user restart "$UNIT"

echo "Installed and started. Battery readings: journalctl --user -u $UNIT"
