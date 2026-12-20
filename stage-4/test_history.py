"""End-of-day reads, dependency records and historical transfer boundaries."""

from test_service import ADVISORY, HTTPCase, RELEASE, RESET, SCAN


class HistoricalHTTPTests(HTTPCase):
    def test_joint_plan_after_recovery(self):
        req = self.request
        for version in ("1.0.0", "1.1.0"):
            req("/releases", "f", dict(RELEASE, version=version), version, 201)
        for version, start, end in (("1.0.0", None, "1.1.0"), ("2.0.0", "1.1.0", None)):
            requirement = {"package": "lib", "range": {"introduced": start, "fixed": end}}
            app = dict(RELEASE, package="app", version=version, requires=[requirement])
            req("/releases", "f", app, "app" + version, 201)
        req("/advisories", "f", ADVISORY, "adv", 201)
        packages = SCAN["packages"] + [{"package": "app", "version": "1.0.0"}]
        req("/deployments/A/scans", "s", dict(SCAN, packages=packages), "scan")
        self.stop(self.process)
        self.start()
        first = req("/plans", "o", dict(day=7, slots=1), "first", 201)
        self.assertFalse(first["plan"]["upgrades"])
        second = req("/plans", "o", dict(day=14, slots=2), "second", 201)
        self.assertEqual(sorted((u["package"], u["version"]) for u in second["plan"]["upgrades"]),
                         [("app", "2.0.0"), ("lib", "1.1.0")])
        self.assertEqual(req("/exposures?as_of=7", "t")["exposures"][0]["via"], ["app"])

    def test_day_views_and_reopens(self):
        req = self.request
        req("/releases", "f", RELEASE, "lib", 201)
        requirement = {"package": "lib", "range": {"introduced": None, "fixed": None}}
        app = dict(RELEASE, package="app", requires=[requirement])
        response = req("/releases", "f", app, "app", 201)
        self.assertEqual(response["release"], dict(app, ecosystem="plain"))
        scan = "/deployments/A/scans"
        both = SCAN["packages"] + [{"package": "app", "version": "1.0.0"}]
        req(scan, "s", dict(day=2, packages=both), "both")
        req("/advisories", "f", dict(ADVISORY, day=4), "v", 201)
        req("/deployments/A/changes", "o", dict(day=6, criticality=5, windows=[2]), "c")
        req(scan, "s", dict(SCAN, day=6), "only")
        req("/advisories/V/exploited", "f", {"day": 9}, "flag")
        req(scan, "s", dict(packages=[], day=13), "close")
        req(scan, "s", dict(SCAN, day=13), "reopen")
        req(scan, "s", dict(packages=[], day=14), "end")
        req("/deployments/A/changes", "o", dict(day=18, criticality=1), "c2")

        def verify():
            self.assertIsNone(req("/deployments/A?as_of=1", "t")["deployment"]["last_scan_day"])
            self.assertEqual(req("/exposures?as_of=3", "o")["exposures"], [])
            self.assertEqual(req("/summary?as_of=3", "o")["day"], 3)
            for day, risk in [(5, 180), (6, 450), (8, 450), (9, 4500), (11, 4500),
                              (12, 22500), (13, 4500), (14, 0)]:
                self.assertEqual(req(f"/summary?as_of={day}", "o")["risk"], risk)
            for day, via, start in [(5, "app", 4), (8, "lib", 4), (12, "lib", 4), (13, "lib", 13)]:
                row, = req(f"/exposures?as_of={day}&limit=1&ecosystem=plain&deployment_id=A", "t")["exposures"]
                self.assertEqual((row["via"], row["opened_day"], row["fix_by"]), ([via], start, start + 7))
                self.assertEqual(row["exploited"], day >= 9)
                self.assertEqual(row["overdue"], day > start + 7)
            current = req("/deployments/A?as_of=6", "o")["deployment"]
            self.assertEqual((current["last_scan_day"], current["criticality"], current["windows"]), (6, 5, [2]))
            self.assertEqual(req("/summary?as_of=18", "o"), req("/summary", "o"))
            self.assertEqual(req("/releases", "f", app, "app", 201), response)

        verify()
        self.stop(self.process)
        self.start()
        verify()
        archive = req("/_test/export", None)
        req("/_test/reset", None, RESET, expected=204)
        req("/_test/import", None, archive, expected=204)
        verify()

    def test_as_of_syntax_scope_and_failed_write(self):
        for path in ("/deployments/A", "/exposures", "/summary"):
            for day in ("1", "-1", "", "0.0", "%2B0", "0&as_of=0", "1e0", "abc"):
                self.request(path + "?as_of=" + day, "o", expected=422)
        self.request("/deployments/A?as_of=1", "u", expected=404)
        self.request("/summary?as_of=-1", "s", expected=403)
        self.request("/exposures?as_of=0&after=bad", "o", expected=422)
        self.request("/exposures?as_of=0&limit=0", "o", expected=422)
        self.request("/deployments/A/scans", "s", SCAN, "unknown", 409)
        self.request("/summary?as_of=2", "o", expected=422)
        self.assertEqual(self.request("/summary?as_of=0", "o")["day"], 0)

    def test_nonplain_alias_preserves_historical_roots(self):
        req = self.request
        lib = dict(RELEASE, ecosystem="heron", version="1")
        parent = dict(lib, package="worker", requires=[
            {"package": "lib", "range": {"introduced": "2", "fixed": None}}])
        req("/releases", "f", parent, "parent", 201)
        req("/releases", "f", lib, "lib", 201)
        req("/advisories", "f", dict(ADVISORY, ecosystem="heron"), "adv", 201)
        packages = [dict(ecosystem="heron", package=p, version="0!1.0") for p in ("worker", "lib")]
        req("/deployments/A/scans", "s", dict(day=2, packages=packages), "first")
        req("/deployments/A/scans", "s", dict(day=5, packages=packages[1:]), "second")
        row, = req("/exposures?as_of=4", "t")["exposures"]
        self.assertEqual((row["via"], row["version"]), (["worker"], "0!1.0"))
        self.assertEqual(req("/exposures", "t")["exposures"][0]["via"], ["lib"])
