// schema.js – Fließschema einer Anlage (Vollbild).
//
// Wird automatisch aus den „versorgt“-Verknüpfungen gelegt: links → rechts in
// Fließrichtung (Stufe = längster Weg von einer Quelle, Zyklen werden für die
// Stufen ignoriert, Reihenfolge je Spalte per Schwerpunkt-Verfahren).
// Knoten = Bauteile der Anlage samt Teilanlagen + direkt angebundene Bauteile
// anderer Anlagen (gestrichelt). Bauteile ohne Verbindung stehen darunter.
// Modus „Verbinden“: versorgendes Bauteil antippen, dann das versorgte – das
// Ziel wird gleich zur nächsten Quelle (Strang in einem Zug). Verbindung
// antippen = löschen.

import * as api from './api.js';
import { el, setze, $, fehler, speicher } from './dom.js';
import { anlagenBaum } from './anlagen.js';

const SVG = 'http://www.w3.org/2000/svg';
const B = 210, H = 60, GX = 70, GY = 22, RAND = 24;
const HILFE = 10;  // Platz eines Hilfspunkts (lange Kante) in einer Spalte
const SPUR = 10;   // Abstand der Rückkanten-Spuren unter den Kästen

let zustand = null;            // {app, anlageId, verbinden, quelle, zoom}

export function oeffneSchema(app, anlageId) {
  zustand = {
    app, anlageId, verbinden: false, quelle: null,
    zoom: Math.min(2, Math.max(0.4, Number(speicher('schema_zoom')) || 1)),
  };
  $('#vollbild').hidden = false;
  document.addEventListener('keydown', taste);
  zeichne();
}

function schliessen() {
  document.removeEventListener('keydown', taste);
  const vb = $('#vollbild');
  vb.hidden = true;
  vb.replaceChildren();
  zustand = null;
}

function taste(e) {
  if (e.key !== 'Escape' || !zustand) return;
  e.stopPropagation();
  if (zustand.quelle) { zustand.quelle = null; zeichne(); } else schliessen();
}

function s(tag, attrs = {}, ...kinder) {
  const e = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k.startsWith('on') && typeof v === 'function') e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, String(v));
  }
  for (const kind of kinder.flat()) if (kind != null) e.append(kind);
  return e;
}

const ART_NAME = { versorgt: 'versorgt', gehoert_zu: 'gehört zu', siehe_auch: 'siehe auch', regelt: 'regelt', ueberwacht: 'überwacht',
  schaltet_ab: 'schaltet ab:', verstellt: 'verstellt', begrenzt: 'begrenzt', misst: 'misst', gruppe: 'gehört zusammen mit' };
const kuerze = (t, n) => (t.length > n ? `${t.slice(0, n - 1)}…` : t);

// Linienzug mit abgerundeten Ecken (Radius r, an kurzen Stücken kleiner)
function eckig(punkte, r) {
  let d = `M${punkte[0]}`;
  for (let i = 1; i < punkte.length - 1; i++) {
    const [x0, y0] = punkte[i - 1], [x, y] = punkte[i], [x1, y1] = punkte[i + 1];
    const r1 = Math.min(r, Math.hypot(x - x0, y - y0) / 2), r2 = Math.min(r, Math.hypot(x1 - x, y1 - y) / 2);
    const ein = [x - Math.sign(x - x0) * r1, y - Math.sign(y - y0) * r1];
    const aus = [x + Math.sign(x1 - x) * r2, y + Math.sign(y1 - y) * r2];
    d += ` L${ein} Q${x},${y} ${aus}`;
  }
  return `${d} L${punkte[punkte.length - 1]}`;
}

// --- Layout ---------------------------------------------------------------------

export function lege(ids, fluss, vergleich) {
  const aus = new Map(ids.map((i) => [i, []])), ein = new Map(ids.map((i) => [i, []]));
  for (const k of fluss) {
    if (!aus.has(k.von_id) || !aus.has(k.zu_id)) continue;
    aus.get(k.von_id).push(k.zu_id);
    ein.get(k.zu_id).push(k.von_id);
  }
  const verbunden = ids.filter((i) => aus.get(i).length || ein.get(i).length).sort(vergleich);
  const lose = ids.filter((i) => !aus.get(i).length && !ein.get(i).length).sort(vergleich);

  // Zyklen brechen: Rückkanten (Tiefensuche, Quellen zuerst) zählen nicht für die Stufen
  const farbe = new Map(), rueck = new Set();
  const besuche = (start) => {
    const stapel = [[start, 0]];
    farbe.set(start, 1);
    while (stapel.length) {
      const oben = stapel[stapel.length - 1];
      const [v, i] = oben;
      const nachfolger = aus.get(v);
      if (i >= nachfolger.length) { farbe.set(v, 2); stapel.pop(); continue; }
      oben[1]++;
      const w = nachfolger[i];
      if (farbe.get(w) === 1) rueck.add(`${v}>${w}`);
      else if (!farbe.has(w)) { farbe.set(w, 1); stapel.push([w, 0]); }
    }
  };
  for (const v of verbunden) if (!ein.get(v).length && !farbe.has(v)) besuche(v);
  for (const v of verbunden) if (!farbe.has(v)) besuche(v);
  const vor = (v) => ein.get(v).filter((u) => !rueck.has(`${u}>${v}`));
  const nach = (v) => aus.get(v).filter((w) => !rueck.has(`${v}>${w}`));

  // Stufe = längster Weg von einer Quelle (topologisch, ohne Rückkanten)
  const stufe = new Map();
  const offen = new Map(verbunden.map((v) => [v, vor(v).length]));
  const warte = verbunden.filter((v) => offen.get(v) === 0);
  for (const v of warte) stufe.set(v, 0);
  while (warte.length) {
    const v = warte.shift();
    for (const w of nach(v)) {
      stufe.set(w, Math.max(stufe.get(w) ?? 0, stufe.get(v) + 1));
      offen.set(w, offen.get(w) - 1);
      if (offen.get(w) === 0) warte.push(w);
    }
  }
  // Quellen direkt vor ihr erstes Ziel ziehen (Schieber nicht ganz links verwaisen lassen)
  for (const v of verbunden) {
    if (!vor(v).length && nach(v).length) stufe.set(v, Math.max(0, Math.min(...nach(v).map((w) => stufe.get(w))) - 1));
  }
  // lückenlose Spalten
  const genutzt = [...new Set(verbunden.map((v) => stufe.get(v)))].sort((a, b) => a - b);
  const spalteVon = new Map(genutzt.map((st, i) => [st, i]));
  const spalten = genutzt.map(() => []);
  const spalte = (v) => spalteVon.get(stufe.get(v));
  for (const v of verbunden) spalten[spalte(v)].push(v);

  // Lange Kanten (über mehrere Spalten): Hilfspunkte in den Zwischenspalten, die beim
  // Sortieren mitzählen – sonst liefe z. B. „Übergabe → Verteiler“ quer durch den Schieber dazwischen.
  const hilfen = new Map(); // "von>zu" → [Hilfspunkt-IDs]
  let nr = 0;
  for (const u of verbunden) {
    for (const w of nach(u)) {
      const c1 = spalte(u), c2 = spalte(w);
      if (c2 - c1 < 2) continue;
      const kette = [];
      for (let c = c1 + 1; c < c2; c++) {
        const d = `~${nr++}`;
        kette.push(d);
        spalten[c].push(d);
        aus.set(d, []);
        ein.set(d, []);
      }
      const glieder = [u, ...kette, w];
      aus.get(u).splice(aus.get(u).indexOf(w), 1, kette[0]);
      ein.get(w).splice(ein.get(w).indexOf(u), 1, kette[kette.length - 1]);
      for (let i = 1; i < glieder.length - 1; i++) {
        ein.get(glieder[i]).push(glieder[i - 1]);
        aus.get(glieder[i]).push(glieder[i + 1]);
      }
      hilfen.set(`${u}>${w}`, kette);
    }
  }
  const istHilfe = (v) => typeof v === 'string' && v.startsWith('~');

  // Reihenfolge je Spalte: Schwerpunkt der Nachbarn, abwechselnd vorwärts/rückwärts
  const pos = new Map();
  spalten.forEach((sp) => sp.forEach((v, i) => pos.set(v, i)));
  for (let runde = 0; runde < 8; runde++) {
    const vorwaerts = runde % 2 === 0;
    for (const sp of vorwaerts ? spalten : [...spalten].reverse()) {
      const gewicht = new Map(sp.map((v) => {
        const n = vorwaerts ? ein.get(v) : aus.get(v);
        return [v, n.length ? n.reduce((summe, x) => summe + pos.get(x), 0) / n.length : pos.get(v)];
      }));
      sp.sort((a, b) => gewicht.get(a) - gewicht.get(b));
      sp.forEach((v, i) => pos.set(v, i));
    }
  }

  // Koordinaten, Spalten vertikal zentriert; Hilfspunkte brauchen nur einen schmalen Platz
  const hoeheVon = (v) => (istHilfe(v) ? HILFE : H);
  const spaltenHoehe = (sp) => sp.reduce((summe, v) => summe + hoeheVon(v) + GY, 0);
  const hoechste = Math.max(0, ...spalten.map(spaltenHoehe));
  const xy = new Map(), hilfsPunkt = new Map();
  spalten.forEach((sp, c) => {
    let y = RAND + (hoechste - spaltenHoehe(sp)) / 2;
    for (const v of sp) {
      const p = { x: RAND + c * (B + GX), y };
      if (istHilfe(v)) hilfsPunkt.set(v, { x: p.x, y: p.y + HILFE / 2 });
      else xy.set(v, p);
      y += hoeheVon(v) + GY;
    }
  });
  const wege = new Map([...hilfen].map(([k, kette]) => [k, kette.map((d) => hilfsPunkt.get(d))]));
  let breite = RAND * 2 + Math.max(1, spalten.length) * (B + GX) - GX;
  // Rückkanten (Kreisläufe) bekommen je eine Spur unter allen verbundenen Kästen
  const unten = RAND + hoechste - (spalten.length ? GY : 0);
  let hoehe = RAND + hoechste + (rueck.size ? SPUR * (rueck.size + 1) : 0);
  let loseY = null;
  if (lose.length) {
    loseY = hoehe + (verbunden.length ? 24 : 0);
    const proZeile = Math.max(2, Math.min(lose.length, spalten.length || 4, 6));
    lose.forEach((v, i) => xy.set(v, { x: RAND + (i % proZeile) * (B + GX / 2), y: loseY + 28 + Math.floor(i / proZeile) * (H + GY) }));
    breite = Math.max(breite, RAND * 2 + proZeile * (B + GX / 2) - GX / 2);
    hoehe = loseY + 28 + Math.ceil(lose.length / proZeile) * (H + GY);
  }
  return {
    xy, rueck, wege, unten, spuren: rueck.size, breite, hoehe: hoehe + RAND, loseY,
    anzahlLose: lose.length, anzahlVerbunden: verbunden.length,
  };
}

// --- Zeichnen --------------------------------------------------------------------

function zeichne() {
  const { app, anlageId } = zustand;
  const z = app.z;
  const darf = !!z.info?.darf_bearbeiten;
  const baum = anlagenBaum(z.anlagen);
  const anlage = baum.nachId.get(anlageId);
  if (!anlage) { schliessen(); return; }
  if (!darf) zustand.verbinden = false;

  const inAnlage = baum.nachkommen(anlageId);
  const eigene = new Set([...z.bauteile.values()].filter((b) => inAnlage.has(b.anlage_id)).map((b) => b.id));
  const fremde = new Set();
  for (const v of z.verknuepfungen) {
    if (v.art !== 'versorgt') continue;
    if (eigene.has(v.von_id) && !eigene.has(v.zu_id) && z.bauteile.has(v.zu_id)) fremde.add(v.zu_id);
    if (eigene.has(v.zu_id) && !eigene.has(v.von_id) && z.bauteile.has(v.von_id)) fremde.add(v.von_id);
  }
  const alle = new Set([...eigene, ...fremde]);
  const kanten = z.verknuepfungen.filter((v) => alle.has(v.von_id) && alle.has(v.zu_id));
  const rang = new Map(baum.reihenfolge.map((a, i) => [a.id, i]));
  const vergleich = (a, b) => {
    const x = z.bauteile.get(a), y = z.bauteile.get(b);
    return (rang.get(x.anlage_id) ?? -1) - (rang.get(y.anlage_id) ?? -1)
      || x.kennung.localeCompare(y.kennung, 'de', { numeric: true });
  };
  const lage = lege([...alle], kanten.filter((v) => v.art === 'versorgt'), vergleich);

  // Kanten
  let spur = 0;
  const kantenEl = kanten.map((v) => {
    const a = lage.xy.get(v.von_id), b = lage.xy.get(v.zu_id);
    if (!a || !b) return null;
    let d;
    if (v.art === 'versorgt' && b.x > a.x) {
      // vorwärts, ggf. über Hilfspunkte waagerecht durch die Zwischenspalten
      const punkte = [[a.x + B, a.y + H / 2]];
      for (const h of lage.wege.get(`${v.von_id}>${v.zu_id}`) || []) punkte.push([h.x, h.y], [h.x + B, h.y]);
      punkte.push([b.x - 2, b.y + H / 2]);
      d = `M${punkte[0]}`;
      for (let i = 1; i < punkte.length; i++) {
        const [x1, y1] = punkte[i - 1], [x2, y2] = punkte[i];
        if (i % 2 === 0) { d += ` L${x2},${y2}`; continue; }
        const m = (x2 - x1) / 2;
        d += ` C${x1 + m},${y1} ${x2 - m},${y2} ${x2},${y2}`;
      }
    } else if (v.art === 'versorgt' && lage.spuren) {
      // Rückkante (Kreislauf): rechts raus, auf eigener Spur unter allen Kästen zurück, links rein
      const y = lage.unten + SPUR * (Math.min(spur++, lage.spuren - 1) + 1);
      d = eckig([[a.x + B, a.y + H - 14], [a.x + B + 12, a.y + H - 14], [a.x + B + 12, y],
        [b.x - 12, y], [b.x - 12, b.y + H - 14], [b.x - 2, b.y + H - 14]], 6);
    } else {
      // Rückkante (Kreislauf) oder Bezug: Bogen unter den Kästen
      const x1 = a.x + B / 2 + 12, y1 = a.y + H, x2 = b.x + B / 2 - 12, y2 = b.y + H + 2;
      const tief = Math.max(y1, y2) + GY + 10;
      d = `M${x1},${y1} C${x1},${tief} ${x2},${tief} ${x2},${y2}`;
    }
    const k = (id) => z.bauteile.get(id)?.kennung || '?';
    const titel = `${k(v.von_id)} ${ART_NAME[v.art] || v.art} ${k(v.zu_id)}`
      + (v.notiz ? ` – ${v.notiz}` : '') + (v.quelle ? ' (automatisch)' : '') + (zustand.verbinden ? ' (antippen = löschen)' : '');
    // automatisch abgeleitet (Leitungsnetz / Zählerbaum im EM): eigene Farbe, unsichere gestrichelt
    const auto = v.quelle ? ` auto-${v.quelle}${/unsicher/.test(v.notiz || '') ? ' unsicher' : ''}` : '';
    return s('g', {},
      s('path', { d, class: 'treffer', onclick: () => kanteTipp(v) }, s('title', {}, titel)),
      s('path', { d, class: `kante ${v.art}${auto}`, 'marker-end': v.art === 'versorgt' ? 'url(#schema-pfeil)' : null }));
  });

  // Knoten
  const knotenEl = [...alle].map((id) => {
    const b = z.bauteile.get(id), p = lage.xy.get(id);
    if (!b || !p) return null;
    const typ = z.typen.get(b.typ_id) || { farbe: '#5f6368', symbol: '?', name: '' };
    const g = z.geschossNachId(b.geschoss_id);
    const fremd = fremde.has(id);
    const unter = fremd
      ? `extern · ${b.anlage_id ? baum.titel(b.anlage_id) : 'ohne Anlage'}`
      : [b.anlage_id !== anlageId ? baum.nummer(b.anlage_id) : null, g?.kurz, b.raum].filter(Boolean).join(' · ');
    const klasse = ['knoten', fremd ? 'fremd' : '', zustand.quelle === id ? 'quelle' : '', b.status === 'ausser_betrieb' ? 'aus' : '']
      .filter(Boolean).join(' ');
    return s('g', { class: klasse, transform: `translate(${p.x},${p.y})`, tabindex: 0, role: 'button',
      onclick: () => knotenTipp(id), onkeydown: (e) => { if (e.key === 'Enter') knotenTipp(id); } },
    s('title', {}, `${b.kennung} – ${b.name} (${typ.name})`),
    s('rect', { class: 'kasten', width: B, height: H, rx: 8 }),
    s('rect', { width: 5, height: H - 12, x: 0, y: 6, rx: 2.5, fill: typ.farbe }),
    s('circle', { cx: B - 18, cy: 18, r: 11, fill: typ.farbe }),
    s('text', { x: B - 18, y: 22, class: 'sym', 'text-anchor': 'middle' }, kuerze(typ.symbol, 3)),
    s('text', { x: 14, y: 21, class: 'k' }, b.kennung),
    s('text', { x: 14, y: 38, class: 'n' }, kuerze(b.name, 28)),
    s('text', { x: 14, y: 53, class: 'u' }, kuerze(unter, 32)));
  });

  const svg = s('svg', {
    class: `schema-svg${zustand.verbinden ? ' verbinden' : ''}`, viewBox: `0 0 ${lage.breite} ${lage.hoehe}`,
    width: Math.round(lage.breite * zustand.zoom), height: Math.round(lage.hoehe * zustand.zoom),
    role: 'img', 'aria-label': `Fließschema ${anlage.name}`,
  },
  s('defs', {}, s('marker', { id: 'schema-pfeil', viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: 'auto' },
    s('path', { d: 'M0,0 L10,5 L0,10 z', class: 'schema-pfeilspitze' }))),
  lage.anzahlLose ? s('text', { x: RAND, y: lage.loseY + 16, class: 'lose-titel' },
    `Noch nicht verbunden (${lage.anzahlLose})`) : null,
  kantenEl, knotenEl);

  // Kopf + Hinweis
  const quelle = zustand.quelle ? z.bauteile.get(zustand.quelle) : null;
  const flussAnzahl = kanten.filter((v) => v.art === 'versorgt').length;
  const autoAnzahl = kanten.filter((v) => v.art === 'versorgt' && v.quelle).length;
  const hinweis = zustand.verbinden
    ? (quelle
      ? `Von ${quelle.kennung}: jetzt das Bauteil antippen, das davon versorgt wird. Esc = neu ansetzen. Verbindung antippen = löschen.`
      : 'Verbinden: zuerst das versorgende Bauteil antippen, dann das versorgte – und so weiter in Fließrichtung.')
    : flussAnzahl
      ? 'Pfeile zeigen die Fließrichtung („versorgt“). Bauteil antippen öffnet seine Karte.'
        + (autoAnzahl ? ` ${autoAnzahl} Verbindungen sind automatisch aus dem Leitungsnetz bzw. dem Zählerbaum `
          + 'im Energiemanager abgeleitet (blau, gestrichelt = über versetzten Schachtübergang, unsicher).' : '')
      : 'Noch keine Verbindungen. Mit „Verbinden“ hier oder „Strang verbinden“ im Plan die Bauteile in Fließrichtung verbinden.';
  const zoom = (f) => () => {
    zustand.zoom = Math.min(2, Math.max(0.4, zustand.zoom * f));
    speicher('schema_zoom', String(zustand.zoom));
    zeichne();
  };
  const vb = $('#vollbild');
  const alt = vb.querySelector('.schema-flaeche');
  const scroll = alt ? [alt.scrollLeft, alt.scrollTop] : null;
  const flaeche = el('div', { class: 'schema-flaeche' }, svg);
  setze(vb,
    el('div', { class: 'vb-kopf schema-kopf' },
      el('h2', { text: `Schema ${baum.titel(anlageId)}` }),
      el('button', { class: 'icon klein', type: 'button', 'aria-label': 'Verkleinern', title: 'Verkleinern', onclick: zoom(1 / 1.25) }, '−'),
      el('button', { class: 'icon klein', type: 'button', 'aria-label': 'Vergrößern', title: 'Vergrößern', onclick: zoom(1.25) }, '+'),
      darf ? el('button', {
        class: `knopf${zustand.verbinden ? ' primaer' : ''}`, type: 'button', 'aria-pressed': String(zustand.verbinden),
        onclick: () => { zustand.verbinden = !zustand.verbinden; zustand.quelle = null; zeichne(); },
      }, zustand.verbinden ? 'Verbinden beenden' : 'Verbinden') : null,
      el('button', { class: 'knopf', type: 'button', onclick: () => { const a = zustand.app; schliessen(); a.zeigeAnlageImPlan(anlageId); } }, 'Im Plan zeigen'),
      el('button', { class: 'icon klein schliessen', type: 'button', 'aria-label': 'Schließen', onclick: schliessen }, '✕')),
    el('div', { class: `schema-hinweis${zustand.verbinden ? ' verbinden' : ''}`, text: hinweis }),
    flaeche);
  if (scroll) [flaeche.scrollLeft, flaeche.scrollTop] = scroll;
}

async function knotenTipp(id) {
  if (!zustand.verbinden) {
    const app = zustand.app;
    schliessen();
    app.zeigeBauteil(id);
    return;
  }
  if (!zustand.quelle || zustand.quelle === id) {
    zustand.quelle = zustand.quelle === id ? null : id;
    zeichne();
    return;
  }
  try {
    await api.post('/api/verknuepfungen', { von_id: zustand.quelle, zu_id: id, art: 'versorgt' });
  } catch (e) {
    if (e.status !== 409) { fehler(e); return; }        // gibt es schon: einfach weiter
  }
  zustand.quelle = id;                                  // Strang in einem Zug weiter
  await zustand.app.ladeVerknuepfungen();
  zeichne();
}

async function kanteTipp(v) {
  if (!zustand?.verbinden) return;
  const k = (id) => zustand.app.z.bauteile.get(id)?.kennung || '?';
  const auto = v.quelle ? '\n\nSie wurde automatisch abgeleitet und wird danach nicht wieder angelegt.' : '';
  if (!confirm(`Verbindung ${k(v.von_id)} → ${k(v.zu_id)} löschen?${auto}`)) return;
  try { await api.del(`/api/verknuepfungen/${v.id}`); } catch (e) { fehler(e); return; }
  await zustand.app.ladeVerknuepfungen();
  zeichne();
}
