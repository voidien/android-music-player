#!/usr/bin/env python3
"""The server's own "What's new" (server/changes.json): each Encore version's notes, newest first, from the commits
that changed APP_VERSION (their subject without the "Encore TV 0.2.x:" part, and their "- " lines). The pages show it
after the server updates, and under Account → App & updates (the owner's ask, 2026-11-04: until then only the apps
had one).

  python3 tools/server_changes.py                     rebuild it from git
  python3 tools/server_changes.py --next MESSAGE_FILE  and add the version server/app.py has now, from the commit
                                                       message about to be made (a release commit: run before it)
tools/build_installer.py refuses a server whose changes.json doesn't start with its own version."""
import json
import os
import re
import subprocess
import sys
import time

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(SRC, "server", "changes.json")
KEEP = 40
PREFIX = re.compile(r"^Encore(?: TV)?(?: and Encore)?(?: \(music\))? \d+\.\d+\.\d+(?:,? and (?:TV )?app \d+\.\d+\.\d+|, (?:TV )?app \d+\.\d+\.\d+)?(?: snapshot)?:\s*", re.I)
VERSION = re.compile(r'^APP_VERSION = "(\d+\.\d+\.\d+)"', re.M)


def git(*a):
    return subprocess.run(["git", "-C", SRC, *a], capture_output=True, text=True, check=True).stdout


def parse(message):
    """A commit message -> (title, notes)."""
    lines = message.strip().splitlines()
    title = PREFIX.sub("", lines[0].strip()) if lines else ""
    title = title[:1].upper() + title[1:]
    notes, last = [], None   # (a "- " line wrapped onto indented lines is one note, as 0.2.259's)
    for ln in lines[1:]:
        if ln.startswith("- ") and ln[2:].strip():
            notes.append(ln[2:].strip())
            last = len(notes) - 1
        elif last is not None and ln[:1] in (" ", "\t") and ln.strip() and not ln.strip().startswith("-"):
            notes[last] += " " + ln.strip()
        else:
            last = None
    return title[:300], [n[:600] for n in notes][:20]


def from_git():
    out, seen = [], set()
    log = git("log", "-G", r'^APP_VERSION = "', "--format=%H%x1f%ad%x1f%B%x1e", "--date=short", "--", "server/app.py")
    for rec in log.split("\x1e"):
        if "\x1f" not in rec:
            continue
        h, date, body = rec.strip().split("\x1f", 2)
        try:
            m = VERSION.search(git("show", f"{h}:server/app.py"))
        except subprocess.CalledProcessError:
            continue
        if not m or m.group(1) in seen:
            continue   # (amended or snapshot commits of the same version: the newest one's notes)
        seen.add(m.group(1))
        title, notes = parse(body)
        out.append({"version": m.group(1), "date": date, "title": title, "notes": notes})
    return out


def main(argv):
    entries = from_git()
    try:   # (a version whose commit had no "- " line keeps a note written in the file since, as 0.2.253's)
        with open(OUT) as f:
            had = {e["version"]: e["notes"] for e in json.load(f) if e.get("notes")}
    except (OSError, ValueError):
        had = {}
    for e in entries:
        if not e["notes"] and had.get(e["version"]):
            e["notes"] = had[e["version"]]
    if len(argv) >= 2 and argv[0] == "--next":
        with open(os.path.join(SRC, "server", "app.py")) as f:
            now = VERSION.search(f.read()).group(1)
        with open(argv[1]) as f:
            title, notes = parse(f.read())
        entries = [e for e in entries if e["version"] != now]
        entries.insert(0, {"version": now, "date": time.strftime("%Y-%m-%d"), "title": title, "notes": notes})
    entries.sort(key=lambda e: tuple(int(x) for x in e["version"].split(".")), reverse=True)
    with open(OUT, "w") as f:
        json.dump(entries[:KEEP], f, indent=1, ensure_ascii=False)
        f.write("\n")
    print(f"wrote {os.path.relpath(OUT, SRC)} ({len(entries[:KEEP])} versions, newest {entries[0]['version'] if entries else '-'})")


if __name__ == "__main__":
    main(sys.argv[1:])
