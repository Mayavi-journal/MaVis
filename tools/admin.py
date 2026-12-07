#!/usr/bin/env python3
"""MaVis admin panel: issue an accepted article by filling in a form.

Run from the repo root:   python3 tools/admin.py
Then open the forwarded port 8000 in Codespaces and go to  /admin
Needs:  pip install flask

It runs only on your own machine / Codespace (it is NOT part of the public website).
"""
import datetime, json, pathlib, re, shutil, subprocess, sys
from flask import Flask, abort, redirect, render_template_string, request, send_file

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "articles.json"
BACKUP = ROOT / "data" / ".articles.json.bak"
MAX_PDF = 5 * 1024 * 1024
TYPES = ["Original Research Article", "Review Article", "Short Communication",
         "Case Study", "Selected Conference Paper"]

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024


# ---------------------------------------------------------------- helpers
def load():
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))


def save(d):
    DATA_FILE.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def run(cmd):
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def build_and_check():
    c1, o1 = run([sys.executable, "tools/build.py"])
    c2, o2 = run([sys.executable, "tools/check.py"])
    return c1, c2, o1, o2


def suggest(d):
    arts = d["articles"]
    year = datetime.date.today().year
    n = len(arts) + 1
    while any(a["id"] == f"mavis-{year}-{n:03d}" or a["article_number"] == f"e{n:03d}" for a in arts):
        n += 1
    last = arts[-1] if arts else None
    return {"id": f"mavis-{year}-{n:03d}", "article_number": f"e{n:03d}",
            "volume": last["volume"] if last else 1, "issue": last["issue"] if last else 1,
            "published": datetime.date.today().isoformat()}


def valid_date(s):
    try:
        return datetime.date.fromisoformat(s)
    except Exception:
        return None


# ---------------------------------------------------------------- templates
BASE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>MaVis admin</title>
<style>
 body{font-family:system-ui,Segoe UI,Arial,sans-serif;background:#f3f4f6;color:#111827;margin:0}
 .top{background:#0f172a;color:#fff;padding:.8rem 1.2rem;display:flex;gap:1.2rem;align-items:center}
 .top a{color:#cbd5e1;text-decoration:none}.top strong{color:#fff;font-size:1.1rem}
 .wrap{max-width:860px;margin:1.2rem auto;padding:0 1rem}
 .card{background:#fff;border-radius:8px;padding:1.2rem 1.4rem;margin-bottom:1rem;box-shadow:0 1px 4px rgba(0,0,0,.08)}
 h1{font-size:1.4rem;margin:.2rem 0 1rem} h2{font-size:1.1rem;margin:0 0 .6rem}
 label{display:block;font-weight:600;margin:.8rem 0 .25rem;font-size:.95rem}
 input,select,textarea{width:100%;padding:.5rem .6rem;border:1px solid #d1d5db;border-radius:6px;font:inherit;box-sizing:border-box}
 textarea{min-height:150px}
 .row{display:grid;gap:.6rem;grid-template-columns:repeat(auto-fit,minmax(150px,1fr))}
 .author{border:1px solid #e5e7eb;border-radius:6px;padding:.6rem;margin-bottom:.6rem;background:#fafafa}
 .hint{font-size:.85rem;color:#6b7280;margin-top:.2rem}
 button,.btn{background:#0ea5a4;color:#fff;border:0;border-radius:6px;padding:.6rem 1.1rem;font:inherit;font-weight:600;cursor:pointer;text-decoration:none;display:inline-block}
 button.grey{background:#6b7280} button.red{background:#dc2626}
 .err{background:#fef2f2;color:#991b1b;border:1px solid #fecaca;border-radius:6px;padding:.7rem 1rem;margin-bottom:1rem}
 .ok{background:#ecfdf5;color:#065f46;border:1px solid #a7f3d0;border-radius:6px;padding:.7rem 1rem;margin-bottom:1rem}
 .warn{background:#fffbeb;color:#92400e;border:1px solid #fcd34d;border-radius:6px;padding:.7rem 1rem;margin-bottom:1rem}
 pre{background:#0f172a;color:#e2e8f0;padding:.8rem;border-radius:6px;overflow:auto;font-size:.82rem;white-space:pre-wrap}
 table{width:100%;border-collapse:collapse;font-size:.92rem} td,th{padding:.4rem .3rem;border-bottom:1px solid #eee;text-align:left}
 form.inline{display:inline}
</style></head><body>
<div class="top"><strong>MaVis admin</strong><a href="/admin">Dashboard</a><a href="/admin/new">Issue an article</a><a href="/" target="_blank">View site</a></div>
<div class="wrap">{{ body|safe }}</div></body></html>"""


def page(tpl, **ctx):
    return render_template_string(BASE, body=render_template_string(tpl, **ctx))


HOME = """
<h1>Dashboard</h1>
{% if msg %}<div class="ok">{{ msg }}</div>{% endif %}
{% if not issn %}<div class="warn">The journal ISSN is not set yet. Set it below when you receive it.</div>{% endif %}
{% if samples %}<div class="warn">A <b>sample</b> article is still in the data. Remove it before you publish the real site.
 <form class="inline" method="post" action="/admin/remove-sample" onsubmit="return confirm('Remove the sample article(s)?')"><button class="red" type="submit">Remove sample article(s)</button></form></div>{% endif %}
<div class="card"><h2>Articles ({{ arts|length }})</h2>
{% if arts %}<table><tr><th>ID</th><th>Title</th><th>Vol/Issue</th><th>Published</th><th></th></tr>
{% for a in arts %}<tr><td>{{ a.id }}</td><td>{{ a.title }}{% if a.sample %} <i>(sample)</i>{% endif %}</td>
<td>{{ a.volume }}({{ a.issue }})</td><td>{{ a.published }}</td><td><a href="/articles/{{ a.id }}/" target="_blank">preview</a></td></tr>{% endfor %}</table>
{% else %}<p>No articles yet.</p>{% endif %}
<p style="margin-top:1rem"><a class="btn" href="/admin/new">Issue a new article</a></p></div>
<div class="card"><h2>Journal ISSN</h2>
<form method="post" action="/admin/issn"><div class="row"><input name="issn" value="{{ issn }}" placeholder="e.g. 1234-5678"><button type="submit">Save ISSN</button></div>
<div class="hint">Leave empty if you do not have one yet. After saving, the site is rebuilt. Use Publish on the next screen to push it live.</div></form>
<form method="post" action="/admin/publish-site" style="margin-top:.8rem"><input type="hidden" name="msg" value="Update journal details"><button class="grey" type="submit">Push current changes live (git commit + push)</button></form></div>
"""

FORM = """
<h1>Issue an accepted article</h1>
{% if errors %}<div class="err"><b>Please fix:</b><ul>{% for e in errors %}<li>{{ e }}</li>{% endfor %}</ul></div>{% endif %}
<form class="card" method="post" action="/admin/issue" enctype="multipart/form-data">
 <label>Article type</label>
 <select name="article_type">{% for t in types %}<option {% if v.article_type==t %}selected{% endif %}>{{ t }}</option>{% endfor %}</select>
 <label>Title (exactly as in the PDF)</label><input name="title" value="{{ v.title }}" required>
 <label>Authors (in the order printed on the paper)</label>
 <div id="authors">
 {% for au in authors %}
 <div class="author"><div class="row">
  <input name="given" placeholder="Given name(s)" value="{{ au.given }}">
  <input name="surname" placeholder="Surname" value="{{ au.surname }}"></div>
  <div class="row" style="margin-top:.5rem"><input name="affiliation" placeholder="Institution, city, country" value="{{ au.affiliation }}">
  <input name="orcid" placeholder="ORCID (optional) 0000-0000-0000-0000" value="{{ au.orcid }}"></div></div>
 {% endfor %}
 </div>
 <button type="button" class="grey" onclick="addAuthor()">+ Add another author</button>
 <label>Abstract (final text from the author)</label><textarea name="abstract" required>{{ v.abstract }}</textarea>
 <label>Keywords (separate with commas)</label><input name="keywords" value="{{ v.keywords }}" placeholder="machine learning, education, assessment">
 <div class="row">
  <div><label>Received</label><input type="date" name="received" value="{{ v.received }}" required></div>
  <div><label>Accepted</label><input type="date" name="accepted" value="{{ v.accepted }}" required></div>
  <div><label>Published (today)</label><input type="date" name="published" value="{{ v.published }}" required></div>
 </div>
 <div class="row">
  <div><label>Volume</label><input type="number" min="1" name="volume" value="{{ v.volume }}" required></div>
  <div><label>Issue</label><input type="number" min="1" name="issue" value="{{ v.issue }}" required></div>
  <div><label>Article ID</label><input name="id" value="{{ v.id }}" required></div>
  <div><label>Article number</label><input name="article_number" value="{{ v.article_number }}" required></div>
 </div>
 <div class="hint">ID and article number are suggested automatically. Never reuse one.</div>
 <label>DOI (leave empty until you really have one)</label><input name="doi" value="{{ v.doi }}" placeholder="10.xxxxx/...">
 <label>Final PDF (max 5 MB, searchable text)</label><input type="file" name="pdf" accept="application/pdf" required>
 <label style="display:flex;gap:.5rem;align-items:flex-start;font-weight:400;margin-top:1rem">
  <input type="checkbox" name="confirm" value="yes" style="width:auto;margin-top:.3rem" required>
  I have the author's written confirmation that the work is original and that they agree to publication.</label>
 <p style="margin-top:1rem"><button type="submit">Issue article (save, build and check)</button></p>
</form>
<script>
function addAuthor(){
  var d=document.createElement('div');d.className='author';
  d.innerHTML='<div class="row"><input name="given" placeholder="Given name(s)"><input name="surname" placeholder="Surname"></div>'+
  '<div class="row" style="margin-top:.5rem"><input name="affiliation" placeholder="Institution, city, country"><input name="orcid" placeholder="ORCID (optional)"></div>';
  document.getElementById('authors').appendChild(d);
}
</script>
"""

RESULT = """
<h1>{{ title }}</h1>
{% if ok %}<div class="ok">{{ ok }}</div>{% endif %}
{% if err %}<div class="err">{{ err }}</div>{% endif %}
{% if links %}<div class="card"><h2>Look at it first</h2>
{% for l in links %}<p><a href="{{ l[0] }}" target="_blank">{{ l[1] }}</a></p>{% endfor %}</div>{% endif %}
{% if actions %}<div class="card">{{ actions|safe }}</div>{% endif %}
{% for name, text in logs %}<div class="card"><h2>{{ name }}</h2><pre>{{ text }}</pre></div>{% endfor %}
"""


# ---------------------------------------------------------------- routes
@app.route("/admin")
def home():
    d = load()
    return page(HOME, arts=d["articles"], issn=d["journal"].get("issn", ""),
                samples=any(a.get("sample") for a in d["articles"]), msg=request.args.get("msg", ""))


def blank_form():
    d = load()
    s = suggest(d)
    v = dict(article_type=TYPES[0], title="", abstract="", keywords="", received="", accepted="", doi="", **s)
    return v, [dict(given="", surname="", affiliation="", orcid="")]


@app.route("/admin/new")
def new():
    v, authors = blank_form()
    return page(FORM, v=v, authors=authors, types=TYPES, errors=[])


@app.route("/admin/issue", methods=["POST"])
def issue():
    f = request.form
    d = load()
    errors = []
    g = lambda k: f.get(k, "").strip()

    given, surname = f.getlist("given"), f.getlist("surname")
    aff, orcid = f.getlist("affiliation"), f.getlist("orcid")
    authors_in, authors = [], []
    for i in range(len(surname)):
        row = dict(given=given[i].strip(), surname=surname[i].strip(),
                   affiliation=aff[i].strip(), orcid=orcid[i].strip())
        if not (row["given"] or row["surname"] or row["affiliation"] or row["orcid"]):
            continue
        authors_in.append(row)
        if not row["surname"]:
            errors.append(f"Author {len(authors_in)}: surname is required.")
        if not row["given"]:
            errors.append(f"Author {len(authors_in)}: given name is required.")
        if not row["affiliation"]:
            errors.append(f"Author {len(authors_in)}: institution is required.")
        o = row["orcid"].replace("https://orcid.org/", "").strip()
        if o and not re.fullmatch(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", o):
            errors.append(f"Author {len(authors_in)}: ORCID must look like 0000-0002-1825-0097.")
        authors.append({"name": f"{row['surname']}, {row['given']}", "affiliation": row["affiliation"],
                        "orcid": ("https://orcid.org/" + o) if o else ""})
    if not authors:
        errors.append("Add at least one author.")

    title, abstract = g("title"), g("abstract")
    if not title:
        errors.append("Title is required.")
    if len(abstract.split()) < 40:
        errors.append("The abstract looks too short (less than 40 words). Paste the author's full abstract.")
    keywords = [k.strip() for k in g("keywords").split(",") if k.strip()]
    if len(keywords) < 3:
        errors.append("Give at least 3 keywords, separated by commas.")

    rec, acc, pub = valid_date(g("received")), valid_date(g("accepted")), valid_date(g("published"))
    if not (rec and acc and pub):
        errors.append("Received, accepted and published dates are all required.")
    elif not (rec <= acc <= pub):
        errors.append("Dates must be in order: received, then accepted, then published.")

    try:
        volume, issue_no = int(g("volume")), int(g("issue"))
    except ValueError:
        volume = issue_no = 0
        errors.append("Volume and issue must be numbers.")
    aid, anum = g("id"), g("article_number")
    if not re.fullmatch(r"[a-z0-9-]+", aid):
        errors.append("Article ID may only contain lowercase letters, numbers and hyphens.")
    if any(a["id"] == aid for a in d["articles"]) or (ROOT / "articles" / aid).exists():
        errors.append(f"Article ID {aid} is already used.")
    if not re.fullmatch(r"[A-Za-z0-9.-]+", anum):
        errors.append("Article number may only contain letters, numbers, dots and hyphens.")
    if any(a["article_number"] == anum and a["volume"] == volume and a["issue"] == issue_no for a in d["articles"]):
        errors.append(f"Article number {anum} is already used in this issue.")
    doi = g("doi")
    if doi and (not re.fullmatch(r"10\.\d{4,9}/\S+", doi) or "X" * 3 in doi.upper()):
        errors.append("DOI looks wrong. Leave it empty until you have a real DOI.")
    if f.get("confirm") != "yes":
        errors.append("Tick the box confirming the author's written confirmation.")

    pdf = request.files.get("pdf")
    data = pdf.read() if pdf else b""
    if not data:
        errors.append("Choose the final PDF file.")
    else:
        if not data.startswith(b"%PDF"):
            errors.append("The uploaded file is not a real PDF.")
        if len(data) > MAX_PDF:
            errors.append("The PDF is larger than 5 MB. Google Scholar will not index files over 5 MB.")

    if errors:
        v = dict(article_type=g("article_type"), title=title, abstract=abstract, keywords=g("keywords"),
                 received=g("received"), accepted=g("accepted"), published=g("published"),
                 volume=g("volume"), issue=g("issue"), id=aid, article_number=anum, doi=doi)
        return page(FORM, v=v, authors=authors_in or [dict(given="", surname="", affiliation="", orcid="")],
                    types=TYPES, errors=errors)

    folder = ROOT / "articles" / aid
    folder.mkdir(parents=True, exist_ok=True)
    pdf_name = f"{aid}.pdf"
    (folder / pdf_name).write_bytes(data)
    shutil.copy(DATA_FILE, BACKUP)
    d["articles"].append({
        "id": aid, "article_type": g("article_type"), "title": title, "authors": authors,
        "received": rec.isoformat(), "accepted": acc.isoformat(), "published": pub.isoformat(),
        "volume": volume, "issue": issue_no, "article_number": anum, "abstract": abstract,
        "keywords": keywords, "pdf": pdf_name, "doi": doi, "sample": False, "noindex": False})
    save(d)
    c1, c2, o1, o2 = build_and_check()
    logs = [("Build", o1), ("Checks", o2)]
    actions = f"""
      <form method="post" action="/admin/publish" style="display:inline"><input type="hidden" name="id" value="{aid}">
       <button type="submit" onclick="return confirm('Publish this article on the live website now?')">Publish live (git commit + push)</button></form>
      <form method="post" action="/admin/undo" style="display:inline;margin-left:.6rem"><input type="hidden" name="id" value="{aid}">
       <button class="red" type="submit" onclick="return confirm('Undo and delete this article?')">Undo this article</button></form>"""
    if c1 == 0 and c2 == 0:
        return page(RESULT, title="Article saved and checked", ok="All checks passed. Review the pages below, then publish.",
                    err="", links=[(f"/articles/{aid}/", "Open the article page"), ("/pages/issues.html", "Open the Issues page"),
                                   (f"/articles/{aid}/{pdf_name}", "Open the PDF")], actions=actions, logs=logs)
    return page(RESULT, title="Saved, but the checks found problems", ok="",
                err="Do not publish yet. Read the Checks log below. You can undo and try again with corrected details.",
                links=[(f"/articles/{aid}/", "Open the article page")], actions=(
                    f'<form method="post" action="/admin/undo"><input type="hidden" name="id" value="{aid}">'
                    f'<button class="red" type="submit">Undo this article</button></form>'), logs=logs)


@app.route("/admin/undo", methods=["POST"])
def undo():
    aid = request.form.get("id", "")
    if not re.fullmatch(r"[a-z0-9-]+", aid) or not BACKUP.exists():
        return page(RESULT, title="Nothing to undo", ok="", err="No backup found, so nothing was changed.",
                    links=[], actions="", logs=[])
    shutil.copy(BACKUP, DATA_FILE)
    BACKUP.unlink()
    shutil.rmtree(ROOT / "articles" / aid, ignore_errors=True)
    c1, c2, o1, o2 = build_and_check()
    return redirect("/admin?msg=Article+removed+and+the+site+rebuilt")


@app.route("/admin/publish", methods=["POST"])
def publish():
    aid = request.form.get("id", "")
    return do_publish(f"Publish article {aid}")


@app.route("/admin/publish-site", methods=["POST"])
def publish_site():
    return do_publish(request.form.get("msg", "Update site") or "Update site")


def do_publish(message):
    paths = [p for p in ("data/articles.json", "articles", "pages", "sitemap.xml", "robots.txt", "assets", "tools")
             if (ROOT / p).exists()]
    logs = []
    c, o = run(["git", "add", "--"] + paths + [":!data/.articles.json.bak"])
    logs.append(("git add", o or "done"))
    c, o = run(["git", "commit", "-m", message])
    logs.append(("git commit", o))
    if c != 0 and "nothing to commit" not in o:
        return page(RESULT, title="Commit failed", ok="", err="The commit did not work. Read the log below.", links=[], actions="", logs=logs)
    c, o = run(["git", "push"])
    logs.append(("git push", o or "done"))
    if c != 0:
        return page(RESULT, title="Push failed", ok="", err="The files were committed but not pushed. Read the log, or run  git push  in the terminal.", links=[], actions="", logs=logs)
    if BACKUP.exists():
        BACKUP.unlink()
    return page(RESULT, title="Published", ok="Pushed to GitHub. GitHub Pages updates the live site in a minute or two.",
                err="", links=[("https://mavis-journal.org/pages/issues.html", "Open the live Issues page")], actions="", logs=logs)


@app.route("/admin/issn", methods=["POST"])
def issn():
    v = request.form.get("issn", "").strip().upper()
    if v and not re.fullmatch(r"\d{4}-\d{3}[\dX]", v):
        return redirect("/admin?msg=ISSN+must+look+like+1234-5678+(not+saved)")
    d = load()
    shutil.copy(DATA_FILE, BACKUP)
    d["journal"]["issn"] = v
    save(d)
    build_and_check()
    BACKUP.unlink(missing_ok=True)
    return redirect("/admin?msg=ISSN+saved+and+site+rebuilt")


@app.route("/admin/remove-sample", methods=["POST"])
def remove_sample():
    d = load()
    for a in d["articles"]:
        if a.get("sample"):
            shutil.rmtree(ROOT / "articles" / a["id"], ignore_errors=True)
    d["articles"] = [a for a in d["articles"] if not a.get("sample")]
    save(d)
    build_and_check()
    return redirect("/admin?msg=Sample+article+removed+and+the+site+rebuilt")


# ---------------------------------------------------------------- preview of the site itself
@app.route("/", defaults={"p": ""})
@app.route("/<path:p>")
def site(p):
    if p.split("/")[0] in (".git", "tools", "data"):
        abort(404)
    t = (ROOT / p).resolve()
    if t != ROOT and ROOT not in t.parents:
        abort(404)
    if t.is_dir():
        t = t / "index.html"
    if not t.is_file():
        abort(404)
    return send_file(t)


if __name__ == "__main__":
    print("\nMaVis admin is running.  Open the forwarded port 8000 and go to  /admin\n")
    app.run(host="127.0.0.1", port=8000, debug=False)