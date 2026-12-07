import copy
import hashlib

import pytest
from test_release_regressions import complete_payload

from app.api.exceptions import ClashApiMalformed
from app.api.war_validation import validate_war
from app.services.report_integrity import report_integrity


@pytest.mark.parametrize(
    "case",
    [
        "state",
        "size",
        "expected",
        "time",
        "time_order",
        "side",
        "roster",
        "member",
        "tag",
        "position",
        "name",
        "townhall",
        "attacks",
        "attack",
        "order",
        "stars",
        "percent",
        "identity",
        "counter",
    ],
)
def test_malformed_payload_rejected_without_database_writes(case):
    payload = copy.deepcopy(complete_payload())
    member = payload["clan"]["members"][0]
    attack = member["attacks"][0]
    if case == "state":
        payload["state"] = "invalid"
    elif case == "size":
        payload["teamSize"] = True
    elif case == "expected":
        payload["attacksPerMember"] = False
    elif case == "time":
        payload["endTime"] = "invalid"
    elif case == "time_order":
        payload["startTime"] = "20260928T120000.000Z"
    elif case == "side":
        payload["opponent"] = {}
    elif case == "roster":
        payload["clan"]["members"] = None
    elif case == "member":
        payload["clan"]["members"] = [None]
    elif case == "tag":
        member["tag"] = None
    elif case == "position":
        member["mapPosition"] = True
    elif case == "name":
        member["name"] = "X" * 129
    elif case == "townhall":
        member["townhallLevel"] = -1
    elif case == "attacks":
        member["attacks"] = None
    elif case == "attack":
        member["attacks"] = [None]
    elif case == "order":
        attack["order"] = True
    elif case == "stars":
        attack["stars"] = True
    elif case == "percent":
        attack["destructionPercentage"] = 101
    elif case == "identity":
        attack["attackerTag"] = "#FOREIGN"
    elif case == "counter":
        payload["clan"]["attacks"] = 0
    with pytest.raises(ClashApiMalformed):
        validate_war(payload)


def test_corrupt_and_missing_report_are_not_ready(tmp_path):
    path = tmp_path / "corrupt.xlsx"
    assert report_integrity(str(path), None) == "MISSING"
    path.write_bytes(b"not a workbook")
    assert report_integrity(str(path), None) == "CORRUPT"
    assert report_integrity(str(path), hashlib.sha256(path.read_bytes()).hexdigest()) == "CORRUPT"
    path.write_bytes(b"")
    assert report_integrity(str(path), None) == "CORRUPT"
