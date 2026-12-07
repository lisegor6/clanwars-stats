"""Pure bounded level/milestone progress primitives.

The canonical adapter supplies completed and allowed level sets. Historical
milestones retain source metadata for compatibility, never aggregate costs/ETA.
No I/O, discounts, resource farming or upgrade-time scheduling.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal

SCOPE_VERSION = "home-builder-levels-without-equipment-helpers-v2"
# TH18's copy-expanded catalogue exceeds 10k milestones (mostly walls).
# Keep a shared finite budget rather than rejecting legitimate high-level villages.
MAX_WORK = 16_384


def natural(value: int) -> None:
    if type(value) is not int or not 0 <= value <= 2**63 - 1:
        raise ValueError("Expected nonnegative bounded integer")


def boolean(value: bool) -> None:
    if type(value) is not bool:
        raise ValueError("Expected literal boolean")


@dataclass(frozen=True)
class Milestone:
    id: str
    resources: tuple[tuple[str, int], ...] | None
    alternatives: tuple[tuple[str, int], ...] = ()


@dataclass(frozen=True)
class ObjectProgress:
    id: str
    category: str
    steps: tuple[Milestone, ...]
    completed: frozenset[str]
    paid_active: frozenset[str] = frozenset()
    copies: int = 1
    state_known: bool = True


@dataclass(frozen=True)
class Progress:
    completed: int
    total: int
    remaining: int
    known_percent: Decimal | None
    exact_percent: Decimal | None
    full_selected_scope: bool
    scope_version: str = SCOPE_VERSION


def validate(objects: tuple[ObjectProgress, ...]) -> tuple[ObjectProgress, ...]:
    if len(objects) > 10_000 or len({item.id for item in objects}) != len(objects):
        raise ValueError("Duplicate/oversized object collection")
    for item in objects:
        boolean(item.state_known)
        natural(item.copies)
        if (
            not item.id
            or not item.category
            or not 1 <= item.copies <= 10_000
            or len(item.steps) > 1000
        ):
            raise ValueError("Invalid object")
        ids = {step.id for step in item.steps}
        if len(ids) != len(item.steps) or not item.completed <= ids or not item.paid_active <= ids:
            raise ValueError("Invalid canonical milestone set")
        if item.completed & item.paid_active:
            raise ValueError("Active upgrade is not a completed milestone")
        for step in item.steps:
            for vector in (step.resources, step.alternatives):
                if vector is None:
                    continue
                if len({currency for currency, _ in vector}) != len(vector):
                    raise ValueError("Duplicate currency")
                for currency, amount in vector:
                    if not currency or not currency.isascii():
                        raise ValueError("Invalid currency")
                    natural(amount)
    # Owner-approved exclusions do not mutate source observations.
    return tuple(item for item in objects if item.category not in {"equipment", "helpers"})


def progress(
    objects: tuple[ObjectProgress, ...], *, scope_complete: bool, catalogue_verified: bool
) -> Progress:
    boolean(scope_complete)
    boolean(catalogue_verified)
    included = validate(objects)
    known = tuple(item for item in included if item.state_known)
    completed = sum(len(item.completed) * item.copies for item in known)
    total = sum(len(item.steps) * item.copies for item in known)
    percent = Decimal(completed) * 100 / total if total else None
    exact = bool(included) and scope_complete and catalogue_verified and len(known) == len(included)
    return Progress(
        completed,
        total,
        total - completed,
        percent,
        percent if exact else None,
        exact and total > 0 and completed == total,
    )


def display_percent(value: Decimal | None) -> str:
    if value is None:
        return "?"
    if not value.is_finite() or not 0 <= value <= 100:
        raise ValueError("Invalid percentage")
    # Never round an incomplete 99.999... to full.
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_DOWN)) + "%"
