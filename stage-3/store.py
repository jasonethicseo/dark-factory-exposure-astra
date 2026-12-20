"""Atomic state and retry storage for a single service process."""

import base64
import hashlib
import json
import sqlite3
import zlib


def encode(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()


def empty_state():
    return dict(day=0, credentials={}, tokens={}, deployments={}, releases={},
                advisories={}, opened={}, plans={}, yanked={}, freezes={})


def upgrade_plain(state):
    """Upgrade current records only. Completed responses keep their original shape."""
    if state.keys() != empty_state().keys() - {"yanked", "freezes"}:
        raise ValueError
    state.update(yanked={}, freezes={})
    for advisory in state["advisories"].values():
        advisory["ecosystem"] = "plain"
    for deployment in state["deployments"].values():
        for item in deployment["packages"]:
            item["ecosystem"] = "plain"
    for plan in state["plans"].values():
        for item in plan["upgrades"]:
            item["ecosystem"] = "plain"


class Store:
    """The caller holds the service lock through each read/modify/commit.

    Keep the fleet in memory, but leave potentially large historical responses
    on disk. A failed commit discards the in-memory changes by reloading.
    """

    def __init__(self, path):
        db = self.db = sqlite3.connect(path, check_same_thread=False)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("""CREATE TABLE IF NOT EXISTS records(
            section TEXT, name TEXT, value BLOB NOT NULL,
            PRIMARY KEY(section,name)) WITHOUT ROWID""")
        self.reload()

    def reload(self):
        state = empty_state()
        for section, name, value in self.db.execute(
                "SELECT section,name,value FROM records WHERE section != 'retry'"):
            if section == "day":
                state["day"] = json.loads(value)
            else:
                state[section][name] = json.loads(value)
        self.state = state

    def previous(self, name):
        row = self.db.execute(
            "SELECT value FROM records WHERE section='retry' AND name=?", (name,)
        ).fetchone()
        if row:
            return json.loads(row[0])

    def commit(self, changes, name, record):
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO records VALUES(?,?,?)", (
                (section, key, encode(self.state[section][key]))
                for section, key in changes
            ))
            self.db.execute("INSERT OR REPLACE INTO records VALUES('day','',?)",
                            (encode(self.state["day"]),))
            self.db.execute("INSERT INTO records VALUES('retry',?,?)", (name, encode(record)))

    def replace(self, state, retries=()):
        with self.db:
            self.db.execute("DELETE FROM records")
            self.db.execute("INSERT INTO records VALUES('day','',?)", (encode(state["day"]),))
            self.db.executemany("INSERT INTO records VALUES(?,?,?)", (
                (section, name, encode(value))
                for section, items in state.items() if section != "day"
                for name, value in items.items()
            ))
            self.db.executemany("INSERT INTO records VALUES('retry',?,?)", retries)
        self.state = state

    def export(self):
        # Retry bodies are already encoded. Avoid decoding every old scan
        # just to write it back to the wire.
        rows = self.db.execute("SELECT name,value FROM records WHERE section='retry' ORDER BY name")
        lines = [encode(self.state)]
        lines.extend(encode(name) + b" " + value for name, value in rows)
        data = base64.b64encode(zlib.compress(b"\n".join(lines), 1)).decode()
        return {"format": "exposure-2", "data": data, "sha256": hashlib.sha256(data.encode()).hexdigest()}

    def restore(self, doc):
        if (not isinstance(doc, dict) or doc.keys() != {"format", "data", "sha256"}
                or doc["format"] not in ("exposure-1", "exposure-2") or not isinstance(doc["data"], str)
                or hashlib.sha256(doc["data"].encode()).hexdigest() != doc["sha256"]):
            raise ValueError
        try:
            raw = zlib.decompress(base64.b64decode(doc["data"], validate=True))
            lines = iter(raw.splitlines())
            state = json.loads(next(lines))
            if doc["format"] == "exposure-1":
                upgrade_plain(state)
            if state.keys() != empty_state().keys() or type(state["day"]) is not int:
                raise ValueError
            if any(not isinstance(v, dict) for k, v in state.items() if k != "day"):
                raise ValueError
            decoder = json.JSONDecoder()

            def records():
                for line in lines:
                    name, end = decoder.raw_decode(line.decode("ascii"))
                    if not isinstance(name, str) or line[end:end + 1] != b" ":
                        raise ValueError
                    value = line[end + 1:]
                    fingerprint, status, response = json.loads(value)
                    if not (isinstance(fingerprint, str) and type(status) is int
                            and isinstance(response, dict)):
                        raise ValueError
                    yield name, value

            self.replace(state, records())
        except (zlib.error, StopIteration, AttributeError, TypeError, KeyError,
                sqlite3.IntegrityError) as exc:
            raise ValueError from exc
