#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run with sudo: sudo ./install_udev_rules.sh"
  exit 1
fi

TARGET_USER="${SUDO_USER:-$USER}"
if id "${TARGET_USER}" >/dev/null 2>&1; then
  usermod -aG dialout "${TARGET_USER}" || true
  echo "Added user '${TARGET_USER}' to 'dialout' group for serial devices."
fi

RULE_FILE="/etc/udev/rules.d/99-econexg.rules"
cat > "${RULE_FILE}" <<'EOF'
# Niantong eConEXG USB / Serial devices
SUBSYSTEM=="usb", ATTR{idVendor}=="04b4", ATTR{idProduct}=="00f1", MODE="0666", GROUP="plugdev"
SUBSYSTEM=="usb", ATTR{idVendor}=="8001", ATTR{idProduct}=="0001", MODE="0666", GROUP="plugdev"
SUBSYSTEM=="usb", ATTR{idVendor}=="0403", ATTR{idProduct}=="6001", MODE="0666", GROUP="dialout"
SUBSYSTEM=="usb", ATTR{idVendor}=="0483", ATTR{idProduct}=="5740", MODE="0666", GROUP="dialout"
KERNEL=="ttyUSB*", MODE="0666", GROUP="dialout"
KERNEL=="ttyACM*", MODE="0666", GROUP="dialout"
EOF

udevadm control --reload-rules
udevadm trigger

echo "Installed ${RULE_FILE} successfully."
echo "Please re-login (or reboot) and replug USB devices for group changes to take effect."
