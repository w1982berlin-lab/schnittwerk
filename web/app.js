'use strict';
/* SchnittWerk – Oberfläche (Schritt 1: Grundgerüst)
 * Medienverwaltung, Vorschau, Zeitleiste mit Spuren, Bearbeitung, Autosave.
 */

const $ = (s) => document.querySelector(s);
const el = (tag, cls, html) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (html != null) e.innerHTML = html;
  return e;
};
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const uid = () => Math.random().toString(36).slice(2, 10);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// ------------------------------------------------------------ Zustand
const S = {
  project: null,
  media: [],
  mediaById: {},
  selected: null,        // Clip-ID
  time: 0,
  playing: false,
  pps: 37,               // Pixel pro Sekunde (Zoom)
  snap: true,
  undo: [],
  redo: [],
  saveTimer: null,
  saving: false,
  dragMedia: null,
};

// ------------------------------------------------------------ Hilfen
async function api(method, url, body) {
  const res = await fetch(url, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail || msg; } catch { /* egal */ }
    const err = new Error(msg);
    err.status = res.status;
    throw err;
  }
  return res.json();
}

let toastTimer;
function toast(msg, isError = false) {
  const t = $('#toast');
  t.textContent = msg;
  t.className = 'toast show' + (isError ? ' error' : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.className = 'toast'), isError ? 5000 : 2200);
}

function fmtTime(sec, withFrac = true) {
  sec = Math.max(0, sec || 0);
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = Math.floor(sec % 60);
  const f = Math.floor((sec % 1) * 100);
  const p = (n) => String(n).padStart(2, '0');
  return `${p(h)}:${p(m)}:${p(s)}` + (withFrac ? `.${p(f)}` : '');
}
function fmtShort(sec) {
  if (!sec) return '';
  const m = Math.floor(sec / 60), s = Math.round(sec % 60);
  return m ? `${m}:${String(s).padStart(2, '0')} min` : `${(Math.round(sec * 10) / 10)} s`;
}

const tracks = () => S.project.tracks;
const trackOf = (clipId) => tracks().find((t) => t.clips.some((c) => c.id === clipId));
const clipById = (id) => { for (const t of tracks()) { const c = t.clips.find((x) => x.id === id); if (c) return c; } return null; };
const clipEnd = (c) => c.start + c.dur;
const clipKind = (c) => (c.mediaId ? (S.mediaById[c.mediaId]?.kind || 'missing') : 'text');
const projectDuration = () => !S.project ? 0 : tracks().reduce((m, t) => t.clips.reduce((mm, c) => Math.max(mm, clipEnd(c)), m), 0);
const frame = () => 1 / (S.project?.fps || 30);
const trackAccepts = (track, kind) =>
  (track.kind === 'video' && (kind === 'video' || kind === 'image')) ||
  (track.kind === 'audio' && kind === 'audio') ||
  (track.kind === 'text' && kind === 'text');

// ------------------------------------------------------------ Verlauf (Rückgängig)
const snapshot = () => JSON.stringify(S.project.tracks);
function pushUndo(snap) {
  S.undo.push(snap ?? snapshot());
  if (S.undo.length > 200) S.undo.shift();
  S.redo = [];
  updateUndoButtons();
}
function undo() {
  if (!S.undo.length) return;
  S.redo.push(snapshot());
  S.project.tracks = JSON.parse(S.undo.pop());
  afterChange();
}
function redo() {
  if (!S.redo.length) return;
  S.undo.push(snapshot());
  S.project.tracks = JSON.parse(S.redo.pop());
  afterChange();
}
function updateUndoButtons() {
  $('#btnUndo').disabled = !S.undo.length;
  $('#btnRedo').disabled = !S.redo.length;
}
/** Nach jeder Änderung: neu zeichnen, Vorschau anpassen, speichern. */
function afterChange({ props = true } = {}) {
  if (S.selected && !clipById(S.selected)) S.selected = null;
  renderTimeline();
  if (props) renderProps();
  syncPreview(true);
  updateTimecode();
  updateUndoButtons();
  scheduleSave();
}

// ------------------------------------------------------------ Speichern
function scheduleSave() {
  $('#saveState').textContent = 'Nicht gespeichert …';
  clearTimeout(S.saveTimer);
  S.saveTimer = setTimeout(saveNow, 700);
}
async function saveNow() {
  clearTimeout(S.saveTimer);
  S.saveTimer = null;
  if (!S.project) return;
  try {
    const r = await api('PUT', `/api/projects/${S.project.id}`, S.project);
    S.project.version = r.version;
    $('#saveState').textContent = 'Gespeichert ✓';
  } catch (e) {
    if (e.status === 409) {                 // das Team hat inzwischen geschnitten → dessen Stand laden
      toast('🔄 Das Team hat den Schnitt geändert – neuer Stand geladen.');
      await openProject(S.project.id);
      return;
    }
    $('#saveState').textContent = 'Speichern fehlgeschlagen!';
    toast('Speichern fehlgeschlagen: ' + e.message, true);
  }
}

// Änderungen vom Team (Rohschnitt, Untertitel, Musik …) automatisch übernehmen
setInterval(async () => {
  if (!S.project || S.saveTimer || S.playing || document.querySelector('.dragging')) return;
  try {
    const v = await api('GET', `/api/projects/${S.project.id}/version`);
    if (v.version > (S.project.version || 0) && !S.saveTimer && !S.playing) {
      await openProject(S.project.id);
      if (typeof loadMedia === 'function') await loadMedia();
      toast('🔄 Neuer Schnitt vom Team geladen');
    }
  } catch { /* Server kurz weg */ }
}, 2500);
window.addEventListener('beforeunload', () => {
  if (S.saveTimer && S.project) {
    fetch(`/api/projects/${S.project.id}`, {
      method: 'PUT', keepalive: true,
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(S.project),
    });
  }
});

// ------------------------------------------------------------ Medien
/** Vorschau-Datei (browserfreundlich), sonst Original. */
const mediaUrl = (m) => m.preview || '/media/' + encodeURIComponent(m.file);

let mediaPoll = null;
async function loadMedia() {
  S.media = await api('GET', '/api/media');
  S.mediaById = Object.fromEntries(S.media.map((m) => [m.id, m]));
  renderMedia();
  if (S.project) { renderTimeline(); syncPreview(true); }
  // Solange Vorschau-Dateien erstellt werden, regelmäßig nachsehen
  clearTimeout(mediaPoll);
  if (S.media.some((m) => m.preview_status === 'pending')) mediaPoll = setTimeout(loadMedia, 1500);
}

function renderMedia() {
  const list = $('#mediaList');
  list.innerHTML = '';
  const kindLabel = { video: 'Video', audio: 'Audio', image: 'Bild' };
  for (const m of [...S.media].reverse()) {
    const card = el('div', 'media-card');
    card.draggable = true;
    card.title = `${m.name}\nDoppelklick: an der Abspielposition einfügen`;
    const thumb = el('div', 'thumb' + (m.kind === 'audio' ? ' audio' : ''));
    if (m.thumb) thumb.style.backgroundImage = `url(${m.thumb})`;
    else if (m.wave) thumb.style.backgroundImage = `url(${m.wave})`;
    else thumb.textContent = m.kind === 'audio' ? '♪' : '▣';
    let info = [fmtShort(m.duration), m.width ? `${m.width}×${m.height}` : ''].filter(Boolean).join(' · ');
    if (m.preview_status === 'pending') info = '⏳ Vorschau wird vorbereitet …';
    if (m.preview_status === 'failed') info = '⚠ Vorschau fehlgeschlagen';
    card.append(thumb, el('div', 'meta', `<div class="name">${esc(m.name)}</div><div class="info">${info || '&nbsp;'}</div>`));
    card.append(el('span', 'kind', kindLabel[m.kind] || m.kind));
    const del = el('button', 'del', '✕');
    del.title = 'Aus dem Projektordner löschen';
    del.onclick = (e) => { e.stopPropagation(); deleteMedia(m); };
    card.append(del);
    card.addEventListener('dragstart', (e) => {
      S.dragMedia = m.id;
      e.dataTransfer.setData('text/plain', m.name);
      e.dataTransfer.effectAllowed = 'copy';
    });
    card.addEventListener('dragend', () => { S.dragMedia = null; clearDropTargets(); });
    card.addEventListener('dblclick', () => insertMediaAt(m, null, S.time));
    list.append(card);
  }
}

async function deleteMedia(m) {
  const used = tracks().some((t) => t.clips.some((c) => c.mediaId === m.id));
  const msg = used
    ? `„${m.name}“ wird in diesem Projekt verwendet. Trotzdem löschen? Die Clips werden aus der Zeitleiste entfernt.`
    : `„${m.name}“ wirklich löschen?`;
  if (!confirm(msg)) return;
  try {
    await api('DELETE', `/api/media/${m.id}`);
    if (used) {
      pushUndo();
      for (const t of tracks()) t.clips = t.clips.filter((c) => c.mediaId !== m.id);
    }
    await loadMedia();
    afterChange();
  } catch (e) { toast(e.message, true); }
}

/** Bewegung eines Standbilds zum Zeitpunkt sec (ab Clip-Anfang): Zoom z, Ausschnitt-Position fx/fy (0..1). */
const MOTION_NAMES = { zoom_in: '🔍 Zoom rein', zoom_out: '🔭 Zoom raus', push: '🎥 Fahrt', still: '🧊 Ruhig',
  pan_lr: '➡️ Schwenk', pan_rl: '⬅️ Schwenk', shake: '📳 Wackeln' };
function motionAt(clip, index, sec) {
  const fps = S.project?.fps || 30;
  const frames = Math.max(1, Math.round(clip.dur * fps));
  const p = clamp(Math.round(sec * fps) / Math.max(1, frames - 1), 0, 1);
  const e = p * p * (3 - 2 * p);
  const motion = clip.motion || (index % 2 === 0 ? 'zoom_in' : 'zoom_out');
  switch (motion) {
    case 'zoom_out': return { z: 1.10 - 0.10 * p, fx: 0.5, fy: 0.5 };
    case 'push': return { z: 1 + 0.16 * e, fx: 0.5, fy: 0.5 };
    case 'still': return { z: 1.02 + 0.02 * p, fx: 0.5, fy: 0.5 };
    case 'pan_lr': return { z: 1.12, fx: e, fy: 0.5 };
    case 'pan_rl': return { z: 1.12, fx: 1 - e, fy: 0.5 };
    case 'shake': return { z: 1.06, fx: 0.5 + 0.25 * Math.sin(sec * 5.1) + 0.1 * Math.sin(sec * 11.3), fy: 0.5 + 0.25 * Math.sin(sec * 4.3 + 1) };
    default: return { z: 1 + 0.10 * p, fx: 0.5, fy: 0.5 };
  }
}

/** Ab-/Aufblende (0..1) – gleiche Regeln wie der Export (server/export.py fade_times). */
function fadeAt(clip, sec) {
  const half = clip.dur / 2;
  const fi = clamp(+clip.fade_in || 0, 0, half), fo = clamp(+clip.fade_out || 0, 0, half);
  let a = 1;
  if (fi > 0) a = Math.min(a, sec / fi);
  if (fo > 0) a = Math.min(a, (clip.dur - sec) / fo);
  return clamp(a, 0, 1);
}

function uploadFile(file, onProgress) {
  return new Promise((resolve, reject) => {
    const fd = new FormData();
    fd.append('file', file);
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/media');
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total);
    xhr.onload = () => {
      let data = null;
      try { data = JSON.parse(xhr.responseText); } catch { /* egal */ }
      xhr.status < 300 ? resolve(data) : reject(new Error(data?.detail || xhr.statusText));
    };
    xhr.onerror = () => reject(new Error('Verbindung zum Server unterbrochen'));
    xhr.send(fd);
  });
}

/** Lädt mehrere Dateien hoch; gibt die neuen Medien zurück. */
async function uploadFiles(files) {
  const state = $('#uploadState');
  const added = [];
  let i = 0;
  for (const f of files) {
    i++;
    try {
      const item = await uploadFile(f, (p) => {
        state.textContent = `Importiere ${i}/${files.length}: ${f.name} – ${Math.round(p * 100)} %`;
      });
      state.textContent = `Analysiere ${f.name} …`;
      added.push(item);
    } catch (e) {
      toast(`${f.name}: ${e.message}`, true);
    }
  }
  state.textContent = '';
  if (added.length) {
    await loadMedia();
    toast(`${added.length} Datei(en) importiert`);
  }
  return added;
}

// ------------------------------------------------------------ Clips einfügen
function newClipFromMedia(m, start) {
  return {
    id: uid(), mediaId: m.id, start: Math.max(0, start), in: 0,
    dur: m.kind === 'image' ? 5 : Math.max(frame(), m.duration || 5), volume: 1,
  };
}

/** Überschreib-Logik: was unter dem Clip liegt, wird gekürzt/entfernt. */
function overwriteRange(track, clip) {
  const s = clip.start, e = clipEnd(clip);
  const out = [];
  for (const o of track.clips) {
    if (o.id === clip.id) { out.push(o); continue; }
    const os = o.start, oe = clipEnd(o);
    if (oe <= s + 1e-6 || os >= e - 1e-6) { out.push(o); continue; }       // keine Überlappung
    if (os >= s && oe <= e) continue;                                     // komplett verdeckt
    if (os < s && oe > e) {                                               // in zwei Teile
      const right = { ...structuredClone(o), id: uid(), start: e, in: o.in + (e - os), dur: oe - e };
      delete right.fade_in; delete o.fade_out;                            // keine Blende mitten im Bild
      o.dur = s - os;
      out.push(o, right);
      continue;
    }
    if (os < s) { o.dur = s - os; out.push(o); continue; }                // rechts gekürzt
    const cut = e - os;                                                   // links gekürzt
    o.start = e; o.in += cut; o.dur -= cut;
    out.push(o);
  }
  track.clips = out.sort((a, b) => a.start - b.start);
}

function insertMediaAt(m, track, start) {
  track = track && trackAccepts(track, m.kind) ? track : tracks().find((t) => trackAccepts(t, m.kind));
  if (!track) return;
  pushUndo();
  const clip = newClipFromMedia(m, start);
  track.clips.push(clip);
  overwriteRange(track, clip);
  S.selected = clip.id;
  afterChange();
}

function addText() {
  const track = tracks().find((t) => t.kind === 'text');
  if (!track) return;
  pushUndo();
  const clip = {
    id: uid(), mediaId: null, start: S.time, in: 0, dur: 3,
    text: 'Dein Text',
    style: { size: Math.round(S.project.height * 0.07), color: '#ffffff', x: 50, y: 82, box: false },
  };
  track.clips.push(clip);
  overwriteRange(track, clip);
  S.selected = clip.id;
  afterChange();
  setTimeout(() => $('#propText')?.select(), 30);
}

function splitAtPlayhead() {
  const t = S.time;
  const under = (c) => c.start + 1e-3 < t && clipEnd(c) - 1e-3 > t;
  const sel = S.selected && clipById(S.selected);
  const targets = sel && under(sel) ? [sel] : tracks().flatMap((tr) => tr.clips.filter(under));
  if (!targets.length) { toast('Unter der Abspielposition liegt kein Clip'); return; }
  pushUndo();
  for (const c of targets) {
    const tr = trackOf(c.id);
    const right = { ...structuredClone(c), id: uid(), start: t, in: c.in + (t - c.start), dur: clipEnd(c) - t };
    delete right.fade_in; delete c.fade_out;                              // Einblende bleibt vorn, Ausblende hinten
    c.dur = t - c.start;
    tr.clips.push(right);
    tr.clips.sort((a, b) => a.start - b.start);
  }
  afterChange();
}

function deleteSelected() {
  const c = S.selected && clipById(S.selected);
  if (!c) return;
  pushUndo();
  const tr = trackOf(c.id);
  tr.clips = tr.clips.filter((x) => x.id !== c.id);
  S.selected = null;
  afterChange();
}

// ------------------------------------------------------------ Zeitleiste zeichnen
function contentWidth() {
  const visible = $('#tlScroll').clientWidth;
  return Math.max(visible, (projectDuration() + 30) * S.pps);
}

function renderTimeline() {
  const heads = $('#trackHeads'), lanes = $('#lanes');
  heads.innerHTML = '';
  lanes.innerHTML = '';
  const width = contentWidth();
  $('#tlContent').style.width = width + 'px';

  for (const t of tracks()) {
    // Spurkopf
    const h = el('div', `track-head ${t.kind}`);
    h.append(el('span', 'tname', esc(t.name)));
    if (t.kind !== 'text') {
      const mute = el('button', t.muted ? 'active' : '', '🔇');
      mute.title = t.muted ? 'Ton wieder einschalten' : 'Spur stumm schalten';
      mute.onclick = () => { t.muted = !t.muted; afterChange({ props: false }); };
      h.append(mute);
    }
    if (t.kind !== 'audio') {
      const hide = el('button', t.hidden ? 'active' : '', '👁');
      hide.title = t.hidden ? 'Spur wieder anzeigen' : 'Spur ausblenden';
      hide.onclick = () => { t.hidden = !t.hidden; afterChange({ props: false }); };
      h.append(hide);
    }
    heads.append(h);

    // Spur
    const lane = el('div', `lane ${t.kind}` + (t.muted ? ' muted' : '') + (t.hidden ? ' hidden' : ''));
    lane.dataset.track = t.id;
    for (const c of t.clips) lane.append(renderClip(c));
    lanes.append(lane);
  }
  renderRuler(width);
  updatePlayhead();
}

function renderClip(c) {
  const kind = clipKind(c);
  const m = c.mediaId ? S.mediaById[c.mediaId] : null;
  const div = el('div', `clip ${kind === 'missing' ? 'video' : kind}` + (c.id === S.selected ? ' selected' : ''));
  div.dataset.clip = c.id;
  div.style.left = c.start * S.pps + 'px';
  div.style.width = Math.max(2, c.dur * S.pps) + 'px';
  if (m?.thumb) {
    const strip = el('div', 'strip');
    strip.style.backgroundImage = `url(${m.thumb})`;
    div.append(strip);
  }
  if (m?.wave && m.duration) {
    const wave = el('div', 'wave');
    wave.style.backgroundImage = `url(${m.wave})`;
    wave.style.left = -c.in * S.pps + 'px';
    wave.style.width = m.duration * S.pps + 'px';
    wave.style.right = 'auto';
    if (kind === 'audio') wave.style.height = '80%';
    div.append(wave);
  }
  if (kind === 'image' || kind === 'video') {        // Ab-/Aufblende als dunkler Keil sichtbar machen
    const half = c.dur / 2;
    const fi = clamp(+c.fade_in || 0, 0, half), fo = clamp(+c.fade_out || 0, 0, half);
    if (fi > 0) { const f = el('div', 'fade in'); f.style.width = fi * S.pps + 'px'; div.append(f); }
    if (fo > 0) { const f = el('div', 'fade out'); f.style.width = fo * S.pps + 'px'; div.append(f); }
  }
  const label = kind === 'text' ? `T  ${c.text || ''}` : kind === 'missing' ? '⚠ Medium fehlt' : m.name;
  div.append(el('span', 'clabel', esc(label)));
  div.title = `${label}\nStart ${fmtTime(c.start)} · Dauer ${fmtTime(c.dur)}`;
  div.append(el('div', 'handle l'), el('div', 'handle r'));
  return div;
}

function renderRuler(width) {
  const ruler = $('#ruler');
  ruler.innerHTML = '';
  const steps = [0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1200];
  const major = steps.find((s) => s * S.pps >= 80) || 1800;
  const minor = major / 5;
  const total = width / S.pps;
  const frag = document.createDocumentFragment();
  for (let i = 0; i * minor <= total; i++) {
    const t = i * minor;
    const isMajor = i % 5 === 0;
    const tick = el('div', 'tick ' + (isMajor ? 'major' : 'minor'));
    tick.style.left = t * S.pps + 'px';
    frag.append(tick);
    if (isMajor) {
      const lab = el('div', 'label', major < 1 ? t.toFixed(1) + 's' : fmtTime(t, false).replace(/^00:/, ''));
      lab.style.left = t * S.pps + 'px';
      frag.append(lab);
    }
  }
  ruler.append(frag);
}

function updatePlayhead() {
  $('#playhead').style.left = S.time * S.pps + 'px';
}

function updateTimecode() {
  $('#tcNow').textContent = fmtTime(S.time);
  $('#tcTotal').textContent = fmtTime(projectDuration());
}

function setZoomFromSlider() {
  const v = +$('#zoom').value;
  const scroll = $('#tlScroll');
  const anchorTime = S.time;
  const anchorX = anchorTime * S.pps - scroll.scrollLeft;
  S.pps = 2 * Math.pow(200, v / 100);
  renderTimeline();
  scroll.scrollLeft = Math.max(0, anchorTime * S.pps - anchorX);
}

// ------------------------------------------------------------ Zeitleiste bedienen
function timeAtClientX(clientX) {
  const rect = $('#lanes').getBoundingClientRect();
  return Math.max(0, (clientX - rect.left) / S.pps);
}

/** Einrasten an Clip-Kanten und Abspielposition. */
function snapPoints(excludeId) {
  const pts = [0, S.time];
  for (const t of tracks()) for (const c of t.clips) {
    if (c.id === excludeId) continue;
    pts.push(c.start, clipEnd(c));
  }
  return pts;
}
function snapValue(value, points) {
  if (!S.snap) return { value, snapped: null };
  const thr = 8 / S.pps;
  let best = null;
  for (const p of points) {
    const d = Math.abs(p - value);
    if (d <= thr && (best === null || d < Math.abs(best - value))) best = p;
  }
  return best === null ? { value, snapped: null } : { value: best, snapped: best };
}
function showSnap(t) {
  const line = $('#snapLine');
  if (t == null) { line.style.display = 'none'; return; }
  line.style.display = 'block';
  line.style.left = t * S.pps + 'px';
}

function laneAt(clientX, clientY) {
  const node = document.elementFromPoint(clientX, clientY);
  return node?.closest?.('.lane') || null;
}

function onLanesPointerDown(e) {
  if (e.button !== 0) return;
  const clipEl = e.target.closest('.clip');
  if (!clipEl) {
    S.selected = null;
    renderTimeline();
    renderProps();
    seek(timeAtClientX(e.clientX));
    startScrub(e);
    return;
  }
  e.preventDefault();
  const clip = clipById(clipEl.dataset.clip);
  const track = trackOf(clip.id);
  const kind = clipKind(clip);
  const media = clip.mediaId ? S.mediaById[clip.mediaId] : null;
  const maxSrc = media && media.kind !== 'image' ? media.duration : Infinity;
  const mode = e.target.classList.contains('handle')
    ? (e.target.classList.contains('l') ? 'trim-l' : 'trim-r')
    : 'move';

  if (S.selected !== clip.id) {
    S.selected = clip.id;
    renderTimeline();
    renderProps();
  }
  const before = snapshot();
  const orig = { start: clip.start, in: clip.in, dur: clip.dur };
  const x0 = e.clientX;
  const points = snapPoints(clip.id);
  let curTrack = track;
  let moved = false;
  const node = () => document.querySelector(`.clip[data-clip="${clip.id}"]`);
  node()?.classList.add('dragging');

  const onMove = (ev) => {
    const dt = (ev.clientX - x0) / S.pps;
    if (!moved && Math.abs(ev.clientX - x0) < 3 && mode !== 'move') return;
    moved = moved || Math.abs(ev.clientX - x0) >= 3;
    let snapped = null;

    if (mode === 'move') {
      let start = Math.max(0, orig.start + dt);
      const a = snapValue(start, points);
      const b = snapValue(start + orig.dur, points);
      if (a.snapped !== null) { start = a.value; snapped = a.snapped; }
      else if (b.snapped !== null) { start = b.value - orig.dur; snapped = b.snapped; }
      clip.start = Math.max(0, start);
      // Spurwechsel (nur gleiche Art)
      const lane = laneAt(ev.clientX, ev.clientY);
      const target = lane && tracks().find((t) => t.id === lane.dataset.track);
      if (target && target !== curTrack && trackAccepts(target, kind === 'missing' ? 'video' : kind)) {
        curTrack.clips = curTrack.clips.filter((c) => c.id !== clip.id);
        target.clips.push(clip);
        curTrack = target;
      }
    } else if (mode === 'trim-l') {
      const minStart = kind === 'video' || kind === 'audio' ? Math.max(0, orig.start - orig.in) : 0;
      let start = clamp(orig.start + dt, minStart, orig.start + orig.dur - frame());
      const a = snapValue(start, points);
      if (a.snapped !== null && a.value >= minStart && a.value < orig.start + orig.dur - frame()) { start = a.value; snapped = a.snapped; }
      const delta = start - orig.start;
      clip.start = start;
      clip.in = Math.max(0, orig.in + delta);
      clip.dur = orig.dur - delta;
    } else {
      const maxDur = maxSrc - orig.in;
      let end = clamp(orig.start + orig.dur + dt, orig.start + frame(), orig.start + maxDur);
      const a = snapValue(end, points);
      if (a.snapped !== null && a.value > orig.start + frame() && a.value <= orig.start + maxDur) { end = a.value; snapped = a.snapped; }
      clip.dur = end - orig.start;
    }
    showSnap(snapped);
    renderTimeline();
    node()?.classList.add('dragging');
    syncPreview(true);
  };
  const onUp = () => {
    window.removeEventListener('pointermove', onMove);
    window.removeEventListener('pointerup', onUp);
    showSnap(null);
    if (moved) {
      overwriteRange(curTrack, clip);
      if (snapshot() !== before) pushUndo(before);
    }
    afterChange();
  };
  window.addEventListener('pointermove', onMove);
  window.addEventListener('pointerup', onUp);
}

function startScrub(e) {
  const onMove = (ev) => seek(timeAtClientX(ev.clientX));
  const onUp = () => {
    window.removeEventListener('pointermove', onMove);
    window.removeEventListener('pointerup', onUp);
  };
  window.addEventListener('pointermove', onMove);
  window.addEventListener('pointerup', onUp);
}

function clearDropTargets() {
  document.querySelectorAll('.lane.drop-target').forEach((l) => l.classList.remove('drop-target'));
}

function setupLaneDrop() {
  const lanes = $('#lanes');
  lanes.addEventListener('dragover', (e) => {
    const lane = e.target.closest('.lane');
    if (!lane) return;
    const isFiles = e.dataTransfer.types.includes('Files');
    if (!S.dragMedia && !isFiles) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = 'copy';
    clearDropTargets();
    lane.classList.add('drop-target');
    const m = S.mediaById[S.dragMedia];
    if (m) {
      const start = timeAtClientX(e.clientX);
      const a = snapValue(start, snapPoints(null));
      showSnap(a.snapped);
    }
  });
  lanes.addEventListener('dragleave', (e) => {
    if (!lanes.contains(e.relatedTarget)) { clearDropTargets(); showSnap(null); }
  });
  lanes.addEventListener('drop', async (e) => {
    e.preventDefault();
    clearDropTargets();
    showSnap(null);
    const lane = e.target.closest('.lane');
    const track = lane && tracks().find((t) => t.id === lane.dataset.track);
    let start = snapValue(timeAtClientX(e.clientX), snapPoints(null)).value;
    if (S.dragMedia) {
      const m = S.mediaById[S.dragMedia];
      S.dragMedia = null;
      if (m) insertMediaAt(m, track, start);
      return;
    }
    if (e.dataTransfer.files.length) {
      const added = await uploadFiles([...e.dataTransfer.files]);
      for (const m of added) {
        const full = S.mediaById[m.id] || m;
        insertMediaAt(full, track, start);
        start += full.kind === 'image' ? 5 : full.duration || 5;
      }
    }
  });
}

// ------------------------------------------------------------ Eigenschaften
let propsSnap = null;

function renderProps() {
  const box = $('#props');
  const c = S.selected && clipById(S.selected);
  if (!c) {
    const p = S.project;
    box.innerHTML = `
      <div class="prop-title">${esc(p.name)}</div>
      <div class="empty">
        Format ${p.format} · ${p.width}×${p.height} · ${p.fps} fps<br>
        Länge ${fmtTime(projectDuration())}<br><br>
        <b>So geht's:</b><br>
        • Dateien links in <b>Medien</b> ziehen<br>
        • Medien auf eine Spur in der Zeitleiste ziehen (oder Doppelklick)<br>
        • Clip anklicken, um ihn hier zu bearbeiten<br>
        • Ränder eines Clips ziehen = kürzen<br><br>
        <b>Tasten:</b><br>
        <kbd>Leertaste</kbd> Abspielen / Pause<br>
        <kbd>S</kbd> Teilen · <kbd>Entf</kbd> Löschen<br>
        <kbd>T</kbd> Text einfügen<br>
        <kbd>Strg+Z</kbd> Rückgängig · <kbd>Strg+Y</kbd> Wiederholen<br>
        <kbd>←</kbd> <kbd>→</kbd> Bildweise · mit <kbd>Umschalt</kbd> sekundenweise<br>
        <kbd>Strg</kbd> + Mausrad = Zoom
      </div>`;
    return;
  }
  const kind = clipKind(c);
  const m = c.mediaId ? S.mediaById[c.mediaId] : null;
  const num = (id, label, val, step = 0.01, min = 0) =>
    `<label class="field">${label}<input id="${id}" type="number" step="${step}" min="${min}" value="${+val.toFixed(2)}"></label>`;
  let html = `<div class="prop-title">${kind === 'text' ? 'Textclip' : esc(m?.name || 'Medium fehlt')}</div>
    <div class="field-row">${num('propStart', 'Start (s)', c.start)}${num('propDur', 'Dauer (s)', c.dur)}</div>`;
  if (kind === 'video' || kind === 'audio') {
    html += num('propIn', 'Quelle ab (s)', c.in);
    html += `<label class="field">Lautstärke <span id="volVal">${Math.round((c.volume ?? 1) * 100)} %</span>
      <input id="propVol" type="range" min="0" max="100" value="${Math.round((c.volume ?? 1) * 100)}"></label>`;
  }
  if (kind === 'text') {
    const st = c.style;
    html += `
      <label class="field">Text<textarea id="propText">${esc(c.text)}</textarea></label>
      <div class="field-row">
        <label class="field">Größe<input id="propSize" type="number" min="8" max="600" value="${st.size}"></label>
        <label class="field">Farbe<input id="propColor" type="color" value="${st.color}"></label>
      </div>
      <label class="field">Position waagrecht <input id="propX" type="range" min="0" max="100" value="${st.x}"></label>
      <label class="field">Position senkrecht <input id="propY" type="range" min="0" max="100" value="${st.y}"></label>
      <label class="toggle"><input id="propBox" type="checkbox" ${st.box ? 'checked' : ''}> Hintergrund-Box</label>`;
  }
  if (kind === 'image') {
    const tr = trackOf(c.id);
    const cur = c.motion || (tr && tr.clips.indexOf(c) % 2 === 1 ? 'zoom_out' : 'zoom_in');
    html += `<div class="field">Bewegung<div class="motion-chips">${Object.entries(MOTION_NAMES).map(([k, v]) =>
      `<button type="button" class="mchip${cur === k ? ' on' : ''}" data-m="${k}">${v}</button>`).join('')}</div></div>`;
  }
  if (kind === 'image' || kind === 'video') {
    html += `<div class="field">Übergang<div class="motion-chips">
      <button type="button" class="mchip${+c.fade_in > 0 ? ' on' : ''}" data-f="fade_in">🌅 Einblenden</button>
      <button type="button" class="mchip${+c.fade_out > 0 ? ' on' : ''}" data-f="fade_out">🌙 Ausblenden</button></div></div>`;
  }
  if (m) {
    html += `<div class="empty" style="margin-top:12px">Original: ${m.width ? m.width + '×' + m.height + ' · ' : ''}${m.duration ? fmtTime(m.duration) : 'Standbild'}</div>`;
  }
  box.innerHTML = html;

  const bind = (id, fn) => {
    const input = $('#' + id);
    if (!input) return;
    input.addEventListener('input', () => { fn(input); liveUpdate(); });
  };
  const maxSrc = m && m.kind !== 'image' ? m.duration : Infinity;
  bind('propStart', (i) => { c.start = Math.max(0, +i.value || 0); });
  bind('propDur', (i) => { c.dur = clamp(+i.value || frame(), frame(), maxSrc - c.in); });
  bind('propIn', (i) => { c.in = clamp(+i.value || 0, 0, Math.max(0, maxSrc - frame())); c.dur = Math.min(c.dur, maxSrc - c.in); });
  bind('propVol', (i) => { c.volume = +i.value / 100; $('#volVal').textContent = i.value + ' %'; });
  bind('propText', (i) => { c.text = i.value; });
  bind('propSize', (i) => { c.style.size = clamp(+i.value || 10, 8, 600); });
  bind('propColor', (i) => { c.style.color = i.value; });
  bind('propX', (i) => { c.style.x = +i.value; });
  bind('propY', (i) => { c.style.y = +i.value; });
  bind('propBox', (i) => { c.style.box = i.checked; });
  box.querySelectorAll('.mchip[data-m]').forEach((btn) => btn.addEventListener('click', () => {
    c.motion = btn.dataset.m;
    if (propsSnap && propsSnap !== snapshot()) { pushUndo(propsSnap); propsSnap = snapshot(); }
    box.querySelectorAll('.mchip[data-m]').forEach((x) => x.classList.toggle('on', x === btn));
    liveUpdate();
  }));
  box.querySelectorAll('.mchip[data-f]').forEach((btn) => btn.addEventListener('click', () => {
    const k = btn.dataset.f;
    if (+c[k] > 0) delete c[k]; else c[k] = 0.6;
    if (propsSnap && propsSnap !== snapshot()) { pushUndo(propsSnap); propsSnap = snapshot(); }
    btn.classList.toggle('on', +c[k] > 0);
    liveUpdate();
  }));
}

function liveUpdate() {
  renderTimeline();
  syncPreview(true);
  updateTimecode();
  scheduleSave();
}

function setupPropsHistory() {
  const box = $('#props');
  box.addEventListener('focusin', () => { propsSnap = snapshot(); });
  box.addEventListener('pointerdown', () => { propsSnap = snapshot(); });
  box.addEventListener('change', (e) => {
    if (propsSnap && propsSnap !== snapshot()) { pushUndo(propsSnap); propsSnap = snapshot(); }
    // Überlappungen nach Änderung von Start/Dauer auflösen
    const c = S.selected && clipById(S.selected);
    if (c && ['propStart', 'propDur', 'propIn'].includes(e.target.id)) {
      overwriteRange(trackOf(c.id), c);
      afterChange();
    }
  });
}

// ------------------------------------------------------------ Vorschau
const P = { layers: {}, textLayer: null, textKey: '', raf: 0, base: 0, t0: 0 };

function buildStage() {
  const stage = $('#stage');
  stage.innerHTML = '';
  P.layers = {};
  P.textKey = '';
  stage.style.width = S.project.width + 'px';
  stage.style.height = S.project.height + 'px';
  const list = tracks();
  list.forEach((t, idx) => {
    const z = list.length - idx;
    if (t.kind === 'video') {
      const video = el('video', 'layer');
      video.playsInline = true;
      video.preload = 'auto';
      video.style.zIndex = z;
      video.addEventListener('loadedmetadata', () => syncPreview(true));
      const img = el('img', 'layer');
      img.style.zIndex = z;
      img.alt = '';
      stage.append(video, img);
      P.layers[t.id] = { video, img };
    } else if (t.kind === 'audio') {
      const audio = el('audio');
      audio.preload = 'auto';
      audio.addEventListener('loadedmetadata', () => syncPreview(true));
      stage.append(audio);
      P.layers[t.id] = { audio };
    }
  });
  P.textLayer = el('div', 'text-layer');
  P.textLayer.style.zIndex = list.length + 1;
  stage.append(P.textLayer);
  fitStage();
}

function fitStage() {
  if (!S.project) return;
  const wrap = $('#stageWrap');
  const pad = 16;
  const s = Math.min((wrap.clientWidth - pad) / S.project.width, (wrap.clientHeight - pad) / S.project.height);
  $('#stage').style.transform = `scale(${Math.max(0.01, s)}) translate(-50%, -50%)`;
}

function syncMediaElement(mediaEl, clip, track, force) {
  const url = mediaUrl(S.mediaById[clip.mediaId]);
  if (mediaEl.dataset.src !== url) {
    mediaEl.dataset.src = url;
    mediaEl.src = url;
  }
  mediaEl.muted = !!track.muted || !!P.autoplayBlocked;
  mediaEl.volume = clamp(clip.volume ?? 1, 0, 1);
  const desired = clip.in + (S.time - clip.start);
  if (mediaEl.readyState < 1) return;
  if (S.playing) {
    if (Math.abs(mediaEl.currentTime - desired) > 0.3) mediaEl.currentTime = desired;
    if (mediaEl.paused && !mediaEl.dataset.starting) {
      mediaEl.dataset.starting = '1';
      mediaEl.play().catch((err) => {
        // Browser blockiert Ton ohne echten Klick: stumm weiterspielen + Hinweis
        if (err?.name === 'NotAllowedError' && !mediaEl.muted) {
          mediaEl.muted = true;
          P.autoplayBlocked = true;
          toast('Der Browser hat den Ton blockiert – einmal auf ▶ klicken, dann läuft er mit Ton.');
          if (S.playing) mediaEl.play().catch(() => {});
        }
      }).finally(() => { delete mediaEl.dataset.starting; });
    }
  } else {
    if (!mediaEl.paused) mediaEl.pause();
    if (force || Math.abs(mediaEl.currentTime - desired) > 0.02) {
      if (Math.abs(mediaEl.currentTime - desired) > 0.005) mediaEl.currentTime = desired;
    }
  }
}

function stopElement(mediaEl) {
  if (mediaEl && !mediaEl.paused) mediaEl.pause();
}

function clipAt(track, t) {
  return track.clips.find((c) => c.start <= t + 1e-6 && t < clipEnd(c) - 1e-6);
}

function syncPreview(force = false) {
  if (!S.project) return;
  const t = S.time;
  for (const track of tracks()) {
    const L = P.layers[track.id];
    if (!L) continue;
    const clip = clipAt(track, t);
    const kind = clip ? clipKind(clip) : null;
    if (track.kind === 'video') {
      const showVideo = !track.hidden && kind === 'video';
      const showImg = !track.hidden && kind === 'image';
      L.video.classList.toggle('on', showVideo);
      L.img.classList.toggle('on', showImg);
      const fade = clip ? fadeAt(clip, t - clip.start).toFixed(3) : '1';
      L.video.style.opacity = showVideo ? fade : '';
      L.img.style.opacity = showImg ? fade : '';
      if (showVideo) syncMediaElement(L.video, clip, track, force);
      else stopElement(L.video);
      if (showImg) {
        const url = '/media/' + encodeURIComponent(S.mediaById[clip.mediaId].file);
        if (L.img.dataset.src !== url) { L.img.dataset.src = url; L.img.src = url; }
        // Kamerabewegung für Standbilder – gleiche Formeln wie der Export (server/export.py motion_expr)
        const m = motionAt(clip, track.clips.indexOf(clip), t - clip.start);
        const tx = -(m.fx - 0.5) * (1 - 1 / m.z) * 100, ty = -(m.fy - 0.5) * (1 - 1 / m.z) * 100;
        L.img.style.transform = `scale(${m.z.toFixed(4)}) translate(${tx.toFixed(3)}%, ${ty.toFixed(3)}%)`;
      }
    } else if (track.kind === 'audio') {
      if (kind === 'audio') syncMediaElement(L.audio, clip, track, force);
      else stopElement(L.audio);
    }
  }
  // Texte
  const textClips = tracks().filter((tr) => tr.kind === 'text' && !tr.hidden)
    .map((tr) => clipAt(tr, t)).filter(Boolean);
  const key = JSON.stringify(textClips.map((c) => [c.id, c.text, c.style]));
  if (force || key !== P.textKey) {
    P.textKey = key;
    P.textLayer.innerHTML = '';
    for (const c of textClips) {
      const d = el('div', 'title');
      d.textContent = c.text;
      d.style.left = c.style.x + '%';
      d.style.top = c.style.y + '%';
      d.style.fontSize = c.style.size + 'px';
      d.style.color = c.style.color;
      if (c.style.box) {
        d.style.background = '#000000b0';
        d.style.padding = '0.15em 0.45em';
        d.style.borderRadius = '0.2em';
      }
      P.textLayer.append(d);
    }
  }
}

function seek(t) {
  S.time = Math.max(0, t);
  if (S.playing) { P.base = S.time; P.t0 = performance.now(); }
  updatePlayhead();
  updateTimecode();
  syncPreview(true);
}

function play() {
  if (S.playing) return;
  const dur = projectDuration();
  if (dur <= 0) { toast('Die Zeitleiste ist noch leer'); return; }
  if (S.time >= dur - 0.01) S.time = 0;
  P.autoplayBlocked = false;   // echter Klick: Ton wieder erlauben
  S.playing = true;
  P.base = S.time;
  P.t0 = performance.now();
  $('#btnPlay').textContent = '❚❚';
  const tick = (now) => {
    if (!S.playing) return;
    S.time = P.base + (now - P.t0) / 1000;
    if (S.time >= projectDuration()) { S.time = projectDuration(); pause(); return; }
    updatePlayhead();
    updateTimecode();
    syncPreview();
    followPlayhead();
    P.raf = requestAnimationFrame(tick);
  };
  syncPreview(true);
  P.raf = requestAnimationFrame(tick);
}

function pause() {
  S.playing = false;
  cancelAnimationFrame(P.raf);
  $('#btnPlay').textContent = '▶';
  for (const L of Object.values(P.layers)) { stopElement(L.video); stopElement(L.audio); }
  updatePlayhead();
  updateTimecode();
  syncPreview(true);
}

function followPlayhead() {
  const scroll = $('#tlScroll');
  const x = S.time * S.pps;
  if (x > scroll.scrollLeft + scroll.clientWidth - 40) scroll.scrollLeft = x - 80;
  else if (x < scroll.scrollLeft) scroll.scrollLeft = Math.max(0, x - 80);
}

// ------------------------------------------------------------ Projekte
async function openProject(id) {
  pause();
  if (S.saveTimer) await saveNow();
  const p = await api('GET', `/api/projects/${id}`);
  S.project = p;
  S.selected = null;
  S.undo = [];
  S.redo = [];
  S.time = 0;
  localStorage.setItem('sw.project', p.id);
  $('#projectName').value = p.name;
  $('#projectFormat').textContent = `${p.format} · ${p.width}×${p.height}`;
  $('#saveState').textContent = 'Gespeichert ✓';
  buildStage();
  afterChangeNoSave();
  window.studioOpen?.(p.id);
}
function afterChangeNoSave() {
  renderTimeline();
  renderProps();
  syncPreview(true);
  updateTimecode();
  updateUndoButtons();
}

async function createProject(name, format) {
  const p = await api('POST', '/api/projects', { name, format });
  await openProject(p.id);
  toast(`Projekt „${p.name}“ erstellt`);
}

async function showProjects() {
  const list = await api('GET', '/api/projects');
  const box = $('#projectList');
  box.innerHTML = '';
  for (const p of list) {
    const item = el('div', 'project-item' + (p.id === S.project?.id ? ' current' : ''));
    const when = p.modified ? new Date(p.modified * 1000).toLocaleString('de-DE') : '';
    item.append(el('span', 'pname', esc(p.name)), el('small', '', `${p.format} · ${when}`));
    const del = el('button', 'btn small danger', 'Löschen');
    del.onclick = async (e) => {
      e.stopPropagation();
      if (!confirm(`Projekt „${p.name}“ wirklich löschen? (Die Mediendateien bleiben erhalten.)`)) return;
      await api('DELETE', `/api/projects/${p.id}`);
      if (p.id === S.project?.id) {
        S.project = null;
        const rest = await api('GET', '/api/projects');
        if (rest.length) await openProject(rest[0].id); else await createProject('Mein erstes Projekt', '16:9');
      }
      showProjects();
    };
    item.append(del);
    item.onclick = async () => { $('#dlgProjects').close(); await openProject(p.id); };
    box.append(item);
  }
  if (!$('#dlgProjects').open) $('#dlgProjects').showModal();
}

// ------------------------------------------------------------ Start
function setupUi() {
  // Medien-Import
  $('#fileInput').addEventListener('change', async (e) => {
    const files = [...e.target.files];
    e.target.value = '';
    if (files.length) await uploadFiles(files);
  });
  const drop = $('#mediaDrop');
  drop.addEventListener('dragover', (e) => {
    if (!e.dataTransfer.types.includes('Files')) return;
    e.preventDefault();
    drop.classList.add('dragover');
  });
  drop.addEventListener('dragleave', (e) => { if (!drop.contains(e.relatedTarget)) drop.classList.remove('dragover'); });
  drop.addEventListener('drop', async (e) => {
    e.preventDefault();
    drop.classList.remove('dragover');
    if (e.dataTransfer.files.length) await uploadFiles([...e.dataTransfer.files]);
  });
  // Dateien versehentlich irgendwo fallen lassen: Browser soll sie nicht öffnen
  window.addEventListener('dragover', (e) => e.preventDefault());
  window.addEventListener('drop', (e) => e.preventDefault());

  // Zeitleiste
  $('#lanes').addEventListener('pointerdown', onLanesPointerDown);
  $('#ruler').addEventListener('pointerdown', (e) => { seek(timeAtClientX(e.clientX)); startScrub(e); });
  $('.playhead-knob').addEventListener('pointerdown', (e) => { e.preventDefault(); startScrub(e); });
  setupLaneDrop();
  $('#tlScroll').addEventListener('wheel', (e) => {
    if (!e.ctrlKey) return;
    e.preventDefault();
    const z = $('#zoom');
    z.value = clamp(+z.value + (e.deltaY < 0 ? 4 : -4), 0, 100);
    setZoomFromSlider();
  }, { passive: false });
  $('#tlScroll').addEventListener('scroll', () => {
    $('#trackHeads').scrollTop = $('#tlScroll').scrollTop;
  });
  $('#zoom').addEventListener('input', setZoomFromSlider);
  $('#chkSnap').addEventListener('change', (e) => { S.snap = e.target.checked; });

  // Werkzeuge
  $('#btnUndo').onclick = undo;
  $('#btnRedo').onclick = redo;
  $('#btnSplit').onclick = splitAtPlayhead;
  $('#btnDelete').onclick = deleteSelected;
  $('#btnAddText').onclick = addText;

  // Transport
  $('#btnPlay').onclick = () => (S.playing ? pause() : play());
  $('#btnStart').onclick = () => seek(0);
  $('#btnEnd').onclick = () => seek(projectDuration());
  $('#btnBack').onclick = () => seek(S.time - frame());
  $('#btnFwd').onclick = () => seek(S.time + frame());

  // Projekt
  $('#projectName').addEventListener('change', (e) => {
    S.project.name = e.target.value.trim() || 'Unbenannt';
    e.target.value = S.project.name;
    renderProps();
    scheduleSave();
  });
  $('#projectName').addEventListener('keydown', (e) => { if (e.key === 'Enter') e.target.blur(); });
  $('#btnProjects').onclick = showProjects;
  $('#btnNewProject').onclick = () => { $('#newName').value = 'Neues Projekt'; $('#dlgNew').showModal(); $('#newName').select(); };
  $('#btnCreate').onclick = async () => {
    const fmt = document.querySelector('input[name="fmt"]:checked').value;
    $('#dlgNew').close();
    await createProject($('#newName').value.trim() || 'Neues Projekt', fmt);
  };
  $('#newName').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('#btnCreate').click(); });
  document.querySelectorAll('[data-close]').forEach((b) => (b.onclick = () => b.closest('dialog').close()));

  setupPropsHistory();
  new ResizeObserver(fitStage).observe($('#stageWrap'));
  new ResizeObserver(() => S.project && renderTimeline()).observe($('#tlScroll'));

  // Tastatur
  window.addEventListener('keydown', (e) => {
    const tag = document.activeElement?.tagName;
    if ($('#editorView').hidden) return;   // Tastenkürzel nur im Schnitt-Editor
    if (['INPUT', 'TEXTAREA', 'SELECT'].includes(tag) || document.querySelector('dialog[open]')) return;
    const k = e.key;
    if (k === ' ') { e.preventDefault(); S.playing ? pause() : play(); }
    else if ((e.ctrlKey || e.metaKey) && k.toLowerCase() === 'z' && !e.shiftKey) { e.preventDefault(); undo(); }
    else if ((e.ctrlKey || e.metaKey) && (k.toLowerCase() === 'y' || (k.toLowerCase() === 'z' && e.shiftKey))) { e.preventDefault(); redo(); }
    else if (e.ctrlKey || e.metaKey || e.altKey) return;
    else if (k === 's' || k === 'S') splitAtPlayhead();
    else if (k === 't' || k === 'T') addText();
    else if (k === 'Delete' || k === 'Backspace') deleteSelected();
    else if (k === 'Home') seek(0);
    else if (k === 'End') seek(projectDuration());
    else if (k === 'ArrowLeft') { e.preventDefault(); seek(S.time - (e.shiftKey ? 1 : frame())); }
    else if (k === 'ArrowRight') { e.preventDefault(); seek(S.time + (e.shiftKey ? 1 : frame())); }
    else if (k === 'Escape') { S.selected = null; renderTimeline(); renderProps(); }
  });
}

async function init() {
  setupUi();
  setZoomFromSliderSilently();
  try {
    await loadMedia();
    const list = await api('GET', '/api/projects');
    // Direkt öffnen per Adresse: http://127.0.0.1:8765/?p=<projekt-id>
    const wanted = new URLSearchParams(location.search).get('p');
    const last = localStorage.getItem('sw.project');
    if (wanted && list.some((p) => p.id === wanted)) await openProject(wanted);
    else if (last && list.some((p) => p.id === last)) await openProject(last);
    else if (list.length) await openProject(list[0].id);
    else await createProject('Mein erstes Projekt', '16:9');
    // Direktsprung per Adresse, z. B. http://127.0.0.1:8765/#t=12.5
    const m = location.hash.match(/t=([\d.]+)/);
    if (m) seek(parseFloat(m[1]));
  } catch (e) {
    toast('Server nicht erreichbar: ' + e.message, true);
  }
}
function setZoomFromSliderSilently() {
  $('#zoom').value = 55;
  S.pps = 2 * Math.pow(200, 0.55);
}

init();
