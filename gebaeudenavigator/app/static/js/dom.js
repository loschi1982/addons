// dom.js – sichere DOM-Hilfen.
//
// WICHTIG: Das Add-on läuft im selben Ursprung wie Home Assistant. Nutzerdaten
// (Namen, Beschreibungen, Layernamen …) daher NIE per innerHTML einsetzen,
// sondern immer als Textknoten – el() erledigt das.

export function el(tag, attrs = {}, ...kinder) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'text') e.textContent = v;
    else if (k.startsWith('on') && typeof v === 'function') e.addEventListener(k.slice(2), v);
    else if (k === 'style' && typeof v === 'object') {
      for (const [p, w] of Object.entries(v)) {
        if (p.startsWith('--')) e.style.setProperty(p, w); else e.style[p] = w;
      }
    } else if (k === 'dataset') Object.assign(e.dataset, v);
    else if (k === 'value') e.value = v;
    else if (k === 'checked' || k === 'selected' || k === 'disabled') e[k] = !!v;
    else if (v === true) e.setAttribute(k, '');
    else e.setAttribute(k, String(v));
  }
  anhaengen(e, kinder);
  return e;
}

function anhaengen(e, kinder) {
  for (const kind of kinder.flat(Infinity)) {
    if (kind === null || kind === undefined || kind === false) continue;
    e.append(kind instanceof Node ? kind : String(kind));
  }
}

export function setze(e, ...kinder) {
  e.replaceChildren();
  anhaengen(e, kinder);
  return e;
}

export const $ = (sel, wurzel = document) => wurzel.querySelector(sel);

let toastTimer = null;
export function toast(text, art = 'info', dauer = 3500) {
  const t = document.getElementById('toast');
  t.textContent = text;
  t.className = 'sichtbar' + (art === 'fehler' ? ' fehler' : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.className = ''; }, dauer);
}

export function fehler(e) {
  console.error(e);
  toast(e && e.message ? e.message : String(e), 'fehler', 6000);
}

export function zahl(v, stellen = 2) {
  const f = 10 ** stellen;
  let n = Math.round(Number(v) * f) / f;
  if (n === 0) n = 0;            // kein "-0"
  return n.toLocaleString('de-DE', { maximumFractionDigits: stellen });
}

export function datum(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  return isNaN(d) ? iso : d.toLocaleString('de-DE', { dateStyle: 'short', timeStyle: 'short' });
}

export function auswahl(optionen, wert, attrs = {}) {
  // optionen: [[wert, text], …]
  return el('select', attrs, optionen.map(([w, t]) => el('option', { value: w, selected: String(w) === String(wert ?? '') }, t)));
}

export function istHandy() {
  return window.matchMedia('(max-width: 700px)').matches || window.matchMedia('(pointer: coarse)').matches;
}

export function speicher(schluessel, wert) {
  try {
    if (wert === undefined) return localStorage.getItem('gn.' + schluessel);
    localStorage.setItem('gn.' + schluessel, wert);
  } catch (_) { /* privater Modus o. Ä. */ }
  return null;
}
