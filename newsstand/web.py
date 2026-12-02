"""Weboberfläche und kleine JSON-Schnittstelle."""
import hmac
import os
import time
from collections import defaultdict, deque
from datetime import timedelta
from urllib.parse import urlparse

from flask import Flask, abort, g, jsonify, redirect, render_template, request, send_from_directory, session, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from . import db

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or os.urandom(32),
    PERMANENT_SESSION_LIFETIME=timedelta(days=180),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "1") == "1",
)
PASSWORD = os.environ.get("NEWS_PASSWORD", "")
OPEN_PATHS = {"/login", "/healthz", "/static/style.css", "/static/manifest.webmanifest", "/static/icon.svg"}
_failed = defaultdict(deque)  # IP → Zeitpunkte fehlgeschlagener Anmeldungen


def con():
    if "con" not in g:
        g.con = db.connect()
    return g.con


@app.teardown_appcontext
def _close(exc):
    c = g.pop("con", None)
    if c:
        c.close()


@app.after_request
def _headers(resp):
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
        "frame-ancestors 'none'; form-action 'self'"
    )
    return resp


@app.before_request
def _guard():
    if request.path in OPEN_PATHS:
        return None
    if not session.get("ok"):
        if request.path.startswith("/api/"):
            return jsonify(error="Bitte neu anmelden"), 401
        return redirect(url_for("login"))
    # Schreibende Aufrufe nur von der eigenen Seite (Schutz gegen fremde Formulare)
    if request.method in ("POST", "DELETE") and request.headers.get("X-Newsstand") != "1":
        abort(403)
    return None


@app.route("/healthz")
def healthz():
    con().execute("SELECT 1")
    return "ok"


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        ip = request.remote_addr or "?"
        q = _failed[ip]
        while q and q[0] < time.time() - 900:
            q.popleft()
        if len(q) >= 5:
            error = "Zu viele Versuche. Bitte in 15 Minuten noch einmal."
        elif PASSWORD and hmac.compare_digest(request.form.get("password", "").encode(), PASSWORD.encode()):
            session.clear()
            session.permanent = True
            session["ok"] = True
            q.clear()
            return redirect(url_for("index"))
        else:
            q.append(time.time())
            error = "Passwort stimmt nicht." if PASSWORD else "Auf dem Server ist noch kein Passwort eingerichtet."
    return render_template("login.html", error=error), (401 if error else 200)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify(ok=True)


def _version():
    try:
        with open(os.path.join(os.path.dirname(__file__), "VERSION")) as f:
            return f.read().strip()
    except OSError:
        return ""


@app.route("/")
def index():
    return render_template("index.html", version=_version())


@app.route("/img/<path:name>")
def image(name):
    resp = send_from_directory(db.image_dir(), name, max_age=31536000)
    return resp


# ---------------------------------------------------------------- API

def _item(r):
    return {
        "id": r["id"], "sourceId": r["source_id"], "url": r["url"], "title": r["title"],
        "excerpt": r["excerpt"], "published": r["published"], "foundAt": r["found_at"],
        "image": f"/img/{r['image']}" if r["image"] else None,
        "seen": bool(r["seen"]), "seenAt": r["seen_at"],
    }


ARCHIVE_SHOWN = 20  # je Quelle: 5 kleine Kacheln, 5 Mini-Kacheln, 10 Zeilen
ORDER = "COALESCE(published, substr(found_at,1,10)) DESC, id DESC"


@app.route("/api/state")
def state():
    c = con()
    sources = [dict(id=s["id"], name=s["name"], url=s["url"], lastChecked=s["last_checked"],
                    lastError=s["last_error"], addedAt=s["added_at"])
               for s in c.execute("SELECT * FROM sources ORDER BY name COLLATE NOCASE, url")]
    unread = c.execute(f"SELECT * FROM items WHERE seen=0 ORDER BY {ORDER}")
    read = c.execute(
        f"SELECT * FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY source_id ORDER BY {ORDER}) AS rn "
        f"FROM items WHERE seen=1) WHERE rn <= ? ORDER BY source_id, rn", (ARCHIVE_SHOWN,))
    counts = {r[0]: r[1] for r in c.execute("SELECT source_id, COUNT(*) FROM items WHERE seen=1 GROUP BY source_id")}
    return jsonify(
        sources=sources,
        items=[_item(r) for r in unread] + [_item(r) for r in read],
        readCounts=counts,
        readTotal=sum(counts.values()),
        lastRun=db.get_meta(c, "last_run"),
        running=bool(db.get_meta(c, "running")) or bool(db.get_meta(c, "check_requested")),
    )


@app.route("/api/archive")
def archive():
    """Ältere gelesene Beiträge einer Quelle, seitenweise (für „Weitere anzeigen“)."""
    source = request.args.get("source", type=int)
    offset = max(0, request.args.get("offset", default=ARCHIVE_SHOWN, type=int))
    rows = con().execute(f"SELECT * FROM items WHERE seen=1 AND source_id=? ORDER BY {ORDER} LIMIT 50 OFFSET ?",
                         (source, offset))
    return jsonify(items=[_item(r) for r in rows])


@app.route("/api/items/<int:item_id>/seen", methods=["POST"])
def mark(item_id):
    seen = bool((request.get_json(silent=True) or {}).get("seen", True))
    c = con()
    c.execute("UPDATE items SET seen=?, seen_at=? WHERE id=?", (int(seen), db.now() if seen else None, item_id))
    c.commit()
    return jsonify(ok=True)


@app.route("/api/items/seen-all", methods=["POST"])
def mark_all():
    c = con()
    c.execute("UPDATE items SET seen=1, seen_at=? WHERE seen=0", (db.now(),))
    c.commit()
    return jsonify(ok=True)


@app.route("/api/sources", methods=["POST"])
def add_source():
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    name = (data.get("name") or "").strip()[:80]
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return jsonify(error="Bitte eine vollständige Adresse mit https:// eingeben."), 400
    c = con()
    try:
        c.execute("INSERT INTO sources(name, url, added_at) VALUES(?,?,?)", (name, url, db.now()))
    except Exception:
        return jsonify(error="Diese Quelle ist schon drin."), 400
    db.set_meta(c, "check_requested", db.now())
    return jsonify(ok=True)


@app.route("/api/sources/<int:source_id>", methods=["DELETE"])
def delete_source(source_id):
    c = con()
    for r in c.execute("SELECT image FROM items WHERE source_id=? AND image IS NOT NULL", (source_id,)):
        try:
            os.remove(os.path.join(db.image_dir(), r["image"]))
        except OSError:
            pass
    c.execute("DELETE FROM sources WHERE id=?", (source_id,))
    c.commit()
    return jsonify(ok=True)


@app.route("/api/check", methods=["POST"])
def check_now():
    db.set_meta(con(), "check_requested", db.now())
    return jsonify(ok=True)
