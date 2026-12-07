#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
drill_project="${1:?pass the disposable verification project}"
case "$drill_project" in cwverify-*) ;; *) echo 'Only cwverify-* disposable projects allowed' >&2; exit 2;; esac
docker compose -p "$drill_project" -f docker-compose.test.yml exec -T test-postgres sh -eu -c '
  umask 077
  drill_dump=$(mktemp /tmp/cwrestore-dump.XXXXXX)
  drill_database="cwrestore_$(date +%s)_$$"
  cleanup() { dropdb -U clanwars_test --if-exists "$drill_database"; rm -f -- "$drill_dump"; }
  trap cleanup EXIT
  sample_query="SELECT (SELECT count(*) FROM clans),(SELECT count(*) FROM wars),(SELECT count(*) FROM clan_admins),(SELECT count(*) FROM outbox_deliveries),COALESCE((SELECT string_agg(clan_tag, '\''|'\'' ORDER BY id) FROM clans),'\'''\''),(SELECT count(*) FROM village_users),(SELECT count(*) FROM village_accounts),(SELECT count(*) FROM village_links),(SELECT count(*) FROM village_verification_flows),(SELECT count(*) FROM village_verification_limits),COALESCE((SELECT md5(string_agg(to_jsonb(v)::text, '\''|'\'' ORDER BY id)) FROM village_links v),'\'''\'');"
  before=$(psql -v ON_ERROR_STOP=1 -U clanwars_test -d clanwars_test -At -c "$sample_query")
  pg_dump -U clanwars_test -d clanwars_test -Fc -f "$drill_dump"
  test -s "$drill_dump"
  createdb -U clanwars_test "$drill_database"
  pg_restore --exit-on-error --no-owner --no-privileges -U clanwars_test -d "$drill_database" "$drill_dump"
  after=$(psql -v ON_ERROR_STOP=1 -U clanwars_test -d "$drill_database" -At -c "$sample_query")
  test "$before" = "$after"
  echo "database backup/restore sample and counts: PASS"
'

# A separate schema-only database + fixed seed proves all personal security/settings
# rows survive. It does not depend on the last pytest fixture or mutate clanwars_test.
drill_scope="$(date +%s)_$$"
drill_source="cwrestore_village_${drill_scope}_source"
drill_target="cwrestore_village_${drill_scope}_target"
drill_write="cwrestore_village_${drill_scope}_write"
source_created=false
target_created=false
write_created=false
cleanup_personal() {
  if "$write_created"; then
    docker compose -p "$drill_project" -f docker-compose.test.yml exec -T test-postgres dropdb -U clanwars_test --if-exists "$drill_write"
  fi
  if "$target_created"; then
    docker compose -p "$drill_project" -f docker-compose.test.yml exec -T test-postgres dropdb -U clanwars_test --if-exists "$drill_target"
  fi
  if "$source_created"; then
    docker compose -p "$drill_project" -f docker-compose.test.yml exec -T test-postgres dropdb -U clanwars_test --if-exists "$drill_source"
  fi
}
trap cleanup_personal EXIT
docker compose -p "$drill_project" -f docker-compose.test.yml exec -T test-postgres createdb -U clanwars_test "$drill_source"
source_created=true
docker compose -p "$drill_project" -f docker-compose.test.yml exec -T test-postgres createdb -U clanwars_test "$drill_target"
target_created=true
docker compose -p "$drill_project" -f docker-compose.test.yml exec -T test-postgres createdb -U clanwars_test "$drill_write"
write_created=true
docker compose -p "$drill_project" -f docker-compose.test.yml exec -T test-postgres sh -eu -c '
  umask 077
  schema_file=$(mktemp /tmp/cwrestore-schema.XXXXXX)
  trap '\''rm -f -- "$schema_file"'\'' EXIT
  pg_dump -U clanwars_test -d clanwars_test --schema-only --no-owner --no-privileges -f "$schema_file"
  psql -q -v ON_ERROR_STOP=1 -U clanwars_test -d "$1" -f "$schema_file"
' sh "$drill_source"
docker compose -p "$drill_project" -f docker-compose.test.yml exec -T test-postgres psql -q -v ON_ERROR_STOP=1 -U clanwars_test -d "$drill_source" < scripts/village_restore_seed.sql
personal_before=$(docker compose -p "$drill_project" -f docker-compose.test.yml exec -T test-postgres psql -qAt -v ON_ERROR_STOP=1 -U clanwars_test -d "$drill_source" < scripts/restore_fingerprints.sql)
sequences_before=$(docker compose -p "$drill_project" -f docker-compose.test.yml exec -T test-postgres psql -qAt -v ON_ERROR_STOP=1 -U clanwars_test -d "$drill_source" < scripts/restore_sequences.sql)
docker compose -p "$drill_project" -f docker-compose.test.yml exec -T test-postgres sh -eu -c '
  umask 077
  dump_file=$(mktemp /tmp/cwrestore-personal.XXXXXX)
  trap '\''rm -f -- "$dump_file"'\'' EXIT
  pg_dump -U clanwars_test -d "$1" -Fc -f "$dump_file"
  pg_restore --exit-on-error --no-owner --no-privileges -U clanwars_test -d "$2" "$dump_file"
  pg_restore --exit-on-error --no-owner --no-privileges -U clanwars_test -d "$3" "$dump_file"
' sh "$drill_source" "$drill_target" "$drill_write"
personal_after=$(docker compose -p "$drill_project" -f docker-compose.test.yml exec -T test-postgres psql -qAt -v ON_ERROR_STOP=1 -U clanwars_test -d "$drill_target" < scripts/restore_fingerprints.sql)
test "$personal_before" = "$personal_after"
sequences_after=$(docker compose -p "$drill_project" -f docker-compose.test.yml exec -T test-postgres psql -qAt -v ON_ERROR_STOP=1 -U clanwars_test -d "$drill_target" < scripts/restore_sequences.sql)
test "$sequences_before" = "$sequences_after"
docker compose -p "$drill_project" -f docker-compose.test.yml run --rm --no-deps -v "$PWD:/app" -e VILLAGE_RESTORE_TARGET="$drill_target" tests python scripts/check_village_restore.py
personal_after_checks=$(docker compose -p "$drill_project" -f docker-compose.test.yml exec -T test-postgres psql -qAt -v ON_ERROR_STOP=1 -U clanwars_test -d "$drill_target" < scripts/restore_fingerprints.sql)
test "$personal_before" = "$personal_after_checks"
printf 'deterministic full-row restore (ownership/import/history and military tables): PASS\n'
docker compose -p "$drill_project" -f docker-compose.test.yml run --rm --no-deps -v "$PWD:/app" -e VILLAGE_RESTORE_TARGET="$drill_write" tests python scripts/check_village_restore.py --writes
docker compose -p "$drill_project" -f docker-compose.test.yml exec -T test-postgres psql -qAt -v ON_ERROR_STOP=1 -U clanwars_test -d "$drill_write" < scripts/restore_sequences.sql > /dev/null
printf 'seed/restore sequence state and separate mutating recovery copy: PASS\n'
