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
// Ebenen (Fenster „Ebenen“): Gebäude (Wände, Grundriss, Details) und Leitungen je Gewerk/Medium
// lassen sich einzeln ausblenden (setzeGebaeudeEbenen, setzeLeitungsFilter).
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
    this.gebaeude = { waende: true, grundriss: true, details: true };   // Ebene „Gebäude“
    this.netz = { da: false, an: true };   // Netzbereich geladen / eingeschaltet
    this.aktiv = null;
    this.bbox = null;                      // [minx, miny, maxx, maxy] in Gebäudekoordinaten
    this._angefordert = false;
    this._flug = null;
    this._verdeckt = [0, 0];              // vom Panel verdeckt: [rechts, unten] in px
    this._verdecktAnim = null;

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
    if (d && this.modus === '3d' && this.steuerung) {
      this.steuerung.target.y += d;
      this.kamera.position.y += d;
      this.steuerung.update();
    }
    this.aktualisiereDarstellung();
  }

  setzeAktiv(geschossId) {
    const vorher = this.aktiv != null && this._index(this.aktiv) >= 0 ? this.hoehe(this.aktiv) : null;
    this.aktiv = geschossId;
    this.aktualisiereDarstellung();
    // 3D: Kamera fährt mit auf die Höhe des neuen Geschosses (Blickwinkel bleibt)
    if (vorher !== null && this.modus === '3d' && this.steuerung) this._hebe(this.hoehe(geschossId) - vorher);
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
    if (this.modus !== '3d') return false;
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
    return this.geschosse[i].hoehe_m + (this.modus === '3d' ? i * this.spreizung : 0);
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
        this.ebenen.set(g.id, { gruppe, teile: {}, materialien: [], hash: null, tga: new Map() });
      }
    }
    this.aktualisiereDarstellung();
  }

  hatPlan(geschossId, hash) {
    const e = this.ebenen.get(geschossId);
    return !!(e && e.hash === hash);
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
    e.bbox = daten.header.bbox;

    const sammle = { wand: [[], []], linie: [[], []], detail: [[], []] };
    for (const gr of daten.header.gruppen) {
      const ziel = sammle[gr.rolle];
      if (!ziel) continue;
      if (gr.sn) ziel[0].push(daten.seg.subarray(gr.s0 * 4, (gr.s0 + gr.sn) * 4));
      if (gr.tn) ziel[1].push(daten.tri.subarray(gr.t0 * 6, (gr.t0 + gr.tn) * 6));
    }
    const mat = (m) => { e.materialien.push(m); return m; };
    const t = {};
    t.linien = linienObjekt(verbinde(sammle.linie[0]), 0.02, mat(new THREE.LineBasicMaterial({ color: FARBE.linie })));
    t.details = linienObjekt(verbinde(sammle.detail[0]), 0.015, mat(new THREE.LineBasicMaterial({ color: FARBE.detail })));
    t.flaechen = flaechenObjekt(verbinde([...sammle.linie[1], ...sammle.detail[1]]), 0.01,
      mat(new THREE.MeshBasicMaterial({ color: FARBE.flaeche, side: THREE.DoubleSide })));
    const wandSeg = verbinde(sammle.wand[0]);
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
    e.teile = {}; e.materialien = []; e.hash = null;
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
      const o = linienObjekt(verbinde(seg), y, new THREE.LineBasicMaterial({ color: farbe }));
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
      }));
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
  setzeGebaeudeEbenen({ waende = this.gebaeude.waende, grundriss = this.gebaeude.grundriss, details = this.gebaeude.details } = {}) {
    this.gebaeude = { waende: !!waende, grundriss: !!grundriss, details: !!details };
    this.aktualisiereDarstellung();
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
    for (const e of this.ebenen.values()) this._entsorgeNetz(e);
    this.netz.da = false;
    this._zaehlerFarben = farben.map((f) => new THREE.Color(f));
    for (const [gid, { seg, zaehler }] of daten || []) {
      const e = this.ebenen.get(gid);
      if (!e || !seg?.length) continue;
      const pos = new Float32Array(seg.length);
      for (let i = 0; i < seg.length; i += 6) {
        pos[i] = seg[i]; pos[i + 1] = seg[i + 4]; pos[i + 2] = -seg[i + 1];
        pos[i + 3] = seg[i + 2]; pos[i + 4] = seg[i + 5]; pos[i + 5] = -seg[i + 3];
      }
      const geo = new LineSegmentsGeometry();
      geo.setPositions(pos);
      const material = new LineMaterial({ color: 0xffffff, vertexColors: true, linewidth: 4, depthTest: false, depthWrite: false, transparent: true });
      material.resolution.set(this.breite, this.hoehePx);
      const o = new LineSegments2(geo, material);
      o.renderOrder = 20;
      o.userData.zaehler = zaehler;
      const gruppe = new THREE.Group();
      gruppe.add(o);
      e.gruppe.add(gruppe);
      e.netz = { gruppe, objekte: [o] };
      this.netz.da = true;
    }
    this.hebeZaehlerHervor(null);
  }

  // Zähler hervorheben (Index oder Menge von Indizes – ein Bereich samt Bereichen dahinter),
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

  setzeNetzAn(an) {
    this.netz.an = !!an;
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
      let sichtbar = false;
      const { aus, gewerkeAus } = this.leitungen;
      for (const tga of e.tga.values()) {
        tga.gruppe.visible = leitungen;
        tga.gruppe.scale.y = dreiD ? 1 : FLACH;
        tga.gruppe.position.y = dreiD ? 0 : HOEHE_LEITUNG;
        for (const { o, medium, gewerk } of tga.objekte) {
          o.visible = !gewerkeAus.has(gewerk) && (medium ? !aus.has(medium) : istAktiv);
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
    const e = this.ebenen.get(this.aktiv);
    const b = (this.modus === '2d' && e?.bbox) ? e.bbox : this.gesamtBox();
    const cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2;
    const w = Math.max(10, b[2] - b[0]), d = Math.max(10, b[3] - b[1]);
    const y = this.hoehe(this.aktiv);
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

  // --- Umrechnung Bildschirm <-> Gebäude ----------------------------------

  bodenPunkt(clientX, clientY, geschossId) {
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
    if (this.modus === '2d') return PX_JE_M * this.ortho.zoom;
    const abstand = this.perspektive.position.distanceTo(this.steuerung.target);
    return this.hoehePx / (2 * abstand * Math.tan((this.perspektive.fov * Math.PI) / 360));
  }
}

// --- Geometrie-Bausteine ----------------------------------------------------

function verbinde(teile) {
  const n = teile.reduce((s, t) => s + t.length, 0);
  if (!n) return null;
  if (teile.length === 1) return teile[0];
  const out = new Float32Array(n);
  let o = 0;
  for (const t of teile) { out.set(t, o); o += t.length; }
  return out;
}

function linienObjekt(seg, y, material) {
  if (!seg) return null;
  const n = seg.length / 4;
  const pos = new Float32Array(n * 6);
  for (let i = 0; i < n; i++) {
    const s = i * 4, p = i * 6;
    pos[p] = seg[s]; pos[p + 1] = y; pos[p + 2] = -seg[s + 1];
    pos[p + 3] = seg[s + 2]; pos[p + 4] = y; pos[p + 5] = -seg[s + 3];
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
function breiteLinien(seg, z, y, material) {
  if (!seg) return null;
  const n = seg.length / 4;
  const pos = new Float32Array(n * 6);
  const h = (k) => (z && Number.isFinite(z[k]) ? z[k] : y);
  for (let i = 0; i < n; i++) {
    const s = i * 4, p = i * 6;
    pos[p] = seg[s]; pos[p + 1] = h(i * 2); pos[p + 2] = -seg[s + 1];
    pos[p + 3] = seg[s + 2]; pos[p + 4] = h(i * 2 + 1); pos[p + 5] = -seg[s + 3];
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
