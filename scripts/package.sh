#!/usr/bin/env bash
set -euo pipefail
export COPYFILE_DISABLE=1
cd "$(dirname "$0")/.."
package_workspace="$PWD"
release_name="${1:-clanwars-stats-release-20261002-levels-r2}"
[[ "$release_name" =~ ^[a-z0-9._-]+$ ]] || { echo 'Invalid release name'; exit 1; }
release_stage=$(mktemp -d /tmp/cw-release.XXXXXX)
mkdir "$release_stage/$release_name"
tar --exclude='__pycache__' --exclude='*.pyc' --exclude='.pytest_cache' --exclude='.ruff_cache' --exclude='.mypy_cache' --exclude='.coverage*' -cf - app migrations tests docs scripts README.md UPDATE_VPS.md RELEASE_NOTES.md CHANGELOG.md Dockerfile Dockerfile.test docker-compose.yml docker-compose.test.yml alembic.ini pyproject.toml requirements.lock requirements-dev.lock build-tools.lock .env.example .dockerignore .gitignore | tar -xf - -C "$release_stage/$release_name"
cd "$release_stage/$release_name"
find . -type f ! -name MANIFEST.sha256 -exec shasum -a 256 {} + | sort > MANIFEST.sha256
shasum -a 256 -c MANIFEST.sha256 > /dev/null
cd "$release_stage"
mkdir -p "$package_workspace/outputs"
test ! -e "$package_workspace/outputs/$release_name.tar.gz"
COPYFILE_DISABLE=1 tar -czf "$package_workspace/outputs/$release_name.tar.gz" "$release_name"
cd "$package_workspace/outputs"
shasum -a 256 "$release_name.tar.gz" > "$release_name.tar.gz.sha256"
printf 'Archive: %s\nStaging: %s\n' "$package_workspace/outputs/$release_name.tar.gz" "$release_stage"
