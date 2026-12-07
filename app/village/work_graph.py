"""Bounded prerequisite graph for observed levels; no prices/ETA calculators."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from app.village.calculations import MAX_WORK, boolean, natural

CURRENCIES = {
    "home": frozenset({"gold", "elixir", "dark_elixir", "gems", "sparky_stones"}),
    "builder": frozenset({"builder_gold", "builder_elixir", "gems"}),
}


@dataclass(frozen=True)
class WorkStep:
    id: str
    village: str
    kind: str
    resources: tuple[tuple[str, int], ...] | None
    seconds: int | None
    queue: str | None
    dependencies: frozenset[str] = frozenset()
    alternatives: tuple[tuple[str, int], ...] = ()
    workers: int = 1
    state: str = "future"  # completed, future, active, unknown
    active_remaining: int | None = None
    payment_confirmed: bool | None = None
    locks: tuple[str, ...] = ()


def validate_locks(locks: tuple[str, ...]) -> None:
    if (
        type(locks) is not tuple
        or len(locks) > 4
        or any(
            type(key) is not str or not 1 <= len(key) <= 128 or not key.isascii() for key in locks
        )
        or len(set(locks)) != len(locks)
    ):
        raise ValueError("Invalid exclusive work resources")


def validate_work(steps: tuple[WorkStep, ...]) -> dict[str, WorkStep]:
    if len(steps) > MAX_WORK or len({s.id for s in steps}) != len(steps):
        raise ValueError("Duplicate/oversized work graph")
    if sum(len(s.dependencies) for s in steps) > 100_000:
        raise ValueError("Oversized dependency graph")
    pool = {s.id: s for s in steps}
    for step in steps:
        validate_locks(step.locks)
        if (
            not step.id
            or not step.kind
            or step.village not in CURRENCIES
            or step.state not in {"completed", "future", "active", "unknown"}
            or not step.dependencies <= pool.keys()
            or step.id in step.dependencies
        ):
            raise ValueError("Invalid canonical work graph")
        natural(step.workers)
        if not 1 <= step.workers <= 64:
            raise ValueError("Invalid worker count")
        if any(pool[d].village != step.village for d in step.dependencies):
            raise ValueError("Cross-village dependency needs explicit mechanics")
        for value in (step.seconds, step.active_remaining):
            if value is not None:
                natural(value)
        if step.payment_confirmed is not None:
            boolean(step.payment_confirmed)
        if step.state != "active" and (
            step.active_remaining is not None or step.payment_confirmed is not None
        ):
            raise ValueError("Active metadata on non-active step")
        if step.queue is None and (
            step.seconds not in (None, 0) or step.active_remaining not in (None, 0)
        ):
            raise ValueError("Timed work needs a known queue")
        if step.queue is not None and (not step.queue or step.queue.startswith("__")):
            raise ValueError("Invalid/reserved queue")
        for vector in (step.resources, step.alternatives):
            if vector is None:
                continue
            if len({c for c, _ in vector}) != len(vector):
                raise ValueError("Duplicate currency")
            for currency, amount in vector:
                if currency not in CURRENCIES[step.village]:
                    raise ValueError("Currency belongs to another village or excluded scope")
                natural(amount)
        if step.alternatives and (step.resources != () or len(step.alternatives) < 2):
            raise ValueError("Alternative payment must not also be mandatory")
        if step.state in {"completed", "active"} and any(
            pool[d].state != "completed" for d in step.dependencies
        ):
            raise ValueError("Observed work precedes its prerequisites")
    # Linear-time cycle check, including already-completed steps; no recursion limit.
    children: dict[str, list[str]] = defaultdict(list)
    degree = {s.id: len(s.dependencies) for s in steps}
    for step in steps:
        for dependency in step.dependencies:
            children[dependency].append(step.id)
    ready = [key for key, count in degree.items() if count == 0]
    visited = 0
    while ready:
        key = ready.pop()
        visited += 1
        for child in children[key]:
            degree[child] -= 1
            if degree[child] == 0:
                ready.append(child)
    if visited != len(steps):
        raise ValueError("Cyclic canonical work graph")
    return pool
