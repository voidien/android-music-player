#!/usr/bin/env python3
"""Write an app build's version.json with what changed, for the app's "Update?" dialog.

    python3 tools/apk_changes.py --branch android-tv-apk --paths android-tv web-tv \\
        --code 42 --commit abc1234 > version.json

What changed = the commits since the build that was published last (its version.json on the
--branch), touching --paths, by their first line. Earlier builds' lists are kept (up to 30
builds), so an app that skipped some builds shows everything since the one it has.
Runs in GitHub Actions (needs the full history: actions/checkout with fetch-depth: 0).
"""
import argparse
import json
import re
import subprocess
import sys

KEEP_BUILDS = 30
MAX_ITEMS = 40


def git(*args):
    r = subprocess.run(["git", *args], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def previous(branch):
    git("fetch", "-q", "origin", branch)
    text = git("show", f"origin/{branch}:version.json")
    try:
        return json.loads(text) if text else {}
    except ValueError:
        return {}


def tidy(subject):
    """'Encore TV 0.2.15: don't keep ...' -> "Don't keep ..." (the version is the server's, not the app's)."""
    s = re.sub(r"^Encore( TV)?( app)?( \d+(\.\d+)+)?:\s*", "", subject.strip())
    return (s[:1].upper() + s[1:])[:200] if s else ""


def changes(since, paths):
    rng = f"{since}..HEAD" if since and git("cat-file", "-e", f"{since}^{{commit}}") is not None else None
    args = ["log", "--no-merges", "--format=%s"] + ([rng] if rng else ["-n", "10"]) + ["--", *paths]
    out, seen = [], set()
    for line in (git(*args) or "").splitlines():
        t = tidy(line)
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out[:MAX_ITEMS]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--branch", required=True)
    ap.add_argument("--paths", nargs="+", required=True)
    ap.add_argument("--code", type=int, required=True)
    ap.add_argument("--commit", required=True)
    a = ap.parse_args()
    prev = previous(a.branch)
    items = changes(prev.get("commit"), a.paths)
    older = [b for b in prev.get("changes") or [] if isinstance(b, dict) and isinstance(b.get("code"), int) and b["code"] < a.code]
    build = {"code": a.code, "name": f"1.0.{a.code}", "changes": items or ["Small fixes"]}
    json.dump({"versionCode": a.code, "versionName": f"1.0.{a.code}", "commit": a.commit,
               "changes": [build] + older[:KEEP_BUILDS - 1]}, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
