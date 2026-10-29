#!/usr/bin/env python3
"""Fails when a file synced from Encore (shared/SYNCED.json) was edited here instead of in Encore's repo.
Change it in voidien/android-music-player, run tools/sync_shared.py --to <this repo>, and commit both."""
import hashlib, json, sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
meta = json.loads((root / "shared/SYNCED.json").read_text())
bad = [p for p, h in meta["files"].items() if not (root / p).exists() or hashlib.sha256((root / p).read_bytes()).hexdigest() != h]
for p in bad:
    print(f"✗ {p} differs from what was synced from {meta['from']} @ {meta['commit'][:7]}: edit it there and sync again")
print("✓ %d shared files match Encore @ %s" % (len(meta["files"]), meta["commit"][:7]) if not bad else "")
sys.exit(1 if bad else 0)
