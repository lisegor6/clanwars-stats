"""Canonical game adapter, not a raw-feed adapter.

Counts, acquisition milestones, branches and prerequisites are explicit source
decisions. A numeric level alone never creates that model. No I/O or mutations.
Completed counters have no array/instance identity, so export reordering cannot
invent history. Work instances validate a single deterministic prerequisite graph.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from app.village.calculations import (
    MAX_WORK,
    Milestone,
    ObjectProgress,
    Progress,
    boolean,
    natural,
    progress,
)
from app.village.work_graph import (
    CURRENCIES,
    WorkStep,
    validate_work,
)

if TYPE_CHECKING:
    from app.village.special_conditions import ExportContext


@dataclass(frozen=True)
class Requirement:
    definition: str
    target: int
    copies: int = 1


@dataclass(frozen=True)
class Transition:
    target: int
    hall: int
    resources: tuple[tuple[str, int], ...] | None
    seconds: int | None
    queue: str | None
    requirements: tuple[Requirement, ...] = ()
    alternatives: tuple[tuple[str, int], ...] = ()
    # Automatic initial levels are represented by ONE explicit unlock milestone,
    # not invented upgrades for every skipped integer.
    kind: str = "upgrade"
    workers: int = 1
    locks: tuple[str, ...] = ()


@dataclass(frozen=True)
class Consumption:
    # The operation consumes real predecessor copies, not additional purchased
    # copies. A geared predecessor proves that branch too (Multi-Gear Tower).
    target: int
    requirement: Requirement
    gear_up: bool = False


@dataclass(frozen=True)
class Definition:
    key: str
    data_id: int
    village: str
    section: str
    category: str
    name: str
    branch: str  # level, weapon, supercharge, gear_up, module
    # Zero is explicit not available; missing hall is unknown, NOT last known count.
    counts: tuple[tuple[int, int], ...]
    transitions: tuple[Transition, ...]
    provenance: tuple[str, ...]
    issues: tuple[str, ...] = ()
    # Non-upgradable camps have ordinal construction prices, not artificial
    # level upgrades. A complete observed count N proves the first N acquisitions.
    instances: tuple[Transition, ...] = ()
    classification: str = "permanent"
    # Weapon counters restart after a hall promotion. A phase is an explicit
    # catalogue decision, never inferred from the player's current counter.
    phase_hall: int | None = None
    # Review limitations may start at an explicitly sourced hall. They are not
    # inferred by parsing their human-readable text or silently dropped.
    hall_issues: tuple[tuple[int, str], ...] = ()
    # Reviewed game conditions, never inferred from names or issue text.
    mechanic: str | None = None
    consumes: tuple[Consumption, ...] = ()

    def issues_at(self, hall: int) -> tuple[str, ...]:
        return self.issues + tuple(issue for minimum, issue in self.hall_issues if hall >= minimum)


@dataclass(frozen=True)
class Catalogue:
    version: str
    definitions: tuple[Definition, ...]
    # A compiler's inventory alone cannot set this: missing categories/branches
    # are tracked separately, and every entity issue prevents a full claim.
    coverage: tuple[tuple[str, int, bool], ...]
    issues: tuple[str, ...] = ()
    effective_from: str | None = None

    def applies(self, capture: datetime | None) -> bool:
        if capture is None or capture.tzinfo is None:
            return False
        return self.effective_from is None or capture >= datetime.fromisoformat(self.effective_from)

    def validate(self) -> None:
        def label(value: object, limit: int) -> bool:
            return (
                type(value) is str
                and bool(value)
                and len(value) <= limit
                and not any(0xD800 <= ord(c) <= 0xDFFF for c in value)
            )

        if not label(self.version, 128) or not 1 <= len(self.definitions) <= 1000:
            raise ValueError("Invalid catalogue identity/size")
        if self.effective_from is not None:
            if not label(self.effective_from, 32):
                raise ValueError("Invalid catalogue patch time")
            at = datetime.fromisoformat(self.effective_from)
            offset = at.utcoffset()
            if at.tzinfo is None or offset is None or offset.total_seconds() != 0:
                raise ValueError("Catalogue patch time must be explicit UTC")
        if len(self.issues) + sum(
            len(d.issues) + len(d.hall_issues) for d in self.definitions
        ) > 1000 or any(not label(i, 512) for i in self.issues):
            raise ValueError("Invalid catalogue issue")
        pool = {d.key: d for d in self.definitions}
        if len(pool) != len(self.definitions):
            raise ValueError("Duplicate canonical definition")
        coverage_keys = set()
        for village, hall, accepted in self.coverage:
            boolean(accepted)
            natural(hall)
            if village not in CURRENCIES or not 1 <= hall <= 30 or (village, hall) in coverage_keys:
                raise ValueError("Invalid coverage evidence")
            coverage_keys.add((village, hall))
        nodes = {}
        for d in self.definitions:
            natural(d.data_id)
            if d.phase_hall is not None and (
                type(d.phase_hall) is not int
                or not 1 <= d.phase_hall <= 30
                or d.branch != "weapon"
                or any(count and hall != d.phase_hall for hall, count in d.counts)
                or any(t.hall != d.phase_hall for t in d.transitions)
            ):
                raise ValueError("Invalid phase-specific weapon scope")
            if (
                not label(d.key, 64)
                or not d.key.isascii()
                or d.village not in CURRENCIES
                or not label(d.section, 64)
                or not label(d.category, 64)
                or not label(d.name, 256)
                or not d.provenance
                or len(d.provenance) > 20
                or any(not label(p, 512) for p in d.provenance)
                or len(d.issues) > 100
                or any(not label(i, 512) for i in d.issues)
                or len(d.hall_issues) > 100
                or len(set(d.hall_issues)) != len(d.hall_issues)
                or any(
                    type(h) is not int or not 1 <= h <= 30 or not label(i, 512)
                    for h, i in d.hall_issues
                )
                or d.branch not in {"level", "weapon", "supercharge", "gear_up", "module"}
                or d.mechanic not in {None, "gear_up", "boto", "bob", "bob_hut", "supercharge"}
                or len(d.consumes) > 16
                or not 0 <= len(d.transitions) <= 1000
                or d.classification
                not in {"permanent", "seasonal_non_upgradeable", "seasonal_upgradeable"}
                or len(dict(d.counts)) != len(d.counts)
            ):
                raise ValueError("Invalid canonical definition")
            if d.mechanic is not None:
                from app.village.special_conditions import validate_mechanic

                validate_mechanic(d)
            if d.classification == "seasonal_non_upgradeable":
                if d.transitions or d.counts or d.instances:
                    raise ValueError(
                        "Non-upgradeable seasonal content has no upgrade/acquisition model"
                    )
                continue
            for hall, count in d.counts:
                natural(hall)
                natural(count)
                if not 1 <= hall <= 30 or count > 10000:
                    raise ValueError("Invalid availability")
                if d.branch == "gear_up" and count > 1:
                    raise ValueError("Gear-up has one explicit slot per defense type")
            targets = [t.target for t in d.transitions]
            if not targets or targets != sorted(set(targets)) or targets[0] < 1:
                raise ValueError("Non-unique/unsorted canonical transitions")
            consumption_keys = set()
            for rule in d.consumes:
                boolean(rule.gear_up)
                natural(rule.target)
                r = rule.requirement
                natural(r.copies)
                natural(r.target)
                parent = pool.get(r.definition)
                consumption_key = (rule.target, r.definition)
                if (
                    d.branch != "level"
                    or rule.target not in targets
                    or parent is None
                    or parent.branch != "level"
                    or parent.village != d.village
                    or parent.data_id == d.data_id
                    or not 1 <= r.copies <= 16
                    or r.target not in {t.target for t in parent.transitions}
                    or consumption_key in consumption_keys
                ):
                    raise ValueError("Invalid consumption recipe")
                consumption_keys.add(consumption_key)
                if rule.gear_up and not any(
                    x.data_id == parent.data_id and x.branch == "gear_up" for x in self.definitions
                ):
                    raise ValueError("Consumed geared ingredient has no branch model")
            if d.instances:
                if (
                    d.branch != "level"
                    or d.transitions[0].target != 1
                    or len(d.instances) > 256
                    or any(t.target != 1 or t.requirements for t in d.instances)
                    or [t.hall for t in d.instances] != sorted(t.hall for t in d.instances)
                    or any(
                        count != sum(t.hall <= hall for t in d.instances)
                        for hall, count in d.counts
                    )
                ):
                    raise ValueError("Invalid ordinal construction model")
                for ordinal, t in enumerate(d.instances):
                    if type(t.hall) is not int or not 1 <= t.hall <= 30:
                        raise ValueError("Invalid ordinal construction hall")
                    nodes[f"{d.key}:acquisition:{ordinal}"] = WorkStep(
                        f"{d.key}:acquisition:{ordinal}",
                        d.village,
                        t.kind,
                        t.resources,
                        t.seconds,
                        t.queue,
                        alternatives=t.alternatives,
                        workers=t.workers,
                        locks=t.locks,
                    )
            previous = None
            previous_hall = 0
            for t in d.transitions:
                natural(t.target)
                natural(t.hall)
                if t.target > 1000:
                    raise ValueError("Canonical level exceeds bounded level metric")
                if not previous_hall <= t.hall <= 30 or t.hall < 1:
                    raise ValueError("Invalid transition hall")
                previous_hall = t.hall
                key = f"{d.key}:{t.target}"
                requirements = frozenset(f"{r.definition}:{r.target}" for r in t.requirements)
                for rule in d.consumes:
                    if rule.target == t.target:
                        requirements |= {f"{rule.requirement.definition}:{rule.requirement.target}"}
                        if rule.gear_up:
                            geared = next(
                                x
                                for x in self.definitions
                                if x.data_id == pool[rule.requirement.definition].data_id
                                and x.branch == "gear_up"
                            )
                            requirements |= {f"{geared.key}:1"}
                if len({(r.definition, r.target) for r in t.requirements}) != len(t.requirements):
                    raise ValueError("Duplicate prerequisite")
                for req in t.requirements:
                    natural(req.copies)
                    if req.copies < 1 or req.copies > 10000:
                        raise ValueError("Invalid prerequisite count")
                if previous:
                    requirements |= {previous}
                nodes[key] = WorkStep(
                    key,
                    d.village,
                    t.kind,
                    t.resources,
                    t.seconds,
                    t.queue,
                    requirements,
                    t.alternatives,
                    t.workers,
                    locks=t.locks,
                )
                previous = key
        validate_work(tuple(nodes.values()))  # validates currencies, references and cycles
        for village in CURRENCIES:
            for hall in range(1, 31):
                expanded = sum(
                    dict(d.counts).get(hall, 0) * sum(t.hall <= hall for t in d.transitions)
                    for d in self.definitions
                    if d.village == village
                )
                if expanded > MAX_WORK:
                    raise ValueError(
                        f"Canonical instance graph exceeds runtime limit: {village}/{hall}/{expanded}"
                    )
        for d in self.definitions:
            for t in d.transitions:
                for rule in d.consumes:
                    if rule.target == t.target:
                        parent = pool[rule.requirement.definition]
                        needed = next(
                            x for x in parent.transitions if x.target == rule.requirement.target
                        )
                        if needed.hall > t.hall:
                            raise ValueError("Consumed ingredient outside target hall")
                for r in t.requirements:
                    if d.mechanic == "supercharge" and (
                        pool[r.definition].branch != "level"
                        or pool[r.definition].data_id != d.data_id
                        or pool[r.definition].transitions[-1].target != r.target
                    ):
                        raise ValueError(
                            "Reviewed supercharge needs its globally maximum ordinary parent"
                        )
                    needed = next(x for x in pool[r.definition].transitions if x.target == r.target)
                    if needed.hall > t.hall:
                        raise ValueError("Prerequisite outside target hall")


@dataclass(frozen=True)
class ObjectView:
    definition: str
    name: str
    category: str
    branch: str
    current: int | None
    maximum: int | None
    copies: int
    active_target: int | None
    # Local deterministic work identities for this transparent aggregate, not
    # persistent game instance IDs. Different level groups do not share costs.
    work_ids: tuple[str, ...] = ()
    consumed: bool = False


@dataclass(frozen=True)
class Projection:
    catalogue_version: str
    village: str
    hall: int
    objects: tuple[ObjectView, ...]
    progress: Progress
    work: tuple[WorkStep, ...]
    completed: tuple[tuple[str, int], ...]
    issues: tuple[str, ...]
    scope_signature: tuple[tuple[str, int], ...]
    known_keys: tuple[str, ...] = ()
    categories: tuple[tuple[str, Progress], ...] = ()
    seasonal: Projection | None = None
    intrinsic_capacities: tuple[tuple[str, int], ...] = ()


def _level(record: dict, definition: Definition) -> tuple[int | None, int | None]:
    if definition.branch == "level":
        return record.get("level"), record.get("timer")
    details = json.loads(record["details_json"])
    if definition.branch == "module":
        return record.get("level"), record.get("timer")
    # Absent optional branch fields mean zero only on a supplied parent record.
    # A parent timer cannot be assumed to describe a weapon/supercharge upgrade.
    value = details.get(definition.branch, 0)
    return (value if type(value) is int else None), None


def _modules(record: dict, issues: list[str], bindings: dict[int, frozenset[int]]):
    details = json.loads(record["details_json"])
    parents = details.get("types", [])
    if not isinstance(parents, list):
        issues.append(
            "Некорректная структура crafted-ветвей; данные сохранены без подтверждения уровней."
        )
        return
    for parent in parents:
        if not isinstance(parent, dict) or not isinstance(parent.get("modules", []), list):
            issues.append("Некорректная структура crafted-модулей.")
            continue
        parent_id = parent.get("data")
        parent_valid = type(parent_id) is int and 0 <= parent_id < 2**31
        if not parent_valid:
            issues.append("Неизвестный или некорректный ID crafted-ветви.")
        for module in parent.get("modules", []):
            if (
                not isinstance(module, dict)
                or type(module.get("data")) is not int
                or not 0 <= module["data"] < 2**31
            ):
                issues.append("Неизвестный или некорректный ID crafted-модуля.")
                continue
            level, timer = module.get("lvl"), module.get("timer")
            expected = bindings.get(module["data"])
            if not parent_valid or expected is not None and parent_id not in expected:
                issues.append(f"Модуль {module['data']} не соответствует своей crafted-ветви.")
                level, timer = None, None
            valid = (level is None or type(level) is int and 0 <= level <= 1000) and (
                timer is None or type(timer) is int and 0 <= timer <= 10 * 365 * 86400
            )
            if not valid or (timer is not None and record["count"] != 1):
                issues.append(f"Некорректный уровень/таймер модуля {module['data']}.")
                level, timer = None, None
            yield dict(record, data_id=module["data"], level=level, timer=timer, details_json="{}")


def project(
    catalogue: Catalogue,
    village: str,
    hall: int,
    records: tuple[dict, ...],
    sections: frozenset[str],
    *,
    observation_consistent: bool,
    context: ExportContext | None = None,
    level_progress: bool = False,
    _seasonal_scope: bool = False,
) -> Projection:
    catalogue.validate()
    boolean(observation_consistent)
    boolean(_seasonal_scope)
    boolean(level_progress)
    natural(hall)
    if village not in CURRENCIES or not 1 <= hall <= 30 or len(records) > 10000:
        raise ValueError("Invalid projection scope")
    all_definitions = [d for d in catalogue.definitions if d.village == village]
    definitions = [
        d for d in all_definitions if (d.classification != "permanent") == _seasonal_scope
    ]
    issues = list(catalogue.issues)
    if not observation_consistent:
        issues.append("Несогласованные или недатированные наблюдения.")
    accepted = {(v, h): ok for v, h, ok in catalogue.coverage}.get((village, hall), False)
    if not accepted:
        issues.append("Полнота каталога для этой ратуши ещё не подтверждена.")
    from app.village.lineage import consumed_predecessors

    original_records = records
    records, lineage_issues, consumed_counts = consumed_predecessors(
        catalogue, village, hall, records, sections, observation_consistent
    )
    issues.extend(lineage_issues)
    by_identity: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for r in records:
        natural(r["data_id"])
        natural(r["count"])
        if not 1 <= r["count"] <= 10000:
            raise ValueError("Invalid observed count")
        if r["level"] is not None:
            natural(r["level"])
        if r["timer"] is not None:
            natural(r["timer"])
            if r["count"] != 1:
                raise ValueError("Ambiguous active group")
        by_identity[r["section"], r["data_id"]].append(r)
    # Nested modules retain their IDs rather than disappearing with their parent.
    module_bindings = {}
    for d in definitions:
        if d.branch != "module":
            continue
        parent_ids = frozenset(
            int(lock[8:])
            for transition in d.transitions
            for lock in transition.locks
            if lock.startswith("crafted:") and lock[8:].isascii() and lock[8:].isdigit()
        )
        if parent_ids:
            module_bindings[d.data_id] = parent_ids
    module_issues: list[str] = []
    for r in records:
        for module in _modules(r, module_issues, module_bindings):
            by_identity[r["section"], module["data_id"]].append(module)
    if any(d.branch == "module" for d in definitions):
        issues.extend(module_issues)
    known = {(d.section, d.data_id) for d in all_definitions}
    for identity in by_identity.keys() - known:
        if identity[0] not in {"equipment", "helpers", "decos", "obstacles"}:
            issues.append(f"Нет модели объекта {identity[0]}/{identity[1]}.")
    views: list[ObjectView] = []
    states: list[ObjectProgress] = []
    level_states: list[ObjectProgress] = []
    work: list[WorkStep] = []
    unknown_definitions: set[str] = set()
    comparable_definitions: set[str] = set()
    completed: Counter[str] = Counter()
    scope: Counter[str] = Counter()
    # Facility candidates for cross-object dependencies. Prefer already completed
    # facilities, then the deterministic local instance ID. No array identity.
    facility: dict[str, list[tuple[bool, str]]] = defaultdict(list)
    instance_facility: dict[tuple[str, int | None, int], list[tuple[bool, str]]] = defaultdict(list)
    pending: list[tuple[int, tuple[Requirement, ...], str | None, int | None]] = []
    intrinsic_capacities: dict[str, int] = {}
    consumed_work: dict[str, str] = {}
    consumption_pending: list[tuple[int, tuple[Consumption, ...], str]] = []
    hall_id = 1000001 if village == "home" else 1000034
    hall_definition = next(
        (d for d in definitions if d.data_id == hall_id and d.branch == "level"), None
    )
    hall_rows = by_identity.get(("buildings" if village == "home" else "buildings2", hall_id), [])
    promotion = None
    if hall_definition is not None and len(hall_rows) == 1:
        r = hall_rows[0]
        branches = [
            d
            for d in definitions
            if d.data_id == hall_id
            and d.branch != "level"
            and d.phase_hall in (None, hall)
            and dict(d.counts).get(hall, 0)
        ]
        if (
            r["level"] == hall
            and r["count"] == 1
            and r["timer"] is not None
            and json.loads(r["details_json"]).get("active_status_unknown") is not True
            and all(
                not d.issues_at(hall)
                and _level(r, d)[0]
                == max((t.target for t in d.transitions if t.hall <= hall), default=-1)
                for d in branches
            )
        ):
            promotion = next(
                (
                    t
                    for t in hall_definition.transitions
                    if t.target == hall + 1 and t.hall == hall + 1
                ),
                None,
            )
    for d in definitions:
        if d.category in {"equipment", "helpers"} or d.section == "helpers":
            continue
        if d.classification == "seasonal_non_upgradeable":
            for r in by_identity.get((d.section, d.data_id), []):
                if r["level"] not in (None, 0, 1) or r["timer"] is not None or r["count"] != 1:
                    issues.append(
                        f"{d.name}: данные не соответствуют неповышаемому сезонному объекту."
                    )
                views.append(
                    ObjectView(
                        d.key,
                        d.name,
                        d.category,
                        "non_upgradeable",
                        r["level"],
                        None,
                        r["count"],
                        None,
                    )
                )
            continue
        available = dict(d.counts).get(hall)
        relevant_issues = d.issues_at(hall)
        if d.mechanic is not None and available and not level_progress:
            from app.village.special_conditions import condition_issues

            conditions = condition_issues(d, records, context, observation_consistent)
            relevant_issues += conditions
            if d.mechanic == "gear_up" and not conditions:
                intrinsic_capacities["master_builder"] = 1
        targets = tuple(t for t in d.transitions if t.hall <= hall)
        if d.phase_hall is not None and d.phase_hall != hall:
            # Another phase's counter is neither evidence for this phase nor a
            # zero/regression of its historical milestones.
            continue
        if available == 0:
            parent_records = by_identity.get((d.section, d.data_id), [])
            if parent_records and (
                d.branch == "level" or any(_level(r, d)[0] not in (0, None) for r in parent_records)
            ):
                issues.append(f"{d.name}: объект вне подтверждённого scope.")
            elif d.section in sections and observation_consistent and not relevant_issues:
                comparable_definitions.add(d.key)
            continue
        if available is None or not targets:
            issues.append(f"{d.name}: доступность/максимум неизвестны.")
            continue
        issues.extend(f"{d.name}: {issue}" for issue in relevant_issues)
        if relevant_issues or not observation_consistent:
            unknown_definitions.add(d.key)
        found = by_identity.get((d.section, d.data_id), [])
        if d.branch == "supercharge":
            parent = next(
                (x for x in definitions if x.data_id == d.data_id and x.branch == "level"), None
            )
            if parent is not None:
                available = max(0, available - consumed_counts.get(parent.key, 0))
            found = [r for r in found if not r.get("_lineage_consumed")]
        acquisitions = tuple(
            sorted(
                (t for t in d.instances if t.hall <= hall),
                key=lambda t: (
                    not (
                        t.kind == "unlock"
                        and t.seconds == 0
                        and t.resources is not None
                        and not any(n for _, n in t.resources)
                    ),
                    t.hall,
                ),
            )
        )
        if d.branch == "gear_up":
            # A gear-up is one optional upgrade among same-type defenses, not
            # an obligation for every Cannon/Archer Tower/Mortar instance.
            # Zero-valued parent copies are choices, not extra branch copies.
            if available != 1:
                raise ValueError("Gear-up must have a single explicit available slot")
            parents = found
            found = [r for r in parents if _level(r, d)[0] not in (0,)]
            if not found and parents:
                found = [dict(parents[0], count=1, timer=None, details_json='{"gear_up":0}')]
        uncertain_activity = any(
            json.loads(r["details_json"]).get("active_status_unknown") is True
            or d.branch not in {"level", "module"}
            and r["timer"] is not None
            and not (d.data_id == hall_id and promotion is not None)
            for r in found
        )
        if d.branch == "gear_up" and any(r["timer"] is not None for r in parents):
            uncertain_activity = True
        count = sum(r["count"] for r in found)
        source_known = d.section in sections and count <= available
        automatic_count = sum(
            t.kind == "unlock"
            and t.seconds == 0
            and t.resources is not None
            and not any(n for _, n in t.resources)
            for t in acquisitions
        )
        if count < automatic_count and d.section in sections:
            # A completed hall makes automatic copies available, not evidence
            # that missing/contradictory export records should be fabricated.
            issues.append(f"{d.name}: отсутствуют обязательные автоматически открытые экземпляры.")
            source_known = False
        if not source_known:
            issues.append(f"{d.name}: неполное или противоречивое количество.")
            unknown_definitions.add(d.key)
        else:
            comparable_definitions.add(d.key)
        # Unbuilt available objects are real backlog only for a present complete
        # section. Missing sections never become known level-zero objects.
        entries = [
            (
                _level(r, d),
                r["count"],
                r["level"] if d.branch == "supercharge" else None,
                r.get("_lineage_consumed"),
            )
            for r in found
        ]
        if count < available:
            entries.append(
                (
                    (0 if source_known else None, None),
                    available - count,
                    0 if source_known and d.branch == "supercharge" else None,
                    None,
                )
            )
        entries.sort(
            key=lambda entry: (
                entry[0][0] is None,
                -(entry[0][0] or 0) if d.instances else entry[0][0] or 0,
                entry[0][1] is None,
                entry[0][1] or 0,
                entry[2] is None,
                entry[2] or 0,
                entry[1],
                entry[3] or "",
            )
        )
        ordinal = 0
        available_targets = targets
        for (level, timer), copies, parent_level, consumed_by in entries:
            # A consumed building stops at its proved ingredient level. It
            # cannot be physically upgraded after becoming part of a merger.
            targets = tuple(
                t
                for t in available_targets
                if consumed_by is None or (level is not None and t.target <= level)
            )
            if not targets:
                issues.append(f"{d.name}: не определены уровни поглощённого здания.")
                continue
            valid_level = type(level) is int and (
                level == 0 or level in {t.target for t in targets}
            )
            state_known = source_known and valid_level
            if not state_known:
                issues.append(f"{d.name}: уровень не соответствует модели.")
                unknown_definitions.add(d.key)
            effective_level = level if type(level) is int else -1
            done = frozenset(
                str(t.target) for t in targets if state_known and t.target <= effective_level
            )
            next_step = next(
                (t for t in targets if state_known and t.target > effective_level), None
            )
            active = next_step if timer is not None else None
            hall_promotion = None
            if (
                timer is not None
                and active is None
                and state_known
                and consumed_by is None
                and d.data_id == hall_id
                and d.branch == "level"
                and level == hall
                and copies == 1
            ):
                # Only the ordinary hall itself can cross the current scope.
                hall_promotion = promotion
            if timer is not None and active is None and hall_promotion is None:
                issues.append(f"{d.name}: активная работа вне текущего scope.")
            views.append(
                ObjectView(
                    d.key,
                    d.name,
                    d.category,
                    d.branch,
                    level,
                    targets[-1].target,
                    copies,
                    active.target if active else hall_promotion.target if hall_promotion else None,
                    tuple(
                        f"{d.key}:i{instance}:{t.target}"
                        for instance in range(ordinal, ordinal + copies)
                        for t in targets
                    ),
                    consumed_by is not None,
                )
            )
            states.append(
                ObjectProgress(
                    f"{d.key}:g{ordinal}",
                    d.category,
                    tuple(Milestone(str(t.target), t.resources, t.alternatives) for t in targets),
                    done,
                    frozenset({str(active.target)}) if active else frozenset(),
                    copies,
                    state_known,
                )
            )
            if consumed_by is None:
                # Numeric level/max-level, including initial hero levels such
                # as Copter 15. Historical upgrade events remain separate.
                maximum = targets[-1].target
                level_states.append(
                    ObjectProgress(
                        f"{d.key}:g{ordinal}",
                        d.category,
                        tuple(Milestone(str(n), None) for n in range(1, maximum + 1)),
                        frozenset(
                            str(n) for n in range(1, min(maximum, max(0, effective_level)) + 1)
                        )
                        if state_known
                        else frozenset(),
                        copies=copies,
                        state_known=state_known,
                    )
                )
            for t in targets:
                canonical = f"{d.key}:{t.target}"
                scope[canonical] += copies
                if str(t.target) in done:
                    completed[canonical] += copies
            for _ in range(copies):
                if len(work) + len(targets) > MAX_WORK:
                    raise ValueError("Expanded work graph exceeds limit")
                previous = None
                for t in targets:
                    if acquisitions and t.target == 1 and ordinal < len(acquisitions):
                        t = acquisitions[ordinal]
                    key = f"{d.key}:i{ordinal}:{t.target}"
                    status = (
                        "completed"
                        if str(t.target) in done
                        else (
                            "unknown"
                            if not state_known
                            or (
                                uncertain_activity
                                and next_step is not None
                                and t.target == next_step.target
                            )
                            else "active"
                            if active and t.target == active.target
                            else "future"
                        )
                    )
                    work.append(
                        WorkStep(
                            key,
                            village,
                            t.kind,
                            # Re-supercharging may cost half after a reset.
                            # An anonymous current export cannot prove the
                            # previous purchase entitlement. Base prices remain
                            # in the catalogue; an uncertain payable amount is
                            # never silently charged at the full base price.
                            None
                            if d.mechanic == "supercharge" and status == "future"
                            else t.resources,
                            t.seconds,
                            t.queue,
                            frozenset({previous}) if previous else frozenset(),
                            t.alternatives,
                            t.workers,
                            status,
                            timer if status == "active" else None,
                            True if status == "active" else None,
                            t.locks,
                        )
                    )
                    pending.append(
                        (
                            len(work) - 1,
                            t.requirements,
                            d.key if d.branch == "supercharge" else None,
                            parent_level,
                        )
                    )
                    if consumed_by is not None:
                        consumed_work[key] = consumed_by
                    rules_for_target = tuple(rule for rule in d.consumes if rule.target == t.target)
                    if rules_for_target:
                        consumption_pending.append((len(work) - 1, rules_for_target, d.key))
                    facility[f"{d.key}:{t.target}"].append((status != "completed", key))
                    if d.branch == "level":
                        instance_facility[d.key, level, t.target].append(
                            (status != "completed", key)
                        )
                    previous = key
                ordinal += 1
    from dataclasses import replace

    # An optional instance branch depends on ITS ordinary building, not the
    # first already-maxed building of the same type. Pair equal-level anonymous
    # copies deterministically and injectively; no persistent identity is claimed.
    definitions_by_key = {d.key: d for d in catalogue.definitions}
    branch_bindings: dict[tuple[str, str], str] = {}
    used_parents: dict[tuple[str, str, int | None], set[str]] = defaultdict(set)
    for index, requirements, branch, parent_level in pending:
        dependencies = set(work[index].dependencies)
        unresolved = False
        for requirement in requirements:
            candidates = sorted(facility[f"{requirement.definition}:{requirement.target}"])
            parent = definitions_by_key[requirement.definition]
            if (
                branch is not None
                and parent.branch == "level"
                and parent.data_id == definitions_by_key[branch].data_id
            ):
                if requirement.copies != 1:
                    raise ValueError("An instance branch has exactly one ordinary parent")
                instance = work[index].id.rsplit(":", 1)[0]
                binding = branch_bindings.get((instance, parent.key))
                local = sorted(instance_facility[parent.key, parent_level, requirement.target])
                used = used_parents[branch, parent.key, parent_level]
                if binding is None:
                    prefix = next(
                        (
                            key.rsplit(":", 1)[0]
                            for _, key in local
                            if key.rsplit(":", 1)[0] not in used
                        ),
                        None,
                    )
                    if prefix is not None:
                        branch_bindings[instance, parent.key] = binding = prefix
                        used.add(prefix)
                candidates = [
                    (status, key) for status, key in local if key.rsplit(":", 1)[0] == binding
                ]
            if len(candidates) < requirement.copies:
                issues.append(f"Недоступно условие {requirement.definition}:{requirement.target}.")
                unresolved = True
            dependencies.update(key for _, key in candidates[: requirement.copies])
        work[index] = replace(
            work[index],
            dependencies=frozenset(dependencies),
            state="unknown" if unresolved else work[index].state,
            active_remaining=None if unresolved else work[index].active_remaining,
            payment_confirmed=None if unresolved else work[index].payment_confirmed,
        )
    reserved: dict[str, set[str]] = defaultdict(set)
    for index, recipes, consumer in consumption_pending:
        step = work[index]
        dependencies = set(step.dependencies)
        unresolved = False
        for recipe in recipes:
            ingredient = recipe.requirement
            candidates = sorted(facility[f"{ingredient.definition}:{ingredient.target}"])
            # Completed/started conversions have their own historical copies.
            # Future conversions must use still-physical, distinct copies.
            historical = step.state in {"completed", "active"}
            candidates = [
                (status, key)
                for status, key in candidates
                if (consumed_work.get(key) == consumer if historical else key not in consumed_work)
                and key.rsplit(":", 1)[0] not in reserved[ingredient.definition]
            ]
            if len(candidates) < ingredient.copies:
                issues.append(f"{consumer}: недостаточно отдельных зданий для слияния.")
                unresolved = True
            chosen = candidates[: ingredient.copies]
            dependencies.update(key for _, key in chosen)
            reserved[ingredient.definition].update(key.rsplit(":", 1)[0] for _, key in chosen)
            if recipe.gear_up:
                parent = definitions_by_key[ingredient.definition]
                gear = next(
                    d
                    for d in catalogue.definitions
                    if d.data_id == parent.data_id and d.branch == "gear_up"
                )
                geared = sorted(facility[f"{gear.key}:1"])
                if not geared:
                    unresolved = True
                dependencies.update(key for _, key in geared[:1])
        work[index] = replace(
            step,
            dependencies=frozenset(dependencies),
            state="unknown" if unresolved else step.state,
            active_remaining=None if unresolved else step.active_remaining,
            payment_confirmed=None if unresolved else step.payment_confirmed,
        )
    # A partial observation may contradict its prerequisite. Preserve evidence,
    # but never turn it into a feasible/full claim or crash a read-only screen.
    pool = {s.id: s for s in work}
    invalid = {
        s.id
        for s in work
        if s.state in {"completed", "active"}
        and any(pool[key].state != "completed" for key in s.dependencies)
    }
    children: dict[str, list[str]] = defaultdict(list)
    for s in work:
        for key in s.dependencies:
            children[key].append(s.id)
    todo = list(invalid)
    while todo:
        for child in children[todo.pop()]:
            if child not in invalid:
                invalid.add(child)
                todo.append(child)
    if invalid:
        issues.append("Наблюдаемые уровни противоречат необходимым условиям улучшений.")
        unknown_definitions.update(key.split(":i", 1)[0] for key in invalid)
        work = [
            replace(s, state="unknown", active_remaining=None, payment_confirmed=None)
            if s.id in invalid
            else s
            for s in work
        ]
    issues = sorted(set(issues))
    progress_states = level_states if level_progress else states
    result = progress(
        tuple(progress_states), scope_complete=not issues, catalogue_verified=accepted
    )
    # A complete known state below an unlock proves future milestones have not
    # happened yet. Keep these zero counters comparable across a TH/BH promotion;
    # otherwise the promotion itself disappears from completed-upgrade history.
    known_keys = tuple(
        sorted(
            f"{d.key}:{t.target}"
            for d in definitions
            if d.key in comparable_definitions and d.key not in unknown_definitions
            for t in d.transitions
        )
    )
    seasonal = None
    if not _seasonal_scope and any(d.classification != "permanent" for d in all_definitions):
        seasonal = project(
            catalogue,
            village,
            hall,
            original_records,
            sections,
            observation_consistent=observation_consistent,
            context=context,
            level_progress=level_progress,
            _seasonal_scope=True,
        )
    return Projection(
        catalogue.version,
        village,
        hall,
        tuple(views) + (seasonal.objects if seasonal is not None else ()),
        result,
        tuple(work),
        tuple(sorted(completed.items())),
        tuple(issues),
        tuple(sorted(scope.items())),
        known_keys,
        tuple(
            (
                category,
                progress(
                    tuple(s for s in progress_states if s.category == category),
                    scope_complete=not issues,
                    catalogue_verified=accepted,
                ),
            )
            for category in sorted({s.category for s in progress_states})
        ),
        seasonal,
        tuple(sorted(intrinsic_capacities.items())),
    )


def percentage(value: Decimal | None) -> str | None:
    if value is None:
        return None
    from app.village.calculations import display_percent

    return display_percent(value)
