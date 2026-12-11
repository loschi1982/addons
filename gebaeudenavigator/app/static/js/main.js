// main.js – Einstieg: Zustand, Szene laden, Bedienung verdrahten.

import * as api from './api.js';
import { el, setze, $, toast, fehler, istHandy, speicher } from './dom.js';
import { ladeAnsicht } from './geometrie.js';
import { Viewer, NETZ_STIL } from './viewer.js';
import { Overlay } from './overlay.js';
import { Panel } from './panel.js';
import { oeffneScanner, kennungAusText } from './scanner.js';
import { oeffneVerwaltung } from './verwaltung.js';
import { anlagenBaum } from './anlagen.js';
import { oeffneSchema } from './schema.js';
import { kurzEm } from './em.js';

// --- Zustand ------------------------------------------------------------------

const STAPEL = ['einzeln', 'darunter', 'alle', 'eigene'];   // Geschosse in 3D
const SPREIZUNG_MAX = 30;                                     // m je Geschoss
const GEWERK = {
  'tga-san': 'Sanitär', 'tga-hzg': 'Heizung', 'tga-klt': 'Kälte', 'tga-rlt': 'RLT',
  'tga-elt': 'Elektro', 'tga-hls': 'Heizung/Lüftung/Sanitär',
};

const z = {
  info: null,
  gebaeude: null,
  alleGebaeude: [],
  geschosse: [],
  typen: new Map(),
  anlagen: new Map(),
  bauteile: new Map(),
  raeume: [],
  tueren: [],
  verknuepfungen: [],        // [{id, von_id, zu_id, art, notiz}] – Schema und Linien im Plan
  aktivGeschoss: null,
  ebenen: ladeEbenen(),      // 3D: {stapel, ausgeblendet:Set, spreizung}
  leitungen: ladeLeitungsFilter(),   // TGA-Leitungen: {an, aus:Set(Medium)}
  leitungenLaden: 0,         // laufende Ladevorgänge (Hinweis im Fenster)
  auswahl: null,
  tuerAuswahl: null,
  deepLink: null,
  kette: null,
  hervorgehoben: null,       // Set der Bauteil-ids einer Anlage („im Plan zeigen“) bzw. eines Netzbereichs
  netz: null,                // gezeigter Netzbereich (Antwort von /api/netz/bereich)
  zaehler: null,             // gezeigte Zählerbereiche (Antwort von /api/netz/zaehler)
  em: null,                  // Kennzahlen aus dem Energiemanager (/api/em/werte), je Gebäude
  aktion: null,              // {art: 'setzen'|'verschieben'|'verknuepfen'|'messen', …}
  vorschau: null,
  filter: { typen: new Set(), ausserBetrieb: true, raeume: speicher('zeige_raeume') !== '0', tueren: speicher('zeige_tueren') !== '0' },
  geschossNachId(id) { return this.geschosse.find((g) => g.id === id); },
  filterOk(b) {
    if (this.filter.typen.has(b.typ_id)) return false;
    if (!this.filter.ausserBetrieb && b.status === 'ausser_betrieb') return false;
    return true;
  },
};

const viewer = new Viewer($('#leinwand'), () => overlay?.aktualisiere());
let overlay = null;

// --- App-Funktionen (vom Panel und der Verwaltung genutzt) -------------------

const app = {
  z,
  viewer,

  async ladeSzene({ einpassen = false } = {}) {
    let s;
    try {
      s = await api.get(`/api/szene${api.qs({ gebaeude_id: z.gebaeude?.id })}`);
    } catch (e) {
      // gemerktes Gebäude gibt es nicht mehr → das erste
      if (e.status !== 404 || !z.gebaeude) throw e;
      z.gebaeude = null;
      s = await api.get('/api/szene');
    }
    z.gebaeude = s.gebaeude;
    speicher('gebaeude', String(s.gebaeude.id));
    z.alleGebaeude = s.alle_gebaeude;
    z.geschosse = s.geschosse;
    z.typen = new Map(s.typen.map((t) => [t.id, t]));
    z.anlagen = new Map(s.anlagen.map((a) => [a.id, a]));
    z.bauteile = new Map(s.bauteile.map((b) => [b.id, b]));
    z.raeume = s.raeume;
    z.tueren = s.tueren || [];
    z.verknuepfungen = s.verknuepfungen || [];
    $('#geb-name').textContent = z.gebaeude.name;
    $('#geb-kurz').textContent = z.gebaeude.kurz;
    $('#btn-gebaeude').title = `${z.gebaeude.name} – Gebäude wechseln`;
    document.title = `Gebäudenavigator – ${z.gebaeude.name}`;
    if (!z.geschossNachId(z.aktivGeschoss)) {
      const gemerkt = Number(speicher(`geschoss_${z.gebaeude.id}`) ?? speicher('geschoss'));
      z.aktivGeschoss = z.geschossNachId(gemerkt) ? gemerkt
        : (z.geschosse.find((g) => g.hoehe_m === 0) || z.geschosse[0])?.id ?? null;
    }
    viewer.setzeGeschosse(z.geschosse);
    viewer.setzeAktiv(z.aktivGeschoss);
    zeichneGeschossWahl();
    zeigeLeer();
    overlay.baueMarker();
    $('#btn-leitungen').hidden = !z.geschosse.some((g) => g.tga?.length);
    if ($('#btn-leitungen').hidden) zeigeLeitungsFenster(false);
    await ladePlaene();
    if (einpassen) viewer.einpassen();
    await ladeLeitungen();
  },

  // Anderes Gebäude: alles vom alten vergessen, Szene neu laden und einpassen
  async wechsleGebaeude(id) {
    if (id === z.gebaeude?.id) return;
    app.auswahlAufheben();
    app.netzAus();
    panel.verstecke();
    z.gebaeude = { id };
    z.aktivGeschoss = null;
    z.em = null;
    $('#suche').value = '';
    await app.ladeSzene({ einpassen: true });
    toast(`Gebäude: ${z.gebaeude.name}`);
  },

  oeffneVerwaltung(reiter) { oeffneVerwaltung(app, reiter); },

  async suche(q) {
    if (!q) return;
    try {
      const erg = await api.get(`/api/suche${api.qs({ q, gebaeude_id: z.gebaeude.id })}`);
      const gross = q.trim().toUpperCase();
      if (erg.bauteile.length && erg.bauteile[0].kennung === gross) app.zeigeBauteil(erg.bauteile[0].id);
      // Türnummern können Kleinbuchstaben haben (EPH: A-07-59a-01)
      else if (erg.tueren?.length && erg.tueren[0].nummer.toUpperCase() === gross && !erg.bauteile.length) app.zeigeTuer(erg.tueren[0].id);
      // genaue Kennung eines anderen Gebäudes (EP-0042 in der Laeiszhalle gesucht) → hin
      else if (!erg.bauteile.length && erg.andere_gebaeude?.length && /^[A-Z0-9]+-\d+$/.test(gross)) app.zeigeKennung(gross);
      else panel.zeigeTreffer(erg, q);
    } catch (e) { fehler(e); }
  },

  // Suchtreffer aus einem anderen Gebäude: wechseln und dort dieselbe Suche zeigen
  async sucheIn(gebaeudeId, q) {
    try { await app.wechsleGebaeude(gebaeudeId); } catch (e) { fehler(e); return; }
    $('#suche').value = q;
    await app.suche(q);
  },

  waehleGeschoss(id, { einpassen = false } = {}) {
    z.aktivGeschoss = id;
    speicher(`geschoss_${z.gebaeude.id}`, String(id));
    viewer.setzeAktiv(id);
    zeichneGeschossWahl();
    zeichneEbenen();
    zeigeLeer();
    if (einpassen) viewer.einpassen();
    overlay.aktualisiere();
    ladeLeitungen();
  },

  async zeigeBauteil(id, { fliegen = true } = {}) {
    let b = z.bauteile.get(id);
    if (!b) {
      try { b = await api.get(`/api/bauteile/${id}`); } catch (e) { fehler(e); return; }
      if (b.gebaeude_id !== z.gebaeude.id) {
        try { await app.wechsleGebaeude(b.gebaeude_id); } catch (e) { fehler(e); return; }
        b = z.bauteile.get(id) || b;
      }
    }
    if (b.geschoss_id !== z.aktivGeschoss) app.waehleGeschoss(b.geschoss_id);
    z.auswahl = id;
    if (fliegen) viewer.fliegeZu(b.x, b.y, viewer.hoehe(b.geschoss_id) + (b.z || 0));
    overlay.aktualisiere();
    setTimeout(() => overlay.pulsiere(id), fliegen ? 500 : 0);
    panel.zeigeBauteil(id);
  },

  async zeigeKennung(k) {
    try {
      const b = await api.get(`/api/bauteile/kennung/${encodeURIComponent(k)}`);
      // Etikett eines anderen Gebäudes: dorthin wechseln
      if (b.gebaeude_id !== z.gebaeude.id) await app.wechsleGebaeude(b.gebaeude_id);
      app.zeigeBauteil(b.id);
    } catch (e) {
      if (e.status === 404 && e.daten?.vorrat) {
        if (e.daten.gebaeude_id && e.daten.gebaeude_id !== z.gebaeude.id) {
          try { await app.wechsleGebaeude(e.daten.gebaeude_id); } catch (e2) { fehler(e2); return; }
        }
        if (z.info.darf_bearbeiten) {
          app.starteSetzen({ kennung: k });
        } else {
          toast(`Etikett ${k} ist noch keinem Bauteil zugeordnet.`, 'fehler');
        }
      } else fehler(e);
    }
  },

  zeigeRaum(nummer, geschossId) {
    const gid = geschossId ?? z.aktivGeschoss;
    const raum = z.raeume.find((r) => r.nummer === nummer && r.geschoss_id === gid)
      || z.raeume.find((r) => r.nummer === nummer);
    if (!raum) { toast(`Raum ${nummer} nicht gefunden.`, 'fehler'); return; }
    if (raum.geschoss_id !== z.aktivGeschoss) app.waehleGeschoss(raum.geschoss_id);
    viewer.fliegeZu(raum.x, raum.y, viewer.hoehe(raum.geschoss_id), { naheM: 25 });
    panel.zeigeRaum(raum);
  },

  zeigeTuer(id, { fliegen = true } = {}) {
    const t = z.tueren.find((x) => x.id === id);
    if (!t) return;
    if (t.geschoss_id !== z.aktivGeschoss) app.waehleGeschoss(t.geschoss_id);
    z.auswahl = null;
    z.tuerAuswahl = id;
    if (fliegen) viewer.fliegeZu(t.x, t.y, viewer.hoehe(t.geschoss_id), { naheM: 12 });
    overlay.aktualisiere();
    panel.zeigeTuer(t);
  },

  // Tür aus dem Plan als Bauteil anlegen (Kennung = Türnummer, Position = Türnummer im Plan)
  uebernehmeTuer(t) {
    const typ = [...z.typen.values()].find((x) => x.schluessel === 'tuer');
    z.vorschau = { x: t.x, y: t.y, geschoss_id: t.geschoss_id };
    overlay.aktualisiere();
    panel.formular(null, {
      kennung: t.nummer, name: `Tür ${t.nummer}`, typ_id: typ?.id, geschoss_id: t.geschoss_id,
      x: round(t.x), y: round(t.y), raum: app.raumFuerTuer(t)?.nummer || '',
    });
  },

  naechsterRaum: (gid, x, y, maxM) => naechsterRaum(gid, x, y, maxM),

  // Raum einer Tür: zuerst aus der Türnummer (T-EG-208.1 -> EG-208.1 / EG-208;
  // Türen schreiben „1OG“, Räume „1.OG“), sonst der nächste Raumstempel
  raumFuerTuer(t) {
    const m = /^T-([A-Z0-9.]+)-(.+)$/.exec(t.nummer);
    if (m) {
      const kurz = m[1].replaceAll('.', '');
      const teile = m[2].split('.');
      const imGeschoss = z.raeume.filter((r) => r.geschoss_id === t.geschoss_id);
      // T-EG-208.1 → EG-208.1, EG-208; T-EG-106A → EG-106A, EG-106
      const kandidaten = [];
      for (let n = teile.length; n >= 1; n--) {
        const nr = teile.slice(0, n).join('.');
        kandidaten.push(nr);
        if (/\d[A-Z]$/.test(nr)) kandidaten.push(nr.slice(0, -1));
      }
      for (const nr of kandidaten) {
        const r = imGeschoss.find((x) => {
          const i = x.nummer.lastIndexOf('-');
          return x.nummer.slice(0, i).replaceAll('.', '') === kurz && x.nummer.slice(i + 1) === nr;
        });
        if (r) return r;
      }
    } else {
      // Elbphilharmonie: Raumnummer + laufende Türnummer (A-07-59a-01 → A-07-59a)
      const i = t.nummer.lastIndexOf('-');
      const r = i > 0 && z.raeume.find((x) => x.geschoss_id === t.geschoss_id && x.nummer === t.nummer.slice(0, i));
      if (r) return r;
    }
    return naechsterRaum(t.geschoss_id, t.x, t.y, 8);
  },

  auswahlAufheben() {
    z.auswahl = null;
    z.tuerAuswahl = null;
    z.kette = null;
    z.hervorgehoben = null;
    if (z.netz) app.netzAus();
    app.beendeAktion();
    overlay.aktualisiere();
  },

  bauteilAktualisiert(b) {
    const kurz = { id: b.id, kennung: b.kennung, name: b.name, typ_id: b.typ_id, anlage_id: b.anlage_id,
      geschoss_id: b.geschoss_id, x: b.x, y: b.y, z: b.z, raum: b.raum, status: b.status };
    if (b.status === 'entfernt') z.bauteile.delete(b.id); else z.bauteile.set(b.id, kurz);
    z.auswahl = b.id;
    z.vorschau = null;
    if (b.geschoss_id !== z.aktivGeschoss) app.waehleGeschoss(b.geschoss_id);
    overlay.baueMarker();
    zeichneGeschossWahl();
  },

  bauteilEntfernt(id) {
    z.bauteile.delete(id);
    overlay.baueMarker();
  },

  setzeKette(k) {
    z.kette = k;
    overlay.aktualisiere();
  },

  // --- Anlagen ---------------------------------------------------------------

  anlagenBaum: () => anlagenBaum(z.anlagen),

  async ladeVerknuepfungen() {
    try {
      z.verknuepfungen = await api.get(`/api/verknuepfungen${api.qs({ gebaeude_id: z.gebaeude.id })}`);
    } catch (e) { fehler(e); }
    overlay.aktualisiere();
  },

  oeffneSchema(anlageId) { oeffneSchema(app, anlageId); },

  // Strang verbinden: Bauteile in Fließrichtung antippen, je zwei nacheinander
  // getippte werden mit „versorgt“ verbunden. „Neuer Abzweig“ beginnt neu.
  starteStrang(anlageId) {
    app.zeigeAnlageImPlan(anlageId, { stillBeiLeer: true });
    if (istHandy()) panel.verstecke();
    setzeAktion({ art: 'strang', anlageId, folge: [], neu: [] });
    strangHinweis();
  },

  async strangTipp(id) {
    const a = z.aktion;
    const letzter = a.folge.at(-1);
    if (letzter === id || a.laeuft) return;
    a.laeuft = true;
    try {
      if (letzter != null) {
        try {
          const r = await api.post('/api/verknuepfungen', { von_id: letzter, zu_id: id, art: 'versorgt' });
          a.neu.push({ id: r.id, zu: id });
        } catch (e) {
          if (e.status !== 409) { fehler(e); return; }     // gibt es schon: einfach weiter
          a.neu.push({ id: null, zu: id });
        }
        await app.ladeVerknuepfungen();
      }
      a.folge.push(id);
      z.hervorgehoben?.add(id);
      z.auswahl = id;
      strangHinweis();
      overlay.aktualisiere();
    } finally { a.laeuft = false; }
  },

  async strangZurueck() {
    const a = z.aktion;
    if (!a?.folge.length) return;
    const weg = a.folge.pop();
    const k = a.neu.at(-1);
    if (k && k.zu === weg && a.folge.length) {
      a.neu.pop();
      if (k.id) {
        try { await api.del(`/api/verknuepfungen/${k.id}`); } catch (e) { fehler(e); }
        await app.ladeVerknuepfungen();
      }
    }
    z.auswahl = a.folge.at(-1) ?? null;
    strangHinweis();
    overlay.aktualisiere();
  },

  async ladeAnlagen() {
    const liste = await api.get(`/api/anlagen${api.qs({ gebaeude_id: z.gebaeude.id })}`);
    z.anlagen = new Map(liste.map((a) => [a.id, a]));
  },

  zeigeAnlagen() { panel.zeigeAnlagen(); },

  zeigeAnlage(id) {
    if (!z.anlagen.has(id)) { toast('Anlage nicht gefunden.', 'fehler'); return; }
    panel.zeigeAnlage(id);
  },

  // Alle Bauteile der Anlage samt Teilanlagen hervorheben und ins Bild holen
  zeigeAnlageImPlan(id, { stillBeiLeer = false } = {}) {
    const ids = anlagenBaum(z.anlagen).nachkommen(id);
    const liste = [...z.bauteile.values()].filter((b) => ids.has(b.anlage_id));
    z.kette = null;
    z.auswahl = null;
    z.hervorgehoben = new Set(liste.map((b) => b.id));
    $('#overlay-linien').style.setProperty('--anlage', z.anlagen.get(id)?.farbe || '#1b5e7b');
    if (!liste.length) {
      if (!stillBeiLeer) toast('Dieser Anlage sind noch keine Bauteile zugeordnet.');
      overlay.aktualisiere();
      return;
    }
    const geschosse = [...new Set(liste.map((b) => b.geschoss_id))];
    if (geschosse.length > 1) {
      // über mehrere Geschosse: 3D mit genau diesen Geschossen (sonst verdecken die übrigen alles)
      setzeModus('3d');
      if (!geschosse.includes(z.aktivGeschoss)) {
        const index = (id) => z.geschosse.findIndex((g) => g.id === id);
        app.waehleGeschoss(geschosse.reduce((a, b) => (index(b) > index(a) ? b : a)));
      }
      setzeEbenen({ stapel: 'eigene', ausgeblendet: new Set(z.geschosse.map((g) => g.id).filter((g) => !geschosse.includes(g))) });
    } else if (geschosse[0] !== z.aktivGeschoss) {
      app.waehleGeschoss(geschosse[0]);
    }
    const xs = liste.map((b) => b.x), ys = liste.map((b) => b.y);
    const hs = liste.map((b) => viewer.hoehe(b.geschoss_id) + (b.z || 0));
    const mitte = (w) => (Math.min(...w) + Math.max(...w)) / 2;
    const spanne = (w) => Math.max(...w) - Math.min(...w);
    const naheM = Math.max(spanne(xs), spanne(ys), spanne(hs)) * 1.2 + 12;
    viewer.fliegeZu(mitte(xs), mitte(ys), mitte(hs), { naheM, exakt: true });
    overlay.aktualisiere();
  },

  // --- Netzbereich (Leitungsnetz aus den TGA-Plänen) --------------------------

  netzLegende: (e) => netzLegende(e),

  ladeNetzBereich(bauteilId, { medium = null, richtung = 'auto' } = {}) {
    return api.get(`/api/netz/bereich${api.qs({ gebaeude_id: z.gebaeude.id, bauteil_id: bauteilId, medium, richtung })}`);
  },

  // Bereich als eigene Ebene zeigen: Linien über alle Geschosse, Bauteile hervorgehoben,
  // über mehrere Geschosse in 3D nur diese Geschosse, Kamera auf den ganzen Bereich
  zeigeNetzBereich(e, { fliegen = true } = {}) {
    z.netz = e;
    z.zaehler = null;
    z.kette = null;
    const geo = new Map(Object.entries(e.geometrie).map(([gid, arten]) => [Number(gid),
      Object.fromEntries(Object.entries(arten).map(([art, b64]) => [art, f32(b64)]))]));
    viewer.setzeNetz(geo);
    viewer.setzeNetzAn(true);
    z.hervorgehoben = new Set(e.geschosse.flatMap((g) => g.bauteile));
    $('#overlay-linien').style.setProperty('--anlage', NETZ_STIL.verbunden.farbe);
    const geschosse = e.geschosse.map((g) => g.geschoss_id);
    if (fliegen && geschosse.length) {
      if (geschosse.length > 1) {
        setzeModus('3d');
        if (!geschosse.includes(z.aktivGeschoss)) {
          app.waehleGeschoss(geschosse.includes(e.bauteil.geschoss_id) ? e.bauteil.geschoss_id : geschosse[0]);
        }
        setzeEbenen({ stapel: 'eigene', ausgeblendet: new Set(z.geschosse.map((g) => g.id).filter((g) => !geschosse.includes(g))) });
      } else if (geschosse[0] !== z.aktivGeschoss) {
        app.waehleGeschoss(geschosse[0]);
      }
      if (e.box) {
        const hs = geschosse.map((g) => viewer.hoehe(g));
        const unten = Math.min(...hs), oben = Math.max(...hs) + 3;
        const naheM = Math.max(e.box[2] - e.box[0], e.box[3] - e.box[1], viewer.modus === '3d' ? oben - unten : 0) * 1.15 + 8;
        viewer.fliegeZu((e.box[0] + e.box[2]) / 2, (e.box[1] + e.box[3]) / 2, (unten + oben) / 2, { naheM, exakt: true });
      }
    }
    zeichneLeitungen();
    overlay.aktualisiere();
  },

  netzAus() {
    if (!z.netz && !z.zaehler) return;
    z.netz = null;
    z.zaehler = null;
    z.hervorgehoben = null;
    viewer.setzeNetz(null);
    zeichneLeitungen();
    overlay.aktualisiere();
  },

  // --- Zählerbereiche (je Zähler die Leitungen bis zum nächsten Zähler) -------------

  ladeZaehler(medium = null, bauteilId = null) {
    return api.get(`/api/netz/zaehler${api.qs({ gebaeude_id: z.gebaeude.id, medium, bauteil_id: bauteilId })}`);
  },

  // Aus der Zähler-Karte: Zählerbereiche seines Mediums, dieser Zähler hervorgehoben
  async zeigeZaehlerVon(bauteilId) {
    try {
      const d = await app.ladeZaehler(null, bauteilId);
      if (d.zustand) { toast('Das Leitungsnetz wird noch berechnet – bitte gleich noch einmal.'); return; }
      app.zeigeZaehlerBereiche(d);
      const x = d.zaehler.find((k) => k.bauteil_id === bauteilId);
      panel.zeigeZaehler(d, x?.index ?? null);
      if (x) viewer.hebeZaehlerHervor(x.index);
    } catch (e) { fehler(e); }
  },

  zeigeZaehlerBereiche(d) {
    z.zaehler = d;
    z.netz = null;
    z.kette = null;
    const geo = new Map(Object.entries(d.geometrie || {}).map(([gid, g]) => [Number(gid), { seg: f32(g.seg), zaehler: u16(g.zaehler) }]));
    viewer.setzeZaehlerNetz(geo, d.zaehler.map((x) => x.farbe));
    viewer.setzeNetzAn(true);
    z.hervorgehoben = new Set(d.zaehler.map((x) => x.bauteil_id));
    zeichneLeitungen();
    overlay.aktualisiere();
  },

  hebeZaehlerHervor(index) {
    if (z.zaehler) viewer.hebeZaehlerHervor(index);
  },

  // Kennzahlen aus dem Energiemanager (alle Zähler des Gebäudes, 1 h zwischengespeichert im Add-on).
  // Fehlen Werte, holt das Add-on sie im Hintergrund (202 + Fortschritt) – hier alle 3 s nachfragen.
  // fortschritt(d) bekommt {fertig, gesamt} (Zähler), solange geladen wird.
  async ladeEmWerte({ neu = false, fortschritt = null } = {}) {
    if (!z.info?.em_konfiguriert) return null;
    const gid = z.gebaeude.id;
    if (!neu && z.em?.gebaeude_id === gid) {
      if (z.em.laden && fortschritt) { z.em.beobachter.add(fortschritt); if (z.em.stand) fortschritt(z.em.stand); }
      return z.em.laden || z.em.daten;
    }
    const em = { gebaeude_id: gid, beobachter: new Set(fortschritt ? [fortschritt] : []), stand: null };
    em.laden = (async () => {
      const ende = Date.now() + 10 * 60 * 1000;
      for (;;) {
        const d = await api.get(`/api/em/werte${api.qs({ gebaeude_id: gid })}`);
        if (d?.zustand !== 'laedt') return d;
        em.stand = d;
        for (const f of em.beobachter) { try { f(d); } catch { /* Anzeige schon weg */ } }
        if (Date.now() > ende) throw new Error('Der Energiemanager antwortet zu langsam – später noch einmal versuchen.');
        await new Promise((r) => setTimeout(r, 3000));
      }
    })().then((daten) => { if (z.em === em) z.em = { gebaeude_id: gid, daten }; return daten; })
      .catch((e) => { if (z.em === em) z.em = null; throw e; });
    z.em = em;
    return em.laden;
  },

  // EM-Zählerliste für die Auswahl im Formular (einmal je Sitzung)
  async emListe() {
    if (!z.info?.em_konfiguriert) return [];
    if (!app._emListe) app._emListe = api.get('/api/em/liste').catch(() => { app._emListe = null; return []; });
    return app._emListe;
  },

  zeigeAlle3D() {
    setzeModus('3d');
    setzeEbenen({ stapel: 'alle' });
    viewer.einpassen();
  },

  // --- Aktionen im Plan ----------------------------------------------------

  starteSetzen(vorgabe = {}) {
    if (!z.aktivGeschoss) { toast('Bitte zuerst in der Verwaltung ein Geschoss anlegen.', 'fehler'); return; }
    const anlage = z.anlagen.get(vorgabe.anlage_id);
    const text = vorgabe.kennung
      ? `Neues Etikett ${vorgabe.kennung}: Geschoss wählen und die Stelle im Plan antippen.`
      : anlage ? `Neues Bauteil für „${anlage.name}“: Geschoss wählen und die Stelle im Plan antippen.`
        : 'Tippe auf die Stelle im Plan, an der das Bauteil sitzt.';
    setzeAktion({ art: 'setzen', vorgabe }, text);
  },

  starteVerschieben(b) {
    setzeAktion({ art: 'verschieben', bauteil: b }, `Neue Position für ${b.kennung} antippen (Geschoss vorher oben wählen).`);
  },

  starteVerknuepfen(b, beiZiel) {
    setzeAktion({ art: 'verknuepfen', bauteil: b, beiZiel }, `Tippe auf das Bauteil, das mit ${b.kennung} verknüpft werden soll.`);
  },

  beendeAktion() {
    z.aktion = null;
    z.vorschau = null;
    $('#overlay').classList.remove('durchlaessig');
    $('#hinweis').hidden = true;
    $('#btn-messen').classList.remove('aktiv');
    overlay?.aktualisiere();
  },

  druckeEtiketten(kennungen, groesse) {
    const basis = qrBasis();
    const cm = groesse || Number(speicher('etikett_cm')) || 4;
    window.open(api.url(`/api/etiketten${api.qs({ kennungen: kennungen.join(','), groesse_cm: cm, basis })}`), '_blank', 'noopener');
  },

  qrBasis,
};

const panel = new Panel(app);
app.panel = panel;
overlay = new Overlay(viewer, z, {
  beiMarker: (id) => {
    if (z.aktion?.art === 'strang') { app.strangTipp(id); return; }
    if (z.aktion?.art === 'verknuepfen') {
      if (id === z.aktion.bauteil.id) return;
      z.aktion.beiZiel(id);
      return;
    }
    app.zeigeBauteil(id, { fliegen: false });
  },
  beiRaum: (nummer) => app.zeigeRaum(nummer),
  beiTuer: (id) => app.zeigeTuer(id, { fliegen: false }),
});

// --- Pläne laden ----------------------------------------------------------

async function ladePlaene() {
  const reihenfolge = [...z.geschosse].sort((a, b) => (a.id === z.aktivGeschoss ? -1 : b.id === z.aktivGeschoss ? 1 : 0));
  let ersterPlan = !viewer.hatIrgendeinPlan();
  for (const g of reihenfolge) {
    if (!g.plan?.ansicht_hash) { viewer.entfernePlan(g.id); continue; }
    if (viewer.hatPlan(g.id, g.plan.ansicht_hash)) continue;
    try {
      const daten = await ladeAnsicht(g.plan.id, g.plan.ansicht_hash);
      viewer.setzePlan(g.id, daten, g.plan.ansicht_hash);
      if (ersterPlan) { viewer.einpassen(); ersterPlan = false; }
    } catch (e) { fehler(e); }
  }
}

// --- Leitungen aus TGA-Plänen ---------------------------------------------------
//
// Geladen werden das gewählte Geschoss und – in 3D mit „alle sichtbaren Geschosse“ – jedes
// sichtbare (nur, wenn Leitungen an sind; das gewählte zuerst). Einmal geladene Geschosse
// bleiben im Viewer, bis sich ihr Plan ändert.

function ladeLeitungsFilter() {
  let aus = [];
  try { aus = JSON.parse(speicher('leitungen_aus') || '[]'); } catch { /* kaputt → leer */ }
  return {
    an: speicher('zeige_leitungen') !== '0',
    aus: new Set(Array.isArray(aus) ? aus.filter((m) => typeof m === 'string') : []),
    alle: speicher('leitungen_alle') !== '0',
  };
}

function setzeLeitungsFilter(aenderung) {
  Object.assign(z.leitungen, aenderung);
  speicher('zeige_leitungen', z.leitungen.an ? '1' : '0');
  speicher('leitungen_aus', JSON.stringify([...z.leitungen.aus]));
  speicher('leitungen_alle', z.leitungen.alle ? '1' : '0');
  viewer.setzeLeitungsFilter(z.leitungen);
  $('#btn-leitungen').classList.toggle('angepasst', z.leitungen.an);
  if (z.leitungen.an) ladeLeitungen(); else zeichneLeitungen();
}

// Geschosse, deren Leitungen gerade zu sehen sind (gewähltes zuerst)
function leitungsGeschosse() {
  return [...z.geschosse].filter((g) => viewer.zeigtLeitungen(g.id))
    .sort((a, b) => (a.id === z.aktivGeschoss ? -1 : b.id === z.aktivGeschoss ? 1 : 0));
}

let leitungenLauf = null, leitungenNochmal = false;
function ladeLeitungen() {
  // Pläne, die es nicht mehr gibt (gelöscht, neu umgewandelt), aus dem Viewer nehmen
  for (const g of z.geschosse) viewer.entferneLeitungen(g.id, new Set((g.tga || []).map((p) => p.id)));
  if (leitungenLauf) { leitungenNochmal = true; zeichneLeitungen(); return leitungenLauf; }
  const lauf = (async () => {
    await null;                                     // erst loslegen, wenn leitungenLauf gesetzt ist
    do {
      leitungenNochmal = false;
      const offen = leitungsGeschosse().flatMap((g) => (g.tga || [])
        .filter((p) => !viewer.hatLeitungen(g.id, p.id, p.ansicht_hash)).map((p) => ({ g, p })));
      if (!offen.length) break;
      z.leitungenLaden++;
      zeichneLeitungen();
      try {
        for (const { g, p } of offen) {
          if (leitungenNochmal) break;              // Auswahl hat sich geändert → neu planen
          if (!viewer.zeigtLeitungen(g.id)) continue;
          const daten = await ladeAnsicht(p.id, p.ansicht_hash);
          viewer.setzeLeitungen(g.id, p.id, daten, p.ansicht_hash);
          zeichneLeitungen();
        }
      } catch (e) { fehler(e); } finally { z.leitungenLaden--; }
    } while (leitungenNochmal);
  })();
  leitungenLauf = lauf.finally(() => {
    leitungenLauf = null;
    zeichneLeitungen();
    if (leitungenNochmal) ladeLeitungen();          // kam nach dem letzten Durchgang noch ein Wunsch
  });
  return leitungenLauf;
}

// Base64 (little-endian) -> Float32Array / Uint16Array
function bytes(b64) {
  const s = atob(b64);
  const u = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) u[i] = s.charCodeAt(i);
  return u.buffer;
}
const f32 = (b64) => new Float32Array(bytes(b64));
const u16 = (b64) => new Uint16Array(bytes(b64));

// Netzbereich im Fenster „Leitungen“: Schalter, Legende, ausblenden
function netzAbschnitt() {
  if (z.zaehler) return zaehlerAbschnitt();
  const e = z.netz;
  if (!e) return null;
  const an = el('input', { type: 'checkbox', checked: viewer.netz.an });
  an.addEventListener('change', () => viewer.setzeNetzAn(an.checked));
  const titel = { auto: 'Bereich hinter', umgekehrt: 'Bereich vor', ganz: 'Netz an' }[e.richtung] || 'Bereich an';
  return el('div', { class: 'netz-abschnitt' },
    el('label', { class: 'ebene' }, an, el('strong', { text: `${titel} ${e.bauteil.kennung}` })),
    netzLegende(e),
    el('button', { class: 'knopf', type: 'button', onclick: () => app.netzAus() }, 'Bereich ausblenden'));
}

// Zählerbereiche im Fenster „Leitungen“: Schalter, Zähler mit Farbe, Übersicht
function zaehlerAbschnitt() {
  const d = z.zaehler;
  const an = el('input', { type: 'checkbox', checked: viewer.netz.an });
  an.addEventListener('change', () => viewer.setzeNetzAn(an.checked));
  const name = d.medien.find((m) => m.medium === d.medium)?.name || d.medium;
  return el('div', { class: 'netz-abschnitt' },
    el('label', { class: 'ebene' }, an, el('strong', { text: `Zählerbereiche ${name} (${d.zaehler.length})` })),
    el('div', { class: 'ebenen-liste zaehler-legende' }, d.zaehler.filter((x) => x.teile > 1).slice(0, 12).map((x) =>
      el('div', { class: 'ebene medium' }, el('i', { class: 'farbe', style: { '--farbe': x.farbe }, 'aria-hidden': 'true' }),
        el('span', { text: `${x.kennung} ${x.em_feld ? `(${kurzEm(x.em_feld)})` : ''}`.trim() })))),
    el('div', { class: 'knoepfe' },
      el('button', { class: 'knopf', type: 'button', onclick: () => panel.zeigeZaehler(d) }, 'Übersicht'),
      el('button', { class: 'knopf', type: 'button', onclick: () => app.netzAus() }, 'Ausblenden')));
}

function netzLegende(e) {
  return el('div', { class: 'ebenen-liste' }, Object.entries(NETZ_STIL).filter(([art]) => e.summe[art]).map(([art, stil]) =>
    el('div', { class: 'ebene medium' },
      el('i', { class: `netz-linie${stil.strich ? ' gestrichelt' : ''}`, style: { '--farbe': stil.farbe }, 'aria-hidden': 'true' }),
      el('span', { text: `${stil.text} (${e.summe[art]})` }))));
}

function zeigeLeitungsFenster(an) {
  const pop = $('#leitungen');
  pop.hidden = !an;
  if (an) zeigeEbenenFenster(false);
  $('#btn-leitungen').setAttribute('aria-expanded', String(an));
  $('#btn-leitungen').classList.toggle('offen', an);
  zeichneLeitungen();
}

function zeichneLeitungen() {
  const pop = $('#leitungen');
  if (pop.hidden) return;
  const g = z.geschossNachId(z.aktivGeschoss);
  const gs = leitungsGeschosse().filter((x) => x.tga?.length);
  const plaene = gs.flatMap((x) => x.tga || []);
  const haupt = el('input', { type: 'checkbox', checked: z.leitungen.an });
  haupt.addEventListener('change', () => setzeLeitungsFilter({ an: haupt.checked }));
  const alle = el('input', { type: 'checkbox', checked: z.leitungen.alle });
  alle.addEventListener('change', () => setzeLeitungsFilter({ alle: alle.checked }));
  const mehrere = viewer.modus === '3d' && z.leitungen.alle;

  let inhalt;
  if (!plaene.length) {
    inhalt = z.leitungen.an ? el('p', { class: 'hinweistext', text: `Für ${g?.kurz || 'dieses Geschoss'} gibt es keinen TGA-Plan.` }) : null;
  } else if (!z.leitungen.an) {
    inhalt = null;
  } else if (z.leitungenLaden && !Object.keys(viewer.leitungsMedien(gs.map((x) => x.id))).length) {
    inhalt = el('p', { class: 'hinweistext', text: 'Leitungen werden geladen …' });
  } else {
    const medien = Object.entries(viewer.leitungsMedien(gs.map((x) => x.id))).sort((a, b) => b[1].segmente - a[1].segmente);
    inhalt = medien.length ? el('div', { class: 'ebenen-liste' }, medien.map(([k, m]) => {
      const cb = el('input', { type: 'checkbox', checked: !z.leitungen.aus.has(k) });
      cb.addEventListener('change', () => {
        const aus = new Set(z.leitungen.aus);
        if (cb.checked) aus.delete(k); else aus.add(k);
        setzeLeitungsFilter({ aus });
      });
      return el('label', { class: 'ebene medium' }, cb,
        el('i', { class: 'farbe', style: { '--farbe': m.farbe }, 'aria-hidden': 'true' }),
        el('span', { text: m.name }));
    })) : el('p', { class: 'hinweistext', text: 'Keine Leitungen erkannt. In der Verwaltung den TGA-Plan neu umwandeln '
      + '(vor Version 0.7 wurden Rohre nicht gelesen) oder die Layer-Rollen prüfen (Rolle „Leitung“).' });
  }

  const gewerke = [...new Set(plaene.map((p) => GEWERK[p.art] || p.art))];
  const titel = mehrere && gs.length > 1 ? `Leitungen (${gs.length} Geschosse)` : `Leitungen ${g?.kurz || ''}`.trim();
  setze(pop,
    el('div', { class: 'ebenen-kopf' },
      el('strong', { text: titel }),
      el('button', { class: 'icon klein', type: 'button', 'aria-label': 'Schließen', onclick: () => zeigeLeitungsFenster(false) }, '✕')),
    el('label', { class: 'ebene' }, haupt, el('strong', { text: 'Leitungen zeigen' })),
    el('label', { class: 'ebene', title: 'In 3D die Leitungen aller sichtbaren Geschosse zeigen (welche, steht unter „Ebenen“)' },
      alle, el('span', { text: 'In 3D alle sichtbaren Geschosse' })),
    plaene.length ? el('p', { class: 'hinweistext', text: `aus TGA-Plan: ${gewerke.join(', ')}`
      + (z.leitungenLaden ? ' – weitere Geschosse werden geladen …' : '') }) : null,
    inhalt,
    netzAbschnitt(),
    z.netz || z.zaehler ? null : zaehlerKnopf(),
  );
}

// Knopf „Zählerbereiche“ (nur, wenn es TGA-Pläne gibt)
function zaehlerKnopf() {
  if (!z.geschosse.some((g) => g.tga?.length)) return null;
  const knopf = el('button', { class: 'knopf', type: 'button', title: 'Je Zähler die Leitungen bis zum nächsten Zähler einfärben, über alle Geschosse' },
    'Zählerbereiche zeigen');
  knopf.addEventListener('click', async () => {
    knopf.disabled = true;
    try {
      const d = await app.ladeZaehler();
      if (d.zustand) { toast('Das Leitungsnetz wird noch berechnet – bitte gleich noch einmal.'); return; }
      if (!d.zaehler.length) { toast('Im Leitungsnetz hängen keine Zähler.'); return; }
      app.zeigeZaehlerBereiche(d);
      panel.zeigeZaehler(d);
      zeigeLeitungsFenster(false);          // Farben/Zähler stehen jetzt im Panel
    } catch (e) { fehler(e); } finally { knopf.disabled = false; }
  });
  return el('div', { class: 'netz-abschnitt' }, knopf);
}

// --- Oberfläche ---------------------------------------------------------------

function zeichneGeschossWahl() {
  const anzahl = new Map();
  for (const b of z.bauteile.values()) anzahl.set(b.geschoss_id, (anzahl.get(b.geschoss_id) || 0) + 1);
  setze($('#geschoss-wahl'), z.geschosse.map((g) => el('button', {
    class: 'chip' + (g.id === z.aktivGeschoss ? ' aktiv' : ''), type: 'button', role: 'tab',
    'aria-selected': String(g.id === z.aktivGeschoss), title: g.name,
    onclick: () => app.waehleGeschoss(g.id, { einpassen: viewer.modus === '2d' }),
  }, g.kurz, anzahl.get(g.id) ? el('span', { class: 'zahl', text: String(anzahl.get(g.id)) }) : null)));
}

function zeigeLeer() {
  const leer = $('#leer');
  const g = z.geschossNachId(z.aktivGeschoss);
  if (!z.geschosse.length) {
    setze(leer, el('strong', { text: 'Noch keine Geschosse angelegt.' }),
      el('span', { text: 'In der Verwaltung Geschosse anlegen und die DWG-Grundrisse hochladen.' }),
      z.info?.darf_bearbeiten ? el('button', { class: 'knopf primaer', type: 'button', onclick: () => oeffneVerwaltung(app) }, 'Zur Verwaltung') : null);
    leer.hidden = false;
  } else if (g && !g.plan && !g.laeuft) {
    setze(leer, el('strong', { text: `${g.name}: noch kein Plan.` }),
      el('span', { text: 'Bauteile lassen sich trotzdem setzen – ein Grundriss hilft aber sehr.' }));
    leer.hidden = false;
  } else {
    leer.hidden = true;
  }
}

function setzeModus(modus) {
  speicher('modus', modus);
  for (const b of document.querySelectorAll('#modus-wahl button')) b.classList.toggle('aktiv', b.dataset.modus === modus);
  $('#btn-ebenen').hidden = modus !== '3d';
  if (modus !== '3d') zeigeEbenenFenster(false);
  if (viewer.modus !== modus) viewer.setzeModus(modus);
  overlay.aktualisiere();
  ladeLeitungen();
}

// --- Ebenen in 3D: ein-/ausblenden, auseinanderziehen ------------------------

function ladeEbenen() {
  let aus = [];
  try { aus = JSON.parse(speicher('ebenen_aus') || '[]'); } catch { /* kaputt → leer */ }
  const stapel = speicher('ebenen_stapel');
  return {
    stapel: STAPEL.includes(stapel) ? stapel : 'darunter',
    ausgeblendet: new Set(Array.isArray(aus) ? aus.filter(Number.isInteger) : []),
    spreizung: Math.min(SPREIZUNG_MAX, Math.max(0, Number(speicher('ebenen_spreizung')) || 0)),
  };
}

function setzeEbenen(aenderung, { neuZeichnen = true } = {}) {
  Object.assign(z.ebenen, aenderung);
  speicher('ebenen_stapel', z.ebenen.stapel);
  speicher('ebenen_aus', JSON.stringify([...z.ebenen.ausgeblendet]));
  speicher('ebenen_spreizung', String(z.ebenen.spreizung));
  viewer.setzeEbenen(z.ebenen);
  $('#btn-ebenen').classList.toggle('angepasst', z.ebenen.stapel !== 'darunter' || z.ebenen.spreizung > 0);
  if (neuZeichnen) zeichneEbenen();
  overlay?.aktualisiere();
  ladeLeitungen();
}

function zeigeEbenenFenster(an) {
  const pop = $('#ebenen');
  pop.hidden = !an;
  if (an) zeigeLeitungsFenster(false);
  $('#btn-ebenen').setAttribute('aria-expanded', String(an));
  $('#btn-ebenen').classList.toggle('offen', an);
  zeichneEbenen();
}

function zeichneEbenen() {
  const pop = $('#ebenen');
  if (pop.hidden) return;
  const e = z.ebenen;
  const vorgabe = (wert, text, titel) => el('button', {
    type: 'button', class: e.stapel === wert ? 'aktiv' : '', title: titel,
    onclick: () => setzeEbenen({ stapel: wert }),
  }, text);

  // oben im Haus = oben in der Liste
  const zeilen = [...z.geschosse].reverse().map((g) => {
    const gewaehlt = g.id === z.aktivGeschoss;
    const cb = el('input', { type: 'checkbox', checked: viewer.istSichtbar(g.id), disabled: gewaehlt });
    cb.addEventListener('change', () => {
      // aktuellen Stand übernehmen und dieses Geschoss umschalten
      const aus = new Set(z.geschosse.filter((x) => !viewer.istSichtbar(x.id)).map((x) => x.id));
      if (cb.checked) aus.delete(g.id); else aus.add(g.id);
      setzeEbenen({ stapel: aus.size ? 'eigene' : 'alle', ausgeblendet: aus });
    });
    return el('label', { class: 'ebene' + (gewaehlt ? ' gewaehlt' : '') }, cb,
      el('strong', { text: g.kurz }), el('span', { text: gewaehlt ? 'gewählt' : g.name }));
  });

  const text = (m) => (m ? `${m} m` : 'aus');
  const wert = el('output', { text: text(e.spreizung) });
  const regler = el('input', {
    type: 'range', min: '0', max: String(SPREIZUNG_MAX), step: '1', value: String(e.spreizung),
    'aria-label': 'Geschosse auseinanderziehen (zusätzlicher Abstand je Geschoss)',
  });
  regler.addEventListener('input', () => {
    const m = Number(regler.value);
    wert.textContent = text(m);
    setzeEbenen({ spreizung: m }, { neuZeichnen: false });
  });

  setze(pop,
    el('div', { class: 'ebenen-kopf' },
      el('strong', { text: 'Geschosse in 3D' }),
      el('button', { class: 'icon klein', type: 'button', 'aria-label': 'Schließen', onclick: () => zeigeEbenenFenster(false) }, '✕')),
    el('div', { class: 'segment voll' },
      vorgabe('einzeln', 'Nur gewähltes', 'Nur das gewählte Geschoss'),
      vorgabe('darunter', 'Mit darunter', 'Gewähltes Geschoss und alle darunter – wie ein Schnitt durchs Haus'),
      vorgabe('alle', 'Alle', 'Alle Geschosse')),
    el('div', { class: 'ebenen-liste' }, zeilen),
    el('label', { class: 'ebenen-regler' },
      el('span', { text: 'Auseinanderziehen' }), regler, wert),
  );
}

function setzeAktion(aktion, text) {
  z.aktion = aktion;
  z.vorschau = null;
  // Beim Setzen/Verschieben/Messen gehen Tipps auf Pins/Raumnummern in den Plan
  // (zwei Schieber direkt nebeneinander sind normal); beim Verknüpfen nicht.
  $('#overlay').classList.toggle('durchlaessig', aktion.art !== 'verknuepfen' && aktion.art !== 'strang');
  if (text != null) zeigeHinweis(text, [['Abbrechen', () => app.beendeAktion()]]);
  overlay.aktualisiere();
}

function zeigeHinweis(text, knoepfe) {
  const h = $('#hinweis');
  setze(h, el('span', { text }), knoepfe.map(([t, f]) => el('button', { type: 'button', onclick: f }, t)));
  h.hidden = false;
}

function strangHinweis() {
  const a = z.aktion;
  if (a?.art !== 'strang') return;
  const anlage = z.anlagen.get(a.anlageId);
  const k = a.folge.map((id) => z.bauteile.get(id)?.kennung || '?');
  const text = !k.length
    ? `${anlage?.name || 'Strang'} verbinden: Bauteile in Fließrichtung antippen (z. B. Übergabe → Schieber → Verteiler).`
    : `${k.length > 4 ? '… → ' : ''}${k.slice(-4).join(' → ')} → nächstes antippen`;
  const fertig = () => {
    app.beendeAktion();
    z.auswahl = null;
    overlay.aktualisiere();
    panel.zeigeAnlage(a.anlageId);
  };
  zeigeHinweis(text, [
    ...(k.length ? [['Rückgängig', () => app.strangZurueck()], ['Neuer Abzweig', () => {
      a.folge = []; a.neu = []; z.auswahl = null; strangHinweis(); overlay.aktualisiere();
    }]] : []),
    ['Fertig', fertig],
  ]);
}

function naechsterRaum(geschossId, x, y, maxM = 12) {
  let best = null, bestD = maxM;
  for (const r of z.raeume) {
    if (r.geschoss_id !== geschossId) continue;
    const d = Math.hypot(r.x - x, r.y - y);
    if (d < bestD) { best = r; bestD = d; }
  }
  return best;
}

async function tippen(cx, cy) {
  const a = z.aktion;
  if (!a) {
    if (z.kette) app.setzeKette(null);
    return;
  }
  const p = viewer.bodenPunkt(cx, cy, z.aktivGeschoss);
  if (!p) return;
  if (a.art === 'setzen') {
    const raum = a.vorgabe.raum || naechsterRaum(z.aktivGeschoss, p.x, p.y)?.nummer || '';
    app.beendeAktion();
    z.vorschau = { x: p.x, y: p.y, geschoss_id: z.aktivGeschoss };
    overlay.aktualisiere();
    panel.formular(null, { ...a.vorgabe, geschoss_id: z.aktivGeschoss, x: round(p.x), y: round(p.y), raum });
  } else if (a.art === 'verschieben') {
    const b = a.bauteil;
    app.beendeAktion();
    try {
      const erg = await api.patch(`/api/bauteile/${b.id}`, { version: b.version, x: round(p.x), y: round(p.y), geschoss_id: z.aktivGeschoss });
      app.bauteilAktualisiert(erg);
      panel.b = erg;
      panel.render(erg);
      toast(`${b.kennung} verschoben.`);
    } catch (e) {
      if (e.status === 409) { toast('Inzwischen geändert – bitte erneut versuchen.', 'fehler'); panel.zeigeBauteil(b.id); } else fehler(e);
    }
  } else if (a.art === 'messen') {
    a.punkte = a.punkte.length >= 2 ? [p] : [...a.punkte, p];
    overlay.aktualisiere();
  }
}

const round = (v) => Math.round(v * 1000) / 1000;

function qrBasis() {
  const gemerkt = speicher('qr_basis');
  if (gemerkt) return gemerkt;
  if (z.info?.qr_basis_url) return z.info.qr_basis_url;
  try {
    if (window.top !== window && window.top.location.origin === location.origin) {
      return window.top.location.origin + window.top.location.pathname;
    }
  } catch (_) { /* fremder Ursprung */ }
  return location.origin + location.pathname;
}

// Deep-Link: ?b=LH-0042 – im HA-Panel steht der Parameter in der äußeren URL
function deepLink() {
  const quellen = [];
  try { if (window.top !== window) quellen.push(window.top.location); } catch (_) { /* fremder Ursprung */ }
  quellen.push(window.location);
  for (const ort of quellen) {
    const b = new URLSearchParams(ort.search).get('b');
    if (b) {
      z.deepLink = { quelle: ort === window.location ? 'iframe' : 'haupt-url', wert: b };
      try {
        const u = new URL(ort.href);
        u.searchParams.delete('b');
        const h = ort === window.location ? window.history : window.top.history;
        h.replaceState(h.state, '', u.pathname + u.search + u.hash);
      } catch (_) { /* nicht schlimm */ }
      return kennungAusText(b);
    }
  }
  return null;
}

// --- Verdrahtung ------------------------------------------------------------------

function verdrahte() {
  // Vom Panel verdeckten Bereich an den Viewer melden (Bauteil landet nicht unter dem Sheet)
  const panelEl = $('#panel'), buehne = $('#buehne');
  // Das Hinweisband bleibt per CSS-Variable im freien Bereich (PC: links vom Panel).
  const melde = (rechts, unten) => {
    viewer.setzeVerdeckt(rechts, unten);
    buehne.style.setProperty('--verdeckt-rechts', `${Math.max(0, Math.round(rechts))}px`);
  };
  new ResizeObserver(() => {
    if (panelEl.hidden) { melde(0, 0); return; }
    const p = panelEl.getBoundingClientRect(), b = buehne.getBoundingClientRect();
    if (p.width >= b.width * 0.9) melde(0, b.bottom - p.top);
    else melde(b.right - p.left, 0);
  }).observe(panelEl);

  let start = null;
  const leinwand = $('#leinwand');
  leinwand.addEventListener('pointerdown', (e) => { start = { x: e.clientX, y: e.clientY, t: Date.now() }; });
  leinwand.addEventListener('pointerup', (e) => {
    if (!start) return;
    const weit = Math.hypot(e.clientX - start.x, e.clientY - start.y);
    if (weit < 8 && Date.now() - start.t < 700) tippen(e.clientX, e.clientY);
    start = null;
  });

  for (const b of document.querySelectorAll('#modus-wahl button')) b.addEventListener('click', () => setzeModus(b.dataset.modus));
  $('#btn-ebenen').addEventListener('click', () => zeigeEbenenFenster($('#ebenen').hidden));
  $('#btn-leitungen').addEventListener('click', () => zeigeLeitungsFenster($('#leitungen').hidden));

  const suche = $('#suche');
  let timer = null;
  const suchen = () => app.suche(suche.value.trim());
  suche.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(suchen, 300); });
  suche.addEventListener('keydown', (e) => { if (e.key === 'Enter') { clearTimeout(timer); suchen(); suche.blur(); } });

  $('#btn-scan').addEventListener('click', () => oeffneScanner((k) => app.zeigeKennung(k)));
  $('#btn-verwaltung').addEventListener('click', () => oeffneVerwaltung(app));
  $('#btn-gebaeude').addEventListener('click', () => panel.zeigeGebaeude());
  $('#btn-messen').addEventListener('click', () => {
    if (z.aktion?.art === 'messen') { app.beendeAktion(); return; }
    setzeAktion({ art: 'messen', punkte: [] }, 'Zwei Punkte antippen – Abstand in Metern.');
    $('#btn-messen').classList.add('aktiv');
  });
  $('#btn-filter').addEventListener('click', zeigeFilter);
  $('#btn-anlagen').addEventListener('click', () => app.zeigeAnlagen());
  $('#fab-neu').addEventListener('click', () => app.starteSetzen());
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    if (!$('#ebenen').hidden) zeigeEbenenFenster(false);
    else if (!$('#leitungen').hidden) zeigeLeitungsFenster(false);
    else if (z.aktion) app.beendeAktion();
  });
}

function zeigeFilter() {
  const typen = [...z.typen.values()];
  const zeilen = typen.map((t) => {
    const cb = el('input', { type: 'checkbox', checked: !z.filter.typen.has(t.id) });
    cb.addEventListener('change', () => {
      if (cb.checked) z.filter.typen.delete(t.id); else z.filter.typen.add(t.id);
      overlay.aktualisiere();
    });
    return el('li', {}, el('label', { style: { display: 'flex', gap: '10px', alignItems: 'center', flex: '1' } }, cb,
      el('span', { class: 'typ-punkt', style: { '--farbe': t.farbe } }, t.symbol), t.name));
  });
  const ausser = el('input', { type: 'checkbox', checked: z.filter.ausserBetrieb });
  ausser.addEventListener('change', () => { z.filter.ausserBetrieb = ausser.checked; overlay.aktualisiere(); });
  const schalter = (schluessel, text) => {
    const cb = el('input', { type: 'checkbox', checked: z.filter[schluessel] });
    cb.addEventListener('change', () => {
      z.filter[schluessel] = cb.checked;
      speicher(`zeige_${schluessel}`, cb.checked ? '1' : '0');
      overlay.aktualisiere();
    });
    return el('label', { style: { display: 'flex', gap: '10px', marginTop: '8px' } }, cb, text);
  };
  panel.zeige(
    el('h2', { text: 'Filter' }),
    el('ul', { class: 'liste' }, zeilen),
    el('label', { style: { display: 'flex', gap: '10px', marginTop: '12px' } }, ausser, 'Bauteile „außer Betrieb“ zeigen'),
    el('h3', { text: 'Beschriftung im 2D-Plan' }),
    schalter('raeume', 'Raumnummern'),
    schalter('tueren', 'Türnummern (beim Hineinzoomen)'),
    el('div', { class: 'knoepfe' },
      el('button', { class: 'knopf', type: 'button', onclick: () => { z.filter.typen.clear(); zeigeFilter(); overlay.aktualisiere(); } }, 'Alle zeigen')),
  );
}

async function start() {
  verdrahte();
  try {
    z.info = await api.get('/api/info');
  } catch (e) {
    setze($('#leer'), el('strong', { text: 'Keine Verbindung zum Add-on.' }), el('span', { text: e.message }));
    $('#leer').hidden = false;
    return;
  }
  $('#fab-neu').hidden = !z.info.darf_bearbeiten;
  const modus = speicher('modus') || (istHandy() ? '2d' : '3d');
  setzeEbenen({});
  viewer.setzeLeitungsFilter(z.leitungen);
  $('#btn-leitungen').classList.toggle('angepasst', z.leitungen.an);
  setzeModus(modus);
  const gemerkt = Number(speicher('gebaeude'));
  if (gemerkt) z.gebaeude = { id: gemerkt };
  try {
    await app.ladeSzene({ einpassen: true });
  } catch (e) {
    fehler(e);
    return;
  }
  const k = deepLink();
  if (k) app.zeigeKennung(k);
}

start();
