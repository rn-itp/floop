# ABOUTME: Run aliases: the format of a name and normalising it to lowercase. Pure functions;
# ABOUTME: the database enforces uniqueness.
import re

MAX_LENGTH = 40
_VALID = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
FORMAT = (
    f"lowercase letters, digits, '.', '_' and '-', starting with a letter or digit, "
    f"at most {MAX_LENGTH} characters"
)


class AliasError(ValueError):
    """A name that is not a valid alias."""


def normalise(name: str) -> str:
    """The name lowercased; AliasError if it is not a valid alias."""
    lowered = name.lower()
    if len(lowered) > MAX_LENGTH or not _VALID.fullmatch(lowered):
        raise AliasError(f"bad alias {name!r}: use {FORMAT}")
    return lowered
