#!/usr/bin/env bash
set -euo pipefail
if [[ "$(id -u)" -eq 0 ]]; then
  echo "Run as your user, not root." >&2
  exit 1
fi
systemctl --user disable --now keystone-infinity.service 2>/dev/null || true
rm -f "$HOME/.config/systemd/user/keystone-infinity.service"
rm -f "$HOME/.local/bin/keystone-infinity"
rm -f "$HOME/.local/share/applications/keystone-infinity.desktop"
rm -f "$HOME/.local/share/icons/hicolor/scalable/apps/keystone-infinity.svg"
rm -rf "$HOME/.local/share/keystone-infinity/keystone_infinity" \
       "$HOME/.local/share/keystone-infinity/static" \
       "$HOME/.local/share/keystone-infinity/venv"
systemctl --user daemon-reload 2>/dev/null || true
echo "Removed the service and program files. Ledger and config were left in place."
echo "Delete those yourself if you want them gone:"
echo "  ~/.config/keystone-infinity"
echo "  ~/.local/share/keystone-infinity/var"
