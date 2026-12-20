"""Exposure lifetimes, read projections and daily patch selection."""

from bisect import bisect_left
from collections import defaultdict
from functools import partial

from dependencies import roots_by_package
from versions import package_key, version_key


def _installed_key(item):
    return version_key(item["version"], item.get("ecosystem", "plain"))


def frozen(s, did, day):
    return any(f["from"] <= day <= f["until"] for f in s.get("freezes", {}).get(did, ()))


def _affected(advisory, version):
    if advisory.get("withdrawn_day") is not None:
        return False
    ecosystem = advisory.get("ecosystem", "plain")
    for interval in advisory["ranges"]:
        start, end = interval["introduced"], interval["fixed"]
        if (start is None or version_key(start, ecosystem) <= version) and (
            end is None or version < version_key(end, ecosystem)
        ):
            return True
    return False


def refresh(s, deployment_id=None, advisory_id=None):
    """Reconcile at a single moment and return deployments with changed openings."""
    changed = set()
    ids = s["deployments"] if deployment_id is None else (deployment_id,)
    if advisory_id is not None:
        advisory = s["advisories"][advisory_id]
        package = package_key(advisory)
        for did in ids:
            packages = s["deployments"][did]["packages"]
            item = next((p for p in packages if package_key(p) == package), None)
            exposed = item is not None and _affected(advisory, _installed_key(item))
            was_open = advisory_id in s["opened"].get(did, {})
            if exposed != was_open:
                changed.add(did)
                if exposed:
                    s["opened"].setdefault(did, {})[advisory_id] = s["day"]
                else:
                    del s["opened"][did][advisory_id]
        return changed

    for did in ids:
        packages = s["deployments"][did]["packages"]
        running = {package_key(item): _installed_key(item) for item in packages}
        previous = s["opened"].get(did, {})
        # Moving between two affected versions preserves the original opening,
        # even when they belong to separate ranges of the same advisory.
        current = {}
        for aid, advisory in s["advisories"].items():
            version = running.get(package_key(advisory))
            if version is not None and _affected(advisory, version):
                current[aid] = previous.get(aid, s["day"])
        if previous != current:
            changed.add(did)
        s["opened"][did] = current
    return changed


def accepted_until(s, did, aid, day):
    periods = s.get("acceptances", {}).get(did, {}).get(aid)
    if not periods:
        return None
    return max((a["until"] for a in periods if a["from"] <= day <= a["until"]),
               default=None)


def _exploited(advisory, day):
    since = advisory["exploited_day"]
    return since is not None and since <= day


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
        accepted = s.get("acceptances", {}).get(did, {})
        count += len(opened)
        for aid, start in opened.items():
            advisory = s["advisories"][aid]
            flagged = _exploited(advisory, day)
            exploited += flagged
            if aid in accepted and accepted_until(s, did, aid, day) is not None:
                continue
            severity = advisory["severity"]
            late = day > start + _grace(severity)
            overdue += late
            risk += criticality * severity * (10 if flagged else 1) * (5 if late else 1)
    return dict(day=day, open_exposures=count, overdue=overdue,
                exploited_open=exploited, risk=risk)


def exposures(s, team_id, deployment_id, after, limit, ecosystem=None):
    """Return one page after the exclusive pair of IDs, within caller scope."""
    cursor = tuple(after.split("/")) if after is not None else ("", "")
    ids = sorted(s["opened"]) if deployment_id is None else (deployment_id,)
    rows = []
    for did in ids:
        dep = s["deployments"][did]
        if did < cursor[0] or (team_id is not None and dep["team_id"] != team_id):
            continue
        opened = s["opened"].get(did, {})
        running = {package_key(item): item["version"] for item in dep["packages"]}
        via = None
        for aid in sorted(opened):
            if (did, aid) <= cursor:
                continue
            advisory = s["advisories"][aid]
            eco = advisory.get("ecosystem", "plain")
            if ecosystem is not None and eco != ecosystem:
                continue
            if len(rows) == limit:
                return {"exposures": rows, "has_more": True}
            if via is None:
                via = roots_by_package(s, dep["packages"])
            package = advisory["package"]
            deadline = opened[aid] + _grace(advisory["severity"])
            until = accepted_until(s, did, aid, s["day"])
            rows.append({
                "deployment_id": did, "advisory_id": aid, "package": package,
                "via": via[package_key(advisory)],
                "ecosystem": eco, "version": running[package_key(advisory)], "opened_day": opened[aid],
                "fix_by": deadline, "exploited": _exploited(advisory, s["day"]),
                "accepted_until": until,
                "overdue": until is None and s["day"] > deadline,
            })
    return {"exposures": rows, "has_more": False}


def _release_events(releases, advisories):
    """Sweep from newest to oldest, testing only where exposure sets change.

    A half-open interval [lo, hi) starts affecting the sweep at hi - 1 and
    stops at lo - 1. Union overlapping intervals per advisory before emitting
    changes so no advisory can count twice. Share this work across deployments.
    """
    if not advisories:
        return []
    order = partial(version_key, ecosystem=advisories[0].get("ecosystem", "plain"))
    versions = sorted(releases, key=order)
    if not versions:
        return []
    keys = list(map(order, versions))
    events = {len(keys) - 1: []}
    for advisory in advisories:
        intervals = []
        for interval in advisory["ranges"]:
            start, end = interval["introduced"], interval["fixed"]
            lo = 0 if start is None else bisect_left(keys, order(start))
            hi = len(keys) if end is None else bisect_left(keys, order(end))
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
    return [(keys[i], versions[i], events[i]) for i in sorted(events, reverse=True)]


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
    for key, version, changes in events:
        if key <= current:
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
    """Independent releases can be ranked directly, others require joint planning."""
    if not slots:
        return []
    # Never remove actual exposures when computing a temporary planning view.
    active = {aid: adv for aid, adv in s["advisories"].items()
              if adv.get("withdrawn_day") is None}
    opened = s["opened"].copy()
    for did, periods in s.get("acceptances", {}).items():
        if did in opened:
            opened[did] = {aid: start for aid, start in opened[did].items()
                           if aid not in periods or accepted_until(s, did, aid, day) is None}
    # Scoring still needs the original opening dates when an acceptance
    # expires before the deployment's next maintenance window.
    s = dict(s, opened=opened, all_opened=s["opened"], advisories=active)
    if s.get("requires") or s.get("acceptances"):
        import planner
        return planner.plan(s, day, slots, frozen=frozen, release_events=_release_events,
                            projected_cost=_projected_cost)
    groups = defaultdict(list)
    for advisory in s["advisories"].values():
        groups[package_key(advisory)].append(advisory)
    events = {}
    targets = {}
    bundles = defaultdict(list)
    for did, opened in s["opened"].items():
        dep = s["deployments"][did]
        if not opened or day % 7 not in dep["windows"] or frozen(s, did, day):
            continue
        # Delaying until the next available window incurs at least this gap.
        gap = min((weekday - day) % 7 or 7 for weekday in dep["windows"])
        exposed = defaultdict(dict)
        for aid, start in opened.items():
            exposed[package_key(s["advisories"][aid])][aid] = start
        for item in dep["packages"]:
            package = package_key(item)
            if package not in exposed:
                continue
            if package not in events:
                yanked = set(s.get("yanked", {}).get(package, ()))
                releases = (v for v in s["releases"][package] if v not in yanked)
                events[package] = _release_events(releases, groups[package])
            # Identical installations often share exposure histories. Within
            # this plan criticality scales the gain but cannot change the target.
            history = exposed[package]
            key = package, item["version"], gap, frozenset(history.items())
            if key not in targets:
                targets[key] = _best_upgrade(
                    _installed_key(item), history, day, gap,
                    groups[package], events[package],
                )
            best = targets[key]
            if best is not None:
                (gain, count), version = best
                eco = item.get("ecosystem", "plain")
                slot = (package, version, did if eco == "plain" else "")
                upgrade = dict(deployment_id=did, ecosystem=eco,
                               package=item["package"], version=version)
                bundles[slot].append((gain * dep["criticality"], count, upgrade))

    # With spare slots, rule 4 requires every fixable deployment/package
    # to receive an upgrade, even if the target opens a costlier exposure.
    # At capacity, avoid adding harmful upgrades to a shared slot.
    spare = len(bundles) < slots
    choices = []
    for slot, members in bundles.items():
        selected = members if spare else [m for m in members if m[0] >= 0]
        if not selected:
            selected = [max(members, key=lambda m: (m[0], m[1], m[2]["deployment_id"]))]
        gain = sum(m[0] for m in selected)
        count = sum(m[1] for m in selected)
        upgrades = sorted((m[2] for m in selected), key=lambda u: u["deployment_id"])
        choices.append((-gain, -count, slot, upgrades))
    return [upgrade for *_, group in sorted(choices)[:slots] for upgrade in group]
