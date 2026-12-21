// begehung.js – durchs Gebäude gehen: Ich-Ansicht (Augenhöhe 1,63 m) oder Figur (1,75 m), nur das Geschoss, in dem
// man steht. Hindernis sind allein die Wand-Segmente des Grundrisses: Türöffnungen sind im Plan Lücken in den Wänden,
// Türblätter nur Linien auf dem Boden – alle Türen stehen offen. „Durch Wände“ schaltet die Kollision ab.
//
// Raster je Geschoss (1-m-Zellen → Wand-Segmente, beim ersten Betreten gebaut). Darauf: Kollision (Kreis 0,25 m,
// Teilschritte ≤ 0,1 m, man gleitet an der Wand entlang), Sicht in der Draufsicht (Strecke × Wände), freie Stelle
// beim Geschosswechsel, Startblick in die freieste Richtung.
// In Sichtweite (alle 200 ms neu): Pins ≤ 25 m ohne Wand dazwischen, Raumschilder, Elektrogeräte in der Nähe und bis
// zu drei Zähler mit Kurzwerten aus dem Energiemanager (/api/em/kurz). Das Overlay fragt `z.begehung.sicht` ab.
// Nutzerdaten nur über el()/setze() (kein innerHTML).

import * as api from './api.js';
import { el, setze, $, speicher, toast, istHandy } from './dom.js';
import { menge, kurzEm } from './em.js';

const AUGE_M = 1.63;            // Augenhöhe (Figur 1,75 m)
const KOPF_M = 1.6;             // Figur: Bezugspunkt der Kamera
const RADIUS = 0.25;            // Abstand zur Wand
const TEILSCHRITT = 0.1;        // m – kleiner als RADIUS, sonst ginge es durch dünne Wände
const GEHEN = 1.4, SCHNELL = 3.5;   // m/s
const DREHEN = 1.8;             // rad/s (Tasten)
const NEIGUNG_MAX = 80 * Math.PI / 180;
const FIGUR_HINTER = 2.8, FIGUR_UEBER = 0.6;   // Kamera hinter bzw. über der Figur
const ZELLE = 1;                // m
const SICHT_MS = 200;
const KULANZ_M = 0.3;           // Ziel darf so weit hinter einer Wandfläche liegen (Pins an der Wand)
const PIN_M = 25, MAX_PINS = 150, FERN_M = 12, ETIKETT_M = 8, MAX_ETIKETTEN = 30;   // Technikzentralen: Hunderte Bauteile
const RAUM_M = 15, MAX_RAEUME = 12, RAUM_HIER_M = 12;
const GERAET_M = 6, MAX_GERAETE = 80, ZAEHLER_M = 12, MAX_ZAEHLER = 3, MAX_ZAEHLER_HANDY = 2;
export const RAUMSCHILD_M = 2.2;  // Höhe der Raumschilder über dem Boden
const KARTE_M = 30;             // Minikarte: Ausschnitt in m
const KARTE_PX_M = 8;           // Minikarte: Auflösung des Grundrissbilds
const TIPP_MAX_M = 40;          // Boden antippen: weiter weg wird nicht gegangen
const FARBE = { aktuell: '#1b5e7b', vorjahr: '#8a94a0', null: '#d6dbe1' };
const MONAT = ['Jan', 'Feb', 'Mär', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez'];

const istZaehler = (typ) => typ?.schluessel === 'zaehler' || /zähler/i.test(typ?.name || '');
const leereSicht = () => ({ pins: new Set(), etikett: new Set(), fern: new Set(), raeume: [], geraete: [], zaehler: [] });
const winkel = (w) => Math.atan2(Math.sin(w), Math.cos(w));   // auf −π … π
const monatText = (m) => `${MONAT[Number(m.slice(5, 7)) - 1]} ${m.slice(2, 4)}`;

// --- Raster: Wand-Segmente je 1-m-Zelle ----------------------------------------------

function naechster(s, o, px, py) {
  const ax = s[o], ay = s[o + 1], ex = s[o + 2] - ax, ey = s[o + 3] - ay;
  const l2 = ex * ex + ey * ey;
  let t = l2 > 0 ? ((px - ax) * ex + (py - ay) * ey) / l2 : 0;
  t = t < 0 ? 0 : t > 1 ? 1 : t;
  return [ax + t * ex, ay + t * ey];
}

export class Raster {
  constructor(seg) {
    this.seg = seg;
    const n = seg.length / 4;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (let i = 0; i < seg.length; i += 2) {
      const x = seg[i], y = seg[i + 1];
      if (x < x0) x0 = x;
      if (x > x1) x1 = x;
      if (y < y0) y0 = y;
      if (y > y1) y1 = y;
    }
    if (!n) { x0 = y0 = 0; x1 = y1 = 1; }
    this.x0 = x0 - 1; this.y0 = y0 - 1;
    this.nx = Math.max(1, Math.ceil((x1 - x0 + 2) / ZELLE));
    this.ny = Math.max(1, Math.ceil((y1 - y0 + 2) / ZELLE));
    const zellen = this.nx * this.ny;
    const start = new Uint32Array(zellen + 1);
    for (let i = 0; i < n; i++) this._strecke(seg[i * 4], seg[i * 4 + 1], seg[i * 4 + 2], seg[i * 4 + 3], (c) => { start[c + 1]++; });
    for (let c = 0; c < zellen; c++) start[c + 1] += start[c];
    const pos = start.slice(0, zellen);
    this.liste = new Uint32Array(start[zellen]);
    for (let i = 0; i < n; i++) this._strecke(seg[i * 4], seg[i * 4 + 1], seg[i * 4 + 2], seg[i * 4 + 3], (c) => { this.liste[pos[c]++] = i; });
    this.start = start;
    this.marke = new Uint32Array(n);
    this.runde = 0;
  }

  // alle Zellen, die die Strecke berührt (zeilenweise, genau)
  _strecke(ax, ay, bx, by, fn) {
    ax = (ax - this.x0) / ZELLE; ay = (ay - this.y0) / ZELLE; bx = (bx - this.x0) / ZELLE; by = (by - this.y0) / ZELLE;
    const ylo = Math.min(ay, by), yhi = Math.max(ay, by);
    const r0 = Math.max(0, Math.floor(ylo)), r1 = Math.min(this.ny - 1, Math.floor(yhi));
    for (let r = r0; r <= r1; r++) {
      let xa = ax, xb = bx;
      if (by !== ay) {
        const ya = Math.max(r, ylo), yb = Math.min(r + 1, yhi);
        xa = ax + (bx - ax) * (ya - ay) / (by - ay);
        xb = ax + (bx - ax) * (yb - ay) / (by - ay);
      }
      const c0 = Math.max(0, Math.floor(Math.min(xa, xb))), c1 = Math.min(this.nx - 1, Math.floor(Math.max(xa, xb)));
      for (let c = c0; c <= c1; c++) fn(r * this.nx + c);
    }
  }

  _neueRunde() {
    if (++this.runde >= 0xffffffff) { this.marke.fill(0); this.runde = 1; }
    return this.runde;
  }

  // jedes Segment in den Zellen um (x, y) ± r genau einmal
  jede(x, y, r, fn) {
    const runde = this._neueRunde();
    const c0 = Math.max(0, Math.floor((x - r - this.x0) / ZELLE)), c1 = Math.min(this.nx - 1, Math.floor((x + r - this.x0) / ZELLE));
    const r0 = Math.max(0, Math.floor((y - r - this.y0) / ZELLE)), r1 = Math.min(this.ny - 1, Math.floor((y + r - this.y0) / ZELLE));
    for (let zr = r0; zr <= r1; zr++) {
      for (let c = c0; c <= c1; c++) {
        const z = zr * this.nx + c;
        for (let k = this.start[z]; k < this.start[z + 1]; k++) {
          const i = this.liste[k];
          if (this.marke[i] === runde) continue;
          this.marke[i] = runde;
          if (fn(i) === false) return;
        }
      }
    }
  }

  // Anteil t ∈ [0, 1] der Strecke a → b bis zur ersten Wand (1 = frei)
  treffer(ax, ay, bx, by) {
    const runde = this._neueRunde();
    const s = this.seg, m = this.marke, dx = bx - ax, dy = by - ay;
    let best = 1;
    this._strecke(ax, ay, bx, by, (c) => {
      for (let k = this.start[c]; k < this.start[c + 1]; k++) {
        const i = this.liste[k];
        if (m[i] === runde) continue;
        m[i] = runde;
        const o = i * 4;
        const ex = s[o + 2] - s[o], ey = s[o + 3] - s[o + 1];
        const nenner = dx * ey - dy * ex;
        if (Math.abs(nenner) < 1e-12) continue;            // parallel
        const fx = s[o] - ax, fy = s[o + 1] - ay;
        const t = (fx * ey - fy * ex) / nenner, u = (fx * dy - fy * dx) / nenner;
        if (t >= 0 && t < best && u >= 0 && u <= 1) best = t;
      }
    });
    return best;
  }

  // keine Wand zwischen a und b (b darf bis `kulanz` hinter einer Wandfläche liegen)
  sieht(ax, ay, bx, by, kulanz = KULANZ_M) {
    const l = Math.hypot(bx - ax, by - ay);
    if (l <= kulanz) return true;
    const f = (l - kulanz) / l;
    return this.treffer(ax, ay, ax + (bx - ax) * f, ay + (by - ay) * f) >= 1;
  }

  frei(x, y, r = RADIUS + 0.02) {
    let frei = true;
    this.jede(x, y, r, (i) => {
      const [qx, qy] = naechster(this.seg, i * 4, x, y);
      if (Math.hypot(qx - x, qy - y) < r) { frei = false; return false; }
      return true;
    });
    return frei;
  }

  // nächste Stelle ohne Wand im Radius, in einer Spirale bis `max` m (null = keine)
  freierPunkt(x, y, max = 3) {
    if (this.frei(x, y)) return { x, y };
    for (let r = 0.25; r <= max + 1e-9; r += 0.25) {
      const n = Math.max(8, Math.round((2 * Math.PI * r) / 0.25));
      for (let k = 0; k < n; k++) {
        const w = (2 * Math.PI * k) / n;
        const px = x + r * Math.cos(w), py = y + r * Math.sin(w);
        if (this.frei(px, py)) return { x: px, y: py };
      }
    }
    return null;
  }

  // Kreis aus der Wand schieben (entlang der Normalen; mehrere Runden für Ecken)
  schiebeRaus(p) {
    for (let runde = 0; runde < 3; runde++) {
      let bewegt = false;
      this.jede(p.x, p.y, RADIUS + 0.05, (i) => {
        const [qx, qy] = naechster(this.seg, i * 4, p.x, p.y);
        const dx = p.x - qx, dy = p.y - qy, d = Math.hypot(dx, dy);
        if (d >= RADIUS) return true;
        let nx, ny;
        if (d > 1e-6) { nx = dx / d; ny = dy / d; } else {
          const o = i * 4, ex = this.seg[o + 2] - this.seg[o], ey = this.seg[o + 3] - this.seg[o + 1], l = Math.hypot(ex, ey) || 1;
          nx = -ey / l; ny = ex / l;
        }
        p.x += nx * (RADIUS - d); p.y += ny * (RADIUS - d);
        bewegt = true;
        return true;
      });
      if (!bewegt) break;
    }
    return p;
  }

  bewege(von, dx, dy) {
    const l = Math.hypot(dx, dy);
    const n = Math.max(1, Math.ceil(l / TEILSCHRITT));
    const p = { x: von.x, y: von.y };
    for (let k = 0; k < n; k++) { p.x += dx / n; p.y += dy / n; this.schiebeRaus(p); }
    return p;
  }

  // freieste Richtung (längster freier Strahl bis 20 m aus 16 Richtungen, Norden zuerst)
  blickrichtung(x, y) {
    let best = Math.PI / 2, bestL = -1;
    for (let k = 0; k < 16; k++) {
      const w = (((4 + k) % 16) * Math.PI) / 8;
      const l = this.treffer(x, y, x + Math.cos(w) * 20, y + Math.sin(w) * 20);
      if (l > bestL + 1e-6) { bestL = l; best = w; }
    }
    return best;
  }
}

// --- Begehung ---------------------------------------------------------------------------

export class Begehung {
  constructor(app) {
    this.app = app;
    this.viewer = app.viewer;
    this.z = app.z;
    this.aktiv = false;
    this.raster = new Map();          // geschoss_id -> {stand, raster, bild}
    this.zaehlerDaten = new Map();    // bauteil_id -> {zustand: wartet|da|ohne|fehler, daten}
    this.warteschlange = [];
    this.laufend = 0;
    this.kartenEl = new Map();        // bauteil_id -> Element der Zählerkarte
    this.tasten = new Set();
    this.ansicht = speicher('begehung_ansicht') === 'figur' ? 'figur' : 'ich';
    this.durchWaende = false;
    this.sicht = leereSicht();
    this.pos = { x: 0, y: 0 };
    this.richtung = Math.PI / 2;
    this.neigung = 0;
    this.geschoss = null;
    this.raum = null;
    this.ziel = null;
    this.joy = null;
    this.zeiger = null;
    this._ortText = '';
    this._baueHud();
    this._verdrahte();
  }

  // --- Oberfläche ---------------------------------------------------------------

  _baueHud() {
    this.hud = $('#begehung');
    this.karten = $('#overlay-begehung');
    this.ort = el('div', { class: 'bg-ort', 'aria-live': 'polite' });
    this.knopfIch = el('button', { type: 'button', title: 'Ich-Ansicht: Augenhöhe 1,63 m (Taste V)', onclick: () => this.setzeAnsicht('ich') }, 'Ich');
    this.knopfFigur = el('button', { type: 'button', title: 'Figur (1,75 m) von hinten (Taste V)', onclick: () => this.setzeAnsicht('figur') }, 'Figur');
    this.knopfRunter = el('button', {
      type: 'button', class: 'bg-geschoss', title: 'Ein Geschoss tiefer (Bild ↓)', 'aria-label': 'Ein Geschoss tiefer',
      onclick: () => this.wechsleGeschoss(-1),
    }, '▼');
    this.knopfHoch = el('button', {
      type: 'button', class: 'bg-geschoss', title: 'Ein Geschoss höher (Bild ↑)', 'aria-label': 'Ein Geschoss höher',
      onclick: () => this.wechsleGeschoss(+1),
    }, '▲');
    this.knopfWand = el('button', {
      type: 'button', class: 'bg-wand', 'aria-pressed': 'false',
      title: 'Ohne Kollision gehen – für Stellen, an denen der Plan keine Öffnung zeigt',
      onclick: () => this.setzeDurchWaende(!this.durchWaende),
    }, 'Durch Wände');
    const ende = el('button', { type: 'button', class: 'bg-ende', title: 'Begehung beenden (Esc)', onclick: () => this.app.beendeBegehung() }, 'Beenden');
    this.karte = el('canvas', { class: 'bg-karte', title: 'Minikarte (Norden oben) – antippen, um dorthin zu springen', 'aria-label': 'Minikarte' });
    this.stickKnopf = el('div', { class: 'bg-stick-knopf' });
    this.stick = el('div', { class: 'bg-stick', 'aria-hidden': 'true' }, this.stickKnopf);
    this.hilfe = el('div', { class: 'bg-hilfe' });
    setze(this.hud,
      el('div', { class: 'bg-kopf' }, this.ort,
        el('div', { class: 'bg-knoepfe' },
          el('div', { class: 'segment', role: 'group', 'aria-label': 'Ansicht der Begehung' }, this.knopfIch, this.knopfFigur),
          el('span', { class: 'bg-paar' }, this.knopfRunter, this.knopfHoch),
          this.knopfWand, ende)),
      this.karte, this.stick, this.hilfe);
  }

  _verdrahte() {
    window.addEventListener('keydown', (e) => this._taste(e, true));
    window.addEventListener('keyup', (e) => this._taste(e, false));
    window.addEventListener('blur', () => { this.tasten.clear(); });
    const lw = this.viewer.canvas;
    lw.addEventListener('pointerdown', (e) => {
      if (!this.aktiv || this.zeiger) return;
      this.zeiger = { id: e.pointerId, x: e.clientX, y: e.clientY };
    });
    lw.addEventListener('pointermove', (e) => {
      const z = this.zeiger;
      if (!this.aktiv || !z || e.pointerId !== z.id) return;
      const dx = e.clientX - z.x, dy = e.clientY - z.y;
      z.x = e.clientX; z.y = e.clientY;
      // Bild mitnehmen (wie bei Panoramen): nach rechts ziehen dreht nach links, nach unten ziehen hebt den Blick
      const k = e.pointerType === 'touch' ? 0.006 : 0.005;
      this.richtung = winkel(this.richtung + dx * k);
      this.neigung = Math.max(-NEIGUNG_MAX, Math.min(NEIGUNG_MAX, this.neigung + dy * k));
      this._neu = true;
    });
    const los = (e) => { if (this.zeiger?.id === e.pointerId) this.zeiger = null; };
    lw.addEventListener('pointerup', los);
    lw.addEventListener('pointercancel', los);
    lw.addEventListener('pointerleave', los);

    // Joystick (Handy): Auslenkung = Richtung, bis 70 % gehen, darüber schneller
    this.stick.addEventListener('pointerdown', (e) => {
      if (!this.aktiv) return;
      e.preventDefault();
      this.stick.setPointerCapture(e.pointerId);
      const r = this.stick.getBoundingClientRect();
      this._stick = { id: e.pointerId, cx: r.left + r.width / 2, cy: r.top + r.height / 2, r: r.width / 2 - 10 };
      this._stickBewegt(e);
    });
    this.stick.addEventListener('pointermove', (e) => { if (this._stick?.id === e.pointerId) this._stickBewegt(e); });
    const stickLos = (e) => {
      if (this._stick?.id !== e.pointerId) return;
      this._stick = null;
      this.joy = null;
      this.stickKnopf.style.transform = '';
    };
    this.stick.addEventListener('pointerup', stickLos);
    this.stick.addEventListener('pointercancel', stickLos);

    this.karte.addEventListener('click', (e) => {
      if (!this.aktiv) return;
      const r = this.karte.getBoundingClientRect();
      const m = r.width / KARTE_M;
      this.springe(this.pos.x + (e.clientX - r.left - r.width / 2) / m, this.pos.y - (e.clientY - r.top - r.height / 2) / m);
    });
    // Zählerkarte antippen → Karte des Zählers (mit EM-Werten und Lastgang)
    this.karten.addEventListener('click', (e) => {
      const k = e.target.closest('.bg-zaehler');
      if (k) { e.stopPropagation(); this.app.zeigeBauteil(Number(k.dataset.id), { fliegen: false }); }
    });
  }

  _stickBewegt(e) {
    const s = this._stick;
    let dx = e.clientX - s.cx, dy = e.clientY - s.cy;
    const l = Math.hypot(dx, dy);
    if (l > s.r) { dx *= s.r / l; dy *= s.r / l; }
    this.stickKnopf.style.transform = `translate(${dx}px, ${dy}px)`;
    this.joy = { vor: -dy / s.r, seit: dx / s.r };
    this.ziel = null;
    this._hilfeWeg();
  }

  _taste(e, runter) {
    if (!this.aktiv) return;
    if (runter && (e.ctrlKey || e.metaKey || e.altKey || e.target?.closest?.('input, textarea, select, [contenteditable="true"]'))) return;
    const k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
    if (['w', 'a', 's', 'd', 'q', 'e', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Shift'].includes(k)) {
      if (runter) { this.tasten.add(k); this.ziel = null; this._hilfeWeg(); } else this.tasten.delete(k);
      if (runter && k.startsWith('Arrow')) e.preventDefault();
      return;
    }
    if (!runter) return;
    if (k === 'v') this.setzeAnsicht(this.ansicht === 'ich' ? 'figur' : 'ich');
    else if (k === 'PageUp') { e.preventDefault(); this.wechsleGeschoss(+1); } else if (k === 'PageDown') { e.preventDefault(); this.wechsleGeschoss(-1); }
  }

  setzeAnsicht(a) {
    this.ansicht = a === 'figur' ? 'figur' : 'ich';
    speicher('begehung_ansicht', this.ansicht);
    this.knopfIch.classList.toggle('aktiv', this.ansicht === 'ich');
    this.knopfFigur.classList.toggle('aktiv', this.ansicht === 'figur');
    this.knopfIch.setAttribute('aria-pressed', String(this.ansicht === 'ich'));
    this.knopfFigur.setAttribute('aria-pressed', String(this.ansicht === 'figur'));
    this._neu = true;
  }

  setzeDurchWaende(an) {
    this.durchWaende = !!an;
    this.knopfWand.setAttribute('aria-pressed', String(this.durchWaende));
    this.knopfWand.classList.toggle('aktiv', this.durchWaende);
    // wieder aus: aus der Wand heraus an die nächste freie Stelle
    if (!this.durchWaende) {
      const p = this._raster()?.freierPunkt(this.pos.x, this.pos.y);
      if (p) { this.pos = p; this._neu = true; }
    }
  }

  _hilfeWeg() {
    if (!this.hilfe.hidden) this.hilfe.classList.add('weg');
  }

  // --- Start / Ende ---------------------------------------------------------------

  // „Wo beginnen?“ im Panel: Raum über Nummer oder Name (alle Geschosse des Gebäudes) oder an der Bildmitte
  zeigeStart() {
    const z = this.z, app = this.app;
    const g = z.geschossNachId(z.aktivGeschoss);
    const eingabe = el('input', {
      type: 'search', class: 'bg-suche', placeholder: 'Raumnummer oder Name …', 'aria-label': 'Raum suchen',
      autocomplete: 'off', enterkeyhint: 'go',
    });
    const liste = el('ul', { class: 'liste' });
    let erste = null;
    const zeige = () => {
      const q = eingabe.value.trim().toLowerCase().replace(/\s+/g, ' ');
      erste = null;
      if (!q) { setze(liste); return; }
      const kurz = q.replace(/ /g, '');
      const rang = (r) => {
        const n = r.nummer.toLowerCase();
        if (n === q || n.replace(/\s+/g, '') === kurz) return 0;
        if (n.startsWith(q)) return 1;
        if (n.includes(q)) return 2;
        return 3;
      };
      const treffer = z.raeume
        .filter((r) => r.nummer.toLowerCase().includes(q) || (r.name || '').toLowerCase().includes(q))
        .map((r) => ({ r, k: rang(r) }))
        .sort((a, b) => a.k - b.k || (a.r.geschoss_id === z.aktivGeschoss ? -1 : 0) - (b.r.geschoss_id === z.aktivGeschoss ? -1 : 0)
          || a.r.nummer.localeCompare(b.r.nummer, 'de', { numeric: true }))
        .slice(0, 30)
        .map((e) => e.r);
      erste = treffer[0] || null;
      setze(liste, treffer.length ? treffer.map((r) => el('li', { onclick: () => app.starteBegehung({ raum: r }) },
        el('span', { class: 'typ-punkt', style: { '--farbe': '#8796a8' } }, 'R'),
        el('div', { class: 'haupt' }, el('div', { text: r.nummer }),
          el('div', { class: 'neben', text: [r.name, z.geschossNachId(r.geschoss_id)?.kurz].filter(Boolean).join(' · ') }))))
        : el('li', { class: 'leer-zeile' }, el('span', { class: 'hinweistext', text: 'Kein Raum gefunden.' })));
    };
    eingabe.addEventListener('input', zeige);
    eingabe.addEventListener('keydown', (e) => { if (e.key === 'Enter' && erste) app.starteBegehung({ raum: erste }); });
    app.panel.zeige(
      el('h2', { text: 'Begehung – wo beginnen?' }),
      el('p', { class: 'hinweistext', text: 'Raum suchen oder dort beginnen, wohin das Bild gerade zeigt. Raumkarte und Bauteilkarte haben ebenfalls „begehen“.' }),
      el('div', { class: 'knoepfe' }, el('button', {
        class: 'knopf primaer', type: 'button', disabled: !g, onclick: () => app.starteBegehung({}),
      }, g ? `Hier beginnen (${g.kurz}, Bildmitte)` : 'Hier beginnen')),
      eingabe, liste,
      el('h3', { text: 'Bedienung' }),
      el('ul', { class: 'bg-bedienung' },
        el('li', { text: 'PC: W A S D oder Pfeiltasten gehen, Bild ziehen = umsehen, Umschalt = schneller.' }),
        el('li', { text: 'Handy: Joystick unten links, Bild ziehen = umsehen.' }),
        el('li', { text: 'Boden antippen = hingehen · Minikarte antippen = dorthin springen.' }),
        el('li', { text: 'Ich/Figur (Taste V), ▲▼ Geschoss, „Durch Wände“, Beenden (Esc).' })),
    );
    if (!istHandy()) setTimeout(() => eingabe.focus(), 50);
  }

  _raster(id = this.geschoss) {
    const w = this.viewer.wandSegmente(id);
    if (!w) return null;
    let e = this.raster.get(id);
    if (!e || e.stand !== w.stand) {
      e = { stand: w.stand, raster: new Raster(w.seg), bild: undefined };
      this.raster.set(id, e);
    }
    return e.raster;
  }

  // Start an (x, y) im Geschoss; richtung null = freieste Richtung
  start({ geschossId, x, y, richtung = null, neigung = 0 }) {
    this.geschoss = geschossId;
    this.pos = { x, y };
    const r = this._raster();
    if (r) { const p = r.freierPunkt(x, y); if (p) this.pos = p; }
    this.richtung = richtung ?? (r ? r.blickrichtung(this.pos.x, this.pos.y) : Math.PI / 2);
    this.neigung = neigung;
    this.tasten.clear();
    this.ziel = null; this.joy = null; this.zeiger = null;
    this.sicht = leereSicht();
    this.raum = null;
    this._ortText = '';
    if (!this.aktiv) {
      this.aktiv = true;
      this.z.begehung = this;
      this.viewer.setzeBegehung(true);
      this.hud.hidden = false;
      document.body.classList.add('begehung');
      this.setzeAnsicht(this.ansicht);
      this.setzeDurchWaende(false);
      this.stick.hidden = !(istHandy() || window.matchMedia('(pointer: coarse)').matches);
      setze(this.hilfe, this.stick.hidden
        ? 'W A S D oder Pfeiltasten: gehen · Bild ziehen: umsehen · Umschalt: schneller · Boden antippen: hingehen · V: Ich/Figur · Bild ↑/↓: Geschoss · Esc: beenden'
        : 'Joystick: gehen · Bild ziehen: umsehen · Boden antippen: hingehen');
      this.hilfe.hidden = false;
      this.hilfe.classList.remove('weg');
      clearTimeout(this._hilfeTimer);
      this._hilfeTimer = setTimeout(() => this._hilfeWeg(), 9000);
      this._t = performance.now();
      this._sichtT = -Infinity;
      cancelAnimationFrame(this._raf);
      this._raf = requestAnimationFrame((t) => this._schleife(t));
    }
    if (!r) toast('Für dieses Geschoss gibt es keinen Grundriss – Begehung ohne Wände.');
    this._neu = true;
    this._sichtNoetig = true;
    this._zeigeOrt();
  }

  // Start 1,5 m vor einem Bauteil (in der freiesten Richtung), Blick auf das Bauteil
  startVorBauteil(b) {
    const r = this._raster(b.geschoss_id);
    let best = null;
    for (let k = 0; k < 16; k++) {
      const w = (((4 + k) % 16) * Math.PI) / 8;
      const c = Math.cos(w), s = Math.sin(w);
      const frei = r ? r.treffer(b.x, b.y, b.x + c * 2.5, b.y + s * 2.5) * 2.5 : 2.5;
      const abstand = Math.min(1.5, frei - RADIUS - 0.05);
      if (!best || abstand > best.abstand + 1e-6) best = { abstand, c, s };
    }
    let p = best.abstand >= 0.4 ? { x: b.x + best.c * best.abstand, y: b.y + best.s * best.abstand } : { x: b.x, y: b.y };
    p = r?.freierPunkt(p.x, p.y) || p;
    const d = Math.hypot(b.x - p.x, b.y - p.y);
    const richtung = d > 0.05 ? Math.atan2(b.y - p.y, b.x - p.x) : null;
    const neigung = d > 0.05 ? Math.max(-0.7, Math.min(0.7, Math.atan2((b.z ?? 1) - AUGE_M, d))) : 0;
    this.start({ geschossId: b.geschoss_id, x: p.x, y: p.y, richtung, neigung });
  }

  ende() {
    if (!this.aktiv) return null;
    this.aktiv = false;
    this.z.begehung = null;
    cancelAnimationFrame(this._raf);
    clearTimeout(this._hilfeTimer);
    this.hud.hidden = true;
    document.body.classList.remove('begehung');
    this.tasten.clear();
    this.joy = null;
    this.karten.replaceChildren();
    this.kartenEl.clear();
    const zurueck = { x: this.pos.x, y: this.pos.y, h: this.viewer.bodenHoehe(this.geschoss, this.pos.x, this.pos.y), richtung: this.richtung };
    this.viewer.setzeBegehung(false, zurueck);
    return zurueck;
  }

  // Ebenen/Bauteile geändert → Sichtbares neu bestimmen
  auffrischen() {
    if (!this.aktiv) return;
    this._sichtNoetig = true;
    this._sichtT = -Infinity;
  }

  wechsleGeschoss(schritt) {
    const liste = this.viewer.geschosse;
    const i = liste.findIndex((g) => g.id === this.geschoss);
    const n = liste[i + schritt];
    if (!n) { toast(schritt > 0 ? 'Schon im obersten Geschoss.' : 'Schon im untersten Geschoss.'); return; }
    this.app.waehleGeschoss(n.id);           // ruft geschossGewechselt
  }

  // Geschoss gewechselt (Knöpfe ▲▼ oder Geschossleiste): gleiche Stelle, steht dort eine Wand → nächste freie
  geschossGewechselt(id) {
    if (!this.aktiv || id === this.geschoss) return;
    this.geschoss = id;
    const r = this._raster();
    if (r && !this.durchWaende) {
      const p = r.freierPunkt(this.pos.x, this.pos.y);
      if (p) this.pos = p;
      else toast('Hier ist im Plan keine freie Stelle – „Durch Wände“ hilft weiter.');
    }
    this.ziel = null;
    this.sicht = leereSicht();
    this._neu = true;
    this.auffrischen();
    this._zeigeOrt();
  }

  // Boden angetippt: dorthin gehen (bis zur nächsten Wand)
  tippe(cx, cy) {
    if (!this.aktiv) return;
    const p = this.viewer.bodenPunkt(cx, cy, this.geschoss);
    if (!p || Math.hypot(p.x - this.pos.x, p.y - this.pos.y) > TIPP_MAX_M) return;
    this.ziel = p;
    this._stau = 0;
    this._hilfeWeg();
  }

  // Minikarte: an die Stelle springen (nächste freie)
  springe(x, y) {
    const r = this._raster();
    const p = r && !this.durchWaende ? r.freierPunkt(x, y) : { x, y };
    if (!p) { toast('Dort ist im Plan keine freie Stelle.'); return; }
    this.pos = p;
    this.ziel = null;
    this._neu = true;
  }

  // --- Schleife ---------------------------------------------------------------------

  _schleife(t) {
    if (!this.aktiv) return;
    const dt = Math.min(0.1, Math.max(0, (t - this._t) / 1000));
    this._t = t;
    if (this._schritt(dt) || this._neu) {
      this._neu = false;
      this._kamera();
      this._zeichneKarte();
      this._sichtNoetig = true;
    }
    if (this._sichtNoetig && t - this._sichtT >= SICHT_MS) {
      this._sichtNoetig = false;
      this._sichtT = t;
      this._sicht();
    } else if (t - (this._hudT || 0) >= 500) {
      this._hudT = t;
      if (this._messeHud() && this.sicht.zaehler.length) this.viewer.anfordern();
    }
    this._raf = requestAnimationFrame((t2) => this._schleife(t2));
  }

  _schritt(dt) {
    const t = this.tasten;
    let vor = 0, seit = 0, drehen = 0;
    if (t.has('w') || t.has('ArrowUp')) vor += 1;
    if (t.has('s') || t.has('ArrowDown')) vor -= 1;
    if (t.has('d')) seit += 1;
    if (t.has('a')) seit -= 1;
    if (t.has('ArrowLeft') || t.has('q')) drehen += 1;
    if (t.has('ArrowRight') || t.has('e')) drehen -= 1;
    let tempo = t.has('Shift') ? SCHNELL : GEHEN;
    if (this.joy) {
      vor += this.joy.vor; seit += this.joy.seit;
      const m = Math.min(1, Math.hypot(this.joy.vor, this.joy.seit));
      tempo = m <= 0.7 ? GEHEN : GEHEN + ((SCHNELL - GEHEN) * (m - 0.7)) / 0.3;
    }
    let bewegt = false;
    if (drehen) { this.richtung = winkel(this.richtung + drehen * DREHEN * dt); bewegt = true; }
    let dx = 0, dy = 0;
    const l = Math.hypot(vor, seit);
    if (l > 0.05) {
      const n = Math.max(1, l);                 // schräg nicht schneller
      const c = Math.cos(this.richtung), s = Math.sin(this.richtung);
      dx = ((c * vor + s * seit) / n) * tempo * dt;
      dy = ((s * vor - c * seit) / n) * tempo * dt;
    } else if (this.ziel) {
      const zx = this.ziel.x - this.pos.x, zy = this.ziel.y - this.pos.y, d = Math.hypot(zx, zy);
      if (d < 0.15) this.ziel = null;
      else {
        const sch = Math.min(d, GEHEN * (d > 6 ? 1.8 : 1) * dt);
        dx = (zx / d) * sch; dy = (zy / d) * sch;
        const diff = winkel(Math.atan2(zy, zx) - this.richtung);   // Blick dreht sanft in die Gehrichtung
        this.richtung = winkel(this.richtung + Math.sign(diff) * Math.min(Math.abs(diff), 2.5 * dt));
        bewegt = true;
      }
    }
    if (dx || dy) {
      const r = this.durchWaende ? null : this._raster();
      const vorher = this.pos;
      this.pos = r ? r.bewege(vorher, dx, dy) : { x: vorher.x + dx, y: vorher.y + dy };
      const weg = Math.hypot(this.pos.x - vorher.x, this.pos.y - vorher.y);
      if (this.ziel) {                           // an der Wand hängen geblieben → nicht weiter drücken
        if (weg < 0.25 * Math.hypot(dx, dy)) { this._stau = (this._stau || 0) + dt; if (this._stau > 0.4) this.ziel = null; } else this._stau = 0;
      }
      if (weg > 1e-6) bewegt = true;
    }
    return bewegt;
  }

  _kamera() {
    const v = this.viewer;
    const boden = v.bodenHoehe(this.geschoss, this.pos.x, this.pos.y);
    const cn = Math.cos(this.neigung);
    const f = { x: Math.cos(this.richtung) * cn, y: Math.sin(this.richtung) * cn, h: Math.sin(this.neigung) };
    if (this.ansicht === 'ich') {
      const auge = { x: this.pos.x, y: this.pos.y, h: boden + AUGE_M };
      v.zeigeFigur(null);
      v.blicke(auge, { x: auge.x + f.x, y: auge.y + f.y, h: auge.h + f.h });
      return;
    }
    // Figur: Kamera hinter und über dem Kopf; steht eine Wand dazwischen, rückt sie näher
    const kopf = { x: this.pos.x, y: this.pos.y, h: boden + KOPF_M };
    const bx = -Math.cos(this.richtung), by = -Math.sin(this.richtung);
    let ab = FIGUR_HINTER * Math.max(0.35, cn);
    const r = this._raster();
    if (r) {
      const t = r.treffer(kopf.x, kopf.y, kopf.x + bx * ab, kopf.y + by * ab);
      if (t < 1) ab = Math.max(0.3, t * ab - 0.2);
    }
    const kam = { x: kopf.x + bx * ab, y: kopf.y + by * ab, h: kopf.h + FIGUR_UEBER - FIGUR_HINTER * f.h };
    kam.h = Math.max(boden + 0.4, kam.h);
    v.zeigeFigur({ x: this.pos.x, y: this.pos.y, h: boden, richtung: this.richtung, blass: ab < 1.2 });
    v.blicke(kam, { x: kopf.x + f.x * 4, y: kopf.y + f.y * 4, h: kopf.h + f.h * 4 });
  }

  // --- Was ist zu sehen? --------------------------------------------------------------

  _sicht() {
    const z = this.z, v = this.viewer, g = this.geschoss;
    const { x, y } = this.pos;
    const r = this._raster();
    const sieht = r ? (bx, by) => r.sieht(x, y, bx, by) : () => true;
    const nah = [], zaehler = [];
    for (const b of z.bauteile.values()) {
      if (b.geschoss_id !== g) continue;
      const d = Math.hypot(b.x - x, b.y - y);
      if (d > PIN_M || !z.filterOk(b) || !sieht(b.x, b.y)) continue;
      nah.push({ b, d });
      if (d <= ZAEHLER_M && istZaehler(z.typen.get(b.typ_id))) zaehler.push({ b, d });
    }
    // die nächsten zuerst: höchstens MAX_PINS Pins, Kennung an den nächsten, ferne kleiner
    nah.sort((a, c) => a.d - c.d);
    const pins = new Set(), etikett = new Set(), fern = new Set();
    for (const { b, d } of nah.slice(0, MAX_PINS)) {
      pins.add(b.id);
      if (d <= ETIKETT_M && etikett.size < MAX_ETIKETTEN) etikett.add(b.id);
      if (d > FERN_M) fern.add(b.id);
    }
    // Zähler im Blickfeld: die nächsten drei
    const imBild = (b) => {
      const p = v.projiziere(b.x, b.y, v.bodenHoehe(g, b.x, b.y) + (b.z ?? 1));
      return p && p.x >= 0 && p.y >= 0 && p.x <= v.breite && p.y <= v.hoehePx;
    };
    const maxZ = istHandy() ? MAX_ZAEHLER_HANDY : MAX_ZAEHLER;   // am Handy decken drei Karten zu viel ab
    const zl = zaehler.filter(({ b }) => imBild(b)).sort((a, c) => a.d - c.d).slice(0, maxZ).map(({ b }) => b.id);
    const raeume = [];
    for (const rm of z.raeume) {
      if (rm.geschoss_id !== g) continue;
      const d = Math.hypot(rm.x - x, rm.y - y);
      if (d <= RAUM_M && sieht(rm.x, rm.y)) raeume.push({ rm, d });
    }
    raeume.sort((a, c) => a.d - c.d);
    this.raum = raeume.length && raeume[0].d <= RAUM_HIER_M ? raeume[0].rm : null;
    const geraete = [];
    for (const gr of z.geraete.get(g)?.liste || []) {
      const d = Math.hypot(gr.x - x, gr.y - y);
      if (d <= GERAET_M && z.ebeneAn(gr.ebene) && sieht(gr.x, gr.y)) geraete.push({ gr, d });
    }
    geraete.sort((a, c) => a.d - c.d);
    this.sicht = {
      pins, etikett, fern, zaehler: zl,
      raeume: raeume.slice(0, MAX_RAEUME).map((e) => e.rm),
      geraete: geraete.slice(0, MAX_GERAETE).map((e) => e.gr),
    };
    for (const id of zl) this._ladeZaehler(id);
    this._messeHud();        // vor dem Schreiben des Orts: sonst erzwingt das Messen ein Layout
    this._zeigeOrt();
    v.anfordern();
  }

  // Flächen von Kopfleiste und Minikarte (Zählerkarten weichen aus) – nicht je Bild gemessen, sondern mit der
  // Sicht-Abfrage und im Stand alle 0,5 s (die Minikarte rückt, wenn das Panel zugeht oder das Fenster sich ändert)
  _messeHud() {
    const buehne = this.viewer.canvas.getBoundingClientRect();
    const f = [this.karte, this.ort, this.hud.querySelector('.bg-knoepfe')].filter(Boolean).map((e) => {
      const r = e.getBoundingClientRect();
      return { x: Math.round(r.left - buehne.left - 6), y: Math.round(r.top - buehne.top - 6), w: Math.round(r.width + 12), h: Math.round(r.height + 12) };
    }).filter((r) => r.w > 12);
    const schluessel = f.map((r) => `${r.x},${r.y},${r.w},${r.h}`).join(';');
    this._hudFlaechen = f;
    if (schluessel === this._hudSchluessel) return false;
    this._hudSchluessel = schluessel;
    return true;
  }

  _zeigeOrt() {
    const g = this.z.geschossNachId(this.geschoss);
    const r = this.raum;
    const text = `${r?.nummer}|${r?.name}|${g?.kurz}`;
    if (text !== this._ortText) {
      this._ortText = text;
      setze(this.ort,
        r ? el('strong', { text: r.nummer }) : null,
        r?.name ? el('span', { class: 'bg-raumname', text: r.name }) : null,
        el('span', { class: 'bg-geschossname', text: r ? (g?.kurz || '') : `${g?.kurz || ''} · kein Raum in der Nähe` }));
    }
    const liste = this.viewer.geschosse;
    const i = liste.findIndex((x) => x.id === this.geschoss);
    this.knopfRunter.disabled = i <= 0;
    this.knopfHoch.disabled = i < 0 || i >= liste.length - 1;
  }

  // --- Minikarte -------------------------------------------------------------------

  _bild() {
    const e = this.raster.get(this.geschoss);
    if (!e) return null;
    if (e.bild !== undefined) return e.bild;
    const r = e.raster, seg = r.seg;
    if (!seg.length) { e.bild = null; return null; }
    const s = Math.min(KARTE_PX_M, 4096 / (r.nx * ZELLE), 4096 / (r.ny * ZELLE));
    const c = document.createElement('canvas');
    c.width = Math.ceil(r.nx * ZELLE * s);
    c.height = Math.ceil(r.ny * ZELLE * s);
    const g = c.getContext('2d');
    const oben = r.y0 + r.ny * ZELLE;
    g.strokeStyle = '#3a3f47';
    g.lineWidth = 1.2;
    g.lineCap = 'round';
    g.beginPath();
    for (let i = 0; i < seg.length; i += 4) {
      g.moveTo((seg[i] - r.x0) * s, (oben - seg[i + 1]) * s);
      g.lineTo((seg[i + 2] - r.x0) * s, (oben - seg[i + 3]) * s);
    }
    g.stroke();
    e.bild = { c, s, x0: r.x0, oben };
    return e.bild;
  }

  _zeichneKarte() {
    const k = this.karte;
    const w = k.clientWidth, h = k.clientHeight;
    if (!w || !h) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    if (k.width !== Math.round(w * dpr) || k.height !== Math.round(h * dpr)) { k.width = Math.round(w * dpr); k.height = Math.round(h * dpr); }
    const g = k.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    g.fillStyle = 'rgba(255, 255, 255, .92)';
    g.fillRect(0, 0, w, h);
    const m = w / KARTE_M;
    const b = this._bild();
    if (b) {
      g.save();
      g.translate(w / 2, h / 2);
      g.scale(m / b.s, m / b.s);
      g.translate(-(this.pos.x - b.x0) * b.s, -(b.oben - this.pos.y) * b.s);
      g.drawImage(b.c, 0, 0);
      g.restore();
    } else {
      g.fillStyle = '#5f6b7a';
      g.font = '12px system-ui';
      g.textAlign = 'center';
      g.fillText('kein Grundriss', w / 2, h / 2 - 16);
    }
    // Standort und Blickfeld (Norden oben: Winkel im Bild = −Richtung)
    const halb = (35 * Math.PI) / 180;
    g.fillStyle = 'rgba(27, 94, 123, .22)';
    g.beginPath();
    g.moveTo(w / 2, h / 2);
    g.arc(w / 2, h / 2, Math.min(w, h) * 0.3, -this.richtung - halb, -this.richtung + halb);
    g.closePath();
    g.fill();
    g.beginPath();
    g.arc(w / 2, h / 2, 5, 0, 2 * Math.PI);
    g.fillStyle = FARBE.aktuell;
    g.fill();
    g.lineWidth = 2;
    g.strokeStyle = '#fff';
    g.stroke();
    g.fillStyle = '#5f6b7a';
    g.font = '600 10px system-ui';
    g.textAlign = 'center';
    g.fillText('N', w / 2, 11);
  }

  // --- Zähler in Sichtweite ------------------------------------------------------------

  _ladeZaehler(id) {
    if (this.zaehlerDaten.has(id)) return;
    if (!this.z.info?.em_konfiguriert) { this.zaehlerDaten.set(id, { zustand: 'ohne' }); return; }
    this.zaehlerDaten.set(id, { zustand: 'wartet' });
    this.warteschlange.push(id);
    this._weiter();
  }

  _weiter() {
    while (this.laufend < 2 && this.warteschlange.length) {
      const id = this.warteschlange.shift();
      this.laufend++;
      api.get(`/api/em/kurz/${id}`)
        .then((d) => this.zaehlerDaten.set(id, d.em ? { zustand: 'da', daten: d } : { zustand: 'ohne', text: d.grund }))
        .catch((e) => this.zaehlerDaten.set(id, { zustand: e.status === 404 ? 'ohne' : 'fehler', text: e.message }))
        .finally(() => { this.laufend--; this._weiter(); this.viewer.anfordern(); });
    }
  }

  // vom Overlay vor dem Schreiben der Pins: Karten der Zähler in Sicht bauen und messen (Messen nach dem Schreiben
  // erzwänge ein Layout über alle Pins – im Test bis 300 ms)
  bereiteKartenVor() {
    const ids = new Set(this.sicht.zaehler);
    for (const [id, k] of this.kartenEl) if (!ids.has(id)) { k.remove(); this.kartenEl.delete(id); }
    for (const id of ids) {
      const d = this.zaehlerDaten.get(id);
      let k = this.kartenEl.get(id);
      if (k && k.dataset.zustand === (d?.zustand || '')) continue;
      const neu = this._baueKarte(id, d);
      if (k) k.replaceWith(neu); else this.karten.append(neu);
      this.kartenEl.set(id, neu);
      neu._groesse = [neu.offsetWidth || 200, neu.offsetHeight || 90];
    }
  }

  // vom Overlay nach jedem Bild: Karten an die Zähler-Pins (Bildschirmpunkte `positionen`), nur noch schreiben
  zeichneOverlay(positionen) {
    const v = this.viewer;
    const da = [];
    for (const [id, k] of this.kartenEl) {
      const p = positionen.get(id);
      if (!p) { if (!k.hidden) k.hidden = true; continue; }
      if (k.hidden) k.hidden = false;
      da.push({ id, k, p });
    }
    if (!da.length) return;
    // Platz suchen: rechts/links über, dann unter dem Pin; sonst an Kopfleiste, Minikarte und anderen Karten
    // vorbei nach unten bzw. oben schieben; passt nichts ganz ins Bild, bleibt sie über dem Pin (darf überdecken)
    da.sort((a, c) => a.p.y - c.p.y);
    const belegt = [...(this._hudFlaechen || [])];
    const W = v.breite, H = v.hoehePx;
    const stoesst = (x, y, w, h) => belegt.find((r) => x < r.x + r.w && x + w > r.x && y < r.y + r.h && y + h > r.y);
    const passt = (x, y, w, h) => x >= 4 && y >= 4 && x + w <= W - 4 && y + h <= H - 4 && !stoesst(x, y, w, h);
    for (const e of da) {
      const [w, h] = e.k._groesse || [200, 90];
      const rechts = e.p.x + 20, links = e.p.x - w - 20, oben = e.p.y - h - 12, unten = e.p.y + 12;
      let wahl = [[rechts, oben], [links, oben], [rechts, unten], [links, unten]].find(([x, y]) => passt(x, y, w, h));
      for (const x of wahl ? [] : [rechts, links]) {
        for (const runter of [true, false]) {
          let y = oben;
          for (let runde = 0; runde < 8; runde++) {
            const r = stoesst(x, y, w, h);
            if (!r) break;
            y = runter ? r.y + r.h + 6 : r.y - h - 6;
          }
          if (passt(x, y, w, h)) { wahl = [x, y]; break; }
        }
        if (wahl) break;
      }
      const [x, y] = wahl || [Math.max(8, Math.min(rechts, W - w - 8)), Math.max(8, Math.min(oben, H - h - 8))];
      belegt.push({ x, y, w, h });
      e.k.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
    }
  }

  _baueKarte(id, d) {
    const b = this.z.bauteile.get(id);
    const zustand = d?.zustand || '';
    const kopf = el('div', { class: 'bz-kopf' }, el('strong', { text: b?.kennung || '' }), el('span', { text: b?.name || '' }));
    let inhalt;
    if (zustand === 'da') {
      const w = d.daten, e = w.em?.einheit || '';
      const aenderung = w.aenderung === null || w.aenderung === undefined ? null
        : el('span', { class: `bz-aenderung${w.aenderung > 0 ? ' mehr' : ''}`, text: `${w.aenderung > 0 ? '+' : ''}${Math.round(w.aenderung)} % zum Vorjahr` });
      const zeile = el('div', { class: 'bz-wert' }, el('span', { text: `12 Mon. ${menge(w.j12, e)}` }), aenderung);
      const k = kurve(w.monate, e);
      inhalt = [el('div', { class: 'bz-em', text: `EM ${kurzEm(w.em?.name)}` }), zeile, k.leinwand, k.zeile];
    } else {
      inhalt = el('div', {
        class: 'bz-leer',
        text: zustand === 'wartet' ? 'EM-Werte werden geladen …' : zustand === 'fehler' ? 'Energiemanager nicht erreichbar' : 'keine EM-Werte',
      });
    }
    return el('button', {
      class: 'bg-zaehler', type: 'button', dataset: { id: String(id), zustand },
      title: `${b?.kennung || ''} – Karte mit EM-Werten und Lastgang öffnen`,
    }, kopf, inhalt);
  }
}

// Verbrauch der letzten 13 Monate (kräftig) und derselben Monate ein Jahr davor (grau gestrichelt), eine Achse –
// Wertebereich der Daten mit etwas Rand (bei 0 beginnt sie nur, wenn die Werte nahe daran liegen, sonst wäre sie flach).
// Der laufende Monat ist noch nicht vollständig: gepunktet mit offenem Punkt. Darunter Legende bzw. beim Überfahren
// der Wert des Monats (statt Tooltip, die Karte ist klein).
function kurve(monate, einheit) {
  const B = 188, H = 44;
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const leinwand = el('canvas', { class: 'bz-kurve', width: String(Math.round(B * dpr)), height: String(Math.round(H * dpr)), 'aria-hidden': 'true' });
  const legende = () => [el('i', { class: 'l-akt' }), '13 Monate', el('i', { class: 'l-vj' }), 'Vorjahr'];
  const zeile = el('div', { class: 'bz-legende' }, legende());
  const g = leinwand.getContext('2d');
  g.scale(dpr, dpr);
  const n = monate.length;
  const werte = monate.flatMap((m) => [m.wert, m.vorjahr]).filter((w) => w !== null && w !== undefined && Number.isFinite(w));
  if (!werte.length || n < 2) { setze(zeile, 'keine Monatswerte'); return { leinwand, zeile }; }
  let min = Math.min(...werte), max = Math.max(...werte);
  if (min >= 0 && min < 0.25 * max) min = 0;
  const rand0 = (max - min) * 0.08 || Math.abs(max) * 0.1 || 1;
  if (min !== 0) min -= rand0;
  max += rand0;
  const rand = { l: 5, r: 6, o: 6, u: 5 };
  const x = (i) => rand.l + (i * (B - rand.l - rand.r)) / (n - 1);
  const y = (w) => H - rand.u - ((w - min) / (max - min || 1)) * (H - rand.o - rand.u);
  if (min <= 0 && max >= 0) {                       // Nulllinie nur, wenn 0 im Bereich liegt
    g.strokeStyle = FARBE.null;
    g.lineWidth = 1;
    g.beginPath(); g.moveTo(rand.l, Math.round(y(0)) + 0.5); g.lineTo(B - rand.r, Math.round(y(0)) + 0.5); g.stroke();
  }
  const linie = (feld, farbe, strich, bis, alpha = 1) => {
    g.save();
    g.strokeStyle = farbe; g.globalAlpha = alpha; g.lineWidth = 2; g.lineJoin = 'round'; g.lineCap = 'round';
    g.setLineDash(strich);
    g.beginPath();
    let an = false;
    for (let i = 0; i <= bis; i++) {
      const w = monate[i][feld];
      if (w === null || w === undefined) { an = false; continue; }
      if (an) g.lineTo(x(i), y(w)); else g.moveTo(x(i), y(w));
      an = true;
    }
    g.stroke();
    g.restore();
  };
  linie('vorjahr', FARBE.vorjahr, [3, 3], n - 1);
  linie('wert', FARBE.aktuell, [], n - 2);
  const letzter = monate[n - 1].wert, davor = monate[n - 2].wert;
  if (letzter !== null && letzter !== undefined) {
    if (davor !== null && davor !== undefined) {
      g.save();
      g.strokeStyle = FARBE.aktuell; g.globalAlpha = 0.55; g.lineWidth = 2; g.setLineDash([2, 3]);
      g.beginPath(); g.moveTo(x(n - 2), y(davor)); g.lineTo(x(n - 1), y(letzter)); g.stroke();
      g.restore();
    }
    g.beginPath(); g.arc(x(n - 1), y(letzter), 4, 0, 2 * Math.PI);
    g.fillStyle = '#fff'; g.fill();
    g.strokeStyle = FARBE.aktuell; g.lineWidth = 2; g.stroke();
  }
  leinwand.addEventListener('pointermove', (e) => {
    const r = leinwand.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * B;
    const i = Math.max(0, Math.min(n - 1, Math.round(((px - rand.l) / (B - rand.l - rand.r)) * (n - 1))));
    const m = monate[i];
    zeile.classList.add('wert');
    setze(zeile, el('strong', { text: `${monatText(m.monat)}${m.laufend ? ' (läuft)' : ''}` }),
      ` ${menge(m.wert, einheit)} · Vorjahr ${menge(m.vorjahr, einheit)}`);
  });
  leinwand.addEventListener('pointerleave', () => { zeile.classList.remove('wert'); setze(zeile, legende()); });
  return { leinwand, zeile };
}
