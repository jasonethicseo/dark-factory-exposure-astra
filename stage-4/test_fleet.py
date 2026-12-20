"""Specification-derived lifecycle and planning examples for the fleet module."""

import copy
import json
import random
import unittest

import fleet


class FleetTest(unittest.TestCase):
    def setUp(self):
        self.s = dict(day=0, deployments={}, advisories={}, opened={}, releases={}, requires={})

    def deploy(self, did, team="ops-team", criticality=1, windows=(0,), **packages):
        self.s["deployments"][did] = dict(
            deployment_id=did, team_id=team, criticality=criticality,
            windows=list(windows), packages=[], last_scan_day=None,
        )
        self.scan(did, **packages)

    def scan(self, did, **packages):
        dep = self.s["deployments"][did]
        dep["packages"] = []
        for name, version in sorted(packages.items()):
            versions = self.s["releases"].setdefault(name, [])
            if version not in versions:
                versions.append(version)
            dep["packages"].append(dict(package=name, version=version))
        dep["last_scan_day"] = self.s["day"]
        fleet.refresh(self.s, did)

    def publish(self, aid, severity, package="lib", ranges=((None, "2.0.0"),)):
        self.s["advisories"][aid] = dict(
            advisory_id=aid, package=package, severity=severity, likelihood=0,
            published_day=self.s["day"], exploited_day=None,
            ranges=[dict(introduced=start, fixed=end) for start, end in ranges],
        )
        fleet.refresh(self.s, None, aid)

    def test_lifetime_survives_scan_change_and_exploitation(self):
        self.deploy("d", criticality=3, lib="1.9.0")
        self.s["day"] = 4
        self.publish("A", 90, ranges=((None, "1.10.0"), ("2.0.0", None)))
        self.s["day"] = 11
        self.scan("d", lib="2.0.0")
        self.s["deployments"]["d"]["criticality"] = 5
        self.s["advisories"]["A"]["exploited_day"] = 11
        self.assertEqual(fleet.exposures(self.s, None, "d", None, 1), {
            "exposures": [dict(deployment_id="d", advisory_id="A", package="lib", ecosystem="plain",
                               version="2.0.0", via=["lib"], opened_day=4, fix_by=11,
                               exploited=True, overdue=False, accepted_until=None)],
            "has_more": False,
        })
        self.assertEqual(fleet.summary(self.s)["risk"], 4500)
        self.s["day"] = 12
        self.assertEqual(fleet.summary(self.s), dict(
            day=12, open_exposures=1, overdue=1, exploited_open=1, risk=22500,
        ))
        self.scan("d", lib="1.10.0")
        self.assertEqual(fleet.summary(self.s)["open_exposures"], 0)
        self.scan("d", lib="1.9.0")
        self.assertEqual(self.s["opened"]["d"], {"A": 12})
        self.scan("d")
        self.assertEqual(fleet.summary(self.s)["risk"], 0)

    def test_advisories_before_release_and_all_deadline_boundaries(self):
        for severity in (0, 39, 40, 69, 70, 89, 90, 100):
            self.publish(f"a{severity:03}", severity)
        self.s["day"] = 5
        self.deploy("d", lib="1.0.0")
        self.s["day"] = 35
        fleet.refresh(self.s, None)
        rows = fleet.exposures(self.s, None, None, None, 10)["exposures"]
        self.assertEqual([row["fix_by"] for row in rows], [185, 185, 95, 95, 35, 35, 12, 12])
        self.assertEqual(sum(row["overdue"] for row in rows), 2)

    def test_cursor_orders_pairs_and_limits_within_scope(self):
        for did, team in (("d.", "red"), ("d", "red"), ("z", "blue")):
            self.deploy(did, team=team, lib="1.0.0")
        self.publish("a", 70)
        self.publish("A", 75)
        first = fleet.exposures(self.s, "red", None, None, 2)
        self.assertTrue(first["has_more"])
        self.assertEqual([r["advisory_id"] for r in first["exposures"]], ["A", "a"])
        last = fleet.exposures(self.s, "red", None, "d/a", 2)
        self.assertEqual([r["deployment_id"] for r in last["exposures"]], ["d.", "d."])
        self.assertFalse(last["has_more"])
        self.assertFalse(fleet.exposures(self.s, "red", "z", None, 1)["exposures"])
        self.assertEqual(fleet.exposures(self.s, None, "d", "d/Z", 1)["exposures"][0]["advisory_id"], "a")

    def test_combined_fix_avoids_a_regression_and_preserves_state(self):
        self.deploy("z", lib="1.9.0", app="1.0.0")
        self.publish("a", 55, ranges=((None, "1.10.0"), (None, "1.10.0")))
        self.publish("b", 55, ranges=(("1.8.0", "1.11.0"),))
        self.publish("c", 95, ranges=(("2.0.0", None),))
        self.publish("other", 90, package="app")
        self.s["releases"]["lib"].extend(["2.0.0", "1.11.0", "1.10.0"])
        self.s["releases"]["app"].append("2.0.0")
        original = copy.deepcopy(self.s)
        expected = [dict(deployment_id="z", ecosystem="plain", package="lib", version="1.11.0")]
        self.assertEqual(fleet.plan(self.s, 0, 1), expected)
        restored = json.loads(json.dumps(self.s, sort_keys=True))
        self.assertEqual(fleet.plan(restored, 0, 1), expected)
        self.assertEqual(self.s, original)
        self.scan("z", lib="1.11.0", app="1.0.0")
        self.assertEqual(fleet.summary(self.s)["risk"], 90)

    def test_closures_fill_capacity_even_for_zero_or_negative_gain(self):
        self.deploy("d", lib="1.0.0", app="1.0.0", stuck="1.0.0")
        self.publish("free", 0)
        self.publish("old", 5, package="app")
        self.publish("new", 90, package="app", ranges=(("2.0.0", None),))
        self.publish("never", 100, package="stuck", ranges=((None, None),))
        for versions in self.s["releases"].values():
            versions.extend(["0.0.1", "2.0.0"])
        self.assertEqual(fleet.plan(self.s, 0, 0), [])
        self.assertEqual(fleet.plan(self.s, 1, 10), [])
        self.assertEqual(fleet.plan(self.s, 7, 10), [
            dict(deployment_id="d", ecosystem="plain", package=p, version="2.0.0") for p in ("lib", "app")
        ])

    def test_next_window_and_imminent_deadline(self):
        self.publish("urgent", 90)
        self.deploy("weekly", lib="1.0.0")
        self.s["day"] = 7
        self.deploy("daily", criticality=4, windows=range(7), lib="1.0.0")
        self.s["releases"]["lib"].append("2.0.0")
        self.assertEqual(fleet.plan(self.s, 7, 1)[0]["deployment_id"], "weekly")
        self.assertEqual(fleet.plan(self.s, 8, 1)[0]["deployment_id"], "daily")

    def test_day_zero_exploit_outweighs_a_likely_future_exploit(self):
        self.deploy("d", app="1.0.0", lib="1.0.0")
        self.publish("potential", 100, package="app")
        self.publish("confirmed", 25)
        self.s["advisories"]["potential"]["likelihood"] = 1000
        self.s["advisories"]["confirmed"]["exploited_day"] = 0
        for versions in self.s["releases"].values():
            versions.append("2.0.0")
        self.assertEqual(fleet.plan(self.s, 0, 1)[0]["package"], "lib")

    def test_amendment_close_reopen_and_withdrawal(self):
        self.deploy("d", lib="1.0.0")
        self.publish("A", 35)
        adv = self.s["advisories"]["A"]
        self.s["day"] = 10
        adv["severity"] = 90
        self.assertEqual(fleet.refresh(self.s, advisory_id="A"), set())
        self.assertEqual(fleet.summary(self.s)["risk"], 450)
        adv["ranges"] = [dict(introduced="1.1.0", fixed=None)]
        self.assertEqual(fleet.refresh(self.s, advisory_id="A"), {"d"})
        self.assertFalse(self.s["opened"]["d"])
        adv["ranges"] = [dict(introduced=None, fixed=None)]
        self.assertEqual(fleet.refresh(self.s, advisory_id="A"), {"d"})
        self.assertEqual(self.s["opened"]["d"]["A"], 10)
        self.assertEqual(fleet.summary(self.s)["risk"], 90)
        adv["withdrawn_day"] = 10
        self.assertEqual(fleet.refresh(self.s, advisory_id="A"), {"d"})
        self.scan("d", lib="2.0.0")
        self.assertEqual(fleet.summary(self.s)["open_exposures"], 0)

    def test_overlapping_acceptances_count_exposures_but_suppress_loss(self):
        self.deploy("d", lib="1.0.0", windows=range(7))
        self.publish("A", 90)
        self.s["advisories"]["A"]["exploited_day"] = 8
        self.s["acceptances"] = {"d": {"A": [
            {"from": 8, "until": 12}, {"from": 10, "until": 11},
            {"from": 11, "until": 14}]}}
        self.s["releases"]["lib"].append("2.0.0")
        for day, until in [(7, None), (8, 12), (10, 12), (11, 14), (14, 14), (15, None)]:
            self.s["day"] = day
            row, = fleet.exposures(self.s, None, None, None, 10)["exposures"]
            self.assertEqual(row["accepted_until"], until)
            self.assertEqual(row["overdue"], day == 15)
            self.assertEqual(row["fix_by"], 7)
            self.assertEqual(fleet.summary(self.s), {
                "day": day, "open_exposures": 1, "overdue": int(day == 15),
                "exploited_open": int(day >= 8), "risk": {7: 90, 15: 4500}.get(day, 0),
            })
            self.assertEqual(len(fleet.plan(self.s, day, 1)), int(until is None))
            self.assertEqual(self.s["opened"]["d"], {"A": 0})

    def test_zero_day_acceptance_and_planning_after_failed_upgrade(self):
        self.deploy("d", lib="1.0.0", windows=range(7))
        self.publish("A", 100)
        self.s["acceptances"] = {"d": {"A": [{"from": 0, "until": 0}]}}
        self.s["releases"]["lib"].append("2.0.0")
        self.assertEqual(fleet.plan(self.s, 0, 2), [])
        self.assertEqual(fleet.summary(self.s)["risk"], 0)
        self.assertEqual(fleet.plan(self.s, 1, 1), fleet.plan(self.s, 2, 1))
        self.assertEqual(len(fleet.plan(self.s, 2, 1)), 1)

    def test_release_sweep_matches_exhaustive_enumeration(self):
        # With all exposures new and no flags or likelihood, the least risky
        # target minimizes total residual severity. Use integer minor versions
        # for an independent oracle, including boundaries that are unreleased.
        rng = random.Random(722)

        def version(i):
            return f"2.{i}.3" if 0 <= i <= 20 else None

        for case in range(250):
            current = rng.randrange(21)
            releases = set(rng.sample(range(21), rng.randrange(1, 21))) | {current}
            versions = list(map(version, sorted(releases)))
            rng.shuffle(versions)
            self.s = dict(day=0, deployments={}, advisories={}, opened={},
                          releases={"lib": versions})
            self.deploy("d", lib=version(current))
            affected = {i: set() for i in releases}
            for aid in map(str, range(rng.randint(1, 12))):
                ranges = []
                for _ in range(rng.randint(1, 10)):
                    lo, hi = sorted(rng.sample(range(-1, 22), 2))
                    ranges.append((version(lo), version(hi)))
                    for i in releases:
                        if lo <= i < hi:
                            affected[i].add(aid)
                self.publish(aid, rng.randrange(101), ranges=ranges)

            def rank(i):
                total = sum(self.s["advisories"][a]["severity"] for a in affected[i])
                return total, len(affected[i]), -i

            self.assertEqual(set(self.s["opened"]["d"]), affected[current], case)
            legal = [i for i in releases if i > current and affected[current] - affected[i]]
            expected = []
            if legal:
                target = version(min(legal, key=rank))
                expected.append(dict(deployment_id="d", ecosystem="plain", package="lib", version=target))
            self.assertEqual(fleet.plan(self.s, 0, 1), expected, case)
