# ABOUTME: Unit tests for run aliases: which names are valid, lowercasing, the 40-character
# ABOUTME: limit, and the shape of the fallback name.
from datetime import date

import pytest

from floop.aliases import AliasError, fallback_name, normalise

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "name", ["a", "ff-11", "docs.fix", "my_run", "0abc", "a" * 40, "release-notes-20261117-a1b2"]
)
def test_valid_names_are_kept(name):
    assert normalise(name) == name


@pytest.mark.parametrize(
    ("name", "stored"), [("FF-11", "ff-11"), ("Docs.Fix", "docs.fix"), ("ABC_1", "abc_1")]
)
def test_names_are_lowercased(name, stored):
    assert normalise(name) == stored


@pytest.mark.parametrize(
    "name",
    ["", "bad name", "-a", ".a", "_a", "a/b", "a:b", "ä", "a\n", " a", "a" * 41, "a+b", "ff 11"],
)
def test_invalid_names_are_refused(name):
    with pytest.raises(AliasError, match="bad name"):
        normalise(name)


def test_forty_characters_is_the_limit_after_lowercasing():
    assert normalise("A" * 40) == "a" * 40
    with pytest.raises(AliasError):
        normalise("A" * 41)


def test_fallback_shape():
    name = fallback_name("toy", date(2026, 11, 17), "a1b2")
    assert name == "toy-20261117-a1b2"
    assert normalise(name) == name


def test_fallback_of_a_long_or_odd_flow_name_is_still_valid():
    for flow in ["x" * 80, "Release_Notes", "_hidden", "---", "a b"]:
        name = fallback_name(flow, date(2026, 1, 2), "00ff")
        assert normalise(name) == name
        assert name.endswith("-20260102-00ff")
        assert len(name) <= 40
