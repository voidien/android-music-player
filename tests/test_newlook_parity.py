"""The new look against today's page (the owner's i1 on the gaps page, 2026-12-16): what today's Encore TV page asks of
the server (its routes) and of the TV app (its bridge, Bridge.kt), and whether the new look asks it too. It fails when
the new look lacks one that isn't marked in tests/newlook_parity.json: left out on purpose (and why), or a gap it
found that's still to build; and when one marked there is in the new look after all (so the list stays true).

Today's page: web-tv/app.js and the web-shared scripts web-tv/index.html loads. The new look: Encore's changes to
AIOStreams' web app as the release carries them (web-tv/next-source/encore-web.diff, its added lines, and today's
shared scripts it loads, as web-shared/pinlock.js). A server path
in a script counts as the route it reaches (each `${…}` tried with a few sample values); one that reaches none (built
from pieces) isn't counted on either side. Run it alone for the list: python tests/test_newlook_parity.py
"""
import itertools
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIST = os.path.join(ROOT, "tests", "newlook_parity.json")
HOLE = "\x00"
SAMPLES = ["abc", "123", "movie", "series", "tt0000001", "abcdefgh1234", "a:movie:tt0000001", "vid00000001",
           "UCaaaaaaaaaaaaaaaaaaaaaa", "movie/tt0000001", "series/tt0000001:1:2", ""]


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


def today_text():
    names = re.findall(r'src="/(shared/[^"?]+\.js|app\.js)', read("web-tv/index.html"))
    return "\n".join(read("web-shared/" + n[7:] if n.startswith("shared/") else "web-tv/" + n) for n in names)


def newlook_text():
    """Its added lines, and today's shared scripts it loads from the server (the PIN lock's)."""
    text = "\n".join(line[1:] for line in read("web-tv/next-source/encore-web.diff").splitlines()
                      if line.startswith("+") and not line.startswith("+++"))
    loads = sorted(set(re.findall(r"""['"`]/shared/([a-z-]+\.js)""", text)))
    return "\n".join([text] + [read("web-shared/" + n) for n in loads])


def literals(text):
    """Each string holding a server path, `${…}` as a hole; a path ending in "/" (a piece to add to) gets one."""
    out = set()
    for m in re.finditer(r"""(["'`])/api/""", text):
        q, i, buf = m.group(1), m.start() + 1, []
        while i < len(text):
            c = text[i]
            if c == "\\":
                buf.append(text[i:i + 2])
                i += 2
                continue
            if c == q or (c == "\n" and q != "`"):
                break
            if q == "`" and text.startswith("${", i):
                depth, i = 1, i + 2
                while i < len(text) and depth:
                    depth += {"{": 1, "}": -1}.get(text[i], 0)
                    i += 1
                buf.append(HOLE)
                continue
            buf.append(c)
            i += 1
        path = "".join(buf).split("?")[0].split("#")[0]
        if path.endswith("/"):
            path += HOLE
        out.add(path)
    return out


def routes():
    """Every server route: (its pattern's text, compiled)."""
    found = {}
    for name in sorted(os.listdir(os.path.join(ROOT, "server"))):
        if name.endswith(".py"):
            for m in re.finditer(r"""\(\s*"(?:GET|POST|DELETE|PUT)",\s*r"(\^/api/[^"]+)\"""", read("server/" + name)):
                found.setdefault(m.group(1), re.compile(m.group(1)))
    return found


def reached(paths, table):
    out = set()
    for p in paths:
        holes = p.count(HOLE)
        if holes > 3:
            continue
        tries = [p] if not holes else ["".join(x for pair in itertools.zip_longest(p.split(HOLE), combo, fillvalue="") for x in pair)
                                       for combo in itertools.product(SAMPLES, repeat=holes)]
        for key, rx in table.items():
            if any(rx.match(t) for t in tries):
                out.add(key)
    return out


def bridge_methods():
    return set(re.findall(r"@JavascriptInterface\s*(?:@\w+\s*)*fun\s+(\w+)", read("android-tv/app/src/main/java/app/encore/tv/Bridge.kt")))


def asks(text, methods):
    return {m for m in methods if re.search(r"[.?]" + m + r"\b", text)}


def compare():
    table = routes()
    today, new = today_text(), newlook_text()
    methods = bridge_methods()
    marked = json.loads(read("tests/newlook_parity.json"))
    out = {}
    for kind, a, b in (("routes", reached(literals(today), table), reached(literals(new), table)),
                       ("app", asks(today, methods), asks(new, methods))):
        left, build = set(marked["left_out"].get(kind, {})), set(marked["to_build"].get(kind, {}))
        out[kind] = {"missing": sorted(a - b - left - build), "marked_but_there": sorted((left | build) & b),
                     "marked_unknown": sorted((left | build) - a - b), "to_build": sorted(build - b),
                     "today": len(a), "both": len(a & b)}
    return out


def test_new_look_asks_what_todays_page_asks():
    r = compare()
    problems = []
    for kind, v in r.items():
        if v["missing"]:
            problems.append(f"{kind}: today's page asks these and the new look doesn't (build them, or mark them left out on "
                            f"purpose in tests/newlook_parity.json with why): {v['missing']}")
        if v["marked_but_there"]:
            problems.append(f"{kind}: marked, but the new look has them now (take them off the list): {v['marked_but_there']}")
        if v["marked_unknown"]:
            problems.append(f"{kind}: marked, but today's page doesn't ask them any more (take them off): {v['marked_unknown']}")
    assert not problems, "\n".join(problems)


if __name__ == "__main__":
    print(json.dumps(compare(), indent=1))
