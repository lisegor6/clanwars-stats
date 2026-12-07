## 2026-10-03 — levels-r4-ui, schema14 unchanged

- Unified escaped HTML headings, spaced sections, readable timestamps and status labels.
- Compact village overview; complete provenance preserved in paginated Data/API.
- Universal Home button on all interactive replies, dialogs, files/cards and error screens.
- Home and /menu handled before FSM input; transient input cleared, no automatic save.
- Personal-only users can return home without obtaining military/admin access.
- Scheduled/outbox delivery payloads and all persisted game calculations unchanged.
- UI regression cases added but not run; formatting and syntax checks only.

## 2026-10-02 — level-only private village progress

### levels-r3 / schema20261002_14 unchanged

- Accept valid dated CWL season identifiers from the live API alongside legacy monthly IDs.
- Preserve the complete identifier and tenant isolation; reject impossible calendar dates.
- No catalogue, village, queue, migration or historical identity changes.
- Regression cases added but not run, per the user's no-tests instruction.

### levels-r2 / schema20261002_14

- Preserve current hall progress during proven TH/BH promotion; unresolved branch activity remains unknown.
- Count physical maxed only, retain consumed history and handle unprovable archived building counts explicitly.
- Persist API high-water independently of actual partial observations and reconstruct historical duplicate protection via additive migration14.
- Preserve raw facts, scope exclusions, military services and previous archives.

- Implemented current/max-at-hall progress; copy weighting and completed levels only.
- Removed price/ETA/discount/worker-capacity engines and their personal UI/FSM.
- Excluded helpers and equipment without deleting raw imports or archived settings.
- Added reviewed217-definition, SHA-pinned offline catalogue and505-row source inventory.
- Added consumed-building recipes/history, explicit uncertainty and private read-only cards.
- Preserved verification/revoke/isolation, export/API histories, migration/restore support,
  military services and the immutable r3 archive.

# Changes

## Unreleased village UI/profile/forecast / schema 20261001_11

- Private saved-snapshot chooser; selected cards do not incorporate a newer API state.
  Text navigation edits bot-owned messages with bounded error handling.
- Explicit button draft/save for builder counts and timezone; unknown stays unknown.
  Legacy advanced JSON remains supported with duplicate-key/nesting rejection.
- Separate bounded official player adapter and persistent low-priority profile queue:
  immutable facts, cooldown/backoff/circuit, lease/nonce/generation and unlink gates.
  Official schema supplied by the user; no real API/Telegram calls claimed.
- Pure canonical-input forecast with scoped per-step integer discounts, currencies,
  payment uncertainty, active work, critical-path/workload lower bounds and checked
  feasible scheduling. Not a full game adapter or an approved runtime catalogue.
- Additive11 migration after preserved10; deterministic restore includes profile
  facts/state/jobs/budget and recovered default-ID writes. Production archive pending.

## Unreleased village ingestion / schema 20261001_09

- F01: normalize payment currencies by village before creating mandatory/alternative
  vectors; incompatible currencies remain unknown, not free.
- F02: full-content snapshot manifestv2 identity, atomic verified staging publication,
  collision checks and legacyv1 read compatibility; old evidence is not rewritten.
- F03: strict literal boolean trust gates, including private actor flags.
- Owner-gated persistent export preview/confirm, atomic observations/projections/change
  intervals, idempotent retry, stale/unknown-time handling and equipment preservation.
- Read-only calendar history with timezone/DST bounds and uncertain cross-month
  intervals. Section changes are not canonical completed-upgrade counts.
- Additive09 migration and populated07→08→09/full-row restore/default-ID write checks.
  No new production archive or personal Telegram UI; approved catalogue, canonical
  monthly milestones/hall episodes, renderer and player sync are still unfinished.

## Unreleased village foundation / schema 20261001_08

- Isolated personal users/accounts/archived links; PostgreSQL active-owner uniqueness,
  ephemeral verification flows, durable actor/tag rate limits, private disclosure gate
  and actor/account/generation-bound HMAC callbacks. No military role or data changes.
- Candidate verification adapter (not enabled in Telegram/startup), strict positive
  proof, sanitized failures and no token persistence/cache/retry.
- Bounded parser of observed in-game export fields for both villages, count/reorder
  normalization and explicit unknown IDs/details. Parser is not a full import workflow.
- Catalogue research/provenance and actual implementation gap list. Calculators,
  persistent game history, personal UI/cards/player scheduler remain unimplemented.
- No new production archive; published r3 and migrations01–07 are preserved.
- VP01/VP02: reject oversized JSON integers before conversion and validate Unicode
  in keys as well as values; preserve useful import errors and valid emoji/Cyrillic.
- VP03: deterministic isolated restore seed with archived preferences and transferred
  ownership; compare full rows of every table and check restored access/uniqueness.
- CF01–CF03: source-specific supercharge normalization, pinned public snapshots,
  offline evidence and official mechanics ledger; seed sequences and default-ID
  post-restore writes checked in a separate disposable copy.
- Independent milestone progress/base-cost/DAG queue primitives, synthetic tests only;
  not connected to live catalogue, personal UI or game history. Equipment scope
  exclusion is versioned and does not remove source observations.

## 20261001-r3 / schema 20260930_07 (unchanged)

- S01: saved CWL jobs run independently of group availability/cooldown and current season. Expiration sweeps every saved season before bounded network work.
- Fair season scheduling, persisted attempt reservation and per-clan DB serialization; own-war outcomes preserve observed group state/freshness.
- Both independent scheduler regressions plus public-entrypoint coverage for failures, cooldowns, restart, mixed seasons/clans, concurrent passes and report/SENT preservation.
- No new migration; published01–07 and report revision/delivery architecture are unchanged.

## 20260930-r2 / schema 20260930_07

- Deterministic source revisions, immutable report files and retained facts for recovery of claimed historical versions. Pending recipients use current facts; SENT recipients never requeue automatically.
- Bounded partial-final CWL reconciliation and legacy terminal repair; independent errors, late timestamps, monotonic lifecycle and union of observed season participants.
- Asynchronous stat-keyed integrity cache, early single callback acknowledgement, bounded reminder summary and unknown-date filenames.
- Real workbook populated upgrades 01/03/05/06, refinement during claim/recovery, duplicate snapshots and frozen-rule regressions.

## 20260930 / schema 20260930_06

- Repair legacy recipient provenance/access and FAILED state; expire unverifiable old reminders, preserve terminal history.
- Claim tokens/leases and final authorization/expiry gate after report preparation; revoke/destination changes share a bounded dispatch lock.
- Separate explicit normal-war identities; compatible missing-time reconciliation only; old abandoned snapshots retained.
- Strict payload/roster validation and independent lifecycle/completeness; final cumulative counters can prove late completeness.
- Independent normal/CWL health/deadlines, CWL group-state refresh, report-error diagnostics, process/database sync guard, real polling heartbeat.
- Read-only War Room and CWL season overview with pagination, actor/tenant authorization, historical details and unknown/partial/stale labels.
- File checksum/workbook integrity, honest recipient delivery summary, safe retry semantics, JSON secret redaction/audit, explicit operator-role CLI.
- Protected stopped-writer checkpoint, bounded disposable restore and emergency-backed rollback instructions.
