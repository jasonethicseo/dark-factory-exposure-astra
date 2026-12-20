"""Dependency graph queries on an installed or proposed package set."""

from collections import defaultdict

from versions import package_key, version_key


def requirements(s, item):
    """A scan can use an equivalent spelling of the published version."""
    releases = s.get("requires", {}).get(package_key(item))
    if not releases:
        return []
    text = item["version"]
    if text in releases:
        return releases[text]
    eco = item.get("ecosystem", "plain")
    if eco != "plain":
        key = version_key(text, eco)
        for version, reqs in releases.items():
            if version_key(version, eco) == key:
                return reqs
    return []


def dependency_key(item, requirement):
    return package_key({"ecosystem": item.get("ecosystem", "plain"),
                        "package": requirement["package"]})


def holds(item, interval):
    if item is None:
        return False
    eco = item.get("ecosystem", "plain")
    key = version_key(item["version"], eco)
    start, end = interval["introduced"], interval["fixed"]
    return ((start is None or version_key(start, eco) <= key)
            and (end is None or key < version_key(end, eco)))


def roots_by_package(s, packages):
    """Trace paths from roots, independent of whether each edge's range holds."""
    installed = {package_key(item): item for item in packages}
    children = {}
    roots = set(installed)
    for key, item in installed.items():
        targets = {dependency_key(item, r) for r in requirements(s, item)}
        children[key] = targets.intersection(installed)
        roots.difference_update(children[key])

    via = {key: [] for key in installed}
    for root in sorted(roots):
        # A root reaches itself. One traversal per root deduplicates diamonds
        # and terminates on cycles, including cycles with an incoming edge.
        seen = set()
        stack = [root]
        while stack:
            key = stack.pop()
            if key not in seen:
                seen.add(key)
                via[key].append(installed[root]["package"])
                stack.extend(children[key])
    return via


def valid_plan(s, upgrades):
    """Check incoming and outgoing edges in the simultaneous final state."""
    changes = defaultdict(dict)
    for item in upgrades:
        changes[item["deployment_id"]][package_key(item)] = item
    for did, replacements in changes.items():
        installed = s["deployments"][did]["packages"]
        final = {package_key(item): item for item in installed}
        final.update(replacements)
        for key, item in final.items():
            for req in requirements(s, item):
                child = dependency_key(item, req)
                if key in replacements or child in replacements:
                    if not holds(final.get(child), req["range"]):
                        return False
    return True
