from app.domain import (
    AnalyticsSettings,
    AttackInput,
    BadAttackOperator,
    ParticipatingWar,
    calculate_war_statistics,
    is_bad_attack,
    make_recommendation,
)


def attack(percent=100, stars=3, order=1):
    return AttackInput(order, stars, percent, 16)


def test_selected_zero_one_two_attacks():
    assert calculate_war_statistics([], 2, AnalyticsSettings()).missed_attacks == 2
    assert calculate_war_statistics([attack()], 2, AnalyticsSettings()).missed_attacks == 1
    assert (
        calculate_war_statistics(
            [attack(order=2), attack(order=1)], 2, AnalyticsSettings()
        ).missed_attacks
        == 0
    )


def test_bad_attack_boundaries_and_operators():
    settings = AnalyticsSettings(50, 1, BadAttackOperator.AND)
    assert is_bad_attack(attack(50, 1), settings)
    assert not is_bad_attack(attack(51, 1), settings)
    assert not is_bad_attack(attack(50, 2), settings)
    assert is_bad_attack(attack(50, 2), AnalyticsSettings(50, 1, BadAttackOperator.OR))
    assert is_bad_attack(attack(51, 1), AnalyticsSettings(50, 1, BadAttackOperator.OR))
    assert not is_bad_attack(attack(51, 2), AnalyticsSettings(50, 1, BadAttackOperator.OR))


def test_explicit_recommendation_case():
    wars = [
        ParticipatingWar(1, 1, 0, 0),
        ParticipatingWar(2, 2, 1, 0),
        ParticipatingWar(3, 3, 0, 1),
    ]
    result = make_recommendation(wars, 3, 2)
    assert result.recommended and result.missed_attacks == 1 and result.bad_attacks == 1


def test_newcomer_and_not_selected_exclusion():
    assert not make_recommendation(
        [ParticipatingWar(1, 1, 2, 0), ParticipatingWar(2, 2, 2, 0)]
    ).recommended
    # A non-selected war simply is not passed to the participating-war data source.
    result = make_recommendation(
        [ParticipatingWar(2, 2, 0, 0), ParticipatingWar(3, 3, 0, 0), ParticipatingWar(4, 4, 2, 0)]
    )
    assert result.participating_wars == 3 and result.recommended


def test_recommendation_hard_floor_is_three_wars():
    import pytest

    with pytest.raises(ValueError):
        make_recommendation([ParticipatingWar(1, 1, 2, 0)], minimum_wars=1)


def test_missed_and_bad_are_independent():
    result = calculate_war_statistics([attack(45, 1)], 2, AnalyticsSettings())
    assert result.missed_attacks == 1 and result.bad_attacks == 1
