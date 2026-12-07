# Data model

All timestamps are UTC. Every clan-owned query is scoped by `clan_id`.

* `clans`: tag, name, timezone, enabled and JSON settings.
* `admin_users` and `clan_admins`: Telegram numeric identity and many-to-many access.
* `players`: stable global `player_tag`; names are only a current cache.
* `wars`: normal-war composite identity, lifecycle, expected attacks, completeness and final raw snapshot.
* `war_members`: immutable-per-war participant snapshots (`player_tag`, name, TH, map position); selected rows alone count as participation.
* `attacks`: unique `(war_id, attacker_tag, attack_order)`, raw payload, result and TH snapshot.
* `player_war_statistics`: deterministic derived per-member metrics for one normal war.
* `notifications`: unique war/threshold reservation and delivery status.
* `outbox_messages` and `outbox_deliveries`: durable side-effect intent plus independent per-recipient retry/SENT state.
* `excel_reports`: unique war/report type path, checksum and delivery state.
* `api_snapshots`: deduplicated meaningful raw payloads for audit/rebuild.
* `cwl_seasons`, `cwl_wars`, `cwl_war_members`, `cwl_attacks`: a separate CWL domain; it never joins normal analytics.

The ordered Alembic revisions are the schema authority; the application never calls `Base.metadata.create_all()`.
