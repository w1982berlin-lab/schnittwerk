/* SchnittWerk Studio – Spielkarte, Abteilungen, KI-Team, Live-Verlauf.
 * Mensch und KI arbeiten am selben Studio-Dokument (Server: /api/projects/<id>/studio).
 */
(() => {
  'use strict';
  const $ = (s) => document.querySelector(s);
  const uid = () => Math.random().toString(36).slice(2, 10);

  /** Kleiner DOM-Baukasten: h('div', {class: 'x', onclick: fn}, kind1, kind2) */
  function h(tag, props, ...kids) {
    const e = document.createElement(tag);
    if (props) {
      for (const [k, v] of Object.entries(props)) {
        if (v == null || v === false) continue;
        if (k === 'class') e.className = v;
        else if (k === 'style') e.style.cssText = v;
        else if (k === 'text') e.textContent = v;
        else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
        else if (k === 'dataset') Object.assign(e.dataset, v);
        else if (k in e && !['list', 'form'].includes(k)) e[k] = v;
        else e.setAttribute(k, v);
      }
    }
    for (const c of kids.flat()) {
      if (c == null || c === false) continue;
      e.append(c.nodeType ? c : document.createTextNode(String(c)));
    }
    return e;
  }

  // ------------------------------------------------------------ Stammdaten
  const AGENTS = {
    Regisseur: '🎬', Produzentin: '👩‍💼', Autor: '✍️', Dramaturg: '🧐', Casting: '🎭',
    Szenenbild: '🏗️', 'Art-Direktorin': '👩‍🎨', Kamera: '🎥', Bildmaler: '🖌️', Animator: '🕹️',
    'Sprecher-Regie': '🎙️', Komponist: '🎹', Cutterin: '✂️', Übersetzer: '🌍', Prüfer: '🔍',
  };
  const avatar = (name) => AGENTS[name] || (/(mensch|du)/i.test(name || '') ? '🙂' : '🤖');

  const CHAPTERS = {
    1: ['Vorbereitung', 'Die Geschichte entsteht'],
    2: ['Planung', 'Jede Kameraeinstellung wird geplant'],
    3: ['Produktion', 'Bilder, Bewegung und Ton entstehen'],
    4: ['Fertigstellung', 'Schneiden, prüfen, zeigen'],
  };
  const STATUS_TEXT = { offen: 'Noch nicht begonnen', arbeit: '⚙️ Team arbeitet …', pruefen: '👀 Bitte anschauen!', fertig: '⭐ Geschafft!' };

  const INFO = {
    idee: { what: 'Hier erzählst du, was für einen Film du willst.', tip: 'Schreib einfach ein paar Sätze – oder lass das KI-Team eine Idee erfinden!' },
    drehbuch: { what: 'Hier wird die Geschichte mit Szenen und Dialogen geschrieben.', tip: 'Der Autor schreibt, der Dramaturg prüft – so lange, bis es richtig gut ist.' },
    figuren: { what: 'Wer spielt mit? Aussehen, Kleidung, Charakter und Stimme.', tip: 'Je genauer das Aussehen beschrieben ist, desto gleicher sehen die Figuren in jedem Bild aus.' },
    orte: { what: 'Wo spielt der Film? Jeder Ort bekommt Licht und Stimmung.', tip: 'Tageszeit und Licht machen viel Stimmung!' },
    look: { what: 'Wie soll der Film aussehen? Stil und Farben für alle Bilder.', tip: 'Das „Zauberwort“ wird jedem Bild mitgegeben – so passt alles zusammen.' },
    storyboard: { what: 'Jede Kameraeinstellung wird geplant – wie ein Comic deines Films.', tip: 'Abwechslung macht spannend: mal weit weg (Totale), mal ganz nah (Groß).' },
    bilder: { what: 'Für jede Einstellung wird ein Bild gemalt – mit deinen Figuren an deinen Orten.' },
    animation: { what: 'Die Bilder bewegen sich: zoomen, schwenken, fahren – wie eine echte Kamera.' },
    stimmen: { what: 'Jede Figur bekommt ihre eigene Stimme – auf Deutsch, Englisch oder Farsi.', tip: 'Klick auf ▶ und hör dir die Stimme an. Passt sie zur Figur?' },
    musik: { what: 'Passende Musik und Geräusche (Schritte, Wind, Türen …) für jede Szene.' },
    schnitt: { what: 'Hier wird alles zu einem Film zusammengeschnitten.' },
    untertitel: { what: 'Untertitel in allen Sprachen – Farsi natürlich von rechts nach links.' },
    qualitaet: { what: 'Der Prüfer schaut sich jede Abteilung an und gibt Punkte.', tip: 'Unter 8 Punkten wird nachgebessert.' },
    veroeffentlichen: { what: 'Hier wird dein fertiger Film als Video-Datei gemacht.', tip: '⚡ Schnell zum Anschauen, 💎 HD zum Teilen mit Familie und Freunden.' },
  };

  const LANGS = [['de', 'Deutsch'], ['en', 'English'], ['fa', 'فارسی']];
  const OPTS = {
    genre: ['Abenteuer', 'Komödie', 'Drama', 'Fantasy', 'Science-Fiction', 'Krimi', 'Grusel', 'Märchen', 'Liebe', 'Action'],
    laenge: [[30, '30 s'], [60, '1 min'], [90, '1½ min'], [120, '2 min'], [180, '3 min']],
    ziel: ['Kinder', 'Jugendliche', 'Erwachsene', 'Alle'],
    format: [['16:9', '📺 16:9'], ['9:16', '📱 9:16'], ['1:1', '⬛ 1:1']],
    stil: ['Realistischer Film', '3D-Animation', 'Anime', 'Comic', 'Knetfigur', 'Aquarell', 'Pixel-Art'],
    rolle: ['Held', 'Freund', 'Gegenspieler', 'Nebenfigur', 'Erzähler'],
    tageszeit: ['Morgen', 'Tag', 'Abend', 'Nacht'],
    einstellung: ['Totale', 'Halbtotale', 'Nah', 'Groß', 'Detail'],
    winkel: ['Augenhöhe', 'Von oben', 'Von unten', 'Über die Schulter'],
    bewegung: ['Steht still', 'Schwenk', 'Fahrt', 'Zoom', 'Handkamera'],
  };

  const SCHEMA = {
    idee: [
      { k: 'titel', label: '🎬 Wie heißt dein Film?', type: 'text', ph: 'z. B. Das Licht im Leuchtturm' },
      { k: 'idee', label: '💭 Worum geht es?', type: 'area', ph: 'Erzähl in ein paar Sätzen deine Idee …' },
      { k: 'genre', label: '🎭 Was für ein Film?', type: 'chip', opts: OPTS.genre },
      { k: 'laenge_sek', label: '⏱️ Wie lang?', type: 'chip', opts: OPTS.laenge },
      { k: 'zielgruppe', label: '👀 Für wen?', type: 'chip', opts: OPTS.ziel },
      { k: 'sprachen', label: '🗣️ Sprachen', type: 'chips', opts: LANGS },
      { k: 'format', label: '📐 Bildformat', type: 'chip', opts: OPTS.format },
      { k: 'stimmung', label: '🌈 Stimmung', type: 'text', ph: 'z. B. spannend, warm, lustig' },
      { k: 'regeln', label: '🚫 Was soll NICHT vorkommen?', type: 'area', ph: 'z. B. keine Gewalt, keine Schimpfwörter' },
    ],
    look: [
      { k: 'stil', label: '🖌️ Stil', type: 'chip', opts: OPTS.stil },
      { k: 'farben', label: '🎨 Farben des Films', type: 'colors' },
      { k: 'licht', label: '💡 Licht', type: 'area' },
      { k: 'kamera', label: '🎥 Kamera-Gefühl', type: 'area' },
      { k: 'prompt_vorsatz', label: '✨ Zauberwort für alle Bilder', type: 'area', ph: 'Wird jedem Bild-Auftrag vorangestellt' },
      { k: 'verboten', label: '🚫 Was nie im Bild sein darf', type: 'area' },
    ],
    figuren: [
      { k: 'rolle', label: '⭐ Rolle', type: 'chip', opts: OPTS.rolle },
      { k: 'alter', label: '🎂 Alter', type: 'text' },
      { k: 'aussehen', label: '👤 Aussehen', type: 'area' },
      { k: 'kleidung', label: '👕 Kleidung', type: 'area' },
      { k: 'charakter', label: '💛 Charakter', type: 'area' },
      { k: 'stimme_sprache', label: '🗣️ Spricht', type: 'chip', opts: LANGS },
      { k: 'stimme', label: '🎙️ Stimme', type: 'text', ph: 'z. B. tief und ruhig' },
      { k: 'bild_prompt', label: '✨ Bild-Beschreibung für die KI', type: 'area' },
      { k: 'bild', label: '🖼️ Bild', type: 'image' },
    ],
    orte: [
      { k: 'beschreibung', label: '📝 Beschreibung', type: 'area' },
      { k: 'tageszeit', label: '🕐 Tageszeit', type: 'chip', opts: OPTS.tageszeit },
      { k: 'licht', label: '💡 Licht', type: 'text' },
      { k: 'stimmung', label: '🌈 Stimmung', type: 'text' },
      { k: 'bild_prompt', label: '✨ Bild-Beschreibung für die KI', type: 'area' },
      { k: 'bild', label: '🖼️ Bild', type: 'image' },
    ],
    storyboard: [
      { k: 'einstellung', label: '🔭 Wie nah?', type: 'chip', opts: OPTS.einstellung },
      { k: 'winkel', label: '📐 Blickwinkel', type: 'chip', opts: OPTS.winkel },
      { k: 'bewegung', label: '🎥 Kamera', type: 'chip', opts: OPTS.bewegung },
      { k: 'beschreibung', label: '👁️ Was sieht man?', type: 'area' },
      { k: 'dialog', label: '💬 Wer sagt was?', type: 'text' },
      { k: 'dauer', label: '⏱️ Dauer (Sekunden)', type: 'num' },
      { k: 'bild_prompt', label: '✨ Bild-Beschreibung für die KI', type: 'area' },
      { k: 'bild', label: '🖼️ Bild', type: 'image' },
    ],
  };

  // ------------------------------------------------------------ Zustand
  const ST = {
    pid: null, data: null, version: 0, depts: [], view: 'map', station: null,
    saveTimers: {}, pendingRemote: false, seenFeed: 0, poll: null, wishMode: null,
  };
  const dept = (id) => ST.depts.find((d) => d.id === id);
  const status = (id) => ST.data?.depts?.[id]?.status || 'offen';
  const notify = (msg, err) => (typeof toast === 'function' ? toast(msg, err) : console.log(msg));

  async function api(method, url, body) {
    const r = await fetch(url, {
      method, headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
    if (!r.ok) {
      let m = r.statusText;
      try { m = (await r.json()).detail || m; } catch { /* egal */ }
      throw new Error(m);
    }
    return r.json();
  }

  // ------------------------------------------------------------ Laden & Live-Abgleich
  async function open(pid) {
    ST.pid = pid;
    if (!ST.depts.length) ST.depts = (await api('GET', '/api/studio/departments')).departments;
    await reload();
    ST.seenFeed = Math.max(0, ...(ST.data.verlauf || []).map((v) => v.t));
    renderAll();
    clearInterval(ST.poll);
    ST.poll = setInterval(checkRemote, 1500);
  }

  async function reload() {
    ST.data = await api('GET', `/api/projects/${ST.pid}/studio`);
    ST.version = ST.data.version;
  }

  const editing = () => {
    const a = document.activeElement;
    return a && $('#studioMain').contains(a) && ['INPUT', 'TEXTAREA', 'SELECT'].includes(a.tagName);
  };

  async function checkRemote() {
    if (!ST.pid || Object.keys(ST.saveTimers).length) return;
    try {
      const v = await api('GET', `/api/projects/${ST.pid}/studio/version`);
      if (v.version === ST.version) return;
      if (editing()) { ST.pendingRemote = true; return; }   // beim Tippen nicht neu laden – sonst geht Getipptes verloren
      await reload();
      renderAll();
    } catch { /* Server kurz weg – nächster Versuch */ }
  }

  document.addEventListener('focusout', () => {
    setTimeout(() => {
      if (ST.pendingRemote && !editing() && !Object.keys(ST.saveTimers).length) {
        ST.pendingRemote = false;
        reload().then(renderAll).catch(() => {});
      }
    }, 120);
  });

  function save(sec) {
    clearTimeout(ST.saveTimers[sec]);
    ST.saveTimers[sec] = setTimeout(async () => {
      try {
        const before = ST.version;
        const r = await api('PUT', `/api/projects/${ST.pid}/studio/${sec}`, { data: ST.data[sec], by: 'Mensch' });
        if (r.version === before + 1) ST.version = r.version;   // sonst gab es fremde Änderungen → beim nächsten Abgleich laden
        if (ST.data.depts[sec]?.status === 'offen') { ST.data.depts[sec].status = 'arbeit'; renderSide(); }
      } catch (e) { notify('Speichern fehlgeschlagen: ' + e.message, true); }
      delete ST.saveTimers[sec];
    }, 600);
  }

  // ------------------------------------------------------------ Aktionen
  async function giveTask(deptId, text) {
    await api('POST', `/api/projects/${ST.pid}/tasks`, { dept: deptId, text, by: 'Mensch' });
    await reload();
    renderAll();
    notify(`🤖 Auftrag an ${dept(deptId).agent} geschickt!`);
  }

  async function approve(deptId) {
    await api('POST', `/api/projects/${ST.pid}/studio/${deptId}/status`, { status: 'fertig', by: 'Mensch' });
    await reload();
    notify('⭐ Super! Station geschafft!');
    ST.view = 'map';
    renderAll();
  }

  function nextStation() {
    return ST.depts.find((d) => !INFO[d.id].soon && status(d.id) !== 'fertig') || null;
  }

  function go(view, station = null) {
    ST.view = view;
    ST.station = station;
    ST.wishMode = null;
    renderMain();
    $('#studioMain').scrollTop = 0;
  }

  // ------------------------------------------------------------ Darstellung
  function renderAll() { renderSide(); renderMain(); }

  function renderSide() {
    renderXp();
    renderTeam();
    renderFeed();
  }

  function renderXp() {
    if (!ST.data) return;
    const done = ST.depts.filter((d) => status(d.id) === 'fertig').length;
    const next = nextStation();
    const ch = next ? next.chapter : 4;
    $('#xpLevel').textContent = `Level ${ch} · ${CHAPTERS[ch][0]}`;
    $('#xpStars').textContent = `⭐ ${done}/${ST.depts.length}`;
    $('#xpFill').style.width = (done / ST.depts.length) * 100 + '%';
  }

  function renderTeam() {
    const box = $('#teamList');
    box.innerHTML = '';
    const now = Date.now() / 1000;
    const recent = new Set((ST.data?.verlauf || []).filter((v) => now - v.t < 90).map((v) => v.by));
    const busyAgents = new Set();
    for (const d of ST.depts) if (status(d.id) === 'arbeit') busyAgents.add(ST.data.depts[d.id].by || d.agent);
    for (const t of ST.data?.aufgaben || []) if (t.status === 'arbeit' || t.status === 'offen') busyAgents.add(t.agent);
    for (const name of Object.keys(AGENTS)) {
      const busy = busyAgents.has(name) || recent.has(name);
      box.append(h('div', { class: 'agent' + (busy ? ' busy' : ''), title: name },
        h('div', { class: 'av', text: AGENTS[name] }),
        h('div', { class: 'an', text: name }),
        h('div', { class: 'as', text: busy ? 'arbeitet …' : 'bereit' })));
    }
  }

  function ago(t) {
    const s = Math.max(0, Date.now() / 1000 - t);
    if (s < 60) return 'gerade eben';
    if (s < 3600) return `vor ${Math.floor(s / 60)} min`;
    if (s < 86400) return `vor ${Math.floor(s / 3600)} h`;
    return new Date(t * 1000).toLocaleDateString('de-DE');
  }

  function renderFeed() {
    const box = $('#feed');
    box.innerHTML = '';
    const items = (ST.data?.verlauf || []).slice(-40).reverse();
    if (!items.length) {
      box.append(h('div', { class: 'feed-empty', text: 'Noch ist es ruhig im Studio. Gib dem Team einen Auftrag! 🤖' }));
      return;
    }
    for (const v of items) {
      const d = dept(v.dept);
      box.append(h('div', { class: 'feed-item' + (v.t > ST.seenFeed ? ' fresh' : '') },
        h('span', { class: 'fi-av', text: avatar(v.by) }),
        h('div', null,
          h('b', { text: v.by }), ' ', d ? `${d.icon} ` : '', v.text,
          h('div', { class: 'fi-t', text: ago(v.t) }))));
    }
    ST.seenFeed = Math.max(ST.seenFeed, ...items.map((v) => v.t));
  }

  function renderMain() {
    if (!ST.data) return;
    const main = $('#studioMain');
    main.innerHTML = '';
    if (ST.view === 'station' && ST.station) main.append(renderStation(ST.station));
    else main.append(renderMap());
    renderXp();
  }

  // ---------- Karte
  function renderMap() {
    const wrap = h('div');
    const title = ST.data.idee?.titel || S?.project?.name || 'Dein Film';
    const next = nextStation();
    const TEAM = ['idee', 'drehbuch', 'figuren', 'orte', 'look', 'storyboard', 'stimmen', 'musik', 'untertitel'];
    const busy = (ST.data.aufgaben || []).some((t) => t.status === 'offen' || t.status === 'arbeit');
    const teamOpen = !busy && TEAM.some((id) => status(id) === 'offen' || status(id) === 'arbeit');   // „Bitte anschauen!“ = schon erledigt
    wrap.append(h('div', { class: 'hero' },
      h('h1', null, `🎬 ${title}`, h('small', { text: 'Dein Filmstudio – klick auf eine Station!' })),
      next && h('button', { class: 'big-btn', onclick: () => go('station', next.id) }, `▶ Weiter: ${next.icon} ${next.name}`),
      teamOpen && h('button', {
        class: 'big-btn pink',
        title: 'Alle Stationen, die noch nicht fertig sind, bekommen auf einmal einen Auftrag',
        onclick: teamDialog,
      }, '🤖 Ganzes Team, los!'),
      (ST.data.drehbuch?.szenen || []).length > 0 && h('button', {
        class: 'big-btn gold',
        title: 'Stimmen verteilen, Dialoge aufnehmen, schneiden und das Video rendern – alles auf einmal',
        onclick: () => oneClick('vorschau'),
      }, '🚀 Ein-Klick-Film!')));
    const tb = teamBar();
    if (tb) wrap.append(tb);

    for (const ch of [1, 2, 3, 4]) {
      const stations = h('div', { class: 'stations' });
      for (const d of ST.depts.filter((x) => x.chapter === ch)) {
        const st = status(d.id);
        const soon = !!INFO[d.id].soon;
        stations.append(h('div', {
          class: `station st-${st}` + (next?.id === d.id ? ' next' : '') + (soon && st === 'offen' ? ' soon' : ''),
          title: INFO[d.id].what, onclick: () => go('station', d.id),
        },
          h('span', { class: 's-star', text: '⭐' }),
          h('span', { class: 's-icon', text: d.icon }),
          h('span', { class: 's-name', text: d.name }),
          h('span', { class: 's-state', text: soon && st === 'offen' ? `🔜 ${INFO[d.id].soon}` : STATUS_TEXT[st].replace(/^.. /, '') })));
      }
      wrap.append(h('div', { class: 'chapter' },
        h('div', { class: 'chapter-head' },
          h('div', { class: 'chapter-num', text: ch }),
          h('h2', { text: CHAPTERS[ch][0] }),
          h('span', { class: 'chapter-sub', text: '– ' + CHAPTERS[ch][1] })),
        stations));
    }
    return wrap;
  }

  // ---------- Stationsseite
  function renderStation(id) {
    const d = dept(id);
    const info = INFO[id];
    const st = status(id);
    const wrap = h('div');
    wrap.append(h('div', { class: 'st-top' },
      h('button', { class: 'back-btn', onclick: () => go('map') }, '⬅ Karte'),
      h('div', { class: 'st-title' },
        h('span', { class: 's-icon', text: d.icon }),
        h('div', null, h('h1', { text: d.name }), h('p', { text: info.what }))),
      h('span', { class: `st-badge st-${st}`, text: STATUS_TEXT[st] }),
      timeMachineButton(id)));

    if (info.soon) {
      wrap.append(h('div', { class: 'soon-box' },
        h('span', { class: 'e-icon', text: d.icon }),
        h('h2', { text: `Kommt bald! (${info.soon})` }),
        h('p', { text: info.what }),
        h('p', { text: `Hier wird ${d.agent} ${avatar(d.agent)} arbeiten. Wir bauen diese Abteilung gerade.` })));
      return wrap;
    }
    if (id === 'schnitt') {
      wrap.append(h('div', { class: 'soon-box' },
        h('span', { class: 'e-icon', text: '✂️' }),
        h('h2', { text: 'Ab in den Schneideraum!' }),
        h('p', { text: 'Die Cutterin ✂️ setzt aus Storyboard, Stimmen und Untertiteln automatisch einen Vorab-Film zusammen. Danach kannst du alles selbst verfeinern.' }),
        h('div', { style: 'display:flex;gap:14px;justify-content:center;flex-wrap:wrap;margin-top:14px' },
          h('button', {
            class: 'big-btn gold',
            onclick: async (e) => {
              const b = e.currentTarget;
              b.disabled = true;
              b.textContent = '⏳ Cutterin schneidet …';
              try {
                const r = await api('POST', `/api/projects/${ST.pid}/studio/rohschnitt`, { by: 'Cutterin' });
                notify(`🎬 Rohschnitt fertig: ${Math.round(r.laenge)} Sekunden!`);
                await openProject(ST.pid);      // Zeitleiste neu laden (app.js)
                await loadMedia();
                showView('editor');
              } catch (err) { notify(err.message, true); }
              b.disabled = false;
              b.textContent = '🎬 Rohschnitt bauen';
            },
          }, '🎬 Rohschnitt bauen'),
          h('button', { class: 'big-btn', onclick: () => showView('editor') }, '✂️ Schnitt öffnen'))));
      wrap.append(actionBar(id, st, false));
      return wrap;
    }

    wrap.append(actionBar(id, st, !['bilder', 'veroeffentlichen', 'animation'].includes(id)));   // Bilder malt (noch) kein Agent – du setzt sie ein
    if (info.tip) wrap.append(h('div', { class: 'tip' }, h('span', { text: '💡' }), h('div', null, h('b', { text: 'Tipp: ' }), info.tip)));

    const content = {
      idee: () => objectForm('idee', SCHEMA.idee),
      look: () => objectForm('look', SCHEMA.look),
      figuren: () => listCards('figuren', SCHEMA.figuren, { nameKey: 'name', namePh: 'Name der Figur', addLabel: '➕ Neue Figur', emptyIcon: '🎭' }),
      orte: () => listCards('orte', SCHEMA.orte, { nameKey: 'name', namePh: 'Name des Ortes', addLabel: '➕ Neuer Ort', emptyIcon: '🏰' }),
      drehbuch: renderScript,
      storyboard: renderStoryboard,
      qualitaet: renderReviews,
      stimmen: renderVoices,
      untertitel: renderSubtitles,
      musik: renderMusic,
      bilder: renderImages,
      animation: renderAnimation,
      veroeffentlichen: renderPublish,
    }[id];
    if (content) wrap.append(content());
    return wrap;
  }

  function actionBar(id, st, withAi) {
    const d = dept(id);
    const wishText = h('textarea', { dir: 'auto', placeholder: 'Was soll das Team machen? (Du kannst es auch leer lassen)' });
    const wish = h('div', { class: 'wish-box' + (ST.wishMode ? ' open' : '') }, wishText,
      h('button', {
        class: 'big-btn pink small',
        onclick: async () => {
          const t = wishText.value.trim();
          const text = ST.wishMode === 'revise' ? `Bitte überarbeiten: ${t || 'Mach es noch besser!'}` : t;
          ST.wishMode = null;
          await giveTask(id, text);
        },
      }, '🚀 Los!'));
    const openWish = (mode) => {
      ST.wishMode = ST.wishMode === mode ? null : mode;
      wish.classList.toggle('open', !!ST.wishMode);
      wishText.placeholder = mode === 'revise' ? 'Was soll besser werden?' : 'Was soll das Team machen? (Du kannst es auch leer lassen)';
      if (ST.wishMode) wishText.focus();
    };
    const hint = {
      offen: withAi ? `Fang selbst an – oder lass ${d.agent} ${avatar(d.agent)} das machen!` : 'Leg los – du bist dran! 🎮',
      arbeit: `${d.agent} ${avatar(d.agent)} arbeitet gerade daran. Schau rechts im Live-Verlauf zu!`,
      pruefen: 'Das Team ist fertig. Schau es dir an! Passt alles?',
      fertig: 'Diese Station ist geschafft. Du kannst trotzdem noch etwas ändern.',
    }[st];
    return h('div', { class: 'action-bar' },
      h('div', { class: 'hint', text: hint }),
      withAi && h('button', { class: 'big-btn pink small', onclick: () => openWish('task') }, `🤖 ${d.agent}, mach das!`),
      st !== 'offen' && withAi && h('button', { class: 'big-btn ghost small', onclick: () => openWish('revise') }, '🔁 Noch besser machen'),
      st !== 'fertig' && h('button', { class: 'big-btn small', onclick: () => approve(id) }, '✅ Passt! Fertig'),
      wish);
  }

  // ---------- Formular-Bausteine
  const optVal = (o) => (Array.isArray(o) ? o[0] : o);
  const optLabel = (o) => (Array.isArray(o) ? o[1] : o);

  function field(obj, f, sec, onChange) {
    const changed = () => { save(sec); onChange?.(); };
    const v = obj[f.k];
    let control;
    switch (f.type) {
      case 'text':
        control = h('input', { type: 'text', dir: 'auto', value: v ?? '', placeholder: f.ph || '', oninput: (e) => { obj[f.k] = e.target.value; changed(); } });
        break;
      case 'num':
        control = h('input', { type: 'number', min: 0, step: 0.5, value: v ?? '', oninput: (e) => { obj[f.k] = e.target.value === '' ? null : +e.target.value; changed(); } });
        break;
      case 'area':
        control = h('textarea', { dir: 'auto', value: v ?? '', placeholder: f.ph || '', oninput: (e) => { obj[f.k] = e.target.value; changed(); } });
        break;
      case 'chip':
      case 'chips': {
        control = h('div', { class: 'chips' });
        const multi = f.type === 'chips';
        for (const o of f.opts) {
          const val = optVal(o);
          const on = multi ? (v || []).includes(val) : v === val;
          control.append(h('span', {
            class: 'chip' + (on ? ' on' : ''), text: optLabel(o),
            onclick: (e) => {
              if (multi) {
                const arr = new Set(obj[f.k] || []);
                arr.has(val) ? arr.delete(val) : arr.add(val);
                obj[f.k] = [...arr];
                e.target.classList.toggle('on');
              } else {
                obj[f.k] = obj[f.k] === val ? '' : val;
                control.querySelectorAll('.chip').forEach((c) => c.classList.remove('on'));
                if (obj[f.k] === val) e.target.classList.add('on');
              }
              changed();
            },
          }));
        }
        break;
      }
      case 'colors': {
        control = h('div', { class: 'colors' });
        const draw = () => {
          control.innerHTML = '';
          (obj[f.k] || []).forEach((c, i) => control.append(h('input', {
            type: 'color', value: c, title: 'Klick = ändern, Doppelklick = entfernen',
            oninput: (e) => { obj[f.k][i] = e.target.value; changed(); },
            ondblclick: () => { obj[f.k].splice(i, 1); draw(); changed(); },
          })));
          control.append(h('button', {
            class: 'tool-btn', text: '+', title: 'Farbe hinzufügen',
            onclick: () => { obj[f.k] = [...(obj[f.k] || []), '#1ff4ff']; draw(); changed(); },
          }));
        };
        draw();
        break;
      }
      case 'image': {
        const prev = h('div', { class: 'img-prev', text: v ? '' : '🖼️' });
        if (v) prev.style.backgroundImage = `url("${v}")`;
        const file = h('input', {
          type: 'file', accept: 'image/*', hidden: true,
          onchange: async (e) => {
            const fl = e.target.files[0];
            if (!fl) return;
            try {
              const item = await uploadFile(fl);       // aus app.js
              obj[f.k] = '/media/' + encodeURIComponent(item.file);
              prev.textContent = '';
              prev.style.backgroundImage = `url("${obj[f.k]}")`;
              changed();
              loadMedia?.();
            } catch (err) { notify(err.message, true); }
          },
        });
        control = h('div', { class: 'img-box' }, prev,
          h('div', { style: 'display:flex;flex-direction:column;gap:6px' },
            h('button', { class: 'big-btn ghost small', onclick: () => file.click() }, '📁 Bild wählen'),
            v && h('button', { class: 'big-btn ghost small', onclick: () => { obj[f.k] = ''; changed(); renderMain(); } }, '✕ Entfernen'),
            h('small', { class: 'dim', text: 'Später malt der Bildmaler 🖌️ das Bild automatisch.' })),
          file);
        break;
      }
      case 'select':
        control = h('select', {
          onchange: (e) => { obj[f.k] = e.target.value; changed(); },
        }, ...f.opts().map(([val, label]) => h('option', { value: val, text: label, selected: (v || '') === val })));
        break;
      default:
        control = h('span', { text: '?' });
    }
    const isInput = ['text', 'num', 'area', 'select'].includes(f.type);
    return h(isInput ? 'label' : 'div', { class: 'f' }, h('span', { text: f.label }), control);
  }

  function objectForm(sec, schema) {
    const obj = ST.data[sec];
    const card = h('div', { class: 'card' });
    const grid = h('div', { class: 'grid-2' });
    for (const f of schema) {
      const el = field(obj, f, sec);
      if (f.type === 'area' || f.type === 'chip' || f.type === 'chips' || f.type === 'colors') card.append(el);
      else grid.append(el);
    }
    card.prepend(grid);
    return card;
  }

  function cardTools(list, i, sec) {
    return h('div', { class: 'card-tools' },
      i > 0 && h('button', { class: 'tool-btn', title: 'Nach oben', text: '▲', onclick: () => { [list[i - 1], list[i]] = [list[i], list[i - 1]]; save(sec); renderMain(); } }),
      i < list.length - 1 && h('button', { class: 'tool-btn', title: 'Nach unten', text: '▼', onclick: () => { [list[i + 1], list[i]] = [list[i], list[i + 1]]; save(sec); renderMain(); } }),
      h('button', {
        class: 'tool-btn del', title: 'Löschen', text: '🗑',
        onclick: () => { if (confirm('Wirklich löschen?')) { list.splice(i, 1); save(sec); renderMain(); } },
      }));
  }

  function listCards(sec, schema, o) {
    const list = ST.data[sec];
    const wrap = h('div');
    if (!list.length) wrap.append(h('div', { class: 'empty-big' }, h('span', { class: 'e-icon', text: o.emptyIcon }), 'Hier ist noch niemand. Leg los oder frag das KI-Team!'));
    list.forEach((item, i) => {
      item.id ||= uid();
      const grid = h('div', { class: 'grid-2' });
      const big = [];
      for (const f of schema) {
        const el = field(item, f, sec);
        if (['area', 'chip', 'chips', 'image'].includes(f.type)) big.push(el); else grid.append(el);
      }
      wrap.append(h('div', { class: 'card' },
        h('div', { class: 'card-head' },
          h('span', { class: 'num', text: `#${i + 1}` }),
          h('input', { class: 'title-input', type: 'text', dir: 'auto', value: item[o.nameKey] || '', placeholder: o.namePh, oninput: (e) => { item[o.nameKey] = e.target.value; save(sec); } }),
          cardTools(list, i, sec)),
        grid, ...big));
    });
    wrap.append(h('button', { class: 'add-btn', onclick: () => { list.push({ id: uid() }); save(sec); renderMain(); } }, o.addLabel));
    return wrap;
  }

  // ---------- Drehbuch
  function renderScript() {
    const sc = ST.data.drehbuch;
    sc.szenen ||= [];
    const wrap = h('div');
    wrap.append(h('div', { class: 'card' },
      field(sc, { k: 'logline', label: '⚡ Die Geschichte in einem Satz', type: 'text', ph: 'Wer will was – und was steht im Weg?' }, 'drehbuch'),
      field(sc, { k: 'zusammenfassung', label: '📖 Zusammenfassung', type: 'area' }, 'drehbuch')));

    const figOpts = () => [['', '— Erzähler / Aktion —'], ...ST.data.figuren.map((f) => [f.id, f.name || 'Ohne Namen'])];
    const ortOpts = () => [['', '— Ort wählen —'], ...ST.data.orte.map((o) => [o.id, o.name || 'Ohne Namen'])];

    if (!sc.szenen.length) wrap.append(h('div', { class: 'empty-big' }, h('span', { class: 'e-icon', text: '✍️' }), 'Noch keine Szenen. Schreib die erste – oder frag den Autor!'));
    sc.szenen.forEach((s, i) => {
      s.id ||= uid();
      s.zeilen ||= [];
      const lines = h('div', { class: 'lines' });
      s.zeilen.forEach((z, j) => {
        z.id ||= uid();
        lines.append(h('div', { class: 'line-row' },
          h('select', { onchange: (e) => { z.figur_id = e.target.value; save('drehbuch'); } },
            ...figOpts().map(([v, l]) => h('option', { value: v, text: l, selected: (z.figur_id || '') === v }))),
          h('input', { type: 'text', dir: 'auto', value: z.text || '', placeholder: 'Was wird gesagt oder getan?', oninput: (e) => { z.text = e.target.value; save('drehbuch'); } }),
          h('input', { type: 'text', dir: 'auto', value: z.gefuehl || '', placeholder: 'Gefühl 😊', oninput: (e) => { z.gefuehl = e.target.value; save('drehbuch'); } }),
          h('button', { class: 'tool-btn del', text: '✕', title: 'Zeile löschen', onclick: () => { s.zeilen.splice(j, 1); save('drehbuch'); renderMain(); } })));
      });
      lines.append(h('button', { class: 'add-line', onclick: () => { s.zeilen.push({ id: uid(), figur_id: '', text: '' }); save('drehbuch'); renderMain(); } }, '➕ Zeile'));

      wrap.append(h('div', { class: 'card' },
        h('div', { class: 'card-head' },
          h('span', { class: 'num', text: `Szene ${i + 1}` }),
          h('input', { class: 'title-input', type: 'text', dir: 'auto', value: s.titel || '', placeholder: 'Titel der Szene', oninput: (e) => { s.titel = e.target.value; save('drehbuch'); } }),
          cardTools(sc.szenen, i, 'drehbuch')),
        h('div', { class: 'grid-2' },
          field(s, { k: 'ort_id', label: '🏰 Ort', type: 'select', opts: ortOpts }, 'drehbuch'),
          field(s, { k: 'tageszeit', label: '🕐 Tageszeit', type: 'chip', opts: OPTS.tageszeit }, 'drehbuch')),
        field(s, { k: 'handlung', label: '🎬 Was passiert?', type: 'area' }, 'drehbuch'),
        h('div', { class: 'f' }, h('span', { text: '💬 Dialog & Aktion' }), lines)));
    });
    wrap.append(h('button', { class: 'add-btn', onclick: () => { sc.szenen.push({ id: uid(), titel: '', zeilen: [] }); save('drehbuch'); renderMain(); } }, '➕ Neue Szene'));
    return wrap;
  }

  // ---------- Storyboard
  function renderStoryboard() {
    const shots = ST.data.storyboard;
    const scenes = ST.data.drehbuch.szenen || [];
    const wrap = h('div');
    if (!scenes.length && !shots.length) {
      wrap.append(h('div', { class: 'empty-big' }, h('span', { class: 'e-icon', text: '🎬' }), 'Zuerst braucht es ein Drehbuch mit Szenen. Dann kann die Kamera planen!'));
      return wrap;
    }
    const groups = scenes.map((s, i) => ({ id: s.id, label: `Szene ${i + 1}: ${s.titel || ''}` }));
    if (shots.some((x) => !scenes.find((s) => s.id === x.szene_id))) groups.push({ id: null, label: 'Ohne Szene' });
    let total = 0;
    for (const g of groups) {
      wrap.append(h('div', { class: 'shot-scene', text: `🎬 ${g.label}` }));
      const mine = shots.filter((x) => (g.id ? x.szene_id === g.id : !scenes.find((s) => s.id === x.szene_id)));
      mine.forEach((shot, n) => {
        shot.id ||= uid();
        total += +shot.dauer || 0;
        const idx = shots.indexOf(shot);
        const grid = h('div', { class: 'grid-2' });
        const big = [];
        for (const f of SCHEMA.storyboard) {
          const el = field(shot, f, 'storyboard');
          if (['area', 'chip', 'image'].includes(f.type)) big.push(el); else grid.append(el);
        }
        wrap.append(h('div', { class: 'card' },
          h('div', { class: 'card-head' },
            h('span', { class: 'num', text: `📷 Einstellung ${n + 1}` }),
            h('span', { style: 'flex:1' }),
            cardTools(shots, idx, 'storyboard')),
          grid, ...big));
      });
      if (g.id) {
        wrap.append(h('button', {
          class: 'add-line', style: 'margin-bottom:10px',
          onclick: () => {
            const lastIdx = shots.map((x) => x.szene_id).lastIndexOf(g.id);
            const shot = { id: uid(), szene_id: g.id, einstellung: 'Halbtotale', dauer: 4 };
            shots.splice(lastIdx < 0 ? shots.length : lastIdx + 1, 0, shot);
            save('storyboard');
            renderMain();
          },
        }, '➕ Einstellung'));
      }
    }
    wrap.prepend(h('div', { class: 'tip' }, h('span', { text: '⏱️' }), h('div', null, h('b', { text: 'Filmlänge laut Storyboard: ' }), `${Math.round(total)} Sekunden · ${shots.length} Einstellungen`)));
    return wrap;
  }

  // ---------- Stimmen
  const player = new Audio();
  function play(url) { player.src = url; player.play().catch(() => {}); }
  const LANG_NAME = { de: 'Deutsch', en: 'English', fa: 'فارسی' };
  const SPEEDS = [[0.85, '🐢 Langsam'], [1, 'Normal'], [1.15, '🐇 Schnell']];
  const PITCHES = [[-3, '🐻 Tief'], [0, 'Normal'], [3, '🐦 Hoch'], [5, '🧒 Kind']];
  const SAMPLE = { de: 'Hallo! So klingt meine Stimme.', en: 'Hello! This is how my voice sounds.', fa: 'سلام! صدای من این‌طوری است.' };

  function guessGender(f) {
    const t = `${f.aussehen || ''} ${f.charakter || ''} ${f.stimme || ''} ${f.rolle || ''}`.toLowerCase();
    const fem = (t.match(/\b(sie|ihre|ihr|frau|mädchen|tochter|mutter|oma|großmutter|schwester|tante|weiblich|dame)\b/g) || []).length;
    const mal = (t.match(/\b(er|sein|seine|mann|junge|sohn|vater|opa|großvater|bruder|onkel|männlich|herr)\b/g) || []).length;
    return fem > mal ? 'f' : 'm';
  }

  function autoCast() {
    const cast = (ST.data.stimmen.besetzung ||= {});
    const used = new Set();
    for (const f of ST.data.figuren) {
      const lang = f.stimme_sprache || 'de';
      const g = guessGender(f);
      const rank = { high: 0, medium: 1, low: 2, x_low: 3 };
      const pool = ST.voices.filter((v) => v.language === lang && v.gender === g && !v.note)
        .sort((a, b) => (rank[a.quality] ?? 9) - (rank[b.quality] ?? 9));
      const pick = pool.find((v) => !used.has(v.id)) || pool[0] || ST.voices.find((v) => v.language === lang);
      if (!pick) continue;
      used.add(pick.id);
      const id = pick.speakers ? `${pick.id}:neutral` : pick.id;
      // zweite Stimme für Zeilen in einer anderen Sprache (z. B. Farsi)
      const other = {};
      for (const L of ['de', 'en', 'fa']) {
        if (L === lang) continue;
        const alt = ST.voices.filter((v) => v.language === L && v.gender === g).sort((a, b) => (rank[a.quality] ?? 9) - (rank[b.quality] ?? 9))[0];
        if (alt) other[`voice_${L}`] = alt.id;
      }
      const age = parseInt(String(f.alter || '').match(/\d+/)?.[0] || '99', 10);
      cast[f.id] = { ...(cast[f.id] || {}), voice: id, speed: cast[f.id]?.speed || 1, ...other };
      if (age < 13 && cast[f.id].pitch === undefined) cast[f.id].pitch = 4;
    }
    save('stimmen');
    renderMain();
    notify('🪄 Stimmen verteilt! Hör sie dir an.');
  }

  function voiceOptions(selected) {
    const sel = h('select');
    sel.append(h('option', { value: '', text: '— Stimme wählen —' }));
    for (const L of ['de', 'en', 'fa']) {
      const grp = h('optgroup', { label: LANG_NAME[L] });
      for (const v of ST.voices.filter((x) => x.language === L)) {
        const sym = v.gender === 'f' ? '♀' : v.gender === 'm' ? '♂' : '•';
        const q = { high: '★★★', medium: '★★', low: '★', x_low: '☆' }[v.quality] || '';
        if (v.speakers) {
          for (const sp of v.speakers) grp.append(h('option', { value: `${v.id}:${sp}`, text: `${sym} ${v.name} – ${sp} ${q}`, selected: selected === `${v.id}:${sp}` }));
        } else grp.append(h('option', { value: v.id, text: `${sym} ${v.name} ${q}`, selected: selected === v.id }));
      }
      sel.append(grp);
    }
    return sel;
  }

  // Aussprache: so wird die Zeile gesprochen (Untertitel bleibt der normale Text)
  function sayInput(z) {
    const line = (ST.data.drehbuch.szenen || []).flatMap((s) => s.zeilen || []).find((x) => x.id === z.id);
    if (!line) return null;
    const inp = h('input', { type: 'text', dir: 'auto', class: 'say-input', placeholder: '🗣️ Aussprache (nur wenn die Stimme es falsch sagt)' });
    inp.value = line.sprechtext || '';
    inp.addEventListener('input', () => { line.sprechtext = inp.value.trim(); if (!line.sprechtext) delete line.sprechtext; save('drehbuch'); });
    return inp;
  }

  async function preview(voice, text, speed, btn, pitch = 0) {
    if (!voice) { notify('Erst eine Stimme wählen 🙂'); return; }
    btn.disabled = true;
    const old = btn.textContent;
    btn.textContent = '⏳ …';
    try {
      const r = await api('POST', '/api/tts/preview', { voice, text, speed, pitch });
      play(r.url);
    } catch (e) { notify(e.message, true); }
    btn.disabled = false;
    btn.textContent = old;
  }

  function renderVoices() {
    const wrap = h('div');
    if (!ST.voices) {
      api('GET', '/api/tts/voices').then((v) => { ST.voices = v; renderMain(); }).catch((e) => notify(e.message, true));
      wrap.append(h('div', { class: 'empty-big' }, h('span', { class: 'e-icon', text: '🎙️' }), 'Lade Stimmen …'));
      return wrap;
    }
    const sd = (ST.data.stimmen ||= {});
    const cast = (sd.besetzung ||= {});
    const recorded = sd.zeilen || {};
    const figs = ST.data.figuren;
    if (!figs.length) {
      wrap.append(h('div', { class: 'empty-big' }, h('span', { class: 'e-icon', text: '🎭' }), 'Zuerst braucht es Figuren. Dann bekommen sie Stimmen!'));
      return wrap;
    }
    const allLines = (ST.data.drehbuch.szenen || []).flatMap((s, i) => (s.zeilen || []).map((z) => ({ ...z, sceneNo: i + 1, sceneTitle: s.titel })))
      .filter((z) => z.figur_id && (z.text || '').trim());
    const done = allLines.filter((z) => recorded[z.id]).length;

    wrap.append(h('div', { class: 'action-bar' },
      h('div', { class: 'hint', text: `${done} von ${allLines.length} Zeilen aufgenommen` }),
      h('button', { class: 'big-btn gold small', onclick: autoCast }, '🪄 Stimmen automatisch verteilen'),
      h('button', {
        class: 'big-btn small',
        onclick: async () => {
          try {
            await api('POST', `/api/projects/${ST.pid}/studio/stimmen/render`, { by: 'Sprecher-Regie' });
            notify('🎙️ Aufnahme läuft! Schau rechts im Live-Verlauf.');
          } catch (e) { notify(e.message, true); }
        },
      }, '🎙️ Alle Dialoge aufnehmen')));

    for (const f of figs) {
      const c = (cast[f.id] ||= { voice: '', speed: 1 });
      const lang = f.stimme_sprache || 'de';
      const myLine = allLines.find((z) => z.figur_id === f.id)?.text || SAMPLE[lang];
      const sel = voiceOptions(c.voice);
      sel.addEventListener('change', () => { c.voice = sel.value; save('stimmen'); });
      const speeds = h('div', { class: 'chips' });
      for (const [val, label] of SPEEDS) {
        speeds.append(h('span', {
          class: 'chip' + (Math.abs((c.speed || 1) - val) < 0.01 ? ' on' : ''), text: label,
          onclick: (e) => { c.speed = val; speeds.querySelectorAll('.chip').forEach((x) => x.classList.remove('on')); e.target.classList.add('on'); save('stimmen'); },
        }));
      }
      const pitches = h('div', { class: 'chips' });
      for (const [val, label] of PITCHES) {
        pitches.append(h('span', {
          class: 'chip' + ((c.pitch || 0) === val ? ' on' : ''), text: label,
          onclick: (e) => { c.pitch = val; pitches.querySelectorAll('.chip').forEach((x) => x.classList.remove('on')); e.target.classList.add('on'); save('stimmen'); },
        }));
      }
      const btn = h('button', { class: 'big-btn pink small' }, '▶ Probe hören');
      btn.onclick = () => preview(c.voice, myLine, c.speed || 1, btn, c.pitch || 0);
      const lines = allLines.filter((z) => z.figur_id === f.id);
      wrap.append(h('div', { class: 'card' },
        h('div', { class: 'card-head' },
          h('span', { class: 'num', text: '🎭' }),
          h('div', { style: 'flex:1' }, h('div', { style: 'font-size:19px;font-weight:800', text: f.name || 'Ohne Namen' }),
            h('div', { class: 'dim', text: `${f.rolle || ''} · spricht ${LANG_NAME[lang] || lang}${f.stimme ? ' · „' + f.stimme + '“' : ''}` }))),
        h('div', { class: 'grid-2' },
          h('label', { class: 'f' }, h('span', { text: '🎙️ Stimme' }), sel),
          h('div', { class: 'f' }, h('span', { text: '⏩ Tempo' }), speeds),
          h('div', { class: 'f' }, h('span', { text: '🎚️ Stimmhöhe' }), pitches)),
        btn,
        lines.length ? h('div', { class: 'lines', style: 'margin-top:12px' },
          ...lines.map((z) => h('div', { class: 'feed-item' },
            recorded[z.id]
              ? h('button', { class: 'tool-btn', text: '▶', title: 'Abspielen', onclick: () => play(recorded[z.id].url) })
              : h('span', { class: 'tool-btn', style: 'display:grid;place-items:center;opacity:.4', text: '·', title: 'Noch nicht aufgenommen' }),
            h('div', { dir: 'auto', style: 'flex:1' }, h('span', { class: 'dim', text: `Szene ${z.sceneNo} · ` }), z.text,
              z.gefuehl ? h('span', { class: 'dim', text: `  (${z.gefuehl})` }) : null,
              sayInput(z))))) : null));
    }
    return wrap;
  }

  // ---------- Zeitmaschine: frühere Versionen eines Bereichs zurückholen
  function timeMachineButton(sec) {
    const btn = h('button', { class: 'back-btn time-btn', hidden: true, title: 'Frühere Version zurückholen', onclick: () => openTimeMachine(sec) }, '⏪ Früher');
    api('GET', `/api/projects/${ST.pid}/studio/${sec}/verlauf`)
      .then((list) => { btn.hidden = !list.length; btn.dataset.n = list.length; }).catch(() => {});
    return btn;
  }

  async function openTimeMachine(sec) {
    let dlg = document.getElementById('dlgTime');
    if (!dlg) {
      dlg = h('dialog', { id: 'dlgTime', class: 'oneclick time-dialog' });
      document.body.append(dlg);
    }
    dlg.innerHTML = '';
    const list = h('div', { class: 'time-list' });
    dlg.append(h('h2', { text: `⏪ Zeitmaschine · ${dept(sec)?.name || sec}` }),
      h('p', { class: 'dim', text: 'Hol eine frühere Version zurück. Keine Angst: der jetzige Stand bleibt hier gespeichert.' }),
      list,
      h('div', { class: 'oc-buttons' }, h('button', { class: 'big-btn ghost small', onclick: () => dlg.close() }, '✖ Schließen')));
    dlg.showModal();
    try {
      await flushSave(sec);
      const entries = await api('GET', `/api/projects/${ST.pid}/studio/${sec}/verlauf`);
      if (!entries.length) list.append(h('div', { class: 'empty-big' }, 'Noch keine früheren Versionen.'));
      for (const e of entries) {
        list.append(h('div', { class: 'time-row' },
          h('span', { class: 'time-when', text: `🕐 ${ago(e.t)}` }),
          h('span', { class: 'time-who', text: e.by ? `${avatar(e.by)} ${e.by}` : '' }),
          h('span', { class: 'time-info dim', text: e.info }),
          h('button', { class: 'big-btn small', onclick: async (ev) => {
            ev.target.disabled = true;
            try {
              await api('POST', `/api/projects/${ST.pid}/studio/${sec}/zurueck`, { t: e.t, by: 'Mensch' });
              dlg.close();
              await reload();
              renderAll();
              notify('⏪ Frühere Version ist zurück!');
            } catch (err) { notify(err.message, true); ev.target.disabled = false; }
          } }, '↩️ Zurückholen')));
      }
    } catch (err) { notify(err.message, true); }
  }

  // ---------- Ganzes Team, los!
  // Fortschritt der letzten „Ganzes Team“-Runde: eine Station nach der anderen wird grün
  function teamBar() {
    const tasks = (ST.data.aufgaben || []).filter((t) => t.gruppe);
    if (!tasks.length) return null;
    const last = tasks.reduce((a, b) => (b.created > a.created ? b : a)).gruppe;
    const group = tasks.filter((t) => t.gruppe === last && t.status !== 'abgebrochen').sort((a, b) => a.created - b.created);
    const done = group.filter((t) => t.status === 'fertig').length;
    const left = group.filter((t) => t.status === 'offen' || t.status === 'arbeit');
    if (!left.length) return null;                                  // Runde vorbei → Leiste weg
    const now = group.find((t) => t.status === 'arbeit') || left[0];
    const d = dept(now.dept);
    return h('div', { class: 'team-bar' },
      h('div', { class: 'team-bar-head' },
        h('b', { text: `🤖 Team arbeitet: ${done} von ${group.length} fertig` }),
        h('span', { class: 'dim', text: `${now.status === 'arbeit' ? 'gerade' : 'als Nächstes'}: ${d.icon} ${d.name} (${d.agent})` }),
        h('button', { class: 'big-btn ghost small team-stop', title: 'Alle Aufträge dieser Runde, die noch nicht fertig sind, zurücknehmen',
          onclick: async (ev) => {
            if (!confirm('Team stoppen? Was schon fertig ist, bleibt.')) return;
            ev.target.disabled = true;
            try {
              for (const t of left) await api('PATCH', `/api/projects/${ST.pid}/tasks/${t.id}`, { status: 'abgebrochen', by: 'Mensch' });
              await reload(); renderAll(); notify('✋ Team gestoppt – du kannst jederzeit neu starten.');
            } catch (e) { notify(e.message, true); ev.target.disabled = false; }
          } }, '✖ Team stoppen')),
      h('div', { class: 'team-dots' }, ...group.map((t) => h('span', {
        class: 'team-dot ' + t.status, title: `${dept(t.dept).name}: ${t.status}`, text: dept(t.dept).icon }))));
  }

  function teamDialog() {
    document.getElementById('dlgTeam')?.remove();
    const fresh = !(ST.data.idee?.titel || '').trim();
    const langs = new Set(ST.data.idee?.sprachen?.length ? ST.data.idee.sprachen : ['de']);
    let len = ST.data.idee?.laenge_sek || 60;
    const chip = (label, on, click) => { const b = h('button', { class: 'mchip team-chip' + (on ? ' on' : ''), onclick: click }, label); return b; };
    const langRow = h('div', { class: 'team-row' }, ...[['de', '🇩🇪 Deutsch'], ['en', '🇬🇧 Englisch'], ['fa', '🇮🇷 Farsi']].map(([k, l]) =>
      chip(l, langs.has(k), (ev) => {
        if (langs.has(k) && langs.size > 1) langs.delete(k); else langs.add(k);
        ev.target.classList.toggle('on', langs.has(k));
      })));
    const lenRow = h('div', { class: 'team-row' }, ...[30, 60, 90, 120, 180].map((s) =>
      chip(s < 60 ? `${s} s` : `${s / 60} min`.replace('1.5', '1½'), s === len, (ev) => {
        len = s; lenRow.querySelectorAll('button').forEach((b) => b.classList.toggle('on', b === ev.target));
      })));
    const wish = h('textarea', { class: 'team-wish', dir: 'auto', maxlength: 600,
      placeholder: fresh ? 'Worum geht es? z. B. „Ein kleiner Drache hat Angst vor Feuer …“ (oder leer lassen – das Team erfindet etwas)'
                         : 'Hast du einen Wunsch fürs Team? (Du kannst es auch leer lassen)' });
    const dlg = h('dialog', { id: 'dlgTeam', class: 'oneclick team-dialog' },
      h('h2', { text: '🤖 Ganzes Team, los!' }),
      h('p', { class: 'dim', text: 'Alle Stationen, die noch nicht fertig sind, fangen gleichzeitig an. Du kannst danach alles anschauen und ändern.' }),
      wish,
      fresh && h('div', { class: 'team-label', text: '🗣️ Sprachen' }), fresh && langRow,
      fresh && h('div', { class: 'team-label', text: '⏱️ Wie lang?' }), fresh && lenRow,
      h('div', { class: 'oc-buttons' },
        h('button', { class: 'big-btn gold', onclick: async (ev) => {
          ev.target.disabled = true;
          try {
            const body = { text: wish.value, by: 'Mensch' };
            if (fresh) Object.assign(body, { sprachen: [...langs], laenge_sek: len });
            const r = await api('POST', `/api/projects/${ST.pid}/tasks/team`, body);
            dlg.close();
            await reload(); renderAll();
            notify(`🤖 ${r.auftraege.length} Aufträge ans Team geschickt – schau zu, wie es arbeitet!`);
          } catch (e) { notify(e.message, true); ev.target.disabled = false; }
        } }, '🚀 Los!'),
        h('button', { class: 'big-btn ghost small', onclick: () => dlg.close() }, '✖')));
    document.body.append(dlg);
    dlg.showModal();
    wish.focus();
  }

  // ---------- Ein-Klick-Film
  let oneClickTimer = null;
  function oneClickDialog() {
    let dlg = document.getElementById('dlgOneClick');
    if (dlg) return dlg;
    dlg = h('dialog', { id: 'dlgOneClick', class: 'oneclick' },
      h('h2', { text: '🚀 Ein-Klick-Film' }),
      h('div', { class: 'oc-steps' }),
      h('div', { class: 'progress' }, h('div', { class: 'progress-fill' })),
      h('p', { class: 'oc-text dim' }),
      h('video', { class: 'oc-video', controls: true, hidden: true }),
      h('div', { class: 'oc-buttons' },
        h('button', { class: 'big-btn gold small oc-hd', hidden: true, onclick: () => oneClick('hd') }, '💎 Jetzt in HD'),
        h('button', { class: 'big-btn ghost small', onclick: () => dlg.close() }, '✖ Schließen')));
    document.body.append(dlg);
    return dlg;
  }

  function drawOneClick(dlg, j) {
    const icon = { wartet: '⚪', 'läuft': '⏳', fertig: '✅', fehler: '❌' };
    const steps = dlg.querySelector('.oc-steps');
    steps.replaceChildren(...j.steps.map((s) => h('div', { class: `oc-step oc-${s.state === 'läuft' ? 'run' : s.state}` },
      h('span', { class: 'oc-icon', text: s.icon }),
      h('span', { class: 'oc-name', text: s.name }),
      h('span', { class: 'oc-note dim', text: s.note || '' }),
      h('span', { class: 'oc-state', text: icon[s.state] || '' }))));
    dlg.querySelector('.progress-fill').style.width = Math.round((j.progress || 0) * 100) + '%';
    const text = dlg.querySelector('.oc-text');
    const video = dlg.querySelector('.oc-video');
    if (j.error) text.textContent = '❌ ' + j.error;
    else if (j.running) text.textContent = `Das Team arbeitet … ${Math.round((j.progress || 0) * 100)} %`;
    else if (j.file) {
      const fc = j.filmcheck;
      text.textContent = `🎉 Fertig in ${j.seconds} Sekunden!` +
        (fc ? (fc.ok ? `  ·  🎯 Film-Check ${fc.gut}/${fc.von} ✅` : `  ·  🎯 Film-Check ${fc.gut}/${fc.von} ⚠️ – schau in „Qualität“`) : '');
      if (video.getAttribute('src') !== j.file) { video.src = j.file; video.hidden = false; }
      dlg.querySelector('.oc-hd').hidden = j.quality === 'hd';
    }
  }

  async function oneClick(quality) {
    const dlg = oneClickDialog();
    dlg.querySelector('.oc-video').hidden = true;
    dlg.querySelector('.oc-video').removeAttribute('src');
    dlg.querySelector('.oc-hd').hidden = true;
    if (!dlg.open) dlg.showModal();
    try {
      for (const sec of Object.keys(ST.saveTimers)) await flushSave(sec);
      if (typeof S !== 'undefined' && S.saveTimer) await saveNow();
      drawOneClick(dlg, await api('POST', `/api/projects/${ST.pid}/studio/ein-klick`, { quality, by: 'Mensch' }));
    } catch (e) { dlg.querySelector('.oc-text').textContent = '❌ ' + e.message; return; }
    clearInterval(oneClickTimer);
    oneClickTimer = setInterval(async () => {
      const j = await api('GET', `/api/projects/${ST.pid}/studio/ein-klick`).catch(() => null);
      if (!j) return;
      drawOneClick(dlg, j);
      if (!j.running) {
        clearInterval(oneClickTimer);
        if (typeof S !== 'undefined' && S.project?.id === ST.pid) { await openProject(ST.pid); await loadMedia(); }
      }
    }, 700);
  }

  // ---------- Bilder
  function imagePrompt(shot) {
    const look = ST.data.look || {};
    return [look.prompt_vorsatz, shot.bild_prompt || shot.beschreibung, look.stil && `style: ${look.stil}`]
      .filter(Boolean).join(', ');
  }

  function renderImages() {
    const wrap = h('div');
    const shots = ST.data.storyboard || [];
    if (!shots.length) {
      wrap.append(h('div', { class: 'empty-big' }, h('span', { class: 'e-icon', text: '🎬' }), 'Zuerst plant die Kamera die Einstellungen (Storyboard).'));
      return wrap;
    }
    const done = shots.filter((x) => x.bild).length;
    wrap.append(h('div', { class: 'card' },
      h('div', { class: 'card-head' }, h('span', { class: 'num', text: '🖼️' }),
        h('div', { style: 'flex:1;font-size:19px;font-weight:800', text: `${done} von ${shots.length} Bildern fertig` })),
      h('div', { class: 'progress big' }, h('div', { class: 'progress-fill', style: `width:${Math.round(done / shots.length * 100)}%` })),
      h('div', { class: 'how-row' },
        h('div', { class: 'how' }, h('b', { text: '1' }), '📋 Bild-Text kopieren'),
        h('div', { class: 'how' }, h('b', { text: '2' }), '🎨 in ein Mal-Programm einfügen – oder selbst malen'),
        h('div', { class: 'how' }, h('b', { text: '3' }), '📁 Bild hier einsetzen'))));

    const sceneNo = Object.fromEntries((ST.data.drehbuch.szenen || []).map((sc, i) => [sc.id, i + 1]));
    const grid = h('div', { class: 'shot-grid' });
    const perScene = {};
    shots.forEach((shot) => {
      const sn = sceneNo[shot.szene_id] || '?';
      perScene[sn] = (perScene[sn] || 0) + 1;
      const img = h('div', { class: 'shot-img' + (shot.bild ? '' : ' empty'), text: shot.bild ? '' : '🖼️' });
      if (shot.bild) img.style.backgroundImage = `url("${shot.bild}")`;
      const file = h('input', { type: 'file', accept: 'image/*', hidden: true });
      file.addEventListener('change', async () => {
        const fl = file.files[0];
        if (!fl) return;
        try {
          const item = await uploadFile(fl);             // aus app.js
          shot.bild = '/media/' + encodeURIComponent(item.file);
          save('storyboard');
          renderMain();
          notify('🖼️ Bild eingesetzt!');
          loadMedia?.();
        } catch (err) { notify(err.message, true); }
      });
      grid.append(h('div', { class: 'shot-tile' + (shot.bild ? ' has' : '') },
        img,
        h('div', { class: 'shot-cap' },
          h('b', { text: `Szene ${sn} · Bild ${perScene[sn]}` }), h('span', { class: 'dim', text: ` ${shot.einstellung || ''}` })),
        h('div', { class: 'shot-desc dim', text: shot.beschreibung || '' }),
        h('div', { class: 'shot-btns' },
          h('button', {
            class: 'big-btn ghost small', title: 'Bild-Beschreibung (Englisch) für ein Mal-Programm kopieren',
            onclick: async () => {
              try { await navigator.clipboard.writeText(imagePrompt(shot)); notify('📋 Bild-Text kopiert!'); }
              catch { prompt('Bild-Text zum Kopieren:', imagePrompt(shot)); }
            },
          }, '📋'),
          h('button', { class: 'big-btn small', onclick: () => file.click() }, shot.bild ? '🔁 Anderes Bild' : '📁 Bild einsetzen'),
          shot.bild && h('button', { class: 'big-btn ghost small', title: 'Bild entfernen', onclick: () => { shot.bild = ''; save('storyboard'); renderMain(); } }, '✕'),
          file)));
    });
    wrap.append(grid);
    return wrap;
  }

  // ---------- Animation (Kamerabewegung auf den Bildern)
  const MOVES = [['Steht still', '🧊 Ruhig'], ['Zoom', '🔍 Zoom'], ['Fahrt', '🎥 Fahrt'], ['Schwenk', '↔️ Schwenk'], ['Handkamera', '📳 Wackeln']];

  function renderAnimation() {
    const wrap = h('div');
    const shots = ST.data.storyboard || [];
    if (!shots.length) {
      wrap.append(h('div', { class: 'empty-big' }, h('span', { class: 'e-icon', text: '🎬' }), 'Zuerst plant die Kamera die Einstellungen (Storyboard).'));
      return wrap;
    }
    wrap.append(h('div', { class: 'card' },
      h('div', { class: 'card-head' }, h('span', { class: 'num', text: '🎞️' }),
        h('div', { style: 'flex:1;font-size:19px;font-weight:800', text: 'Wie bewegt sich die Kamera in jedem Bild?' })),
      h('div', { style: 'display:flex;gap:12px;flex-wrap:wrap' },
        h('button', {
          class: 'big-btn gold small',
          onclick: async (e) => {
            const b = e.currentTarget;
            b.disabled = true;
            try {
              await flushSave('storyboard');
              await api('POST', `/api/projects/${ST.pid}/studio/rohschnitt`, { by: 'Animator' });
              if (typeof S !== 'undefined' && S.project?.id === ST.pid) { await openProject(ST.pid); await loadMedia(); }
              notify('🎞️ Neu geschnitten – schau es dir im Schnitt an!');
            } catch (err) { notify(err.message, true); }
            b.disabled = false;
          },
        }, '🎬 Neu schneiden'),
        h('button', { class: 'big-btn small', onclick: () => showView('editor') }, '▶ Im Schnitt ansehen'))));
    const sceneNo = Object.fromEntries((ST.data.drehbuch.szenen || []).map((sc, i) => [sc.id, i + 1]));
    const grid = h('div', { class: 'shot-grid' });
    const perScene = {};
    shots.forEach((shot) => {
      const sn = sceneNo[shot.szene_id] || '?';
      perScene[sn] = (perScene[sn] || 0) + 1;
      const img = h('div', { class: 'shot-img' + (shot.bild ? '' : ' empty'), text: shot.bild ? '' : '🎞️' });
      if (shot.bild) img.style.backgroundImage = `url("${shot.bild}")`;
      const chips = h('div', { class: 'chips' });
      for (const [val, label] of MOVES) {
        chips.append(h('span', {
          class: 'chip' + ((shot.bewegung || 'Steht still') === val ? ' on' : ''), text: label,
          onclick: (e) => { shot.bewegung = val; chips.querySelectorAll('.chip').forEach((x) => x.classList.remove('on')); e.target.classList.add('on'); save('storyboard'); },
        }));
      }
      grid.append(h('div', { class: 'shot-tile' }, img,
        h('div', { class: 'shot-cap' }, h('b', { text: `Szene ${sn} · Bild ${perScene[sn]}` })),
        h('div', { class: 'shot-desc dim', text: shot.beschreibung || '' }), chips));
    });
    wrap.append(grid);
    return wrap;
  }

  // ---------- Musik
  const MOODS = [['froehlich', '😊 Fröhlich'], ['ruhig', '😌 Ruhig'], ['traurig', '😢 Traurig'],
    ['spannend', '😱 Spannend'], ['magisch', '✨ Magisch'], ['keine', '🔇 Still']];
  const VOLUMES = [[0.25, '🔈 Leise'], [0.45, '🔉 Mittel'], [0.7, '🔊 Laut']];
  const ATMOS = [['regen', '🌧️ Regen'], ['wind', '💨 Wind'], ['stadt', '🏙️ Stadt'], ['keine', '🤫 Nichts']];

  function chipRow(list, current, onPick) {
    const row = h('div', { class: 'chips' });
    for (const [val, label] of list) {
      row.append(h('span', {
        class: 'chip big' + (current === val ? ' on' : ''), text: label,
        onclick: (e) => { row.querySelectorAll('.chip').forEach((x) => x.classList.remove('on')); e.target.classList.add('on'); onPick(val); },
      }));
    }
    return row;
  }

  function renderMusic() {
    const wrap = h('div');
    const md = (ST.data.musik ||= {});
    const scenes = ST.data.drehbuch.szenen || [];
    if (!scenes.length) {
      wrap.append(h('div', { class: 'empty-big' }, h('span', { class: 'e-icon', text: '📜' }), 'Zuerst braucht es ein Drehbuch mit Szenen.'));
      return wrap;
    }
    const compose = async (e, newVersion) => {
      const b = e.currentTarget;
      b.disabled = true;
      const old = b.textContent;
      b.textContent = '🎼 Komponist schreibt …';
      try {
        if (newVersion) { md.version = (md.version || 0) + 1; md.eigene = false; }
        md.aus = false;
        clearTimeout(ST.saveTimers.musik);
        delete ST.saveTimers.musik;
        await api('PUT', `/api/projects/${ST.pid}/studio/musik`, { data: md, by: 'Mensch' });
        await api('POST', `/api/projects/${ST.pid}/studio/musik/komponieren`, { by: 'Komponist' });
        await reload();
        renderAll();
        notify('🎵 Musik ist fertig – hör mal rein!');
      } catch (err) { notify(err.message, true); }
      b.disabled = false;
      b.textContent = old;
    };
    const fileIn = h('input', { type: 'file', accept: 'audio/*', hidden: true });
    fileIn.addEventListener('change', async () => {
      const f = fileIn.files[0];
      if (!f) return;
      try {
        notify('📁 Lade Musik hoch …');
        const item = await uploadFile(f);               // aus app.js
        await api('POST', `/api/projects/${ST.pid}/studio/musik/eigene`, { media_id: item.id, by: 'Mensch' });
        await reload();
        renderAll();
        notify('🎵 Deine Musik ist im Film!');
      } catch (err) { notify(err.message, true); }
    });
    wrap.append(h('div', { class: 'card' },
      h('div', { class: 'card-head' }, h('span', { class: 'num', text: '🎼' }),
        h('div', { style: 'flex:1;font-size:19px;font-weight:800', text: md.eigene ? 'Deine eigene Musik läuft im Film' : 'Der Komponist schreibt Musik für jede Szene' })),
      md.datei ? h('audio', { src: md.datei, controls: true, preload: 'none', style: 'width:100%;margin:6px 0 12px' }) : null,
      h('div', { style: 'display:flex;gap:12px;flex-wrap:wrap' },
        h('button', { class: 'big-btn gold small', onclick: (e) => compose(e, false) }, md.datei ? '🎵 Neu komponieren' : '🎵 Musik machen!'),
        md.datei && h('button', { class: 'big-btn pink small', onclick: (e) => compose(e, true) }, '🎲 Andere Melodie'),
        h('button', { class: 'big-btn ghost small', onclick: () => fileIn.click() }, '📁 Eigene Musik'),
        fileIn),
      h('div', { class: 'f', style: 'margin-top:14px' }, h('span', { text: 'Wie laut?' }),
        chipRow(VOLUMES, md.lautstaerke ?? 0.45, (v) => { md.lautstaerke = v; save('musik'); })),
      h('p', { class: 'dim', text: '💡 Wenn jemand spricht, wird die Musik automatisch leiser.' })));

    const chosen = (md.szenen ||= {});
    const planned = md.geplant || {};
    const atmo = (md.atmo ||= {});
    const atmoPlanned = md.atmo_geplant || {};
    scenes.forEach((sc, i) => {
      wrap.append(h('div', { class: 'card' },
        h('div', { class: 'card-head' }, h('span', { class: 'num', text: String(i + 1) }),
          h('div', { style: 'flex:1' }, h('div', { style: 'font-weight:800;font-size:18px', text: sc.titel || `Szene ${i + 1}` }),
            h('div', { class: 'dim', text: (sc.handlung || '').slice(0, 140) + ((sc.handlung || '').length > 140 ? ' …' : '') }))),
        h('div', { class: 'f' }, h('span', { text: '🎵 Musik' }),
          chipRow(MOODS, chosen[sc.id] || planned[sc.id] || '', (v) => { chosen[sc.id] = v; save('musik'); })),
        h('div', { class: 'f' }, h('span', { text: '🔊 Geräusche' }),
          chipRow(ATMOS, atmo[sc.id] || atmoPlanned[sc.id] || '', (v) => { atmo[sc.id] = v; save('musik'); }))));
    });
    return wrap;
  }

  // ---------- Untertitel
  const SUB_LANGS = [['original', '🗣️ Original'], ['de', 'Deutsch'], ['en', 'English'], ['fa', 'فارسی']];

  function renderSubtitles() {
    const wrap = h('div');
    const ud = (ST.data.untertitel ||= {});
    const texts = (ud.texte ||= {});
    const figName = Object.fromEntries((ST.data.figuren || []).map((f) => [f.id, f.name || f.id]));
    const allLines = (ST.data.drehbuch.szenen || []).flatMap((s, i) => (s.zeilen || []).map((z) => ({ ...z, sceneNo: i + 1 })))
      .filter((z) => z.figur_id && (z.text || '').trim());
    if (!allLines.length) {
      wrap.append(h('div', { class: 'empty-big' }, h('span', { class: 'e-icon', text: '📜' }), 'Zuerst braucht es ein Drehbuch mit Dialogen.'));
      return wrap;
    }
    const full = allLines.filter((z) => ['de', 'en', 'fa'].every((l) => (texts[z.id]?.[l] || '').trim())).length;

    // Sprache im Film
    const chips = h('div', { class: 'chips' });
    for (const [val, label] of SUB_LANGS) {
      chips.append(h('span', {
        class: 'chip big' + ((ud.im_film || 'original') === val ? ' on' : ''), text: label,
        onclick: () => { ud.im_film = val; save('untertitel'); renderMain(); },
      }));
    }
    wrap.append(h('div', { class: 'card' },
      h('div', { class: 'card-head' }, h('span', { class: 'num', text: '🎬' }),
        h('div', { style: 'flex:1;font-size:19px;font-weight:800', text: 'Welche Sprache steht im Film?' }),
        h('span', { class: 'dim', text: `${full} von ${allLines.length} Zeilen in allen 3 Sprachen` })),
      chips,
      h('div', { style: 'display:flex;gap:12px;flex-wrap:wrap;margin-top:14px' },
        h('button', {
          class: 'big-btn gold small',
          onclick: async (e) => {
            const b = e.currentTarget;
            b.disabled = true;
            try {
              await flushSave('untertitel');
              const r = await api('POST', `/api/projects/${ST.pid}/untertitel/anwenden`, { by: 'Mensch' });
              notify(`🌍 Untertitel im Film umgestellt (${r.changed} Zeilen)!`);
              if (typeof S !== 'undefined' && S.project?.id === ST.pid) await openProject(ST.pid);
            } catch (err) { notify(err.message, true); }
            b.disabled = false;
          },
        }, '🎬 In den Film übernehmen'),
        ...['de', 'en', 'fa'].map((l) => h('a', {
          class: 'big-btn ghost small', style: 'text-decoration:none', download: '',
          href: `/api/projects/${ST.pid}/untertitel/${l}.srt`, title: 'Untertitel-Datei (SRT) herunterladen',
        }, `⬇ SRT ${l.toUpperCase()}`)))));

    // Zeilen
    let scene = 0;
    for (const z of allLines) {
      if (z.sceneNo !== scene) {
        scene = z.sceneNo;
        wrap.append(h('h3', { class: 'scene-head', text: `Szene ${scene}` }));
      }
      const t = (texts[z.id] ||= {});
      const input = (l) => {
        const el = h('textarea', { dir: l === 'fa' ? 'rtl' : 'auto', rows: 2, placeholder: LANG_NAME[l] });
        el.value = t[l] || '';
        el.addEventListener('input', () => { t[l] = el.value; save('untertitel'); });
        return h('label', { class: 'f' }, h('span', { text: SUB_LANGS.find((x) => x[0] === l)[1] }), el);
      };
      wrap.append(h('div', { class: 'card' },
        h('div', { class: 'card-head' }, h('span', { class: 'num', text: '💬' }),
          h('div', { style: 'flex:1' },
            h('div', { style: 'font-weight:800', text: figName[z.figur_id] || z.figur_id }),
            h('div', { dir: 'auto', style: 'font-size:17px', text: z.text }))),
        h('div', { class: 'grid-3' }, input('de'), input('en'), input('fa'))));
    }
    return wrap;
  }

  async function flushSave(sec) {
    if (!ST.saveTimers[sec]) return;
    clearTimeout(ST.saveTimers[sec]);
    delete ST.saveTimers[sec];
    const before = ST.version;
    const r = await api('PUT', `/api/projects/${ST.pid}/studio/${sec}`, { data: ST.data[sec], by: 'Mensch' });
    if (r.version === before + 1) ST.version = r.version;
  }

  // ---------- Export / Veröffentlichen
  let exportTimer = null;
  async function startExport(quality) {
    const prog = $('#exportProgress'), done = $('#exportDone');
    if (!$('#dlgExport').open) $('#dlgExport').showModal();
    done.hidden = true;
    prog.hidden = false;
    $('#exportFill').style.width = '0%';
    $('#exportText').textContent = 'Starte …';
    try {
      if (S?.saveTimer) await saveNow();            // aktuellen Schnitt zuerst speichern (app.js)
      await api('POST', `/api/projects/${ST.pid}/export`, { quality, by: 'Mensch' });
    } catch (e) { $('#exportText').textContent = '❌ ' + e.message; return; }
    clearInterval(exportTimer);
    exportTimer = setInterval(async () => {
      const j = await api('GET', `/api/projects/${ST.pid}/export`).catch(() => null);
      if (!j) return;
      $('#exportFill').style.width = Math.round((j.progress || 0) * 100) + '%';
      $('#exportText').textContent = j.running ? `🎞️ Wird gerendert … ${Math.round((j.progress || 0) * 100)} %` : '';
      if (!j.running) {
        clearInterval(exportTimer);
        if (j.error) { $('#exportText').textContent = '❌ ' + j.error; return; }
        $('#exportText').textContent = `🎉 Fertig in ${j.seconds} Sekunden!`;
        $('#exportVideo').src = j.file;
        $('#exportLink').href = j.file;
        done.hidden = false;
        if (ST.view === 'station' && ST.station === 'veroeffentlichen') renderMain();
      }
    }, 800);
  }
  document.querySelectorAll('.export-choice').forEach((b) => b.addEventListener('click', () => startExport(b.dataset.q)));
  $('#btnExport').addEventListener('click', () => {
    $('#exportProgress').hidden = true;
    $('#exportDone').hidden = true;
    $('#dlgExport').showModal();
  });

  function renderPublish() {
    const wrap = h('div');
    wrap.append(h('div', { class: 'action-bar', style: 'justify-content:center' },
      h('button', { class: 'big-btn pink', title: 'Stimmen, Schnitt, Musik und Video – alles neu in einem Rutsch', onclick: () => oneClick('vorschau') }, '🚀 Ein-Klick-Film'),
      h('button', { class: 'big-btn', onclick: () => startExport('vorschau') }, '⚡ Schnell-Video'),
      h('button', { class: 'big-btn gold', onclick: () => startExport('hd') }, '💎 HD-Video')));
    // Titelbild (Poster / Vorschaubild für YouTube & Co.)
    const posterImg = h('img', { class: 'poster-img', alt: 'Titelbild' });
    const posterDl = h('a', { class: 'big-btn ghost small', download: 'titelbild.png', style: 'text-decoration:none', hidden: true }, '⬇ Herunterladen');
    const showPoster = (url) => { posterImg.hidden = !url; posterDl.hidden = !url; if (url) { posterImg.src = url; posterDl.href = url.split('?')[0]; } };
    const posterBtn = h('button', { class: 'big-btn gold small', onclick: async () => {
      posterBtn.disabled = true; posterBtn.textContent = '🎨 Male …';
      try { const r = await api('POST', `/api/projects/${ST.pid}/titelbild`, { by: 'Mensch' }); showPoster(r.url); notify('🖼️ Titelbild fertig!'); }
      catch (e) { notify(e.message, true); }
      posterBtn.disabled = false; posterBtn.textContent = '🖼️ Titelbild malen';
    } }, '🖼️ Titelbild malen');
    wrap.append(h('div', { class: 'card poster-card' },
      h('div', { class: 'card-head' }, h('span', { class: 'num', text: '🖼️' }),
        h('div', { style: 'flex:1;font-weight:800', text: 'Titelbild' }), posterBtn, posterDl),
      posterImg));
    showPoster(null);
    api('GET', `/api/projects/${ST.pid}/titelbild`).then((r) => showPoster(r.url)).catch(() => {});
    const list = h('div');
    wrap.append(list);
    api('GET', `/api/exports?projekt=${encodeURIComponent(ST.pid)}`).then((files) => {
      if (!files.length) {
        list.append(h('div', { class: 'empty-big' }, h('span', { class: 'e-icon', text: '🎞️' }), 'Noch kein Video gemacht.'));
        return;
      }
      if (files.length > 3) {
        const mb = files.slice(3).reduce((a, f) => a + f.size, 0) / 1048576;
        list.append(h('div', { class: 'tip clean-tip' },
          h('span', { text: `🧹 ${files.length} Videos gespeichert – ${files.length - 3} ältere brauchen ${mb.toFixed(0)} MB.` }),
          h('button', { class: 'big-btn ghost small', onclick: async () => {
            if (!confirm(`Die ${files.length - 3} älteren Videos löschen? Die neuesten 3 bleiben.`)) return;
            releaseVideos(list);
            try {
              const r = await api('POST', `/api/projects/${ST.pid}/exports/aufraeumen`, { behalten: 3 });
              notify(`🧹 ${r.geloescht} Videos gelöscht, ${r.frei_mb} MB frei` + (r.offen ? ` · ${r.offen} gerade offen, bleiben noch` : ''));
              renderMain();
            }
            catch (e) { notify(e.message, true); }
          } }, '🧹 Aufräumen')));
      }
      for (const f of files.slice(0, 6)) {
        list.append(h('div', { class: 'card' },
          h('div', { class: 'card-head' }, h('span', { class: 'num', text: '🎬' }),
            h('div', { style: 'flex:1;font-weight:800', text: f.name }),
            h('span', { class: 'dim', text: `${(f.size / 1048576).toFixed(1)} MB · ${ago(f.time)}` }),
            h('a', { class: 'big-btn ghost small', href: f.url, download: f.name, style: 'text-decoration:none' }, '⬇'),
            h('button', { class: 'big-btn ghost small', title: 'Video löschen', onclick: async (ev) => {
              if (!confirm(`Video „${f.name}“ löschen?`)) return;
              releaseVideos(ev.target.closest('.card'));
              try { await api('DELETE', `/api/exports/${encodeURIComponent(f.name)}`); notify('🗑 Video gelöscht'); renderMain(); }
              catch (e) { notify(e.message, true); }
            } }, '🗑')),
          h('video', { src: f.url, controls: true, preload: 'metadata', style: 'width:100%;max-height:360px;border-radius:12px;background:#000' })));
      }
    }).catch((e) => notify(e.message, true));
    return wrap;
  }

  // ---------- Qualität
  function renderFilmCheck() {
    const box = h('div', { class: 'card filmcheck' });
    const draw = (r) => {
      box.innerHTML = '';
      const btn = h('button', { class: 'big-btn gold small', onclick: async () => {
        btn.disabled = true; btn.textContent = '🔎 Prüfe das Video …';
        try { const res = await api('POST', `/api/projects/${ST.pid}/filmcheck`, { by: 'Mensch' }); ST.data.filmcheck = res; draw(res); notify(res.ok ? '✅ Film-Check bestanden!' : '⚠️ Film-Check: bitte nachbessern'); }
        catch (e) { notify(e.message, true); btn.disabled = false; btn.textContent = '🎯 Film prüfen'; }
      } }, '🎯 Film prüfen');
      box.append(h('div', { class: 'card-head' }, h('span', { class: 'num', text: '🎯' }),
        h('div', { style: 'flex:1' }, h('div', { style: 'font-weight:800', text: 'Film-Check' }),
          h('div', { class: 'dim', text: r?.datei ? `${r.datei} · ${ago(r.t)}` : 'Prüft das fertige Video: Länge, Ton, Bild.' })),
        r?.datei && h('span', { class: 'fc-score ' + (r.ok ? 'ok' : 'bad'), text: `${r.punkte.filter((p) => p.ok).length}/${r.punkte.length}` }),
        btn));
      if (r?.punkte) {
        box.append(h('div', { class: 'fc-list' }, ...r.punkte.map((p) =>
          h('div', { class: 'fc-row ' + (p.ok ? 'ok' : 'bad') },
            h('span', { class: 'fc-mark', text: p.ok ? '✅' : '⚠️' }),
            h('span', { class: 'fc-icon', text: p.icon }),
            h('b', { text: p.name }),
            h('span', { class: 'dim', text: p.text })))));
      }
    };
    draw(ST.data.filmcheck);
    return box;
  }

  function renderReviews() {
    const list = [...(ST.data.pruefungen || [])].reverse();
    const wrap = h('div');
    wrap.append(renderFilmCheck());
    if (!list.length) {
      wrap.append(h('div', { class: 'empty-big' }, h('span', { class: 'e-icon', text: '🔍' }), 'Der Prüfer hat noch nichts geprüft.'));
      return wrap;
    }
    for (const r of list) {
      const d = dept(r.dept);
      wrap.append(h('div', { class: 'card review' },
        h('div', { class: 'r-score ' + (r.passed ? 'ok' : 'bad'), text: `${r.score}/10` }),
        h('div', null,
          h('div', { style: 'font-weight:800;margin-bottom:4px' }, `${d?.icon || ''} ${d?.name || r.dept} · ${avatar(r.by)} ${r.by} · ${r.passed ? '✅ bestanden' : '🔁 nachbessern'}`),
          h('div', { class: 'r-notes', dir: 'auto', text: r.notes }),
          h('div', { class: 'fi-t dim', text: ago(r.t) }))));
    }
    return wrap;
  }

  // ------------------------------------------------------------ Ansicht wechseln
  function showView(v) {
    const studio = v !== 'editor';
    $('#studioView').hidden = !studio;
    $('#editorView').hidden = studio;
    $('#tabStudio').classList.toggle('active', studio);
    $('#tabEditor').classList.toggle('active', !studio);
    localStorage.setItem('sw.view', studio ? 'studio' : 'editor');
    if (!studio) {
      requestAnimationFrame(() => { try { fitStage(); renderTimeline(); } catch { /* noch kein Projekt */ } });
    } else if (typeof pause === 'function' && S?.playing) pause();
  }

  $('#tabStudio').addEventListener('click', () => showView('studio'));
  $('#tabEditor').addEventListener('click', () => showView('editor'));
  showView(localStorage.getItem('sw.view') === 'editor' ? 'editor' : 'studio');
  setInterval(() => ST.data && renderFeed(), 30000);   // „vor x min“ aktuell halten

  // Windows kann keine Datei löschen, die der Player gerade streamt → Player vorher loslassen
  function releaseVideos(root) {
    for (const v of (root || document).querySelectorAll('video')) { v.pause(); v.removeAttribute('src'); v.load(); }
  }

  // ---------- Willkommen-Tour (beim ersten Start, danach über ❓)
  function showTour() {
    let dlg = document.getElementById('dlgTour');
    if (!dlg) {
      const step = (n, icon, title, text) => h('div', { class: 'tour-step' },
        h('div', { class: 'tour-num', text: n }), h('div', { class: 'tour-icon', text: icon }),
        h('b', { text: title }), h('p', { text: text }));
      dlg = h('dialog', { id: 'dlgTour', class: 'oneclick tour' },
        h('h2', { text: '🎬 Willkommen im Filmstudio!' }),
        h('p', { class: 'dim', text: 'Du bist der Chef. Dein KI-Team hilft dir – so geht ein Film:' }),
        h('div', { class: 'tour-steps' },
          step('1', '💡', 'Idee', 'Schreib, worum es gehen soll – oder lass das Team eine Idee finden.'),
          step('2', '🤖', 'Team arbeiten lassen', 'In jeder Station: „…, mach das!“ drücken, anschauen, ✅ Passt! Fertig.'),
          step('3', '🚀', 'Ein-Klick-Film', 'Ein Knopf macht Stimmen, Schnitt, Musik und das fertige Video.')),
        h('p', { class: 'tour-tip', text: '⏪ Etwas kaputt gemacht? In jeder Station holt „Früher“ die alte Version zurück.' }),
        h('div', { class: 'oc-buttons' },
          h('button', { class: 'big-btn gold', onclick: () => { localStorage.setItem('sw.tour', '1'); dlg.close(); } }, "Los geht's! 🎮")));
      dlg.addEventListener('close', () => localStorage.setItem('sw.tour', '1'));   // auch Esc merkt sich das
      document.body.append(dlg);
    }
    if (!dlg.open) dlg.showModal();
  }
  $('#btnHelp')?.addEventListener('click', showTour);
  if (!localStorage.getItem('sw.tour')) setTimeout(showTour, 600);

  window.studioOpen = (pid) => open(pid).catch((e) => notify('Studio: ' + e.message, true));
  window.Studio = { go, showView, state: ST };
})();
