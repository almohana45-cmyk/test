#!/usr/bin/env bash
# Local setup for macOS (Apple silicon) and Linux. Installs only into this folder. Safe to run again.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=""
for c in python3.13 python3.12 python3.11 python3; do
  if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then PY=$c; break; fi
done
[ -n "$PY" ] || { echo "Python 3.11+ is needed: brew install python@3.13"; exit 1; }
command -v npm >/dev/null || { echo "Node.js 22+ is needed: brew install node"; exit 1; }
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/pip install -q -e 'backend[dev]'
(cd frontend && npm ci --no-fund --no-audit && npm run build)
if [ ! -f .env ]; then cp .env.example .env && chmod 600 .env; fi
echo "Ready: .venv/bin/falcon serve   ->  http://127.0.0.1:8787"
