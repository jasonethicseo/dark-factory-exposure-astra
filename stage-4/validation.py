"""Strict validation of decoded JSON. State-dependent checks belong to the service."""

import re

from versions import ECOSYSTEMS, package_key, version_key


_ID = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
_PACKAGE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


def valid_id(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _require(ok):
    if not ok:
        raise ValueError("Invalid request field")


def _fields(obj, required, optional=()):
    _require(isinstance(obj, dict))
    _require(required <= obj.keys() <= required.union(optional))


def _integer(value, low=0, high=None):
    # bool is an int subclass in Python, but a separate type on the wire.
    _require(type(value) is int and low <= value and (high is None or value <= high))


def _list(value):
    _require(isinstance(value, list))
    return value


def _token(value):
    _require(isinstance(value, str) and value)
    value.encode("utf-8")


def _distinct_add(seen, value):
    _require(value not in seen)
    seen.add(value)


def _settings(obj):
    if "criticality" in obj:
        _integer(obj["criticality"], 1, 5)
    if "windows" in obj:
        windows = _list(obj["windows"])
        _require(1 <= len(windows) <= 7)
        seen = set()
        for d in windows:
            _integer(d, 0, 6)
            _distinct_add(seen, d)


def _reset(obj):
    roles = {"feed_token", "scanner_token", "ops_token"}
    _fields(obj, roles | {"teams", "deployments"})
    teams, deployments, tokens = set(), set(), set()
    for role in roles:
        _token(obj[role])
        _distinct_add(tokens, obj[role])
    for team in _list(obj["teams"]):
        _fields(team, {"team_id", "token"})
        _require(valid_id(team["team_id"]))
        _distinct_add(teams, team["team_id"])
        _token(team["token"])
        _distinct_add(tokens, team["token"])
    for dep in _list(obj["deployments"]):
        _fields(dep, {"deployment_id", "team_id", "criticality", "windows"})
        _require(valid_id(dep["deployment_id"]))
        _distinct_add(deployments, dep["deployment_id"])
        _require(valid_id(dep["team_id"]) and dep["team_id"] in teams)
        _settings(dep)


def _package(obj):
    value = obj["package"]
    _require(isinstance(value, str) and _PACKAGE.fullmatch(value))
    ecosystem = obj.get("ecosystem", "plain")
    _require(ecosystem in ECOSYSTEMS)
    return ecosystem


def _range(interval, ecosystem):
    _fields(interval, {"introduced", "fixed"})
    start, end = interval["introduced"], interval["fixed"]
    lower = None if start is None else version_key(start, ecosystem)
    upper = None if end is None else version_key(end, ecosystem)
    _require(lower is None or upper is None or lower < upper)


def _release(obj):
    _fields(obj, {"day", "package", "version"}, {"ecosystem", "requires"})
    ecosystem = _package(obj)
    version_key(obj["version"], ecosystem)
    requirements = _list(obj.get("requires", []))
    _require(len(requirements) <= 10)
    seen = {obj["package"]}
    for req in requirements:
        _fields(req, {"package", "range"})
        _package(req)
        _distinct_add(seen, req["package"])
        _range(req["range"], ecosystem)


def _advisory(obj):
    _fields(obj, {"day", "package", "advisory_id", "severity", "likelihood", "ranges"}, {"ecosystem"})
    ecosystem = _package(obj)
    _require(valid_id(obj["advisory_id"]))
    _integer(obj["severity"], 0, 100)
    _integer(obj["likelihood"], 0, 1000)
    _ranges(obj["ranges"], ecosystem)


def _ranges(value, ecosystem):
    ranges = _list(value)
    _require(1 <= len(ranges) <= 10)
    for interval in ranges:
        _range(interval, ecosystem)


def validate(kind, body, ecosystem="plain"):
    """Raise ValueError on schema failure, without mutating or normalizing the body."""
    if kind == "reset":
        return _reset(body)
    _require(isinstance(body, dict))
    _integer(body.get("day"))
    if kind == "tokens":
        _fields(body, {"day", "token"}, {"role", "team_id"})
        _token(body["token"])
        _require(("role" in body) != ("team_id" in body))
        if "role" in body:
            _require(body["role"] in ("feed", "scanner"))
        else:
            _require(valid_id(body["team_id"]))
    elif kind == "releases":
        _release(body)
    elif kind == "yanks":
        _fields(body, {"day", "package", "version"}, {"ecosystem"})
        version_key(body["version"], _package(body))
    elif kind == "freezes":
        _fields(body, {"day", "deployment_id", "from", "until"})
        _require(valid_id(body["deployment_id"]))
        _integer(body["from"], body["day"])
        _integer(body["until"], body["from"])
    elif kind == "advisories":
        _advisory(body)
    elif kind == "amendments":
        _fields(body, {"day"}, {"ranges", "severity"})
        _require(len(body) > 1)
        if "ranges" in body:
            _ranges(body["ranges"], ecosystem)
        if "severity" in body:
            _integer(body["severity"], 0, 100)
    elif kind == "withdrawal":
        _fields(body, {"day"})
    elif kind == "exploited":
        _fields(body, {"day"}, {"since"})
        if "since" in body:
            _integer(body["since"], 0, body["day"])
    elif kind == "acceptances":
        _fields(body, {"day", "deployment_id", "advisory_id", "until"})
        _require(valid_id(body["deployment_id"]) and valid_id(body["advisory_id"]))
        _integer(body["until"], body["day"])
    elif kind == "scans":
        _fields(body, {"day", "packages"})
        seen = set()
        for item in _list(body["packages"]):
            _fields(item, {"package", "version"}, {"ecosystem"})
            version_key(item["version"], _package(item))
            _distinct_add(seen, package_key(item))
    elif kind == "changes":
        _fields(body, {"day"}, {"criticality", "windows"})
        _require(len(body) > 1)
        _settings(body)
    elif kind == "plans":
        _fields(body, {"day", "slots"})
        _integer(body["slots"], 0, 1000)
    else:
        raise ValueError("Unknown operation")
