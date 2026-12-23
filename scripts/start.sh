#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[ -d .venv ] || { echo "Run install.sh first"; exit 1; }
exec .venv/bin/python main.py
