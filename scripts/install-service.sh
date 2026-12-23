#!/usr/bin/env bash
# Start Camera Discovery at boot, as the current user, from this folder.
set -euo pipefail
cd "$(dirname "$0")/.."
sed -e "s#__USER__#$(id -un)#" -e "s#__DIR__#$PWD#g" deploy/camera-discovery.service |
  sudo tee /etc/systemd/system/camera-discovery.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now camera-discovery
systemctl --no-pager status camera-discovery
