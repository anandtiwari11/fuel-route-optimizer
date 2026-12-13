#!/usr/bin/env bash
# One-command bootstrap + runserver for the Fuel Route Optimizer.
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"

if [[ ! -d .venv ]]; then
  echo "==> Creating virtualenv (.venv)"
  "$PYTHON" -m venv .venv
fi

# Prefer the venv interpreter so callers don't need to `source` first.
PY=".venv/bin/python"
PIP=".venv/bin/pip"

echo "==> Installing dependencies"
"$PIP" install -q -r requirements.txt

echo "==> Running migrations"
"$PY" manage.py migrate --noinput

# Load stations only when the table is empty (idempotent, ~2s when needed).
STATION_COUNT="$("$PY" -c "
import django, os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()
from routing.models import FuelStation
print(FuelStation.objects.count())
")"
if [[ "$STATION_COUNT" -eq 0 ]]; then
  echo "==> Loading fuel stations (one-time)"
  "$PY" manage.py load_fuel_stations
else
  echo "==> Fuel stations already loaded ($STATION_COUNT) — skipping"
fi

echo "==> Starting server at http://127.0.0.1:8000/"
exec "$PY" manage.py runserver "$@"
