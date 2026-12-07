"""Independent audit regressions, extended; all input is synthetic."""

import json
import sys
from datetime import UTC, datetime

import pytest

from app.village.export import InvalidVillageExport, parse_export

NOW = datetime(2026, 10, 1, 12, tzinfo=UTC)


def parse(raw, received_at=NOW):
    return parse_export(raw, received_at=received_at, selected_tag="#P0LYQ2")


@pytest.mark.parametrize(
    "raw",
    ['{"units":[],"unknown":' + "1" * 5000 + "}", '{"units":[],"\\ud800":1}'],
    ids=["oversized-integer", "surrogate-object-key"],
)
def test_untrusted_json_is_rejected_with_domain_error(raw):
    with pytest.raises(InvalidVillageExport):
        parse(raw)


@pytest.mark.parametrize("sign", ["", "-"])
@pytest.mark.parametrize(
    "template",
    [
        '{"units":[],"unknown":NUMBER}',
        '{"units":[{"data":1,"lvl":1,"unknown":NUMBER}]}',
        '{"units":[],"unknown":{"nested":[NUMBER]}}',
        '{"units":[],"skins":[{"unknown":NUMBER}]}',
    ],
)
def test_long_integer_rejected_before_conversion_without_payload_reflection(sign, template):
    limit = sys.get_int_max_str_digits()
    raw = template.replace("NUMBER", sign + "9" * 5000)
    with pytest.raises(InvalidVillageExport) as error:
        parse(raw)
    assert "999999" not in str(error.value)
    assert sys.get_int_max_str_digits() == limit


@pytest.mark.parametrize("surrogate", [r"\ud800", r"\udfff"])
@pytest.mark.parametrize(
    "template",
    [
        '{"units":[],"SURROGATE":1}',
        '{"units":[],"unknown":{"SURROGATE":1}}',
        '{"units":[{"data":1,"lvl":1,"SURROGATE":1}]}',
        '{"units":[{"data":1,"lvl":1,"unknown":"SURROGATE"}]}',
        '{"units":[],"skins":[{"SURROGATE":1}]}',
        '{"units":[],"skins":["SURROGATE"]}',
    ],
)
def test_surrogate_keys_values_details_extras_cosmetics_rejected(surrogate, template):
    with pytest.raises(InvalidVillageExport):
        parse(template.replace("SURROGATE", surrogate))


def test_unicode_scalar_keys_values_and_valid_surrogate_pair_preserved():
    result = parse(r'{"units":[{"data":1,"lvl":0,"имя":"😀"}],"\ud83d\ude00":{"поле":"кириллица"}}')
    assert json.loads(result.extra_json) == {"😀": {"поле": "кириллица"}}
    assert json.loads(result.records[0].details_json) == {"имя": "😀"}


@pytest.mark.parametrize("number", [-(2**63), 2**63 - 1])
def test_signed_int64_boundaries_work_in_unknown_fields(number):
    assert (
        json.loads(parse(json.dumps({"units": [], "unknown": number})).extra_json)["unknown"]
        == number
    )


@pytest.mark.parametrize("number", [-(2**63) - 1, 2**63])
def test_int64_outside_boundaries_rejected(number):
    with pytest.raises(InvalidVillageExport):
        parse(json.dumps({"units": [], "unknown": number}))


def test_timestamp_contract_and_existing_domain_messages_preserved():
    assert parse('{"units":[],"timestamp":0}').source_at == datetime(1970, 1, 1, tzinfo=UTC)
    assert (
        parse(
            '{"units":[],"timestamp":253402300799}', received_at=datetime.max.replace(tzinfo=UTC)
        ).source_at.year
        == 9999
    )
    with pytest.raises(InvalidVillageExport, match="Повторяющиеся"):
        parse('{"units":[],"units":[]}')
    with pytest.raises(InvalidVillageExport, match="1 MiB"):
        parse("x" * 1048577)
    with pytest.raises(ValueError, match="timezone-aware") as error:
        parse('{"units":[]}', received_at=NOW.replace(tzinfo=None))
    assert not isinstance(error.value, InvalidVillageExport)
