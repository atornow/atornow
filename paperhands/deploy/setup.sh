#!/bin/bash
# One-time setup on the Mac that will host the experiment.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3}
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 12))' || { echo "Needs Python 3.12 or newer (brew install python). Or set PYTHON=/path/to/python"; exit 1; }
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/pip install -q -r requirements.txt
[ -f .env ] || { cp .env.example .env; chmod 600 .env; echo "Created .env. Add your keys, then run: .venv/bin/python -m arena doctor"; }
.venv/bin/python -m unittest discover -s tests 2>&1 | tail -3
