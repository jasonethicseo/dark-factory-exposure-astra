"""Exposure lifetimes, read projections and daily patch selection."""

from bisect import bisect_left
from collections import defaultdict
from functools import lru_cache

from validation import version_key


# Only cache parsing, never a result tied to a particular fleet or publication.
_version = lru_cache(maxsize=16384)(version_key)


def _affected(advisory, version):
    for interval in advisory["ranges"]:
        start, end = interval["introduced"], interval["fixed"]
        if (start is None or _version(start) <= version) and (
            end is None or version < _version(end)
        ):
            return True
    return False


def refresh(s, deployment_id=None, advisory_id=None):
    """Reconcile a replacement scan, a single publication, or the whole fleet."""
    if advisory_id is not None:
        # Publishing a new advisory can only add exposures.
        advisory = s["advisories"][advisory_id]
        for did, dep in s["deployments"].items():
            for item in dep["packages"]:
                if item["package"] == advisory["package"]:
                    if _affected(advisory, _version(item["version"])):
                        s["opened"].setdefault(did, {}).setdefault(advisory_id, s["day"])
                    break
        return

    ids = s["deployments"] if deployment_id is None else (deployment_id,)
    for did in ids:
        packages = s["deployments"][did]["packages"]
        running = {item["package"]: _version(item["version"]) for item in packages}
        previous = s["opened"].get(did, {})
        # Moving between two affected versions preserves the original opening,
        # even when they belong to separate ranges of the same advisory.
        current = {}
        for aid, advisory in s["advisories"].items():
            version = running.get(advisory["package"])
            if version is not None and _affected(advisory, version):
                current[aid] = previous.get(aid, s["day"])
        s["opened"][did] = current


def _grace(severity):
    if severity >= 90:
        return 7
    if severity >= 70:
        return 30
    if severity >= 40:
        return 90
    return 180


def summary(s):
    """Use current criticality and flags, including changes since the last scan."""
    count = overdue = exploited = risk = 0
    day = s["day"]
    for did, opened in s["opened"].items():
        criticality = s["deployments"][did]["criticality"]
        count += len(opened)
        for aid, start in opened.items():
            advisory = s["advisories"][aid]
            severity = advisory["severity"]
            late = day > start + _grace(severity)
            flagged = advisory["exploited_day"] is not None
            overdue += late
            exploited += flagged
            risk += criticality * severity * (10 if flagged else 1) * (5 if late else 1)
    return dict(day=day, open_exposures=count, overdue=overdue,
                exploited_open=exploited, risk=risk)


def exposures(s, team_id, deployment_id, after, limit):
    """Return one page after the exclusive pair of IDs, within caller scope."""
    cursor = tuple(after.split("/")) if after is not None else ("", "")
    ids = sorted(s["opened"]) if deployment_id is None else (deployment_id,)
    rows = []
    for did in ids:
        dep = s["deployments"][did]
        if did < cursor[0] or (team_id is not None and dep["team_id"] != team_id):
            continue
        opened = s["opened"].get(did, {})
        running = {item["package"]: item["version"] for item in dep["packages"]}
        for aid in sorted(opened):
            if (did, aid) <= cursor:
                continue
            if len(rows) == limit:
                return {"exposures": rows, "has_more": True}
            advisory = s["advisories"][aid]
            package = advisory["package"]
            deadline = opened[aid] + _grace(advisory["severity"])
            rows.append({
                "deployment_id": did, "advisory_id": aid, "package": package,
                "version": running[package], "opened_day": opened[aid],
                "fix_by": deadline, "exploited": advisory["exploited_day"] is not None,
                "overdue": s["day"] > deadline,
            })
    return {"exposures": rows, "has_more": False}


def _release_events(releases, advisories):
    """Sweep from newest to oldest, testing only where exposure sets change.

    A half-open interval [lo, hi) starts affecting the sweep at hi - 1 and
    stops at lo - 1. Union overlapping intervals per advisory before emitting
    changes so no advisory can count twice. Share this work across deployments.
    """
    versions = sorted(releases, key=_version)
    keys = list(map(_version, versions))
    events = {len(keys) - 1: []}
    for advisory in advisories:
        intervals = []
        for interval in advisory["ranges"]:
            start, end = interval["introduced"], interval["fixed"]
            lo = 0 if start is None else bisect_left(keys, _version(start))
            hi = len(keys) if end is None else bisect_left(keys, _version(end))
            if lo < hi:
                intervals.append((lo, hi))
        merged = []
        for lo, hi in sorted(intervals):
            if merged and lo <= merged[-1][1]:
                left, right = merged[-1]
                merged[-1] = left, max(hi, right)
            else:
                merged.append((lo, hi))
        aid = advisory["advisory_id"]
        for lo, hi in merged:
            events.setdefault(hi - 1, []).append((aid, 1))
            if lo:
                events.setdefault(lo - 1, []).append((aid, -1))
    return [(versions[i], events[i]) for i in sorted(events, reverse=True)]


def _projected_cost(advisory, start, day, horizon):
    """Estimate loss per criticality point in thousandths, including deadlines."""
    severity = advisory["severity"]
    deadline = start + _grace(severity)
    late_days = min(horizon, max(0, day + horizon - 1 - deadline))
    # A bounded premium for potential exploitation, capped at twice base
    # risk. Confirmed exploitation carries the full tenfold multiplier.
    factor = 10000 if advisory["exploited_day"] is not None else 1000 + advisory["likelihood"]
    # Weight today's known risk more heavily than later, uncertain days.
    # Count future escalation only until the next opportunity to intervene.
    today = 5 if day > deadline else 1
    return severity * factor * (2 * today + horizon + 4 * late_days)


def _best_upgrade(current, opened, day, horizon, advisories, events):
    costs = {}
    before = open_count = 0
    for advisory in advisories:
        aid = advisory["advisory_id"]
        cost = _projected_cost(advisory, opened.get(aid, day), day, horizon)
        costs[aid] = cost
        if aid in opened:
            before += cost
            open_count += 1

    best = None
    residual = remaining = affected = 0
    for version, changes in events:
        if _version(version) <= current:
            break
        for aid, delta in changes:
            residual += delta * costs[aid]
            affected += delta
            if aid in opened:
                remaining += delta
        if remaining == open_count:
            continue
        # On ties prefer fewer exposures, then the newest release (seen first).
        score = (before - residual, open_count - affected)
        if best is None or score > best[0]:
            best = score, version
            if not affected:
                break
    return best


def plan(s, day, slots):
    """Choose one target per deployment/package, then rank net loss avoided."""
    if not slots:
        return []
    groups = defaultdict(list)
    for advisory in s["advisories"].values():
        groups[advisory["package"]].append(advisory)
    events = {}
    targets = {}
    candidates = []
    for did, opened in s["opened"].items():
        dep = s["deployments"][did]
        if not opened or day % 7 not in dep["windows"]:
            continue
        # Delaying until the next available window incurs at least this gap.
        gap = min((weekday - day) % 7 or 7 for weekday in dep["windows"])
        exposed = defaultdict(dict)
        for aid, start in opened.items():
            exposed[s["advisories"][aid]["package"]][aid] = start
        for item in dep["packages"]:
            package = item["package"]
            if package not in exposed:
                continue
            if package not in events:
                events[package] = _release_events(s["releases"][package], groups[package])
            # Identical installations often share exposure histories. Within
            # this plan criticality scales the gain but cannot change the target.
            history = exposed[package]
            key = package, item["version"], gap, frozenset(history.items())
            if key not in targets:
                targets[key] = _best_upgrade(
                    _version(item["version"]), history, day, gap,
                    groups[package], events[package],
                )
            best = targets[key]
            if best is not None:
                (gain, count), version = best
                candidates.append((-gain * dep["criticality"], -count, did, package, version))

    # Even a zero or negative net gain is required if it closes an exposure
    # and capacity remains (§1 rule 4).
    return [
        {"deployment_id": did, "package": package, "version": version}
        for _, _, did, package, version in sorted(candidates)[:slots]
    ]
