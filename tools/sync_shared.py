#!/usr/bin/env python3
"""Code that Encore and Gizz Tapes really share lives here (Encore is the source); Gizz Tapes gets a synced copy.

  python3 tools/sync_shared.py --to ../gizz-tapes-home   copy the shared files into Gizz Tapes and write its shared/SYNCED.json
  python3 tools/sync_shared.py --check                   (Encore CI) the Kotlin copies in android/ and android-tv/ match

Gizz Tapes' CI runs its copy of this check (tools/check_synced.py): the files must still hash to what was synced, so a
change made there instead of here is caught. Edit the file in Encore, run --to, commit in both repos."""
import hashlib, json, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KT = {"android": "app/encore/android", "android-tv": "app/encore/tv"}
GIZZ_KT = "app/gizztapes/android"
# source (in Encore) -> path in Gizz Tapes; Kotlin files get their package line swapped
WEB = {"web-shared/passkey.js": "web/passkey.js", "web-shared/cast.js": "web/cast.js", "web-shared/textlock.js": "web/textlock.js"}
KOTLIN = ["Passkeys.kt"]


def kt(app, name):
    return ROOT / app / "app/src/main/java" / KT[app] / name


def as_package(text, pkg):
    return re.sub(r"^package .*$", f"package {pkg}", text, count=1, flags=re.M)


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def check():
    bad = 0
    for name in KOTLIN:
        a, b = (as_package(kt(app, name).read_text(), "X") for app in KT)
        if a != b:
            print(f"✗ {name}: android/ and android-tv/ differ; they must be the same code (only the package line may differ)")
            bad = 1
    print("✓ shared Kotlin matches" if not bad else "")
    return bad


def sync(dest):
    dest = Path(dest).resolve()
    files = {}
    for src, to in WEB.items():
        data = (ROOT / src).read_bytes()
        (dest / to).write_bytes(data); files[to] = sha(data)
    for name in KOTLIN:
        to = f"android/app/src/main/java/{GIZZ_KT}/{name}"
        text = as_package(kt("android", name).read_text(), "app.gizztapes.android")
        (dest / to).write_text(text); files[to] = sha(text)
    commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    (dest / "shared").mkdir(exist_ok=True)
    (dest / "shared/SYNCED.json").write_text(json.dumps({"from": "voidien/android-music-player", "commit": commit, "files": files}, indent=2) + "\n")
    checker = (ROOT / "tools/check_synced.py").read_text()
    (dest / "tools").mkdir(exist_ok=True)
    (dest / "tools/check_synced.py").write_text(checker)
    print(f"synced {len(files)} files into {dest} (Encore {commit[:7]})")


if __name__ == "__main__":
    if "--check" in sys.argv:
        sys.exit(check())
    if "--to" in sys.argv:
        sync(sys.argv[sys.argv.index("--to") + 1]); sys.exit(0)
    sys.exit(__doc__)
