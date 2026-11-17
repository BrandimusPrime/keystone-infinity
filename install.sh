#!/usr/bin/env bash
# Keystone Infinity installer for Omarchy (Arch). Also installs on other systemd Linux.
# Run on the HP named keystone, as your user, not root:
#   ./install.sh
#   ./install.sh --linger     # also start at boot before you log in
#   ./install.sh --no-service # copy files and config only
set -euo pipefail

if [[ "$(id -u)" -eq 0 ]]; then
  echo "Run this as your user, not root. The recorder is a systemd user service." >&2
  exit 1
fi

LINGER=0
SERVICE=1
for arg in "$@"; do
  case "$arg" in
    --linger) LINGER=1 ;;
    --no-service) SERVICE=0 ;;
    -h|--help)
      echo "usage: ./install.sh [--linger] [--no-service]"
      exit 0
      ;;
    *)
      echo "unknown argument: $arg" >&2
      exit 2
      ;;
  esac
done

if ! command -v python3 >/dev/null 2>&1; then
  if command -v pacman >/dev/null 2>&1; then
    echo "python3 is missing. On Omarchy: sudo pacman -S --needed python" >&2
  else
    echo "python3 is missing." >&2
  fi
  exit 1
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="${KEYSTONE_DEST:-$HOME/.local/share/keystone-infinity}"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/keystone-infinity"
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/keystone-infinity/var"
BIN_DIR="$HOME/.local/bin"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
DESKTOP_DIR="$HOME/.local/share/applications"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
PORT=4747

OMARCHY=0
if command -v omarchy >/dev/null 2>&1 || [[ -d /usr/share/omarchy ]] || [[ -d "$HOME/.local/share/omarchy" ]] || grep -qi omarchy /etc/os-release 2>/dev/null; then
  OMARCHY=1
fi

mkdir -p "$DEST" "$CONFIG_DIR" "$DATA_DIR/inbox/done" "$BIN_DIR" "$UNIT_DIR" "$DESKTOP_DIR" "$ICON_DIR"
chmod 700 "$CONFIG_DIR"

rm -rf "$DEST/keystone_infinity" "$DEST/static"
cp -a "$ROOT/keystone_infinity" "$DEST/keystone_infinity"
cp -a "$ROOT/static" "$DEST/static"
cp -a "$ROOT/requirements.txt" "$ROOT/README.md" "$DEST/"
find "$DEST" -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true

cat > "$BIN_DIR/keystone-infinity" << EOF
#!/usr/bin/env bash
set -euo pipefail
ROOT="$DEST"
if [[ -x "\$ROOT/venv/bin/python" ]]; then
  PY="\$ROOT/venv/bin/python"
else
  PY="python3"
fi
export PYTHONPATH="\$ROOT\${PYTHONPATH:+:\$PYTHONPATH}"
export KEYSTONE_CONFIG="\${KEYSTONE_CONFIG:-$CONFIG_DIR/config.json}"
exec "\$PY" -m keystone_infinity "\$@"
EOF
chmod 755 "$BIN_DIR/keystone-infinity"

if [[ ! -f "$CONFIG_DIR/config.json" ]]; then
  cat > "$CONFIG_DIR/config.json" << EOF
{
  "host": "127.0.0.1",
  "port": $PORT,
  "host_name": "keystone",
  "data_dir": "$DATA_DIR",
  "coinbase_key_file": "$CONFIG_DIR/cdp_api_key.json",
  "tape_enabled": true,
  "tape_interval": 20,
  "inbox_interval": 8
}
EOF
  chmod 600 "$CONFIG_DIR/config.json"
fi

cp -a "$ROOT/systemd/keystone-infinity.service" "$UNIT_DIR/keystone-infinity.service"
cp -a "$ROOT/share/keystone-infinity.desktop" "$DESKTOP_DIR/keystone-infinity.desktop"
cp -a "$ROOT/static/favicon.svg" "$ICON_DIR/keystone-infinity.svg"
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1 || true
fi

if python3 -m venv "$DEST/venv" >/dev/null 2>&1; then
  if ! "$DEST/venv/bin/pip" install -q -r "$DEST/requirements.txt"; then
    echo "Optional Coinbase SDK did not install. Public tape and CSV import still work."
  fi
else
  echo "python3-venv is missing, so the optional Coinbase SDK was skipped."
  if command -v pacman >/dev/null 2>&1; then
    echo "On Omarchy: sudo pacman -S --needed python-pip python-virtualenv"
  fi
fi

if [[ "$SERVICE" -eq 1 ]]; then
  if ! command -v systemctl >/dev/null 2>&1; then
    echo "systemctl not found. Start it with: keystone-infinity serve"
  else
    systemctl --user daemon-reload
    systemctl --user enable --now keystone-infinity.service
  fi
fi

if [[ "$LINGER" -eq 1 ]]; then
  if command -v loginctl >/dev/null 2>&1; then
    loginctl enable-linger "$USER"
  else
    echo "loginctl not found; linger was not enabled."
  fi
fi

echo
if [[ "$OMARCHY" -eq 1 ]]; then
  echo "Omarchy detected."
else
  echo "This machine does not look like Omarchy. Files are installed anyway."
fi
echo "Keystone Infinity: http://127.0.0.1:$PORT"
echo "Inbox for Robinhood and Coinbase CSVs: $DATA_DIR/inbox"
echo "Coinbase view key (optional): $CONFIG_DIR/cdp_api_key.json"
echo "Robinhood session (optional): keystone-infinity robinhood-login"
echo "This recorder does not place orders."
if [[ "$LINGER" -eq 0 ]]; then
  echo "To keep it up before graphical login: ./install.sh --linger"
fi
