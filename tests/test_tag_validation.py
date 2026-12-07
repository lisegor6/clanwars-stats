import pytest

from app.api.clash_client import ClashApiClient


@pytest.mark.parametrize(
    ("raw", "normalized"),
    [("p0lyq2", "#P0LYQ2"), (" #P0LYQ2 ", "#P0LYQ2"), ("#2", "#2")],
)
def test_valid_tags_are_normalized(raw, normalized):
    assert ClashApiClient.normalized_tag(raw) == normalized


@pytest.mark.parametrize("raw", ["", "#", "#ABC123", "#P0LY-Q2", "##P0LYQ2"])
def test_invalid_tags_are_rejected(raw):
    with pytest.raises(ValueError):
        ClashApiClient.normalized_tag(raw)
