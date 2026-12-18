// em.js – Werte aus dem Energiemanager (EM) in Karte, Zählerübersicht und Bereich.
//
// Alles kommt über das Add-on (/api/em/…); Zugangsdaten bleiben dort. Nutzerdaten nur als
// Text (el()), SVG nur aus Zahlen.

import * as api from './api.js';
import { el, setze, zahl } from './dom.js';

const SVG = 'http://www.w3.org/2000/svg';
function s(tag, attrs = {}, ...kinder) {
  const e = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) e.setAttribute(k, String(v));
  for (const k of kinder.flat()) if (k !== null && k !== undefined) e.append(k instanceof Node ? k : String(k));
  return e;
}

// „X01001-ANL001TEI001ZZZ101 - Trinkwasser …“ → „ZZZ101“ (kurz für Legenden)
export function kurzEm(text) {
  const t = String(text || '').split(' - ')[0].replace(/\(.*?\)/g, '').trim();
  const m = /([A-Z]{2,4}\d{2,3})$/.exec(t);
  return m ? m[1] : t;
}

export function menge(v, einheit, stellen = null) {
  if (v === null || v === undefined) return '–';
  const st = stellen ?? (Math.abs(v) >= 100 ? 0 : Math.abs(v) >= 10 ? 1 : 2);
  return `${zahl(v, st)} ${einheit || ''}`.trim();
}

function prozent(v) {
  if (v === null || v === undefined) return '';
  return `${v > 0 ? '+' : ''}${zahl(v, 0)} %`;
}

const MONAT = ['Jan', 'Feb', 'Mär', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez'];
const monatText = (m) => `${MONAT[Number(m.slice(5, 7)) - 1]} ${m.slice(2, 4)}`;

// Kurzzeile für Listen: „12 Mon. 1.234 m³ (+5 %) · Rest 12 % · nachts 0,12 m³/h“
export function kurzZeile(w) {
  if (!w) return null;
  const e = w.em?.einheit || '';
  const teile = [];
  if (w.j12 !== null && w.j12 !== undefined) teile.push(`12 Mon. ${menge(w.j12, e)}${w.aenderung !== null && w.aenderung !== undefined ? ` (${prozent(w.aenderung)})` : ''}`);
  if (w.rest_anteil !== null && w.rest_anteil !== undefined) teile.push(`ungezählt ${zahl(w.rest_anteil, 0)} %`);
  const g = w.grundlast;
  if (g?.aktuell !== null && g?.aktuell !== undefined) teile.push(`nachts ${menge(g.aktuell, `${e}/h`, 3)}`);
  return teile.join(' · ') || 'keine Werte im EM';
}

// Hinweis-Badges (Dauerlauf, Grundlast gestiegen, viel Ungezähltes)
export function hinweise(w) {
  const out = [];
  const g = w?.grundlast;
  if (g?.gestiegen) out.push(['fehler', 'Grundlast gestiegen', `Kleinster Stundenwert nachts jetzt ${zahl(g.aktuell, 3)}, vor einem Jahr ${zahl(g.vorjahr, 3)} je Stunde`]);
  else if (g?.dauerlauf) out.push(['laeuft', 'Dauerlauf', 'Unterzähler: an den letzten 7 Tagen auch nachts in jeder Stunde Verbrauch']);
  if (w?.rest_anteil !== null && w?.rest_anteil !== undefined && w.unterzaehler_em && Math.abs(w.rest_anteil) >= 20) {
    out.push(['', `${zahl(w.rest_anteil, 0)} % ungezählt`, 'Anteil, den keiner der Unterzähler im EM erfasst']);
  }
  return out.map(([k, t, tip]) => el('span', { class: `badge ${k}`.trim(), text: t, title: tip }));
}

// Abschnitt „Energiemanager“ der Bauteil-Karte (lädt selbst nach)
export function emAbschnitt(app, b) {
  const ziel = el('section', { class: 'em-abschnitt' },
    el('h3', { text: 'Energiemanager' }),
    el('p', { class: 'hinweistext' }, el('span', { class: 'lade' }), ' Werte werden geholt …'));
  api.get(`/api/em/zaehler/${b.id}`).then((d) => {
    if (!ziel.isConnected && ziel.parentNode === null) return;
    setze(ziel, ...emInhalt(app, d));
  }).catch((e) => {
    setze(ziel, el('h3', { text: 'Energiemanager' }), el('p', { class: 'hinweistext', text: e.message || 'Keine Werte.' }));
  });
  return ziel;
}

function emInhalt(app, d) {
  const e = d.em.einheit || '';
  const teile = [
    el('h3', { text: 'Energiemanager' }),
    el('p', { class: 'unterzeile', text: [d.em.name, d.em.nummer ? `Nr. ${d.em.nummer}` : null].filter(Boolean).join(' · ') }),
  ];
  const hw = hinweise({ ...d, unterzaehler_em: d.unterzaehler.length });
  if (hw.length) teile.push(el('div', { class: 'badges' }, hw));
  const lastgang = (id) => app.zeigeLastgang(id, { zurueck: () => app.zeigeBauteil(d.bauteil_id, { fliegen: false }) });
  teile.push(el('div', { class: 'knoepfe' }, el('button', {
    class: 'knopf', type: 'button', title: 'Stundenwerte der letzten zwei Jahre: Grundlast, Spitzen, Sprünge, Datenlücken',
    onclick: () => lastgang(d.em.id),
  }, 'Lastgang')));
  teile.push(el('dl', { class: 'eigenschaften' },
    d.em_eltern?.length ? [
      el('dt', { text: 'Im EM unter' }),
      el('dd', { title: d.em_eltern.map((x) => x.name).join(' ← '),
        text: `${[...d.em_eltern].reverse().map((x) => kurzEm(x.name)).join(' → ')} (${d.em_eltern.length >= 2 ? 'Unterzähler' : 'Hauptzähler'})` }),
    ] : null,
    el('dt', { text: 'Letzte 12 Monate' }),
    el('dd', { text: `${menge(d.j12, e)}${d.zeitraum ? ` (${monatText(d.zeitraum[0])} – ${monatText(d.zeitraum[1])})` : ''}` }),
    el('dt', { text: 'Vorjahreszeitraum' }),
    el('dd', { text: `${menge(d.vj12, e)}${d.aenderung !== null && d.aenderung !== undefined ? ` → ${prozent(d.aenderung)}` : ''}` }),
    d.unterzaehler.length ? [
      el('dt', { text: 'Unterzähler (EM)' }), el('dd', { text: `${menge(d.unterzaehler12, e)} (${d.unterzaehler.length} Zähler)` }),
      el('dt', { text: 'Ungezählter Rest' }), el('dd', { text: `${menge(d.rest12, e)}${d.rest_anteil !== null && d.rest_anteil !== undefined ? ` = ${zahl(d.rest_anteil, 0)} %` : ''}` }),
    ] : null,
    el('dt', { text: 'Grundlast nachts' }),
    el('dd', { text: d.grundlast?.aktuell !== null && d.grundlast?.aktuell !== undefined
      ? `${menge(d.grundlast.aktuell, `${e}/h`, 3)}${d.grundlast.vorjahr !== null && d.grundlast.vorjahr !== undefined ? ` (Vorjahr ${menge(d.grundlast.vorjahr, `${e}/h`, 3)})` : ''}`
      : 'keine Stundenwerte' }),
    el('dt', { text: 'Daten bis' }), el('dd', { text: d.grundlast?.daten_bis || d.daten_bis || '–' })));
  teile.push(monatsBalken(d.monate, e));
  if (d.grundlast?.tage?.length > 2) teile.push(grundlastLinie(d.grundlast.tage, e));
  if (d.unterzaehler.length) {
    teile.push(el('h4', { text: 'Unterzähler im EM (12 Monate)' }));
    teile.push(el('ul', { class: 'liste kompakt' }, d.unterzaehler.map((k) => el('li', {
      class: k.bauteil_id ? '' : 'still', onclick: k.bauteil_id ? () => app.zeigeBauteil(k.bauteil_id) : null,
    }, el('div', { class: 'haupt' }, el('div', { text: k.name }),
      el('div', { class: 'neben', text: k.bauteil_id ? 'im Plan gesetzt' : 'noch kein Bauteil mit diesem EM-Zähler' })),
    el('span', { class: 'zahl', text: menge(k.j12, k.einheit) }),
    el('button', {
      class: 'knopf klein', type: 'button', title: `Lastgang ${k.name}`,
      onclick: (ev) => { ev.stopPropagation(); lastgang(k.id); },
    }, 'Lastgang')))));
  }
  if (d.netz) {
    const n = d.netz;
    teile.push(el('p', { class: 'hinweistext' },
      `Im Leitungsnetz: ${n.eltern ? `hinter ${n.eltern.kennung}` : 'kein Zähler davor'}`,
      n.kinder.length ? `, ${n.kinder.length} Zähler dahinter (${n.kinder.map((k) => k.kennung).join(', ')})` : ', kein Zähler dahinter', '.'));
  }
  return teile;
}

// 13 Monate als Balken (dunkel = Monat, hell = derselbe Monat im Vorjahr)
function monatsBalken(monate, einheit) {
  const werte = monate.flatMap((m) => [m.wert, m.vorjahr]).filter((v) => v !== null && v !== undefined);
  const max = Math.max(...werte, 0);
  if (!max) return el('p', { class: 'hinweistext', text: 'Keine Monatswerte im EM.' });
  const B = 22, H = 90, L = 4;
  const svg = s('svg', { class: 'em-balken', viewBox: `0 0 ${monate.length * B + L} ${H + 16}`, role: 'img',
    'aria-label': `Monatsverbrauch der letzten ${monate.length} Monate mit Vorjahr` },
  monate.map((m, i) => {
    const x = L + i * B;
    const h = (v) => (v ? Math.max(1, (v / max) * H) : 0);
    const tip = `${monatText(m.monat)}: ${menge(m.wert, einheit)} (Vorjahr ${menge(m.vorjahr, einheit)})${m.laufend ? ' – laufender Monat' : ''}`;
    return s('g', {},
      s('title', {}, tip),
      s('rect', { x, y: H - h(m.vorjahr), width: B - 12, height: h(m.vorjahr), class: 'vorjahr' }),
      s('rect', { x: x + 6, y: H - h(m.wert), width: B - 10, height: h(m.wert), class: m.laufend ? 'wert laufend' : 'wert' }),
      i % 3 === 0 ? s('text', { x: x + B / 2 - 2, y: H + 12, 'text-anchor': 'middle' }, monatText(m.monat)) : null);
  }));
  return el('figure', { class: 'em-grafik' }, svg,
    el('figcaption', { class: 'hinweistext' },
      el('i', { class: 'em-leg wert', 'aria-hidden': 'true' }), ' Monat ',
      el('i', { class: 'em-leg vorjahr', 'aria-hidden': 'true' }), ` Vorjahr · größter Wert ${menge(max, einheit)}`));
}

// Kleinster Stundenwert je Tag (Grundlast) als Linie
function grundlastLinie(tage, einheit) {
  const W = 280, H = 50;
  const werte = tage.map(([, v]) => v);
  const max = Math.max(...werte, 1e-9);
  const pkt = tage.map(([, v], i) => `${(i / (tage.length - 1)) * W},${H - (v / max) * (H - 4) - 2}`).join(' ');
  return el('figure', { class: 'em-grafik' },
    s('svg', { class: 'em-linie', viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': 'Grundlast nachts je Tag' },
      s('line', { x1: 0, y1: H - 2, x2: W, y2: H - 2, class: 'null' }),
      s('polyline', { points: pkt }),
      tage.map(([t, v], i) => s('circle', { cx: (i / (tage.length - 1)) * W, cy: H - (v / max) * (H - 4) - 2, r: 2.2 },
        s('title', {}, `${t}: ${menge(v, `${einheit}/h`, 3)}`)))),
    el('figcaption', { class: 'hinweistext', text: `Grundlast: kleinster Stundenwert je Tag, ${tage[0][0]} – ${tage.at(-1)[0]} (höchster ${menge(max, `${einheit}/h`, 3)})` }));
}
