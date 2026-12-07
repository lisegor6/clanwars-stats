"""Exhaustive, checksum-verified primary ID classification for level-only scope.

Unknown active IDs fail closed. Exclusions are exact source fields or a reviewed
ID/name pair, not prefix guessing or absence from the publisher feed.
"""

from pathlib import Path

from app.village.canonical import Catalogue
from scripts.inspect_game_logic import groups
from scripts.primary_buildings import natural_cell

BUILDING_EXCLUSIONS = {
    1000022: "Barbarian King Altar",
    1000025: "Archer Queen Altar",
    1000030: "Grand Warden Altar",
    1000066: "Royal Champion Altar",
    1000016: "Communications mast",
    1000017: "Goblin Hall",
    1000018: "Goblin Hut",
    1000060: "Tutorial Cannon",
    1000061: "Goblin Castle",
    1000062: "Foreboding Cave",
    1000069: "Goblin Boss TH",
    1000073: "TroopCage",
    1000074: "DragonLair",
    1000075: "SpellCage",
    1000076: "PEKKAs Playhouse",
    1000083: "Sour Elixir Cauldron",
    1000090: "PetCage",
    1000091: "DefenseTroopCage",
    1000092: "DirectHeroChallengeMainBuilding",
    1000098: "GenericSpellCage",
    1000099: "GenericTroopCage",
    1000100: "DefenseGenericTroopCage",
    1000101: "DirectHeroChallengeGenericMainBuilding",
    1000103: "Town Hall 18 Teaser",
    1000104: "Town Hall 17 Upgrading",
    1000087: "Unused2",
    1000088: "Unused3",
    1000094: "Unused4",
    1000095: "Unused5",
    1000096: "Unused6",
}
TRAP_EXCLUSIONS = {
    12000003: "Halloweenbomb",
    12000004: "Slowbomb",
    12000007: "SantaTrap",
    12000009: "FreezeBomb",
    12000012: "AirTrap2",
    12000015: "ShrinkTrap",
    12000017: "ShrinkTrap_SinglePlayer",
    12000018: "FreezeTrap_SinglePlayer",
    12000019: "Ghost Trap",
}
CHARACTER_EXCLUSIONS = {4000145: "Mega COOKIE", 4000189: "UnusedSiegePrototype"}
SPELL_EXCLUSIONS = {26000022: "Birthday2017"}


def inventory(catalogue: Catalogue, snapshot: Path, feed: dict) -> tuple[dict, ...]:
    catalogue.validate()
    represented = {d.data_id for d in catalogue.definitions}
    entries = []
    exceptions = {
        "buildings": BUILDING_EXCLUSIONS,
        "traps": TRAP_EXCLUSIONS,
        "characters": CHARACTER_EXCLUSIONS,
        "spells": SPELL_EXCLUSIONS,
    }
    for table in ("buildings", "characters", "spells", "traps", "heroes", "pets", "guardians"):
        for entity in groups(snapshot, table):
            first = entity["rows"][0]
            if not entity["id"]:
                if table not in {"heroes", "pets", "guardians"}:
                    raise ValueError("Unbound primary entity ID")
                if first.get("Deprecated") == "TRUE" or first.get("IsSecondaryTroop") == "TRUE":
                    entries.append(
                        {
                            "table": table,
                            "id": None,
                            "name": entity["name"],
                            "reason": "explicit_deprecated_or_secondary_companion",
                        }
                    )
                    continue
                matches = [
                    item["_id"]
                    for item in feed.get(table, [])
                    if item.get("TID", {}).get("name") == first.get("TID")
                ]
                if len(matches) != 1 or type(matches[0]) is not int:
                    raise ValueError("Unbound or ambiguous companion TID")
                identifier = matches[0]
            else:
                identifier = int(entity["id"])
            if identifier in represented:
                reason = "represented_canonical_export_id"
            elif exceptions.get(table, {}).get(identifier) == entity["name"]:
                reason = "reviewed_non_upgradeable_campaign_event_or_prototype"
            elif table in {"characters", "spells"}:
                if first.get("DisableProduction") == "TRUE":
                    reason = "disabled_production_or_secondary_combat_entity"
                elif first.get("EnabledBySuperLicence") == "TRUE":
                    reason = "super_licence_derived_from_ordinary_troop_not_independent_upgrade"
                elif (
                    scale := natural_cell(first.get("UpgradeLevelByTH"))
                ) is not None and scale > 0:
                    reason = "hall_scaled_entity_not_independent_upgrade"
                elif not first.get("ProductionBuilding"):
                    reason = "not_an_independently_produced_research_entity"
                else:
                    raise ValueError(f"Unreviewed active primary ID: {table}/{identifier}")
            else:
                raise ValueError(f"Unreviewed primary ID: {table}/{identifier}")
            entries.append(
                {"table": table, "id": identifier, "name": entity["name"], "reason": reason}
            )
    return tuple(entries)
