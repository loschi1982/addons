// lastgang.js – Lastgang eines EM-Zählers im breiten Panel (0.25):
// Tageswerte (Grundlast, Mittel, Spitze, Tagessumme) als Linie mit Vorjahr, Sprüngen und Datenqualität,
// Stundenwerte als Teppich (Tage × Ortsstunden, an der Linie ausgerichtet), Sprungliste, Tabelle.
//
// Daten von /api/em/lastgang (erstes Laden im Hintergrund: 202 + Fortschritt). Nutzerdaten nur als Text
// (el()), SVG und Canvas nur aus Zahlen.

import * as api from './api.js';
import { el, setze, zahl, speicher } from './dom.js';
import { kurzEm } from './em.js';

const SVG = 'http://www.w3.org/2000/svg';
function s(tag, attrs = {}, ...kinder) {
  const e = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) e.setAttribute(k, String(v));
  for (const k of kinder.flat()) if (k !== null && k !== undefined) e.append(k instanceof Node ? k : String(k));
  return e;
}

// Blau-Rampe, hell = wenig, dunkel = viel (Teppich)
const RAMPE = ['#cce3fd', '#b6d5f8', '#9dc8f7', '#84b9f3', '#6aabf1', '#519ced', '#338ced', '#257de0',
  '#2370cd', '#1b64be', '#1757ac', '#0f4a96', '#0e3d7e'];
const F = { reihe: '#257de0', vorjahr: '#a3acb8', gitter: '#e7e7e7', achse: '#c2c2c2', tinte: '#666666', leer: '#e9ecef', gewaehlt: '#f47230' };
const QUALI = {
  luecke: { farbe: '#c2c7ce', text: 'keine Werte' },
  teil: { farbe: '#dde1e6', text: 'unvollständig' },
  ersatz: { farbe: '#e8a33d', text: 'Ersatzwert / gleichmäßig verteilt' },
  null: { farbe: '#7b8794', text: 'Nullwerte am Stück' },
  spitze: { farbe: '#b42318', text: 'Ausreißer' },
};
const GROESSEN = [
  { k: 'min', name: 'Grundlast', erkl: 'kleinster Stundenwert je Tag', leistung: true },
  { k: 'mittel', name: 'Mittel', erkl: 'mittlerer Stundenwert je Tag', leistung: true },
  { k: 'max', name: 'Spitze', erkl: 'größter Stundenwert je Tag', leistung: true },
  { k: 'summe', name: 'Tagessumme', erkl: 'Verbrauch je Tag', leistung: false },
];
const ZEITRAUM = [{ t: 90, name: '90 Tage' }, { t: 365, name: '1 Jahr' }, { t: 0, name: 'alles' }];
const WOCHENTAG = ['So', 'Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa'];
const MONAT = ['Jan', 'Feb', 'Mär', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez'];
const VORJAHR = 364;     // gleiche Wochentage

const tagDatum = (iso) => new Date(`${iso}T00:00:00Z`);
const tagText = (iso) => `${iso.slice(8, 10)}.${iso.slice(5, 7)}.${iso.slice(0, 4)}`;
const tagLang = (iso) => `${WOCHENTAG[tagDatum(iso).getUTCDay()]} ${tagText(iso)}`;

// Zahl mit sinnvollen Stellen (0,003 m³/h darf nicht als 0 erscheinen)
function wert(v, einheit) {
  if (v === null || v === undefined || Number.isNaN(v)) return '–';
  const a = Math.abs(v);
  const st = a >= 100 ? 0 : a >= 10 ? 1 : a >= 1 ? 2 : a >= 0.01 ? 3 : 4;
  return `${zahl(v, st)} ${einheit || ''}`.trim();
}

function prozent(v) {
  if (v === null || v === undefined) return '';
  return `${v > 0 ? '+' : ''}${zahl(v, 0)} %`;
}

function f32(b64) {
  const bin = atob(b64);
  const u = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
  return new Float32Array(u.buffer);
}

// „schöne“ Achsenteilung
function teilung(lo, hi, anzahl = 4) {
  if (!(hi > lo)) hi = lo + (Math.abs(lo) || 1);
  const roh = (hi - lo) / anzahl;
  const p = 10 ** Math.floor(Math.log10(roh));
  const f = roh / p;
  const schritt = (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p;
  const a = Math.floor(lo / schritt + 1e-9) * schritt;
  const b = Math.ceil(hi / schritt - 1e-9) * schritt;
  const ticks = [];
  for (let v = a; v <= b + schritt * 1e-6; v += schritt) ticks.push(Number(v.toFixed(10)));
  let stellen = 0;                       // so viele Nachkommastellen, wie der Schritt braucht (0,25 → 2)
  while (stellen < 6 && Math.abs(schritt * 10 ** stellen - Math.round(schritt * 10 ** stellen)) > 1e-6) stellen++;
  return { ticks, lo: a, hi: b, stellen };
}

function ansichtLaden() {
  try {
    const a = JSON.parse(speicher('lastgang') || '{}');
    return { groesse: a.groesse || 'min', zeitraum: Number.isFinite(a.zeitraum) ? a.zeitraum : 0, vorjahr: !!a.vorjahr };
  } catch { return { groesse: 'min', zeitraum: 0, vorjahr: false }; }
}

// ---------------------------------------------------------------------------
// Laden
// ---------------------------------------------------------------------------

export async function zeigeLastgang(app, panel, emId, { zurueck = null } = {}) {
  const titel = (unter) => [
    el('div', { class: 'zs-titel lg-titel' },
      zurueck ? el('button', { class: 'knopf klein', type: 'button', onclick: zurueck }, '← zurück') : null,
      el('h2', { text: 'Lastgang' })),
    unter,
  ];
  const status = el('p', { class: 'hinweistext' }, el('span', { class: 'lade' }), ' Stundenwerte werden aus dem Energiemanager geholt …');
  panel.zeige(...titel(null), status);
  panel.setzeBreit(true);
  const ende = Date.now() + 10 * 60 * 1000;
  let d;
  try {
    for (;;) {
      d = await api.get(`/api/em/lastgang${api.qs({ em_id: emId, gebaeude_id: app.z.gebaeude?.id })}`);
      if (!status.isConnected) return;            // Panel zeigt inzwischen etwas anderes
      if (d?.zustand !== 'laedt') break;
      setze(status, el('span', { class: 'lade' }), ` Stundenwerte werden geholt (${d.fertig} von ${d.gesamt} Vierteljahren) …`);
      if (Date.now() > ende) throw new Error('Der Energiemanager antwortet zu langsam – später noch einmal versuchen.');
      await new Promise((r) => setTimeout(r, 2000));
    }
  } catch (e) {
    if (status.isConnected) setze(status, e.message || 'Lastgang nicht verfügbar.');
    return;
  }
  const weiter = (id) => zeigeLastgang(app, panel, id, { zurueck: () => zeigeLastgang(app, panel, emId, { zurueck }) });
  panel.zeige(...titel(null), ...ansicht(app, d, weiter));
  panel.setzeBreit(true);
}

// ---------------------------------------------------------------------------
// Ansicht
// ---------------------------------------------------------------------------

function ansicht(app, d, weiter) {
  const N = d.tage.datum.length;
  const stunden = d.stunden ? f32(d.stunden) : null;
  const zustand = ansichtLaden();
  if (d.aufloesung !== 'stunde') zustand.groesse = 'summe';
  else if (zustand.groesse === 'min') {
    // Grundlast fast immer 0 (Heizung, Erhitzer): dann zeigt das Mittel mehr – nur für diesen Zähler
    const min = d.tage.min.filter((v) => v !== null);
    if (min.length && min.filter((v) => v === 0).length >= 0.9 * min.length) zustand.groesse = 'mittel';
  }
  zustand.sprung = null;
  const merken = () => speicher('lastgang', JSON.stringify({ groesse: zustand.groesse, zeitraum: zustand.zeitraum, vorjahr: zustand.vorjahr }));
  const groesse = () => GROESSEN.find((g) => g.k === zustand.groesse) || GROESSEN[0];
  const einheit = () => (groesse().leistung ? d.leistung_einheit : d.einheit);
  const bereich = () => {
    const t = zustand.zeitraum;
    return [t ? Math.max(0, N - t) : 0, N];
  };

  // Kopf: Zähler, Standort, Weg im EM-Baum
  const em = d.em;
  const kopf = [
    el('p', { class: 'unterzeile', text: [em.name, em.nummer ? `Nr. ${em.nummer}` : null, em.virtuell ? 'virtueller Zähler' : null].filter(Boolean).join(' · ') }),
    em.standort ? el('p', { class: 'hinweistext', text: em.standort }) : null,
  ];
  const nav = [];
  if (d.eltern.length) {
    nav.push(el('div', { class: 'lg-nav' }, el('span', { class: 'hinweistext', text: 'Im EM unter' }),
      [...d.eltern].reverse().map((p) => el('button', { class: 'chip', type: 'button', title: p.name, onclick: () => weiter(p.id) }, kurzEm(p.name)))));
  }
  if (d.kinder.length) {
    nav.push(el('div', { class: 'lg-nav' }, el('span', { class: 'hinweistext', text: `Unterzähler (${d.kinder.length})` }),
      d.kinder.map((k) => el('button', { class: 'chip', type: 'button', title: k.name, onclick: () => weiter(k.id) }, kurzEm(k.name)))));
  }
  const knoepfe = d.bauteil_id ? el('div', { class: 'knoepfe' },
    el('button', { class: 'knopf', type: 'button', onclick: () => app.zeigeBauteil(d.bauteil_id) }, 'Karte des Zählers')) : null;

  if (d.aufloesung === 'keine') {
    return [...kopf, ...nav, knoepfe, el('p', { class: 'hinweistext', text: `Im Energiemanager gibt es für ${tagText(d.von)} – ${tagText(d.bis)} keine Werte dieses Zählers.` })];
  }

  // Steuerung
  const steuer = el('div', { class: 'lg-steuer' });
  const linie = el('div', { class: 'lg-grafik' });
  const linieLegende = el('div', { class: 'lg-legende hinweistext' });
  const teppich = el('div', { class: 'lg-grafik' });
  const teppichLegende = el('div', { class: 'lg-legende hinweistext' });
  const sprungZiel = el('div');
  const tipp = el('div', { class: 'lg-tipp', hidden: true, role: 'status' });
  const tabelle = el('details', { class: 'lg-tabelle' }, el('summary', { text: 'Tageswerte als Tabelle' }));
  tabelle.addEventListener('toggle', () => { if (tabelle.open) tabelleZeichnen(); });

  function chips(liste, aktiv, setze_, text) {
    return el('div', { class: 'chips' }, liste.map((x) => el('button', {
      class: `chip${aktiv(x) ? ' aktiv' : ''}`, type: 'button', 'aria-pressed': String(aktiv(x)), title: x.erkl || null,
      onclick: () => { setze_(x); merken(); alles(); },
    }, text(x))));
  }

  function steuerZeichnen() {
    const groessen = d.aufloesung === 'stunde' ? GROESSEN : GROESSEN.filter((g) => g.k === 'summe');
    setze(steuer,
      chips(groessen, (g) => g.k === zustand.groesse, (g) => { zustand.groesse = g.k; zustand.sprung = null; }, (g) => g.name),
      chips(ZEITRAUM, (z) => z.t === zustand.zeitraum, (z) => { zustand.zeitraum = z.t; }, (z) => z.name),
      el('div', { class: 'chips' }, el('button', {
        class: `chip${zustand.vorjahr ? ' aktiv' : ''}`, type: 'button', 'aria-pressed': String(zustand.vorjahr),
        title: 'Dieselbe Größe 364 Tage früher (gleiche Wochentage)',
        onclick: () => { zustand.vorjahr = !zustand.vorjahr; merken(); alles(); },
      }, 'Vorjahr')));
  }

  // ---- Linie ----
  const M = { l: 54, r: 12, o: 10, qualiH: 7 };
  function maße() {
    const breite = Math.max(280, Math.floor(linie.clientWidth || linie.parentElement?.clientWidth || 720));
    return { breite, plotB: breite - M.l - M.r };
  }

  function linieZeichnen() {
    const { breite, plotB } = maße();
    const [a, b] = bereich();
    const n = b - a;
    const H = breite < 500 ? 170 : 210;
    const unten = H - M.o;                // Grundlinie der Grafik
    const qualiY = H + 4;
    const gesamtH = qualiY + M.qualiH + 20;
    const g = groesse();
    const r = d.tage[g.k];
    const vj = (i) => (zustand.vorjahr && i - VORJAHR >= 0 ? r[i - VORJAHR] : null);
    const werte = [];
    for (let i = a; i < b; i++) {
      if (d.tage.flag[i] !== 'spitze' && r[i] !== null) werte.push(r[i]);
      const v = vj(i);
      if (v !== null && d.tage.flag[i - VORJAHR] !== 'spitze') werte.push(v);
    }
    const t = teilung(Math.min(0, ...werte), werte.length ? Math.max(...werte) : 1);
    const x = (i) => M.l + ((i - a) + 0.5) * (plotB / n);
    const y = (v) => {
      const k = Math.max(t.lo, Math.min(t.hi, v));
      return M.o + (1 - (k - t.lo) / (t.hi - t.lo)) * (unten - M.o);
    };
    const pfad = (wertVon) => {
      let p = '', offen = false;
      for (let i = a; i < b; i++) {
        const v = wertVon(i);
        if (v === null || v === undefined) { offen = false; continue; }
        p += `${offen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
        offen = true;
      }
      return p;
    };
    const svg = s('svg', { class: 'lg-svg', width: breite, height: gesamtH, viewBox: `0 0 ${breite} ${gesamtH}`, role: 'img',
      'aria-label': `${g.name} je Tag ${tagText(d.tage.datum[a])} – ${tagText(d.tage.datum[b - 1])} in ${einheit()}` });
    // Gitter + y-Achse
    for (const v of t.ticks) {
      svg.append(s('line', { x1: M.l, x2: breite - M.r, y1: y(v), y2: y(v), stroke: v === 0 ? F.achse : F.gitter, 'stroke-width': 1 }));
      svg.append(s('text', { x: M.l - 6, y: y(v) + 4, 'text-anchor': 'end', class: 'lg-achse' }, zahl(v, t.stellen)));
    }
    // x-Achse: Monatsanfänge, so viele wie Platz
    const proMonat = (plotB / n) * 30.4;
    const jeden = Math.max(1, Math.ceil(46 / proMonat));
    let monatZahl = 0;
    for (let i = a; i < b; i++) {
      const iso = d.tage.datum[i];
      if (iso.slice(8, 10) !== '01') continue;
      if (monatZahl++ % jeden) continue;
      const mon = Number(iso.slice(5, 7)) - 1;
      const text = n <= 120 ? `1. ${MONAT[mon]}` : mon === 0 || jeden >= 6 ? `${MONAT[mon]} ${iso.slice(2, 4)}` : MONAT[mon];
      svg.append(s('line', { x1: x(i), x2: x(i), y1: unten, y2: unten + 4, stroke: F.achse }));
      svg.append(s('text', { x: x(i), y: qualiY + M.qualiH + 14, 'text-anchor': 'middle', class: 'lg-achse' }, text));
    }
    // Datenqualität als Streifen unter der Grafik (gleiche Kennzeichen zusammengefasst)
    const bTag = plotB / n;
    for (let i = a; i < b;) {
      const f = d.tage.flag[i];
      let j = i + 1;
      while (j < b && d.tage.flag[j] === f) j++;
      if (f && QUALI[f]) {
        svg.append(s('rect', { x: M.l + (i - a) * bTag, y: qualiY, width: Math.max(1, (j - i) * bTag), height: M.qualiH, fill: QUALI[f].farbe },
          s('title', {}, `${QUALI[f].text}: ${tagText(d.tage.datum[i])}${j - i > 1 ? ` – ${tagText(d.tage.datum[j - 1])}` : ''}`)));
      }
      i = j;
    }
    // Sprünge
    for (const [k, sp] of (d.spruenge[g.k] || []).entries()) {
      if (sp.index < a || sp.index >= b) continue;
      const xs = M.l + (sp.index - a) * bTag;
      const gewaehlt = zustand.sprung === k;
      svg.append(s('line', { x1: xs, x2: xs, y1: M.o, y2: unten, stroke: gewaehlt ? F.gewaehlt : F.tinte,
        'stroke-width': gewaehlt ? 2 : 1.5, 'stroke-dasharray': '4 3' }));
      svg.append(s('text', { x: xs + 3, y: M.o + 10, class: 'lg-achse' }, sp.aenderung > 0 ? '▲' : '▼'));
    }
    // Reihen
    if (zustand.vorjahr) svg.append(s('path', { d: pfad(vj), fill: 'none', stroke: F.vorjahr, 'stroke-width': 1.5, 'stroke-linejoin': 'round' }));
    svg.append(s('path', { d: pfad((i) => r[i]), fill: 'none', stroke: F.reihe, 'stroke-width': 2, 'stroke-linejoin': 'round' }));
    // einzelne Tage zwischen Lücken als Punkt
    for (let i = a; i < b; i++) {
      if (r[i] !== null && (i === a || r[i - 1] === null) && (i === b - 1 || r[i + 1] === null)) {
        svg.append(s('circle', { cx: x(i), cy: y(r[i]), r: 2, fill: F.reihe }));
      }
    }
    // Fadenkreuz
    const kreuz = s('line', { y1: M.o, y2: unten, stroke: F.tinte, 'stroke-width': 1, visibility: 'hidden' });
    const punkt = s('circle', { r: 4, fill: F.reihe, stroke: '#fff', 'stroke-width': 2, visibility: 'hidden' });
    const treffer = s('rect', { x: M.l, y: M.o, width: plotB, height: qualiY + M.qualiH - M.o, fill: 'transparent', class: 'lg-treffer' });
    svg.append(kreuz, punkt, treffer);
    const zeige = (ev) => {
      const rect = svg.getBoundingClientRect();
      const i = Math.max(a, Math.min(b - 1, a + Math.floor((ev.clientX - rect.left - M.l) / bTag)));
      const xi = x(i);
      kreuz.setAttribute('x1', xi); kreuz.setAttribute('x2', xi); kreuz.setAttribute('visibility', 'visible');
      if (r[i] !== null) { punkt.setAttribute('cx', xi); punkt.setAttribute('cy', y(r[i])); punkt.setAttribute('visibility', 'visible'); } else punkt.setAttribute('visibility', 'hidden');
      const iso = d.tage.datum[i];
      const zeilen = [el('strong', { text: tagLang(iso) }), el('div', { text: `${g.name}: ${wert(r[i], einheit())}` })];
      if (zustand.vorjahr && i - VORJAHR >= 0) zeilen.push(el('div', { class: 'grau', text: `Vorjahr (${tagText(d.tage.datum[i - VORJAHR])}): ${wert(r[i - VORJAHR], einheit())}` }));
      const f = d.tage.flag[i];
      zeilen.push(el('div', { class: 'grau', text: f ? `${QUALI[f]?.text || f} (${d.tage.n[i]} Stundenwerte)` : `${d.tage.n[i]} Stundenwerte` }));
      tippZeigen(linie, ev, zeilen);
    };
    treffer.addEventListener('pointermove', zeige);
    treffer.addEventListener('pointerdown', zeige);
    treffer.addEventListener('pointerleave', () => { kreuz.setAttribute('visibility', 'hidden'); punkt.setAttribute('visibility', 'hidden'); tipp.hidden = true; });
    setze(linie, svg);

    // Legende: Reihe(n), Sprung, Qualität (nur vorkommende)
    const vorhanden = new Set(d.tage.flag.slice(a, b).filter(Boolean));
    setze(linieLegende,
      el('span', {}, el('i', { class: 'lg-strich', style: { background: F.reihe }, 'aria-hidden': 'true' }), ` ${g.name} (${g.erkl}, ${einheit()})`),
      zustand.vorjahr ? el('span', {}, el('i', { class: 'lg-strich', style: { background: F.vorjahr }, 'aria-hidden': 'true' }), ' Vorjahr (364 Tage früher)') : null,
      (d.spruenge[g.k] || []).length ? el('span', {}, el('i', { class: 'lg-sprung', 'aria-hidden': 'true' }), ' Sprung') : null,
      [...vorhanden].filter((f) => QUALI[f]).map((f) => el('span', {}, el('i', { class: 'lg-feld', style: { background: QUALI[f].farbe }, 'aria-hidden': 'true' }), ` ${QUALI[f].text}`)));
  }

  function tippZeigen(box, ev, zeilen) {
    setze(tipp, ...zeilen);
    tipp.hidden = false;
    const r = box.getBoundingClientRect();
    const w = tipp.offsetWidth, h = tipp.offsetHeight;
    let px = ev.clientX - r.left + 12;
    if (px + w > r.width) px = ev.clientX - r.left - w - 12;
    let py = ev.clientY - r.top - h - 10;
    if (py < 0) py = ev.clientY - r.top + 14;
    tipp.style.left = `${Math.max(0, px) + box.offsetLeft}px`;
    tipp.style.top = `${py + box.offsetTop}px`;
  }

  // ---- Teppich ----
  function teppichZeichnen() {
    if (!stunden) {
      setze(teppich, el('p', { class: 'hinweistext', text: 'Der Zähler liefert im Energiemanager nur Tageswerte – kein Tagesgang.' }));
      setze(teppichLegende);
      return;
    }
    const { breite, plotB } = maße();
    const [a, b] = bereich();
    const n = b - a;
    const hStunde = breite < 500 ? 5 : 6;
    const plotH = 24 * hStunde;
    const H = plotH + 22;
    const [lo, hi] = d.skala;
    const spanne = hi > lo ? hi - lo : 1;
    const farbe = RAMPE.map((c) => [parseInt(c.slice(1, 3), 16), parseInt(c.slice(3, 5), 16), parseInt(c.slice(5, 7), 16)]);
    const leer = [0xe9, 0xec, 0xef];
    const bild = new ImageData(n, 24);
    for (let i = a; i < b; i++) {
      for (let h = 0; h < 24; h++) {
        const v = stunden[i * 24 + h];
        const c = Number.isNaN(v) ? leer : farbe[Math.max(0, Math.min(RAMPE.length - 1, Math.round(((v - lo) / spanne) * (RAMPE.length - 1))))];
        const o = (h * n + (i - a)) * 4;
        bild.data[o] = c[0]; bild.data[o + 1] = c[1]; bild.data[o + 2] = c[2]; bild.data[o + 3] = 255;
      }
    }
    const roh = document.createElement('canvas');
    roh.width = n; roh.height = 24;
    roh.getContext('2d').putImageData(bild, 0, 0);
    const dpr = window.devicePixelRatio || 1;
    const cv = el('canvas', { class: 'lg-teppich', role: 'img',
      'aria-label': `Stundenwerte ${tagText(d.tage.datum[a])} – ${tagText(d.tage.datum[b - 1])}, je Spalte ein Tag, je Zeile eine Stunde` });
    cv.width = Math.round(breite * dpr); cv.height = Math.round(H * dpr);
    cv.style.width = `${breite}px`; cv.style.height = `${H}px`;
    const ctx = cv.getContext('2d');
    ctx.scale(dpr, dpr);
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(roh, M.l, 2, plotB, plotH);
    ctx.fillStyle = F.tinte;
    ctx.font = '11px system-ui, sans-serif';
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    for (const h of [0, 6, 12, 18]) ctx.fillText(`${h} Uhr`, M.l - 6, 2 + h * hStunde + hStunde / 2);
    ctx.strokeStyle = F.achse;
    ctx.strokeRect(M.l - 0.5, 1.5, plotB + 1, plotH + 1);
    // Sprünge auch hier, damit Linie und Teppich zusammen lesbar sind
    const bTag = plotB / n;
    ctx.setLineDash([4, 3]);
    for (const [k, sp] of (d.spruenge[groesse().k] || []).entries()) {
      if (sp.index < a || sp.index >= b) continue;
      ctx.strokeStyle = zustand.sprung === k ? F.gewaehlt : '#ffffff';
      ctx.lineWidth = zustand.sprung === k ? 2 : 1;
      const xs = M.l + (sp.index - a) * bTag;
      ctx.beginPath(); ctx.moveTo(xs, 2); ctx.lineTo(xs, 2 + plotH); ctx.stroke();
    }
    ctx.setLineDash([]);
    const zeige = (ev) => {
      const r = cv.getBoundingClientRect();
      const px = ev.clientX - r.left - M.l, py = ev.clientY - r.top - 2;
      if (px < 0 || px >= plotB || py < 0 || py >= plotH) { tipp.hidden = true; return; }
      const i = a + Math.floor(px / bTag), h = Math.floor(py / hStunde);
      const v = stunden[i * 24 + h];
      tippZeigen(teppich, ev, [el('strong', { text: tagLang(d.tage.datum[i]) }),
        el('div', { text: `${String(h).padStart(2, '0')}–${String(h + 1).padStart(2, '0')} Uhr: ${Number.isNaN(v) ? 'kein Wert' : wert(v, d.leistung_einheit)}` })]);
    };
    cv.addEventListener('pointermove', zeige);
    cv.addEventListener('pointerdown', zeige);
    cv.addEventListener('pointerleave', () => { tipp.hidden = true; });
    setze(teppich, cv);
    const verlauf = `linear-gradient(to right, ${RAMPE.join(', ')})`;
    setze(teppichLegende,
      el('span', {}, wert(lo, d.leistung_einheit), ' ', el('i', { class: 'lg-skala', style: { background: verlauf }, 'aria-hidden': 'true' }), ' ',
        `${wert(hi, d.leistung_einheit)} und mehr`),
      el('span', {}, el('i', { class: 'lg-feld', style: { background: F.leer }, 'aria-hidden': 'true' }), ' kein Wert'),
      el('span', { text: 'Farbskala: 2 % bis 98 % aller Stundenwerte; Ortszeit' }));
  }

  // ---- Sprünge ----
  function spruengeZeichnen() {
    const g = groesse();
    const liste = d.spruenge[g.k] || [];
    if (!liste.length) {
      setze(sprungZiel, el('h4', { text: `Sprünge (${g.name})` }),
        el('p', { class: 'hinweistext', text: 'Keine deutlichen Sprünge im Niveau gefunden.' }));
      return;
    }
    const e = einheit();
    setze(sprungZiel,
      el('h4', { text: `Sprünge (${g.name})` }),
      el('table', { class: 'tabelle lg-spruenge' },
        el('thead', {}, el('tr', {}, el('th', { text: 'ab' }), el('th', { class: 'zahl', text: 'vorher' }), el('th', { class: 'zahl', text: 'nachher' }),
          el('th', { class: 'zahl', text: 'Änderung' }))),
        el('tbody', {}, liste.map((sp, k) => el('tr', {
          class: zustand.sprung === k ? 'aktiv' : '', tabindex: '0', title: 'In Linie und Teppich markieren',
          onclick: () => springe(k), onkeydown: (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); springe(k); } },
        },
        el('td', { text: tagLang(sp.datum) }),
        el('td', { class: 'zahl', text: wert(sp.vorher, e) }),
        el('td', { class: 'zahl', text: wert(sp.nachher, e) }),
        el('td', { class: 'zahl', text: `${sp.aenderung > 0 ? '+' : ''}${wert(sp.aenderung, e)}${sp.prozent !== null ? ` (${prozent(sp.prozent)})` : ''}` }))))),
      el('p', { class: 'hinweistext', text: 'Median der 14 Tage davor gegen danach, nur Tage ohne Datenfehler. Ein Sprung zeigt, ab wann sich etwas geändert hat – nicht, warum.' }));
  }

  function springe(k) {
    zustand.sprung = zustand.sprung === k ? null : k;
    const sp = (d.spruenge[groesse().k] || [])[k];
    const [a] = bereich();
    if (sp && sp.index < a) { zustand.zeitraum = 0; merken(); }
    alles();
  }

  // ---- Qualität + Tabelle ----
  const q = d.qualitaet;
  const qualiTeile = ['luecke', 'teil', 'ersatz', 'null', 'spitze'].filter((k) => q[k]).map((k) => `${q[k]} ${q[k] === 1 ? 'Tag' : 'Tage'} ${QUALI[k].text}`);
  const quali = el('div', {},
    el('h4', { text: 'Datenqualität' }),
    el('p', { class: 'hinweistext', text: `${d.aufloesung === 'stunde' ? 'Stundenwerte' : 'Nur Tageswerte'} von ${q.daten_von ? tagText(q.daten_von) : '–'} bis ${q.daten_bis ? tagText(q.daten_bis) : '–'} `
      + `(abgefragt ${tagText(d.von)} – ${tagText(d.bis)}). ${qualiTeile.length ? `${qualiTeile.join(', ')}.` : 'Keine Auffälligkeiten.'}` }),
    q.ersatz || q.spitze ? el('p', { class: 'hinweistext', text: 'Ersatzwerte (Tag wie der Vortag oder alle Stunden gleich) und Ausreißer (z. B. Nachholwerte nach einer Lücke) zählen bei den Sprüngen nicht.' }) : null);

  function tabelleZeichnen() {
    const [a, b] = bereich();
    const zeilen = [];
    for (let i = b - 1; i >= a; i--) {
      const f = d.tage.flag[i];
      zeilen.push(el('tr', {},
        el('td', { text: tagLang(d.tage.datum[i]) }),
        ...['min', 'mittel', 'max'].map((k) => el('td', { class: 'zahl', text: wert(d.tage[k][i], '') })),
        el('td', { class: 'zahl', text: wert(d.tage.summe[i], '') }),
        el('td', { class: 'zahl', text: String(d.tage.n[i]) }),
        el('td', { text: f ? QUALI[f]?.text || f : '' })));
    }
    setze(tabelle, el('summary', { text: 'Tageswerte als Tabelle' }),
      el('div', { class: 'lg-tabelle-fenster' }, el('table', { class: 'tabelle' },
        el('thead', {}, el('tr', {}, el('th', { text: 'Tag' }),
          el('th', { class: 'zahl', text: `Min. (${d.leistung_einheit})` }), el('th', { class: 'zahl', text: `Mittel (${d.leistung_einheit})` }),
          el('th', { class: 'zahl', text: `Max. (${d.leistung_einheit})` }), el('th', { class: 'zahl', text: `Summe (${d.einheit})` }),
          el('th', { class: 'zahl', text: 'Std.' }), el('th', { text: 'Hinweis' }))),
        el('tbody', {}, zeilen))));
  }

  function alles() {
    steuerZeichnen();
    linieZeichnen();
    teppichZeichnen();
    spruengeZeichnen();
    if (tabelle.open) tabelleZeichnen();
  }

  const wurzel = el('div', { class: 'lg' },
    steuer,
    el('h4', { text: 'Tageswerte' }), linie, linieLegende,
    el('h4', { text: 'Stundenwerte' }), teppich, teppichLegende,
    sprungZiel, quali, tabelle, tipp);
  // Zeichnen, sobald die Breite bekannt ist; bei Größenänderung neu
  let breiteAlt = 0;
  const ro = new ResizeObserver(() => {
    if (!wurzel.isConnected) { ro.disconnect(); return; }
    const w = Math.floor(linie.clientWidth);
    if (w && Math.abs(w - breiteAlt) > 4) { breiteAlt = w; linieZeichnen(); teppichZeichnen(); }
  });
  requestAnimationFrame(() => { alles(); breiteAlt = Math.floor(linie.clientWidth); ro.observe(linie); });
  return [...kopf, ...nav, knoepfe, wurzel];
}
