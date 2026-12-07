# Release 20261001-r3 requirement/evidence matrix

S01: independent persisted-job pass across all saved seasons; unconditional expiry before network selection; per-clan serialized and fairly ordered batch; group observations remain separate. Both independent r2 scheduler regressions are in test_audit_cwl_scheduler.py. Public sync_all coverage in test_cwl_scheduler.py exercises group404/500/timeout/malformed, group/war cooldown, new season and old report refinement, restart, war404/Retry-After, terminal/placeholder exclusion, fair limit, tenant isolation, concurrent entrypoints and SENT preservation. Schema07 is unchanged; source verification222 passed/0 skipped,78.39% on2026-10-01. The r2 matrix and its evidence below remain historical context.

Follow-up R01–R10: source verification204 passed/0 skipped,78.07% on2026-10-01. Schema07 leaves published01–06 intact; populated tests include actual XLSX and mixed pending/SENT delivery on01/03/05/06. All six independent audit reproductions remain in `test_audit_release_reproductions.py`. Exact archive/image evidence is recorded separately after packaging.

| Follow-up | Implementation / evidence |
|---|---|
| R01 | immutable source revisions, pinned delivery payload, exact facts recovery; actual cells/100 duplicates/changed roster and results/frozen rules/claim refinement |
| R02 | bounded partial-final reconciliation, explicit final partial, legacy07 repair and real populated workbook/CWL fixtures |
| R03 | independent CWLDayState/error/retry/file/freshness fields and known-war polling-error regression |
| R04/R05 | late compatible dates, monotonic lifecycle, conflict diagnostics, retained omitted attacks force PARTIAL |
| R06 | durable observed baseline plus group/day union; truncated roster and subsequent truncation regression |
| R07 | async stat-keyed bounded verification cache; changed/missing/corrupt file checks; strong uncached worker gate |
| R08/R09 |50×128-emoji summary verified in UTF-16 units; unknown-date ended persistence/file regression |
| R10 | early single ack before authorization query; same-message recovery, final labels and polling-aligned freshness |

The previous A01–A16 matrix below remains applicable;06 references describe the earlier repair, not the new head.

Replaces the 20260928 matrix and its overstated readiness/upgrade claims. No Git checkout metadata was available; release identity is the packaged file SHA manifest. Executed commands/results are in RELEASE_NOTES.md. `bash scripts/verify.sh` runs Python3.12/PostgreSQL16, fresh migrations, Alembic check, Ruff, mypy, compileall, full pytest with coverage gate75%, three populated legacy paths, dependency audits and real dump/restore. No integration skips in release verification. Production startup smoke explicitly uses fake transports, not live polling e2e.

| Audit requirement | Implementation | Executable evidence |
|---|---|---|
| A01 legacy recipient isolation | migration06, typed immutable recipient snapshot, current authorization gate | `test_populated_upgrade_recipient_repair_and_history` (01/03/05, unknown/revoked/group/SENT/DEAD/CANCELLED, FakeBot sends only authorized) |
| A02 actionable FAILED | repair migration + backward compatible worker | populated upgrade and `test_failed_legacy_report_is_actionable` (real DB report); parent/per-recipient assertions |
| A03 revoke/claim race | final gate after rendering; UUID lease, conditional completion, bounded shared revoke lock | revoke during preparation, duplicate workers, obsolete completion in `test_release_regressions.py` |
| A04 distinct normal wars | known-time conflict rejection; unique compatible missing-time reconciliation | explicit repeated opponent wars, missing-time fill, source/idempotency tests |
| A05 stale queued reminders | war/end/deadline/snapshot/supersession gate, terminal EXPIRED | five expiry cases; fresh-vs-superseded delivery test; legacy expiry in every populated upgrade |
| A06 endpoint health | independent normal/CWL attempt/success/error/freshness; discovery/report diagnostics | failure masking/recovery tests, persisted status test |
| A07 season state | group upsert independent of terminal discovery; retains history on404 | terminal discovery group refresh; own/opponent perspective tests |
| A08 malformed foreign | validate before perspective classification | malformed foreign retry test, structural validation matrix |
| A09 completeness/settings | full valid rosters, explicit final cumulative reconciliation; observed_from and legacy provenance separate | roster-vs-state and late-final tests, validation matrix, frozen-settings integration |
| A10 scheduling overlap | sole scheduled initial sync, asyncio + cross-process DB guard; independent outbox schedule | two Tracker instances guard/release test; production startup fake smoke |
| A11 Retry-After | defer long server cooldown without cap | MockTransport120 seconds and Telegram recipient retry tests |
| A12 consistent update/restore | stopped writer checkpoint, protected backup, exit-on-error no-owner restore, bounded wait, emergency rollback | `scripts/restore_drill.sh`, workbook checkpoint roundtrip, UPDATE_VPS.md; actual VPS action MANUAL |
| A13 JSON/audit/redaction | structured extras/exception scrub, role/access/settings/destination/maintenance audit | captured JSON handler traceback test, authorization/service tests |
| A14 honest UI/limits | preparation roster from members, active remaining; per-recipient report summary; bounded legacy/new pages; admin membership semantics | Telegram real-type callback/edit/error/group tests, large 15/30/50 roster and text pagination |
| A15 repair/retry | XLSX checksum/container checks; DB regeneration; SENT cannot resurrect | missing file worker recovery, corrupt file, sent repair/requeue and checkpoint tests |
| A16 durable operators/packaging | explicit host role CLI and docs; allowlist archive+manifest | archive verification script and release results; global role removal is explicit, not env deletion |
| War Room | tenant/actor/object scope, historical details, filters, global order, frozen bad reasons, state/freshness, pages/back | `test_inspection.py`, `test_telegram_release.py`; DB-state before/after assertions |
| CWL overview | season selector, own rounds, daily report readiness, participation/unknown, no normal pollution | both perspective overview tests, forged season, empty season, readonly normal-table assertions |
| Original business invariants | normal/CWL separation, >=3 eligible wars, selected-only history, formula escape, no auto-kick | domain/reliability/notification/Excel/identity/PostgreSQL suites retained |

## Boundaries, not blanket claims

Telegram has no idempotency key. A crash after acceptance before DB acknowledgement may duplicate; an in-flight accepted request cannot be revoked. Revoke completed before dispatch gate prevents send. The dispatch lock is per clan and bounded to30 seconds, never workbook rendering.

Live Supercell schema/retention/IP allowlist and live Telegram group permissions/polling/upload are MANUAL: no credentials were supplied. No malformed/missing payload becomes an invented zero. The late-final evidence policy is conservative and explicitly documented, not independently captured live API proof. Archived old rules retain `legacy_inferred` warning; viewing does not recalculate past files.

Coverage is an explicit gate, not proof of all production conditions. Startup/CLI have separate smoke checks; source-level coverage reports include them (not excluded). The second VPS bot is untouched. No production network/database operation was performed.
