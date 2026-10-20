#!/usr/bin/env python3
"""Write an app build's version.json with what changed, for the app's "Update?" dialog.

    python3 tools/apk_changes.py --branch android-tv-apk --paths android-tv \\
        --code 42 --commit abc1234 --runs runs.json > version.json   (exit 3: nothing to publish)

What changed = the commits between one published build and the next, touching --paths (the app's
own code: the apps load their pages from the server, so page changes don't need an app update),
by their first line. The last 30 builds' lists are kept, so an app that skipped some shows
everything since the one it has; builds with nothing of the app's own are left out.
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


def between(since, until, paths):
    """What changed from build `since` to build `until` (commits), in `paths`."""
    if not since or git("cat-file", "-e", f"{since}^{{commit}}") is None:
        return []
    out, seen = [], set()
    for line in (git("log", "--no-merges", "--format=%s", f"{since}..{until}", "--", *paths) or "").splitlines():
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
    ap.add_argument("--runs", help="JSON [{code, sha}] of this workflow's earlier runs (for builds kept without their commit)")
    a = ap.parse_args()
    prev = previous(a.branch)
    sha_of = {}
    if a.runs:
        try:
            with open(a.runs) as f:
                sha_of = {int(r["code"]): r["sha"] for r in json.load(f) if r.get("sha")}
        except (OSError, ValueError, KeyError, TypeError):
            sha_of = {}
    # every kept build's list is worked out again from git, with this app's paths: what it lists
    # stays right even when the paths change (lists made before then came from the wrong paths)
    kept = [b for b in prev.get("changes") or [] if isinstance(b, dict) and isinstance(b.get("code"), int) and b["code"] < a.code]
    builds = sorted([{"code": b["code"], "commit": b.get("commit") or sha_of.get(b["code"])} for b in kept] +
                    [{"code": a.code, "commit": a.commit}], key=lambda b: b["code"])
    older_codes = sorted(c for c in sha_of if c < (builds[0]["code"] if builds else a.code))
    base = sha_of[older_codes[-1]] if older_codes else None   # the build before the oldest one kept
    out = []
    for b in builds:
        if b["code"] == a.code and not base:
            base = prev.get("commit")   # at least: since the build published last
        if b["commit"]:
            items = between(base, b["commit"], a.paths) if base else []
            base = b["commit"]
        else:
            items = []
        if items:
            out.append({"code": b["code"], "name": f"1.0.{b['code']}", "commit": b["commit"], "changes": items})
    out.reverse()   # newest first
    json.dump({"versionCode": a.code, "versionName": f"1.0.{a.code}", "commit": a.commit,
               "changes": out[:KEEP_BUILDS]}, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    # nothing of the app's own since the last build (only the workflow, say) and no list to
    # correct: not worth a build. Exit 3 = don't publish. (A build that only corrects the lists is
    # published, but not offered: the apps and pages skip builds that list nothing new.)
    was = {b["code"]: b.get("changes") for b in kept}
    corrected = any(was.get(b["code"]) != b["changes"] for b in out if b["code"] != a.code) or \
        any(c not in {b["code"] for b in out} for c in was)
    if not (out and out[0]["code"] == a.code) and prev.get("versionCode") and not corrected:
        print("Nothing of the app's own changed since the last published build.", file=sys.stderr)
        sys.exit(3)


if __name__ == "__main__":
    main()
