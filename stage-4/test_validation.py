"""Schema boundaries and type safety, independent of HTTP dispatch."""

import unittest
from copy import deepcopy

from validation import validate, valid_id, version_key


class ValidationTest(unittest.TestCase):
    def test_revision_and_acceptance_fields(self):
        valid = dict(day=0, deployment_id="d", advisory_id="a", until=0)
        validate("acceptances", valid)
        validate("amendments", dict(day=4, severity=0))
        validate("amendments", dict(day=4, severity=100,
                 ranges=[dict(introduced="1.0rc1", fixed="1")]), "heron")
        validate("withdrawal", dict(day=2))
        validate("exploited", dict(day=0, since=0))
        for kind, bad in [
            ("acceptances", dict(valid, day=1)), ("acceptances", dict(valid, until=True)),
            ("acceptances", dict(valid, advisory_id=[])), ("acceptances", dict(valid, extra=0)),
            ("exploited", dict(day=3, since=-1)), ("exploited", dict(day=3, since=4)),
            ("exploited", dict(day=1, since=True)), ("withdrawal", dict(day=1, severity=1)),
            ("amendments", dict(day=0)), ("amendments", dict(day=0, ranges=[])),
            ("amendments", dict(day=0, severity=101)), ("amendments", dict(day=0, severity=False)),
            ("amendments", dict(day=0, ranges=[dict(introduced="1.0", fixed="1.0.0")])),
            ("amendments", dict(day=0, severity=50, likelihood=0)),
        ]:
            with self.subTest(kind=kind, bad=bad):
                self.assertRaises(ValueError, validate, kind, bad, "heron")

    def setUp(self):
        self.bodies = {
            "reset": {
                "teams": [{"team_id": "a", "token": "one"}],
                "deployments": [{"deployment_id": "d", "team_id": "a",
                                 "criticality": 5, "windows": [0, 6]}],
                "feed_token": "two", "scanner_token": "three", "ops_token": "four",
            },
            "releases": {"day": 0, "package": "0-x", "version": "1.0.0"},
            "advisories": {
                "day": 1, "advisory_id": "ABC_2:.3", "package": "z",
                "severity": 0, "likelihood": 1000,
                "ranges": [{"introduced": "0.9.0", "fixed": "0.10.0"},
                           {"introduced": None, "fixed": None}],
            },
            "scans": {"day": 1, "packages": [{"package": "z", "version": "0.0.0"}]},
            "plans": {"slots": 1000, "day": 4},
            "changes": {"windows": [3], "day": 3},
            "exploited": {"day": 0},
            "tokens": {"team_id": "a", "token": "new", "day": 1},
        }

    def test_required_fields_and_object_shape(self):
        for kind, body in self.bodies.items():
            with self.subTest(kind=kind):
                original = deepcopy(body)
                validate(kind, body)
                self.assertEqual(body, original)
                for invalid in (None, [], 1, "bad", dict(body, extra=None)):
                    self.assertRaises(ValueError, validate, kind, invalid)
                for key in body:
                    incomplete = body.copy()
                    del incomplete[key]
                    self.assertRaises(ValueError, validate, kind, incomplete)
                if "day" in body:
                    for bad in (-1, None, [], {}, 1.0, True, "1"):
                        self.assertRaises(ValueError, validate, kind, dict(body, day=bad))

    def test_numeric_versions_and_identifiers(self):
        self.assertGreater(version_key("0.10.0"), version_key("0.9.999999999"))
        for bad in ("01.0.0", "1.2", "1.2.3\n", "1.2.３", "1.2.1000000000", []):
            self.assertRaises(ValueError, version_key, bad)
        self.assertTrue(valid_id(":" * 64))
        for bad in ("a" * 65, "x\n", "a/b", "", [], None):
            self.assertFalse(valid_id(bad))

    def test_reset_consistency(self):
        reset = self.bodies["reset"]
        for key, val in (("teams", reset["teams"] * 2), ("teams", []),
                         ("deployments", reset["deployments"] * 2),
                         ("feed_token", "one"), ("ops_token", "three")):
            self.assertRaises(ValueError, validate, "reset", {**reset, key: val})
        for windows in ([], [True], [0, 0], [7], [[1]]):
            dep = dict(reset["deployments"][0], windows=windows)
            self.assertRaises(ValueError, validate, "reset", dict(reset, deployments=[dep]))

    def test_nested_validation_and_bounds(self):
        for kind, fields in (
            ("advisories", {"ranges": [{"introduced": "0.1.0", "fixed": "0.1.0"}]}),
            ("advisories", {"ranges": [{"introduced": None, "fixed": None, "x": 1}]}),
            ("advisories", {"severity": True}), ("advisories", {"likelihood": 1001}),
            ("plans", {"slots": 1001}), ("changes", {"criticality": 0}),
            ("scans", {"packages": self.bodies["scans"]["packages"] * 2}),
            ("scans", {"packages": [{"package": "p", "version": "1.0.0", "day": 0}]}),
            ("tokens", {"role": "feed"}), ("tokens", {"token": ""}),
            ("releases", {"package": "-a"}), ("releases", {"package": "a\n"}),
        ):
            with self.subTest(kind=kind, fields=fields):
                self.assertRaises(ValueError, validate, kind, {**self.bodies[kind], **fields})
        validate("tokens", {"role": "feed", "day": 1, "token": "new"})
        validate("scans", {"day": 0, "packages": []})
