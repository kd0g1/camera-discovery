#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
chmod +x scripts/*.sh
[ -f config.yaml ] || cp config.example.yaml config.yaml
mkdir -p data logs
echo "Installed. Edit config.yaml, then run ./scripts/start.sh"
