// legende.js – Planlegende (Symbolerklärung) als Bild in einem Infofenster.
//
// Der Server liefert die Legende als gepacktes SVG (`/api/legenden/{id}/bild`, als Download,
// damit sie nie als Dokument im HA-Ursprung läuft). Hier wird sie entpackt und als blob:-Bild
// in ein <img> gesetzt – Skripte in SVG-Bildern laufen nicht. Zoom: Knöpfe, Strg + Mausrad,
// zwei Finger; verschieben mit gedrückter Maus oder einem Finger (Scrollen).

import * as api from './api.js';
import { el, setze, $, fehler, istHandy, speicher, auswahl } from './dom.js';

// Größte Bildbreite: Legenden ganzer Plansätze sind sehr breit (EPH-Starkstrom 155 m bei 1:1), lesbar wird die
// Schrift erst bei ~20 000 px. Browser zeichnen SVG-Bilder kachelweise als Vektor – kein Riesen-Bitmap.
const MAX_BREITE_PX = 24000;
const bilder = new Map();       // `${id}:${stand}` → blob-URL (bleiben bis zum Neuladen)

let fenster = null;
let liste = [];
let aktuell = null;
let zoom = 1;                   // 1 = Breite eingepasst
let basis = 0;                  // eingepasste Breite in px
let ladeNr = 0;
let beobachter = null;

async function bildUrl(leg) {
  const k = `${leg.id}:${leg.stand}`;
  if (bilder.has(k)) return bilder.get(k);
  if (typeof DecompressionStream === 'undefined') {
    throw new Error('Dieser Browser kann die Legende nicht entpacken (zu alt).');
  }
  const r = await fetch(api.url(`/api/legenden/${leg.id}/bild${api.qs({ v: leg.stand })}`), { credentials: 'same-origin' });
  if (!r.ok) throw new Error(r.status === 404 ? 'Legende nicht gefunden.' : `Legende nicht ladbar (Fehler ${r.status}).`);
  const svg = await new Response(r.body.pipeThrough(new DecompressionStream('gzip'))).blob();
  const u = URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml' }));
  bilder.set(k, u);
  return u;
}

function teile() {
  return { flaeche: $('.legende-flaeche', fenster), bild: $('.legende-flaeche img', fenster), stufe: $('.legende-stufe', fenster) };
}

// Zoom um einen Punkt der Fläche (Bildschirmkoordinaten relativ zur Fläche), Standard: Mitte
function setzeZoom(neu, punkt = null) {
  const { flaeche, bild, stufe } = teile();
  if (!bild || !basis) return;
  const max = Math.max(1, MAX_BREITE_PX / basis);
  neu = Math.min(max, Math.max(1, neu));
  const p = punkt || { x: flaeche.clientWidth / 2, y: flaeche.clientHeight / 2 };
  const fx = (flaeche.scrollLeft + p.x) / (basis * zoom);
  const fy = (flaeche.scrollTop + p.y) / (bild.offsetHeight || 1);
  const hoeheVorher = bild.offsetHeight || 1;
  zoom = neu;
  bild.style.width = `${Math.round(basis * zoom)}px`;
  const hoehe = bild.offsetHeight || hoeheVorher;
  flaeche.scrollLeft = fx * basis * zoom - p.x;
  flaeche.scrollTop = fy * hoehe - p.y;
  stufe.textContent = `${Math.round(zoom * 100)} %`;
}

function einpassen() {
  const { flaeche, bild } = teile();
  if (!bild) return;
  basis = Math.max(100, flaeche.clientWidth - 2);
  zoom = 1;
  setzeZoom(1);
  flaeche.scrollLeft = 0;
  flaeche.scrollTop = 0;
}

async function zeigeBild(leg) {
  aktuell = leg;
  speicher('legende_zuletzt', String(leg.id));
  const nr = ++ladeNr;
  const { flaeche } = teile();
  setze(flaeche, el('p', { class: 'hinweistext legende-laden', text: 'Legende wird geladen …' }));
  try {
    const u = await bildUrl(leg);
    if (nr !== ladeNr || !fenster) return;
    const img = el('img', { alt: `Legende ${leg.titel}`, draggable: 'false' });
    img.addEventListener('load', () => { if (nr === ladeNr) einpassen(); }, { once: true });
    img.addEventListener('error', () => setze(flaeche, el('p', { class: 'warnung', text: 'Die Legende lässt sich nicht anzeigen.' })), { once: true });
    img.src = u;
    setze(flaeche, img);
  } catch (e) {
    if (nr !== ladeNr) return;
    setze(flaeche, el('p', { class: 'warnung', text: e.message || String(e) }));
  }
}

// Ziehen mit der Maus, Strg + Rad, zwei Finger
function bedienung(flaeche) {
  const zeiger = new Map();
  let start = null;           // Mausziehen: {x, y, l, t}
  let pinch = null;           // {abstand, zoom}
  const lokal = (ev) => { const r = flaeche.getBoundingClientRect(); return { x: ev.clientX - r.left, y: ev.clientY - r.top }; };

  flaeche.addEventListener('wheel', (ev) => {
    if (!ev.ctrlKey && !ev.metaKey) return;
    ev.preventDefault();
    setzeZoom(zoom * Math.exp(-ev.deltaY * 0.0015), lokal(ev));
  }, { passive: false });

  // touch-action: none (CSS) – Verschieben mit einem Finger und Zoomen mit zwei macht alles dieses Modul
  const zieheAb = (p) => { start = { x: p.x, y: p.y, l: flaeche.scrollLeft, t: flaeche.scrollTop }; };
  flaeche.addEventListener('pointerdown', (ev) => {
    if (ev.pointerType === 'mouse' && ev.button !== 0) return;
    zeiger.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
    flaeche.setPointerCapture(ev.pointerId);
    if (zeiger.size === 1) {
      zieheAb({ x: ev.clientX, y: ev.clientY });
      flaeche.classList.add('zieht');
    } else if (zeiger.size === 2) {
      start = null;
      const [a, b] = [...zeiger.values()];
      pinch = { abstand: Math.hypot(a.x - b.x, a.y - b.y) || 1, zoom };
    }
  });
  flaeche.addEventListener('pointermove', (ev) => {
    if (!zeiger.has(ev.pointerId)) return;
    zeiger.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
    if (start) {
      flaeche.scrollLeft = start.l - (ev.clientX - start.x);
      flaeche.scrollTop = start.t - (ev.clientY - start.y);
    } else if (pinch && zeiger.size === 2) {
      const [a, b] = [...zeiger.values()];
      const r = flaeche.getBoundingClientRect();
      setzeZoom(pinch.zoom * (Math.hypot(a.x - b.x, a.y - b.y) / pinch.abstand),
        { x: (a.x + b.x) / 2 - r.left, y: (a.y + b.y) / 2 - r.top });
    }
  });
  const ende = (ev) => {
    if (!zeiger.delete(ev.pointerId)) return;
    if (zeiger.size === 1) { pinch = null; zieheAb([...zeiger.values()][0]); return; }   // von zwei auf einen Finger
    pinch = null;
    start = null;
    flaeche.classList.remove('zieht');
  };
  flaeche.addEventListener('pointerup', ende);
  flaeche.addEventListener('pointercancel', ende);
  flaeche.addEventListener('dblclick', (ev) => setzeZoom(zoom * 2, lokal(ev)));
}

// Fenster am Kopf verschieben (nur PC; am Handy füllt es den Bildschirm)
function verschiebbar(kopf) {
  let start = null;
  kopf.addEventListener('pointerdown', (ev) => {
    if (istHandy() || ev.button !== 0 || ev.target.closest('button, select')) return;
    const r = fenster.getBoundingClientRect();
    start = { x: ev.clientX, y: ev.clientY, l: r.left, t: r.top };
    kopf.setPointerCapture(ev.pointerId);
  });
  kopf.addEventListener('pointermove', (ev) => {
    if (!start) return;
    const l = Math.min(window.innerWidth - 80, Math.max(0, start.l + ev.clientX - start.x));
    const t = Math.min(window.innerHeight - 40, Math.max(0, start.t + ev.clientY - start.y));
    Object.assign(fenster.style, { left: `${l}px`, top: `${t}px`, right: 'auto' });
  });
  const ende = () => { start = null; };
  kopf.addEventListener('pointerup', ende);
  kopf.addEventListener('pointercancel', ende);
}

export function schliesseLegende() {
  if (!fenster) return;
  ladeNr++;
  beobachter?.disconnect();
  beobachter = null;
  fenster.remove();
  fenster = null;
  document.removeEventListener('keydown', taste);
}

function taste(ev) {
  if (ev.key === 'Escape' && fenster && !ev.defaultPrevented) schliesseLegende();
}

/** Zeigt eine der Legenden (mehrere → Auswahl im Kopf). `titel` z. B. der Gewerkname. */
export function zeigeLegende(legenden, { titel = 'Legende' } = {}) {
  if (!legenden?.length) return;
  schliesseLegende();
  liste = legenden;
  const gemerkt = Number(speicher('legende_zuletzt'));
  const erste = liste.find((l) => l.id === gemerkt) || liste[0];

  const wahl = liste.length > 1 ? auswahl(liste.map((l) => [l.id, l.titel]), erste.id, { 'aria-label': 'Legende wählen' }) : null;
  wahl?.addEventListener('change', () => zeigeBild(liste.find((l) => String(l.id) === wahl.value)));
  const kopf = el('div', { class: 'legende-kopf' },
    el('strong', { class: 'legende-titel', text: liste.length > 1 ? titel : `${titel}: ${erste.titel}` }),
    wahl,
    el('div', { class: 'legende-zoom' },
      el('button', { class: 'icon klein', type: 'button', 'aria-label': 'Verkleinern', onclick: () => setzeZoom(zoom / 1.5) }, '−'),
      el('span', { class: 'legende-stufe', text: '100 %' }),
      el('button', { class: 'icon klein', type: 'button', 'aria-label': 'Vergrößern', onclick: () => setzeZoom(zoom * 1.5) }, '+'),
      el('button', { class: 'icon klein', type: 'button', 'aria-label': 'Einpassen', title: 'Einpassen', onclick: einpassen }, '⤢')),
    el('button', { class: 'icon klein', type: 'button', 'aria-label': 'Legende schließen', onclick: schliesseLegende }, '✕'));
  const flaeche = el('div', { class: 'legende-flaeche', tabindex: '0' });
  fenster = el('div', { class: 'legende-fenster', role: 'dialog', 'aria-label': titel }, kopf, flaeche);
  document.body.append(fenster);
  verschiebbar(kopf);
  bedienung(flaeche);
  document.addEventListener('keydown', taste);
  // Größe des Fensters geändert (Desktop: Ziehgriff unten rechts) → Breite neu einpassen, Zoom bleibt
  beobachter = new ResizeObserver(() => {
    if (!fenster || !teile().bild) return;
    const neu = Math.max(100, flaeche.clientWidth - 2);
    if (Math.abs(neu - basis) < 4) return;
    basis = neu;
    setzeZoom(zoom);
  });
  beobachter.observe(flaeche);
  zeigeBild(erste).catch(fehler);
}
