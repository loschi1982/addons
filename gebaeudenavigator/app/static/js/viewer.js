// viewer.js – 2,5D-Szene mit three.js.
//
// Koordinaten: Gebäude (x, y) in m  ->  three (x, Höhe, -y).
// Je Geschoss eine Gruppe auf seiner (Anzeige-)Höhe mit
//   - Linien (Rolle "linie"), Details (Rolle "detail", nur aktives Geschoss)
//   - Wänden: senkrechte Flächen aus den Wand-Segmenten + dunkle Kappen aus
//     den Wand-Schraffuren (von oben = klassischer Grundriss)
//   - heller Bodenplatte (nur aktives Geschoss)
//   - Leitungen aus TGA-Plänen (farbig je Medium, zuschaltbar; in 3D wahlweise in allen
//     sichtbaren Geschossen, sonst nur im gewählten); solange sie sichtbar sind, tritt der
//     Grundriss zurück. In 3D in echter Höhe über dem Fußboden (aus dem Plan), in 2D flach
//   - eine Netz-Ebene über allem: „Bereich dahinter“ bzw. die Zählerbereiche (je Zähler eine Farbe)
// Außenhaut (setzeHuelle, nur 3D): Fassade bis zur Dachkante, Dachfläche, Fassadenelemente (antippbar) –
// über dem höchsten sichtbaren Geschoss abgeschnitten. Geschosse mit `auf_dach` folgen der Dachfläche
// (Plan-Ebenen, Geräte, Pins: bodenHoehe).
// Ebenen (Fenster „Ebenen“): Gebäude (Wände, Grundriss, Details) und Leitungen je Gewerk/Medium
// lassen sich einzeln ausblenden (setzeGebaeudeEbenen, setzeLeitungsFilter).
// Begehung (setzeBegehung, begehung.js): Ich-Ansicht bzw. Figur, nur das aktive Geschoss, Kamera von außen gesetzt
// (OrbitControls aus); die Wand-Segmente (wandSegmente) dienen dort als Hindernis.
// Gerendert wird nur bei Änderungen (Akku am Handy).

import * as THREE from 'three';
import { OrbitControls } from '../vendor/three/OrbitControls.js';
import { LineSegments2 } from '../vendor/three/lines/LineSegments2.js';
import { LineSegmentsGeometry } from '../vendor/three/lines/LineSegmentsGeometry.js';
import { LineMaterial } from '../vendor/three/lines/LineMaterial.js';

const FARBE = {
  hintergrund: 0xeef0f3, linie: 0x2f3742, detail: 0x9aa3ae, flaeche: 0xcdd6e0,
  wand: 0xdcd6cc, kappe: 0x3a3f47, boden: 0xffffff,
  linieBlass: 0xbcc3cb, detailBlass: 0xdde1e6, tgaLinie: 0x56606b, tgaDetail: 0xa7b0ba,
  dach: 0x8fa3b5, fassade: 0xb9d3e6, traufe: 0x3d4b59, element: 0x6f8aa1, elementWahl: 0xd6008f,
};
const HOEHE_LEITUNG = 0.04;     // über Grundrisslinien (0,02), damit sie obenauf liegen (2D, ohne Höhe)
const FLACH = 1e-4;             // 2D: Leitungshöhen so weit gestaucht, dass alles auf HOEHE_LEITUNG liegt
const RAND_LEITUNG = 10;      // m um den Grundriss – weiter draußen steht nur die Planlegende
const BREITE_LEITUNG = 2.5;    // px – WebGL-Linien sind sonst immer 1 px breit und gehen im Grundriss unter
const PX_JE_M = 10;           // Orthokamera: Pixel je Meter bei Zoom 1
const DECKKRAFT_ANDERE = 0.22;  // nicht gewählte Geschosse in 3D
// Netzbereich (Bereich hinter einem Bauteil): eigene Ebene über allen anderen, durch Wände sichtbar
export const NETZ_STIL = {
  verbunden: { farbe: '#ff6f00', breite: 5, text: 'im Plan verbunden' },
  unsicher: { farbe: '#ff6f00', breite: 4, strich: true, text: 'über versetzten Schachtübergang (unsicher)' },
  aks: { farbe: '#c51162', breite: 3, strich: true, text: 'nicht verbunden, nur per AKS zugeordnet' },
};
const HOEHE_NETZ = 0.05;       // 2D: über den Leitungen
const DECKKRAFT_LEITUNG_NETZ = 0.25;   // übrige Leitungen, solange ein Netzbereich gezeigt wird
// Begehung: Blickwinkel und Sichtweite wie ein Mensch im Raum; Pixel je Meter fest (Schwellen im Overlay)
const BEGEHUNG = { fov: 70, near: 0.05, far: 800, pxm: 60 };
const FIGUR = { hoehe: 1.75, kopf: 0.13, rumpf: 0.19, farbe: 0x1b5e7b, kopfFarbe: 0x9fc3d4, keil: 0xff6d00 };

export class Viewer {
  constructor(canvas, beiRender) {
    this.canvas = canvas;
    this.beiRender = beiRender;
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(FARBE.hintergrund);
    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8f99, 2.0));
    const sonne = new THREE.DirectionalLight(0xffffff, 1.6);
    sonne.position.set(-60, 120, 80);
    this.scene.add(sonne);

    this.perspektive = new THREE.PerspectiveCamera(45, 1, 0.1, 20000);
    this.ortho = new THREE.OrthographicCamera(-1, 1, 1, -1, -10000, 10000);
    this.ortho.up.set(0, 0, -1);           // Norden (+y im Plan) zeigt nach oben
    this.strahl = new THREE.Raycaster();

    this.geschosse = [];                   // sortiert (unten -> oben)
    this.ebenen = new Map();               // geschoss_id -> { gruppe, teile, materialien }
    this.modus = '3d';
    // Welche Geschosse zeigt 3D? 'einzeln' | 'darunter' (gewähltes + alle darunter)
    // | 'alle' | 'eigene' (alle außer `ausgeblendet`). Das gewählte ist immer sichtbar.
    this.stapel = 'darunter';
    this.ausgeblendet = new Set();
    this.spreizung = 0;                    // zusätzlicher Abstand je Geschoss in 3D (m)
    // TGA-Leitungen: Schalter, ausgeblendete Medien und Gewerke, 3D alle sichtbaren Geschosse
    this.leitungen = { an: true, aus: new Set(), gewerkeAus: new Set(), alle: true };
    this.gebaeude = { waende: true, grundriss: true, details: true, huelle: true };   // Ebene „Gebäude“
    // Netzbereich geladen / eingeschaltet; allein = übrige TGA-Leitungen aus (Anlage), blass = doch blass zeigen
    this.netz = { da: false, an: true, allein: false, blass: false };
    this.aktiv = null;
    this.bbox = null;                      // [minx, miny, maxx, maxy] in Gebäudekoordinaten
    this._angefordert = false;
    this._flug = null;
    this._verdeckt = [0, 0];              // vom Panel verdeckt: [rechts, unten] in px
    this._verdecktAnim = null;
    this.dach = null;                      // Huelle (huelle.js) – Dachfläche für Geschosse `auf_dach`
    this.huelleObj = null;                 // three-Objekte der Außenhaut
    this.begehen = null;                   // Begehung: gemerkte Kamera (fov, near, far) – sonst null
    this.figur = null;                     // three-Gruppe der Figur (1,75 m)
    this.renderer.localClippingEnabled = true;
    this._schnitt = new THREE.Plane(new THREE.Vector3(0, -1, 0), 1e6);   // schneidet die Hülle oben ab

    this.setzeModus('3d', false);
    new ResizeObserver(() => this.groesse()).observe(canvas.parentElement);
    this.groesse();
  }

  // --- Grundlagen -------------------------------------------------------

  groesse() {
    const r = this.canvas.parentElement.getBoundingClientRect();
    const b = Math.max(1, r.width), h = Math.max(1, r.height);
    this.breite = b; this.hoehePx = h;
    this.renderer.setSize(b, h, false);
    this.perspektive.aspect = b / h;
    this.perspektive.updateProjectionMatrix();
    this.ortho.left = -b / 2 / PX_JE_M; this.ortho.right = b / 2 / PX_JE_M;
    this.ortho.top = h / 2 / PX_JE_M; this.ortho.bottom = -h / 2 / PX_JE_M;
    this.ortho.updateProjectionMatrix();
    for (const m of this._breiteMaterialien()) m.resolution.set(b, h);
    this._wendeVerdecktAn();
  }

  * _breiteMaterialien() {
    for (const e of this.ebenen?.values() || []) {
      for (const t of e.tga.values()) for (const { o } of t.objekte) if (o.material.isLineMaterial) yield o.material;
      for (const o of e.netz?.objekte || []) yield o.material;
    }
    if (this.huelleObj?.wahl) yield this.huelleObj.wahl.material;
  }

  // Panel überdeckt rechts bzw. unten einen Teil der Bühne: die Bildmitte (Ziel
  // von Einpassen/Hinfliegen) rückt per View-Offset in den freien Bereich.
  setzeVerdeckt(rechts, unten) {
    const ziel = [Math.max(0, Math.round(rechts)), Math.max(0, Math.round(unten))];
    if (ziel[0] === this._verdeckt[0] && ziel[1] === this._verdeckt[1]) return;
    const start = [...this._verdeckt], t0 = performance.now();
    cancelAnimationFrame(this._verdecktAnim);
    const schritt = (jetzt) => {
      const f = Math.min(1, (jetzt - t0) / 220);
      const e = 1 - (1 - f) ** 3;
      this._verdeckt = [start[0] + (ziel[0] - start[0]) * e, start[1] + (ziel[1] - start[1]) * e];
      this._wendeVerdecktAn();
      if (f < 1) this._verdecktAnim = requestAnimationFrame(schritt);
    };
    this._verdecktAnim = requestAnimationFrame(schritt);
  }

  _wendeVerdecktAn() {
    const [r, u] = this._verdeckt;
    for (const k of [this.perspektive, this.ortho]) {
      if (r || u) k.setViewOffset(this.breite, this.hoehePx, r / 2, u / 2, this.breite, this.hoehePx);
      else k.clearViewOffset();
    }
    this.anfordern();
  }

  anfordern() {
    if (this._angefordert) return;
    this._angefordert = true;
    requestAnimationFrame(() => {
      this._angefordert = false;
      this.renderer.render(this.scene, this.kamera);
      if (this.beiRender) this.beiRender();
    });
  }

  setzeModus(modus, einpassen = true) {
    this.modus = modus;
    this.kamera = modus === '2d' ? this.ortho : this.perspektive;
    if (this.steuerung) this.steuerung.dispose();
    const s = new OrbitControls(this.kamera, this.canvas);
    s.zoomToCursor = true;
    s.screenSpacePanning = true;
    if (modus === '2d') {
      s.enableRotate = false;
      s.mouseButtons = { LEFT: THREE.MOUSE.PAN, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.PAN };
      s.touches = { ONE: THREE.TOUCH.PAN, TWO: THREE.TOUCH.DOLLY_PAN };
      s.minZoom = 0.02; s.maxZoom = 400;
    } else {
      s.maxPolarAngle = Math.PI * 0.495;
      s.touches = { ONE: THREE.TOUCH.ROTATE, TWO: THREE.TOUCH.DOLLY_PAN };
      s.minDistance = 1.5; s.maxDistance = 5000;
    }
    s.addEventListener('change', () => this.anfordern());
    this.steuerung = s;
    this.aktualisiereDarstellung();
    if (einpassen) this.einpassen();
  }

  setzeEbenen({ stapel = this.stapel, ausgeblendet = this.ausgeblendet, spreizung = this.spreizung } = {}) {
    const vorher = this.hoehe(this.aktiv);
    this.stapel = stapel;
    this.ausgeblendet = new Set(ausgeblendet);
    this.spreizung = Math.max(0, Number(spreizung) || 0);
    // Beim Auseinanderziehen bleibt das gewählte Geschoss im Bild: Kamera mitführen
    const d = this.hoehe(this.aktiv) - vorher;
    if (d && this.modus === '3d' && this.steuerung && !this.begehen) {
      this.steuerung.target.y += d;
      this.kamera.position.y += d;
      this.steuerung.update();
    }
    this.aktualisiereDarstellung();
  }

  setzeAktiv(geschossId) {
    const vorher = this.aktiv != null && this._index(this.aktiv) >= 0 ? this.blickHoehe(this.aktiv) : null;
    this.aktiv = geschossId;
    this.aktualisiereDarstellung();
    // 3D: Kamera fährt mit auf die Höhe des neuen Geschosses (Blickwinkel bleibt)
    if (vorher !== null && this.modus === '3d' && this.steuerung && !this.begehen) this._hebe(this.blickHoehe(geschossId) - vorher);
  }

  // Höhe, auf die die Kamera blickt: bei Geschossen auf dem Dach (3D) die mittlere Dachhöhe
  blickHoehe(geschossId) {
    const h = this.hoehe(geschossId);
    const g = this.geschosse[this._index(geschossId)];
    if (this.modus !== '3d' || !this.dach || !g?.auf_dach) return h;
    return h + this.dach.zMitte - g.hoehe_m;
  }

  _hebe(d) {
    if (!d) return;
    const s = this.steuerung, k = this.kamera;
    const t0 = performance.now(), ty = s.target.y, py = k.position.y;
    cancelAnimationFrame(this._flug);
    const schritt = (jetzt) => {
      const f = Math.min(1, (jetzt - t0) / 400);
      const e = 1 - (1 - f) ** 3;
      s.target.y = ty + d * e;
      k.position.y = py + d * e;
      s.update();
      this.anfordern();
      if (f < 1) this._flug = requestAnimationFrame(schritt);
    };
    this._flug = requestAnimationFrame(schritt);
  }

  _index(geschossId) {
    return this.geschosse.findIndex((g) => g.id === geschossId);
  }

  istSichtbar(geschossId) {
    if (geschossId === this.aktiv) return true;
    if (this.modus !== '3d' || this.begehen) return false;   // Begehung: nur das Geschoss, in dem man steht
    switch (this.stapel) {
      case 'einzeln': return false;
      case 'darunter': return this._index(geschossId) <= this._index(this.aktiv);
      case 'eigene': return !this.ausgeblendet.has(geschossId);
      default: return true;
    }
  }

  // Anzeigehöhe eines Geschosses (in 3D um die Spreizung auseinandergezogen)
  hoehe(geschossId) {
    const i = this._index(geschossId);
    if (i < 0) return 0;
    return this.geschosse[i].hoehe_m + (this.modus === '3d' ? i * this._spreizung() : 0);
  }

  _spreizung() {
    return this.begehen ? 0 : this.spreizung;
  }

  // --- Geschosse ----------------------------------------------------------

  setzeGeschosse(liste) {
    this.geschosse = [...liste].sort((a, b) => a.sortierung - b.sortierung || a.hoehe_m - b.hoehe_m);
    const ids = new Set(this.geschosse.map((g) => g.id));
    for (const [id, e] of this.ebenen) {
      if (!ids.has(id)) { this._entsorge(e); this.ebenen.delete(id); }
    }
    for (const g of this.geschosse) {
      if (!this.ebenen.has(g.id)) {
        const gruppe = new THREE.Group();
        this.scene.add(gruppe);
        this.ebenen.set(g.id, { gruppe, teile: {}, materialien: [], hash: null, tga: new Map(), aufDach: !!g.auf_dach });
      }
      const e = this.ebenen.get(g.id);
      // „auf der Dachfläche“ umgeschaltet: Plan-Ebenen neu bauen lassen (main.js lädt bei anderem Hash)
      if (e.aufDach !== !!g.auf_dach) {
        e.aufDach = !!g.auf_dach;
        for (const t of e.tga.values()) t.hash = null;
      }
    }
    this.aktualisiereDarstellung();
  }

  hatPlan(geschossId, hash) {
    const e = this.ebenen.get(geschossId);
    return !!(e && e.hash === hash && e.schnitt === this._schnittSchluessel());
  }

  // Grundrisse werden auf die Außenhaut zugeschnitten (wenn es eine gibt): Stand, mit dem ein Plan gebaut wurde.
  // Neue oder gelöschte Außenhaut → hatPlan false → main.js ladePlaene baut die Grundrisse neu.
  _schnittSchluessel() {
    return this.dach ? this.dach.stand : '';
  }

  hatIrgendeinPlan() {
    return [...this.ebenen.values()].some((e) => e.hash);
  }

  entfernePlan(geschossId) {
    const e = this.ebenen.get(geschossId);
    if (!e || !e.hash) return;
    this._entsorge(e, false);
    e.bbox = null;
    this.aktualisiereDarstellung();
  }

  setzePlan(geschossId, daten, hash) {
    const e = this.ebenen.get(geschossId);
    const g = this.geschosse.find((x) => x.id === geschossId);
    if (!e || !g) return;
    this._entsorge(e, false);
    e.hash = hash;
    e.schnitt = this._schnittSchluessel();
    e.bbox = daten.header.bbox;
    // Zuschnitt: Teile ganz außerhalb der Außenhaut (Detailschnitte, Legenden neben dem Grundriss) fallen weg
    const d = e.schnitt ? this.dach : null;
    const innen = d ? (x, y) => d.innen(x, y) : null;
    if (d && e.bbox) {
      const r = d.zuschnittRahmen(), b = e.bbox;
      const s = [Math.max(b[0], r[0]), Math.max(b[1], r[1]), Math.min(b[2], r[2]), Math.min(b[3], r[3])];
      if (s[0] < s[2] && s[1] < s[3]) e.bbox = s;
    }

    const sammle = { wand: [[], []], linie: [[], []], detail: [[], []] };
    for (const gr of daten.header.gruppen) {
      const ziel = sammle[gr.rolle];
      if (!ziel) continue;
      if (gr.sn) ziel[0].push(schneide(daten.seg.subarray(gr.s0 * 4, (gr.s0 + gr.sn) * 4), 4, innen));
      if (gr.tn) ziel[1].push(schneide(daten.tri.subarray(gr.t0 * 6, (gr.t0 + gr.tn) * 6), 6, innen));
    }
    const mat = (m) => { e.materialien.push(m); return m; };
    const t = {};
    t.linien = linienObjekt(verbinde(sammle.linie[0]), 0.02, mat(new THREE.LineBasicMaterial({ color: FARBE.linie })));
    t.details = linienObjekt(verbinde(sammle.detail[0]), 0.015, mat(new THREE.LineBasicMaterial({ color: FARBE.detail })));
    t.flaechen = flaechenObjekt(verbinde([...sammle.linie[1], ...sammle.detail[1]]), 0.01,
      mat(new THREE.MeshBasicMaterial({ color: FARBE.flaeche, side: THREE.DoubleSide })));
    const wandSeg = verbinde(sammle.wand[0]);
    e.wandSeg = wandSeg;                   // Begehung: Hindernisse (nach dem Zuschnitt)
    t.waende = wandObjekt(wandSeg, mat(new THREE.MeshLambertMaterial({ color: FARBE.wand, side: THREE.DoubleSide })));
    t.kappen = flaechenObjekt(verbinde(sammle.wand[1]), 0, mat(new THREE.MeshBasicMaterial({ color: FARBE.kappe, side: THREE.DoubleSide })));
    t.wandlinien = linienObjekt(wandSeg, 0, mat(new THREE.LineBasicMaterial({ color: FARBE.kappe })));
    t.boden = bodenObjekt(e.bbox, mat(new THREE.MeshBasicMaterial({ color: FARBE.boden, side: THREE.DoubleSide, transparent: true, opacity: 0.9, depthWrite: false })));
    for (const o of Object.values(t)) if (o) e.gruppe.add(o);
    e.teile = t;
    this._wandHoehe(e, g);
    this.aktualisiereDarstellung();
  }

  _wandHoehe(e, g) {
    const h = Math.max(1, (g.geschosshoehe_m || 3.5) - 0.3);
    const t = e.teile;
    if (t.waende) t.waende.scale.y = h;
    if (t.kappen) t.kappen.position.y = h;
    if (t.wandlinien) t.wandlinien.position.y = h + 0.005;
  }

  _entsorge(e, ganz = true) {
    for (const o of Object.values(e.teile || {})) {
      if (!o) continue;
      e.gruppe.remove(o);
      o.geometry.dispose();
    }
    for (const m of e.materialien) m.dispose();
    e.teile = {}; e.materialien = []; e.hash = null; e.wandSeg = null;
    if (ganz) {
      for (const planId of [...e.tga.keys()]) this._entsorgeLeitungen(e, planId);
      this._entsorgeNetz(e);
      this.scene.remove(e.gruppe);
    }
  }

  // --- Leitungen (TGA-Pläne) ----------------------------------------------

  hatLeitungen(geschossId, planId, hash) {
    return this.ebenen.get(geschossId)?.tga.get(planId)?.hash === hash;
  }

  // gewerk = Gewerk des Plans (Linien ohne Medium), medienGewerk = {medium: gewerk}
  setzeLeitungen(geschossId, planId, daten, hash, { gewerk = 'sonst', medienGewerk = {} } = {}) {
    const e = this.ebenen.get(geschossId);
    if (!e) return;
    this._entsorgeLeitungen(e, planId);
    const gruppe = new THREE.Group();
    const eintrag = { hash, gruppe, objekte: [], medien: daten.header.medien || {}, gewerk };
    // Geschoss auf der Dachfläche: Linien ohne eigene Höhe liegen auf dem Dach (Höhe je Punkt);
    // Daten merken, damit eine neue Außenhaut sie neu legen kann
    const g = this.geschosse.find((x) => x.id === geschossId);
    let aufDach = null;
    if (g?.auf_dach) {
      eintrag.quelle = { daten, optionen: { gewerk, medienGewerk } };
      const d = this.dach;
      if (d) aufDach = (x, y) => { const h = d.hoeheOderRand(x, y); return h === null ? 0 : h - g.hoehe_m; };
    }
    const gewerkVon = (medium) => (medium && medienGewerk[medium]) || gewerk;
    const nachMedium = new Map(), sonst = { linie: [], detail: [] };
    for (const gr of daten.header.gruppen) {
      if (!gr.sn) continue;
      const z = gr.z0 !== undefined && daten.z.length ? daten.z.subarray(gr.z0 * 2, (gr.z0 + gr.sn) * 2) : null;
      const { seg, hz } = imRahmen(daten.seg.subarray(gr.s0 * 4, (gr.s0 + gr.sn) * 4), z, e.bbox, RAND_LEITUNG);
      if (!seg.length) continue;
      if (gr.rolle === 'leitung') {
        if (!nachMedium.has(gr.medium)) nachMedium.set(gr.medium, { seg: [], z: [] });
        const m = nachMedium.get(gr.medium);
        m.seg.push(seg);
        m.z.push(hz || new Float32Array(seg.length / 2).fill(NaN));
      } else if (sonst[gr.rolle]) sonst[gr.rolle].push(seg);
    }
    // Die Gruppe wird in 2D gestaucht (aktualisiereDarstellung): dort liegt alles auf
    // HOEHE_LEITUNG, in 3D jede Leitung auf ihrer Höhe aus dem Plan (ohne Höhe: HOEHE_LEITUNG).
    const neu = (seg, farbe, y, medium) => {
      const o = linienObjekt(verbinde(seg), y, new THREE.LineBasicMaterial({ color: farbe }), aufDach);
      if (!o) return;
      o.renderOrder = 2;
      gruppe.add(o);
      eintrag.objekte.push({ o, medium, gewerk: gewerkVon(medium) });
    };
    neu(sonst.detail, FARBE.tgaDetail, HOEHE_LEITUNG - 0.01, null);
    neu(sonst.linie, FARBE.tgaLinie, HOEHE_LEITUNG - 0.005, null);
    for (const [medium, { seg, z }] of nachMedium) {
      const o = breiteLinien(verbinde(seg), verbinde(z), HOEHE_LEITUNG, new LineMaterial({
        color: new THREE.Color(eintrag.medien[medium]?.farbe || '#546e7a'), linewidth: BREITE_LEITUNG,
      }), aufDach);
      if (!o) continue;
      o.material.resolution.set(this.breite, this.hoehePx);
      o.renderOrder = 3;
      gruppe.add(o);
      eintrag.objekte.push({ o, medium, gewerk: gewerkVon(medium) });
    }
    e.gruppe.add(gruppe);
    e.tga.set(planId, eintrag);
    this.aktualisiereDarstellung();
  }

  // Leitungen von Plänen entfernen, die es nicht mehr gibt (nicht in `behalten`)
  entferneLeitungen(geschossId, behalten) {
    const e = this.ebenen.get(geschossId);
    if (!e) return;
    let weg = false;
    for (const planId of [...e.tga.keys()]) {
      if (!behalten.has(planId)) { this._entsorgeLeitungen(e, planId); weg = true; }
    }
    if (weg) this.aktualisiereDarstellung();
  }

  _entsorgeLeitungen(e, planId) {
    const t = e.tga.get(planId);
    if (!t) return;
    for (const { o } of t.objekte) { o.geometry.dispose(); o.material.dispose(); }
    e.gruppe.remove(t.gruppe);
    e.tga.delete(planId);
  }

  setzeLeitungsFilter({ an = this.leitungen.an, aus = this.leitungen.aus, gewerkeAus = this.leitungen.gewerkeAus,
    alle = this.leitungen.alle } = {}) {
    this.leitungen = { an: !!an, aus: new Set(aus), gewerkeAus: new Set(gewerkeAus), alle: !!alle };
    this.aktualisiereDarstellung();
  }

  // Ebene „Gebäude“: Wände (3D-Wände, Kappen, Wandlinien), Grundriss (Linien, Flächen, Boden), Details
  setzeGebaeudeEbenen({ waende = this.gebaeude.waende, grundriss = this.gebaeude.grundriss, details = this.gebaeude.details,
    huelle = this.gebaeude.huelle } = {}) {
    this.gebaeude = { waende: !!waende, grundriss: !!grundriss, details: !!details, huelle: !!huelle };
    this.aktualisiereDarstellung();
  }

  // --- Außenhaut ------------------------------------------------------------

  // h: Huelle (huelle.js) oder null. Baut Fassade, Dachfläche, Traufe, Elemente; legt die Plan-Ebenen der
  // Geschosse „auf dem Dach“ neu.
  setzeHuelle(h) {
    this._entsorgeHuelle();
    this.dach = h;
    if (h) {
      const gruppe = new THREE.Group();
      const mats = [];
      const mat = (m) => { m.clippingPlanes = [this._schnitt]; mats.push(m); return m; };
      const v = h.punkte;
      // Dachfläche
      const dp = new Float32Array(h.dreiecke.length * 9);
      h.dreiecke.forEach((t, i) => t.forEach((k, j) => dp.set([v[k][0], v[k][2], -v[k][1]], i * 9 + j * 3)));
      const dg = new THREE.BufferGeometry();
      dg.setAttribute('position', new THREE.BufferAttribute(dp, 3));
      dg.computeVertexNormals();
      const dachMesh = new THREE.Mesh(dg, mat(new THREE.MeshLambertMaterial({
        color: FARBE.dach, side: THREE.DoubleSide, transparent: true, opacity: 0.6, depthWrite: false, forceSinglePass: true })));
      dachMesh.renderOrder = 5;
      // Fassade: senkrecht von unten (Daten, sonst tiefstes Geschoss) bis zur Dachkante
      const k = h.daten.kante;
      const unten = h.unten ?? Math.min(0, ...this.geschosse.map((g) => g.hoehe_m));
      const fp = new Float32Array(k.length * 18), lp = new Float32Array(k.length * 6);
      k.forEach((a, i) => {
        const b = k[(i + 1) % k.length];
        fp.set([a[0], unten, -a[1], b[0], unten, -b[1], b[0], b[2], -b[1],
          a[0], unten, -a[1], b[0], b[2], -b[1], a[0], a[2], -a[1]], i * 18);
        lp.set([a[0], a[2], -a[1], b[0], b[2], -b[1]], i * 6);
      });
      const fg = new THREE.BufferGeometry();
      fg.setAttribute('position', new THREE.BufferAttribute(fp, 3));
      fg.computeVertexNormals();
      const fassade = new THREE.Mesh(fg, mat(new THREE.MeshLambertMaterial({
        color: FARBE.fassade, side: THREE.DoubleSide, transparent: true, opacity: 0.22, depthWrite: false, forceSinglePass: true })));
      fassade.renderOrder = 4;
      const lg = new THREE.BufferGeometry();
      lg.setAttribute('position', new THREE.BufferAttribute(lp, 3));
      const traufe = new THREE.LineSegments(lg, mat(new THREE.LineBasicMaterial({ color: FARBE.traufe })));
      gruppe.add(fassade, dachMesh, traufe);
      // Fassadenelemente: Umrisse + unsichtbare Flächen zum Antippen (2 Dreiecke je Element)
      let pick = null;
      if (h.elemente.length) {
        const n = h.elemente.length;
        const ep = new Float32Array(n * 24), pp = new Float32Array(n * 18);
        h.elemente.forEach((e, i) => {
          const a0 = [e.x0, e.z0, -e.y0], b0 = [e.x1, e.z0, -e.y1], b1 = [e.x1, e.z1, -e.y1], a1 = [e.x0, e.z1, -e.y0];
          ep.set([...a0, ...b0, ...b0, ...b1, ...b1, ...a1, ...a1, ...a0], i * 24);
          pp.set([...a0, ...b0, ...b1, ...a0, ...b1, ...a1], i * 18);
        });
        const eg = new THREE.BufferGeometry();
        eg.setAttribute('position', new THREE.BufferAttribute(ep, 3));
        const umriss = new THREE.LineSegments(eg, mat(new THREE.LineBasicMaterial({
          color: FARBE.element, transparent: true, opacity: 0.55, depthWrite: false })));
        umriss.renderOrder = 6;
        const pg = new THREE.BufferGeometry();
        pg.setAttribute('position', new THREE.BufferAttribute(pp, 3));
        pick = new THREE.Mesh(pg, mat(new THREE.MeshBasicMaterial({ side: THREE.DoubleSide, colorWrite: false, depthWrite: false })));
        gruppe.add(umriss, pick);
      }
      this.scene.add(gruppe);
      this.huelleObj = { gruppe, mats, dachMesh, pick, wahl: null };
    }
    // Plan-Ebenen der Geschosse auf dem Dach neu legen
    for (const g of this.geschosse) {
      if (!g.auf_dach) continue;
      const e = this.ebenen.get(g.id);
      for (const [planId, t] of [...(e?.tga || [])]) {
        if (t.quelle) this.setzeLeitungen(g.id, planId, t.quelle.daten, t.hash, t.quelle.optionen);
      }
    }
    this.aktualisiereDarstellung();
  }

  _entsorgeHuelle() {
    const h = this.huelleObj;
    if (!h) return;
    h.gruppe.traverse((o) => o.geometry?.dispose());
    for (const m of h.mats) m.dispose();
    if (h.wahl) { h.wahl.geometry.dispose(); h.wahl.material.dispose(); }
    this.scene.remove(h.gruppe);
    this.huelleObj = null;
  }

  huelleSichtbar() {
    return !!this.huelleObj && this.huelleObj.gruppe.visible;
  }

  // Höhe des Bodens an (x, y): Geschosshöhe, bei Geschossen auf dem Dach (3D) die Dachfläche
  bodenHoehe(geschossId, x, y) {
    const h = this.hoehe(geschossId);
    if (this.modus !== '3d' || !this.dach) return h;
    const g = this.geschosse[this._index(geschossId)];
    if (!g?.auf_dach) return h;
    const d = this.dach.hoeheOderRand(x, y);
    return d === null ? h : h + d - g.hoehe_m;
  }

  _treffer(clientX, clientY, objekte) {
    const r = this.canvas.getBoundingClientRect();
    const ndc = new THREE.Vector2(((clientX - r.left) / r.width) * 2 - 1, -((clientY - r.top) / r.height) * 2 + 1);
    this.strahl.setFromCamera(ndc, this.kamera);
    // abgeschnittene Teile (über dem höchsten sichtbaren Geschoss) zählen nicht
    return this.strahl.intersectObjects(objekte.filter(Boolean), false)
      .filter((t) => t.point.y <= this._schnitt.constant + 1e-6);
  }

  // Fassadenelement unter dem Finger (Index) oder null – nur, wenn die Außenhaut zu sehen ist
  elementBei(clientX, clientY) {
    const h = this.huelleObj;
    if (!this.huelleSichtbar() || !h.pick) return null;
    const t = this._treffer(clientX, clientY, [h.pick, h.dachMesh])[0];
    return t && t.object === h.pick ? Math.floor(t.faceIndex / 2) : null;
  }

  // gewähltes Fassadenelement hervorheben (null = keins)
  hebeElementHervor(index) {
    const h = this.huelleObj;
    if (!h) return;
    if (h.wahl) { h.gruppe.remove(h.wahl); h.wahl.geometry.dispose(); h.wahl.material.dispose(); h.wahl = null; }
    const e = index == null ? null : this.dach?.elemente[index];
    if (e) {
      const a0 = [e.x0, e.z0, -e.y0], b0 = [e.x1, e.z0, -e.y1], b1 = [e.x1, e.z1, -e.y1], a1 = [e.x0, e.z1, -e.y0];
      const geo = new LineSegmentsGeometry();
      geo.setPositions([...a0, ...b0, ...b0, ...b1, ...b1, ...a1, ...a1, ...a0]);
      const m = new LineMaterial({ color: FARBE.elementWahl, linewidth: 4, depthTest: false });
      m.resolution.set(this.breite, this.hoehePx);
      h.wahl = new LineSegments2(geo, m);
      h.wahl.renderOrder = 30;
      h.gruppe.add(h.wahl);
    }
    this.anfordern();
  }

  // Zeigt dieses Geschoss gerade Leitungen? (gewähltes immer; in 3D alle sichtbaren, wenn gewünscht)
  zeigtLeitungen(geschossId) {
    if (!this.leitungen.an) return false;
    if (geschossId === this.aktiv) return true;
    return this.modus === '3d' && this.leitungen.alle && this.istSichtbar(geschossId);
  }

  // Legende: Medien der geladenen TGA-Pläne {schluessel: {name, farbe, segmente, gewerk}} – eines oder mehrerer Geschosse
  leitungsMedien(geschossIds) {
    const out = {};
    for (const gid of [].concat(geschossIds)) {
      for (const t of this.ebenen.get(gid)?.tga.values() || []) {
        for (const [k, m] of Object.entries(t.medien)) {
          const gewerk = t.objekte.find((x) => x.medium === k)?.gewerk || t.gewerk;
          out[k] = out[k] ? { ...out[k], segmente: out[k].segmente + m.segmente } : { ...m, gewerk };
        }
      }
    }
    return out;
  }

  // --- Netzbereich (aus dem Leitungsnetz aller TGA-Pläne) -------------------
  // daten: Map(geschoss_id -> {verbunden, unsicher, aks}) mit Float32Array je 6 Werte
  // (x1, y1, x2, y2, z1, z2; z über FFB) oder null = weg. Liegt in der Geschossgruppe,
  // erscheint also in jedem sichtbaren Geschoss (3D) bzw. im gewählten (2D, flach).
  setzeNetz(daten) {
    for (const e of this.ebenen.values()) this._entsorgeNetz(e);
    this.netz.da = false;
    this.netz.allein = false;
    for (const [gid, arten] of daten || []) {
      const e = this.ebenen.get(gid);
      if (!e) continue;
      const gruppe = new THREE.Group();
      const objekte = [];
      for (const [art, stil] of Object.entries(NETZ_STIL)) {
        const seg = arten[art];
        if (!seg?.length) continue;
        const pos = new Float32Array(seg.length);
        for (let i = 0; i < seg.length; i += 6) {
          pos[i] = seg[i]; pos[i + 1] = seg[i + 4]; pos[i + 2] = -seg[i + 1];
          pos[i + 3] = seg[i + 2]; pos[i + 4] = seg[i + 5]; pos[i + 5] = -seg[i + 3];
        }
        const geo = new LineSegmentsGeometry();
        geo.setPositions(pos);
        const material = new LineMaterial({
          color: new THREE.Color(stil.farbe), linewidth: stil.breite, depthTest: false, depthWrite: false,
          transparent: true, dashed: !!stil.strich, dashSize: 0.35, gapSize: 0.25,
        });
        material.resolution.set(this.breite, this.hoehePx);
        const o = new LineSegments2(geo, material);
        if (stil.strich) o.computeLineDistances();
        o.renderOrder = 20;
        gruppe.add(o);
        objekte.push(o);
      }
      if (!objekte.length) continue;
      e.gruppe.add(gruppe);
      e.netz = { gruppe, objekte };
      this.netz.da = true;
    }
    this.aktualisiereDarstellung();
  }

  // Zählerbereiche: daten = Map(geschoss_id -> {seg: Float32Array (6 je Linie), zaehler: Uint16Array
  // (Index in farben je Linie)}), farben = ['#rrggbb', …]. Belegt dieselbe Ebene wie der Netzbereich.
  setzeZaehlerNetz(daten, farben) {
    const umgesetzt = new Map();
    for (const [gid, { seg, zaehler }] of daten || []) umgesetzt.set(gid, { seg, index: zaehler });
    this.setzeFarbNetz(umgesetzt, farben);
  }

  // Netz mit einer Farbe je Index (Zählerbereich, Anlage, Medium): daten = Map(geschoss_id -> {seg: Float32Array
  // (6 je Linie), index: Uint8/16Array (Index in farben je Linie), vermutet: Uint8Array | null}). Vermutete
  // Linien gestrichelt. Belegt dieselbe Ebene wie der Netzbereich.
  setzeFarbNetz(daten, farben) {
    for (const e of this.ebenen.values()) this._entsorgeNetz(e);
    this.netz.da = false;
    this.netz.allein = false;            // „nur die Anlage“ setzt der Aufrufer danach (setzeNetzAllein)
    this._zaehlerFarben = farben.map((f) => new THREE.Color(f));
    for (const [gid, { seg, index, vermutet }] of daten || []) {
      const e = this.ebenen.get(gid);
      if (!e || !seg?.length) continue;
      const n = seg.length / 6;
      const gruppe = new THREE.Group();
      const objekte = [];
      for (const strich of [false, true]) {
        const wahl = [];
        for (let i = 0; i < n; i++) if (!!(vermutet && vermutet[i]) === strich) wahl.push(i);
        if (!wahl.length) continue;
        const pos = new Float32Array(wahl.length * 6);
        const idx = new Uint16Array(wahl.length);
        wahl.forEach((i, j) => {
          const s = i * 6, p = j * 6;
          pos[p] = seg[s]; pos[p + 1] = seg[s + 4]; pos[p + 2] = -seg[s + 1];
          pos[p + 3] = seg[s + 2]; pos[p + 4] = seg[s + 5]; pos[p + 5] = -seg[s + 3];
          idx[j] = index[i];
        });
        const geo = new LineSegmentsGeometry();
        geo.setPositions(pos);
        const material = new LineMaterial({
          color: 0xffffff, vertexColors: true, linewidth: strich ? 3.5 : 4, depthTest: false, depthWrite: false,
          transparent: true, dashed: strich, dashSize: 0.4, gapSize: 0.3,
        });
        material.resolution.set(this.breite, this.hoehePx);
        const o = new LineSegments2(geo, material);
        if (strich) o.computeLineDistances();
        o.renderOrder = 20;
        o.userData.zaehler = idx;
        o.userData.pos = pos;
        gruppe.add(o);
        objekte.push(o);
      }
      if (!objekte.length) continue;
      e.gruppe.add(gruppe);
      e.netz = { gruppe, objekte };
      this.netz.da = true;
    }
    this.hebeZaehlerHervor(null);
  }

  // Index (Zähler, Anlage …) hervorheben – Index oder Menge von Indizes (ein Bereich samt Bereichen dahinter),
  // die anderen grau; null = alle farbig
  hebeZaehlerHervor(index) {
    const grau = new THREE.Color('#b0b7c0');
    const an = index === null || index === undefined ? null : new Set([].concat(index instanceof Set ? [...index] : index));
    for (const e of this.ebenen.values()) {
      for (const o of e.netz?.objekte || []) {
        const idx = o.userData.zaehler;
        if (!idx) continue;
        const farben = new Float32Array(idx.length * 6);
        for (let i = 0; i < idx.length; i++) {
          const c = an === null || an.has(idx[i]) ? (this._zaehlerFarben[idx[i]] || grau) : grau;
          farben.set([c.r, c.g, c.b, c.r, c.g, c.b], i * 6);
        }
        o.geometry.setColors(farben);
      }
    }
    this.aktualisiereDarstellung();
  }

  // Index der Farbnetz-Linie unter dem Finger (≤ max px, sichtbare Geschosse), sonst null
  netzIndexBei(clientX, clientY, max = 8) {
    if (!this.netz.da || !this.netz.an) return null;
    const r = this.canvas.getBoundingClientRect();
    const px = clientX - r.left, py = clientY - r.top;
    const a = new THREE.Vector3(), b = new THREE.Vector3();
    let best = max * max, treffer = null;
    for (const [gid, e] of this.ebenen) {
      if (!e.netz || !this.istSichtbar(gid) || (this.modus === '2d' && gid !== this.aktiv)) continue;
      e.netz.gruppe.updateWorldMatrix(true, false);
      for (const o of e.netz.objekte) {
        const { pos, zaehler: idx } = o.userData;
        if (!pos) continue;
        const m = o.matrixWorld;
        for (let i = 0, j = 0; i < pos.length; i += 6, j++) {
          a.set(pos[i], pos[i + 1], pos[i + 2]).applyMatrix4(m).project(this.kamera);
          b.set(pos[i + 3], pos[i + 4], pos[i + 5]).applyMatrix4(m).project(this.kamera);
          if (a.z > 1 || b.z > 1) continue;
          const ax = (a.x + 1) / 2 * this.breite, ay = (1 - a.y) / 2 * this.hoehePx;
          const bx = (b.x + 1) / 2 * this.breite, by = (1 - b.y) / 2 * this.hoehePx;
          const vx = bx - ax, vy = by - ay, ll = vx * vx + vy * vy;
          const t = ll > 0 ? Math.max(0, Math.min(1, ((px - ax) * vx + (py - ay) * vy) / ll)) : 0;
          const dx = ax + t * vx - px, dy = ay + t * vy - py, d = dx * dx + dy * dy;
          if (d < best) { best = d; treffer = idx[j]; }
        }
      }
    }
    return treffer;
  }

  setzeNetzAn(an) {
    this.netz.an = !!an;
    this.aktualisiereDarstellung();
  }

  // Nur das Netz zeigen (Anlage): übrige TGA-Leitungen aus, oder mit `blass` nur zurückgenommen
  setzeNetzAllein(allein, blass = false) {
    this.netz.allein = !!allein;
    this.netz.blass = !!blass;
    this.aktualisiereDarstellung();
  }

  _entsorgeNetz(e) {
    if (!e.netz) return;
    for (const o of e.netz.objekte) { o.geometry.dispose(); o.material.dispose(); }
    e.gruppe.remove(e.netz.gruppe);
    e.netz = null;
  }

  aktualisiereDarstellung() {
    const dreiD = this.modus === '3d';
    for (const g of this.geschosse) {
      const e = this.ebenen.get(g.id);
      if (!e) continue;
      if (e.teile.waende) this._wandHoehe(e, g);
      const istAktiv = g.id === this.aktiv;
      e.gruppe.visible = this.istSichtbar(g.id);
      e.gruppe.position.y = this.hoehe(g.id);
      const t = e.teile;
      const zeige = (o, an) => { if (o) o.visible = an; };
      const geb = this.gebaeude;
      // Andere Geschosse nur als Rohbau (Wände + Wandkappen) – sonst überlagern
      // sich die Plan-Linien aller Etagen zu einem grauen Brei.
      zeige(t.waende, dreiD && geb.waende);
      zeige(t.kappen, geb.waende);
      zeige(t.wandlinien, geb.waende);
      zeige(t.linien, istAktiv && geb.grundriss);
      zeige(t.flaechen, istAktiv && geb.grundriss);
      zeige(t.details, istAktiv && geb.details);
      zeige(t.boden, istAktiv && geb.grundriss);
      const deckkraft = istAktiv ? 1 : DECKKRAFT_ANDERE;
      for (const m of e.materialien) {
        if (m === t.boden?.material) continue;
        m.transparent = deckkraft < 1;
        m.opacity = deckkraft;
        m.depthWrite = deckkraft === 1;
        m.needsUpdate = true;
      }
      // Leitungen im gewählten Geschoss (dann tritt der Grundriss zurück), in 3D auf Wunsch
      // auch in allen anderen sichtbaren – dort nur die Rohre, keine übrigen TGA-Linien.
      // Ist ein Netzbereich zu sehen, treten die übrigen Leitungen zurück.
      const leitungen = this.zeigtLeitungen(g.id);
      const netzAn = this.netz.da && this.netz.an;
      const allein = netzAn && this.netz.allein && !this.netz.blass;    // nur das Netz, übrige Leitungen aus
      let sichtbar = false;
      const { aus, gewerkeAus } = this.leitungen;
      for (const tga of e.tga.values()) {
        tga.gruppe.visible = leitungen && !allein;
        tga.gruppe.scale.y = dreiD ? 1 : FLACH;
        tga.gruppe.position.y = dreiD ? 0 : HOEHE_LEITUNG;
        for (const { o, medium, gewerk } of tga.objekte) {
          o.visible = !allein && !gewerkeAus.has(gewerk) && (medium ? !aus.has(medium) : istAktiv);
          if (istAktiv && leitungen && o.visible && medium) sichtbar = true;
          const deck = netzAn ? DECKKRAFT_LEITUNG_NETZ : 1;
          if (o.material.opacity !== deck) {
            o.material.transparent = deck < 1;
            o.material.opacity = deck;
            o.material.needsUpdate = true;
          }
        }
      }
      if (e.netz) {
        e.netz.gruppe.visible = netzAn;
        e.netz.gruppe.scale.y = dreiD ? 1 : FLACH;
        e.netz.gruppe.position.y = dreiD ? 0 : HOEHE_NETZ;
        if (netzAn && istAktiv) sichtbar = true;
      }
      t.linien?.material.color.setHex(sichtbar ? FARBE.linieBlass : FARBE.linie);
      t.details?.material.color.setHex(sichtbar ? FARBE.detailBlass : FARBE.detail);
    }
    if (this.huelleObj) {
      // nur 3D, ohne Spreizung (sonst passt sie zu keinem Geschoss); oben abgeschnitten über dem höchsten
      // sichtbaren Geschoss – ist ein Geschoss auf dem Dach zu sehen, die ganze Hülle
      this.huelleObj.gruppe.visible = dreiD && this.gebaeude.huelle && !this._spreizung();
      let oben = -Infinity, dach = false;
      for (const g of this.geschosse) {
        if (!this.istSichtbar(g.id)) continue;
        if (g.auf_dach) dach = true;
        oben = Math.max(oben, g.hoehe_m + (g.geschosshoehe_m || 3.5));
      }
      this._schnitt.constant = dach || !Number.isFinite(oben) ? 1e6 : oben;
    }
    this.anfordern();
  }

  // --- Kamera -------------------------------------------------------------

  gesamtBox() {
    let box = null;
    for (const e of this.ebenen.values()) {
      if (!e.bbox) continue;
      const b = e.bbox;
      box = box ? [Math.min(box[0], b[0]), Math.min(box[1], b[1]), Math.max(box[2], b[2]), Math.max(box[3], b[3])] : [...b];
    }
    return box || [-40, -25, 40, 25];
  }

  einpassen() {
    if (this.begehen) { this.anfordern(); return; }
    const e = this.ebenen.get(this.aktiv);
    const b = (this.modus === '2d' && e?.bbox) ? e.bbox : this.gesamtBox();
    const cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2;
    const w = Math.max(10, b[2] - b[0]), d = Math.max(10, b[3] - b[1]);
    const y = this.blickHoehe(this.aktiv);
    if (this.modus === '2d') {
      this.ortho.position.set(cx, y + 500, -cy);
      this.ortho.zoom = Math.min(this.breite / (PX_JE_M * w * 1.08), this.hoehePx / (PX_JE_M * d * 1.08));
      this.ortho.updateProjectionMatrix();
      this.steuerung.target.set(cx, y, -cy);
    } else {
      const groesse = Math.max(w, d);
      this.steuerung.target.set(cx, y, -cy);
      this.perspektive.position.set(cx - groesse * 0.35, y + groesse * 0.75, -cy + groesse * 0.85);
    }
    this.steuerung.update();
    this.anfordern();
  }

  // Kamera sanft zu einem Punkt (Gebäudekoordinaten + Welthöhe) bewegen
  // exakt: Ausschnitt genau auf naheM (auch herauszoomen), sonst nur heran
  fliegeZu(x, y, weltHoehe, { naheM = 18, exakt = false } = {}) {
    if (this.begehen) { this.anfordern(); return; }   // in der Begehung führt begehung.js die Kamera
    const s = this.steuerung, k = this.kamera;
    const zielTarget = new THREE.Vector3(x, weltHoehe, -y);
    const startTarget = s.target.clone();
    const startPos = k.position.clone();
    let zielPos, startZoom = k.zoom, zielZoom = k.zoom;
    if (this.modus === '2d') {
      zielPos = new THREE.Vector3(x, weltHoehe + 500, -y);
      const noetig = Math.min(this.breite, this.hoehePx) / (PX_JE_M * naheM);
      zielZoom = exakt ? noetig : Math.max(k.zoom, noetig);
    } else {
      const richtung = startPos.clone().sub(startTarget);
      const abstand = exakt ? naheM * 1.6 : Math.min(richtung.length(), naheM * 1.6);
      richtung.setLength(Math.max(abstand, 6));
      zielPos = zielTarget.clone().add(richtung);
    }
    const dauer = 650, t0 = performance.now();
    cancelAnimationFrame(this._flug);
    const schritt = (jetzt) => {
      const f = Math.min(1, (jetzt - t0) / dauer);
      const e = f < 0.5 ? 2 * f * f : 1 - Math.pow(-2 * f + 2, 2) / 2;
      s.target.lerpVectors(startTarget, zielTarget, e);
      k.position.lerpVectors(startPos, zielPos, e);
      if (this.modus === '2d') { k.zoom = startZoom + (zielZoom - startZoom) * e; k.updateProjectionMatrix(); }
      s.update();
      this.anfordern();
      if (f < 1) this._flug = requestAnimationFrame(schritt);
    };
    this._flug = requestAnimationFrame(schritt);
  }

  // --- Begehung -------------------------------------------------------------

  // Wand-Segmente eines Geschosses (x1, y1, x2, y2 in Gebäudekoordinaten) + Stand (neuer Plan/Zuschnitt = neuer Stand)
  wandSegmente(geschossId) {
    const e = this.ebenen.get(geschossId);
    if (!e?.hash) return null;
    return { seg: e.wandSeg || new Float32Array(0), stand: `${e.hash}|${e.schnitt || ''}`, bbox: e.bbox };
  }

  // an: Kamera für die Begehung (OrbitControls aus, Blickwinkel 70°), nur das aktive Geschoss, ohne Spreizung.
  // aus: alte Kamera zurück, Blick von schräg oben auf `zurueck` = {x, y, h, richtung} (Standort beim Beenden).
  setzeBegehung(an, zurueck = null) {
    if (!!an === !!this.begehen) return;
    const k = this.perspektive;
    if (an) {
      if (this.modus !== '3d') this.setzeModus('3d', false);
      cancelAnimationFrame(this._flug);
      this.begehen = { fov: k.fov, near: k.near, far: k.far };
      this.steuerung.enabled = false;
      k.fov = BEGEHUNG.fov; k.near = BEGEHUNG.near; k.far = BEGEHUNG.far;
    } else {
      const b = this.begehen;
      this.begehen = null;
      k.fov = b.fov; k.near = b.near; k.far = b.far;
      k.up.set(0, 1, 0);
      this.steuerung.enabled = true;
      if (this.figur) this.figur.visible = false;
      if (zurueck) {
        const fx = Math.cos(zurueck.richtung), fy = Math.sin(zurueck.richtung);
        this.steuerung.target.set(zurueck.x, zurueck.h, -zurueck.y);
        k.position.set(zurueck.x - fx * 14, zurueck.h + 12, -(zurueck.y - fy * 14));
        this.steuerung.update();
      }
    }
    k.updateProjectionMatrix();
    this.aktualisiereDarstellung();
  }

  // Kamera der Begehung: von `von` nach `nach` blicken (je {x, y, h}: Gebäudekoordinaten + Welthöhe)
  blicke(von, nach) {
    const k = this.perspektive;
    k.position.set(von.x, von.h, -von.y);
    k.up.set(0, 1, 0);
    k.lookAt(nach.x, nach.h, -nach.y);
    k.updateMatrixWorld();
    this.anfordern();
  }

  // Figur (1,75 m) an p = {x, y, h, richtung}; null = ausblenden. Blickrichtung als Keil vor der Brust.
  zeigeFigur(p) {
    if (!p) {
      if (this.figur?.visible) { this.figur.visible = false; this.anfordern(); }
      return;
    }
    if (!this.figur) { this.figur = baueFigur(); this.scene.add(this.figur); }
    this.figur.visible = true;
    // Kamera dicht dahinter (Wand im Rücken): Figur durchscheinend, sonst verdeckt sie das halbe Bild
    const blass = !!p.blass;
    for (const m of this.figur.userData.koerper) {
      if (m.transparent === blass) continue;
      m.transparent = blass; m.opacity = blass ? 0.35 : 1; m.depthWrite = !blass; m.needsUpdate = true;
    }
    this.figur.position.set(p.x, p.h, -p.y);
    this.figur.rotation.y = p.richtung - Math.PI / 2;   // Modell blickt nach −z (= Norden) bei Drehung 0
    this.anfordern();
  }

  // --- Umrechnung Bildschirm <-> Gebäude ----------------------------------

  bodenPunkt(clientX, clientY, geschossId) {
    if (this.modus === '3d' && this.huelleObj && this.geschosse[this._index(geschossId)]?.auf_dach) {
      const t = this._treffer(clientX, clientY, [this.huelleObj.dachMesh])[0];
      if (t) return { x: t.point.x, y: -t.point.z };
    }
    const r = this.canvas.getBoundingClientRect();
    const ndc = new THREE.Vector2(((clientX - r.left) / r.width) * 2 - 1, -((clientY - r.top) / r.height) * 2 + 1);
    this.strahl.setFromCamera(ndc, this.kamera);
    const ebene = new THREE.Plane(new THREE.Vector3(0, 1, 0), -this.hoehe(geschossId));
    const p = new THREE.Vector3();
    if (!this.strahl.ray.intersectPlane(ebene, p)) return null;
    return { x: p.x, y: -p.z };
  }

  projiziere(x, y, weltHoehe) {
    const v = new THREE.Vector3(x, weltHoehe, -y).project(this.kamera);
    if (v.z < -1 || v.z > 1) return null;
    return { x: (v.x + 1) / 2 * this.breite, y: (1 - v.y) / 2 * this.hoehePx };
  }

  pixelJeMeter() {
    if (this.begehen) return BEGEHUNG.pxm;
    if (this.modus === '2d') return PX_JE_M * this.ortho.zoom;
    const abstand = this.perspektive.position.distanceTo(this.steuerung.target);
    return this.hoehePx / (2 * abstand * Math.tan((this.perspektive.fov * Math.PI) / 360));
  }
}

// --- Geometrie-Bausteine ----------------------------------------------------

// Strecken (schritt 4) bzw. Dreiecke (schritt 6) behalten, von denen ein Punkt `innen` liegt; ohne Prüfung alle
function schneide(werte, schritt, innen) {
  if (!innen) return werte;
  const out = new Float32Array(werte.length);
  let n = 0;
  for (let s = 0; s < werte.length; s += schritt) {
    let drin = false;
    for (let k = s; k < s + schritt && !drin; k += 2) drin = innen(werte[k], werte[k + 1]);
    if (drin) { out.set(werte.subarray(s, s + schritt), n); n += schritt; }
  }
  return n === werte.length ? werte : out.slice(0, n);
}

function verbinde(teile) {
  const n = teile.reduce((s, t) => s + t.length, 0);
  if (!n) return null;
  if (teile.length === 1) return teile[0];
  const out = new Float32Array(n);
  let o = 0;
  for (const t of teile) { out.set(t, o); o += t.length; }
  return out;
}

// boden(x, y): Höhe des Bodens an der Stelle (Geschoss auf der Dachfläche), sonst 0
function linienObjekt(seg, y, material, boden = null) {
  if (!seg) return null;
  const n = seg.length / 4;
  const pos = new Float32Array(n * 6);
  for (let i = 0; i < n; i++) {
    const s = i * 4, p = i * 6;
    const y1 = boden ? y + boden(seg[s], seg[s + 1]) : y, y2 = boden ? y + boden(seg[s + 2], seg[s + 3]) : y;
    pos[p] = seg[s]; pos[p + 1] = y1; pos[p + 2] = -seg[s + 1];
    pos[p + 3] = seg[s + 2]; pos[p + 4] = y2; pos[p + 5] = -seg[s + 3];
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  return new THREE.LineSegments(geo, material);
}

// Segmente (+ Höhen z, falls da), die mit mindestens einem Ende im Rahmen (bbox ± rand)
// liegen; ohne bbox alle
function imRahmen(seg, z, bbox, rand) {
  if (!bbox) return { seg, hz: z };
  const [x0, y0, x1, y1] = [bbox[0] - rand, bbox[1] - rand, bbox[2] + rand, bbox[3] + rand];
  const drin = (x, y) => x >= x0 && x <= x1 && y >= y0 && y <= y1;
  const out = new Float32Array(seg.length);
  const outZ = z ? new Float32Array(z.length) : null;
  let n = 0;
  for (let i = 0; i < seg.length; i += 4) {
    if (drin(seg[i], seg[i + 1]) || drin(seg[i + 2], seg[i + 3])) {
      out.set(seg.subarray(i, i + 4), n);
      if (z) outZ.set(z.subarray(i / 2, i / 2 + 2), n / 2);
      n += 4;
    }
  }
  if (n === seg.length) return { seg, hz: z };
  return { seg: out.subarray(0, n), hz: z ? outZ.subarray(0, n / 2) : null };
}

// Linien mit fester Bildschirmbreite (three.js LineSegments2) – für die Leitungen.
// z: je Segment zwei Höhen (NaN = keine -> y)
function breiteLinien(seg, z, y, material, boden = null) {
  if (!seg) return null;
  const n = seg.length / 4;
  const pos = new Float32Array(n * 6);
  const h = (k, px, py) => (z && Number.isFinite(z[k]) ? z[k] : boden ? y + boden(px, py) : y);
  for (let i = 0; i < n; i++) {
    const s = i * 4, p = i * 6;
    pos[p] = seg[s]; pos[p + 1] = h(i * 2, seg[s], seg[s + 1]); pos[p + 2] = -seg[s + 1];
    pos[p + 3] = seg[s + 2]; pos[p + 4] = h(i * 2 + 1, seg[s + 2], seg[s + 3]); pos[p + 5] = -seg[s + 3];
  }
  const geo = new LineSegmentsGeometry();
  geo.setPositions(pos);
  return new LineSegments2(geo, material);
}

function flaechenObjekt(tri, y, material) {
  if (!tri) return null;
  const n = tri.length / 6;
  const pos = new Float32Array(n * 9);
  for (let i = 0; i < n; i++) {
    const s = i * 6, p = i * 9;
    for (let k = 0; k < 3; k++) {
      pos[p + k * 3] = tri[s + k * 2];
      pos[p + k * 3 + 1] = y;
      pos[p + k * 3 + 2] = -tri[s + k * 2 + 1];
    }
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  return new THREE.Mesh(geo, material);
}

// Senkrechte Wandflächen der Höhe 1 (skaliert per mesh.scale.y)
function wandObjekt(seg, material) {
  if (!seg) return null;
  const n = seg.length / 4;
  const pos = new Float32Array(n * 18);
  for (let i = 0; i < n; i++) {
    const s = i * 4, p = i * 18;
    const x1 = seg[s], z1 = -seg[s + 1], x2 = seg[s + 2], z2 = -seg[s + 3];
    pos.set([x1, 0, z1, x2, 0, z2, x2, 1, z2, x1, 0, z1, x2, 1, z2, x1, 1, z1], p);
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  geo.computeVertexNormals();
  return new THREE.Mesh(geo, material);
}

function bodenObjekt(bbox, material) {
  if (!bbox) return null;
  const w = bbox[2] - bbox[0] + 6, d = bbox[3] - bbox[1] + 6;
  const geo = new THREE.PlaneGeometry(w, d);
  geo.rotateX(-Math.PI / 2);
  const m = new THREE.Mesh(geo, material);
  m.position.set((bbox[0] + bbox[2]) / 2, -0.01, -(bbox[1] + bbox[3]) / 2);
  m.renderOrder = -1;
  return m;
}

// Schlichte Figur: Rumpf (Kapsel) + Kopf, oben genau FIGUR.hoehe; Keil vor der Brust = Blickrichtung; Schatten am Boden
function baueFigur() {
  const g = new THREE.Group();
  const kopfMitte = FIGUR.hoehe - FIGUR.kopf;
  const rumpfOben = kopfMitte - FIGUR.kopf - 0.03;
  const r = FIGUR.rumpf;
  const rumpf = new THREE.Mesh(new THREE.CapsuleGeometry(r, rumpfOben - 2 * r, 6, 14),
    new THREE.MeshLambertMaterial({ color: FIGUR.farbe }));
  rumpf.position.y = rumpfOben / 2;
  const kopf = new THREE.Mesh(new THREE.SphereGeometry(FIGUR.kopf, 16, 12), new THREE.MeshLambertMaterial({ color: FIGUR.kopfFarbe }));
  kopf.position.y = kopfMitte;
  const keilGeo = new THREE.ConeGeometry(0.08, 0.26, 12);
  keilGeo.rotateX(-Math.PI / 2);                        // Spitze nach −z
  const keil = new THREE.Mesh(keilGeo, new THREE.MeshLambertMaterial({ color: FIGUR.keil }));
  keil.position.set(0, rumpfOben - 0.25, -(r + 0.1));
  const schatten = new THREE.Mesh(new THREE.CircleGeometry(0.32, 24),
    new THREE.MeshBasicMaterial({ color: 0x000000, transparent: true, opacity: 0.18, depthWrite: false }));
  schatten.rotation.x = -Math.PI / 2;
  schatten.position.y = 0.012;
  g.add(rumpf, kopf, keil, schatten);
  g.userData.koerper = [rumpf.material, kopf.material, keil.material];
  g.visible = false;
  return g;
}
