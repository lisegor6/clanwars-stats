"""Cross-village evidence via persisted import and real owner-gated facade."""

from test_village_ingestion import ACTOR, NOW, accept, sample

from app.village.canonical import Catalogue, Definition, Transition
from app.village.facade import VillageFacade

pytest_plugins = ("test_village_ingestion",)


def catalogue():
    hall = Definition(
        "hall",
        1000001,
        "home",
        "buildings",
        "hall",
        "Synthetic hall",
        "level",
        ((10, 1),),
        (Transition(10, 10, (), 0, None, kind="unlock"),),
        ("synthetic",),
    )
    hut = Definition(
        "1000064",
        1000064,
        "home",
        "buildings",
        "builders",
        "Synthetic hut",
        "level",
        ((10, 1),),
        (Transition(1, 10, (), 0, None, kind="unlock"),),
        ("synthetic",),
        mechanic="bob_hut",
    )
    bob = Definition(
        "1000065",
        1000065,
        "builder",
        "buildings2",
        "builders",
        "Synthetic control",
        "level",
        ((9, 1),),
        (Transition(1, 9, (), 0, None),)
        + tuple(Transition(i, 9, (), 0, None, kind="objective") for i in range(2, 6)),
        ("synthetic",),
        mechanic="bob",
    )
    return Catalogue("synthetic-cross-v4", (hall, hut, bob), (("home", 10, True),))


def data(control):
    return sample(
        at=NOW,
        buildings=[{"data": 1000001, "lvl": 10}],
        buildings2=[{"data": 1000034, "lvl": 9}, {"data": 1000065, "lvl": control}],
        heroes=[],
        units=[],
        siege_machines=[],
        traps=[],
        spells=[],
        pets=[],
        helpers=[],
    )


async def test_matching_one_export_supplies_cross_village_condition_without_inventing_completed_hut(
    workflow,
):
    imports, account, _ = workflow
    imports.catalogue = catalogue()
    await accept(imports, account, data(5))
    async with VillageFacade(imports.ownership, imports.catalogue).view(
        ACTOR, account.link_id, account.generation, "home"
    ) as view:
        assert not view.projection.issues
        assert view.exact_percent == "90.90%" and view.full is False
        assert dict(view.projection.completed).get("1000064:1", 0) == 0
        assert not hasattr(view, "forecast")


async def test_external_worker_conflict_does_not_change_observed_home_level_percent(
    workflow,
):
    imports, account, _ = workflow
    imports.catalogue = catalogue()
    await accept(imports, account, data(5))
    await accept(imports, account, data(4))
    async with VillageFacade(imports.ownership, imports.catalogue).view(
        ACTOR, account.link_id, account.generation, "home"
    ) as view:
        # Worker eligibility/ETA was removed by the owner. A conflict only in
        # Builder cannot change consistently observed Home building levels.
        assert view.exact_percent == "90.90%"
        assert not view.projection.issues
        assert not hasattr(view, "forecast")
