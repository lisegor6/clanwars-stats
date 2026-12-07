# Clash of Clans API contract

Implemented contract, reviewed 2026-09-30. The official [developer portal](https://developer.clashofclans.com/) is authoritative, but its authenticated schema was not accessible in this verification environment. No live key was used. Fixtures are synthetic, not captured responses; field names/retention guarantees require a manual real-key contract check. API v1 URL-encodes tags: `#ABC` becomes `%23ABC`.

## Authentication, limits, and errors

Every request sends `Authorization: Bearer <COC_API_TOKEN>`. This is a Supercell Developer Portal API key, not a player-account verification code. A key is created in the portal with the public egress IP address of the VPS allowed; use a stable public IP and update/recreate the key if it changes. Keys are secret environment variables and must never be committed, logged, or sent to Telegram.

The official reference documents `429` as throttling but does not publish a numeric request-per-second quota. The client therefore centralizes requests, performs no per-player polling, limits concurrent calls, observes `Retry-After` when available, and retries transient `429`, `500`, and `503` responses with bounded exponential backoff. `403` means invalid/unapproved key, `404` can mean no accessible resource, and an API failure is never interpreted as zero attacks or a finished war.

## Endpoints used

| Endpoint | Method | Purpose and fields used | Local persistence / limitation |
|---|---|---|---|
| `/clans/{clanTag}` | GET | Validate a clan; `tag`, `name`, `warLeague`, `members`. | `clans.clan_tag`, `clan_name`; raw validation snapshot is not required. |
| `/clans/{clanTag}/members` | GET | Current roster only; `items[].tag`, `name`, `townHallLevel`, `warPreference`. | Optional `players` cache. Never used to reconstruct historical participation. |
| `/clans/{clanTag}/currentwar` | GET | Normal war lifecycle: `state`, `teamSize`, `attacksPerMember`, `preparationStartTime`, `startTime`, `endTime`, `clan`, `opponent`; each side has `members[]` with `tag`, `name`, `townhallLevel`, `mapPosition`, `attacks[]`; attacks contain `attackerTag`, `defenderTag`, `stars`, `destructionPercentage`, `order`, `duration`. | Normal-war snapshots, roster snapshots, and attacks. Detailed attacks are exposed only for the current/recent war; capture during tracking. |
| `/clans/{clanTag}/warlog` | GET | Optional summary history: `items[].result`, `teamSize`, `endTime`, `clan`, `opponent`. | Never used to fabricate detailed attacks or member participation. May be unavailable when a clan's war log is private. |
| `/clans/{clanTag}/currentwar/leaguegroup` | GET | Detect current CWL: `state`, `season`, `clans[]`, `rounds[].warTags[]`. | CWL season/round discovery only. Empty placeholder tags (`#0`) are ignored. |
| `/clanwarleagues/wars/{warTag}` | GET | CWL war data: `state`, `teamSize`, `attacksPerMember`, times, and `clan` / `opponent` member+attack arrays in the same war shape. | `cwl_wars`, member and attack snapshots, and a separate report. The queried `warTag` is the stable CWL identity. |

All endpoints are read-only JSON endpoints. Standard API failures are structured with `reason`, `message`, `type`, and optionally `detail`.

## Identity and ordering decisions

The normal `currentwar` response does **not** provide a documented stable normal-war tag/ID. This project derives `external_war_id` as SHA-256 of normalized own clan tag, opponent tag, preparation-start time, start time, and team size. It is persisted under a unique constraint. That identity is deterministic and survives polling/restarts.

The documented attack object provides an `order`, not an attack timestamp. Attacks are sorted by `order`; it is stored as `attack_order`. `Attack 1` and `Attack 2` in reports mean the first and second actual attack by that ordering. A missing first positional slot is represented as an empty cell, never a synthetic zero-percent attack.

`attacksPerMember` is persisted for each war as `expected_attacks` (with a defensive default of two only when the field is absent in an otherwise valid response). The value is never hard-coded in analytics.

## Historical-data boundary

War log summaries cannot safely recreate members/attacks. COMPLETE requires structurally valid full rosters, unique identities/positions/orders and valid numeric/time fields; preparation alone is insufficient. Late observation defaults to PARTIAL. A full final payload can recover completeness only when both explicit cumulative side `attacks` counters account for every member attack and all identity times exist. Missing counters/roster never prove zero. This is conservative implemented evidence policy, not independently verified Supercell historical retention. `observed_from` remains separate. Browsing never rewrites historical preferences/settings; migration marks inferred legacy rules `legacy_inferred`.

Explicit conflicting preparation/start/end times never reconcile. Missing times may fill one uniquely compatible active identity within a bounded observation window; stored identity stays unchanged. A new conflicting war abandons the old partial row without deleting roster/attacks.

Retry-After <=30 seconds is respected exactly; longer waits become durable endpoint/discovery deadlines. Normal and CWL group health are independent; discovery/report errors are displayed separately.
