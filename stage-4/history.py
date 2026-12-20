"""Deployment history by effective day and by the day information arrived.

Every scan stores an immutable checkpoint of its packages and opening dates.
A delayed scan can supersede later checkpoints, but old ones stay readable.
Advisory revisions between checkpoints are applied in acceptance order.
"""

import base64
import json
import re
import zlib
from bisect import bisect_right

import fleet
from versions import package_key, version_key


def _number(values):
    if len(values) != 1 or not re.fullmatch("[0-9]+", values[0]):
        raise ValueError
    return int(values[0].lstrip("0") or "0")


def parse_dates(state, fields):
    day = state["day"]
    if "as_of" in fields:
        day = _number(fields["as_of"])
        if not state["history"]["floor"] <= day <= state["day"]:
            raise ValueError
    known = state["day"]
    if "known" in fields:
        known = _number(fields["known"])
        if "as_of" not in fields or not max(day, state["history"]["epoch"]) <= known <= state["day"]:
            raise ValueError
    return day, known


def _pack(data):
    payload = json.dumps(data, separators=(",", ":")).encode()
    return base64.b64encode(zlib.compress(payload, 1)).decode()


def _unpack(data):
    return json.loads(zlib.decompress(base64.b64decode(data)))


def initialize(state):
    """Save the boundary with Stage 3. Its earlier snapshots remain immutable."""
    state["history"].update(epoch=state["day"], serial=0)
    for did, dep in state["deployments"].items():
        state["baseline"][did] = _pack([dep, state["opened"].get(did, {})])
    for aid, advisory in state["advisories"].items():
        advisory.update(amended_day=None, withdrawn_day=None)
        state["revisions"][aid] = [[advisory["published_day"], 0, advisory.copy()]]


def _serial(state, changes):
    state["history"]["serial"] += 1
    changes.append(("history", "serial"))
    return state["history"]["serial"]


def revise(state, aid, day, changes):
    seq = _serial(state, changes)
    advisory = state["advisories"][aid]
    state["revisions"].setdefault(aid, []).append([day, seq, advisory.copy()])
    changes.append(("revisions", aid))
    state["day"] = day
    changed = fleet.refresh(state, advisory_id=aid)
    changes.extend(("opened", did) for did in changed)


def _events(state, start, end):
    """Only publications, amendments and withdrawals affect exposure lifetimes."""
    for revisions in state["revisions"].values():
        for day, seq, advisory in revisions:
            if seq and start <= day <= end:
                yield day, seq, advisory


def _advisories(state, day, known):
    result = {}
    for aid, revisions in state["revisions"].items():
        for effective, _, record in reversed(revisions):
            if effective <= day:
                since = state["advisories"][aid]["exploited_day"]
                if since is not None and (since > day or state["reported"].get(aid, since) > known):
                    since = None
                result[aid] = dict(record, exploited_day=since)
                break
    return result


def _checkpoint(state, did, day, known):
    """Pick the last scan known to the reader, including its last correction."""
    moment = (state["history"]["epoch"], 0)
    key = None
    for effective, seq, received, name in state["scans"].get(did, ()):
        if effective <= day and received <= known and (effective, seq) >= moment:
            moment, key = (effective, seq), name
    return moment, key


def _lookup(state, did, day, known):
    epoch = state["history"]["epoch"]
    if day < epoch:
        # Old-format snapshots capture the state BEFORE the first write of a day.
        days = state["change_days"].get(did, ())
        i = bisect_right(days, day)
        data = state["before"][f"{did}/{days[i]}"] if i < len(days) else state["baseline"][did]
        dep, opened = _unpack(data)
        return dep, {aid: d for aid, d in opened.items() if d <= day}, (epoch, 0)

    dep, opened = _unpack(state["baseline"][did])
    for effective, settings in state["settings"].get(did, ()):
        if effective > day:
            break
        dep.update(settings)
    moment, key = _checkpoint(state, did, day, known)
    if key is not None:
        dep["last_scan_day"] = moment[0]
        dep["packages"], opened = _unpack(state["before"][key])
    return dep, opened, moment


def deployment(state, did, day):
    if day == state["day"]:
        return state["deployments"][did]
    return _lookup(state, did, day, state["day"])[0]


def view(state, day, known, did=None, team=None):
    if day == state["day"]:
        return state
    # Group revisions by package once for the whole page or summary.
    events = {}
    for effective, seq, record in sorted(_events(state, state["history"]["epoch"], day)):
        events.setdefault(package_key(record), []).append(((effective, seq), record))
    deployments, opened = {}, {}
    for name in (did,) if did is not None else state["deployments"]:
        if team and state["deployments"][name]["team_id"] != team:
            continue
        dep, starts, moment = _lookup(state, name, day, known)
        for item in dep["packages"]:
            for when, record in events.get(package_key(item), ()):
                if when <= moment:
                    continue
                aid = record["advisory_id"]
                version = version_key(item["version"], item["ecosystem"])
                if fleet._affected(record, version):
                    starts.setdefault(aid, when[0])
                else:
                    starts.pop(aid, None)
        deployments[name], opened[name] = dep, starts
    return dict(state, day=day, deployments=deployments, opened=opened,
                advisories=_advisories(state, day, known))


def scan(state, did, day, packages, changes):
    """Insert a scan at the end of its effective day, replaying only this deployment."""
    received = max(day, state["day"])
    seq = _serial(state, changes)
    scans = state["scans"].setdefault(did, [])
    changes.extend([("scans", did), ("deployments", did), ("opened", did)])

    def save(effective, order, items, opened):
        key = f"scan/{order}/{seq}"
        state["before"][key] = _pack([items, opened])
        changes.append(("before", key))
        scans.append([effective, order, received, key])

    if day == received:
        state["day"] = day
        state["deployments"][did].update(packages=packages, last_scan_day=day)
        fleet.refresh(state, did)
        save(day, seq, packages, state["opened"][did])
        return

    # Only the last correction for each later scan belongs to this timeline.
    later = {(d, order): key for d, order, _, key in scans if d > day}
    events = list(_events(state, day + 1, received))
    events.extend((d, order, key) for (d, order), key in later.items())
    snapshot = view(state, day, received, did)
    dep = snapshot["deployments"][did]
    dep.update(packages=packages, last_scan_day=day)
    fleet.refresh(snapshot, did)
    save(day, seq, packages, snapshot["opened"][did])
    for effective, order, event in sorted(events):
        snapshot["day"] = effective
        if isinstance(event, dict):
            aid = event["advisory_id"]
            snapshot["advisories"][aid] = event
            fleet.refresh(snapshot, advisory_id=aid)
        else:
            items, previous = _unpack(state["before"][event])
            dep.update(packages=items, last_scan_day=effective)
            fleet.refresh(snapshot, did)
            opened = snapshot["opened"][did]
            if opened != previous:
                save(effective, order, items, opened)

    # Settings follow their own timeline. A late scan cannot undo a change.
    state["deployments"][did].update(packages=dep["packages"], last_scan_day=dep["last_scan_day"])
    state["opened"][did] = snapshot["opened"][did]
