# ABOUTME: Run aliases: the format of a name, normalising it to lowercase, and the fallback name
# ABOUTME: `<flow>-<YYYYMMDD>-<4 hex>`. Pure functions; the database enforces uniqueness.
import re
from datetime import date

MAX_LENGTH = 40
_VALID = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
_FALLBACK_SUFFIX_LENGTH = len("-20261117-a1b2")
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
        raise AliasError(f"bad name {name!r}: use {FORMAT}")
    return lowered


def fallback_name(flow: str, day: date, random_part: str) -> str:
    """`<flow>-<YYYYMMDD>-<random_part>`; the flow part is cleaned and cut to keep it valid."""
    cleaned = re.sub(r"[^a-z0-9._-]", "-", flow.lower()).lstrip("._-")
    prefix = (cleaned[: MAX_LENGTH - _FALLBACK_SUFFIX_LENGTH] or "run").rstrip("-") or "run"
    return normalise(f"{prefix}-{day:%Y%m%d}-{random_part}")
