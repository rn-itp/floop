# ABOUTME: Unit tests for run aliases: which names are valid, lowercasing and the 40-character
# ABOUTME: limit.
import pytest

from floop.aliases import AliasError, normalise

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
    with pytest.raises(AliasError, match="bad alias"):
        normalise(name)


def test_forty_characters_is_the_limit_after_lowercasing():
    assert normalise("A" * 40) == "a" * 40
    with pytest.raises(AliasError):
        normalise("A" * 41)
