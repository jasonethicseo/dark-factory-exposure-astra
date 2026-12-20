"""Ecosystem-specific order keys. Persist the supplied spelling separately."""

from functools import lru_cache
import re


ECOSYSTEMS = ("plain", "wren", "heron", "crane")
_N = r"(?:0|[1-9][0-9]{0,8})"
_TRIPLE = rf"{_N}\.{_N}\.{_N}"
_IDS = r"[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*"
_WREN = re.compile(rf"({_TRIPLE})(?:-({_IDS}))?(?:\+{_IDS})?")
_HERON = re.compile(rf"(?:({_N})!)?({_N}(?:\.{_N}){{0,4}})(?:(a|b|rc|\.post|\.dev)({_N}))?")
_SUFFIX = (".dev", "a", "b", "rc", None, ".post")
_CRANE = re.compile(rf"(?:({_N}):)?([0-9][0-9A-Za-z.+~]*)(?:-([0-9A-Za-z.+~]+))?")
_RANK = {"~": -1, ".": 128, "+": 129}


def package_key(record):
    """Package names cannot contain a slash. Preserve legacy plain storage keys."""
    eco = record.get("ecosystem", "plain")
    name = record["package"]
    return name if eco == "plain" else eco + "/" + name


def _crane_part(part):
    # Each pair is (non-digits including an end marker, numeric value).
    # A final empty pair distinguishes a trailing tilde from a trailing letter.
    pairs = []
    for chars, digits in re.findall(r"([^0-9]*)([0-9]*)", part):
        if len(digits) > 9:
            raise ValueError("Crane digit run too long")
        ranks = tuple(_RANK.get(ch, ord(ch)) for ch in chars) + (0,)
        pairs.append((ranks, int(digits or "0")))
    return tuple(pairs)


def version_key(text, ecosystem="plain"):
    if not isinstance(text, str) or len(text) > 64 or ecosystem not in ECOSYSTEMS:
        raise ValueError("Invalid version or ecosystem")
    return _parse(text, ecosystem)


@lru_cache(maxsize=16384)
def _parse(text, ecosystem):
    if ecosystem == "plain" and re.fullmatch(_TRIPLE, text):
        return tuple(map(int, text.split(".")))
    if ecosystem == "wren" and (match := _WREN.fullmatch(text)):
        release, pre = match.groups()
        identifiers = []
        for item in pre.split(".") if pre else ():
            if item.isdigit():
                if not re.fullmatch(_N, item):
                    raise ValueError("Invalid wren number")
                identifiers.append((1, int(item)))
            else:
                identifiers.append((0, item))
        return tuple(map(int, release.split("."))), pre is None, tuple(identifiers)
    if ecosystem == "heron" and (match := _HERON.fullmatch(text)):
        epoch, release, suffix, number = match.groups()
        parts = tuple(map(int, release.split(".")))
        return int(epoch or 0), parts + (0,) * (5 - len(parts)), _SUFFIX.index(suffix), int(number or 0)
    if ecosystem == "crane" and (match := _CRANE.fullmatch(text)):
        epoch, upstream, revision = match.groups()
        return int(epoch or 0), _crane_part(upstream), _crane_part(revision or "0")
    raise ValueError("Invalid version")
