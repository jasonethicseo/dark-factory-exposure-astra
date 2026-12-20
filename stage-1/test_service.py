"""Black-box checks against an isolated service process and temporary database."""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
from http.client import HTTPConnection
from pathlib import Path
from threading import Barrier

from service import dispatch, reset
from store import Store, encode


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


class HTTPTests(unittest.TestCase):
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
            self.assertEqual(list(pool.map(race, range(50))), [{"release": RELEASE}] * 50)
        self.request("/releases", "f", RELEASE, "other", 409)
        self.request("/deployments/A/scans", "s", SCAN, "shared")
        self.request("/advisories", "f", ADVISORY, "adv", 201)
        self.request("/releases", "f", dict(RELEASE, day=2, version="1.1.0"), "new", 201)
        plan = self.request("/plans", "o", {"day": 7, "slots": 2}, "p", 201)
        self.assertEqual(plan["plan"]["upgrades"],
                         [{"deployment_id": "A", "package": "lib", "version": "1.1.0"}])
        self.request("/plans", "o", {"day": 7, "slots": 2}, "other", 409)
        self.assertEqual(self.request("/summary", "o")["open_exposures"], 1)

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
        self.assertEqual(dispatch(*request), (201, {"release": RELEASE}))
