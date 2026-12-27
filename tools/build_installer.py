#!/usr/bin/env python3
"""Packs the project into one self-contained installer script (like Gizz Tapes').

    python3 tools/build_installer.py            -> dist/install_encore.py
"""
import base64
import os
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INCLUDE = ["LICENSE", "NOTICE", "Dockerfile", "docker-compose.yml", "docker-compose.tv-kernel.yml",
           "docker-compose.ganymede.yml", "entrypoint.sh", ".env.example", ".dockerignore", ".gitignore",
           "README.md", "tailscale/serve.json", "tailscale/serve-private.json",
           "tailscale/serve-tv.json", "tailscale/serve-tv-private.json", "server", "web", "web-shared", "web-tv", "tests"]
SKIP_DIRS = {"__pycache__"}
# Encore TV's new look, built (tools/build_next.sh): about 11 MB that would be in every release's installer. The
# installer copies these from the checkout beside it instead (tools/update.sh runs it from there).
BESIDE = ["web-tv/next", "web-tv/next-source"]

TEMPLATE = '''#!/usr/bin/env python3
"""Encore installer.

Usage:  python3 install_encore.py [target_folder] [--force]
Writes the project into target_folder (default: ./encore), then:
    cd encore && docker compose up -d --build
"""
import base64, os, sys, zlib

FILES = {
%s}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    target = os.path.abspath(args[0] if args else "encore")
    existing = [p for p in FILES if os.path.exists(os.path.join(target, p))]
    if existing and "--force" not in sys.argv:
        print(f"{target} already has {len(existing)} of these files. Re-run with --force to update them.")
        print("(Your profiles, settings and downloaded songs in data/ are never touched.)")
        sys.exit(1)
    for rel, blob in FILES.items():
        path = os.path.join(target, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(zlib.decompress(base64.b64decode(blob)))
        print("  wrote", rel)
    beside(target)
    os.makedirs(os.path.join(target, "data"), exist_ok=True)
    os.makedirs(os.path.join(target, "tailscale", "state"), exist_ok=True)
    os.makedirs(os.path.join(target, "tailscale", "state-tv"), exist_ok=True)
    os.chmod(os.path.join(target, "entrypoint.sh"), 0o755)
    env = os.path.join(target, ".env")
    if not os.path.exists(env):  # never overwrite your settings / keys
        with open(os.path.join(target, ".env.example")) as src, open(env, "w") as dst:
            dst.write(src.read())
        os.chmod(env, 0o600)
        print("  created .env  <- put your Tailscale auth key in here")
    else:
        print("  kept your existing .env")
    print(f"\\nDone. Next:\\n  cd {target}\\n  nano .env            (add TS_AUTHKEY)\\n"
          f"  docker compose up -d --build --force-recreate encore\\n"
          f"Then open https://encore.<your-tailnet>.ts.net and create the admin profile (see README.md).\\n"
          f"Encore TV (videos) is at https://encore-tv.<your-tailnet>.ts.net")


def beside(target):
    """Encore TV's new look (BESIDE in tools/build_installer.py): copied whole from the checkout this installer is in,
    its old files gone, as its names change with each build."""
    import shutil
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for rel in ("web-tv/next", "web-tv/next-source"):   # (BESIDE)
        src, dst = os.path.join(here, rel), os.path.join(target, rel)
        if not os.path.isdir(src) or os.path.abspath(src) == os.path.abspath(dst):
            continue
        tmp = dst + ".new"
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(src, tmp)
        shutil.rmtree(dst, ignore_errors=True)
        os.rename(tmp, dst)
        print("  copied", rel)


if __name__ == "__main__":
    main()
'''


def files():
    for item in INCLUDE:
        full = os.path.join(ROOT, item)
        if os.path.isfile(full):
            yield item
            continue
        for d, dirs, names in os.walk(full):
            dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS
                             and os.path.relpath(os.path.join(d, x), ROOT) not in BESIDE)
            for n in sorted(names):
                if n.endswith((".pyc", ".tmp")):
                    continue
                yield os.path.relpath(os.path.join(d, n), ROOT)


def check_versions():
    """The phone only notices an update when sw.js changes, and the app compares its own version
    with the server's, so all three must be bumped together."""
    import re
    read = lambda p: open(os.path.join(ROOT, p)).read()  # noqa: E731
    found = {
        "server/app.py": re.search(r'^APP_VERSION = "([^"]+)"', read("server/app.py"), re.M).group(1),
        "web/app.js": re.search(r'const APP_VERSION = "([^"]+)"', read("web/app.js")).group(1),
        "web/sw.js": re.search(r'const VERSION = "([^"]+)"', read("web/sw.js")).group(1),
        "web-tv/app.js": re.search(r'const APP_VERSION = "([^"]+)"', read("web-tv/app.js")).group(1),
        "web-tv/sw.js": re.search(r'const VERSION = "([^"]+)"', read("web-tv/sw.js")).group(1),
    }
    if len(set(found.values())) != 1:
        raise SystemExit(f"version mismatch, bump them together: {found}")
    import json
    changes = json.load(open(os.path.join(ROOT, "server", "changes.json")))   # (the server's What's new)
    if not changes or changes[0]["version"] != found["server/app.py"]:
        raise SystemExit(f"server/changes.json doesn't start with {found['server/app.py']}: run tools/server_changes.py --next <the commit message's file>")
    return found["server/app.py"]


def main():
    print(f"Encore {check_versions()}")
    lines = []
    for rel in files():
        with open(os.path.join(ROOT, rel), "rb") as f:
            blob = base64.b64encode(zlib.compress(f.read(), 9)).decode()
        lines.append(f"    {rel.replace(os.sep, '/')!r}: {blob!r},\n")
    out = os.path.join(ROOT, "dist", "install_encore.py")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as f:
        f.write(TEMPLATE % "".join(lines))
    print(f"wrote {os.path.relpath(out, ROOT)} ({len(lines)} files, {os.path.getsize(out) // 1024} KB)")


if __name__ == "__main__":
    main()
