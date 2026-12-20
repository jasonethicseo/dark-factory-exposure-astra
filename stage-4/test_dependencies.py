"""Independent checks for installed graph traversal and final-state constraints."""

import unittest

from dependencies import roots_by_package, valid_plan
from validation import validate


def item(name, version="1", eco="heron"):
    return dict(ecosystem=eco, package=name, version=version)


def req(name, start=None, end=None):
    return dict(package=name, range=dict(introduced=start, fixed=end))


def move(name, version="2"):
    return dict(item(name, version), deployment_id="d")


class DependencyTest(unittest.TestCase):
    def test_requirement_validation(self):
        release = dict(item("app"), day=3)
        ten = [req("p-" + str(i), "1rc1", "1") for i in range(10)]
        validate("releases", dict(release, requires=ten))
        for invalid in (None, "a", [req("app")], [req("lib"), req("lib")],
                        [dict(req("p"), ecosystem="plain")], [req("a", "1", "1.0")],
                        [req("lib", "1!", None)], [req("X")], [{}], [None],
                        [dict(package="p", range={})], ten + [req("p")]):
            with self.subTest(invalid=invalid):
                self.assertRaises(ValueError, validate, "releases", dict(release, requires=invalid))
        self.assertRaises(ValueError, validate, "yanks", dict(release, requires=[]))

    def test_roots_in_cycles_and_diamonds(self):
        s = {"requires": {
            "heron/web": {"1.0": [req("a"), req("b"), req("absent")]},
            "heron/api": {"1": [req("a", "2")]},
            "heron/a": {"1": [req("lib")]},
            "heron/b": {"1": [req("lib")]},
            "heron/lib": {"1": [req("a")]},
            "heron/x": {"1": [req("y")]},
            "heron/y": {"1": [req("x")]},
        }}
        packages = [item(p) for p in ("web", "api", "a", "b", "lib", "x", "y")]
        packages.append(item("lib", "1.0.0", "plain"))
        self.assertEqual(roots_by_package(s, packages), {
            "heron/web": ["web"], "heron/api": ["api"], "heron/a": ["api", "web"],
            "heron/b": ["web"], "heron/lib": ["api", "web"],
            "heron/x": [], "heron/y": [], "lib": ["lib"],
        })

    def test_only_edges_touching_changes_must_hold(self):
        installed = [item(p) for p in ("api", "worker", "lib", "other")]
        s = {"deployments": {"d": {"packages": installed}}, "requires": {
            "heron/api": {"1": [req("lib", None, "2")], "2": [req("lib", "2")]},
            "heron/worker": {"1": [req("lib", None, "2")], "2": [req("lib", "2", "3")]},
            "heron/other": {"1": [req("missing")], "2": [req("missing")]},
        }}
        clients = [move("worker"), move("api")]
        joint = clients + [move("lib", "2.0")]
        self.assertTrue(valid_plan(s, joint))
        self.assertTrue(valid_plan(s, list(reversed(joint))))
        for invalid in ([move("lib")], clients, clients + [move("lib", "3")],
                        joint[1:], joint + [move("other")]):
            self.assertFalse(valid_plan(s, invalid))
