#!/usr/bin/env python3
"""Do any of the installed packages have a published security hole? Asks https://api.osv.dev and prints what to update.

Looks at the Python packages in this interpreter and in the image service's venv, and at frontend/package-lock.json.
Only package names and version numbers are sent. Nothing is installed or changed.

    venv/bin/python scripts/check_known_holes.py          exit 0 = nothing known, 1 = holes found, 2 = could not check
"""
import json
import os
import re
import subprocess
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OSV = "https://api.osv.dev/v1"
LOCK = os.path.join(ROOT, "frontend", "package-lock.json")
ML_PYTHON = os.path.expanduser("~/buynder-ml/venv/bin/python")
LIST = ("import importlib.metadata as m, json; "
        "print(json.dumps(sorted({(d.metadata['Name'].lower(), d.version) for d in m.distributions() if d.metadata['Name']})))")


def python_packages(interpreter):
    out = subprocess.run([interpreter, "-I", "-c", LIST], capture_output=True, text=True, timeout=60, check=True)
    return {("PyPI", name, version) for name, version in json.loads(out.stdout)}


def npm_packages(lock=LOCK):
    with open(lock, encoding="utf-8") as f:
        packages = json.load(f).get("packages", {})
    found = set()
    for path, info in packages.items():
        if path and info.get("version"):
            name = info.get("name") or path.rsplit("node_modules/", 1)[-1]
            found.add(("npm", name, info["version"]))
    return found


def ask(path, body=None, timeout=30):
    req = urllib.request.Request(OSV + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "User-Agent": "package-check"})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.load(res)


def number(version):
    """A version as something that sorts: the numbers in order, and a pre-release before its release."""
    main = re.match(r"v?(\d+(?:\.\d+)*)(.*)", version.strip())
    if not main:
        return ((0,), 0, version)
    parts = [int(p) for p in main.group(1).split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    rest = main.group(2)
    return (tuple(parts), 0 if re.match(r"[-.]?(a|b|rc|alpha|beta|dev|pre)", rest, re.I) else 1, rest)


def same_name(a, b):
    return re.sub(r"[-_.]+", "-", a).lower() == re.sub(r"[-_.]+", "-", b).lower()


def fixed_in(vuln, ecosystem, name, version):
    """(False, the first version that fixes the range this version is in), (True, the last version with the hole) when
    only that is published, or None when neither is."""
    best = last = None
    for hit in vuln.get("affected", []):
        package = hit.get("package", {})
        if package.get("ecosystem") != ecosystem or not same_name(package.get("name", ""), name):
            continue
        for span in hit.get("ranges", []):
            if span.get("type") == "GIT":                        # commit ids, not versions
                continue
            inside = False
            for event in span.get("events", []):
                if "introduced" in event:
                    inside = event["introduced"] == "0" or number(version) >= number(event["introduced"])
                elif "fixed" in event and inside:
                    if number(version) < number(event["fixed"]):
                        if best is None or number(event["fixed"]) < number(best):
                            best = event["fixed"]
                    inside = False
                elif "last_affected" in event and inside:
                    if number(version) <= number(event["last_affected"]):
                        last = event["last_affected"]
                    inside = False
    return (False, best) if best else (True, last) if last else None


def needed(fixes):
    """What to update to so that every one of these is fixed, in words, or None when one has no answer."""
    if not fixes or None in fixes:
        return None
    after, version = max(fixes, key=lambda f: (number(f[1]), f[0]))     # "newer than X" beats "X" for the same X
    return f"newer than {version}" if after else version


def check(packages, ask=ask):
    """[(ecosystem, name, version, [ids], version that fixes them all or None)] for every package with a known hole."""
    packages = sorted(packages)
    found, details = [], {}
    for start in range(0, len(packages), 500):
        batch = packages[start:start + 500]
        body = {"queries": [{"package": {"ecosystem": e, "name": n}, "version": v} for e, n, v in batch]}
        results = ask("/querybatch", body)["results"]
        if len(results) != len(batch):
            raise ValueError("osv answered for a different number of packages")
        for (ecosystem, name, version), result in zip(batch, results):
            ids, seen, fixes = [], set(), []
            for entry in sorted(result.get("vulns", []), key=lambda v: (not v["id"].startswith("GHSA"), v["id"])):
                vuln = details.get(entry["id"]) or details.setdefault(entry["id"], ask("/vulns/" + entry["id"]))
                names = {vuln["id"], *vuln.get("aliases", [])}
                if vuln.get("withdrawn") or names & seen:        # the same hole under a second number
                    continue
                seen |= names
                ids.append(vuln["id"])
                fixes.append(fixed_in(vuln, ecosystem, name, version))
            if ids:
                found.append((ecosystem, name, version, ids, needed(fixes)))
    return found


def installed():
    packages = python_packages(sys.executable) | npm_packages()
    if os.path.exists(ML_PYTHON):
        packages |= python_packages(ML_PYTHON)
    return packages


def summary_line(findings=None):
    """One line for the daily report. Never raises."""
    try:
        findings = check(installed()) if findings is None else findings
    except Exception as e:
        return f"Known security holes: could not check ({type(e).__name__})."
    if not findings:
        return "Known security holes in packages: none."
    items = ", ".join(f"{n} {v} -> {fix or 'no fix yet'}" for _, n, v, _, fix in findings[:8])
    more = f" and {len(findings) - 8} more" if len(findings) > 8 else ""
    return f"Known security holes in {len(findings)} package(s): {items}{more}. Run scripts/check_known_holes.py."


def main():
    try:
        packages = installed()
        findings = check(packages)
    except Exception as e:
        print(f"Could not check: {type(e).__name__}: {e}")
        return 2
    print(f"Checked {len(packages)} packages.")
    for ecosystem, name, version, ids, fix in findings:
        print(f"{ecosystem:5} {name} {version}: {', '.join(ids)}; " + (f"update to {fix}" if fix else "no fixed version published"))
    if not findings:
        print("No known holes.")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
