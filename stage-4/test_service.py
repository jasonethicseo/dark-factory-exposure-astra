"""Black-box checks against an isolated service process and temporary database."""

import base64
import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zlib
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
from http.client import HTTPConnection
from pathlib import Path
from threading import Barrier

from service import dispatch, reset
from store import NEW_SECTIONS, Store, encode


RESET = {
    "teams": [{"team_id": "one", "token": "t"}, {"team_id": "two", "token": "u"}],
    "deployments": [{"deployment_id": name, "team_id": "one", "windows": [0],
                     "criticality": 2} for name in ["A", "B"]],
    "feed_token": "f", "scanner_token": "s", "ops_token": "o",
}
RELEASE = {"package": "lib", "version": "1.0.0", "day": 1}
SCAN = {"day": 2, "packages": [{"package": "lib", "version": "1.0.0"}]}
ADVISORY = {"day": 2, "package": "lib", "advisory_id": "V", "severity": 90,
            "likelihood": 300, "ranges": [{"introduced": None, "fixed": "1.1.0"}]}


class HTTPCase(unittest.TestCase):
    def start(self):
        self.process = subprocess.Popen([
            sys.executable, "-B", "-c",
            'from server import Server, Store; import sys; '
            's=Server(("127.0.0.1",0),Store(sys.argv[1])); '
            'print(s.server_port,flush=True); s.serve_forever()',
            self.temp.name + "/state.db",
        ], cwd=Path(__file__).parent, stdout=subprocess.PIPE)
        self.addCleanup(self.stop, self.process)
        self.port = int(self.process.stdout.readline())

    @staticmethod
    def stop(process):
        if process.poll() is None:
            process.kill()
            process.wait()
        process.stdout.close()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.start()
        self.request("/_test/reset", None, RESET, expected=204)

    def request(self, path, token, body=None, key=None, expected=200):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=2)
        headers = {}
        if token:
            headers["Authorization"] = "Bearer " + token
        if key:
            headers["Idempotency-Key"] = key
        try:
            if body is not None and not isinstance(body, bytes):
                body = json.dumps(body).encode()
            conn.request("GET" if body is None else "POST", path, body, headers)
            res = conn.getresponse()
            data = res.read()
            self.assertEqual(res.status, expected, (path, data[:300]))
            return json.loads(data) if data else None
        finally:
            conn.close()


class HTTPTests(HTTPCase):
    def test_dashboard_serves_local_page_without_credentials(self):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=2)
        self.addCleanup(conn.close)
        conn.request("GET", "/dashboard")
        res = conn.getresponse()
        self.assertEqual(res.status, 200)
        self.assertEqual(res.headers.get_content_type(), "text/html")
        self.assertEqual(res.read(), Path(__file__).with_name("dashboard.html").read_bytes())

    def test_precedence_and_visibility(self):
        path = "/deployments/missing/scans"
        for token, status in [(None, 401), ("f", 403), ("s", 404)]:
            self.request(path, token, b"{", expected=status)
        self.request("/deployments/A", "u", expected=404)
        self.request("/exposures?deployment_id=A", "u", expected=404)
        for query in ("limit=0", "limit=501", "limit=1.0", "after=%2FA", "after=A/B/C"):
            self.request("/exposures?" + query, "o", expected=422)
        self.request("/releases", "f", RELEASE, expected=422)
        self.request("/releases", "f", RELEASE, "k" * 201, 422)
        self.request("/releases", "f", b'{"day":1,"day":2,"package":"p","version":"1.0.0"}', "dup", 422)
        self.request("/releases", "f", RELEASE, "k" * 200, 201)
        self.request("/releases", "f", b"{", "k" * 200, 422)
        self.request("/_test/reset", None, dict(RESET, teams=[]), expected=422)
        self.assertEqual(self.request("/summary", "o")["day"], 1)

    def test_concurrent_keys_and_plan(self):
        barrier = Barrier(50)

        def race(i):
            barrier.wait(timeout=5)
            return self.request("/releases", "f", RELEASE, "shared", 201)

        with ThreadPoolExecutor(50) as pool:
            self.assertEqual(list(pool.map(race, range(50))), [{"release": dict(RELEASE, ecosystem="plain", requires=[])}] * 50)
        self.request("/releases", "f", RELEASE, "other", 409)
        self.request("/deployments/A/scans", "s", SCAN, "shared")
        self.request("/advisories", "f", ADVISORY, "adv", 201)
        self.request("/releases", "f", dict(RELEASE, day=2, version="1.1.0"), "new", 201)
        plan = self.request("/plans", "o", {"day": 7, "slots": 2}, "p", 201)
        self.assertEqual(plan["plan"]["upgrades"],
                         [{"deployment_id": "A", "ecosystem": "plain", "package": "lib", "version": "1.1.0"}])
        self.request("/plans", "o", {"day": 7, "slots": 2}, "other", 409)
        self.assertEqual(self.request("/summary", "o")["open_exposures"], 1)

    def test_equivalent_versions_and_filter(self):
        packages = []
        spellings = [
            ("wren", "1.0.0+build", "1.0.0+scan"),
            ("heron", "1.0", "0!1"),
            ("crane", "1.00", "0:1.0-00"),
            ("plain", "1.0.0", "1.0.0"),
        ]
        for eco, released, scanned in spellings:
            record = dict(RELEASE, ecosystem=eco, version=released)
            self.request("/releases", "f", record, eco, 201)
            duplicate = self.request("/releases", "f", dict(record, version=scanned), eco+"dup", 409)
            self.assertEqual(duplicate["error"]["code"], "already_released")
            packages.append(dict(ecosystem=eco, package="lib", version=scanned))
        for eco, _, _ in spellings:
            advisory = dict(ADVISORY, advisory_id=eco, ecosystem=eco)
            self.request("/advisories", "f", advisory, eco+"adv", 201)
        scanned = self.request("/deployments/A/scans", "s", dict(SCAN, packages=packages), "scan")
        self.assertEqual(scanned["deployment"]["packages"], sorted(packages, key=lambda p: p["ecosystem"]))
        for eco, _, version in spellings:
            page = self.request("/exposures?limit=1&ecosystem="+eco, "t")
            self.assertFalse(page["has_more"])
            self.assertEqual([(p["ecosystem"], p["version"]) for p in page["exposures"]], [(eco, version)])
        self.request("/exposures?ecosystem=unknown", "o", expected=422)
        self.request("/exposures?ecosystem=", "o", expected=422)

    def test_predecessor_replay_keeps_legacy_payload(self):
        # A compact Stage 1 archive. Construct the wire data directly so the
        # test also runs in a standalone checkout without earlier stage files.
        state = reset(RESET)
        del state["yanked"], state["freezes"]
        for name in NEW_SECTIONS:
            del state[name]
        del state["history"], state["before"], state["change_days"], state["requires"]
        state["releases"]["lib"] = ["1.0.0"]
        state["day"] = 2
        state["deployments"]["A"].update(packages=SCAN["packages"], last_scan_day=2)
        lines = [encode(state)]
        for role, kind, target, body, status, answer in [
            ("feed", "releases", None, RELEASE, 201, {"release": RELEASE}),
            ("scanner", "scans", "A", SCAN, 200, {"deployment": state["deployments"]["A"]}),
        ]:
            name = encode([role, "old"]).decode()
            digest = hashlib.sha256(encode([kind, target, body])).hexdigest()
            lines.append(encode(name) + b" " + encode([digest, status, answer]))
        data = base64.b64encode(zlib.compress(b"\n".join(lines), 1)).decode()
        archive = {"format": "exposure-1", "data": data, "sha256": hashlib.sha256(data.encode()).hexdigest()}
        self.request("/_test/import", None, archive, expected=204)
        self.assertEqual(self.request("/releases", "f", RELEASE, "old", 201), {"release": RELEASE})
        old = self.request("/deployments/A/scans", "s", SCAN, "old")["deployment"]
        self.assertEqual(old["packages"], SCAN["packages"])
        current = self.request("/deployments/A", "o")["deployment"]
        self.assertEqual(current["packages"][0]["ecosystem"], "plain")
        self.request("/yanks", "f", dict(RELEASE, day=2), "yank")
        self.request("/deployments/A/scans", "s", SCAN, "new")

    def test_stage_two_import_floor_survives_new_export_and_restart(self):
        state = reset(RESET)
        for name in NEW_SECTIONS:
            del state[name]
        del state["history"], state["before"], state["change_days"], state["requires"]
        state["day"] = 8
        state["releases"]["heron/lib"] = ["1.0"]
        release = dict(RELEASE, ecosystem="heron", version="1.0", day=8)
        name = encode(["feed", "key"]).decode()
        digest = hashlib.sha256(encode(["releases", None, release])).hexdigest()
        row = encode(name) + b" " + encode([digest, 201, {"release": release}])
        data = base64.b64encode(zlib.compress(encode(state) + b"\n" + row, 1)).decode()
        doc = {"format": "exposure-2", "data": data, "sha256": hashlib.sha256(data.encode()).hexdigest()}
        self.request("/_test/import", None, doc, expected=204)
        self.request("/deployments/A/changes", "o", dict(day=12, criticality=5), "later")
        doc = self.request("/_test/export", None)
        self.request("/_test/import", None, doc, expected=204)
        self.stop(self.process)
        self.start()
        for path in ("/summary", "/deployments/A", "/exposures"):
            self.request(path + "?as_of=7", "o", expected=422)
        self.assertEqual(self.request("/deployments/A?as_of=8", "t")["deployment"]["criticality"], 2)
        self.assertEqual(self.request("/releases", "f", release, "key", 201), {"release": release})

    def test_stage_three_history_and_cutover(self):
        # The predecessor saved the deployment before each day's first mutation.
        state = reset(RESET)
        for name in NEW_SECTIONS:
            del state[name]
        state["history"] = {"floor": 0}
        state["day"] = 10
        state["releases"]["lib"] = ["1.0.0"]
        state["change_days"]["A"] = [2]
        old = encode([state["deployments"]["A"], {}])
        before = base64.b64encode(zlib.compress(old, 1)).decode()
        state["deployments"]["A"].update(last_scan_day=2, packages=[
            dict(SCAN["packages"][0], ecosystem="plain")])
        record = dict(ADVISORY, ecosystem="plain", published_day=2, exploited_day=None)
        del record["day"]
        state["advisories"]["V"] = record
        state["opened"]["A"] = {"V": 2}
        digest = hashlib.sha256(encode(["advisories", None, ADVISORY])).hexdigest()
        name = encode(["feed", "legacy"]).decode()
        rows = [encode(["before", "A/2"]) + b" " + encode(before),
                encode(["retry", name]) + b" " + encode([digest, 201, {"advisory": record}]),
                encode(state)]
        data = base64.b64encode(zlib.compress(b"\n".join(rows), 1)).decode()
        doc = {"format": "exposure-3", "data": data, "sha256": hashlib.sha256(data.encode()).hexdigest()}
        req = self.request
        req("/_test/import", None, doc, expected=204)
        req("/advisories/V/exploited", "f", {"day": 12, "since": 4}, "flag")
        req("/deployments/A/scans", "s", dict(day=10, packages=[]), "boundary")
        req("/_test/import", None, req("/_test/export", None), expected=204)
        self.stop(self.process)
        self.start()
        self.assertEqual(req("/advisories", "f", ADVISORY, "legacy", 201), {"advisory": record})
        req("/deployments/A/scans", "s", dict(SCAN, day=9), "old", 409)
        req("/summary?as_of=4&known=9", "o", expected=422)
        self.assertEqual(req("/summary?as_of=1", "o")["open_exposures"], 0)
        self.assertEqual(req("/summary?as_of=4&known=10", "o")["risk"], 180)
        self.assertEqual(req("/summary?as_of=4", "o")["risk"], 1800)
        self.assertEqual(req("/summary?as_of=10", "o")["open_exposures"], 0)
        self.assertEqual(req("/summary?as_of=10&known=10", "o")["open_exposures"], 1)

    def test_freezes_yanks_grouped_slots_and_recovery(self):
        release = dict(RELEASE, ecosystem="heron")
        for version in ("1", "2", "3"):
            self.request("/releases", "f", dict(release, version=version), version, 201)
        yank = dict(release, version="3.0")
        self.request("/yanks", "o", yank, "y", 403)
        self.request("/yanks", "f", yank, expected=422)
        self.assertEqual(self.request("/yanks", "f", yank, "y")["yank"]["version"], "3")
        self.request("/advisories", "f", dict(ADVISORY, ecosystem="heron"), "v", 201)
        for did in ("A", "B"):
            scan = dict(SCAN, packages=[dict(package="lib", ecosystem="heron", version="1.0")])
            self.request("/deployments/"+did+"/scans", "s", scan, did)
        freeze = {"deployment_id": "A", "day": 2, "from": 7, "until": 14}
        self.request("/freezes", "u", freeze, "x", 404)
        self.request("/freezes", "t", freeze, "x", 201)
        archive = self.request("/_test/export", None)
        self.request("/_test/reset", None, RESET, expected=204)
        self.request("/_test/import", None, archive, expected=204)
        self.stop(self.process)
        self.start()
        self.request("/freezes", "t", freeze, "x", 201)
        self.assertEqual(self.request("/yanks", "f", yank, "y")["yank"]["version"], "3")
        again = self.request("/yanks", "f", dict(yank, day=2), "again", 409)
        self.assertEqual(again["error"]["code"], "already_yanked")
        for day, expected in [(7, ["B"]), (14, ["B"]), (21, ["A", "B"])]:
            plan = self.request("/plans", "o", dict(day=day, slots=1), str(day), 201)
            self.assertEqual(sorted((u["deployment_id"], u["version"]) for u in plan["plan"]["upgrades"]),
                             [(did, "2") for did in expected])
        scan = dict(day=21, packages=[dict(package="lib", ecosystem="heron", version="3.00")])
        self.request("/deployments/B/scans", "s", scan, "zero", 422)
        scan["packages"][0]["version"] = "3.0.0"
        self.request("/deployments/B/scans", "s", scan, "yanked")

    def test_restart_rotation_transfer_and_refusal(self):
        path = "/deployments/A/scans"
        denied = self.request(path, "s", SCAN, "denied", 409)
        self.assertEqual(denied["error"]["code"], "unknown_release")
        self.request("/releases", "f", RELEASE, "r", 201)
        self.request("/advisories", "f", ADVISORY, "a", 201)
        first = self.request(path, "s", SCAN, "ok")
        self.request("/deployments/A/changes", "o", {"criticality": 3, "day": 8}, "change")
        self.request("/advisories/V/exploited", "f", {"day": 10}, "flag")
        self.request("/tokens", "o", {"day": 10, "role": "scanner", "token": "new"}, "rotate")
        self.stop(self.process)
        self.start()

        def verify():
            self.request(path, "s", SCAN, "ok", 401)
            self.assertEqual(self.request(path, "new", SCAN, "denied", 409), denied)
            self.assertEqual(self.request(path, "new", SCAN, "ok"), first)
            reused = self.request("/deployments/B/scans", "new", SCAN, "ok", 409)
            self.assertEqual(reused["error"]["code"], "idempotency_key_reuse")
            self.assertEqual(self.request("/summary", "o")["risk"], 13500)
            self.assertEqual(self.request("/exposures", "t")["exposures"][0]["fix_by"], 9)
            self.assertEqual(self.request("/exposures?after=A%2FV", "t")["exposures"], [])

        verify()
        archive = self.request("/_test/export", None)
        self.request("/_test/import", None, dict(archive, data="bad"), expected=422)
        verify()
        self.request("/_test/reset", None, RESET, expected=204)
        self.request("/_test/import", None, archive, expected=204)
        self.stop(self.process)
        self.start()
        verify()
        taken = self.request("/tokens", "o", {"day": 11, "role": "feed", "token": "s"}, "t", 409)
        self.assertEqual(taken["error"]["code"], "token_taken")



class AtomicityTest(unittest.TestCase):
    def test_failed_retry_storage_rolls_back_the_write(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        store.replace(reset(RESET))
        headers = Message()
        headers["Authorization"] = "Bearer f"
        headers["Idempotency-Key"] = "k"
        request = store, "POST", "/releases", headers, encode(RELEASE)
        store.db.execute("""CREATE TRIGGER fault BEFORE INSERT ON records
                         WHEN NEW.section='retry' BEGIN
                         SELECT RAISE(ABORT,'write failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            dispatch(*request)
        self.assertEqual(store.state, reset(RESET))
        store.db.execute("DROP TRIGGER fault")
        self.assertEqual(dispatch(*request), (201, {"release": dict(RELEASE, ecosystem="plain", requires=[])}))
