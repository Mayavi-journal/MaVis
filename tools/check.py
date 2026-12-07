#!/usr/bin/env python3
"""Pre-publish checks.  Usage (repo root):  python tools/check.py

1. Every internal link/asset resolves to a file.
2. Every article is reachable from index.html by plain HTML links (max 10 clicks).
3. Each article page has the Google Scholar meta tags, a visible abstract,
   and its PDF in the SAME folder (searchable text, under 5 MB, has a References section).
"""
import pathlib, re, shutil, subprocess, sys
from collections import deque
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

ROOT = pathlib.Path(__file__).resolve().parent.parent
problems = []


class Page(HTMLParser):
    def __init__(s):
        super().__init__(); s.links = []; s.meta = []; s.text = []; s._skip = 0
    def handle_starttag(s, t, a):
        a = dict(a)
        if t in ("a", "link") and a.get("href"): s.links.append(a["href"])
        if t in ("script", "img") and a.get("src"): s.links.append(a["src"])
        if t == "meta" and a.get("name"): s.meta.append((a["name"], a.get("content", "")))
        if t in ("script", "style"): s._skip += 1
    def handle_endtag(s, t):
        if t in ("script", "style"): s._skip -= 1
    def handle_data(s, d):
        if not s._skip: s.text.append(d)


def to_file(url_path):
    p = url_path.lstrip("/")
    f = ROOT / p
    if url_path.endswith("/") or f.is_dir():
        f = f / "index.html"
    return f


def parse(f):
    p = Page(); p.feed(f.read_text(encoding="utf-8")); return p


# 1 + 2: crawl from the homepage
seen, depth = {"/index.html": 0}, deque(["/index.html"])
while depth:
    cur = depth.popleft()
    f = to_file(cur)
    if not f.exists():
        continue
    for href in parse(f).links:
        u = urlparse(urljoin(cur, href))
        if u.scheme in ("http", "https", "mailto") or href.startswith(("mailto:", "#")):
            continue
        path = u.path or "/"
        tgt = to_file(path)
        if not tgt.exists():
            problems.append(f"BROKEN LINK  {cur} -> {href}")
            continue
        if path.endswith(".html") or path.endswith("/"):
            key = path if path.endswith(".html") else path + "index.html"
            if key not in seen:
                seen[key] = seen[cur] + 1; depth.append(key)

# 3: article pages
REQ = ["citation_title", "citation_author", "citation_publication_date", "citation_journal_title",
       "citation_volume", "citation_issue", "citation_firstpage", "citation_pdf_url"]
for idx in sorted((ROOT / "articles").glob("*/index.html")):
    rel = "/" + idx.relative_to(ROOT).as_posix()
    pg = parse(idx); tags = {}
    for k, v in pg.meta: tags.setdefault(k, []).append(v)
    print(f"\n{rel}")
    for k in REQ:
        ok = k in tags and tags[k][0].strip()
        print(f"  {'OK     ' if ok else 'MISSING'} {k}: {tags.get(k, [''])[0][:70]}")
        if not ok: problems.append(f"{rel}: missing {k}")
    if "citation_doi" in tags and "X" in tags["citation_doi"][0]:
        problems.append(f"{rel}: citation_doi is a placeholder, remove it until a real DOI exists")
    if "citation_issn" not in tags:
        print("  NOTE    no citation_issn yet (add the real ISSN in data/articles.json when issued)")
    clicks = seen.get(rel)
    print(f"  reachable from homepage: {'yes, ' + str(clicks) + ' click(s)' if clicks is not None else 'NO'}")
    if clicks is None or clicks > 10: problems.append(f"{rel}: not reachable within 10 clicks via plain links")
    text = " ".join(pg.text)
    abstract_ok = "Abstract" in text and len(text.split("Abstract", 1)[1].split()) > 40
    print(f"  visible abstract: {'yes' if abstract_ok else 'NO'}")
    if not abstract_ok: problems.append(f"{rel}: abstract not visible as page text")
    pdf_url = tags.get("citation_pdf_url", [""])[0]
    pdf = idx.parent / pdf_url.rsplit("/", 1)[-1]
    same_dir = urlparse(pdf_url).path.rsplit("/", 1)[0] == urlparse(tags.get("citation_abstract_html_url", [""])[0]).path.rstrip("/")
    print(f"  PDF in same folder as page: {'yes' if pdf.exists() and same_dir else 'NO'}")
    if not (pdf.exists() and same_dir): problems.append(f"{rel}: PDF missing or not in the same folder as the page")
    if pdf.exists():
        print(f"  PDF size: {pdf.stat().st_size/1024:.0f} KB {'(ok, <5 MB)' if pdf.stat().st_size < 5*2**20 else '(TOO BIG, limit 5 MB)'}")
        if pdf.stat().st_size >= 5*2**20: problems.append(f"{rel}: PDF over 5 MB")
        if shutil.which("pdftotext"):
            t = subprocess.run(["pdftotext", str(pdf), "-"], capture_output=True, text=True).stdout
            title = tags.get("citation_title", [""])[0]
            norm = lambda x: re.sub(r"\W+", " ", x).lower().strip()
            for label, cond in (("searchable text", len(t.strip()) > 200),
                                ("title on page 1 matches meta", norm(title) in norm(t[:600])),
                                ("References section", re.search(r"^\s*(References|Bibliography)\s*$", t, re.M) is not None)):
                print(f"  PDF {label}: {'yes' if cond else 'NO'}")
                if not cond: problems.append(f"{rel}: PDF {label} failed")
        else:
            print("  NOTE    pdftotext not installed, skipped PDF text checks (sudo apt-get install -y poppler-utils)")

print("\n" + ("ALL CHECKS PASSED" if not problems else "PROBLEMS:\n  " + "\n  ".join(problems)))
sys.exit(1 if problems else 0)