"""Joint planning tests, including a small exhaustive oracle independent of the solver."""
import copy
import itertools
import random
import unittest

import fleet


def version(n):
    return None if n is None else f"{n}.0.0"


def require(name, lo=None, hi=None):
    return {"package": name, "range": {"introduced": version(lo), "fixed": version(hi)}}


class Fixture:
    def __init__(self, eco, names, count=3):
        self.eco = eco
        self.s = dict(day=0, releases={}, advisories={}, opened={}, deployments={},
                      requires={}, freezes={}, yanked={}, acceptances={})
        for name in names:
            self.s["releases"][self.key(name)] = [version(i) for i in range(1, count + 1)]

    def key(self, name):
        return name if self.eco == "plain" else self.eco + "/" + name

    def deploy(self, did, installs, criticality=1):
        packages = [
            dict(ecosystem=self.eco, package=p, version=version(v)) for p, v in installs.items()
        ]
        self.s["deployments"][did] = dict(
            deployment_id=did, criticality=criticality, windows=[0], packages=packages,
        )
        fleet.refresh(self.s, did)

    def needs(self, p, v, *reqs):
        self.s["requires"].setdefault(self.key(p), {})[version(v)] = list(reqs)

    def expose(self, p, severity=80, fixed=2, start=None):
        aid = str(len(self.s["advisories"]))
        self.s["advisories"][aid] = dict(
            advisory_id=aid, ecosystem=self.eco, package=p, severity=severity,
            likelihood=0, exploited_day=None, published_day=0,
            ranges=[dict(introduced=version(start), fixed=version(fixed))],
        )
        fleet.refresh(self.s, advisory_id=aid)

    def accept(self, did, aid, until, start=0):
        pairs = self.s["acceptances"].setdefault(did, {})
        pairs.setdefault(aid, []).append({"from": start, "until": until})

    def result(self, slots, day=0):
        return {(item["deployment_id"], item["package"]): item["version"]
                for item in fleet.plan(self.s, day, slots)}


class PlannerTest(unittest.TestCase):
    def test_acceptance_is_inclusive_and_a_plan_is_not_a_scan(self):
        f = Fixture("plain", ("app",), 2)
        f.deploy("d", dict(app=1))
        f.expose("app", 95)
        f.accept("d", "0", 7)
        f.accept("d", "0", 0)
        self.assertEqual(f.result(1, 7), {})
        # Even with another open advisory, only an unaccepted closure counts.
        f.expose("app", 5, fixed=None)
        self.assertEqual(f.result(1, 7), {})
        expected = {("d", "app"): version(2)}
        self.assertEqual(f.result(1, 14), expected)
        f.s["plans"] = {"14": dict(day=14, slots=1, upgrades=fleet.plan(f.s, 14, 1))}
        self.assertEqual(f.result(1, 21), expected)
        f.s["day"] = 21
        f.deploy("d", dict(app=2))
        self.assertEqual(f.result(1, 28), {})

    def test_reopening_acceptance_is_scoped_to_deployment_and_end_day(self):
        f = Fixture("plain", ("app",))
        f.expose("app", 95)
        f.expose("app", 80, fixed=None, start=3)
        f.expose("app", 20, fixed=3, start=2)
        for did, until in (("long", 14), ("short", 0), ("none", None)):
            f.deploy(did, dict(app=3))
            if until is not None:
                f.accept(did, "1", until)
            f.deploy(did, dict(app=1))
        # All have the same scan, open exposures, criticality and window.
        # Only long has no risk from advisory 1 before the next window.
        self.assertEqual(f.result(3), {
            ("long", "app"): version(3), ("short", "app"): version(2),
            ("none", "app"): version(2),
        })

    def test_expiry_preserves_deadline_of_a_continuing_exposure(self):
        f = Fixture("plain", ("app",))
        f.deploy("d", dict(app=1))
        f.expose("app", 95)
        f.expose("app", 90)
        f.s["advisories"]["1"]["ranges"].append(dict(introduced=version(3), fixed=None))
        f.expose("app", 80, start=2, fixed=3)
        f.accept("d", "1", 14)
        # Version 3 would retain an overdue exposure after today's acceptance
        # expires. The new exposure on version 2 has a later deadline.
        self.assertEqual(f.result(1, 14), {("d", "app"): version(2)})
        f.accept("d", "1", 20, start=14)
        self.assertEqual(f.result(1, 14), {("d", "app"): version(3)})

    def test_accepted_companion_can_be_required_by_shared_fix(self):
        f = Fixture("heron", ("app", "lib"), 2)
        f.needs("app", 2, require("lib", 2))
        f.expose("app")
        f.expose("lib")
        for did in ("a", "b", "c"):
            f.deploy(did, dict(app=1, lib=1))
            f.accept(did, "1", 10)
        f.accept("c", "0", 10)
        self.assertEqual(f.result(1), {})
        self.assertEqual(f.result(2), {
            (did, p): version(2) for did in ("a", "b") for p in ("app", "lib")
        })

    def test_future_freezes_delay_the_next_usable_window(self):
        f = Fixture("plain", ("app", "core"), 2)
        f.needs("app", 2, require("core", 1))
        f.expose("app", 90)
        for did, criticality in (("a", 1), ("b", 2)):
            f.deploy(did, dict(app=1, core=1), criticality)
            f.s["deployments"][did]["windows"] = list(range(7))
        self.assertEqual(f.result(1), {("b", "app"): version(2)})
        f.s["freezes"]["a"] = [{"from": 3, "until": 8}, {"from": 1, "until": 4}]
        self.assertEqual(f.result(1), {("a", "app"): version(2)})
        self.assertEqual(f.result(1, 8), {("b", "app"): version(2)})

    def test_both_reverse_clients_and_upper_bound(self):
        f = Fixture("plain", ("api", "worker", "lib"))
        f.deploy("d", dict(api=1, worker=1, lib=1))
        f.expose("lib")
        for client in ("api", "worker"):
            f.needs(client, 1, require("lib", hi=2))
            for v in (2, 3):
                f.needs(client, v, require("lib", 2, 3 if client == "worker" else None))
        self.assertEqual(f.result(2), {})
        self.assertEqual(f.result(3), {
            ("d", "api"): version(3), ("d", "lib"): version(2), ("d", "worker"): version(3),
        })

    def test_cycle_backtracks_around_missing_package_and_yank(self):
        f = Fixture("heron", ("app", "core", "other"))
        f.deploy("d", dict(app=1, core=1, other=1))
        f.expose("app")
        f.needs("app", 3, require("absent"))
        f.needs("app", 2, require("core", 2))
        f.needs("core", 3, require("app", 3))
        f.needs("core", 2, require("app", 2))
        f.needs("other", 1, require("absent"))
        self.assertEqual(f.result(2), {("d", "app"): version(2), ("d", "core"): version(2)})
        f.s["yanked"][f.key("core")] = [version(2)]
        self.assertEqual(f.result(2), {})

    def test_shared_gain_and_frozen_deployment(self):
        f = Fixture("wren", ("gateway", "lib", "billing"), 2)
        for i in range(4):
            f.deploy(str(i), dict(gateway=1, lib=1))
        f.deploy("b", dict(billing=1))
        f.s["freezes"]["0"] = [{"from": 0, "until": 0}]
        f.needs("gateway", 2, require("lib", 2))
        f.expose("gateway", 70)
        f.expose("billing", 100)
        self.assertEqual(f.result(1), {("b", "billing"): version(2)})
        self.assertEqual(f.result(2), {
            (did, p): version(2) for did in "123" for p in ("gateway", "lib")
        })
        self.assertEqual(fleet.plan(f.s, 1, 10), [])

    def test_shared_slot_reuse_and_equivalent_scanned_version(self):
        f = Fixture("heron", ("gateway", "lib", "api"), 2)
        f.deploy("d1", dict(gateway=1, lib=1))
        f.deploy("d2", dict(api=1, lib=1))
        f.s["deployments"]["d2"]["packages"][0]["version"] = "1"
        for p in ("gateway", "api"):
            f.needs(p, 1, require("lib", hi=2))
        f.expose("lib")
        self.assertEqual(f.result(3), {
            ("d1", "lib"): version(2), ("d1", "gateway"): version(2),
            ("d2", "lib"): version(2), ("d2", "api"): version(2),
        })

    def test_companion_regression_affects_priority(self):
        f = Fixture("plain", ("app", "lib", "standalone"), 2)
        f.deploy("d", dict(app=1, lib=1, standalone=1))
        f.needs("app", 2, require("lib", 2))
        f.expose("app", 90)
        f.expose("lib", 95, fixed=None, start=2)
        f.expose("standalone", 20)
        self.assertEqual(f.result(2), {("d", "standalone"): version(2)})
        self.assertEqual(len(f.result(3)), 3)

    def test_large_shared_cycle_requires_the_entire_budget(self):
        names = [f"p{i}" for i in range(30)]
        f = Fixture("wren", names, 5)
        for i, name in enumerate(names):
            f.expose(name)
            for v in range(2, 6):
                f.needs(name, v, require(names[(i+1) % len(names)], 2))
        for i in range(40):
            f.deploy(str(i), dict.fromkeys(names, 1), i % 5 + 1)
        self.assertEqual(f.result(29), {})
        self.assertEqual(len(f.result(30)), 1200)

    def test_exhaustive_small_fleets(self):
        rng = random.Random(1337)
        for i in range(300):
            names = "abcde"[:rng.randint(2, 5)]
            f = Fixture(("plain", "wren", "crane", "heron")[i % 4], names)
            for p in names:
                f.expose(p, rng.randrange(101), rng.choice((2, 3)))
                if rng.random() < .3:
                    f.s["yanked"][f.key(p)] = [version(rng.choice((2, 3)))]
                for v in range(1, 4):
                    reqs = []
                    for q in names + "z":
                        if q != p and rng.random() < .24:
                            lo = rng.randrange(1, 4)
                            reqs.append(require(q, lo, rng.randrange(lo + 1, 5)))
                    if reqs:
                        f.needs(p, v, *reqs)
            for did in ("d1", "d2", "d3"):
                f.deploy(did, {p: rng.choice((1, 1, 2)) for p in names}, rng.randrange(1, 6))
                if i >= 200:
                    for aid in f.s["opened"][did]:
                        if rng.random() < .4:
                            f.accept(did, aid, rng.randint(0, 14))
            with self.subTest(case=i):
                self.check_extensions(f, rng.randint(0, 6))

    def check_extensions(self, f, slots):
        # These fixtures have only 1.0.0, 2.0.0 and 3.0.0, so text order
        # suffices for this independent enumerator in all four ecosystems.
        original = copy.deepcopy(f.s)
        result = fleet.plan(f.s, 0, slots)
        self.assertEqual(original, f.s)
        chosen = f.result(slots)
        self.assertEqual(len(chosen), len(result))

        def slot(did, p, v):
            return (did if f.eco == "plain" else "", p, v)

        paid = {slot(d, p, v) for (d, p), v in chosen.items()}
        self.assertLessEqual(len(paid), slots)
        for did, dep in f.s["deployments"].items():
            base = {pkg["package"]: pkg["version"] for pkg in dep["packages"]}
            fixed = {p: v for (d, p), v in chosen.items() if d == did}
            alternatives = {}
            for p, v in base.items():
                legal = [w for w in f.s["releases"][f.key(p)]
                         if w > v and w not in f.s["yanked"].get(f.key(p), [])]
                if p in fixed:
                    self.assertIn(fixed[p], legal)
                else:
                    alternatives[p] = [v, *legal]

            def valid(changes):
                final = base | changes
                for p, v in final.items():
                    for req in f.s["requires"].get(f.key(p), {}).get(v, []):
                        q, interval = req["package"], req["range"]
                        if p in changes or q in changes:
                            if q not in final or not interval["introduced"] <= final[q] < interval["fixed"]:
                                return False
                return True

            self.assertTrue(valid(fixed))
            if len(paid) == slots:
                continue
            for versions in itertools.product(*alternatives.values()):
                extra = {p: v for p, v in zip(alternatives, versions) if base[p] != v}
                cost = {slot(did, p, v) for p, v in extra.items()}
                if len(paid | cost) > slots or not valid(fixed | extra):
                    continue
                for aid, adv in f.s["advisories"].items():
                    if aid in f.s["acceptances"].get(did, {}):
                        continue
                    p = adv["package"]
                    limit = adv["ranges"][0]["fixed"]
                    self.assertFalse(p in extra and base[p] < limit <= extra[p],
                                     (did, fixed, extra, slots))
