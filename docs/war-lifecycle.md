# War lifecycle

`NOT_FOUND -> PREPARATION -> IN_WAR -> ENDED -> REPORT_GENERATED` is represented by API-compatible stored states `notInWar`, `preparation`, `inWar`, and `warEnded`, plus report metadata.

Valid responses store deterministic identity, historical roster/attacks and deduplicated raw snapshots. Full valid preparation roster starts COMPLETE; partial preparation stays PARTIAL. Late full final data can prove completeness only by reconciling explicit cumulative counters on both sides, with all identity times. See api-contract.md. Finalization commits analytics/report metadata/outbox intent before delivery.

If the API changes from an observed active war directly to `notInWar`, the old war is marked `PARTIAL` and `abandoned_at` is recorded. It is excluded from recommendations and is not transformed into a zero-attack result. Existing final report jobs remain deliverable even after the API no longer returns the war.

Reminder thresholds use crossing semantics: an intent exists only when the previously persisted remaining time was above a threshold and the current value is at or below it. A war first discovered late has no previous value, so it receives no historical 24h/18h/12h/6h reminders.

At dispatch, reminders require the same latest stored snapshot, active non-abandoned war, unelapsed endTime and a maximum 120-second delivery window. Outdated reminders are terminal EXPIRED; they are never rebuilt by viewing or manual report retry. Normal final reports have no war-end expiry.

Claims have UUID ownership and a two-minute lease. A short per-clan advisory lock shared with revoke/destination changes spans final authorization through a <=30-second Telegram call, never Excel rendering. A completed revoke before gate prevents send; an already in-flight accepted Telegram request cannot be withdrawn. Conditional completion cannot overwrite cancelled or replaced claims. Crash after Telegram acceptance but before DB acknowledgement remains at-least-once.
