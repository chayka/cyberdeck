#!/usr/bin/env bash
# Hailo-10H: asleep until something needs it, and hailo-ollama started on demand.
#
#   sudo bash install-power.sh              install and start
#   sudo bash install-power.sh --uninstall  back to always awake
#
# Run setup.sh, install-hailort.sh and install-ollama.sh first. This is the only
# step that needs a password; waking and sleeping don't.

source "$(dirname "${BASH_SOURCE[0]}")/../../common/lib.sh"
require_root

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNITS=(hailo10h-power.service hailo10h-hold@.service hailo10h-keep-awake.service hailo-ollama.socket hailo-ollama.service hailo-ollama-server.service)
UNIT_DIR=/etc/systemd/system
POLKIT_RULE=/etc/polkit-1/rules.d/52-hailo10h.rules
MODPROBE_CONF=/etc/modprobe.d/hailo10h.conf

if [[ "${1:-}" == "--uninstall" ]]; then
  say "Hailo-10H power: removing"
  systemctl disable --now hailo-ollama.socket 2>/dev/null || true
  systemctl stop hailo-ollama.service hailo10h-keep-awake.service 'hailo10h-hold@*.service' 2>/dev/null || true
  rm -f "${UNITS[@]/#/$UNIT_DIR/}" "$POLKIT_RULE" "$MODPROBE_CONF" /usr/local/sbin/hailo10h-power /usr/local/bin/hailo10h-run /usr/local/bin/hailo10h-temperature
  systemctl daemon-reload
  modprobe hailo1x_pci
  info "the chip is awake, and loads at every boot again"
  exit 0
fi

if [[ "$TARGET_USER" == "root" ]]; then
  warn "could not determine the real user; run with sudo or pkexec"
  exit 1
fi
if pgrep -x hailo-ollama >/dev/null && ! systemctl -q is-active hailo-ollama-server.service; then
  warn "hailo-ollama is already running; stop it first, since it holds port 8000"
  exit 1
fi
TARGET_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"

say "Hailo-10H power: installing"
install -m 755 "$HERE/hailo10h-power" /usr/local/sbin/
install -m 755 "$HERE/hailo10h-run" /usr/local/bin/
g++ -std=c++17 -O1 "$HERE/hailo10h-temperature.cpp" -o /usr/local/bin/hailo10h-temperature -lhailort
for unit in "${UNITS[@]}"; do
  sed "s|@USER@|$TARGET_USER|; s|@HOME@|$TARGET_HOME|" "$HERE/$unit" > "$UNIT_DIR/$unit"
done
install -D -m 644 "$HERE/52-hailo10h.rules" "$POLKIT_RULE"
install -D -m 644 "$HERE/hailo10h-modprobe.conf" "$MODPROBE_CONF"
install -d -o "$TARGET_USER" -g "$(id -gn "$TARGET_USER")" "$TARGET_HOME/.hailo" "$TARGET_HOME/.hailo/hailort"
systemctl daemon-reload
systemctl enable --now hailo-ollama.socket

say "Hailo-10H power: putting the chip to sleep"
if systemctl -q is-active hailo10h-power.service; then
  info "already managed and in use; it sleeps when idle"
else
  /usr/local/sbin/hailo10h-power sleep || warn "could not sleep: something is using the chip"
fi
info "hailo-ollama: http://127.0.0.1:8000, starts on the first request"
info "anything else: hailo10h-run <command>"
info "top-bar control, as your normal user:  bash $HERE/install-indicator.sh"
