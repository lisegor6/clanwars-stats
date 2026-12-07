#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
verification_project="cwverify-$(date +%Y%m%d%H%M%S)-$$"
cleanup() {
  docker compose -p "$verification_project" -f docker-compose.test.yml down --volumes --remove-orphans
}
trap cleanup EXIT
docker compose -p "$verification_project" -f docker-compose.test.yml build tests
docker compose -p "$verification_project" -f docker-compose.test.yml run --rm tests sh -c 'alembic upgrade head && alembic check && ruff check app migrations tests scripts && ruff format --check app migrations tests scripts && mypy app && python -m compileall -q app migrations && pytest -q --cov=app --cov-fail-under=82.38 --cov-report=term-missing && pytest -q tests/test_village_*.py tests/test_levels*.py tests/test_parser_rejections.py --cov=app.village --cov-branch --cov-fail-under=90 --cov-report=term-missing && pytest -q tests/test_catalog_normalization.py tests/test_catalog_supercharge.py tests/test_catalog_snapshots.py tests/test_village_cf_followup_20261001.py tests/test_village_followup_hardening.py --cov=scripts.catalog_adapters --cov=scripts.catalog_sources --cov-branch --cov-fail-under=90 --cov-report=term-missing && pip-audit --disable-pip --no-deps -r requirements.lock && pip-audit --disable-pip --no-deps -r requirements-dev.lock && pip-audit --local'
bash scripts/restore_drill.sh "$verification_project"
