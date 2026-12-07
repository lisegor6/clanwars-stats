"""Conservative structural validation; incomplete rosters are never COMPLETE.

Fixtures are synthetic contract examples, not claimed captured live responses.
"""

import re
from datetime import UTC, date, datetime
from typing import Any

from app.api.exceptions import ClashApiMalformed


def validate_war(payload: dict[str, Any], *, cwl: bool = False) -> bool:
    if payload.get("state") == "notInWar" and not cwl:
        return False
    if payload.get("state") not in {"preparation", "inWar", "warEnded"}:
        raise ClashApiMalformed("Invalid war state")
    size = payload.get("teamSize")
    expected = payload.get("attacksPerMember", 1 if cwl else 2)
    if not isinstance(size, int) or isinstance(size, bool) or not 1 <= size <= 100:
        raise ClashApiMalformed("Invalid team size")
    if not isinstance(expected, int) or isinstance(expected, bool) or not 1 <= expected <= 10:
        raise ClashApiMalformed("Invalid expected attacks")
    times = []
    for key in ("preparationStartTime", "startTime", "endTime"):
        value = payload.get(key)
        if value is not None:
            try:
                times.append(datetime.strptime(value, "%Y%m%dT%H%M%S.%fZ").replace(tzinfo=UTC))
            except (ValueError, TypeError) as exc:
                raise ClashApiMalformed("Invalid war timestamp") from exc
    if times != sorted(times):
        raise ClashApiMalformed("Conflicting war times")
    complete = True
    global_orders: set[int] = set()
    for key in ("clan", "opponent"):
        side = payload.get(key)
        if (
            not isinstance(side, dict)
            or not isinstance(side.get("tag"), str)
            or not side["tag"].startswith("#")
        ):
            raise ClashApiMalformed("Missing war side identity")
        members = side.get("members")
        if not isinstance(members, list) or len(members) > size:
            raise ClashApiMalformed("Invalid war roster")
        complete &= len(members) == size
        total = side.get("attacks")
        if total is not None:
            if (
                not isinstance(total, int)
                or isinstance(total, bool)
                or not 0 <= total <= size * expected
            ):
                raise ClashApiMalformed("Invalid cumulative attack count")
            observed = sum(
                len(member.get("attacks", []))
                for member in members
                if isinstance(member, dict) and isinstance(member.get("attacks", []), list)
            )
            if observed > total:
                raise ClashApiMalformed("Cumulative counter contradicts attacks")
            complete &= observed == total
        tags: set[str] = set()
        positions: set[int] = set()
        for member in members:
            if not isinstance(member, dict):
                raise ClashApiMalformed("Invalid member")
            tag, position = member.get("tag"), member.get("mapPosition")
            name, townhall = member.get("name"), member.get("townhallLevel")
            if (name is not None and (not isinstance(name, str) or not 1 <= len(name) <= 128)) or (
                townhall is not None
                and (
                    not isinstance(townhall, int)
                    or isinstance(townhall, bool)
                    or not 1 <= townhall <= 100
                )
            ):
                raise ClashApiMalformed("Invalid member name/town hall")
            if not isinstance(tag, str) or not tag.startswith("#") or tag in tags:
                raise ClashApiMalformed("Invalid or duplicate member identity")
            if (
                not isinstance(position, int)
                or isinstance(position, bool)
                or not 1 <= position <= size
                or position in positions
            ):
                raise ClashApiMalformed("Invalid or duplicate map position")
            tags.add(tag)
            positions.add(position)
            attacks = member.get("attacks", [])
            if not isinstance(attacks, list) or len(attacks) > expected:
                raise ClashApiMalformed("Invalid attacks list")
            for attack in attacks:
                if not isinstance(attack, dict):
                    raise ClashApiMalformed("Invalid attack")
                order = attack.get("order")
                stars, percentage = attack.get("stars"), attack.get("destructionPercentage")
                if (
                    not isinstance(order, int)
                    or isinstance(order, bool)
                    or order < 1
                    or order in global_orders
                ):
                    raise ClashApiMalformed("Invalid attack order")
                global_orders.add(order)
                if (
                    not isinstance(stars, int)
                    or isinstance(stars, bool)
                    or not 0 <= stars <= 3
                    or not isinstance(percentage, (float, int))
                    or isinstance(percentage, bool)
                    or not 0 <= percentage <= 100
                ):
                    raise ClashApiMalformed("Invalid attack result")
                if (
                    not isinstance(attack.get("defenderTag"), str)
                    or attack.get("attackerTag", tag) != tag
                ):
                    raise ClashApiMalformed("Invalid attack identity")
    return bool(complete)


def final_snapshot_complete(payload: dict[str, Any]) -> bool:
    """Recover a late normal snapshot only with explicit cumulative side counters.

    Full roster plus both side totals must account for every recorded attack;
    a summary-only response or missing counter cannot prove absence of attacks.
    """
    if payload.get("state") != "warEnded" or not validate_war(payload):
        return False
    if not all(payload.get(key) for key in ("preparationStartTime", "startTime", "endTime")):
        return False
    for key in ("clan", "opponent"):
        side = payload[key]
        total = side.get("attacks")
        if (
            not isinstance(total, int)
            or isinstance(total, bool)
            or total != sum(len(member.get("attacks", [])) for member in side["members"])
        ):
            return False
    return True


def validate_group(group: dict[str, Any]) -> None:
    season = group.get("season")
    if not isinstance(season, str) or not re.fullmatch(
        r"[0-9]{4}-(0[1-9]|1[0-2])(?:-[0-9]{2})?", season
    ):
        raise ClashApiMalformed("Invalid league season")
    if len(season) == 10:
        try:
            date.fromisoformat(season)
        except ValueError as exc:
            raise ClashApiMalformed("Invalid league season") from exc
    # Keep the API identity intact: truncating a dated season to its month
    # would merge distinct groups and their persisted reconciliation jobs.
    if group.get("state") not in {"preparation", "inWar", "ended"}:
        raise ClashApiMalformed("Invalid league group state")
    rounds = group.get("rounds")
    if not isinstance(rounds, list) or len(rounds) > 30:
        raise ClashApiMalformed("Invalid league rounds")
    for round_ in rounds:
        if (
            not isinstance(round_, dict)
            or not isinstance(round_.get("warTags"), list)
            or any(not isinstance(tag, str) or not tag.startswith("#") for tag in round_["warTags"])
        ):
            raise ClashApiMalformed("Invalid league round tags")
    clans = group.get("clans", [])
    if not isinstance(clans, list):
        raise ClashApiMalformed("Invalid league clans")
    for side in clans:
        if not isinstance(side, dict) or not isinstance(side.get("tag"), str):
            raise ClashApiMalformed("Invalid league clan identity")
        members = side.get("members", [])
        if not isinstance(members, list) or any(
            not isinstance(member, dict)
            or not isinstance(member.get("tag"), str)
            or not isinstance(member.get("name", member.get("tag")), str)
            for member in members
        ):
            raise ClashApiMalformed("Invalid league season roster")
