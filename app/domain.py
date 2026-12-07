from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum


class WarKind(StrEnum):
    NORMAL = "NORMAL_WAR"
    CWL = "CWL_WAR"


class DataCompleteness(StrEnum):
    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    UNKNOWN = "UNKNOWN"


class BadAttackOperator(StrEnum):
    AND = "AND"
    OR = "OR"


@dataclass(frozen=True)
class AttackInput:
    order: int
    stars: int
    destruction_percentage: float
    defender_town_hall: int | None = None


@dataclass(frozen=True)
class AnalyticsSettings:
    percentage_threshold: float = 50
    stars_threshold: int = 1
    operator: BadAttackOperator = BadAttackOperator.AND


@dataclass(frozen=True)
class WarStatistics:
    actual_attacks: int
    expected_attacks: int
    missed_attacks: int
    bad_attacks: int
    total_stars: int
    average_percentage: float | None
    attacks: tuple[AttackInput, ...]


def is_bad_attack(attack: AttackInput, settings: AnalyticsSettings) -> bool:
    percent_failed = attack.destruction_percentage <= settings.percentage_threshold
    stars_failed = attack.stars <= settings.stars_threshold
    return (
        percent_failed and stars_failed
        if settings.operator is BadAttackOperator.AND
        else percent_failed or stars_failed
    )


def calculate_war_statistics(
    attacks: Iterable[AttackInput], expected_attacks: int, settings: AnalyticsSettings
) -> WarStatistics:
    if expected_attacks < 0:
        raise ValueError("expected_attacks must not be negative")
    ordered = tuple(sorted(attacks, key=lambda item: item.order))
    actual = len(ordered)
    return WarStatistics(
        actual_attacks=actual,
        expected_attacks=expected_attacks,
        missed_attacks=max(expected_attacks - actual, 0),
        bad_attacks=sum(is_bad_attack(attack, settings) for attack in ordered),
        total_stars=sum(attack.stars for attack in ordered),
        average_percentage=(sum(attack.destruction_percentage for attack in ordered) / actual)
        if actual
        else None,
        attacks=ordered,
    )


@dataclass(frozen=True)
class ParticipatingWar:
    war_id: int
    ended_at_order: int
    missed_attacks: int
    bad_attacks: int


@dataclass(frozen=True)
class RecommendationResult:
    recommended: bool
    reason: str
    participating_wars: int
    missed_attacks: int
    bad_attacks: int
    combined_issues: int
    considered_wars: tuple[ParticipatingWar, ...]


def make_recommendation(
    wars: Iterable[ParticipatingWar], minimum_wars: int = 3, minimum_issues: int = 2
) -> RecommendationResult:
    if not 3 <= minimum_wars <= 10 or minimum_issues < 1:
        raise ValueError("Invalid recommendation settings")
    latest = tuple(sorted(wars, key=lambda item: item.ended_at_order, reverse=True)[:minimum_wars])
    count = len(latest)
    missed = sum(war.missed_attacks for war in latest)
    bad = sum(war.bad_attacks for war in latest)
    issues = missed + bad
    if count < minimum_wars:
        return RecommendationResult(
            False,
            f"Недостаточно данных: {count} из {minimum_wars} необходимых участий в КВ.",
            count,
            missed,
            bad,
            issues,
            latest,
        )
    recommended = issues >= minimum_issues
    reason = (
        f"За последние {minimum_wars} КВ: пропущено атак — {missed}, плохих атак — {bad}, всего проблем — {issues}. "
        + (
            f"Порог {minimum_issues} достигнут; рекомендуется рассмотреть игрока."
            if recommended
            else f"Порог рекомендации ({minimum_issues}) не достигнут."
        )
    )
    return RecommendationResult(recommended, reason, count, missed, bad, issues, latest)
