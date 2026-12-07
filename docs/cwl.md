# CWL behaviour

Release20261002-levels-r3 accepts both legacy monthly `YYYY-MM` and valid
calendar-date `YYYY-MM-DD` season identifiers. The dated format was observed
on the production Supercell leaguegroup endpoint on 2026-10-02. The complete
API identifier is stored verbatim, never truncated to a month: separate dated
seasons must not merge discovery jobs, reports or clan perspectives. Invalid
calendar dates remain rejected. Schema14 and historical identities are unchanged.

Release20261001-r3 fixes S01 without changing schema07. Each scheduled `sync_all` finishes normal sync for all enabled clans, then performs a CWL pass for each clan. The group discovery/upsert and persisted-job processing are separate: a finally path processes saved jobs even if group lookup returns404, fails, is malformed, or is skipped under its own cooldown. Missing group404 is recorded as group availability, not proof that a saved war is unavailable.

The saved-job pass first expires ALL outstanding rows of that clan whose deadline elapsed or whose24-attempt budget was exhausted, regardless of season or next_attempt_at. It records OWN_FINAL_PARTIAL/reason without API calls. This sweep does not consume the network batch budget. It then requests at most8 due tags, ranked round-robin across seasons by least recent season progress, then oldest job progress/id. The ordering uses persisted timestamps, so restart does not reset fairness. Every clan gets its own bounded batch; requests within a clan remain sequential. COMPLETE, FOREIGN, FINAL_PARTIAL and placeholders are excluded.

Every request uses that row's own season/round/tag. Own-war ingestion never assigns a group state from another season or refreshes the group's observation timestamp. An absent historical group record remains unknown until actually observed. Existing schema07 jobs are picked up automatically; no migration/requeue command is required. A per-clan session advisory lock additionally serializes overlapping reconciliation calls; the existing global process/DB sync guard remains.

Before requesting a due tag, its attempt/progress and a two-minute crash-recovery reservation are committed. Ordinary outcomes replace that reservation with the existing active/final backoff. War404 is a war failure: retain all known facts, record the category/history and retry within the remaining final budget. Server Retry-After is retained even if it exceeds the ordinary exponential backoff; an expired final budget still terminates without another request. Group cooldown and war cooldown are independent. A restart reads the same saved deadlines. Expiration occurs on the next scheduled pass while the bot is running; it cannot execute while the process is stopped.

S01 evidence: tests/test_audit_cwl_scheduler.py retains the two independent reproductions; tests/test_cwl_scheduler.py drives sync_all and deliver_outbox through group404/500/timeout/malformed cases, new season/old day refinement, cooldown/restart/expiry, mixed-season fairness, tenant isolation and concurrent passes. UI remains read-only, and saved SENT recipient payloads are unchanged by CWL recovery.

Release20260930-r2 adds bounded final reconciliation, immutable daily source revisions, independent error DTOs and durable observed baseline provenance. See [report-revisions.md](report-revisions.md). Game end is not ingestion completion; provisional files never terminate a recoverable day.

League group updates stored season/state/round metadata on each valid response, independently of terminal war discovery. Real tags are structurally validated before perspective classification. Foreign discoveries persist terminal FOREIGN but create no foreign war/member/attack/report rows. Identity `(clan_id, war_tag)` isolates tracked opponents. Group404 retains prior history, never fabricates season end.

CWL creates no missed-attack alerts, no normal `player_war_statistics`, no recommendations, and no normal-war report. The round count is taken from the group response, not assumed to be seven.

Authorized `/cwl` is the only Telegram exception: on-demand read-only persisted overview, never scheduled messages or aggregate workbook. See inspection.md. Report errors and missing/corrupt files are visible separately from API failures. Placeholder rounds are not failures.
