#!/usr/bin/env python3
"""Generate article pages, pages/issues.html, pages/editorial-board.html and sitemap.xml
from data/articles.json and data/board.json.

Usage (from the repo root):  python tools/build.py
The PDF of each article must be placed by hand in articles/<id>/<pdf file name>.
"""
import html, json, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = json.loads((ROOT / "data" / "articles.json").read_text(encoding="utf-8"))
J, ARTICLES = DATA["journal"], DATA["articles"]
SITE = J["site"].rstrip("/")
esc = lambda s: html.escape(str(s), quote=True)


def issn_text():
    return J["issn"] if J.get("issn") else "XXXX-XXXX"


def display_name(name):            # "Surname, Given" -> "Given Surname"
    if "," in name:
        sur, given = [p.strip() for p in name.split(",", 1)]
        return f"{given} {sur}"
    return name


def cite_name(name):               # "Surname, Given Names" -> "Surname, G. N."
    if "," not in name:
        return name
    sur, given = [p.strip() for p in name.split(",", 1)]
    initials = " ".join(p[0].upper() + "." for p in given.replace("-", " ").split() if p)
    return f"{sur}, {initials}"


def cite_line(a):
    names = [cite_name(x["name"]) for x in a["authors"]]
    who = names[0] if len(names) == 1 else ", ".join(names[:-1]) + ", & " + names[-1]
    year = a["published"][:4]
    s = f'{who} ({year}). {a["title"]}. <em>{esc(J["title"])}</em>, {a["volume"]}({a["issue"]}), {esc(a["article_number"])}.'
    if a.get("doi"):
        s += f' https://doi.org/{esc(a["doi"])}'
    return s


def nice_date(d):
    import datetime
    return datetime.date.fromisoformat(d).strftime("%d %B %Y").lstrip("0")


# ---------- shared page pieces (root-absolute links, work from any depth) ----------
NAV = """  <nav class="nav">
    <a href="/index.html">Home</a>
    <a href="/pages/aims-scope.html">Aims &amp; Scope</a>
    <a href="/pages/editorial-board.html">Editorial Board</a>
    <a href="/pages/issues.html">Issues</a>
    <a href="/pages/authors.html">For Authors</a>
    <a href="/pages/peer-review.html">Peer Review</a>
    <a href="/pages/reviewers.html">Become a Reviewer</a>
    <a href="/pages/ethics.html">Publication Ethics</a>
    <a href="/pages/contact.html">Contact</a>
  </nav>"""

FOOTER = f"""  <footer class="footer">
    <p>© 2026 {esc(J["full_title"])}</p>
    <p>ISSN: {issn_text()} (Online) | Publisher: {esc(J["publisher"])}</p>
    <p>
      <a href="/pages/ethics.html">Publication Ethics</a> |
      <a href="/pages/peer-review.html">Peer Review</a> |
      <a href="/pages/copyright.html">Copyright &amp; Open Access</a> |
      <a href="/pages/privacy.html">Privacy Policy</a>
    </p>
  </footer>"""


def article_page(a):
    base = f'{SITE}/articles/{a["id"]}/'
    m = []
    add = lambda n, v: m.append(f'  <meta name="{n}" content="{esc(v)}">')
    add("citation_title", a["title"])
    for au in a["authors"]:
        add("citation_author", au["name"])
        if au.get("affiliation"):
            add("citation_author_institution", au["affiliation"])
        if au.get("orcid"):
            add("citation_author_orcid", au["orcid"])
    add("citation_publication_date", a["published"].replace("-", "/"))
    add("citation_journal_title", J["title"])
    if J.get("issn"):
        add("citation_issn", J["issn"])
    add("citation_volume", a["volume"])
    add("citation_issue", a["issue"])
    add("citation_firstpage", a["article_number"])
    if a.get("doi"):
        add("citation_doi", a["doi"])
    add("citation_language", "en")
    if a.get("keywords"):
        add("citation_keywords", "; ".join(a["keywords"]))
    add("citation_abstract_html_url", base)
    add("citation_pdf_url", base + a["pdf"])
    robots = '  <meta name="robots" content="noindex">\n' if a.get("noindex") else ""

    affs = []
    for au in a["authors"]:
        if au.get("affiliation") and au["affiliation"] not in affs:
            affs.append(au["affiliation"])
    sup = lambda au: f'<sup>{affs.index(au["affiliation"]) + 1}</sup>' if au.get("affiliation") else ""
    authors_html = ", ".join(f'{esc(display_name(au["name"]))}{sup(au)}' for au in a["authors"])
    affs_html = "<br>".join(f"<sup>{i+1}</sup> {esc(x)}" for i, x in enumerate(affs))
    dates = " &nbsp;|&nbsp; ".join(
        f"{lab}: {nice_date(a[k])}" for lab, k in (("Received", "received"), ("Accepted", "accepted"), ("Published", "published")) if a.get(k))
    banner = ('\n      <p class="sample-banner"><strong>Sample article.</strong> This page is a test of the journal layout '
              'and contains no real research.</p>') if a.get("sample") else ""
    doi_html = f'<div class="article-meta">DOI: <a href="https://doi.org/{esc(a["doi"])}">https://doi.org/{esc(a["doi"])}</a></div>' if a.get("doi") else ""

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{esc(a["title"])} – {esc(J["title"])}</title>
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <meta name="description" content="{esc(a["abstract"][:200])}">
  <link rel="stylesheet" href="/assets/css/style.css">
{robots}{chr(10).join(m)}
</head>
<body>
  <header class="header"><div class="container"><div class="journal-title">{esc(J["title"])}</div><div class="journal-sub">An International Journal of Intelligent Systems Research</div></div></header>
{NAV}

  <main class="container">
    <article class="card">{banner}
      <div class="article-meta">{esc(a["article_type"])} &nbsp;•&nbsp; Volume {a["volume"]}, Issue {a["issue"]} (2026) &nbsp;•&nbsp; Article {esc(a["article_number"])}</div>
      <h1>{esc(a["title"])}</h1>
      <p class="authors">{authors_html}</p>
      <p class="small affiliations">{affs_html}</p>
      <p class="small">{dates}</p>
      {doi_html}
      <h2 class="h2">Abstract</h2>
      <p class="abstract">{esc(a["abstract"])}</p>
      <p><strong>Keywords:</strong> {esc(", ".join(a.get("keywords", [])))}</p>
      <p><a class="button" href="{esc(a["pdf"])}">Download PDF</a></p>
      <h2 class="h2">How to cite</h2>
      <p class="cite-box">{cite_line(a)}</p>
      <h2 class="h2">License</h2>
      <p class="small">Open access. Authors retain copyright; see <a href="/pages/copyright.html">Copyright &amp; Open Access</a>.</p>
    </article>
  </main>

{FOOTER}
</body>
</html>
"""


def issues_page():
    groups = {}
    for a in ARTICLES:
        groups.setdefault((a["volume"], a["issue"]), []).append(a)
    if not groups:
        body = """  <p>
    MaVis is currently accepting submissions for its inaugural issue.
    Published issues will appear on this page once available.
  </p>"""
    else:
        parts = []
        for (v, i) in sorted(groups, reverse=True):
            items = []
            for a in sorted(groups[(v, i)], key=lambda x: x["published"], reverse=True):
                names = ", ".join(display_name(x["name"]) for x in a["authors"])
                tag = ' <span class="small">[Sample – not a real article]</span>' if a.get("sample") else ""
                items.append(f"""    <li>
      <a href="/articles/{a["id"]}/"><strong>{esc(a["title"])}</strong></a>{tag}<br>
      <span class="small">{esc(names)}</span><br>
      <span class="small">{esc(J["title"])} {v}({i}), {esc(a["article_number"])} · Published {nice_date(a["published"])} ·
      <a href="/articles/{a["id"]}/{esc(a["pdf"])}">PDF</a></span>
    </li>""")
            parts.append(f'  <h3>Volume {v}, Issue {i} ({groups[(v, i)][0]["published"][:4]})</h3>\n  <ul class="issue-list">\n' + "\n".join(items) + "\n  </ul>")
        body = "\n".join(parts)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Issues – MaVis</title>
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <link rel="stylesheet" href="../assets/css/style.css">
</head>
<body>
  <header class="header"><div class="container"><h1 class="journal-title">MaVis</h1><div class="journal-sub">An International Journal of Intelligent Systems Research</div></div></header>
{NAV.replace('href="/pages/', 'href="./').replace('href="/index.html"', 'href="../index.html"')}

  <main class="container">
    <section class="card">
  <h2 class="h2">Issues</h2>

{body}

  <p class="small">
    The journal follows a continuous publication model for accepted articles.
  </p>
</section>

  </main>

{FOOTER.replace('href="/pages/', 'href="./')}
</body>
</html>
"""


BOARD_FILE = ROOT / "data" / "board.json"
# (role stored in board.json, heading when one person, heading when several)
ROLES = [("Editor-in-Chief", "Editor-in-Chief", "Editors-in-Chief"),
         ("Managing Editor", "Managing Editor", "Managing Editors"),
         ("Associate Editor", "Associate Editor", "Associate Editors"),
         ("Editorial Board Member", "Editorial Board Member", "Editorial Board Members"),
         ("Advisory Board Member", "Advisory Board Member", "Advisory Board")]


def board_page():
    B = json.loads(BOARD_FILE.read_text(encoding="utf-8"))
    members = [m for m in B.get("members", []) if m.get("visible", True)]
    blocks = []
    for role, one, many in ROLES:
        group = [m for m in members if m["role"] == role]
        if not group:
            continue
        head = one if len(group) == 1 else many
        items = []
        for m in group:
            name = esc(m["name"])
            if m.get("profile_url"):
                name = f'<a href="{esc(m["profile_url"])}" rel="noopener" target="_blank">{name}</a>'
            lines = [f"<strong>{name}</strong>"]
            if m.get("affiliation"):
                lines.append(esc(m["affiliation"]))
            if m.get("details"):
                lines.append(f'<span class="small">{esc(m["details"])}</span>')
            items.append("    <p>\n      " + "<br>\n      ".join(lines) + "\n    </p>")
        blocks.append(f'    <h3 style="margin-top:1.2rem;"><u>{esc(head)}</u></h3>\n' + "\n".join(items))
    nav = NAV.replace('href="/pages/', 'href="./').replace('href="/index.html"', 'href="../index.html"')
    footer = FOOTER.replace('href="/pages/', 'href="./')
    joined = "\n".join(blocks)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Editorial Board – MaVis</title>
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <link rel="stylesheet" href="../assets/css/style.css">
</head>
<body>
  <header class="header"><div class="container"><h1 class="journal-title">MaVis</h1><div class="journal-sub">An International Journal of Intelligent Systems Research</div></div></header>
{nav}

  <main class="container">
  <section class="card">
    <h2 class="h2">Editorial Board</h2>

    <p class="lead">
      {esc(B.get("intro", ""))}
    </p><br>

{joined}

    <h3 style="margin-top:1.5rem;">Editorial Development</h3>
    <p class="small">
      {esc(B.get("development_note", ""))}
    </p>
    <p style="margin-top:1rem;"><a class="button" href="./reviewers.html">Become a Reviewer</a></p>
  </section>
</main>

{footer}
</body>
</html>
"""


def sitemap():
    urls = [SITE + "/"]
    urls += [f"{SITE}/pages/{p.name}" for p in sorted((ROOT / "pages").glob("*.html"))]
    urls += [f'{SITE}/articles/{a["id"]}/' for a in ARTICLES if not a.get("noindex")]
    body = "\n".join(f"  <url><loc>{u}</loc></url>" for u in urls)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{body}\n</urlset>\n'


def main():
    for a in ARTICLES:
        d = ROOT / "articles" / a["id"]
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(article_page(a), encoding="utf-8")
        if not (d / a["pdf"]).exists():
            print(f'WARNING: PDF missing: articles/{a["id"]}/{a["pdf"]}', file=sys.stderr)
        print("wrote", f'articles/{a["id"]}/index.html')
    (ROOT / "pages" / "issues.html").write_text(issues_page(), encoding="utf-8")
    print("wrote pages/issues.html")
    if BOARD_FILE.exists():
        (ROOT / "pages" / "editorial-board.html").write_text(board_page(), encoding="utf-8")
        print("wrote pages/editorial-board.html")
    (ROOT / "sitemap.xml").write_text(sitemap(), encoding="utf-8")
    print("wrote sitemap.xml")


if __name__ == "__main__":
    main()