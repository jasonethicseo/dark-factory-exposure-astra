"""HTTP-independent Exposure operations. All entry points run under one lock."""

import hashlib
import json
import re
from urllib.parse import parse_qs, unquote

import dependencies
import fleet
import history
from store import empty_state, encode
from validation import valid_id, validate
from versions import ECOSYSTEMS, package_key, version_key


ROUTES = {
    ("GET", "/health"): ("health", ()),
    ("GET", "/_test/export"): ("export", ()),
    ("POST", "/_test/import"): ("import", ()),
    ("POST", "/_test/reset"): ("reset", ()),
    ("POST", "/tokens"): ("tokens", ("ops",)),
    ("POST", "/releases"): ("releases", ("feed",)),
    ("POST", "/yanks"): ("yanks", ("feed",)),
    ("POST", "/acceptances"): ("acceptances", ("ops", "team")),
    ("POST", "/advisories/{id}/amendments"): ("amendments", ("feed",)),
    ("POST", "/advisories/{id}/withdrawal"): ("withdrawal", ("feed",)),
    ("POST", "/freezes"): ("freezes", ("ops", "team")),
    ("POST", "/advisories"): ("advisories", ("feed",)),
    ("POST", "/advisories/{id}/exploited"): ("exploited", ("feed",)),
    ("POST", "/deployments/{id}/scans"): ("scans", ("scanner",)),
    ("POST", "/deployments/{id}/changes"): ("changes", ("ops",)),
    ("POST", "/plans"): ("plans", ("ops",)),
    ("GET", "/deployments/{id}"): ("deployment", ("ops", "team")),
    ("GET", "/advisories/{id}"): ("advisory", ("ops",)),
    ("GET", "/exposures"): ("exposures", ("ops", "team")),
    ("GET", "/summary"): ("summary", ("ops",)),
}


def error(code, status=409):
    return status, {"error": {"code": code, "message": code.replace("_", " ")}}


INVALID = error("validation_failed", 422)
MISSING = error("not_found", 404)


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def invalid_number(_):
    raise ValueError


def parse(raw):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object,
                      parse_constant=invalid_number)


def reset(body):
    state = empty_state()
    for role in ("ops", "feed", "scanner"):
        grant(state, role, body[role + "_token"])
    for team in body["teams"]:
        grant(state, "team/" + team["team_id"], team["token"])
    for dep in body["deployments"]:
        state["deployments"][dep["deployment_id"]] = dict(dep, packages=[], last_scan_day=None)
    history.initialize(state)
    return state


def grant(state, caller, token):
    state["tokens"][token] = caller
    state["credentials"][caller] = token


def authenticate(state, headers):
    values = headers.get_all("Authorization", [])
    if len(values) == 1:
        scheme, _, token = values[0].partition(" ")
        if scheme.lower() == "bearer":
            caller = state["tokens"].get(token)
            if caller and state["credentials"][caller] == token:
                return caller


def visible(state, did, team):
    dep = state["deployments"].get(did)
    return dep and (not team or dep["team_id"] == team)


def read(state, kind, target, team, query):
    if kind == "advisory":
        return 200, {"advisory": state["advisories"][target]}

    fields = parse_qs(query, keep_blank_values=True)
    if kind in ("deployment", "summary"):
        try:
            day, known = history.parse_dates(state, fields)
        except ValueError:
            return INVALID
        if kind == "deployment":
            if "known" in fields:
                return INVALID
            return 200, {"deployment": history.deployment(state, target, day)}
        return 200, fleet.summary(history.view(state, day, known))

    if any(len(values) != 1 for values in fields.values()):
        return INVALID
    did = fields.get("deployment_id", [None])[0]
    if did is not None and not visible(state, did, team):
        return MISSING
    after = fields.get("after", [None])[0]
    if after is not None:
        parts = after.split("/")
        if len(parts) != 2 or not all(map(valid_id, parts)):
            return INVALID
    limit = fields.get("limit", ["100"])[0].lstrip("0")
    if not re.fullmatch("[0-9]{1,3}", limit) or int(limit) > 500:
        return INVALID
    ecosystem = fields.get("ecosystem", [None])[0]
    if ecosystem is not None and ecosystem not in ECOSYSTEMS:
        return INVALID
    try:
        day, known = history.parse_dates(state, fields)
    except ValueError:
        return INVALID
    snapshot = history.view(state, day, known, did, team)
    return 200, fleet.exposures(snapshot, team or None, did, after, int(limit), ecosystem)


def released_as(state, item):
    """Resolve a scan or feed version to the exact release spelling."""
    ecosystem = item["ecosystem"]
    key = version_key(item["version"], ecosystem)
    for text in state["releases"].get(package_key(item), ()):
        if version_key(text, ecosystem) == key:
            return text
    return None


def check_plan(state, day, slots, upgrades):
    """Check the planner's result against the current scan and release catalogue."""
    used, groups = set(), set()
    for item in upgrades:
        did, package, version = item["deployment_id"], package_key(item), item["version"]
        ecosystem = item["ecosystem"]
        dep = state["deployments"][did]
        current = next((p["version"] for p in dep["packages"] if package_key(p) == package), None)
        key = version_key(version, ecosystem)
        groups.add((package, key, did if ecosystem == "plain" else None))
        if (day % 7 not in dep["windows"] or fleet.frozen(state, did, day) or current is None
                or version not in state["releases"][package]
                or version in state["yanked"].get(package, ())
                or key <= version_key(current, ecosystem)
                or (did, package) in used or len(groups) > slots):
            raise RuntimeError("Invalid upgrade from planner")
        used.add((did, package))
    if not dependencies.valid_plan(state, upgrades):
        raise RuntimeError("Upgrade set breaks a package requirement")


def apply(state, kind, target, body, changes, team):
    """Check state conflicts before modifying anything. Track each dirty record."""
    day = body["day"]
    earliest = state["day"]
    if kind == "scans":
        earliest = max(state["history"]["epoch"], earliest - 14)
    if day < earliest:
        return error("stale_time")
    # Normalize only after fingerprinting the original request for retries.
    if kind in ("releases", "yanks", "advisories"):
        body.setdefault("ecosystem", "plain")
    if kind == "tokens":
        caller = body["role"] if "role" in body else "team/" + body["team_id"]
        if caller not in state["credentials"]:
            return MISSING
        token = body["token"]
        if token in state["tokens"]:
            return error("token_taken")
        grant(state, caller, token)
        changes.extend([("credentials", caller), ("tokens", token)])
        result = 200, {"token": {k: v for k, v in body.items() if k != "token"}}
    elif kind == "releases":
        package = package_key(body)
        if released_as(state, body) is not None:
            return error("already_released")
        state["releases"].setdefault(package, []).append(body["version"])
        changes.append(("releases", package))
        if body.setdefault("requires", []):
            state["requires"].setdefault(package, {})[body["version"]] = body["requires"]
            changes.append(("requires", package))
        result = 201, {"release": body}
    elif kind == "yanks":
        package = package_key(body)
        version = released_as(state, body)
        if version is None:
            return error("unknown_release")
        if version in state["yanked"].get(package, ()):
            return error("already_yanked")
        state["yanked"].setdefault(package, []).append(version)
        changes.append(("yanked", package))
        result = 200, {"yank": dict(body, version=version)}
    elif kind == "freezes":
        did = body["deployment_id"]
        if not visible(state, did, team):
            return MISSING
        state["freezes"].setdefault(did, []).append(body)
        changes.append(("freezes", did))
        result = 201, {"freeze": body}
    elif kind == "acceptances":
        did, aid = body["deployment_id"], body["advisory_id"]
        if not visible(state, did, team):
            return MISSING
        if aid not in state["opened"].get(did, {}):
            return error("not_exposed")
        acceptance = {"deployment_id": did, "advisory_id": aid, "from": day, "until": body["until"]}
        state["acceptances"].setdefault(did, {}).setdefault(aid, []).append(acceptance)
        changes.append(("acceptances", did))
        result = 201, {"acceptance": acceptance}
    elif kind == "advisories":
        aid = body["advisory_id"]
        if aid in state["advisories"]:
            return error("already_exists")
        advisory = dict(body, published_day=day, exploited_day=None, amended_day=None, withdrawn_day=None)
        del advisory["day"]
        state["advisories"][aid] = advisory
        changes.append(("advisories", aid))
        history.revise(state, aid, day, changes)
        result = 201, {"advisory": advisory}
    elif kind in ("exploited", "amendments", "withdrawal"):
        advisory = state["advisories"][target]
        if advisory["withdrawn_day"] is not None:
            return error("withdrawn")
        if kind == "exploited":
            since = body.get("since", day)
            if since < advisory["published_day"]:
                return error("before_publication")
            if advisory["exploited_day"] is not None:
                return error("already_exploited")
            advisory["exploited_day"] = since
            state["reported"][target] = day
            changes.append(("reported", target))
        else:
            if kind == "withdrawal":
                advisory["withdrawn_day"] = day
            else:
                advisory.update({k: v for k, v in body.items() if k != "day"})
                advisory["amended_day"] = day
            history.revise(state, target, day, changes)
        changes.append(("advisories", target))
        result = 200, {"advisory": advisory}
    elif kind == "scans":
        for item in body["packages"]:
            item.setdefault("ecosystem", "plain")
            if released_as(state, item) is None:
                return error("unknown_release")
        packages = sorted(body["packages"], key=lambda p: (p["ecosystem"], p["package"]))
        history.scan(state, target, day, packages, changes)
        result = 200, {"deployment": state["deployments"][target]}
    elif kind == "changes":
        dep = state["deployments"][target]
        settings = {k: v for k, v in body.items() if k != "day"}
        state["settings"].setdefault(target, []).append([day, settings])
        dep.update(settings)
        changes.extend([("deployments", target), ("settings", target)])
        result = 200, {"deployment": dep}
    else:
        if str(day) in state["plans"]:
            return error("already_planned")
        upgrades = fleet.plan(state, day, body["slots"])
        check_plan(state, day, body["slots"], upgrades)
        plan = dict(body, upgrades=upgrades)
        state["plans"][str(day)] = plan
        changes.append(("plans", str(day)))
        result = 201, {"plan": plan}
    state["day"] = max(day, state["day"])
    return result


def dispatch(store, method, url, headers, raw):
    state = store.state
    path, _, query = url.partition("?")
    parts = path.split("/")
    target = None
    if len(parts) >= 3 and parts[1] in ("advisories", "deployments"):
        target = unquote(parts[2])
        parts[2] = "{id}"
    route = ROUTES.get((method, "/".join(parts)))
    if route is None:
        return MISSING
    kind, roles = route
    if not roles:
        if kind == "health":
            return 200, {"status": "ok"}
        if kind == "export":
            return 200, store.export()
        try:
            body = parse(raw)
            if kind == "reset":
                validate(kind, body)
                store.replace(reset(body))
            else:
                store.restore(body)
        except (ValueError, RecursionError):
            return INVALID
        return 204, None

    caller = authenticate(state, headers)
    if caller is None:
        return error("unauthenticated", 401)
    role, _, team = caller.partition("/")
    if role not in roles:
        return error("forbidden", 403)

    failure = None
    if target is not None:
        if parts[1] == "deployments" and not visible(state, target, team):
            failure = MISSING
        if parts[1] == "advisories" and target not in state["advisories"]:
            failure = MISSING
    if method == "GET":
        return failure or read(state, kind, target, team, query)

    keys = headers.get_all("Idempotency-Key", [])
    if len(keys) != 1 or not 1 <= len(keys[0]) <= 200:
        return failure or INVALID
    name = encode([caller, keys[0]]).decode()
    try:
        body = parse(raw)
        # A missing advisory has no ecosystem for range validation. Preserve
        # the request fingerprint so its original 404 can still be replayed.
        if not failure:
            if kind == "amendments":
                validate(kind, body, state["advisories"][target]["ecosystem"])
            else:
                validate(kind, body)
        fingerprint = hashlib.sha256(encode([kind, target, body])).hexdigest()
    except (ValueError, RecursionError):
        failure = failure or INVALID
        fingerprint = "invalid"

    previous = store.previous(name)
    if previous:
        if failure:
            return failure
        if previous[0] != fingerprint:
            return error("idempotency_key_reuse")
        return previous[1], previous[2]

    changes = []
    try:
        status, answer = failure or apply(state, kind, target, body, changes, team)
        store.commit(changes, name, [fingerprint, status, answer])
    except Exception:
        store.reload()
        raise
    return status, answer
