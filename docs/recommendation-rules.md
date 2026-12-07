# Recommendation rules

The service does not rank players and never removes anyone. It selects the configured number (default three, valid 3–10) of latest `COMPLETE`, non-abandoned normal wars where the player has a selected `war_members` row. CWL, partial/unknown wars and not-selected wars are excluded.

For every selected war, `missed = max(expected_attacks - actual_attacks, 0)`. A real attack is bad when `(percentage <= configured_percentage AND stars <= configured_stars)` by default; `OR` is configurable. `issues = missed + bad`; a player is eligible only after at least three participating normal wars and is recommended when total issues across those three is at least the configured threshold (default 2). Reasons include each war's missed/bad contribution.
