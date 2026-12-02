"""Quellen abrufen, neue Beiträge erkennen, Artikelbilder holen."""
import io
import ipaddress
import logging
import os
import re
import socket
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse, urlunparse

import feedparser
import requests
from bs4 import BeautifulSoup
from PIL import Image

from . import db

log = logging.getLogger("newsstand")

UA = "Mozilla/5.0 (compatible; Newsstand/1.0; privater Leser)"
TIMEOUT = 20
MAX_PAGE = 5 * 1024 * 1024
MAX_IMAGE = 10 * 1024 * 1024
FIRST_RUN_NEW = int(os.environ.get("FIRST_RUN_NEW", "5"))
MAX_ENTRIES = 40

# Links, die keine Beiträge sind
SKIP_PATH = re.compile(
    r"/(category|kategorie|tag|tags|schlagwort|author|autor|page|seite|feed|wp-admin|wp-login|wp-content|"
    r"impressum|datenschutz|kontakt|privacy|login|suche|search|cart|warenkorb|account)(/|$)",
    re.I,
)


class FetchError(Exception):
    pass


# ---------------------------------------------------------------- Netzwerk

def _check_host(url):
    """Nur öffentliche Adressen abrufen (keine internen Server/Container)."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise FetchError("Adresse muss mit http:// oder https:// beginnen")
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80))
    except socket.gaierror:
        raise FetchError("Adresse nicht gefunden")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise FetchError("Interne Adressen werden nicht abgerufen")


def get(url, max_bytes=MAX_PAGE, accept=None):
    """GET mit Prüfung jeder Weiterleitung. Gibt (final_url, content_type, bytes) zurück."""
    headers = {"User-Agent": UA, "Accept-Language": "de,en;q=0.7"}
    if accept:
        headers["Accept"] = accept
    for _ in range(6):
        _check_host(url)
        try:
            r = requests.get(url, headers=headers, timeout=TIMEOUT, stream=True, allow_redirects=False)
        except requests.RequestException as e:
            raise FetchError(f"nicht erreichbar ({e.__class__.__name__})")
        if r.is_redirect or r.status_code in (301, 302, 303, 307, 308):
            loc = r.headers.get("Location")
            r.close()
            if not loc:
                raise FetchError("Weiterleitung ohne Ziel")
            url = urljoin(url, loc)
            continue
        if r.status_code >= 400:
            r.close()
            raise FetchError(f"Server antwortet mit Fehler {r.status_code}")
        data = b""
        for chunk in r.iter_content(65536):
            data += chunk
            if len(data) > max_bytes:
                r.close()
                raise FetchError("Antwort zu groß")
        return url, r.headers.get("Content-Type", ""), data
    raise FetchError("zu viele Weiterleitungen")


# ---------------------------------------------------------------- Hilfen

def norm_url(url):
    p = urlparse(url)
    path = p.path or "/"
    return urlunparse((p.scheme.lower(), p.netloc.lower(), path, "", p.query, ""))


def _same_site(a, b):
    ha, hb = urlparse(a).hostname or "", urlparse(b).hostname or ""
    strip = lambda h: h[4:] if h.startswith("www.") else h
    return strip(ha) == strip(hb)


def _iso_date(value):
    """Beliebige Datumsangabe → 'YYYY-MM-DD' oder None."""
    if not value:
        return None
    if hasattr(value, "tm_year"):
        return f"{value.tm_year:04d}-{value.tm_mon:02d}-{value.tm_mday:02d}"
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(value))
    if m:
        return "-".join(m.groups())
    m = re.search(r"(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4})", str(value))
    if m:
        d, mo, y = m.groups()
        return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"
    return None


def _clean(text, limit=None):
    text = re.sub(r"\s+", " ", text or "").strip()
    if limit and len(text) > limit:
        text = text[: limit - 1].rsplit(" ", 1)[0] + "…"
    return text


# ---------------------------------------------------------------- Beiträge finden

def _from_feed(data, base):
    feed = feedparser.parse(data)
    if feed.bozo and not feed.entries:
        return []
    out = []
    for e in feed.entries[:MAX_ENTRIES]:
        link = e.get("link")
        title = _clean(e.get("title"))
        if not link or not title:
            continue
        image = None
        for m in e.get("media_content", []) + e.get("media_thumbnail", []):
            if m.get("url"):
                image = m["url"]
                break
        summary = BeautifulSoup(e.get("summary", ""), "html.parser").get_text(" ")
        out.append({
            "url": urljoin(base, link),
            "title": title,
            "published": _iso_date(e.get("published_parsed") or e.get("updated_parsed")),
            "excerpt": _clean(summary, 220),
            "image": image,
        })
    return out


def _from_html(html, base):
    soup = BeautifulSoup(html, "html.parser")
    base_path = urlparse(base).path.rstrip("/")
    seen, out = set(), []

    containers = soup.find_all("article") or soup.find_all(["h1", "h2", "h3", "h4"])
    for box in containers:
        a = None
        for h in box.find_all(["h1", "h2", "h3", "h4"]) if box.name == "article" else []:
            a = h.find("a", href=True)
            if a:
                break
        if a is None:
            a = box.find("a", href=True) if box.name != "a" else box
        if a is None:
            continue
        url = norm_url(urljoin(base, a["href"]))
        path = urlparse(url).path.rstrip("/")
        title = _clean(a.get_text(" ")) or _clean(box.get_text(" "), 160)
        if (not _same_site(url, base) or path in ("", base_path) or SKIP_PATH.search(path)
                or len(title) < 12 or url in seen):
            continue
        seen.add(url)
        t = box.find("time") if box.name == "article" else None
        out.append({
            "url": url,
            "title": _clean(title, 200),
            "published": _iso_date(t.get("datetime") or t.get_text()) if t else None,
            "excerpt": "",
            "image": None,
        })
        if len(out) >= MAX_ENTRIES:
            break
    return out


def find_feed_links(html, base):
    soup = BeautifulSoup(html, "html.parser")
    links = []
    for l in soup.find_all("link", rel=True, href=True):
        rel = " ".join(l["rel"]) if isinstance(l["rel"], list) else l["rel"]
        if "alternate" in rel and re.search(r"(rss|atom)", l.get("type", ""), re.I):
            if "comments" not in l["href"]:
                links.append(urljoin(base, l["href"]))
    return links


def discover(source_url):
    """Liste der aktuell auf der Quelle sichtbaren Beiträge (neueste zuerst, soweit bekannt)."""
    final, ctype, data = get(source_url)
    if "xml" in ctype or data.lstrip()[:5] in (b"<?xml", b"<rss ", b"<feed"):
        entries = _from_feed(data, final)
        if entries:
            return entries
    html = data.decode("utf-8", errors="replace")
    entries = _from_html(html, final)

    # Ein Feed liefert meist sauberere Titel und Daten – wenn vorhanden und passend, bevorzugen.
    candidates = find_feed_links(html, final)
    p = urlparse(final)
    candidates.append(urljoin(final, "feed/"))
    candidates.append(f"{p.scheme}://{p.netloc}/feed/")
    for feed_url in dict.fromkeys(candidates):
        try:
            _, _, fdata = get(feed_url, accept="application/rss+xml, application/atom+xml, application/xml")
        except FetchError:
            continue
        feed_entries = [e for e in _from_feed(fdata, feed_url) if _same_site(e["url"], final)]
        if not feed_entries:
            continue
        if not entries:
            return feed_entries
        html_urls = {e["url"] for e in entries}
        if any(norm_url(e["url"]) in html_urls for e in feed_entries):
            return [dict(e, url=norm_url(e["url"])) for e in feed_entries]
    return entries


# ---------------------------------------------------------------- Artikel anreichern

def enrich(entry):
    """Artikelseite lesen: Bild, Datum, Kurztext (Fehler werden ignoriert)."""
    try:
        final, _, data = get(entry["url"])
    except FetchError:
        return entry
    soup = BeautifulSoup(data.decode("utf-8", errors="replace"), "html.parser")

    def meta(*names):
        for n in names:
            tag = soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n})
            if tag and tag.get("content"):
                return tag["content"].strip()
        return None

    if not entry.get("image"):
        img = meta("og:image", "og:image:url", "twitter:image")
        if not img:
            body = soup.find("article") or soup
            first = body.find("img", src=True)
            img = first["src"] if first else None
        if img:
            entry["image"] = urljoin(final, img)
    if not entry.get("published"):
        entry["published"] = _iso_date(meta("article:published_time", "og:updated_time", "date"))
        if not entry["published"]:
            t = soup.find("time")
            if t:
                entry["published"] = _iso_date(t.get("datetime") or t.get_text())
    if not entry.get("excerpt"):
        entry["excerpt"] = _clean(meta("og:description", "description"), 220)
    return entry


def save_image(url, item_id):
    """Bild laden, auf 800×500 zuschneiden, als WebP speichern. Gibt Dateinamen oder None."""
    try:
        _, ctype, data = get(url, max_bytes=MAX_IMAGE, accept="image/*")
        im = Image.open(io.BytesIO(data))
        im.draft("RGB", (1600, 1000))
        im = im.convert("RGB")
    except Exception as e:  # kaputte oder fehlende Bilder sind kein Fehler der Quelle
        log.info("Bild %s nicht übernommen: %s", url, e)
        return None
    w, h = im.size
    if w < 200 or h < 120:
        return None
    target = 800 / 500
    if w / h > target:
        nw = int(h * target)
        im = im.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
    else:
        nh = int(w / target)
        im = im.crop((0, (h - nh) // 3, w, (h - nh) // 3 + nh))
    im = im.resize((800, 500), Image.LANCZOS)
    name = f"{item_id}.webp"
    im.save(os.path.join(db.image_dir(), name), "WEBP", quality=78, method=4)
    return name


# ---------------------------------------------------------------- Prüflauf

def check_source(con, source):
    """Eine Quelle prüfen. Gibt die Zahl neuer (ungelesener) Beiträge zurück."""
    first_run = source["last_checked"] is None and not con.execute(
        "SELECT 1 FROM items WHERE source_id=?", (source["id"],)).fetchone()
    try:
        entries = discover(source["url"])
    except FetchError as e:
        con.execute("UPDATE sources SET last_checked=?, last_error=? WHERE id=?", (db.now(), str(e), source["id"]))
        con.commit()
        return 0
    if not entries:
        con.execute("UPDATE sources SET last_checked=?, last_error=? WHERE id=?",
                    (db.now(), "Keine Beiträge auf der Seite erkannt", source["id"]))
        con.commit()
        return 0

    known = {r["url"] for r in con.execute("SELECT url FROM items WHERE source_id=?", (source["id"],))}
    fresh = [e for e in entries if norm_url(e["url"]) not in known]
    # Neueste zuerst (ohne Datum: Reihenfolge der Seite)
    fresh.sort(key=lambda e: e.get("published") or "", reverse=True)

    new_count = 0
    for i, e in enumerate(fresh):
        e = enrich(e)
        unread = (not first_run) or i < FIRST_RUN_NEW
        ts = db.now()
        cur = con.execute(
            "INSERT OR IGNORE INTO items(source_id, url, title, excerpt, published, found_at, seen, seen_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (source["id"], norm_url(e["url"]), e["title"], e.get("excerpt") or "", e.get("published"),
             ts, 0 if unread else 1, None if unread else ts),
        )
        con.commit()
        if cur.rowcount and e.get("image"):
            name = save_image(e["image"], cur.lastrowid)
            if name:
                con.execute("UPDATE items SET image=? WHERE id=?", (name, cur.lastrowid))
                con.commit()
        new_count += 1 if (cur.rowcount and unread) else 0

    con.execute("UPDATE sources SET last_checked=?, last_error=NULL WHERE id=?", (db.now(), source["id"]))
    con.commit()
    return new_count


def check_all(con):
    total = 0
    for s in con.execute("SELECT * FROM sources ORDER BY id").fetchall():
        try:
            total += check_source(con, s)
        except Exception as e:  # eine kaputte Quelle darf den Lauf nicht stoppen
            log.exception("Quelle %s", s["url"])
            con.execute("UPDATE sources SET last_checked=?, last_error=? WHERE id=?",
                        (db.now(), f"unerwarteter Fehler: {e.__class__.__name__}", s["id"]))
            con.commit()
    db.set_meta(con, "last_run", db.now())
    return total
