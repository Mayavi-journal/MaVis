#!/usr/bin/env python3
"""One-time helper: adds the "Become a Reviewer" link to the menu of every existing page.

Run from the repo root:  python3 tools/add_reviewer_link.py
Safe to run twice (it skips pages that already have the link).
"""
import pathlib, re

ROOT = pathlib.Path(__file__).resolve().parent.parent
pat = re.compile(r'(?P<indent>[ \t]*)<a href="(?P<href>[^"]*)peer-review\.html">Peer Review</a>')
changed = 0
for f in [ROOT / "index.html"] + sorted((ROOT / "pages").glob("*.html")):
    if f.name == "reviewers.html":
        continue
    text = f.read_text(encoding="utf-8")
    nav = re.search(r"<nav\b.*?</nav>", text, re.S)
    if not nav or "reviewers.html" in nav.group(0):
        continue
    block = nav.group(0)
    new = pat.sub(lambda m: m.group(0) + "\n" + m.group("indent") +
                  f'<a href="{m.group("href")}reviewers.html">Become a Reviewer</a>', block, count=1)
    if new != block:
        f.write_text(text.replace(block, new, 1), encoding="utf-8")
        changed += 1
        print("updated", f.relative_to(ROOT))
print(f"done, {changed} page(s) updated")