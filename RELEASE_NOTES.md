# ClanWars Stats — 20261004-attention / schema 20261002_14

Private on-demand «Что требует внимания» dashboard, first in the main menu
and available through /attention. Filters: All / Urgent / Wars / Delivery / Data;
five items per page, direct detail buttons, refresh and universal Home navigation.
Fresh complete wars with unused attacks and <=6h remaining are urgent. Uncertain
or expired active snapshots are data warnings, never precise missed-attack claims.
Report delivery errors and waiting >15min are shown without retrying delivery.
Missing/incomplete or >7-day-old building/trap exports and profile sync problems
are shown only to the currently linked account owner. API freshness never replaces
the export date. Current active clan permissions are reapplied on every request.
The dashboard uses a read-only DB transaction; no game polling, analytics changes,
report generation or notifications are triggered. No schema/war-calculation changes.
Large scopes are bounded to 200 clans/accounts with an explicit incomplete notice.
Static checks and read-only deployment preflight; test suites not run.

# Previous: 20261003-levels-r4-ui / schema 20261002_14

Presentation-only redesign: escaped HTML headings and field labels, readable
dates, human status labels, grouped war/report/status screens and a compact
village overview. Full provenance remains paginated under Data/API.
Every interactive reply, dialog/error and card/document keyboard has a unique
Home button. A priority navigation router lets admins and personal-only users
leave any FSM input via Home or /menu without treating the command as a token.
Military/personal access checks, signed actions, calculation inputs, migrations,
outbox payloads and automatic deliveries remain unchanged. CWL dated IDs retained.
Static formatting/syntax checks only; no test suites run for this release.

# Previous: 20261002-levels-r3 / schema 20261002_14

Targeted CWL compatibility fix: accept valid YYYY-MM-DD season IDs returned
by the real API, retaining support for YYYY-MM. Keep the full season identity;
do not combine dated seasons or rewrite historical rows. Impossible calendar
dates remain invalid. No migrations or village progress changes.
Test suites were not run for this release, as requested by the user.

# Previous: 20261002-levels-r2 / schema 20261002_14

L01: ordinary TH/BH promotion outside the current hall denominator preserves
completed current scope only when any same-building branch activity is resolved.
L02: physical maxed excludes consumed ingredients and weapon/gear/SC duplicate
states; modules are independent components, seasonal projections remain separate.
Versioned summaries retain strict invariants. Ambiguous old building maxed is
unknown, never silently clamped, and does not break monthly reading.
L03: durable versioned API memory survives absent halls/villages/collections.
Additive migration14 reconstructs separate history points and memory from actual
archived evidence in one streamed pass; original source facts stay append-only.
No new game events or notifications are generated. Every poll uses keyed memory.
Owner exclusions and military business rules remain unchanged.

Historical levels release notes follow; their old schema applies only to that release.

# ClanWars Stats — 20261002-levels / schema 20261001_13

Private «Прокачка»: verified multi-account ownership, persistent preview/confirm
export import, level/max progress per current TH/BH, copy weighting, categories,
offline PNG cards, monthly completed-upgrade and TH/BH history, separate official
API level observations and bounded background catch-up. Prices, ETA, discounts,
builder capacities, equipment and helpers are excluded by the owner's updated
requirements. Raw observations and archived preferences are preserved.

The packaged level-only catalogue has217 definitions. All505 rows of the pinned
primary building/character/spell/trap/hero/pet/guardian inventory are represented
or explicitly classified; prototypes, combat secondary forms, super-licence
derived units, hall-scaled events and helper/equipment categories do not become
independent permanent upgrades. Exact ID/name exclusions are documented in the
reproducible inventory script. Primary source timestamp:2026-09-08; this is a
versioned snapshot, not an indefinite guarantee of the latest balance.

Five typed consumption recipes retain ingredient history without reconstructing
already-consumed physical copies. Reordered data is deterministic. Unknown IDs,
missing sections, impossible counts and conflicting data do not certify full.
Seasonal crafted data remains separate, with explicit phase uncertainty.

Migrations01–07/military fixes and the previous r3 archive are preserved. Enable
`VILLAGE_PROGRESS_ENABLED=true` in this bot's own env. See UPDATE_VPS.md for a
stopped-writer backup, verified restore, migration and switching only ClanWars.
No production VPS, second bot, real Telegram or authenticated Supercell API was
accessed. Live tokens/IP permissions must be checked on the user's deployment.

Final tests, image/extracted-archive and restore results are recorded in the
external verification receipt. Historical r3 release notes follow.

# ClanWars Stats — release 20261001-r3

Schema remains `20260930_07`. Published migrations01–07 are unchanged (verified against the r2 manifest). This release closes S01/P2 from the independent r2 audit. No Git revision is available; archive SHA and manifest identify the release.

## Changed behaviour

Persisted CWL jobs are processed even if league group lookup returns404, fails, is malformed, or is skipped under a group cooldown. The pass covers every saved season. It first expires elapsed deadlines/exhausted attempt budgets without network calls, then selects up to8 due tags per clan in a fair persisted season/job order. Each request uses its saved season/round/tag and preserves the last observed group state/freshness. War errors retain their own backoff/Retry-After and final budget; restart preserves scheduling. Per-clan serialization supplements the existing global sync guard.

Schema07 stuck jobs need no manual requeue or new migration. The previous R01–R10 report revisions, read-only War Room/CWL views, access/revoke/claim/expiry protections, normal/CWL separation and no automatic resend to SENT recipients are retained. Full policies are in docs/cwl.md and docs/report-revisions.md.

## Executed source checks — 2026-10-01

`scripts/verify.sh`: **222 passed,0 skipped**, coverage **78.39%**, Python3.12.14/PostgreSQL16. The75% gate and coverage scope are unchanged. The original204 tests remain; added18 cases include both independent scheduler reproductions and public sync_all/deliver_outbox coverage.

The new cases exercise group404/500/timeout/malformed, group/war cooldown, new season with old expiry/refinement, war404/Retry-After, restart, terminal/placeholder exclusion, mixed-season fair batches, tenant isolation, concurrent workers, group-state preservation and unchanged SENT payloads. They use disposable PostgreSQL and fake clients; no real Telegram/Supercell requests.

Fresh and populated upgrades01/03/05/06→07, repeated upgrade, Alembic check, Ruff lint/format, mypy35 modules, compileall, real pg_dump/pg_restore sample/count drill and existing workbook checkpoint tests PASS. Runtime/dev lock and installed-environment dependency audits report no known vulnerabilities; this is not an OS-image CVE audit.

Source log: outputs/verification-source-20261001-r3.log (outside the bundle). Exact archive rerun, production image and fake startup results are recorded in the final external receipt after packaging.

## Release and operational limits

The allowlist archive excludes env/secrets/reports/dumps/caches and contains a SHA manifest. Checker verifies inventory/hashes/paths/links/special files and bounded secret patterns. Final handoff requires testing the extracted archive, its production build/fake startup, and an unchanged manifest afterward.

Production startup smoke substitutes DB/Telegram/Clash transports, scheduler, dispatcher and handler registration; it tests orchestration/readiness, not live end-to-end service. Real credentials/IP access, polling/uploads/group permissions and Supercell retention/schema remain MANUAL. No VPS, production database/volume or second bot was accessed.

Use UPDATE_VPS.md with the actual existing Compose project/volumes, stopped ClanWars writers and a consistent DB plus full reports-volume checkpoint. History has no automatic GC. Telegram remains at-least-once across acceptance-before-commit crashes; no exactly-once promise is introduced.
