#!/usr/bin/env python3
"""MaVis admin panel (runs only on your own machine / Codespace, NOT part of the public site).

Run from the repo root:   python3 tools/admin.py
Then open the forwarded port 8000 in Codespaces and go to  /admin
Needs:  pip install flask

What it does
  - Submissions, reviewers, review assignments, comments and decisions (stored in your Google Sheet
    through the Apps Script API, see apps-script/Code.gs and tools/sheet_api.py)
  - Issue an accepted article (pick it from the submissions drop-down), undo it, publish it
  - Add / edit / delete editorial board members
"""
import datetime, functools, json, pathlib, re, shutil, subprocess, sys
from collections import defaultdict
from urllib.parse import quote, urlencode

from flask import Flask, abort, redirect, render_template_string, request, send_file

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import sheet_api  # noqa: E402
from sheet_api import ApiError  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "articles.json"
BOARD_FILE = ROOT / "data" / "board.json"
BACKUP_DIR = ROOT / "data" / "backups"
MAX_PDF = 5 * 1024 * 1024
TYPES = ["Original Research Article", "Review Article", "Short Communication",
         "Case Study", "Selected Conference Paper"]
BOARD_ROLES = ["Editor-in-Chief", "Managing Editor", "Associate Editor",
               "Editorial Board Member", "Advisory Board Member"]

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024


# ================================================================ helpers
def load():
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))


def save(d):
    DATA_FILE.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def load_board():
    return json.loads(BOARD_FILE.read_text(encoding="utf-8"))


def save_board(b):
    BOARD_FILE.write_text(json.dumps(b, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def backup(path):
    """Timestamped safety copy (kept in data/backups, which git ignores)."""
    if not path.exists():
        return
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    shutil.copy(path, BACKUP_DIR / f"{path.stem}-{stamp}{path.suffix}")
    old = sorted(BACKUP_DIR.glob(f"{path.stem}-*{path.suffix}"))
    for f in old[:-30]:
        f.unlink(missing_ok=True)


def run(cmd):
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def run_out(cmd):
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    return r.returncode, r.stdout


def build_and_check():
    c1, o1 = run([sys.executable, "tools/build.py"])
    c2, o2 = run([sys.executable, "tools/check.py"])
    return c1, c2, o1, o2


def build_only():
    return run([sys.executable, "tools/build.py"])


def pushed_ids():
    """IDs of articles that exist on the remote (= are live on the site). None if git can't tell."""
    for ref in ("@{u}", "HEAD"):
        c, out = run_out(["git", "show", f"{ref}:data/articles.json"])
        if c == 0:
            try:
                return {a["id"] for a in json.loads(out)["articles"]}
            except Exception:
                return None
    return None


def unpublished_changes():
    c, out = run_out(["git", "status", "--porcelain"])
    if c != 0:
        return []
    return [ln[3:] for ln in out.splitlines() if ln[3:] and not ln[3:].startswith("data/backups")]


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


def go(url, msg=None, err=None):
    q = {}
    if msg:
        q["msg"] = msg
    if err:
        q["err"] = err
    if q:
        url += ("&" if "?" in url else "?") + urlencode(q)
    return redirect(url)


def act(back, fn, ok):
    """Run an API write; come back to `back` with a green or red message."""
    try:
        fn()
    except ApiError as e:
        return go(back, err=str(e))
    return go(back, msg=ok)


def needs_api(fn):
    @functools.wraps(fn)
    def wrapper(*a, **k):
        try:
            return fn(*a, **k)
        except ApiError as e:
            return page(API_PROBLEM, error=str(e), configured=sheet_api.configured())
    return wrapper


def derive(snap):
    """Join the sheet tabs into easy-to-use structures."""
    today = snap["today"]
    mans = {m["key"]: m for m in snap["manuscripts"]}
    revs = {r["id"]: r for r in snap["reviewers"]}
    by_key = defaultdict(list)
    by_rev = defaultdict(list)
    subs = {}
    for s in snap["submissions"]:
        m = mans.get(s["key"], {})
        s = dict(s)
        s.update(status=m.get("status") or "New", notes=m.get("notes", ""), accepted_on=m.get("accepted_on", ""),
                 decision_on=m.get("decision_on", ""), issued_id=m.get("issued_id", ""), date=s["timestamp"][:10])
        subs[s["key"]] = s
    assigns = []
    for a in snap["assignments"]:
        a = dict(a)
        a["reviewer"] = revs.get(a["reviewer_id"]) or {"id": a["reviewer_id"], "name": "(deleted reviewer)", "email": ""}
        a["paper"] = subs.get(a["submission_key"]) or {"key": a["submission_key"], "title": "(paper not found)", "name": ""}
        a["overdue"] = bool(a["due_on"]) and a["due_on"] < today and a["status"] in ("Invited", "Agreed")
        a["has_comments"] = bool(a["comments"].strip())
        by_key[a["submission_key"]].append(a)
        by_rev[a["reviewer_id"]].append(a)
        assigns.append(a)
    for s in subs.values():
        al = by_key.get(s["key"], [])
        s["assignments"] = al
        s["n_assigned"] = len([a for a in al if a["status"] != "Declined"])
        s["n_done"] = len([a for a in al if a["status"] == "Completed"])
        s["n_comments"] = len([a for a in al if a["has_comments"]])
    revlist = []
    for r in snap["reviewers"]:
        r = dict(r)
        al = by_rev.get(r["id"], [])
        r["assignments"] = al
        r["active"] = len([a for a in al if a["status"] in ("Invited", "Agreed")])
        r["done"] = len([a for a in al if a["status"] == "Completed"])
        revlist.append(r)
    sublist = sorted(subs.values(), key=lambda s: s["timestamp"], reverse=True)
    return {"subs": subs, "sublist": sublist, "revs": {r["id"]: r for r in revlist}, "revlist": revlist,
            "assigns": assigns, "today": today, "lists": snap["lists"]}


def get_data(force=False):
    return derive(sheet_api.snapshot(force=force))


def nav_counts():
    snap = sheet_api.cached_snapshot()
    if not snap:
        return {}
    mans = {m["key"]: m.get("status") or "New" for m in snap["manuscripts"]}
    new = len([s for s in snap["submissions"] if mans.get(s["key"], "New") == "New"])
    pending = len([r for r in snap["reviewers"] if r["status"] == "Pending"])
    return {"/admin/submissions": new, "/admin/reviewers": pending}


# ================================================================ templates
BASE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>MaVis admin</title>
<style>
 body{font-family:system-ui,Segoe UI,Arial,sans-serif;background:#f3f4f6;color:#111827;margin:0}
 .top{background:#0f172a;color:#fff;padding:.5rem 1.2rem;display:flex;gap:.3rem;align-items:center;flex-wrap:wrap}
 .top strong{color:#fff;font-size:1.1rem;margin-right:1rem}
 .top a{color:#cbd5e1;text-decoration:none;padding:.4rem .7rem;border-radius:6px;font-size:.95rem}
 .top a:hover{background:#1e293b;color:#fff} .top a.on{background:#0ea5a4;color:#fff}
 .top .n{background:#f59e0b;color:#111;border-radius:99px;padding:0 .45rem;font-size:.75rem;font-weight:700;margin-left:.3rem}
 .wrap{max-width:1020px;margin:1.2rem auto;padding:0 1rem}
 .card{background:#fff;border-radius:8px;padding:1.2rem 1.4rem;margin-bottom:1rem;box-shadow:0 1px 4px rgba(0,0,0,.08)}
 h1{font-size:1.4rem;margin:.2rem 0 1rem} h2{font-size:1.1rem;margin:0 0 .6rem}
 label{display:block;font-weight:600;margin:.8rem 0 .25rem;font-size:.95rem}
 input,select,textarea{width:100%;padding:.5rem .6rem;border:1px solid #d1d5db;border-radius:6px;font:inherit;box-sizing:border-box}
 textarea{min-height:150px}
 .row{display:grid;gap:.6rem;grid-template-columns:repeat(auto-fit,minmax(150px,1fr))}
 .author{border:1px solid #e5e7eb;border-radius:6px;padding:.6rem;margin-bottom:.6rem;background:#fafafa}
 .hint{font-size:.85rem;color:#6b7280;margin-top:.2rem}
 button,.btn{background:#0ea5a4;color:#fff;border:0;border-radius:6px;padding:.55rem 1rem;font:inherit;font-weight:600;cursor:pointer;text-decoration:none;display:inline-block}
 button.grey,.btn.grey{background:#6b7280} button.red,.btn.red{background:#dc2626} button.small,.btn.small{padding:.25rem .6rem;font-size:.85rem}
 .err{background:#fef2f2;color:#991b1b;border:1px solid #fecaca;border-radius:6px;padding:.7rem 1rem;margin-bottom:1rem}
 .ok{background:#ecfdf5;color:#065f46;border:1px solid #a7f3d0;border-radius:6px;padding:.7rem 1rem;margin-bottom:1rem}
 .warn{background:#fffbeb;color:#92400e;border:1px solid #fcd34d;border-radius:6px;padding:.7rem 1rem;margin-bottom:1rem}
 pre{background:#0f172a;color:#e2e8f0;padding:.8rem;border-radius:6px;overflow:auto;font-size:.82rem;white-space:pre-wrap}
 table{width:100%;border-collapse:collapse;font-size:.92rem} td,th{padding:.45rem .35rem;border-bottom:1px solid #eee;text-align:left;vertical-align:top}
 th{font-size:.8rem;color:#6b7280;text-transform:uppercase;letter-spacing:.03em}
 form.inline{display:inline} a{color:#0f766e}
 .stats{display:grid;gap:.7rem;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));margin-bottom:1rem}
 .stat{background:#fff;border-radius:8px;padding:.8rem 1rem;box-shadow:0 1px 4px rgba(0,0,0,.08);text-decoration:none;color:#111827;display:block}
 .stat b{font-size:1.7rem;display:block;line-height:1.1} .stat span{font-size:.85rem;color:#6b7280}
 .stat:hover{outline:2px solid #0ea5a4}
 .tabs{display:flex;gap:.4rem;flex-wrap:wrap;margin-bottom:.8rem}
 .tabs a{padding:.3rem .7rem;border-radius:99px;background:#e5e7eb;color:#111827;text-decoration:none;font-size:.88rem}
 .tabs a.on{background:#0f172a;color:#fff}
 .badge{display:inline-block;padding:.1rem .55rem;border-radius:99px;font-size:.78rem;font-weight:600;background:#e5e7eb;color:#374151;white-space:nowrap}
 .b-new,.b-pending,.b-invited{background:#dbeafe;color:#1e40af}
 .b-under-review,.b-agreed{background:#fef3c7;color:#92400e}
 .b-revision-requested,.b-minor-revision,.b-major-revision{background:#ffedd5;color:#9a3412}
 .b-accepted,.b-approved,.b-completed,.b-accept{background:#d1fae5;color:#065f46}
 .b-rejected,.b-declined,.b-reject,.b-overdue,.b-inactive{background:#fee2e2;color:#991b1b}
 .b-published,.b-live{background:#ede9fe;color:#5b21b6}
 .b-not-pushed{background:#fef3c7;color:#92400e}
 .muted{color:#6b7280} .comment{white-space:pre-wrap;background:#f9fafb;border-left:3px solid #0ea5a4;padding:.5rem .7rem;margin:.3rem 0;font-size:.9rem}
 .two{display:grid;gap:1rem;grid-template-columns:1fr 1fr} @media(max-width:800px){.two{grid-template-columns:1fr}}
 .search{max-width:320px;margin-bottom:.7rem}
</style></head><body>
<div class="top"><strong>MaVis admin</strong>
{% for href,label in nav %}<a href="{{ href }}" class="{{ 'on' if active==href else '' }}" {% if href=='/' %}target="_blank"{% endif %}>{{ label }}{% if counts.get(href) %}<span class="n">{{ counts[href] }}</span>{% endif %}</a>{% endfor %}
</div>
<div class="wrap">
{% if flash_ok %}<div class="ok">{{ flash_ok }}</div>{% endif %}
{% if flash_err %}<div class="err">{{ flash_err }}</div>{% endif %}
{{ body|safe }}</div>
<script>
function filterRows(input, tableId){var q=input.value.toLowerCase();document.querySelectorAll('#'+tableId+' tbody tr').forEach(function(r){r.style.display=r.textContent.toLowerCase().indexOf(q)>-1?'':'none';});}
</script></body></html>"""

NAV = [("/admin", "Dashboard"), ("/admin/submissions", "Submissions"), ("/admin/reviewers", "Reviewers"),
       ("/admin/reviews", "Review tracker"), ("/admin/new", "Issue article"), ("/admin/articles", "Published"),
       ("/admin/board", "Editorial board"), ("/", "View site")]

MACROS = """{% macro badge(t) %}{% if t %}<span class="badge b-{{ t|lower|replace(' ','-') }}">{{ t }}</span>{% endif %}{% endmacro %}
{% macro tabs(base, options, current, param='status') %}<div class="tabs">{% for label,val in options %}<a href="{{ base }}{% if val %}?{{ param }}={{ val|urlencode }}{% endif %}" class="{{ 'on' if current==val else '' }}">{{ label }}</a>{% endfor %}</div>{% endmacro %}
"""


def page(tpl, **ctx):
    path = request.path
    active = next((h for h, _ in NAV[1:-1] if path.startswith(h)), "/admin")
    if path.startswith("/admin/assignments"):
        active = "/admin/reviews"
    if path == "/admin":
        active = "/admin"
    body = render_template_string(MACROS + tpl, **ctx)
    return render_template_string(BASE, body=body, nav=NAV, active=active, counts=nav_counts(),
                                  flash_ok=request.args.get("msg", ""), flash_err=request.args.get("err", ""))


API_PROBLEM = """
<h1>Google connection problem</h1>
<div class="err">{{ error }}</div>
{% if not configured %}
<div class="card"><h2>Connect the admin panel to your Google Sheet</h2>
<ol><li>Create the file <code>tools/.env</code> (copy <code>tools/.env.example</code>).</li>
<li>Put your Apps Script web app URL (ends in <code>/exec</code>) and your admin token in it.</li>
<li>Stop this program (Ctrl+C) and start it again: <code>python3 tools/admin.py</code></li></ol></div>
{% else %}
<div class="card"><p>Things to check: the web app is deployed as <b>Execute as: Me</b> and <b>Who has access: Anyone</b>;
you pasted the URL that ends in <code>/exec</code>; after changing <code>Code.gs</code> you used
<b>Deploy &gt; Manage deployments &gt; Edit &gt; New version</b>; the token in <code>tools/.env</code> matches the one printed by <code>setup()</code>.</p>
<p><a class="btn" href="javascript:location.reload()">Try again</a></p></div>
{% endif %}
"""

HOME = """
<h1>Dashboard</h1>
{% if api_error %}<div class="warn"><b>Google Sheet not connected:</b> {{ api_error }}
 <a href="/admin/submissions">See how to fix</a></div>{% endif %}
{% if d %}
<div class="stats">
 <a class="stat" href="/admin/submissions?status=New"><b>{{ c.new }}</b><span>New, no reviewer yet</span></a>
 <a class="stat" href="/admin/submissions?status=Under review"><b>{{ c.under }}</b><span>Under review</span></a>
 <a class="stat" href="/admin/reviews?f=completed"><b>{{ c.done }}</b><span>Reviews received</span></a>
 <a class="stat" href="/admin/submissions?status=Accepted"><b>{{ c.accepted }}</b><span>Accepted, to issue</span></a>
 <a class="stat" href="/admin/reviewers?status=Pending"><b>{{ c.pending }}</b><span>Reviewer applications</span></a>
 <a class="stat" href="/admin/articles"><b>{{ arts|length }}</b><span>Articles issued</span></a>
</div>
<div class="two">
<div class="card"><h2>Needs a reviewer</h2>
 {% for s in need_rev %}<p><a href="/admin/submissions/{{ s.key|urlencode }}">{{ s.title }}</a> {{ badge(s.status) }}<br><span class="muted">{{ s.name }} · {{ s.n_assigned }} reviewer(s) assigned, journal policy is at least 2</span></p>
 {% else %}<p class="muted">Nothing waiting.</p>{% endfor %}</div>
<div class="card"><h2>Overdue reviews</h2>
 {% for a in overdue %}<p><a href="/admin/assignments/{{ a.id }}">{{ a.paper.title }}</a><br><span class="muted">{{ a.reviewer.name }} · due {{ a.due_on }}</span></p>
 {% else %}<p class="muted">None overdue.</p>{% endfor %}</div>
<div class="card"><h2>Decision needed</h2>
 {% for s in decide %}<p><a href="/admin/submissions/{{ s.key|urlencode }}">{{ s.title }}</a><br><span class="muted">{{ s.n_done }} of {{ s.n_assigned }} review(s) received</span></p>
 {% else %}<p class="muted">No paper has all its reviews in yet.</p>{% endfor %}</div>
<div class="card"><h2>Accepted, ready to issue</h2>
 {% for s in ready %}<p><a href="/admin/submissions/{{ s.key|urlencode }}">{{ s.title }}</a> <a class="btn small" href="/admin/new?from={{ s.key|urlencode }}">Issue</a></p>
 {% else %}<p class="muted">Nothing accepted yet.</p>{% endfor %}</div>
<div class="card"><h2>Reviewer applications</h2>
 {% for r in pend %}<p><a href="/admin/reviewers/{{ r.id }}">{{ r.name }}</a><br><span class="muted">{{ r.institution }} · {{ r.expertise[:80] }}</span></p>
 {% else %}<p class="muted">No pending applications.</p>{% endfor %}</div>
</div>
{% endif %}
<div class="card"><h2>Unpublished changes</h2>
 {% if changes %}<div class="warn">These changes are on this machine only. Nothing is live until you push.</div>
 <pre>{% for c in changes[:15] %}{{ c }}
{% endfor %}{% if changes|length > 15 %}... and {{ changes|length - 15 }} more{% endif %}</pre>
 <form method="post" action="/admin/publish-site" onsubmit="return confirm('Push all changes to the live website?')"><input type="hidden" name="msg" value="Update site"><button type="submit">Push all changes live (git commit + push)</button></form>
 {% else %}<p class="muted">Everything here is already on GitHub.</p>{% endif %}
</div>
{% if samples %}<div class="warn">A <b>sample</b> article is still in the data.
 <form class="inline" method="post" action="/admin/remove-sample" onsubmit="return confirm('Remove the sample article(s)?')"><button class="red small" type="submit">Remove sample article(s)</button></form></div>{% endif %}
<div class="card"><h2>Journal ISSN</h2>
<form method="post" action="/admin/issn"><div class="row"><input name="issn" value="{{ issn }}" placeholder="e.g. 1234-5678"><button type="submit">Save ISSN</button></div>
<div class="hint">Leave empty if you do not have one yet. After saving, the site is rebuilt; push it live from the box above.</div></form></div>
"""

SUBMISSIONS = """
<h1>Submissions</h1>
{{ tabs('/admin/submissions', [('All',''),('New','New'),('Under review','Under review'),('Revision requested','Revision requested'),('Accepted','Accepted'),('Rejected','Rejected'),('Published','Published')], status) }}
<div class="card">
<input class="search" placeholder="Search title, author, institution..." oninput="filterRows(this,'subs')">
<table id="subs"><thead><tr><th>Ref</th><th>Paper</th><th>Author</th><th>Submitted</th><th>Status</th><th>Reviews</th><th></th></tr></thead><tbody>
{% for s in rows %}<tr><td>{{ s.ref or s.key }}</td>
<td><a href="/admin/submissions/{{ s.key|urlencode }}"><b>{{ s.title or '(no title)' }}</b></a></td>
<td>{{ s.name }}<br><span class="muted">{{ s.institution }}</span></td><td>{{ s.date }}</td><td>{{ badge(s.status) }}</td>
<td>{{ s.n_done }}/{{ s.n_assigned }} done{% if s.n_comments %}<br><span class="muted">{{ s.n_comments }} with comments</span>{% endif %}</td>
<td><a class="btn small" href="/admin/submissions/{{ s.key|urlencode }}">Open</a></td></tr>
{% else %}<tr><td colspan="7" class="muted">No submissions in this view.</td></tr>{% endfor %}
</tbody></table></div>
{% if columns_note %}<div class="warn">{{ columns_note }}</div>{% endif %}
"""

SUBMISSION = """
<p><a href="/admin/submissions">&larr; All submissions</a></p>
<h1>{{ s.title or '(no title)' }} {{ badge(s.status) }}</h1>
<div class="two">
<div class="card"><h2>Paper</h2>
<table>
<tr><th>Reference</th><td>{{ s.ref or s.key }}</td></tr>
<tr><th>Author</th><td>{{ s.name }}</td></tr>
<tr><th>Email</th><td>{{ s.email }}</td></tr>
<tr><th>Phone</th><td>{{ s.phone }}</td></tr>
<tr><th>Institution</th><td>{{ s.institution }}</td></tr>
<tr><th>Submitted</th><td>{{ s.timestamp }}</td></tr>
<tr><th>Files</th><td>{% if s.manuscript %}{% if s.manuscript.startswith('http') %}<a href="{{ s.manuscript }}" target="_blank" rel="noopener">Manuscript</a>{% else %}{{ s.manuscript }}{% endif %}{% else %}<span class="muted">no link found</span>{% endif %}
{% if s.cover and s.cover.startswith('http') %} · <a href="{{ s.cover }}" target="_blank" rel="noopener">Cover letter</a>{% endif %}</td></tr>
</table>
<details style="margin-top:.6rem"><summary class="muted">All sheet columns</summary><table>{% for k,v in s.raw.items() %}<tr><th>{{ k }}</th><td>{{ v }}</td></tr>{% endfor %}</table></details>
</div>
<div class="card"><h2>Editorial decision</h2>
<form method="post" action="/admin/submissions/{{ s.key|urlencode }}/status">
<label>Status</label><select name="status">{% for t in lists.ms %}<option {{ 'selected' if t==s.status }}>{{ t }}</option>{% endfor %}</select>
<label>Private notes</label><textarea name="notes" style="min-height:90px">{{ s.notes }}</textarea>
<div class="hint">Notes are only stored in your Google Sheet. {% if s.accepted_on %}Accepted on {{ s.accepted_on }}.{% endif %}</div>
<p style="margin-top:.8rem"><button type="submit">Save status</button>
{% if s.status == 'Accepted' %} <a class="btn grey" href="/admin/new?from={{ s.key|urlencode }}">Issue this article &rarr;</a>{% endif %}</p></form>
{% if s.issued_id %}<p class="muted">Issued as {{ s.issued_id }}</p>{% endif %}
</div></div>

<div class="card"><h2>Reviewers on this paper ({{ s.n_done }} of {{ s.n_assigned }} reviews received)</h2>
{% if s.n_assigned < 2 %}<div class="warn">The peer review page promises at least two independent reviewers. This paper has {{ s.n_assigned }}.</div>{% endif %}
<table><thead><tr><th>Reviewer</th><th>Status</th><th>Due</th><th>Recommendation</th><th>Comments</th><th></th></tr></thead><tbody>
{% for a in s.assignments %}<tr><td><a href="/admin/reviewers/{{ a.reviewer.id }}">{{ a.reviewer.name }}</a><br><span class="muted">{{ a.reviewer.institution }}</span></td>
<td>{{ badge(a.status) }}{% if a.overdue %} {{ badge('Overdue') }}{% endif %}</td><td>{{ a.due_on }}</td><td>{{ badge(a.recommendation) }}</td>
<td>{% if a.has_comments %}<div class="comment">{{ a.comments[:300] }}{% if a.comments|length > 300 %}...{% endif %}</div>{% else %}<span class="muted">none yet</span>{% endif %}</td>
<td><a class="btn small" href="/admin/assignments/{{ a.id }}">Update</a></td></tr>
{% else %}<tr><td colspan="6" class="muted">No reviewer assigned yet.</td></tr>{% endfor %}
</tbody></table>
<h2 style="margin-top:1.2rem">Assign a reviewer</h2>
{% if approved %}
<form method="post" action="/admin/submissions/{{ s.key|urlencode }}/assign"><div class="row">
<select name="reviewer_id" required><option value="">Choose an approved reviewer...</option>
{% for r in approved %}<option value="{{ r.id }}">{{ r.name }} · {{ r.institution }} ({{ r.active }} open) — {{ r.expertise[:60] }}</option>{% endfor %}</select>
<input type="date" name="due_on" value="{{ default_due }}" title="Review due date"><button type="submit">Assign</button></div>
<div class="hint">Reviewers who are the author of the paper are blocked automatically (conflict of interest).</div></form>
{% else %}<p class="muted">No approved reviewers yet. <a href="/admin/reviewers">Approve or add one</a>.</p>{% endif %}
</div>
"""

REVIEWERS = """
<h1>Reviewers</h1>
{{ tabs('/admin/reviewers', [('All',''),('Pending','Pending'),('Approved','Approved'),('Declined','Declined'),('Inactive','Inactive')], status) }}
<p><a class="btn" href="/admin/reviewers/new">+ Add a reviewer</a>
<span class="muted"> People who register on the website appear here as <b>Pending</b>.</span></p>
<div class="card"><input class="search" placeholder="Search name, institution, expertise..." oninput="filterRows(this,'revs')">
<table id="revs"><thead><tr><th>ID</th><th>Reviewer</th><th>Expertise</th><th>Status</th><th>Open</th><th>Done</th><th></th></tr></thead><tbody>
{% for r in rows %}<tr><td>{{ r.id }}</td>
<td><a href="/admin/reviewers/{{ r.id }}"><b>{{ r.name }}</b></a><br><span class="muted">{{ r.institution }}{% if r.designation %}, {{ r.designation }}{% endif %}<br>{{ r.email }}</span></td>
<td>{{ r.expertise[:120] }}</td><td>{{ badge(r.status) }}</td><td>{{ r.active }}</td><td>{{ r.done }}</td>
<td style="white-space:nowrap">
{% if r.status != 'Approved' %}<form class="inline" method="post" action="/admin/reviewers/{{ r.id }}/status"><input type="hidden" name="status" value="Approved"><button class="small" type="submit">Approve</button></form>{% endif %}
{% if r.status == 'Pending' %}<form class="inline" method="post" action="/admin/reviewers/{{ r.id }}/status"><input type="hidden" name="status" value="Declined"><button class="small red" type="submit">Decline</button></form>{% endif %}
<a class="btn small grey" href="/admin/reviewers/{{ r.id }}">Edit</a></td></tr>
{% else %}<tr><td colspan="7" class="muted">No reviewers in this view.</td></tr>{% endfor %}
</tbody></table></div>
"""

REVIEWER_FORM = """
<p><a href="/admin/reviewers">&larr; All reviewers</a></p>
<h1>{{ 'Edit reviewer ' ~ r.id if r.id else 'Add a reviewer' }}</h1>
<form class="card" method="post" action="/admin/reviewers/save">
<input type="hidden" name="id" value="{{ r.id }}">
<div class="row"><div><label>Full name *</label><input name="name" value="{{ r.name }}" required></div>
<div><label>Email *</label><input type="email" name="email" value="{{ r.email }}" required></div>
<div><label>Phone</label><input name="phone" value="{{ r.phone }}"></div></div>
<div class="row"><div><label>Institution *</label><input name="institution" value="{{ r.institution }}"></div>
<div><label>Designation</label><input name="designation" value="{{ r.designation }}"></div></div>
<label>Areas of expertise</label><textarea name="expertise" style="min-height:80px">{{ r.expertise }}</textarea>
<label>Profile link</label><input name="profile_url" value="{{ r.profile_url }}" placeholder="https://...">
<div class="row"><div><label>Status</label><select name="status">{% for t in lists.reviewer %}<option {{ 'selected' if t==r.status }}>{{ t }}</option>{% endfor %}</select></div></div>
<label>Private notes</label><textarea name="notes" style="min-height:70px">{{ r.notes }}</textarea>
<p style="margin-top:1rem"><button type="submit">Save reviewer</button></p></form>
{% if r.id %}
<div class="card"><h2>Papers assigned to this reviewer</h2>
<table><thead><tr><th>Paper</th><th>Status</th><th>Due</th><th>Recommendation</th><th></th></tr></thead><tbody>
{% for a in r.assignments %}<tr><td><a href="/admin/submissions/{{ a.paper.key|urlencode }}">{{ a.paper.title }}</a></td><td>{{ badge(a.status) }}</td><td>{{ a.due_on }}</td><td>{{ badge(a.recommendation) }}</td><td><a class="btn small" href="/admin/assignments/{{ a.id }}">Update</a></td></tr>
{% else %}<tr><td colspan="5" class="muted">None.</td></tr>{% endfor %}</tbody></table>
<form method="post" action="/admin/reviewers/{{ r.id }}/delete" style="margin-top:1rem" onsubmit="return confirm('Delete this reviewer for good?')"><button class="red small" type="submit">Delete reviewer</button>
<span class="hint"> Not possible while the reviewer has assignments. Set the status to Inactive instead.</span></form></div>
{% endif %}
"""

REVIEWS = """
<h1>Review tracker</h1>
<p class="muted">Every review request: who is reviewing what, where it stands, and which papers received comments.</p>
{{ tabs('/admin/reviews', [('All',''),('Open','open'),('Overdue','overdue'),('Completed','completed'),('With comments','comments'),('Declined','declined')], f, 'f') }}
<div class="card"><input class="search" placeholder="Search paper or reviewer..." oninput="filterRows(this,'tracker')">
<table id="tracker"><thead><tr><th>Paper</th><th>Reviewer</th><th>Assigned</th><th>Due</th><th>Status</th><th>Recommendation</th><th>Comments</th><th></th></tr></thead><tbody>
{% for a in rows %}<tr><td><a href="/admin/submissions/{{ a.paper.key|urlencode }}"><b>{{ a.paper.title }}</b></a><br>{{ badge(a.paper.status) }}</td>
<td><a href="/admin/reviewers/{{ a.reviewer.id }}">{{ a.reviewer.name }}</a></td><td>{{ a.assigned_on }}</td><td>{{ a.due_on }}</td>
<td>{{ badge(a.status) }}{% if a.overdue %} {{ badge('Overdue') }}{% endif %}</td><td>{{ badge(a.recommendation) }}</td>
<td>{% if a.has_comments %}Yes{% else %}<span class="muted">-</span>{% endif %}</td>
<td><a class="btn small" href="/admin/assignments/{{ a.id }}">Update</a></td></tr>
{% else %}<tr><td colspan="8" class="muted">Nothing here. Assign reviewers from a paper's page under Submissions.</td></tr>{% endfor %}
</tbody></table></div>
"""

ASSIGNMENT = """
<p><a href="/admin/submissions/{{ a.paper.key|urlencode }}">&larr; Back to the paper</a></p>
<h1>Review {{ a.id }}</h1>
<div class="card"><p><b>Paper:</b> <a href="/admin/submissions/{{ a.paper.key|urlencode }}">{{ a.paper.title }}</a><br>
<b>Reviewer:</b> <a href="/admin/reviewers/{{ a.reviewer.id }}">{{ a.reviewer.name }}</a> ({{ a.reviewer.email }})<br>
<b>Assigned:</b> {{ a.assigned_on }}{% if a.completed_on %} · <b>Completed:</b> {{ a.completed_on }}{% endif %}</p>
<form method="post" action="/admin/assignments/{{ a.id }}">
<div class="row"><div><label>Status</label><select name="status">{% for t in lists.assignment %}<option {{ 'selected' if t==a.status }}>{{ t }}</option>{% endfor %}</select></div>
<div><label>Recommendation</label><select name="recommendation">{% for t in lists.recommendation %}<option value="{{ t }}" {{ 'selected' if t==a.recommendation }}>{{ t or '(none yet)' }}</option>{% endfor %}</select></div>
<div><label>Due date</label><input type="date" name="due_on" value="{{ a.due_on }}"></div></div>
<label>Reviewer's comments (paste what the reviewer sent you)</label><textarea name="comments" style="min-height:220px">{{ a.comments }}</textarea>
<p style="margin-top:1rem"><button type="submit">Save</button></p></form>
<form method="post" action="/admin/assignments/{{ a.id }}/delete" onsubmit="return confirm('Remove this reviewer from the paper?')" style="margin-top:.8rem"><button class="red small" type="submit">Remove this assignment</button></form></div>
"""

FORM = """
<h1>Issue an accepted article</h1>
{% if errors %}<div class="err"><b>Please fix:</b><ul>{% for e in errors %}<li>{{ e }}</li>{% endfor %}</ul></div>{% endif %}
{% if subs_error %}<div class="warn">Could not load submissions from Google ({{ subs_error }}). You can still fill in the form by hand.</div>{% endif %}
<form class="card" method="post" action="/admin/issue" enctype="multipart/form-data">
 {% if subs %}
 <label>Start from a submitted paper (optional)</label>
 <select id="pick" onchange="pickPaper(this.value)"><option value="">-- choose a submission to fill the form --</option>
 {% for k,s in subs.items() %}<option value="{{ k }}">{{ s.status }} · {{ s.title }} — {{ s.name }}</option>{% endfor %}</select>
 <div class="hint" id="pickhint">Fills title, first author, institution and dates. Accepted papers are listed first. Check everything, then add the abstract, keywords and final PDF.</div>
 {% endif %}
 <input type="hidden" name="submission_key" id="submission_key" value="{{ v.submission_key }}">
 <label>Article type</label>
 <select name="article_type">{% for t in types %}<option {% if v.article_type==t %}selected{% endif %}>{{ t }}</option>{% endfor %}</select>
 <label>Title (exactly as in the PDF)</label><input name="title" id="f_title" value="{{ v.title }}" required>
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
  <div><label>Received</label><input type="date" name="received" id="f_received" value="{{ v.received }}" required></div>
  <div><label>Accepted</label><input type="date" name="accepted" id="f_accepted" value="{{ v.accepted }}" required></div>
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
var SUBS = {{ subs|tojson }};
function addAuthor(){
  var d=document.createElement('div');d.className='author';
  d.innerHTML='<div class="row"><input name="given" placeholder="Given name(s)"><input name="surname" placeholder="Surname"></div>'+
  '<div class="row" style="margin-top:.5rem"><input name="affiliation" placeholder="Institution, city, country"><input name="orcid" placeholder="ORCID (optional)"></div>';
  document.getElementById('authors').appendChild(d);
}
function splitName(n){
  n=(n||'').trim();
  if(n.indexOf(',')>-1){var p=n.split(',');return [p.slice(1).join(',').trim(),p[0].trim()];}
  var t=n.split(/\\s+/); if(t.length<2) return ['',t[0]||''];
  return [t.slice(0,-1).join(' '),t[t.length-1]];
}
function pickPaper(key){
  var s=SUBS[key]; document.getElementById('submission_key').value=key||''; if(!s) return;
  document.getElementById('f_title').value=s.title||'';
  var first=document.querySelector('#authors .author'); var n=splitName(s.name);
  first.querySelector('[name=given]').value=n[0]; first.querySelector('[name=surname]').value=n[1];
  first.querySelector('[name=affiliation]').value=s.institution||'';
  document.getElementById('f_received').value=s.date||'';
  if(s.accepted_on) document.getElementById('f_accepted').value=s.accepted_on;
  document.getElementById('pickhint').textContent='Filled from '+(s.ref||key)+'. Check the author name split (given name / surname), add co-authors, abstract, keywords and the final PDF.';
}
{% if preselect %}document.getElementById('pick').value={{ preselect|tojson }};pickPaper({{ preselect|tojson }});{% endif %}
</script>
"""

ARTICLES = """
<h1>Issued articles</h1>
<div class="card">
<p class="muted"><b>Not pushed yet</b> articles exist only on this machine: <b>Undo</b> removes them completely and the live site is never touched.
<b>Live</b> articles are already public: <b>Withdraw</b> removes them and you then push the removal.</p>
<table><thead><tr><th>ID</th><th>Title</th><th>Vol/Issue</th><th>Published</th><th>State</th><th></th></tr></thead><tbody>
{% for a in arts %}<tr><td>{{ a.id }}</td><td>{{ a.title }}{% if a.sample %} <i>(sample)</i>{% endif %}</td><td>{{ a.volume }}({{ a.issue }})</td><td>{{ a.published }}</td>
<td>{% if a.live %}{{ badge('Live') }}{% else %}{{ badge('Not pushed') }}{% endif %}</td>
<td style="white-space:nowrap"><a class="btn small grey" href="/articles/{{ a.id }}/" target="_blank">Preview</a>
<form class="inline" method="post" action="/admin/undo" onsubmit="return confirm('{{ 'Withdraw this LIVE article? You will then need to push the removal.' if a.live else 'Undo and delete this article? It was never pushed.' }}')">
<input type="hidden" name="id" value="{{ a.id }}"><button class="red small" type="submit">{{ 'Withdraw' if a.live else 'Undo' }}</button></form></td></tr>
{% else %}<tr><td colspan="6" class="muted">No articles issued yet.</td></tr>{% endfor %}
</tbody></table>
<p style="margin-top:1rem"><a class="btn" href="/admin/new">Issue a new article</a></p></div>
"""

RESULT = """
<h1>{{ title }}</h1>
{% if ok %}<div class="ok">{{ ok }}</div>{% endif %}
{% if err %}<div class="err">{{ err }}</div>{% endif %}
{% for w in warns %}<div class="warn">{{ w }}</div>{% endfor %}
{% if links %}<div class="card"><h2>Look at it first</h2>
{% for l in links %}<p><a href="{{ l[0] }}" target="_blank">{{ l[1] }}</a></p>{% endfor %}</div>{% endif %}
{% if actions %}<div class="card">{{ actions|safe }}</div>{% endif %}
{% for name, text in logs %}<div class="card"><h2>{{ name }}</h2><pre>{{ text }}</pre></div>{% endfor %}
"""

BOARD = """
<h1>Editorial board</h1>
<p class="muted">Changes here rebuild <code>pages/editorial-board.html</code>. Nothing is public until you push.</p>
<p><a class="btn" href="/admin/board/new">+ Add a member</a> <a class="btn grey" href="/pages/editorial-board.html" target="_blank">Preview page</a>
<form class="inline" method="post" action="/admin/publish-site" onsubmit="return confirm('Push the editorial board to the live website?')"><input type="hidden" name="msg" value="Update editorial board"><button type="submit">Push live</button></form></p>
{% for role, members in groups %}{% if members %}
<div class="card"><h2>{{ role }}</h2>
<table><tbody>{% for m in members %}<tr><td><b>{{ m.name }}</b> {% if not m.visible %}<span class="badge b-inactive">Hidden</span>{% endif %}<br>
<span>{{ m.affiliation }}</span><br><span class="muted">{{ m.details }}</span></td>
<td style="white-space:nowrap;text-align:right">
<form class="inline" method="post" action="/admin/board/{{ m.id }}/move"><input type="hidden" name="dir" value="up"><button class="small grey" type="submit" title="Move up">&uarr;</button></form>
<form class="inline" method="post" action="/admin/board/{{ m.id }}/move"><input type="hidden" name="dir" value="down"><button class="small grey" type="submit" title="Move down">&darr;</button></form>
<form class="inline" method="post" action="/admin/board/{{ m.id }}/toggle"><button class="small grey" type="submit">{{ 'Hide' if m.visible else 'Show' }}</button></form>
<a class="btn small" href="/admin/board/{{ m.id }}">Edit</a>
<form class="inline" method="post" action="/admin/board/{{ m.id }}/delete" onsubmit="return confirm('Delete {{ m.name|e }} from the board?')"><button class="small red" type="submit">Delete</button></form></td></tr>{% endfor %}</tbody></table></div>
{% endif %}{% endfor %}
<div class="card"><h2>Page text</h2>
<form method="post" action="/admin/board/text"><label>Introduction (top of the page)</label><textarea name="intro" style="min-height:80px">{{ intro }}</textarea>
<label>"Editorial Development" note (bottom of the page)</label><textarea name="development_note" style="min-height:80px">{{ development_note }}</textarea>
<p style="margin-top:.8rem"><button type="submit">Save text</button></p></form></div>
"""

BOARD_FORM = """
<p><a href="/admin/board">&larr; Editorial board</a></p>
<h1>{{ 'Edit member' if m.id else 'Add a member' }}</h1>
<form class="card" method="post" action="/admin/board/save">
<input type="hidden" name="id" value="{{ m.id }}">
<label>Name (as it should appear, with title) *</label><input name="name" value="{{ m.name }}" required>
<label>Role *</label><select name="role">{% for r in roles %}<option {{ 'selected' if r==m.role }}>{{ r }}</option>{% endfor %}</select>
<label>Position and institution *</label><input name="affiliation" value="{{ m.affiliation }}" placeholder="Professor, Department of ..., University, Country" required>
<label>Short details (experience, research interests)</label><textarea name="details" style="min-height:90px">{{ m.details }}</textarea>
<label>Profile link (optional, makes the name a link)</label><input name="profile_url" value="{{ m.profile_url }}" placeholder="https://...">
<label style="display:flex;gap:.5rem;align-items:center;font-weight:400"><input type="checkbox" name="visible" value="yes" style="width:auto" {{ 'checked' if m.visible }}> Show on the public page</label>
<p style="margin-top:1rem"><button type="submit">Save member</button></p></form>
"""


# ================================================================ routes: dashboard
@app.route("/admin")
def home():
    d = load()
    arts = d["articles"]
    ctx = dict(arts=arts, issn=d["journal"].get("issn", ""), samples=any(a.get("sample") for a in arts),
               changes=unpublished_changes(), api_error="", d=None)
    try:
        if sheet_api.configured():
            data = get_data(force=True)
            subs, today = data["sublist"], data["today"]
            ctx["d"] = data
            ctx["c"] = dict(new=len([s for s in subs if s["status"] == "New"]),
                            under=len([s for s in subs if s["status"] == "Under review"]),
                            done=len([a for a in data["assigns"] if a["status"] == "Completed"]),
                            accepted=len([s for s in subs if s["status"] == "Accepted"]),
                            pending=len([r for r in data["revlist"] if r["status"] == "Pending"]))
            ctx["need_rev"] = [s for s in subs if s["status"] == "New" or (s["status"] == "Under review" and s["n_assigned"] < 2)][:8]
            ctx["overdue"] = [a for a in data["assigns"] if a["overdue"]][:8]
            ctx["decide"] = [s for s in subs if s["status"] == "Under review" and s["n_done"] >= 1 and s["n_done"] == s["n_assigned"]][:8]
            ctx["ready"] = [s for s in subs if s["status"] == "Accepted"][:8]
            ctx["pend"] = [r for r in data["revlist"] if r["status"] == "Pending"][:8]
        else:
            ctx["api_error"] = "tools/.env is missing, so submissions and reviewers are not available."
    except ApiError as e:
        ctx["api_error"] = str(e)
    return page(HOME, **ctx)


# ================================================================ routes: submissions
@app.route("/admin/submissions")
@needs_api
def submissions():
    data = get_data()
    status = request.args.get("status", "")
    rows = [s for s in data["sublist"] if not status or s["status"] == status]
    return page(SUBMISSIONS, rows=rows, status=status, columns_note="")


@app.route("/admin/submissions/<path:key>")
@needs_api
def submission(key):
    data = get_data()
    s = data["subs"].get(key)
    if not s:
        return go("/admin/submissions", err="Submission not found.")
    approved = [r for r in data["revlist"] if r["status"] == "Approved"]
    due = (datetime.date.today() + datetime.timedelta(days=28)).isoformat()
    return page(SUBMISSION, s=s, approved=approved, default_due=due, lists=data["lists"])


@app.route("/admin/submissions/<path:key>/status", methods=["POST"])
def submission_status(key):
    f = request.form
    return act(f"/admin/submissions/{quote(key)}",
               lambda: sheet_api.call("set_manuscript", key=key, status=f.get("status", ""), notes=f.get("notes", "")),
               "Status saved.")


@app.route("/admin/submissions/<path:key>/assign", methods=["POST"])
def submission_assign(key):
    f = request.form
    return act(f"/admin/submissions/{quote(key)}",
               lambda: sheet_api.call("assign", key=key, reviewer_id=f.get("reviewer_id", ""), due_on=f.get("due_on", "")),
               "Reviewer assigned.")


# ================================================================ routes: reviewers
@app.route("/admin/reviewers")
@needs_api
def reviewers():
    data = get_data()
    status = request.args.get("status", "")
    rows = [r for r in data["revlist"] if not status or r["status"] == status]
    rows.sort(key=lambda r: (r["status"] != "Pending", r["name"].lower()))
    return page(REVIEWERS, rows=rows, status=status)


BLANK_REVIEWER = dict(id="", name="", email="", phone="", institution="", designation="", expertise="",
                      profile_url="", status="Approved", notes="", assignments=[])


@app.route("/admin/reviewers/new")
@needs_api
def reviewer_new():
    return page(REVIEWER_FORM, r=BLANK_REVIEWER, lists={"reviewer": ["Pending", "Approved", "Declined", "Inactive"]})


@app.route("/admin/reviewers/<rid>")
@needs_api
def reviewer_edit(rid):
    data = get_data()
    r = data["revs"].get(rid)
    if not r:
        return go("/admin/reviewers", err="Reviewer not found.")
    return page(REVIEWER_FORM, r=r, lists=data["lists"])


@app.route("/admin/reviewers/save", methods=["POST"])
def reviewer_save():
    f = request.form
    rid = f.get("id", "")
    fields = {k: f.get(k, "") for k in ("name", "email", "phone", "institution", "designation", "expertise",
                                        "profile_url", "status", "notes")}
    back = f"/admin/reviewers/{rid}" if rid else "/admin/reviewers/new"
    try:
        new_id = sheet_api.call("reviewer_save", id=rid, **fields)
    except ApiError as e:
        return go(back, err=str(e))
    return go("/admin/reviewers", msg=f"Reviewer {new_id} saved.")


@app.route("/admin/reviewers/<rid>/status", methods=["POST"])
def reviewer_status(rid):
    return act("/admin/reviewers",
               lambda: sheet_api.call("reviewer_status", id=rid, status=request.form.get("status", "")),
               f"{rid} updated.")


@app.route("/admin/reviewers/<rid>/delete", methods=["POST"])
def reviewer_delete(rid):
    try:
        sheet_api.call("reviewer_delete", id=rid)
    except ApiError as e:
        return go(f"/admin/reviewers/{rid}", err=str(e))
    return go("/admin/reviewers", msg="Reviewer deleted.")


# ================================================================ routes: review tracker
@app.route("/admin/reviews")
@needs_api
def reviews():
    data = get_data()
    f = request.args.get("f", "")
    keep = {"": lambda a: True,
            "open": lambda a: a["status"] in ("Invited", "Agreed"),
            "overdue": lambda a: a["overdue"],
            "completed": lambda a: a["status"] == "Completed",
            "comments": lambda a: a["has_comments"],
            "declined": lambda a: a["status"] == "Declined"}.get(f, lambda a: True)
    rows = sorted([a for a in data["assigns"] if keep(a)], key=lambda a: a["assigned_on"], reverse=True)
    return page(REVIEWS, rows=rows, f=f)


@app.route("/admin/assignments/<aid>", methods=["GET", "POST"])
def assignment(aid):
    if request.method == "POST":
        f = request.form
        try:
            sheet_api.call("assignment_update", id=aid, status=f.get("status", ""),
                           recommendation=f.get("recommendation", ""), due_on=f.get("due_on", ""),
                           comments=f.get("comments", ""))
        except ApiError as e:
            return go(f"/admin/assignments/{aid}", err=str(e))
        return go(f"/admin/assignments/{aid}", msg="Saved.")
    try:
        data = get_data()
    except ApiError as e:
        return page(API_PROBLEM, error=str(e), configured=sheet_api.configured())
    a = next((x for x in data["assigns"] if x["id"] == aid), None)
    if not a:
        return go("/admin/reviews", err="Assignment not found.")
    return page(ASSIGNMENT, a=a, lists=data["lists"])


@app.route("/admin/assignments/<aid>/delete", methods=["POST"])
def assignment_delete(aid):
    try:
        data = get_data()
        a = next((x for x in data["assigns"] if x["id"] == aid), None)
        back = f"/admin/submissions/{quote(a['paper']['key'])}" if a else "/admin/reviews"
        sheet_api.call("assignment_delete", id=aid)
    except ApiError as e:
        return go(f"/admin/assignments/{aid}", err=str(e))
    return go(back, msg="Assignment removed.")


# ================================================================ routes: issue an article
def blank_form():
    d = load()
    s = suggest(d)
    v = dict(article_type=TYPES[0], title="", abstract="", keywords="", received="", accepted="", doi="",
             submission_key="", **s)
    return v, [dict(given="", surname="", affiliation="", orcid="")]


def submissions_for_form():
    """Dropdown data. Never blocks the form if Google is unreachable."""
    if not sheet_api.configured():
        return {}, ""
    try:
        data = get_data()
    except ApiError as e:
        return {}, str(e)
    order = {"Accepted": 0, "Under review": 1, "Revision requested": 2, "New": 3, "Rejected": 4, "Published": 5}
    out = {}
    for s in sorted(data["sublist"], key=lambda s: (order.get(s["status"], 9), s["title"])):
        out[s["key"]] = dict(ref=s["ref"], title=s["title"], name=s["name"], institution=s["institution"],
                             date=s["date"], accepted_on=s["accepted_on"], status=s["status"])
    return out, ""


@app.route("/admin/new")
def new():
    v, authors = blank_form()
    subs, subs_error = submissions_for_form()
    pre = request.args.get("from", "")
    return page(FORM, v=v, authors=authors, types=TYPES, errors=[], subs=subs, subs_error=subs_error,
                preselect=pre if pre in subs else "")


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

    sub_key = g("submission_key")
    if errors:
        v = dict(article_type=g("article_type"), title=title, abstract=abstract, keywords=g("keywords"),
                 received=g("received"), accepted=g("accepted"), published=g("published"),
                 volume=g("volume"), issue=g("issue"), id=aid, article_number=anum, doi=doi, submission_key=sub_key)
        subs, subs_error = submissions_for_form()
        return page(FORM, v=v, authors=authors_in or [dict(given="", surname="", affiliation="", orcid="")],
                    types=TYPES, errors=errors, subs=subs, subs_error=subs_error, preselect="")

    folder = ROOT / "articles" / aid
    folder.mkdir(parents=True, exist_ok=True)
    pdf_name = f"{aid}.pdf"
    (folder / pdf_name).write_bytes(data)
    backup(DATA_FILE)
    d["articles"].append({
        "id": aid, "article_type": g("article_type"), "title": title, "authors": authors,
        "received": rec.isoformat(), "accepted": acc.isoformat(), "published": pub.isoformat(),
        "volume": volume, "issue": issue_no, "article_number": anum, "abstract": abstract,
        "keywords": keywords, "pdf": pdf_name, "doi": doi, "sample": False, "noindex": False})
    save(d)
    warns = []
    if sub_key:
        try:
            sheet_api.call("mark_issued", key=sub_key, article_id=aid)
        except ApiError as e:
            warns.append(f"The article was saved, but the submission could not be marked Published in the tracker: {e}")
    c1, c2, o1, o2 = build_and_check()
    logs = [("Build", o1), ("Checks", o2)]
    actions = f"""
      <form method="post" action="/admin/publish" style="display:inline"><input type="hidden" name="id" value="{aid}">
       <button type="submit" onclick="return confirm('Publish this article on the live website now?')">Publish live (git commit + push)</button></form>
      <form method="post" action="/admin/undo" style="display:inline;margin-left:.6rem"><input type="hidden" name="id" value="{aid}">
       <button class="red" type="submit" onclick="return confirm('Undo and delete this article?')">Undo this article</button></form>
      <p class="hint" style="margin-top:.8rem">You can also undo later from the <a href="/admin/articles">Published</a> page, as long as you have not pushed.</p>"""
    if c1 == 0 and c2 == 0:
        return page(RESULT, title="Article saved and checked", ok="All checks passed. Review the pages below, then publish.",
                    err="", warns=warns, links=[(f"/articles/{aid}/", "Open the article page"), ("/pages/issues.html", "Open the Issues page"),
                                                (f"/articles/{aid}/{pdf_name}", "Open the PDF")], actions=actions, logs=logs)
    return page(RESULT, title="Saved, but the checks found problems", ok="",
                err="Do not publish yet. Read the Checks log below. You can undo and try again with corrected details.",
                warns=warns, links=[(f"/articles/{aid}/", "Open the article page")], actions=actions, logs=logs)


# ================================================================ routes: published list, undo, publish
@app.route("/admin/articles")
def articles():
    d = load()
    live = pushed_ids()
    arts = []
    for a in d["articles"]:
        a = dict(a)
        a["live"] = bool(live) and a["id"] in live
        arts.append(a)
    return page(ARTICLES, arts=arts)


@app.route("/admin/undo", methods=["POST"])
def undo():
    aid = request.form.get("id", "")
    d = load()
    found = re.fullmatch(r"[a-z0-9-]+", aid) and any(a["id"] == aid for a in d["articles"])
    if not found:
        return go("/admin/articles", err="That article was not found, so nothing was changed.")
    live = pushed_ids()
    was_live = bool(live) and aid in live
    backup(DATA_FILE)
    d["articles"] = [a for a in d["articles"] if a["id"] != aid]
    save(d)
    shutil.rmtree(ROOT / "articles" / aid, ignore_errors=True)
    build_and_check()
    warns = []
    try:
        if sheet_api.configured():
            sheet_api.call("unissue", article_id=aid)
    except ApiError as e:
        warns.append(f"The article was removed, but the tracker could not be reset to Accepted: {e}")
    if was_live:
        actions = ('<form method="post" action="/admin/publish-site"><input type="hidden" name="msg" value="Withdraw article ' + aid + '">'
                   '<button type="submit" onclick="return confirm(\'Push the removal to the live website?\')">Push the removal live</button></form>')
        return page(RESULT, title="Article withdrawn locally", ok="Removed on this machine. It stays on the live site until you push.",
                    err="", warns=warns, links=[], actions=actions, logs=[])
    if warns:
        return go("/admin/articles", err=warns[0])
    return go("/admin/articles", msg="Undone. The article was never pushed, so the live site was not touched.")


@app.route("/admin/publish", methods=["POST"])
def publish():
    aid = request.form.get("id", "")
    return do_publish(f"Publish article {aid}")


@app.route("/admin/publish-site", methods=["POST"])
def publish_site():
    return do_publish(request.form.get("msg", "Update site") or "Update site")


def do_publish(message):
    paths = [p for p in ("data/articles.json", "data/board.json", "articles", "pages", "assets", "tools", "apps-script",
                         "sitemap.xml", "robots.txt", "index.html", ".gitignore") if (ROOT / p).exists()]
    logs = []
    c, o = run(["git", "add", "-A", "--"] + paths)
    logs.append(("git add", o or "done"))
    c, o = run(["git", "commit", "-m", message])
    logs.append(("git commit", o))
    if c != 0 and "nothing to commit" not in o:
        return page(RESULT, title="Commit failed", ok="", err="The commit did not work. Read the log below.",
                    warns=[], links=[], actions="", logs=logs)
    c, o = run(["git", "push"])
    logs.append(("git push", o or "done"))
    if c != 0:
        return page(RESULT, title="Push failed", ok="", err="The files were committed but not pushed. Read the log, or run  git push  in the terminal.",
                    warns=[], links=[], actions="", logs=logs)
    return page(RESULT, title="Published", ok="Pushed to GitHub. GitHub Pages updates the live site in a minute or two.",
                err="", warns=[], links=[("https://mavis-journal.org/pages/issues.html", "Open the live Issues page")],
                actions="", logs=logs)


@app.route("/admin/issn", methods=["POST"])
def issn():
    v = request.form.get("issn", "").strip().upper()
    if v and not re.fullmatch(r"\d{4}-\d{3}[\dX]", v):
        return go("/admin", err="ISSN must look like 1234-5678 (not saved).")
    d = load()
    backup(DATA_FILE)
    d["journal"]["issn"] = v
    save(d)
    build_only()
    return go("/admin", msg="ISSN saved and site rebuilt.")


@app.route("/admin/remove-sample", methods=["POST"])
def remove_sample():
    d = load()
    backup(DATA_FILE)
    for a in d["articles"]:
        if a.get("sample"):
            shutil.rmtree(ROOT / "articles" / a["id"], ignore_errors=True)
    d["articles"] = [a for a in d["articles"] if not a.get("sample")]
    save(d)
    build_only()
    return go("/admin", msg="Sample article removed and the site rebuilt.")


# ================================================================ routes: editorial board
def board_groups(b):
    return [(role, [m for m in b["members"] if m["role"] == role]) for role in BOARD_ROLES]


@app.route("/admin/board")
def board():
    b = load_board()
    return page(BOARD, groups=board_groups(b), intro=b.get("intro", ""), development_note=b.get("development_note", ""))


@app.route("/admin/board/new")
def board_new():
    m = dict(id="", name="", role=BOARD_ROLES[3], affiliation="", details="", profile_url="", visible=True)
    return page(BOARD_FORM, m=m, roles=BOARD_ROLES)


@app.route("/admin/board/<mid>")
def board_edit(mid):
    m = next((x for x in load_board()["members"] if x["id"] == mid), None)
    if not m:
        return go("/admin/board", err="Member not found.")
    return page(BOARD_FORM, m=m, roles=BOARD_ROLES)


def board_changed(msg):
    c, o = build_only()
    if c != 0:
        return go("/admin/board", err="Saved, but the page build failed: " + o[-300:])
    return go("/admin/board", msg=msg)


@app.route("/admin/board/save", methods=["POST"])
def board_save():
    f = request.form
    g = lambda k: f.get(k, "").strip()
    mid = g("id")
    m = dict(name=g("name"), role=g("role"), affiliation=g("affiliation"), details=g("details"),
             profile_url=g("profile_url"), visible=f.get("visible") == "yes")
    errs = []
    if not m["name"]:
        errs.append("Name is required.")
    if m["role"] not in BOARD_ROLES:
        errs.append("Choose a role.")
    if not m["affiliation"]:
        errs.append("Position and institution is required.")
    if m["profile_url"] and not re.match(r"https?://", m["profile_url"]):
        errs.append("Profile link must start with http:// or https://")
    if errs:
        return go(f"/admin/board/{mid}" if mid else "/admin/board/new", err=" ".join(errs))
    b = load_board()
    backup(BOARD_FILE)
    if mid:
        for i, x in enumerate(b["members"]):
            if x["id"] == mid:
                b["members"][i] = dict(m, id=mid)
                break
        else:
            return go("/admin/board", err="Member not found.")
        note = "Member updated."
    else:
        n = 1 + max([int(re.sub(r"\D", "", x["id"]) or 0) for x in b["members"]] + [0])
        b["members"].append(dict(m, id=f"m-{n:03d}"))
        note = "Member added."
    save_board(b)
    return board_changed(note + " Preview it, then push live.")


@app.route("/admin/board/<mid>/delete", methods=["POST"])
def board_delete(mid):
    b = load_board()
    backup(BOARD_FILE)
    b["members"] = [x for x in b["members"] if x["id"] != mid]
    save_board(b)
    return board_changed("Member deleted. Push live to update the website.")


@app.route("/admin/board/<mid>/toggle", methods=["POST"])
def board_toggle(mid):
    b = load_board()
    backup(BOARD_FILE)
    for x in b["members"]:
        if x["id"] == mid:
            x["visible"] = not x.get("visible", True)
    save_board(b)
    return board_changed("Visibility changed.")


@app.route("/admin/board/<mid>/move", methods=["POST"])
def board_move(mid):
    b = load_board()
    mem = b["members"]
    idx = next((i for i, x in enumerate(mem) if x["id"] == mid), None)
    if idx is None:
        return go("/admin/board", err="Member not found.")
    step = -1 if request.form.get("dir") == "up" else 1
    j = idx + step
    while 0 <= j < len(mem) and mem[j]["role"] != mem[idx]["role"]:
        j += step
    if 0 <= j < len(mem):
        backup(BOARD_FILE)
        mem[idx], mem[j] = mem[j], mem[idx]
        save_board(b)
        return board_changed("Order changed.")
    return go("/admin/board")


@app.route("/admin/board/text", methods=["POST"])
def board_text():
    b = load_board()
    backup(BOARD_FILE)
    b["intro"] = request.form.get("intro", "").strip()
    b["development_note"] = request.form.get("development_note", "").strip()
    save_board(b)
    return board_changed("Page text saved.")


# ================================================================ preview of the site itself
@app.route("/", defaults={"p": ""})
@app.route("/<path:p>")
def site(p):
    if p.split("/")[0] in (".git", "tools", "data", "apps-script"):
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
    print("\nMaVis admin is running.  Open the forwarded port 8000 and go to  /admin")
    print("Google Sheet connection:", "configured" if sheet_api.configured() else "NOT configured (see tools/.env.example)", "\n")
    app.run(host="127.0.0.1", port=8000, debug=False)