import unittest

import fleet
from validation import validate
from versions import version_key


class VersionTests(unittest.TestCase):
    def test_order(self):
        for eco, versions in {
            "wren": ["1.0.0-A", "1.0.0-a", "1.0.0-a.2", "1.0.0-a.10",
                     "1.0.0-a.10.0", "1.0.0-0", "1.0.0-12", "1.0.0", "1.0.1-dev"],
            "heron": ["1.dev0", "1a3", "1b2", "1rc1", "1rc2", "1", "1.post0",
                      "1.post12", "1.0.0.0.1", "1!0.1"],
            "crane": ["0", "1~~", "1~rc1", "1~rc2", "1-~alpha", "1", "1-2",
                      "1-10", "1-A", "1-a", "1-.", "1-+", "1A", "1a~", "1a", "1aa",
                      "1.", "1+", "2", "10", "1:0"],
        }.items():
            for a, b in zip(versions, versions[1:]):
                with self.subTest(eco=eco, older=a, newer=b):
                    self.assertLess(version_key(a, eco), version_key(b, eco))

    def test_equivalence(self):
        for eco, a, b in (
            ("wren", "1.2.3-rc.3", "1.2.3-rc.3+01.exp"),
            ("heron", "2.3", "0!2.3.0.0.0"),
            ("crane", "002.003", "0:2.3-00"),
            ("crane", "1a-0", "1a0-000"),
        ):
            self.assertEqual(version_key(a, eco), version_key(b, eco))
            interval = dict(introduced=a, fixed=b)
            advisory = dict(day=0, package="p", ecosystem=eco, advisory_id="A",
                            severity=30, likelihood=0, ranges=[interval])
            self.assertRaises(ValueError, validate, "advisories", advisory)

    def test_malformed(self):
        for eco, invalid in {
            "wren": ["1.2.3-", "01.2.3", "1.2.3-01", "1.2.3+a..b", "1.2.3-1234567890",
                     "1.2.3+" + "b" * 59],
            "heron": ["01!1", "1.2.3.4.5.6", "1.dev1a2", "1post1", "1rc01", "1."],
            "crane": ["01:1", "0:abc", "1.0000000000", "1-2-3", "1-", "1_2"],
        }.items():
            for text in invalid:
                with self.subTest(eco=eco, text=text):
                    self.assertRaises(ValueError, version_key, text, eco)
        version_key("1.2.3+" + "b" * 58, "wren")
        for bad in ([], {}, None, "Plain", ""):
            self.assertRaises(ValueError, version_key, "1.0.0", bad)


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.s = dict(day=1, releases={"heron/p": ["1", "2.0", "3"], "p": ["1.0.0", "2.0.0"]},
                      opened={}, deployments={}, advisories={}, yanked={}, freezes={})
        for eco, aid, fixed, severity in (("heron", "H", "2", 50), ("plain", "P", "2.0.0", 80)):
            self.s["advisories"][aid] = dict(advisory_id=aid, ecosystem=eco, package="p",
                ranges=[dict(introduced=None, fixed=fixed)], severity=severity,
                likelihood=0, exploited_day=None)
        packages = [dict(package="p", version="1.0.0"),
                    dict(package="p", ecosystem="heron", version="0!1.0")]
        validate("scans", dict(day=1, packages=packages))
        for did in "abc":
            self.s["deployments"][did] = dict(packages=packages, windows=[1], criticality=1)
        fleet.refresh(self.s)

    def test_group_gain_and_inclusive_freeze(self):
        self.s["freezes"]["c"] = [{"from": 1, "until": 8}]
        self.s["yanked"]["heron/p"] = ["3"]
        for day in (1, 8, 15):
            dids = "ab" if day <= 8 else "abc"
            self.assertEqual(fleet.plan(self.s, day, 1), [
                dict(deployment_id=d, package="p", ecosystem="heron", version="2.0")
                for d in dids])
            self.assertEqual(len(fleet.plan(self.s, day, 2)), len(dids) + 1)
        self.s["yanked"]["heron/p"].append("2.0")
        self.assertEqual(len(fleet.plan(self.s, 1, 3)), 2)

    def test_filter_before_limit_and_keep_alias(self):
        page = fleet.exposures(self.s, None, None, "a/H", 2, "heron")
        self.assertFalse(page["has_more"])
        self.assertEqual([(r["deployment_id"], r["version"]) for r in page["exposures"]],
                         [("b", "0!1.0"), ("c", "0!1.0")])
        self.assertEqual(fleet.exposures(self.s, None, None, None, 1, "wren")["exposures"], [])

    def test_spare_slots_require_every_possible_closure_even_when_risk_increases(self):
        del self.s["deployments"]["c"]
        self.s["opened"].clear()
        advisories = self.s["advisories"]
        del advisories["P"]
        advisories["H"]["severity"] = 1
        advisories["new"] = dict(advisories["H"], advisory_id="new", severity=100,
                                 ranges=[dict(introduced="2", fixed=None)])
        fleet.refresh(self.s)
        plan = fleet.plan(self.s, 1, 2)
        self.assertEqual(sorted(u["deployment_id"] for u in plan), ["a", "b"])
        self.assertTrue(all(u["version"] in ("2.0", "3") for u in plan))

    def test_freeze_body(self):
        validate("freezes", {"deployment_id": "a", "day": 1, "from": 1, "until": 1})
        for start, end in ((0, 3), (3, 2), (True, 1), (2, 2.0)):
            self.assertRaises(ValueError, validate, "freezes",
                              {"deployment_id": "a", "day": 1, "from": start, "until": end})
