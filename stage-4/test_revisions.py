"""Cross-endpoint temporal behavior, persistence and refusal precedence."""

from test_service import ADVISORY, HTTPCase, RELEASE, RESET, SCAN


SCAN_PATH = "/deployments/A/scans"
AMEND = "/advisories/V/amendments"
FLAG = "/advisories/V/exploited"
WITHDRAW = "/advisories/V/withdrawal"


class RevisionTests(HTTPCase):
    def setUp(self):
        super().setUp()
        self.request("/releases", "f", RELEASE, "lib", 201)
        self.published = self.request("/advisories", "f", ADVISORY, "adv", 201)
        self.request(SCAN_PATH, "s", SCAN, "scan")

    def rows(self, day, known=None):
        path = f"/exposures?deployment_id=A&as_of={day}"
        if known is not None:
            path += f"&known={known}"
        return self.request(path, "t")["exposures"]

    def transfer(self):
        archive = self.request("/_test/export", None)
        self.request("/_test/reset", None, RESET, expected=204)
        self.request("/_test/import", None, archive, expected=204)
        self.stop(self.process)
        self.start()

    def test_corrections_preserve_prior_knowledge_and_later_settings(self):
        req = self.request
        req(SCAN_PATH, "s", dict(SCAN, day=6), "more")
        req("/deployments/A/changes", "o", {"day": 9, "criticality": 5}, "change")
        old = req(SCAN_PATH, "s", {"day": 4, "packages": []}, "late")
        self.assertEqual(old["deployment"]["last_scan_day"], 6)
        self.assertEqual(old["deployment"]["criticality"], 5)
        req(FLAG, "f", {"day": 10, "since": 5}, "flag")
        req(SCAN_PATH, "s", dict(SCAN, day=4), "reopen")
        req(SCAN_PATH, "s", dict(SCAN, day=5), "same")
        req("/plans", "o", {"day": 12, "slots": 0}, "plan", 201)
        req(SCAN_PATH, "s", {"day": 5, "packages": []}, "close")
        self.transfer()
        self.assertEqual(req(SCAN_PATH, "s", {"day": 4, "packages": []}, "late"), old)
        for known, start, exploited in [(8, 2, False), (9, 6, False), (10, 4, True), (12, 6, True)]:
            row, = self.rows(6, known)
            self.assertEqual((row["opened_day"], row["exploited"]), (start, exploited))
        self.assertEqual(self.rows(5, 9), [])
        self.assertEqual(self.rows(5, 10)[0]["opened_day"], 4)
        self.assertEqual(self.rows(5), [])
        self.assertEqual(req("/summary?as_of=6&known=10", "o")["risk"], 1800)
        self.assertEqual(req("/summary?as_of=6&known=9", "o")["risk"], 180)
        self.assertEqual(req("/deployments/A?as_of=5", "t")["deployment"]["packages"], [])
        self.assertEqual(req("/summary", "o")["day"], 12)
        self.assertEqual(req("/summary", "o")["risk"], 4500)

    def test_replay_orders_same_day_amendments_and_scans(self):
        req = self.request
        exclude = [{"introduced": "2.0.0", "fixed": None}]
        req(AMEND, "f", {"day": 3, "severity": 40}, "m1")
        req(SCAN_PATH, "s", dict(SCAN, day=6), "s6")
        req(AMEND, "f", {"day": 6, "ranges": exclude}, "m2")
        req(AMEND, "f", {"day": 6, "ranges": ADVISORY["ranges"]}, "m3")
        req(SCAN_PATH, "s", dict(SCAN, day=6), "again")
        req(AMEND, "f", {"day": 10, "severity": 97}, "m4")
        req(SCAN_PATH, "s", {"day": 5, "packages": []}, "late")
        req(SCAN_PATH, "s", dict(SCAN, day=5), "late2")
        req(WITHDRAW, "f", {"day": 15}, "withdraw")
        req(SCAN_PATH, "s", dict(SCAN, day=11), "late3")
        self.transfer()
        self.assertEqual(self.rows(2)[0]["fix_by"], 9)
        self.assertEqual(self.rows(4)[0]["fix_by"], 92)
        self.assertEqual(self.rows(5)[0]["opened_day"], 5)
        self.assertEqual(self.rows(6)[0]["fix_by"], 96)
        self.assertEqual(self.rows(14)[0]["fix_by"], 13)
        self.assertEqual(self.rows(15), [])
        record = req("/advisories/V", "o")["advisory"]
        self.assertEqual((record["amended_day"], record["withdrawn_day"]), (10, 15))
        self.assertEqual(req("/advisories", "f", ADVISORY, "adv", 201), self.published)
        for path, body in [(FLAG, {}), (WITHDRAW, {}), (AMEND, {"severity": 4})]:
            denied = req(path, "f", dict(body, day=15), path, 409)
            self.assertEqual(denied["error"]["code"], "withdrawn")

    def test_acceptance_and_scan_boundaries(self):
        req = self.request
        accept = {"deployment_id": "A", "advisory_id": "V", "until": 13, "day": 9}
        req("/acceptances", "f", accept, "k", 403)
        req("/acceptances", "u", accept, "k", 404)
        req("/acceptances", "t", dict(accept, advisory_id="other"), "bad", 409)
        req("/acceptances", "t", accept, "k", 201)
        req("/acceptances", "o", dict(accept, until=15, day=10), "k", 201)
        req("/deployments/A/changes", "o", {"day": 17, "criticality": 3}, "chg")
        req(SCAN_PATH, "s", SCAN, "too-old", 409)
        req(SCAN_PATH, "s", dict(SCAN, day=3), "limit")
        self.transfer()
        self.assertIsNone(self.rows(8)[0]["accepted_until"])
        self.assertEqual(self.rows(9)[0]["accepted_until"], 13)
        self.assertEqual(self.rows(15)[0]["accepted_until"], 15)
        self.assertFalse(self.rows(15)[0]["overdue"])
        self.assertTrue(self.rows(16)[0]["overdue"])
        self.assertEqual(req("/summary?as_of=15", "o")["risk"], 0)
        self.assertEqual(req("/summary", "o")["day"], 17)
        self.assertEqual(req("/summary", "o")["risk"], 1350)

    def test_validation_and_flag_refusals(self):
        req = self.request
        for path in ("/summary", "/exposures"):
            for query in ("known=0", "as_of=1&known=0", "as_of=1&known=3", "as_of=0&known=",
                          "as_of=0&known=0&known=1", "as_of=1&known=1.0"):
                req(path + "?" + query, "o", expected=422)
        req(FLAG, "f", {"day": 3, "since": 4}, "bad", 422)
        denied = req(FLAG, "f", {"day": 5, "since": 1}, "before", 409)
        self.assertEqual(denied["error"]["code"], "before_publication")
        self.assertEqual(req("/summary", "o")["day"], 2)
        req("/advisories/missing/amendments", "f", {}, expected=404)
        req(AMEND, "f", {"day": 2}, "empty", 422)
        req(AMEND, "s", {"day": 2}, "role", 403)

    def test_amendment_when_advisory_initially_unknown(self):
        req = self.request
        path = "/advisories/H/amendments"
        amendment = {"day": 2, "ranges": [{"introduced": "1.0rc1", "fixed": "2"}]}
        denied = req(path, "f", amendment, "first", 404)
        req("/advisories", "f", dict(ADVISORY, ecosystem="heron", advisory_id="H"), "publish", 201)
        self.assertEqual(req(path, "f", amendment, "first", 404), denied)
        self.assertEqual(req(path, "f", amendment, "second")["advisory"]["ranges"], amendment["ranges"])
