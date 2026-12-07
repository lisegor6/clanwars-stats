import json

import pytest

from app.village.canonical import Catalogue, Definition, Requirement, Transition
from scripts.primary_research import apply_primary_research, duration_components, research_rows


def source():
    return {
        "id": "4000000",
        "rows": [
            {
                "VisualLevel": "1",
                "UpgradeResource": "Elixir",
                "UpgradeCost": "100",
                "UpgradeTimeH": "0",
                "UpgradeTimeM": "30",
                "LaboratoryLevel": "1",
            },
            {
                "VisualLevel": "2",
                "UpgradeResource": "",
                "UpgradeCost": "200",
                "UpgradeTimeH": "1",
                "UpgradeTimeM": "",
                "LaboratoryLevel": "1",
            },
            {
                "VisualLevel": "3",
                "UpgradeResource": "",
                "UpgradeCost": "",
                "UpgradeTimeH": "",
                "UpgradeTimeM": "",
                "LaboratoryLevel": "2",
            },
        ],
    }


def setup(monkeypatch, tmp_path):
    entity = source()
    monkeypatch.setattr(
        "scripts.primary_research.groups", lambda _, name: [entity] if name == "characters" else []
    )
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "files": {
                    name: {
                        "url": "https://game-assets.clashofclans.com/"
                        + "a" * 40
                        + "/logic/"
                        + name
                        + ".csv",
                        "csv_sha256": "b" * 64,
                    }
                    for name in ("characters", "spells")
                }
            }
        )
    )
    lab = Definition(
        "1000007",
        1000007,
        "home",
        "buildings",
        "army-building",
        "Lab",
        "level",
        ((1, 1), (2, 1)),
        (
            Transition(1, 1, (("elixir", 0),), 0, None),
            Transition(2, 2, (("elixir", 100),), 1, "builders"),
        ),
        ("synthetic",),
    )
    troop = Definition(
        "4000000",
        4000000,
        "home",
        "units",
        "troop",
        "Synthetic",
        "level",
        ((1, 1), (2, 1)),
        tuple(
            Transition(
                target,
                1 if target < 3 else 2,
                (("elixir", 0 if target == 1 else 999),),
                0 if target == 1 else 99,
                None if target == 1 else "lab",
                (Requirement("1000007", 1 if target < 3 else 2),),
            )
            for target in (1, 2, 3)
        ),
        ("synthetic",),
    )
    return Catalogue("synthetic", (lab, troop), (("home", 2, False),)), entity


def test_next_level_price_uses_previous_row_but_cap_uses_current(monkeypatch, tmp_path):
    draft, _ = setup(monkeypatch, tmp_path)
    result, changed = apply_primary_research(draft, tmp_path)
    assert changed == ("4000000",)
    initial, second, third = result.definitions[1].transitions
    assert initial == draft.definitions[1].transitions[0]
    assert second.resources == (("elixir", 100),) and second.seconds == 1800
    assert third.resources == (("elixir", 200),) and third.seconds == 3600
    assert third.requirements[0].target == 2
    assert result.definitions[1].issues == ()
    assert result.coverage == draft.coverage


def test_missing_final_next_upgrade_is_not_counted_as_an_extra_level():
    rows = research_rows(source(), "VisualLevel")
    assert set(rows) == {1, 2, 3}
    assert rows[3]["resources"] is None and rows[3]["seconds"] is None


def test_missing_price_does_not_use_current_row_or_old_catalogue(monkeypatch, tmp_path):
    draft, entity = setup(monkeypatch, tmp_path)
    entity["rows"][0]["UpgradeCost"] = ""
    result, _ = apply_primary_research(draft, tmp_path)
    assert result.definitions[1].transitions[1].resources is None


def test_changed_target_lab_requirement_is_visible(monkeypatch, tmp_path):
    draft, entity = setup(monkeypatch, tmp_path)
    entity["rows"][1]["LaboratoryLevel"] = "2"
    result, _ = apply_primary_research(draft, tmp_path)
    assert result.definitions[1].issues


def test_missing_source_level_rejects_positional_shift(monkeypatch, tmp_path):
    draft, entity = setup(monkeypatch, tmp_path)
    entity["rows"][1]["VisualLevel"] = "4"
    with pytest.raises(ValueError, match="mismatch"):
        apply_primary_research(draft, tmp_path)


@pytest.mark.parametrize(
    "row,expected",
    [
        ({"UpgradeTimeH": "1", "UpgradeTimeM": ""}, 3600),
        ({"UpgradeTimeH": "", "UpgradeTimeM": "1"}, 60),
        ({"UpgradeTimeH": "0", "UpgradeTimeM": ""}, 0),
        ({"UpgradeTimeH": "", "UpgradeTimeM": ""}, None),
        ({"UpgradeTimeH": "bad", "UpgradeTimeM": "1"}, None),
    ],
)
def test_optional_components_do_not_inherit_previous_minutes(row, expected):
    assert duration_components(row) == expected


def test_builder_research_resource_is_not_home_elixir():
    entity = source()
    entity["rows"][0].update(VillageType="1", UpgradeResource="Elixir2")
    assert research_rows(entity, "VisualLevel")[1]["resources"] == (("builder_elixir", 100),)


def test_duplicate_level_is_rejected():
    entity = source()
    entity["rows"][1]["VisualLevel"] = "1"
    with pytest.raises(ValueError, match="Ambiguous"):
        research_rows(entity, "VisualLevel")
