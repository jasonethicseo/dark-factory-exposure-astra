"""Atomic state and retry storage for a single service process."""

import base64
import hashlib
import json
import sqlite3
import zlib

import history


NEW_SECTIONS = {"baseline", "settings", "scans", "acceptances", "revisions", "reported"}


def encode(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()


def empty_state():
    return dict(day=0, credentials={}, tokens={}, deployments={}, releases={},
                advisories={}, opened={}, plans={}, yanked={}, freezes={}, requires={},
                history={"floor": 0, "epoch": 0, "serial": 0}, change_days={}, before={},
                **{name: {} for name in NEW_SECTIONS})


def upgrade_plain(state):
    """Upgrade current records only. Completed responses keep their original shape."""
    if "yanked" in state or "freezes" in state:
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


class Archive:
    """Compress immutable rows once. SQLite remains the source of truth."""

    def __init__(self):
        self.stream = zlib.compressobj(1)
        self.data = bytearray()

    def append(self, section, name, value):
        line = encode([section, name]) + b" " + value + b"\n"
        self.data.extend(self.stream.compress(line))

    def finish(self, state):
        # Finalize a copy so export never changes the live stream.
        stream = self.stream.copy()
        tail = stream.compress(encode(dict(state, before={}))) + stream.flush()
        data = base64.b64encode(self.data + tail).decode()
        return {"format": "exposure-4", "data": data, "sha256": hashlib.sha256(data.encode()).hexdigest()}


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
        self.archive = Archive()
        for section, name, value in self.db.execute("SELECT section,name,value FROM records"):
            if section in ("retry", "before"):
                self.archive.append(section, name, value)
            if section == "retry":
                continue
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
        rows = [(section, key, encode(self.state[section][key])) for section, key in changes]
        rows.append(("day", "", encode(self.state["day"])))
        retry = encode(record)
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO records VALUES(?,?,?)", rows)
            self.db.execute("INSERT INTO records VALUES('retry',?,?)", (name, retry))
        for section, key, value in rows:
            if section == "before":
                self.archive.append(section, key, value)
        self.archive.append("retry", name, retry)

    def replace(self, state, retries=()):
        archive = Archive()

        def rows():
            yield "day", "", encode(state["day"])
            for section, items in state.items():
                if section == "day":
                    continue
                for name, item in items.items():
                    value = encode(item)
                    if section == "before":
                        archive.append(section, name, value)
                    yield section, name, value
            for name, value in retries:
                archive.append("retry", name, value)
                yield "retry", name, value

        with self.db:
            self.db.execute("DELETE FROM records")
            self.db.executemany("INSERT INTO records VALUES(?,?,?)", rows())
        self.state = state
        self.archive = archive

    def export(self):
        return self.archive.finish(self.state)

    def restore(self, doc):
        if (not isinstance(doc, dict) or doc.keys() != {"format", "data", "sha256"}
                or doc["format"] not in ("exposure-1", "exposure-2", "exposure-3", "exposure-4")
                or not isinstance(doc["data"], str)
                or hashlib.sha256(doc["data"].encode()).hexdigest() != doc["sha256"]):
            raise ValueError
        try:
            raw = zlib.decompress(base64.b64decode(doc["data"], validate=True))
            legacy = doc["format"] in ("exposure-1", "exposure-2")
            lines = raw.splitlines()
            del raw
            state = json.loads(lines.pop(0 if legacy else -1))
            if doc["format"] == "exposure-1":
                upgrade_plain(state)
            previous = empty_state().keys() - NEW_SECTIONS
            if legacy:
                if state.keys() != previous - {"requires", "history", "change_days", "before"}:
                    raise ValueError
                state.update(requires={}, history={"floor": state["day"]}, change_days={}, before={})
            if doc["format"] != "exposure-4":
                if state.keys() != previous:
                    raise ValueError
                state.update({name: {} for name in NEW_SECTIONS})
                history.initialize(state)
            if state.keys() != empty_state().keys() or type(state["day"]) is not int:
                raise ValueError
            if any(not isinstance(v, dict) for k, v in state.items() if k != "day"):
                raise ValueError
            floor = state["history"]["floor"]
            if type(floor) is not int or not 0 <= floor <= state["history"]["epoch"] <= state["day"]:
                raise ValueError
            decoder = json.JSONDecoder()

            retries = []
            for line in lines:
                label, end = decoder.raw_decode(line.decode("ascii"))
                section, name = ("retry", label) if legacy else label
                if not isinstance(name, str) or line[end:end + 1] != b" ":
                    raise ValueError
                value = line[end + 1:]
                if section == "before":
                    if name in state["before"]:
                        raise ValueError
                    state["before"][name] = json.loads(value)
                elif section == "retry":
                    fingerprint, status, response = json.loads(value)
                    if not (isinstance(fingerprint, str) and type(status) is int
                            and isinstance(response, dict)):
                        raise ValueError
                    retries.append((name, value))
                else:
                    raise ValueError
            del lines
            self.replace(state, retries)
        except (zlib.error, IndexError, AttributeError, TypeError, KeyError,
                sqlite3.IntegrityError) as exc:
            raise ValueError from exc
