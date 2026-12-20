"""Plan simultaneous upgrades, accounting for both clients and dependencies.

A domain is a set of release indices stored as bits, least significant first.
A selected release restricts the domains of its neighbors in both directions.
Only a package whose current version has been ruled out must be upgraded.
"""

from bisect import bisect_left
from collections import defaultdict
from math import lcm

from dependencies import dependency_key
from versions import package_key, version_key


class Catalog:
    """Immutable release order and compatibility information shared by the fleet."""

    def __init__(self, state):
        self.text = {}
        self.keys = {}
        self.bits = {}
        self.available = {}
        self.requires = defaultdict(dict)
        self.needs = defaultdict(lambda: defaultdict(int))
        self.clients = defaultdict(list)
        self.compatible = {}
        for p, versions in state["releases"].items():
            eco = p.partition("/")[0] if "/" in p else "plain"
            entries = sorted((version_key(v, eco), v) for v in versions)
            self.text[p] = [text for _, text in entries]
            self.keys[p] = [key for key, _ in entries]
            self.bits[p] = {key: 1 << i for i, (key, _) in enumerate(entries)}
            yanked = set(state.get("yanked", {}).get(p, ()))
            self.available[p] = sum(1 << i for i, (_, v) in enumerate(entries) if v not in yanked)

        for p, releases in state.get("requires", {}).items():
            eco = p.partition("/")[0] if "/" in p else "plain"
            for text, reqs in releases.items():
                bit = self.bits[p][version_key(text, eco)]
                for req in reqs:
                    q = dependency_key({"ecosystem": eco}, req)
                    keys = self.keys.get(q, ())
                    start = req["range"]["introduced"]
                    end = req["range"]["fixed"]
                    lo = 0 if start is None else bisect_left(keys, version_key(start, eco))
                    hi = len(keys) if end is None else bisect_left(keys, version_key(end, eco))
                    allowed = (1 << hi) - (1 << lo)
                    self.requires[p, bit][q] = allowed
                    self.needs[p][q] |= bit
                    self.clients[q].append((p, bit, allowed))

    def restrictions(self, p, bit):
        """For an incoming edge disallow only versions declaring a broken requirement."""
        key = p, bit
        if key not in self.compatible:
            masks = self.requires.get(key, {}).copy()
            for client, release, allowed in self.clients.get(p, ()):
                if not allowed & bit:
                    masks[client] = masks.get(client, -1) & ~release
            self.compatible[key] = masks
        return self.compatible[key]


class Risk:
    """Group adjacent releases with identical exposure sets, including regressions."""

    def __init__(self, state, day, catalog, projected_cost, release_events):
        self.day = day
        self.cost = projected_cost
        self.profiles = {}
        self.groups = defaultdict(list)
        self.advisories = state["advisories"]
        by_package = defaultdict(list)
        for advisory in self.advisories.values():
            by_package[package_key(advisory)].append(advisory)
        for p, advisories in by_package.items():
            if p not in catalog.text:
                continue
            events = release_events(catalog.text[p], advisories)
            high = 1 << len(catalog.text[p])
            for i, (_, _, changes) in enumerate(events):
                low = 2 * catalog.bits[p][events[i + 1][0]] if i + 1 < len(events) else 1
                self.groups[p].append((high - low, changes))
                high = low

    def coverage(self, state, did, gap):
        """Map each accepted pair to its current opening and covered days.

        All recorded acceptances start on or before the plan day. Their union
        over the projection is a prefix. A closed pair may reopen on upgrade
        and is still covered until the same inclusive end day.
        """
        opened = state["all_opened"].get(did, {})
        covered = defaultdict(dict)
        for aid, periods in state.get("acceptances", {}).get(did, {}).items():
            if aid not in self.advisories:
                continue
            days = max((a["until"] - self.day + 1 for a in periods
                        if a["from"] <= self.day <= a["until"]), default=0)
            if days:
                p = package_key(self.advisories[aid])
                covered[p][aid] = opened.get(aid), min(gap, days)
        return covered

    def profile(self, p, history, gap, covered):
        """Return the closure mask and groups ranked by avoided loss per criticality."""
        key = p, frozenset(history.items()), gap, frozenset(covered.items())
        if key in self.profiles:
            return self.profiles[key]
        costs = {a: self.cost(self.advisories[a], start, self.day, gap)
                 for a, start in history.items()}
        before = sum(costs.values())
        for aid, (opened, days) in covered.items():
            # Subtract the accepted prefix, including today's extra weight.
            # Preserve the deadline of a continuing exposure across expiry.
            start = self.day if opened is None else opened
            adv = self.advisories[aid]
            costs[aid] = 0
            if days < gap:
                costs[aid] = (self.cost(adv, start, self.day, gap)
                              - self.cost(adv, start, self.day, days))
            if opened is not None:
                before += costs[aid]
        remaining = residual = closes = 0
        groups = []
        for mask, changes in self.groups[p]:
            for aid, delta in changes:
                if aid not in costs:
                    costs[aid] = self.cost(self.advisories[aid], self.day, self.day, gap)
                residual += delta * costs[aid]
                # Only unaccepted openings can force a closure under rule 4.
                if aid in history:
                    remaining += delta
            if remaining < len(history):
                closes |= mask
            groups.append((before - residual, mask))
        result = closes, sorted(groups, reverse=True)
        self.profiles[key] = result
        return result


def _window_gap(state, did, day):
    """Project to the next usable window, skipping entire frozen intervals."""
    windows = state["deployments"][did]["windows"]

    def next_window(after):
        return after + min((weekday - after) % 7 or 7 for weekday in windows)

    next_day = next_window(day)
    periods = state.get("freezes", {}).get(did, ())
    for freeze in sorted(periods, key=lambda period: period["from"]):
        if freeze["from"] > next_day:
            break
        if next_day <= freeze["until"]:
            next_day = next_window(freeze["until"])
    # Limit the estimate to one quarter even for very long freezes.
    return min(next_day - day, 180)


class Deployment:
    def __init__(self, state, did, catalog, risk):
        self.did = did
        self.catalog = catalog
        dep = state["deployments"][did]
        self.criticality = dep["criticality"]
        gap = _window_gap(state, did, risk.day)
        covered = risk.coverage(state, did, gap)
        self.profile = (gap, frozenset(state["opened"][did].items()),
                        frozenset(pair for values in covered.values() for pair in values.items()))
        history = defaultdict(dict)
        for aid, start in state["opened"][did].items():
            history[package_key(risk.advisories[aid])][aid] = start

        self.current = {}
        self.domains = {}
        self.ranks = {}
        self.roots = {}
        self.chosen = {}
        installed = {package_key(item) for item in dep["packages"]}
        for item in dep["packages"]:
            p = package_key(item)
            key = version_key(item["version"], item.get("ecosystem", "plain"))
            bit = self.current[p] = catalog.bits[p][key]
            newer = catalog.available[p] & -(bit << 1)
            for q, releases in catalog.needs[p].items():
                if q not in installed:
                    newer &= ~releases
            self.domains[p] = bit | newer
            if newer:
                closes, groups = risk.profile(p, history[p], gap, covered[p])
                self.ranks[p] = groups or [(0, newer)]
                if closes & newer:
                    self.roots[p] = closes & newer

        # Pin all neighbors to their installed versions for a cheap single-slot
        # alternative. This is only used before any upgrades have been chosen.
        self.solo = self.roots.copy()
        for p, bit in self.current.items():
            for q, mask in catalog.restrictions(p, bit).items():
                if q in self.solo:
                    self.solo[q] &= mask

    def single(self, p):
        for gain, group in self.ranks[p]:
            matches = group & self.solo[p]
            if matches:
                bit = 1 << (matches.bit_length() - 1)
                return {p: (bit, gain)}
        return None

    def restrict(self, domains, p, bit):
        # Assigned packages leave the domain map. Their restrictions persist
        # in the remaining domains, including those of any cycle partners.
        if not domains.get(p, 0) & bit:
            return None
        result = domains.copy()
        del result[p]
        for q, mask in self.catalog.restrictions(p, bit).items():
            if q in result:
                result[q] &= mask
                if not result[q]:
                    return None
        return result

    def solve(self, root, paid, budget):
        """Find a closing extension, branching only at forced upgrades.

        Every legal extension must resolve every forced upgrade. Once none
        remain, all unassigned packages can stay at their original versions.
        This leaves unrelated pre-existing inconsistencies alone.
        """
        if root not in self.domains:
            return None
        domains = self.domains.copy()
        domains[root] &= self.roots[root]
        if not domains[root]:
            return None
        failed = set()

        def search(options, left):
            required = [p for p, mask in options.items() if not mask & self.current[p]]
            if not required:
                return {}
            # Every forced package needs its own slot unless a previously
            # paid shared version remains in its domain.
            if sum(not options[p] & paid.get(p, 0) for p in required) > left:
                return None
            p = min(required, key=lambda k: options[k].bit_count())
            signature = left, tuple(options.items())
            if signature in failed:
                return None
            free = paid.get(p, 0)
            for gain, group in self.ranks[p]:
                candidates = group & options[p]
                for bits in (candidates & free, candidates & ~free if left else 0):
                    while bits:
                        bit = 1 << (bits.bit_length() - 1)
                        bits ^= bit
                        narrowed = self.restrict(options, p, bit)
                        if narrowed is not None:
                            extra = search(narrowed, left - int(not bit & free))
                            if extra is not None:
                                extra[p] = (bit, gain)
                                return extra
            failed.add(signature)
            return None

        return search(domains, budget)

    def accept(self, changes):
        """Recheck a proposed bundle against choices made since it was scored."""
        options = self.domains
        for p, (bit, _) in changes.items():
            if self.chosen.get(p) == bit:
                continue
            options = self.restrict(options, p, bit)
            if options is None:
                return False
        # A proposal may invalidate an untouched client. The exact solver
        # will retry with its required companions in the final pass.
        if any(not mask & self.current[p] for p, mask in options.items()):
            return False
        self.domains = options
        self.chosen.update((p, bit) for p, (bit, _) in changes.items())
        return True

    def upgrades(self):
        for p, bit in sorted(self.chosen.items()):
            eco, _, name = p.rpartition("/")
            yield dict(deployment_id=self.did, ecosystem=eco or "plain", package=name,
                       version=self.catalog.text[p][bit.bit_length() - 1])


def _gain(changes):
    return sum(gain for _, gain in changes.values())


def _initial_choices(dep, slots):
    choices = {}
    for root in dep.roots:
        changes = dep.single(root) if slots == 1 else dep.solve(root, {}, slots)
        if not changes:
            continue
        if len(changes) > 1:
            single = dep.single(root)
            if single and _gain(single) * len(changes) >= _gain(changes):
                changes = single
        choices[root] = changes
    return choices


def _proposals(deployments, slots):
    """Aggregate identical non-plain bundles and rank by avoided loss per slot."""
    groups = defaultdict(dict)
    cache = {}
    for dep in deployments:
        # A different criticality scales all gains equally. Reuse searches
        # for matching installations with the same deadlines and window gap.
        key = tuple(dep.current.items()), dep.profile
        if key not in cache:
            cache[key] = _initial_choices(dep, slots)
        choices = cache[key]
        # A root impossible with the full budget cannot become possible later.
        dep.roots = {root: dep.roots[root] for root in choices}
        for root, changes in choices.items():
            # Requirements never cross ecosystems. A bundle is either
            # entirely shared, or entirely specific to one deployment.
            owner = "" if "/" in root else dep.did
            signature = tuple(sorted((p, bit) for p, (bit, _) in changes.items()))
            groups[owner, signature][dep] = changes

    # Compare gain/slot exactly with a common denominator for all bundles.
    scale = lcm(*{len(signature) for owner, signature in groups})
    ranked = []
    for key, members in groups.items():
        positive = [(dep, change) for dep, change in members.items() if _gain(change) >= 0]
        if not positive:
            continue
        total = sum(dep.criticality * _gain(change) for dep, change in positive)
        size = len(key[1])
        ranked.append((-total * scale // size, -total, key, positive))
    for _, _, _, members in sorted(ranked):
        yield from members


def plan(s, day, slots, *, frozen, projected_cost, release_events):
    """Select compatible bundles, then exhaust feasible one-deployment extensions."""
    if not slots:
        return []
    catalog = Catalog(s)
    risk = Risk(s, day, catalog, projected_cost, release_events)
    deployments = [
        Deployment(s, did, catalog, risk)
        for did, opened in sorted(s["opened"].items())
        if opened and day % 7 in s["deployments"][did]["windows"] and not frozen(s, did, day)
    ]
    paid = defaultdict(int)
    left = slots

    def add(dep, changes):
        nonlocal left
        cost = sum(p not in dep.chosen and not paid[p] & bit
                   for p, (bit, _) in changes.items())
        if cost <= left and dep.accept(changes):
            left -= cost
            for p, (bit, _) in changes.items():
                if "/" in p:
                    paid[p] |= bit

    for dep, changes in _proposals(deployments, slots):
        add(dep, changes)

    # Even a zero-gain or harmful closure is mandatory with spare capacity.
    # A failed search stays impossible. If later additions made a fix viable,
    # adding them on this deployment together with that fix would fit now.
    for dep in deployments:
        for root in dep.roots:
            if root in dep.chosen or (not left and not paid[root] & dep.roots[root]):
                continue
            changes = dep.solve(root, paid, left)
            if changes and (left or _gain(changes) > 0):
                add(dep, changes)
    return [item for dep in deployments for item in dep.upgrades()]
