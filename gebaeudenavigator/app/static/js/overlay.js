// overlay.js – HTML/SVG über der 3D-Szene: Bauteil-Pins, Raumnummern,
// Kettenlinien und Messlinie. Wird nach jedem Rendern neu positioniert.
// Pins als HTML statt Sprites: scharf, groß antippbar, per CSS animierbar.
// Begehung (z.begehung): nur, was von dort zu sehen ist (begehung.js `sicht`), Raumschilder in 2,2 m Höhe,
// Zählerkarten zeichnet begehung.js selbst (zeichneOverlay).

import { el } from './dom.js';
import { RAUMSCHILD_M } from './begehung.js';

const SVG = 'http://www.w3.org/2000/svg';
// Elektrogeräte aus dem Plan: anklickbar ab so viel Pixel je Meter (dichter wäre ein Teppich aus Kreisen)
const GERAET_PX = 14;
const MAX_GERAETE = 1500, MAX_HERVOR = 2500, MAX_KREISLINIEN = 250;
const HOEHE_PLAN = 0.04;   // Plan-Ebenen ohne eigene Höhe (wie viewer HOEHE_LEITUNG)

export class Overlay {
  constructor(viewer, zustand, { beiMarker, beiRaum, beiTuer, beiGeraet }) {
    this.viewer = viewer;
    this.z = zustand;
    this.beiMarker = beiMarker;
    this.beiRaum = beiRaum;
    this.beiTuer = beiTuer;
    this.beiGeraet = beiGeraet;
    this.geraetPool = [];
    this.geraetPos = new Map();     // Geräte-id -> Bildschirmpunkt (für die Stromkreis-Linien)
    this.markerEbene = document.getElementById('overlay-marker');
    this.raumEbene = document.getElementById('overlay-raeume');
    this.linien = document.getElementById('overlay-linien');
    this.marker = new Map();        // bauteil_id -> Element
    this.gezeigt = new Set();       // ids der Pins, die gerade nicht versteckt sind
    this.raumPool = [];
    this.tuerPool = [];
    this.markerEbene.addEventListener('click', (ev) => {
      const m = ev.target.closest('.marker');
      if (m) { ev.stopPropagation(); this.beiMarker(Number(m.dataset.id)); }
    });
    this.raumEbene.addEventListener('click', (ev) => {
      const ger = ev.target.closest('.geraet');
      if (ger) { ev.stopPropagation(); this.beiGeraet(Number(ger.dataset.id)); return; }
      const t = ev.target.closest('.tuer-label');
      if (t) { ev.stopPropagation(); this.beiTuer(Number(t.dataset.id)); return; }
      const r = ev.target.closest('.raum-label');
      if (r) { ev.stopPropagation(); this.beiRaum(r.dataset.nummer); }
    });
  }

  // Pins neu aufbauen (nach Laden/Ändern der Bauteile oder Filter)
  baueMarker() {
    const vorhanden = new Set();
    for (const b of this.z.bauteile.values()) {
      vorhanden.add(b.id);
      const typ = this.z.typen.get(b.typ_id) || { symbol: '?', farbe: '#5f6368', name: '' };
      let m = this.marker.get(b.id);
      if (!m) {
        m = el('div', { class: 'marker', dataset: { id: b.id }, role: 'button', tabindex: '0' });
        this.marker.set(b.id, m);
        this.markerEbene.append(m);
      }
      m.replaceChildren(typ.symbol, el('span', { class: 'etikett', text: b.kennung }));
      m.style.setProperty('--farbe', typ.farbe);
      m.title = `${b.kennung} – ${b.name} (${typ.name})`;
      m.classList.toggle('aus-betrieb', b.status === 'ausser_betrieb');
    }
    for (const [id, m] of this.marker) {
      if (!vorhanden.has(id)) { m.remove(); this.marker.delete(id); this.gezeigt.delete(id); }
    }
    this.aktualisiere();
  }

  // auf dem Dach (Geschoss `auf_dach`, 3D) zählt z ab der Dachfläche an der Stelle
  weltHoehe(b) {
    return this.viewer.bodenHoehe(b.geschoss_id, b.x, b.y) + (b.z || 0);
  }

  aktualisiere() {
    const v = this.viewer;
    const z = this.z;
    const pxm = v.pixelJeMeter();
    const mitEtikett = pxm > 9;
    const bg = z.begehung;                 // Begehung: nur Sichtbares (ohne Wand dazwischen, in der Nähe)
    const kette = z.kette ? new Set(z.kette.knoten.map((k) => k.id)) : null;
    const positionen = new Map();

    // Begehung: nur die Pins in Sichtweite und die eben noch gezeigten anfassen (sonst ~16 000 je Bild)
    let ids = this.marker.keys();
    if (bg) {
      ids = new Set(this.gezeigt);
      for (const id of bg.sicht.pins) ids.add(id);
      if (z.auswahl != null) ids.add(z.auswahl);
    }
    if (bg) bg.bereiteKartenVor();
    const versteck = (id, m) => { if (!m.hidden) m.hidden = true; this.gezeigt.delete(id); };
    for (const id of ids) {
      const m = this.marker.get(id);
      if (!m) { this.gezeigt.delete(id); continue; }
      const b = z.bauteile.get(id);
      const sichtbarGeschoss = b && v.istSichtbar(b.geschoss_id);
      // ausgeblendete Ebene – außer ausdrücklich gezeigt (Auswahl, Anlage/Netzbereich, Kette)
      const gefiltert = b && !z.filterOk(b) && id !== z.auswahl && !z.hervorgehoben?.has(id) && !kette?.has(id);
      // Netzbereich: nur seine Bauteile (sonst geht er zwischen hunderten Pins unter)
      const ausserhalbNetz = z.netz && z.hervorgehoben && !z.hervorgehoben.has(id) && id !== z.auswahl;
      // Bauteile anderer Geschosse (3D) nur auf Wunsch – sonst ein Pin-Wald über allen Etagen;
      // hervorgehobene (Anlage, Netzbereich, Kette) bleiben immer sichtbar
      const fremd = b && b.geschoss_id !== z.aktivGeschoss && !z.optionen.andereBauteile
        && id !== z.auswahl && !z.hervorgehoben?.has(id) && !kette?.has(id);
      const nichtInSicht = bg && !bg.sicht.pins.has(id) && id !== z.auswahl;
      if (!b || !sichtbarGeschoss || ausserhalbNetz || fremd || gefiltert || nichtInSicht) { versteck(id, m); continue; }
      const p = v.projiziere(b.x, b.y, this.weltHoehe(b));
      if (!p || p.x < -40 || p.y < -40 || p.x > v.breite + 40 || p.y > v.hoehePx + 40) { versteck(id, m); continue; }
      if (m.hidden) m.hidden = false;
      this.gezeigt.add(id);
      positionen.set(id, p);
      m.style.transform = `translate(${p.x}px, ${p.y}px) translate(-50%, -50%)${bg?.sicht.fern.has(id) && id !== z.auswahl ? ' scale(.72)' : ''}`;
      m.classList.toggle('gewaehlt', id === z.auswahl);
      m.classList.toggle('in-kette', !!kette && kette.has(id));
      // Anlage „im Plan zeigen“: ihre Bauteile kräftig (auch auf anderen Geschossen), der Rest blass
      const anlage = z.hervorgehoben;
      m.classList.toggle('in-anlage', !!anlage && anlage.has(id));
      m.classList.toggle('blass', anlage
        ? !anlage.has(id) && id !== z.auswahl
        : b.geschoss_id !== z.aktivGeschoss || (!!kette && !kette.has(id) && id !== z.auswahl));
      m.classList.toggle('mit-etikett', bg ? bg.sicht.etikett.has(id) : mitEtikett);
    }
    this._raeume(pxm);
    this._tueren(pxm);
    this._geraete(pxm);
    this._linien(positionen);
    if (bg) bg.zeichneOverlay(positionen);
  }

  pulsiere(id) {
    const m = this.marker.get(id);
    if (!m) return;
    m.classList.remove('puls');
    void m.offsetWidth;        // Animation neu starten
    m.classList.add('puls');
    setTimeout(() => m.classList.remove('puls'), 3800);
  }

  _raeume(pxm) {
    const v = this.viewer, z = this.z;
    let n = 0;
    if (z.begehung) {
      // Raumschilder: Nummer + Name in 2,2 m Höhe, nur Räume in Sichtweite (Ebene „Räume“ aus → keine)
      for (const r of z.filter.raeume ? z.begehung.sicht.raeume : []) {
        const p = v.projiziere(r.x, r.y, v.bodenHoehe(r.geschoss_id, r.x, r.y) + RAUMSCHILD_M);
        if (!p || p.x < -60 || p.y < -20 || p.x > v.breite + 60 || p.y > v.hoehePx + 20) continue;
        let e = this.raumPool[n];
        if (!e) { e = el('div', { class: 'raum-label' }); this.raumPool.push(e); this.raumEbene.append(e); }
        if (e.dataset.nummer !== r.nummer || e.dataset.name !== 'schild') {
          e.dataset.nummer = r.nummer;
          e.dataset.name = 'schild';
          e.replaceChildren(r.nummer, r.name ? el('small', { text: r.name }) : '');
        }
        e.classList.add('schild');
        e.style.transform = `translate(${p.x}px, ${p.y}px) translate(-50%, -50%)`;
        e.hidden = false;
        n++;
      }
    } else if (v.modus === '2d' && pxm > 5 && z.filter.raeume) {
      const mitName = pxm > 16;
      const h = v.hoehe(z.aktivGeschoss);
      for (const r of z.raeume) {
        if (r.geschoss_id !== z.aktivGeschoss) continue;
        const p = v.projiziere(r.x, r.y, h);
        if (!p || p.x < -60 || p.y < -20 || p.x > v.breite + 60 || p.y > v.hoehePx + 20) continue;
        if (n >= 400) break;
        let e = this.raumPool[n];
        if (!e) { e = el('div', { class: 'raum-label' }); this.raumPool.push(e); this.raumEbene.append(e); }
        e.classList.remove('schild');
        if (e.dataset.nummer !== r.nummer || e.dataset.name !== String(mitName)) {
          e.dataset.nummer = r.nummer;
          e.dataset.name = String(mitName);
          e.replaceChildren(r.nummer, mitName && r.name ? el('small', { text: r.name }) : '');
        }
        e.style.transform = `translate(${p.x}px, ${p.y}px) translate(-50%, -50%)`;
        e.hidden = false;
        n++;
      }
    }
    for (let i = n; i < this.raumPool.length; i++) if (!this.raumPool[i].hidden) this.raumPool[i].hidden = true;
  }

  // Türnummern aus dem Plan: nur in 2D und erst bei stärkerem Zoom (liegen dicht)
  _tueren(pxm) {
    const v = this.viewer, z = this.z;
    let n = 0;
    if (v.modus === '2d' && pxm > 22 && z.filter.tueren) {
      const h = v.hoehe(z.aktivGeschoss);
      for (const t of z.tueren) {
        if (t.geschoss_id !== z.aktivGeschoss) continue;
        const p = v.projiziere(t.x, t.y, h);
        if (!p || p.x < -40 || p.y < -20 || p.x > v.breite + 40 || p.y > v.hoehePx + 20) continue;
        if (n >= 400) break;
        let e = this.tuerPool[n];
        if (!e) { e = el('div', { class: 'tuer-label' }); this.tuerPool.push(e); this.raumEbene.append(e); }
        if (e.dataset.id !== String(t.id)) { e.dataset.id = String(t.id); e.textContent = t.nummer; }
        e.classList.toggle('gewaehlt', z.tuerAuswahl === t.id);
        e.style.transform = `translate(${p.x}px, ${p.y}px) translate(-50%, -100%)`;
        e.hidden = false;
        n++;
      }
    }
    for (let i = n; i < this.tuerPool.length; i++) if (!this.tuerPool[i].hidden) this.tuerPool[i].hidden = true;
  }

  // Elektrogeräte aus den TGA-Plänen: hervorgehobene (Stromkreis, Verteiler) immer auf allen sichtbaren
  // Geschossen, die übrigen nur im gewählten Geschoss und erst beim Hineinzoomen – wie die Plan-Ebene geschaltet
  _geraete(pxm) {
    const v = this.viewer, z = this.z;
    const hervor = z.geraeteHervor;
    const dreiD = v.modus === '3d';
    this.geraetPos.clear();
    let n = 0;
    const zeige = (g, klasse) => {
      const p = v.projiziere(g.x, g.y, v.bodenHoehe(g.geschoss_id, g.x, g.y) + (dreiD ? (g.z ?? HOEHE_PLAN) : 0));
      if (!p || p.x < -20 || p.y < -20 || p.x > v.breite + 20 || p.y > v.hoehePx + 20) return;
      let e = this.geraetPool[n];
      if (!e) { e = el('div', { class: 'geraet', role: 'button' }); this.geraetPool.push(e); this.raumEbene.append(e); }
      if (e.dataset.id !== String(g.id)) {
        e.dataset.id = String(g.id);
        e.title = [g.name, g.stromkreis].filter(Boolean).join(' · ');
        e.style.setProperty('--farbe', z.geraeteFarben[g.ebene] || '#5f6368');
      }
      e.className = `geraet${klasse}${z.geraetAuswahl === g.id ? ' gewaehlt' : ''}`;
      e.style.transform = `translate(${p.x}px, ${p.y}px) translate(-50%, -50%)`;
      e.hidden = false;
      if (klasse === ' hervor') this.geraetPos.set(g.id, p);
      n++;
    };
    if (hervor) {
      for (const g of hervor.liste) {
        if (n >= MAX_HERVOR) break;
        if (v.istSichtbar(g.geschoss_id)) zeige(g, ' hervor');
      }
    }
    const liste = z.begehung ? null : z.geraete.get(z.aktivGeschoss)?.liste;
    if (z.begehung && v.zeigtLeitungen(z.aktivGeschoss)) {
      // Begehung: Geräte in der Nähe ohne Wand dazwischen (begehung.js), unabhängig vom Zoom
      for (const g of z.begehung.sicht.geraete) {
        if (hervor?.ids.has(g.id) || !z.ebeneAn(g.ebene)) continue;
        zeige(g, hervor ? ' blass' : '');
      }
    }
    if (liste && v.zeigtLeitungen(z.aktivGeschoss)) {
      const alle = pxm >= GERAET_PX;
      for (const g of liste) {
        if (n >= MAX_GERAETE + (hervor ? MAX_HERVOR : 0)) break;
        if (hervor?.ids.has(g.id)) continue;
        if (!alle && z.geraetAuswahl !== g.id) continue;
        if (!z.ebeneAn(g.ebene)) continue;
        zeige(g, hervor ? ' blass' : '');
      }
    }
    for (let i = n; i < this.geraetPool.length; i++) if (!this.geraetPool[i].hidden) this.geraetPool[i].hidden = true;
  }

  _linien(positionen) {
    const z = this.z, v = this.viewer;
    const neu = [];
    // Stromkreis: Linie vom Verteiler zu jedem Gerät (über alle sichtbaren Geschosse)
    const hv = z.geraeteHervor;
    if (hv?.linien && hv.uv != null) {
      const a = this._punkt(hv.uv, positionen);
      if (a) {
        let k = 0;
        for (const [, p] of this.geraetPos) {
          if (k++ >= MAX_KREISLINIEN) break;
          neu.push(linie(a, p, 'stromkreis'));
        }
      }
    }
    if (z.kette) {
      for (const [von, zu] of z.kette.kanten) {
        const a = this._punkt(von, positionen), b = this._punkt(zu, positionen);
        if (a && b) neu.push(...pfeil(a, b, 'kette'));
      }
    }
    // Anlage „im Plan zeigen“: alle Verbindungen ihrer Bauteile, Pfeil = Fließrichtung
    // (nicht bei Netz- und Zählerbereichen – dort zeigen die Linien den Weg, Pfeile wären ein Fächer)
    // Zusammenhänge eines Bauteils: nur diese Linien (gelten, solange dieselbe Hervorhebung steht)
    const bezuege = z.bezuege?.zu === z.hervorgehoben ? z.bezuege : null;
    if (z.hervorgehoben && bezuege && !z.kette) {
      for (const [von, zu, gerichtet] of bezuege.kanten) {
        const a = this._punkt(von, positionen), b = this._punkt(zu, positionen);
        if (a && b) neu.push(...pfeil(a, b, 'zusammenhang', gerichtet));
      }
    } else if (z.hervorgehoben && !z.kette && !z.netz && !z.zaehler) {
      for (const v of z.verknuepfungen || []) {
        if (!z.hervorgehoben.has(v.von_id) && !z.hervorgehoben.has(v.zu_id)) continue;
        const a = this._punkt(v.von_id, positionen), b = this._punkt(v.zu_id, positionen);
        if (a && b) neu.push(...pfeil(a, b, v.art === 'versorgt' ? 'fluss' : 'bezug', v.art !== 'siehe_auch'));
      }
    }
    const mess = z.aktion && z.aktion.art === 'messen' ? z.aktion.punkte : null;
    if (mess && mess.length) {
      const h = v.hoehe(z.aktivGeschoss);
      const pp = mess.map((p) => v.projiziere(p.x, p.y, h)).filter(Boolean);
      for (const p of pp) neu.push(kreis(p));
      if (pp.length === 2) {
        neu.push(linie(pp[0], pp[1], 'mess'));
        const d = Math.hypot(mess[1].x - mess[0].x, mess[1].y - mess[0].y);
        const t = document.createElementNS(SVG, 'text');
        t.setAttribute('x', (pp[0].x + pp[1].x) / 2 + 8);
        t.setAttribute('y', (pp[0].y + pp[1].y) / 2 - 8);
        t.textContent = `${d.toLocaleString('de-DE', { maximumFractionDigits: 2 })} m`;
        neu.push(t);
      }
    }
    if (z.vorschau) {
      const p = v.projiziere(z.vorschau.x, z.vorschau.y, v.bodenHoehe(z.vorschau.geschoss_id, z.vorschau.x, z.vorschau.y));
      if (p) {
        const c = kreis(p);
        c.setAttribute('r', 10);
        c.setAttribute('class', 'vorschau');
        neu.push(c);
      }
    }
    this.linien.replaceChildren(...neu);
  }

  // Bildschirmpunkt eines Bauteils – auch wenn sein Pin gerade ausgeblendet ist
  // (außerhalb des Bildes), aber nur auf sichtbaren Geschossen
  _punkt(id, positionen) {
    if (positionen.has(id)) return positionen.get(id);
    const b = this.z.bauteile.get(id) || this.z.kette?.knoten.find((x) => x.id === id);
    if (!b || !this.viewer.istSichtbar(b.geschoss_id)) return null;
    return this.viewer.projiziere(b.x, b.y, this.weltHoehe(b));
  }
}

function linie(a, b, klasse) {
  const l = document.createElementNS(SVG, 'line');
  l.setAttribute('x1', a.x); l.setAttribute('y1', a.y);
  l.setAttribute('x2', b.x); l.setAttribute('y2', b.y);
  if (klasse) l.setAttribute('class', klasse);
  return l;
}

// Linie mit Pfeilspitze in der Mitte (Richtung a -> b)
function pfeil(a, b, klasse, mitSpitze = true) {
  const teile = [linie(a, b, klasse)];
  const dx = b.x - a.x, dy = b.y - a.y, l = Math.hypot(dx, dy);
  if (!mitSpitze || l < 28) return teile;
  const ux = dx / l, uy = dy / l, s = 9;
  const mx = a.x + dx * 0.55, my = a.y + dy * 0.55;
  const spitze = document.createElementNS(SVG, 'polygon');
  spitze.setAttribute('points', [
    [mx + ux * s, my + uy * s],
    [mx - ux * s - uy * s * 0.8, my - uy * s + ux * s * 0.8],
    [mx - ux * s + uy * s * 0.8, my - uy * s - ux * s * 0.8],
  ].map((q) => q.map((n) => n.toFixed(1)).join(',')).join(' '));
  spitze.setAttribute('class', klasse);
  teile.push(spitze);
  return teile;
}

function kreis(p) {
  const c = document.createElementNS(SVG, 'circle');
  c.setAttribute('cx', p.x); c.setAttribute('cy', p.y); c.setAttribute('r', 4);
  return c;
}
