// Newsstand – Oberfläche. Alle Daten vom Server sind Text, nie HTML: immer über esc().
{
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const safeUrl = u => /^https?:\/\//i.test(String(u || '')) ? String(u) : '#';
const safeImg = u => /^\/img\/[\w.-]+$/.test(String(u || '')) ? u : null;
let st = {sources: [], items: [], readTotal: 0, readCounts: {}, lastRun: null, running: false}, loaded = false, pendingDel = null, poll = null;
const standalone = (window.matchMedia && matchMedia('(display-mode: standalone)').matches) || navigator.standalone === true;
let extra = {}; // per „Weitere anzeigen“ nachgeladene ältere Beiträge je Quelle

const api = async (path, method = 'GET', body) => {
  const r = await fetch(path, {method, headers: {'X-Newsstand': '1', 'Content-Type': 'application/json'},
    body: body ? JSON.stringify(body) : undefined, credentials: 'same-origin'});
  if (r.status === 401) { location.href = '/login'; throw new Error('login'); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || 'Fehler');
  return data;
};

const fmtDate = s => { const d = new Date(s); return isNaN(d) ? '' : d.toLocaleDateString('de-DE', {day: 'numeric', month: 'short', year: 'numeric'}); };
const ago = s => { const d = new Date(s); if (isNaN(d)) return ''; const n = Math.floor((Date.now() - d) / 864e5); return n <= 0 ? 'heute' : n === 1 ? 'gestern' : 'vor ' + n + ' Tagen'; };
const when = s => { const d = new Date(s); return isNaN(d) ? '' : ago(s) + ', ' + d.toLocaleTimeString('de-DE', {hour: '2-digit', minute: '2-digit'}) + ' Uhr'; };
const host = u => { try { return new URL(u).hostname.replace(/^www\./, ''); } catch (e) { return u; } };
const srcName = id => { const s = st.sources.find(x => x.id === id); return s ? (s.name || host(s.url)) : ''; };
const hash = s => { let h = 2166136261; for (const c of String(s)) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return h >>> 0; };
const rubric = u => { try { const p = new URL(u).pathname.split('/').filter(Boolean); return p.length > 1 && !/^\d+$/.test(p[0]) ? p[0] : ''; } catch (e) { return ''; } };
const nice = r => ({ernaehrung: 'Ernährung', praevention: 'Prävention', naehrstoffe: 'Nährstoffe', tipps: 'Tipps'}[r] || (r ? r.charAt(0).toUpperCase() + r.slice(1).replace(/-/g, ' ') : ''));
const PAL = {tipps: ['#EE7000', '#7a2e00'], ernaehrung: ['#5f8f3e', '#1f3a17'], praevention: ['#1f7a86', '#0d2f3a'], naehrstoffe: ['#c9971c', '#5a3c06']};

// Ersatz-Cover, wenn ein Beitrag kein Bild hat
function cover(it) {
  const r = rubric(it.url), h = hash(it.title || it.url);
  const [a, b] = PAL[r] || [`hsl(${h % 360} 45% 42%)`, `hsl(${(h % 360 + 30) % 360} 50% 16%)`];
  const R = n => ((h >>> n) % 1000) / 1000, id = 'g' + it.id;
  const cs = [[60 + R(1) * 220, 40 + R(3) * 120, 70 + R(5) * 60], [160 + R(7) * 200, R(9) * 200, 40 + R(11) * 70], [R(13) * 400, 100 + R(15) * 150, 20 + R(17) * 40]];
  const wy = 110 + R(19) * 60, amp = 12 + R(21) * 18;
  return `<svg viewBox="0 0 400 250" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
  <defs><linearGradient id="${id}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${a}"/><stop offset="1" stop-color="${b}"/></linearGradient>
  <radialGradient id="${id}r" cx=".3" cy=".3" r=".8"><stop offset="0" stop-color="#fff" stop-opacity=".35"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient></defs>
  <rect width="400" height="250" fill="url(#${id})"/>
  ${cs.map(([x, y, s], i) => `<circle cx="${x.toFixed(0)}" cy="${y.toFixed(0)}" r="${s.toFixed(0)}" fill="url(#${id}r)" opacity="${(.5 + i * .15).toFixed(2)}"/>`).join('')}
  <path d="M-10 ${wy} C 90 ${wy - amp * 2}, 180 ${wy + amp * 2}, 280 ${wy} S 420 ${wy - amp}, 420 ${wy}" fill="none" stroke="#fff" stroke-opacity=".28" stroke-width="1.5"/>
  <path d="M-10 ${wy + 16} C 100 ${wy + 16 - amp}, 200 ${wy + 16 + amp * 2}, 300 ${wy + 16} S 420 ${wy + 16 - amp * 2}, 420 ${wy + 16}" fill="none" stroke="#fff" stroke-opacity=".16" stroke-width="1"/>
  <text x="20" y="232" fill="#fff" fill-opacity=".9" font-family="system-ui,sans-serif" font-weight="700" font-size="15">${esc(nice(r) || srcName(it.sourceId))}</text></svg>`;
}

function tile(it, seen) {
  const u = esc(safeUrl(it.url)), i = esc(it.id), img = safeImg(it.image);
  const pic = img ? `<img src="${esc(img)}" alt="" loading="lazy">` : cover(it);
  return `<article class="tile${seen ? ' seen' : ''}">
    <a class="cov" href="${u}" target="_blank" rel="noopener noreferrer" data-open="${i}" tabindex="-1">${pic}${seen ? '' : '<span class="new">Neu</span>'}</a>
    <div class="bd"><div class="kick">${seen ? '' : `<span class="src-name">${esc(srcName(it.sourceId))}</span>`}${it.published ? (seen ? '' : ' · ') + esc(fmtDate(it.published)) : ''}</div>
      <a class="t" href="${u}" target="_blank" rel="noopener noreferrer" data-open="${i}">${esc(it.title)}</a>
      ${it.excerpt && !seen ? `<p class="ex">${esc(it.excerpt)}</p>` : ''}
      <div class="meta">${seen ? 'gelesen ' + esc(ago(it.seenAt)) : '<b>entdeckt ' + esc(ago(it.foundAt)) + '</b>'}</div>
      <div class="act">${seen ? `<button class="link" data-unread="${i}">wieder neu</button>` : `<button data-seen="${i}">Gelesen ✓</button>`}</div></div>
  </article>`;
}

function render() {
  const unread = st.items.filter(i => !i.seen), read = st.items.filter(i => i.seen);
  $('count').innerHTML = loaded ? `${unread.length}<small>${unread.length === 1 ? 'neuer Beitrag' : 'neue Beiträge'}</small>` : '';
  $('last').textContent = st.running ? 'Prüfe gerade …' : st.lastRun ? 'Zuletzt geprüft: ' + when(st.lastRun) : (loaded ? 'Noch nicht geprüft' : 'Lade …');
  $('checkBtn').disabled = st.running;
  $('checkBtn').textContent = st.running ? 'Prüfe …' : 'Jetzt prüfen';
  if (loaded) {
    $('news').innerHTML = unread.length
      ? `<div class="lab"><span>Neu für dich</span>${unread.length > 1 ? '<button class="link" data-allseen="1">Alle gelesen</button>' : ''}</div><div class="grid">${unread.map(i => tile(i, false)).join('')}</div>`
      : `<div class="lab">Neu für dich</div><div class="empty"><strong>Alles gelesen.</strong>${st.sources.length} ${st.sources.length === 1 ? 'Quelle wird' : 'Quellen werden'} beobachtet.</div>`;
  }
  const bad = st.sources.filter(s => s.lastError);
  $('warn').hidden = !bad.length;
  $('warn').innerHTML = bad.length ? `<strong>${bad.length === 1 ? 'Eine Quelle hat ein Problem' : bad.length + ' Quellen haben ein Problem'}</strong>
    <ul>${bad.map(s => `<li>${esc(s.name || host(s.url))}: ${esc(s.lastError)}</li>`).join('')}</ul>
    <button class="link" data-opensrc="1">Quellen ansehen</button>` : '';
  $('archSum').textContent = `Gelesen (${st.readTotal})`;
  const groups = {};
  read.forEach(i => (groups[i.sourceId] ??= []).push(i));
  Object.entries(extra).forEach(([sid, list]) => { groups[sid] = (groups[sid] || []).concat(list); });
  $('archList').innerHTML = read.length
    ? Object.entries(groups).sort((a, b) => srcName(+a[0]).localeCompare(srcName(+b[0]), 'de')).map(([sid, list]) => {
        const total = (st.readCounts || {})[sid] || list.length, more = total - list.length;
        const line = i => `<li><span class="ld">${esc(fmtDate(i.published || i.foundAt))}</span>
          <a href="${esc(safeUrl(i.url))}" target="_blank" rel="noopener noreferrer">${esc(i.title)}</a>
          <button class="link" data-unread="${esc(i.id)}" title="wieder als neu markieren">wieder neu</button></li>`;
        return `<section class="agroup"><h3><span class="src-name">${esc(srcName(+sid) || 'Entfernte Quelle')}</span> <small>${total}</small></h3>
          ${list.length ? `<div class="grid small">${list.slice(0, 5).map(i => tile(i, true)).join('')}</div>` : ''}
          ${list.length > 5 ? `<div class="grid mini">${list.slice(5, 10).map(i => tile(i, true)).join('')}</div>` : ''}
          ${list.length > 10 ? `<ul class="lines">${list.slice(10).map(line).join('')}</ul>` : ''}
          ${more > 0 ? `<button class="link" data-more="${esc(sid)}">Weitere ${more} anzeigen</button>` : ''}
        </section>`;
      }).join('')
    : '<p class="note">Noch nichts gelesen.</p>';
  $('srcList').innerHTML = st.sources.length ? st.sources.map(s => `<div class="src"><div><strong>${esc(s.name || host(s.url))}</strong><div class="u">${esc(s.url)}</div>
    <div class="st ${s.lastError ? 'err' : ''}">${s.lastError ? 'Problem beim Abruf: ' + esc(s.lastError) : s.lastChecked ? 'abgerufen ' + esc(when(s.lastChecked)) : 'wartet auf ersten Abruf'}</div></div>
    <div><button class="link" data-del="${esc(s.id)}">${pendingDel === s.id ? 'Wirklich entfernen?' : 'Entfernen'}</button></div></div>`).join('') : '<p class="note">Noch keine Quellen – unten eine hinzufügen.</p>';
}

async function load() {
  try {
    st = await api('/api/state');
    loaded = true;
    render();
    if (st.running && !poll) poll = setInterval(load, 4000);
    if (!st.running && poll) { clearInterval(poll); poll = null; }
  } catch (e) {
    if (e.message !== 'login') $('last').textContent = 'Server gerade nicht erreichbar.';
  }
}

async function setSeen(id, seen) {
  const fromExtra = Object.values(extra).flat().find(i => String(i.id) === String(id));
  if (fromExtra && !seen) { await api(`/api/items/${encodeURIComponent(id)}/seen`, 'POST', {seen}).catch(() => {}); extra = {}; load(); return; }
  const it = st.items.find(i => String(i.id) === String(id));
  if (!it || it.seen === seen) return;
  it.seen = seen; it.seenAt = new Date().toISOString();
  if (seen) st.readTotal++; else st.readTotal--;
  render();
  try { await api(`/api/items/${encodeURIComponent(id)}/seen`, 'POST', {seen}); } catch (e) {}
  load();
}

document.addEventListener('click', async e => {
  const t = e.target.closest('[data-seen],[data-unread],[data-allseen],[data-open],[data-del],[data-opensrc],[data-more]');
  if (!t) return;
  if (t.dataset.more) {
    const sid = t.dataset.more, shown = st.items.filter(i => i.seen && String(i.sourceId) === sid).length + (extra[sid] || []).length;
    t.disabled = true;
    try { const r = await api(`/api/archive?source=${encodeURIComponent(sid)}&offset=${shown}`); extra[sid] = (extra[sid] || []).concat(r.items); } catch (err) {}
    render(); return;
  }
  if (t.dataset.opensrc) { $('srcBox').open = true; $('srcBox').scrollIntoView({behavior: 'smooth'}); return; }
  if (t.dataset.open) {
    // Als Dock-App (Safari „Zum Dock hinzufügen“) den Artikel möglichst im App-Fenster öffnen
    if (standalone && t.href && t.href !== '#') { e.preventDefault(); window.open(t.href, '_blank'); }
    setSeen(t.dataset.open, true); return;
  }
  if (t.dataset.seen) { const row = t.closest('.tile'); row && row.classList.add('out'); setTimeout(() => setSeen(t.dataset.seen, true), 200); return; }
  if (t.dataset.unread) { setSeen(t.dataset.unread, false); return; }
  if (t.dataset.allseen) { await api('/api/items/seen-all', 'POST').catch(() => {}); load(); return; }
  if (t.dataset.del) {
    const id = Number(t.dataset.del);
    if (pendingDel !== id) { pendingDel = id; render(); return; }
    pendingDel = null;
    try { await api(`/api/sources/${id}`, 'DELETE'); } catch (err) { $('formMsg').textContent = 'Entfernen hat nicht geklappt.'; }
    load();
  }
});

$('checkBtn').addEventListener('click', async () => {
  st.running = true; render();
  await api('/api/check', 'POST').catch(() => {});
  if (!poll) poll = setInterval(load, 4000);
});

$('addForm').addEventListener('submit', async e => {
  e.preventDefault();
  try {
    await api('/api/sources', 'POST', {url: $('fUrl').value.trim(), name: $('fName').value.trim()});
    $('fUrl').value = ''; $('fName').value = '';
    $('formMsg').textContent = 'Gespeichert – wird gleich abgerufen.';
    st.running = true; render();
    if (!poll) poll = setInterval(load, 4000);
    load();
  } catch (err) { $('formMsg').textContent = err.message; }
});

$('logout').addEventListener('click', async () => { await api('/logout', 'POST').catch(() => {}); location.href = '/login'; });

document.addEventListener('visibilitychange', () => { if (!document.hidden) load(); });
load();
}
