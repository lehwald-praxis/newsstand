import io
import os

import pytest
from PIL import Image

os.environ.setdefault("NEWS_PASSWORD", "testpasswort123")
os.environ.setdefault("COOKIE_SECURE", "0")

from newsstand import db, fetcher  # noqa: E402

BLOG = "https://beispiel-blog.de/blog/"

BLOG_HTML = """
<html><head><title>Blog</title></head><body>
<nav><a href="/blog/">Blog</a> <a href="/impressum/">Impressum</a></nav>
<article><div class="entry-header post-header"><h2><a href="/tipps/den-koerper-aus-dem-tiefschlaf-holen/">Den Körper aus dem Tiefschlaf holen</a></h2></div>
  <time datetime="2026-11-18T08:00:00+01:00">18. November 2026</time></article>
<article><h2><a href="/ernaehrung/kein-verstaendnis-fuer-biologie/">Kein Verständnis für Biologie</a></h2>
  <time datetime="2026-11-11">11. November 2026</time>
  <a href="/category/ernaehrung/">Ernährung ist das Thema hier</a></article>
<article><h2><a href="https://anderer-shop.de/werbung/">Externe Werbung mit langem Titel</a></h2></article>
<article><h2><a href="/naehrstoffe/wenn-man-die-ki-fragt/">Wenn man die KI nach Mikronährstoffen fragt</a></h2></article>
</body></html>
"""

ARTICLE_HTML = """<html><head>
<meta property="og:image" content="/wp-content/uploads/bild.jpg">
<meta property="og:description" content="Ein kurzer Anriss des Artikels.">
<meta property="article:published_time" content="2026-10-22T10:00:00+00:00">
</head><body><article><p>Text</p></article></body></html>"""


def jpeg(w=1200, h=800):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 100, 30)).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture
def fake_web(monkeypatch):
    pages = {BLOG: ("text/html", BLOG_HTML.encode())}

    def fake_get(url, max_bytes=None, accept=None):
        if url in pages:
            ctype, data = pages[url]
            return url, ctype, data
        if url.endswith("bild.jpg"):
            return url, "image/jpeg", jpeg()
        if "/feed/" in url:
            raise fetcher.FetchError("kein Feed")
        if url.startswith("https://beispiel-blog.de/"):
            return url, "text/html", ARTICLE_HTML.encode()
        raise fetcher.FetchError("unbekannt")

    monkeypatch.setattr(fetcher, "get", fake_get)
    return pages


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    c = db.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def add_source(con, url=BLOG):
    con.execute("INSERT INTO sources(name,url,added_at) VALUES(?,?,?)", ("Test", url, db.now()))
    con.commit()
    return con.execute("SELECT * FROM sources WHERE url=?", (url,)).fetchone()


def test_discover_findet_nur_beitraege(fake_web):
    entries = fetcher.discover(BLOG)
    titles = [e["title"] for e in entries]
    assert titles == ["Den Körper aus dem Tiefschlaf holen", "Kein Verständnis für Biologie",
                      "Wenn man die KI nach Mikronährstoffen fragt"]
    assert entries[0]["published"] == "2026-11-18"
    assert entries[2]["published"] is None


def test_erster_abruf_und_spaetere_neue(fake_web, con, monkeypatch):
    monkeypatch.setattr(fetcher, "FIRST_RUN_NEW", 2)
    src = add_source(con)
    assert fetcher.check_source(con, src) == 2
    rows = con.execute("SELECT title, seen, image, excerpt, published FROM items ORDER BY id").fetchall()
    assert len(rows) == 3
    assert sum(1 for r in rows if not r["seen"]) == 2
    # Bild gespeichert, Kurztext und Datum aus der Artikelseite ergänzt
    assert all(r["image"] for r in rows)
    assert os.path.exists(os.path.join(db.image_dir(), rows[0]["image"]))
    ki = [r for r in rows if r["title"].startswith("Wenn man")][0]
    assert ki["published"] == "2026-10-22" and ki["excerpt"].startswith("Ein kurzer Anriss")

    # Zweiter Lauf: nichts Neues, Gelesen-Status bleibt
    con.execute("UPDATE items SET seen=1")
    con.commit()
    src = con.execute("SELECT * FROM sources").fetchone()
    assert fetcher.check_source(con, src) == 0

    # Neuer Beitrag erscheint als neu
    fake_web[BLOG] = ("text/html", BLOG_HTML.replace(
        "<article>", '<article><h2><a href="/tipps/ganz-neuer-beitrag/">Ein ganz neuer Beitrag heute</a></h2></article><article>', 1).encode())
    assert fetcher.check_source(con, src) == 1
    assert con.execute("SELECT COUNT(*) FROM items WHERE seen=0").fetchone()[0] == 1


def test_fehler_wird_an_quelle_vermerkt(fake_web, con):
    src = add_source(con, "https://gibt-es-nicht.example/")
    assert fetcher.check_source(con, src) == 0
    assert con.execute("SELECT last_error FROM sources").fetchone()[0]


def test_feed_wird_gelesen():
    rss = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>X</title>
    <item><title>Erster Artikel im Feed</title><link>https://b.de/a/erster/</link><pubDate>Wed, 18 Nov 2026 08:00:00 +0000</pubDate></item>
    </channel></rss>"""
    e = fetcher._from_feed(rss, "https://b.de/feed/")
    assert e[0]["title"] == "Erster Artikel im Feed" and e[0]["published"] == "2026-11-18"


def test_interne_adressen_gesperrt():
    for url in ("http://127.0.0.1/", "http://localhost:8000/", "http://10.0.0.5/", "file:///etc/passwd"):
        with pytest.raises(fetcher.FetchError):
            fetcher._check_host(url)


def test_web_login_und_schutz(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    from newsstand import web
    monkeypatch.setattr(web, "PASSWORD", "testpasswort123")
    web._failed.clear()
    c = web.app.test_client()
    assert c.get("/").status_code == 302
    assert c.get("/api/state").status_code == 401
    assert c.get("/healthz").status_code == 200
    assert c.post("/login", data={"password": "falsch"}).status_code == 401
    assert c.post("/login", data={"password": "testpasswort123"}).status_code == 302
    assert c.get("/").status_code == 200
    # Schreiben ohne eigenen Header wird abgelehnt
    assert c.post("/api/check").status_code == 403
    h = {"X-Newsstand": "1"}
    assert c.post("/api/sources", json={"url": "ftp://x"}, headers=h).status_code == 400
    assert c.post("/api/sources", json={"url": BLOG, "name": "Blog"}, headers=h).status_code == 200
    assert c.post("/api/sources", json={"url": BLOG}, headers=h).status_code == 400
    s = c.get("/api/state").get_json()
    assert s["sources"][0]["name"] == "Blog" and s["running"] is True


def test_login_sperre_nach_fehlversuchen(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    from newsstand import web
    monkeypatch.setattr(web, "PASSWORD", "testpasswort123")
    web._failed.clear()
    c = web.app.test_client()
    for _ in range(5):
        c.post("/login", data={"password": "falsch"})
    r = c.post("/login", data={"password": "testpasswort123"})
    assert r.status_code == 401 and "Zu viele" in r.get_data(as_text=True)


def test_wordpress_vorschaubild_wird_durch_original_ersetzt(monkeypatch, con):
    page = b"""<html><head><meta property="og:image" content="https://gm.de/wp-content/uploads/2026/11/Bild-300x100.png"></head>
    <body><article><img src="https://secure.gravatar.com/avatar/abc?s=80"><p>Text</p></article></body></html>"""

    def fake_get(url, max_bytes=None, accept=None):
        if url == "https://gm.de/a/beitrag/":
            return url, "text/html", page
        if url.endswith("Bild-300x100.png"):
            return url, "image/jpeg", jpeg(300, 100)
        if url.endswith("Bild.png"):
            return url, "image/jpeg", jpeg(1200, 800)
        raise fetcher.FetchError("nicht da")

    monkeypatch.setattr(fetcher, "get", fake_get)
    e = fetcher.enrich({"url": "https://gm.de/a/beitrag/"})
    assert e["images"][0].endswith("/Bild.png")
    assert not any("gravatar" in u for u in e["images"])
    assert fetcher.save_image(e["images"], 7) == "7.webp"
    # Nur das kleine Vorschaubild vorhanden → lieber kein Bild als ein verzerrtes
    assert fetcher.save_image(["https://gm.de/wp-content/uploads/2026/11/Bild-300x100.png"], 8) is None


def test_bereichsseite_nimmt_keine_beitraege_von_anderswo(monkeypatch):
    src = "https://felber.example/aktuelles/corona-tagebuch/"
    page = """<html><body>
    <header><nav><a href="/aktuelles/news/">Alle Neuigkeiten aus dem Verein hier</a></nav></header>
    <main>
      <article><h2><a href="/2026/10/09/zum-hinweis-der-landesmedienanstalt/">Zum Hinweis der Landesmedienanstalt</a></h2></article>
      <article><h2><a href="/2026/06/20/solidaritaet-der-corona-realitaet/">Solidarität? Der Corona-Realität ins Auge</a></h2></article>
      <a href="/aktuelles/corona-tagebuch/page/2/">Weitere Einträge auf Seite zwei</a>
    </main>
    <div class="sidebar"><article><h3><a href="/2026/11/30/ganz-anderes-thema/">Ganz anderes Thema im Seitenrand</a></h3></article></div>
    <footer><a href="/impressum/">Impressum der Website</a></footer>
    </body></html>"""
    rss = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>X</title>
    <item><title>Neuer Termin</title><link>https://felber.example/2026/12/01/termin-im-dezember/</link></item>
    <item><title>Zum Hinweis der Landesmedienanstalt</title><link>https://felber.example/2026/10/09/zum-hinweis-der-landesmedienanstalt/</link>
      <pubDate>Fri, 09 Oct 2026 08:00:00 +0000</pubDate><description>Kurzer Anriss aus dem Feed.</description></item>
    </channel></rss>"""

    def fake_get(url, max_bytes=None, accept=None):
        if url == src:
            return url, "text/html", page.encode()
        if url == "https://felber.example/feed/":
            return url, "application/rss+xml", rss
        raise fetcher.FetchError("nicht da")

    monkeypatch.setattr(fetcher, "get", fake_get)
    entries = fetcher.discover(src)
    assert [e["url"].split("/")[-2] for e in entries] == ["zum-hinweis-der-landesmedienanstalt", "solidaritaet-der-corona-realitaet"]
    assert entries[0]["published"] == "2026-10-09" and entries[0]["excerpt"] == "Kurzer Anriss aus dem Feed."
    assert entries[1]["published"] == "2026-06-20"  # Datum aus der Adresse


def test_bilder_werden_nachgeholt(fake_web, con):
    src = add_source(con)
    con.execute("INSERT INTO items(source_id,url,title,found_at) VALUES(?,?,?,?)",
                (src["id"], "https://beispiel-blog.de/tipps/alter-beitrag-ohne-bild/", "Alter Beitrag ohne Bild", db.now()))
    con.commit()
    fetcher.backfill_images(con, src["id"])
    assert con.execute("SELECT image FROM items").fetchone()[0] is not None


def test_archiv_je_quelle_begrenzt_und_nachladbar(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    from newsstand import web
    monkeypatch.setattr(web, "PASSWORD", "testpasswort123")
    web._failed.clear()
    c = db.connect()
    c.execute("INSERT INTO sources(name,url,added_at) VALUES('A','https://a.de/',?)", (db.now(),))
    for n in range(35):
        c.execute("INSERT INTO items(source_id,url,title,published,found_at,seen,seen_at) VALUES(1,?,?,?,?,1,?)",
                  (f"https://a.de/b{n}/", f"Beitrag {n}", f"2026-01-{n % 28 + 1:02d}", db.now(), db.now()))
    c.commit()
    cl = web.app.test_client()
    cl.post("/login", data={"password": "testpasswort123"})
    s = cl.get("/api/state").get_json()
    assert len(s["items"]) == 20 and s["readCounts"]["1"] == 35
    more = cl.get("/api/archive?source=1&offset=20").get_json()["items"]
    assert len(more) == 15
    assert not {i["id"] for i in more} & {i["id"] for i in s["items"]}


def test_alte_bilder_werden_aufgeraeumt(con):
    src = add_source(con)
    open(os.path.join(db.image_dir(), "1.webp"), "wb").write(b"x")
    con.execute("INSERT INTO items(id,source_id,url,title,found_at,seen,seen_at,image) VALUES(1,?,?,?,?,1,'2025-01-01T00:00:00+00:00','1.webp')",
                (src["id"], "https://beispiel-blog.de/x/alt/", "Alt", db.now()))
    con.commit()
    assert fetcher.prune_images(con) == 1
    assert con.execute("SELECT image FROM items").fetchone()[0] is None
    assert not os.path.exists(os.path.join(db.image_dir(), "1.webp"))
