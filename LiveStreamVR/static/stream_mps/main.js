// ====== CONFIG DE APP/ENDPOINTS ======
const APP = 'stream_mps';
// Siempre inserta la barra entre app y path
const api = (p) => `/api/${APP}/${String(p || '').replace(/^\/+/, '')}`;

// -------- refs --------
const resetBtn    = document.getElementById('resetBtn');
const heroVideo   = document.getElementById('heroVideo');
const pilotsEl    = document.getElementById('pilots');
const clockEl     = document.getElementById('clock');
const countdownEl = document.getElementById('countdown'); // global

// Panel rotativo
const tilesTitle = document.getElementById('tilesTitle');
const tilesGrid  = document.getElementById('tiles');
const dots       = document.getElementById('dots');

// Orden y etiquetas
const ORDER = ["Butaca VR", "Cockpit", "Formula VR"];
let carouselIx = 0;

// Íconos por categoría (rutas absolutas y sin espacios en nombres)
const ICONS = {
  "Butaca VR": "/static/stream_mps/icons/Butaca.svg",
  "Cockpit":   "/static/stream_mps/icons/Cockpit.svg",
  "Formula VR":"/static/stream_mps/icons/Formula VR.svg"
};

// IDs fijos por categoría (ajústalos a tus simuladores reales)
const FIXED_SLOTS = {
  "Butaca VR": [
    "SRC Butaca 1",
    "SRC Butaca Shaker",
    "SRC Butaca 2"
  ],
  "Cockpit": [
    "SF Cockpit 02",
    "AMR Cockpit 03",
    "RB Cockpit 04",
    "SF Cockpit 05"
  ],
  "Formula VR": [
    "SF Formula VR 01"
  ]
};

// ------- utilidades cortas -------
const keyId = s => String(s || "").trim().toLowerCase();
const fmt   = s => (s === null || s === undefined || s === "") ? "-" : s;

function fmtMMSSFromMs(ms) {
  const sec = Math.max(0, Math.floor(ms / 1000));
  const mm = String(Math.floor(sec / 60)).padStart(2, '0');
  const ss = String(sec % 60).padStart(2, '0');
  return `${mm}:${ss}`;
}

// crea un índice { idNormalizado -> filaState }
function indexLiveById(rows) {
  const map = {};
  (rows || []).forEach(r => {
    const id = r?.id ?? r?.nombre ?? r?.simulador;
    const k = keyId(id);
    if (k) map[k] = r;
  });
  return map;
}

function countLive(rows) {
  const ids = new Set();
  (rows || []).forEach(r => {
    const id = String(r?.id ?? r?.nombre ?? r?.simulador ?? '').trim();
    if (id) ids.add(id);
  });
  return ids.size;
}

// -------- fetch JSON --------
async function getJSON(url) {
  const res = await fetch(url, { cache: 'no-store' });
  if (!res.ok) throw new Error(res.statusText);
  return res.json();
}

// -------- reloj --------
function tickClock() {
  const d = new Date();
  const hh = String(d.getHours()).padStart(2, '0');
  const mm = String(d.getMinutes()).padStart(2, '0');
  const ss = String(d.getSeconds()).padStart(2, '0');
  if (clockEl) clockEl.textContent = `${hh}:${mm}:${ss}`;
}
tickClock();
setInterval(tickClock, 1000);

// -------- data live + records + pista --------
let stateRows = [];
let recordsAll = { "Butaca VR": [], "Cockpit": [], "Formula VR": [] };
let currentTrackText = "-";

// -------- countdown GLOBAL (20 min) --------
const COUNTDOWN_MS = 20 * 60 * 1000;
let countdownEnd = null;
let countdownTickId = null;

function loadCountdownFromStorage() {
  const v = localStorage.getItem('lt_countdown_end');
  if (v) {
    const t = Number(v);
    if (Number.isFinite(t) && t > Date.now()) {
      countdownEnd = t;
      ensureCountdownTicking();
      renderCountdown();
      return;
    }
    localStorage.removeItem('lt_countdown_end');
  }
  countdownEnd = null;
  renderCountdown();
}
function saveCountdownToStorage() {
  if (countdownEnd) localStorage.setItem('lt_countdown_end', String(countdownEnd));
  else localStorage.removeItem('lt_countdown_end');
}
function renderCountdown() {
  if (!countdownEl) return;
  if (!countdownEnd) {
    countdownEl.textContent = fmtMMSSFromMs(COUNTDOWN_MS);
    countdownEl.classList.remove('warn', 'danger');
    return;
  }
  const rem = countdownEnd - Date.now();
  const sec = Math.max(0, Math.floor(rem / 1000));
  countdownEl.textContent = fmtMMSSFromMs(rem);
  countdownEl.classList.remove('warn', 'danger');
  if (sec <= 30) countdownEl.classList.add('danger');
  else if (sec <= 120) countdownEl.classList.add('warn');
}
function ensureCountdownTicking() {
  if (countdownTickId) return;
  countdownTickId = setInterval(async () => {
    if (!countdownEnd) {
      clearInterval(countdownTickId);
      countdownTickId = null;
      return;
    }
    if (Date.now() >= countdownEnd) {
      try { await fetch(api('reset'), { method: 'POST' }); } catch (_) { }
      countdownEnd = null;
      saveCountdownToStorage();
      renderCountdown();
      if (typeof refreshAll === 'function') refreshAll();
      return;
    }
    renderCountdown();
  }, 1000);
}
function armCountdownIfNeeded(hasLive) {
  if (hasLive && !countdownEnd) {
    countdownEnd = Date.now() + COUNTDOWN_MS;
    saveCountdownToStorage();
    ensureCountdownTicking();
    renderCountdown();
  }
}
loadCountdownFromStorage();

// ========= temporizadores POR TARJETA =========
const CARD_MS = 20 * 60 * 1000;
const cardTimers = new Map(); // idKey -> { end:number, it:number }

const lsKeyFor = id => `lt_card_end_${keyId(id)}`;
const getCardEnd = id => {
  const raw = localStorage.getItem(lsKeyFor(id));
  const t = Number(raw);
  return Number.isFinite(t) ? t : null;
};
const setCardEnd = (id, end) => {
  if (end) localStorage.setItem(lsKeyFor(id), String(end));
  else localStorage.removeItem(lsKeyFor(id));
};

function paintTimerForId(idKey, end) {
  const nodes = document.querySelectorAll(`.timer[data-timer-id="${idKey}"]`);
  const rem = end - Date.now();
  const sec = Math.max(0, Math.floor(rem / 1000));
  nodes.forEach(n => {
    n.textContent = fmtMMSSFromMs(rem);
    n.classList.remove('warn', 'danger');
    if (sec <= 30) n.classList.add('danger');
    else if (sec <= 120) n.classList.add('warn');
  });
}

let resettingOnce = false;

function stopCardTimer(id) {
  const k = keyId(id);
  const rec = cardTimers.get(k);
  if (rec?.it) clearInterval(rec.it);
  cardTimers.delete(k);
  setCardEnd(id, null);
}

function startCardTimer(id) {
  const k = keyId(id);
  let rec = cardTimers.get(k);

  if (!rec) {
    let end = getCardEnd(id);
    if (!end || end <= Date.now()) {
      end = Date.now() + CARD_MS;
      setCardEnd(id, end);
    }
    const it = setInterval(async () => {
      const now = Date.now();
      if (now >= end) {
        clearInterval(it);
        cardTimers.delete(k);
        setCardEnd(id, null);
        if (!resettingOnce) {
          resettingOnce = true;
          try { await fetch(api('reset'), { method: 'POST' }); } catch (_) { }
          setTimeout(() => { resettingOnce = false; }, 2000);
        }
        return;
      }
      paintTimerForId(k, end);
    }, 1000);
    rec = { end, it };
    cardTimers.set(k, rec);
  }
  paintTimerForId(k, rec.end);
}

// -------- refresco general --------
async function refreshAll() {
  try {
    const [state, recs, track] = await Promise.all([
      getJSON(api('state')),
      getJSON(api('records/all')),
      getJSON(api('track'))
    ]);

    stateRows = Array.isArray(state) ? state : [];
    recordsAll = {
      "Butaca VR": recs["Butaca VR"] || recs["Butacas"] || [],
      "Cockpit":   recs["Cockpit"]   || recs["Cocpit"]  || [],
      "Formula VR":recs["Formula VR"]|| recs["F1 VR"]   || []
    };

    currentTrackText = (track && (track.display || track.pista || track.layout))
      ? (track.display || track.pista || track.layout)
      : "-";

    const liveCount = countLive(stateRows);
    if (pilotsEl) pilotsEl.textContent = `Pilotos en pista: ${liveCount}`;

    armCountdownIfNeeded(liveCount > 0);

    renderTiles();
    renderTop3Tables();
  } catch (e) {
    // opcional: console.error(e);
  }
}
refreshAll();
setInterval(refreshAll, 1000);

// -------- tiles --------
function renderTiles() {
  const cat = ORDER[carouselIx];
  tilesTitle.textContent = cat.toUpperCase();
  tilesGrid.classList.remove('cockpit', 'f1vr');
  if (cat === "Cockpit")   tilesGrid.classList.add('cockpit');
  if (cat === "Formula VR")tilesGrid.classList.add('f1vr');

  const fixed = FIXED_SLOTS[cat] || [];
  const byId  = indexLiveById(stateRows);
  const iconSrc = ICONS[cat] || "/static/stream_mps/icons/Default.svg";

  tilesGrid.innerHTML = '';

  fixed.forEach(id => {
    const row    = byId[keyId(id)];
    const active = !!row;
    const name   = id;
    const track  = row?.pista || row?.track || "-";
    const best   = row?.mejor_vuelta || "-";

    const idKey = keyId(id);

    const el = document.createElement('div');
    el.className = 'tile' + (active ? '' : ' off');
    el.innerHTML = `
      <img class="tile-icon" src="${iconSrc}" alt="">
      <div class="name">${fmt(name)}</div>
      <div class="track">${fmt(track)}</div>
      <div class="best">${fmt(best)}</div>
      <div class="label">Mejor vuelta</div>
      <div class="timer" data-timer-id="${idKey}">${fmtMMSSFromMs(CARD_MS)}</div>
      <div class="label">Aprox</div>
    `;
    tilesGrid.appendChild(el);

    if (active) startCardTimer(id);
    else        stopCardTimer(id);
  });

  // dots activos
  [...dots.querySelectorAll('.dot')].forEach((b, i) => {
    b.classList.toggle('active', i === carouselIx);
  });
}

// -------- rotación --------
let rotTimer = setInterval(nextCat, 15000);
function nextCat() {
  carouselIx = (carouselIx + 1) % ORDER.length;
  renderTiles();
}
dots.addEventListener('click', e => {
  const i = e.target?.dataset?.i;
  if (typeof i === 'undefined') return;
  carouselIx = Number(i);
  renderTiles();
  clearInterval(rotTimer);
  rotTimer = setInterval(nextCat, 15000);
});

// -------- tablas top3 --------
function renderTop3Tables() {
  const map = {
    "Butaca VR": document.getElementById('t-butaca'),
    "Cockpit":   document.getElementById('t-cockpit'),
    "Formula VR":document.getElementById('t-formula')
  };
  for (const cat of ORDER) {
    const body = map[cat];
    if (!body) continue;
    body.innerHTML = '';
    const rows = (recordsAll[cat] || []).slice(0, 3);
    if (!rows.length) {
      const tr = document.createElement('tr');
      tr.innerHTML = `<td colspan="3" style="color:#7b8a9a">Sin tiempos aún</td>`;
      body.appendChild(tr);
      continue;
    }
    rows.forEach(r => {
      const pistaPretty = (r.pista || "").replace(/^ks_/, '').replace(/_/g, ' ').replace(/--/g, '—');
      const tr = document.createElement('tr');
      tr.innerHTML = `
        <td>${fmt(r.nombre)}</td>
        <td>${fmt(r.mejor_vuelta)}</td>
        <td>${fmt(pistaPretty)}</td>
      `;
      body.appendChild(tr);
    });
  }
}

// -------- reset manual --------
if (resetBtn) {
  resetBtn.addEventListener('click', async () => {
    try { await fetch(api('reset'), { method: 'POST' }); }
    finally { refreshAll(); }
  });
}

// -------- video playlist --------
let playlist = [];
let px = 0;
async function loadPlaylist() {
  try {
    const data = await getJSON(api('videos/list'));   // ← endpoint correcto
    playlist = data.videos || [];
    px = 0;
    if (!playlist.length) {
      heroVideo?.removeAttribute('src');
      return;
    }
    playCurrent();
  } catch (_) {}
}
function playCurrent() {
  if (!playlist.length || !heroVideo) return;
  heroVideo.src = playlist[px];
  heroVideo.load();
  heroVideo.play().catch(() => { });
}
function nextVideo() {
  if (!playlist.length) return;
  px = (px + 1) % playlist.length;
  playCurrent();
}
if (heroVideo) {
  heroVideo.addEventListener('ended', nextVideo);
  heroVideo.addEventListener('loadeddata', () => heroVideo.play().catch(() => { }));
}

// -------- sonido --------
function enableSoundOnce() {
  try {
    if (heroVideo) {
      heroVideo.muted = false;
      heroVideo.volume = 1;
      heroVideo.play().catch(() => { });
    }
  } catch {}
  document.removeEventListener('click', enableSoundOnce);
  document.removeEventListener('touchstart', enableSoundOnce);
  document.removeEventListener('pointerdown', enableSoundOnce);
  document.removeEventListener('keydown', keyHandler);
}
function keyHandler(e) {
  if (e.code === 'Space' || e.code === 'Enter') enableSoundOnce();
}
document.addEventListener('click',      enableSoundOnce, { once: true });
document.addEventListener('touchstart', enableSoundOnce, { once: true, passive: true });
document.addEventListener('pointerdown',enableSoundOnce, { once: true });
document.addEventListener('keydown',    keyHandler,      { once: true });

// ====== TOPBAR: reset + menú ======
(function setupTopbar() {
  const resetLogo = document.getElementById('resetLogo');
  const menuToggle = document.getElementById('menuToggle');
  const appMenu = document.getElementById('appMenu');

  // Reset con logo izquierdo
  if (resetLogo) {
    resetLogo.style.cursor = 'pointer';
    resetLogo.addEventListener('click', async () => {
      try { await fetch(api('reset'), { method: 'POST' }); }
      catch (_) {}
      if (typeof refreshAll === 'function') refreshAll();
      if (typeof loadData   === 'function') loadData();
    });
  }

  // Menú con logo derecho
  function closeMenu()  { appMenu?.classList.add('hidden'); }
  function toggleMenu() { appMenu?.classList.toggle('hidden'); }

  if (menuToggle && appMenu) {
    menuToggle.style.cursor = 'pointer';
    menuToggle.addEventListener('click', (e) => {
      e.stopPropagation();
      toggleMenu();
    });
    document.addEventListener('click', (e) => {
      if (!appMenu.contains(e.target) && e.target !== menuToggle) closeMenu();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') closeMenu();
    });
  }
})();

// -------- boot --------
loadPlaylist();
const yEl = document.getElementById('year');
if (yEl) yEl.textContent = new Date().getFullYear();
