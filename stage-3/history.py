"""End-of-day views over a service whose accepted write days never decrease."""

import base64
import json
import re
import zlib
from bisect import bisect_right


def parse_day(state, values):
    if values is None:
        return state["day"]
    if len(values) != 1 or not re.fullmatch("[0-9]+", values[0]):
        raise ValueError
    day = int(values[0].lstrip("0") or "0")
    if not state["history"]["floor"] <= day <= state["day"]:
        raise ValueError
    return day


def remember(state, did, day, changes):
    """Save the pre-write state once, just before the first mutation of the day.

    Later scans on that same day must not overwrite the previous day's record.
    Compress individual records so repeated identifiers and package fields do
    not multiply the in-memory fleet size by the length of the quarter.
    """
    if day <= state["history"]["floor"]:
        return
    days = state["change_days"].setdefault(did, [])
    if days and days[-1] == day:
        return
    days.append(day)
    key = f"{did}/{day}"
    pair = state["deployments"][did], state["opened"].get(did, {})
    payload = json.dumps(pair, separators=(",", ":")).encode()
    state["before"][key] = base64.b64encode(zlib.compress(payload, 1)).decode()
    changes.extend([("change_days", did), ("before", key)])


def lookup(state, did, day):
    """The first write strictly after day captured that day's final scan."""
    days = state["change_days"].get(did, ())
    i = bisect_right(days, day)
    if i == len(days):
        return state["deployments"][did], state["opened"].get(did, {})
    data = state["before"][f"{did}/{days[i]}"]
    return json.loads(zlib.decompress(base64.b64decode(data)))


def view(state, day, did=None, team=None):
    if day == state["day"]:
        return state

    # Publication can add an opening between scans, but cannot remove one.
    # Filter out future publications and hide later exploit flags.
    advisories = {}
    for aid, advisory in state["advisories"].items():
        if advisory["published_day"] <= day:
            flagged = advisory["exploited_day"]
            if flagged is not None and flagged > day:
                advisory = dict(advisory, exploited_day=None)
            advisories[aid] = advisory

    deployments, opened = {}, {}
    for name in (did,) if did is not None else state["deployments"]:
        if team and state["deployments"][name]["team_id"] != team:
            continue
        deployments[name], starts = lookup(state, name, day)
        opened[name] = {aid: start for aid, start in starts.items() if start <= day}
    return dict(state, day=day, deployments=deployments, opened=opened, advisories=advisories)
