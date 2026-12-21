// main.js – Einstieg: Zustand, Szene laden, Bedienung verdrahten.

import * as api from './api.js';
import { el, setze, $, toast, fehler, istHandy, speicher, auswahl } from './dom.js';
import { ladeAnsicht } from './geometrie.js';
import { Viewer, NETZ_STIL } from './viewer.js';
import { Overlay } from './overlay.js';
import { Panel } from './panel.js';
import { oeffneScanner, kennungAusText } from './scanner.js';
import { oeffneVerwaltung } from './verwaltung.js';
import { anlagenBaum } from './anlagen.js';
import { oeffneSchema } from './schema.js';
import { kurzEm } from './em.js';
import { zeigeZaehlerschema } from './zaehlerschema.js';
import { zeigeLastgang } from './lastgang.js';
import { zeigeAnlagenUebersicht } from './anlagennetz.js';
import { zeigeLegende, schliesseLegende } from './legende.js';
import { Huelle } from './huelle.js';
import { Begehung } from './begehung.js';

// --- Zustand ------------------------------------------------------------------

const STAPEL = ['einzeln', 'darunter', 'alle', 'eigene'];   // Geschosse in 3D
const SPREIZUNG_MAX = 30;                                     // m je Geschoss
// Ebene „Gebäude“: [Schlüssel, Text, Erklärung]
const GEBAEUDE_EBENEN = [
  ['waende', 'Wände', 'Wände in 3D und Wandschraffuren im Grundriss'],
  ['grundriss', 'Grundriss', 'Plan-Linien, Flächen und Bodenplatte des gewählten Geschosses'],
  ['details', 'Möblierung', 'Möbel, Sanitärobjekte, Sitze … (Layer-Rolle „Detail“)'],
  ['raeume', 'Raumnummern', 'Raumnummern im 2D-Plan'],
  ['tueren', 'Türnummern', 'Türnummern im 2D-Plan (beim Hineinzoomen)'],
  ['huelle', 'Außenhaut', 'Fassade und Dachfläche in 3D – Fassadenelemente lassen sich antippen'],
];
const SVG_NS = 'http://www.w3.org/2000/svg';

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
  stapel: ladeStapel(),      // 3D: {stapel, ausgeblendet:Set, spreizung}
  // ausgeschaltete Ebenen: geb:waende|grundriss|details|raeume|tueren, gew:<gewerk> (ganz),
  // bt:<gewerk> / lt:<gewerk> (nur Bauteile bzw. Leitungen; bt:* / lt:* = aller Gewerke),
  // med:<medium>, typ:<gewerk>:<typ_id> (derselbe Typ kann in mehreren Gewerken stecken)
  ebenenAus: ladeEbenenAus(),
  leitungenAlle: speicher('leitungen_alle') !== '0',   // 3D: Leitungen aller sichtbaren Geschosse
  optionen: { andereBauteile: speicher('pins_andere') === '1' },   // 3D: Pins der anderen Geschosse
  gewerke: [],               // [{schluessel, name, kg, farbe}] aus der Szene (gewerke.py)
  medienGewerk: {},          // Medium -> Gewerk
  leitungenLaden: 0,         // laufende Ladevorgänge (Hinweis im Fenster)
  auswahl: null,
  tuerAuswahl: null,
  // Elektrogeräte aus den TGA-Plänen (Plan-Objekte): je Geschoss {stand, liste}, nachgeladen wie die Leitungen
  geraete: new Map(),
  geraeteFarben: {},         // KG-Ebene -> Farbe
  geraetAuswahl: null,
  elementAuswahl: null,      // gewähltes Fassadenelement (Index in der Außenhaut)
  geraeteHervor: null,       // {titel, liste, ids:Set, uv, linien} – Stromkreis bzw. alle Geräte einer UV
  deepLink: null,
  kette: null,
  hervorgehoben: null,       // Set der Bauteil-ids einer Anlage („im Plan zeigen“) bzw. eines Netzbereichs
  bezuege: null,             // {zu: Set = hervorgehoben, kanten: [[von, zu, gerichtet]]} – Zusammenhänge eines Bauteils
  netz: null,                // gezeigter Netzbereich (Antwort von /api/netz/bereich)
  zaehler: null,             // gezeigte Zählerbereiche (Antwort von /api/netz/zaehler)
  em: null,                  // Kennzahlen aus dem Energiemanager (/api/em/werte), je Gebäude
  aktion: null,              // {art: 'setzen'|'verschieben'|'verknuepfen'|'messen', …}
  vorschau: null,
  filter: { ausserBetrieb: speicher('zeige_ausser_betrieb') !== '0', raeume: true, tueren: true },
  geschossNachId(id) { return this.geschosse.find((g) => g.id === id); },
  // Plan-Ebene (KG-Ebene eines Geräts) an? – wie die Leitungen: Gewerk und Ebene im Fenster „Ebenen“
  ebeneAn(ebene) { return leitungenAn(this.medienGewerk[ebene] || 'sonst') && !this.ebenenAus.has(`med:${ebene}`); },
  filterOk(b) {
    const g = b.gewerk || 'sonst';
    if (!bauteileAn(g) || this.ebenenAus.has(`typ:${g}:${b.typ_id}`)) return false;
    if (!this.filter.ausserBetrieb && b.status === 'ausser_betrieb') return false;
    return true;
  },
};

// Bauteile bzw. Leitungen eines Gewerks zu sehen? (Gewerk ganz, nur dieser Teil, alle Gewerke)
const bauteileAn = (g) => !['gew:' + g, 'bt:' + g, 'bt:*'].some((k) => z.ebenenAus.has(k));
// Gewerke, deren Plan-Layer Ebenen je Kostengruppe sind (keine Medien/Leitungsnetze)
const KG_GEWERKE = new Set(['elt', 'fm', 'msr']);
const leitungenAn = (g) => !['gew:' + g, 'lt:' + g, 'lt:*'].some((k) => z.ebenenAus.has(k));

const viewer = new Viewer($('#leinwand'), () => overlay?.aktualisiere());
let overlay = null;
let begehung = null;       // Begehung (begehung.js), angelegt nach Panel und Overlay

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
    z.gewerke = s.gewerke || [];
    z.medienGewerk = s.medien_gewerk || {};
    z.legenden = s.legenden || [];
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
    await ladeHuelle();
    zeichneGeschossLeiste();
    zeigeLeer();
    overlay.baueMarker();
    zeichneEbenen();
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
    schliesseLegende();
    z.gebaeude = { id };
    z.aktivGeschoss = null;
    z.em = null;
    z.geraete.clear();
    z.geraeteHervor = null;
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
      // genauer Stromkreis („01-X1A-12“) → gleich seine Geräte
      else if (erg.stromkreise?.[0]?.stromkreis === gross.replace(/\s+/g, '') && !erg.bauteile.length) app.zeigeStromkreis(erg.stromkreise[0].stromkreis);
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
    begehung?.geschossGewechselt(id);
    zeichneGeschossLeiste();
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
    if (fliegen) viewer.fliegeZu(b.x, b.y, overlay.weltHoehe(b));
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
    z.geraetAuswahl = null;
    z.tuerAuswahl = id;
    if (fliegen) viewer.fliegeZu(t.x, t.y, viewer.hoehe(t.geschoss_id), { naheM: 12 });
    overlay.aktualisiere();
    panel.zeigeTuer(t);
  },

  // --- Elektrogeräte aus dem Plan ---------------------------------------------

  async zeigeGeraet(id, { fliegen = true } = {}) {
    let d;
    try { d = await api.get(`/api/geraete/${id}`); } catch (e) { fehler(e); return; }
    if (d.gebaeude_id !== z.gebaeude.id) {
      try { await app.wechsleGebaeude(d.gebaeude_id); } catch (e) { fehler(e); return; }
    }
    if (d.geschoss_id !== z.aktivGeschoss) app.waehleGeschoss(d.geschoss_id);
    z.auswahl = null;
    z.tuerAuswahl = null;
    z.geraetAuswahl = id;
    if (fliegen) viewer.fliegeZu(d.x, d.y, viewer.bodenHoehe(d.geschoss_id, d.x, d.y) + (d.z ?? 0), { naheM: 10 });
    overlay.aktualisiere();
    panel.zeigeGeraet(d);
  },

  async zeigeStromkreis(stromkreis, { panelZeigen = true } = {}) {
    let d;
    try {
      d = await api.get(`/api/geraete/stromkreis${api.qs({ gebaeude_id: z.gebaeude.id, stromkreis })}`);
    } catch (e) { fehler(e); return; }
    if (!d.geraete.length) { toast(`Zum Stromkreis ${d.stromkreis} gibt es im Plan keine Geräte.`, 'fehler'); return; }
    app.hebeGeraeteHervor({ titel: `Stromkreis ${d.stromkreis}`, liste: d.geraete, uv: d.bauteil?.id ?? null,
      bauteile: [...d.bauteile, ...(d.versorgt || [])], linien: true });
    if (panelZeigen) panel.zeigeStromkreis(d);
  },

  async zeigeVerteilerGeraete(bauteilId) {
    let d;
    try { d = await api.get(`/api/geraete/verteiler/${bauteilId}`); } catch (e) { fehler(e); return; }
    if (!d.geraete.length) { toast('Diesem Verteiler sind im Plan keine Geräte zugeordnet.', 'fehler'); return; }
    app.hebeGeraeteHervor({ titel: `Alle Geräte an ${d.bauteil?.verteiler || d.bauteil?.kennung || 'diesem Verteiler'}`,
      liste: d.geraete, uv: bauteilId, linien: false });
    panel.zeigeVerteilerKreise(d);
  },

  // Geräte hervorheben (über alle Geschosse): UV-Pin und übernommene Bauteile kräftig, die übrigen Pins blass;
  // über mehrere Geschosse 3D mit genau diesen Geschossen, Kamera auf alle Geräte
  hebeGeraeteHervor(h) {
    z.kette = null;
    if (z.netz || z.zaehler) app.netzAus();
    z.geraeteHervor = { ...h, ids: new Set(h.liste.map((g) => g.id)) };
    z.hervorgehoben = new Set([h.uv, ...(h.bauteile || [])].filter((x) => x != null));
    $('#overlay-linien').style.setProperty('--anlage', '#d6008f');
    const uv = h.uv != null ? z.bauteile.get(h.uv) : null;
    const punkte = [...h.liste.map((g) => ({ ...g, z: g.z ?? 0 })), ...(uv ? [uv] : [])];
    const geschosse = [...new Set(punkte.map((p) => p.geschoss_id))];
    if (geschosse.length > 1) {
      setzeModus('3d');
      if (!geschosse.includes(z.aktivGeschoss)) {
        const index = (id) => z.geschosse.findIndex((g) => g.id === id);
        app.waehleGeschoss(geschosse.reduce((a, b) => (index(b) > index(a) ? b : a)));
      }
      setzeStapel({ stapel: 'eigene', ausgeblendet: new Set(z.geschosse.map((g) => g.id).filter((g) => !geschosse.includes(g))) });
    } else if (geschosse[0] !== z.aktivGeschoss) {
      app.waehleGeschoss(geschosse[0]);
    }
    const xs = punkte.map((p) => p.x), ys = punkte.map((p) => p.y);
    const hs = punkte.map((p) => viewer.bodenHoehe(p.geschoss_id, p.x, p.y) + (p.z || 0));
    const mitte = (w) => (Math.min(...w) + Math.max(...w)) / 2;
    const spanne = (w) => Math.max(...w) - Math.min(...w);
    viewer.fliegeZu(mitte(xs), mitte(ys), mitte(hs), { naheM: Math.max(spanne(xs), spanne(ys), spanne(hs)) * 1.2 + 10, exakt: true });
    zeichneEbenen();
    overlay.aktualisiere();
  },

  geraeteAus() {
    if (!z.geraeteHervor) return;
    z.geraeteHervor = null;
    z.hervorgehoben = null;
    zeichneEbenen();
    overlay.aktualisiere();
  },

  // nächster Raumstempel (Näherung wie beim Setzen eines Bauteils)
  raumBei(geschossId, x, y, maxM = 8) { return naechsterRaum(geschossId, x, y, maxM); },

  // Gerät als Bauteil anlegen: Name, Stelle, Höhe, Raum und Stromkreis aus dem Plan (Typ wählt man selbst)
  uebernehmeGeraet(d) {
    z.vorschau = { x: d.x, y: d.y, geschoss_id: d.geschoss_id };
    overlay.aktualisiere();
    const felder = {};
    if (d.stromkreise.length) felder.Stromkreis = d.stromkreise.map((k) => k.stromkreis).join(', ');
    // GA-Schaltschrank: Typ „Schaltschrank“ (legt der AKS-Import an), Funktionserhalt aus dem Namen („… (E90)“)
    const schrank = d.ebene === 'kg480ss' && /^schaltschrank/i.test(d.name || '');
    const typ = schrank ? [...z.typen.values()].find((x) => x.schluessel === 'schaltschrank') : null;
    const fe = schrank ? /\((E\d0)\)$/.exec(d.name) : null;
    if (fe) felder.Funktionserhalt = fe[1];
    panel.formular(null, {
      name: d.name, typ_id: typ?.id, geschoss_id: d.geschoss_id, x: round(d.x), y: round(d.y), z: round(d.z ?? 1.0),
      raum: naechsterRaum(d.geschoss_id, d.x, d.y, 8)?.nummer || '', felder,
    });
  },

  // --- Außenhaut: Fassadenelemente ------------------------------------------------

  zeigeFassadenelement(index) {
    const h = viewer.dach;
    const e = h?.elemente[index];
    if (!e) return;
    z.auswahl = null;
    z.tuerAuswahl = null;
    z.geraetAuswahl = null;
    z.elementAuswahl = index;
    viewer.hebeElementHervor(index);
    overlay.aktualisiere();
    panel.zeigeFassadenelement(e, app.elementLage(e));
  },

  // Geschoss, Lage und Höhe über dem Boden, an der ein Bauteil für das Element stünde (etwas hinter der Fassade)
  elementLage(e) {
    const m = viewer.dach.elementMitte(e);
    const kandidaten = z.geschosse.filter((g) => !g.auf_dach && g.hoehe_m <= m.z + 0.5);
    const g = kandidaten.length ? kandidaten.reduce((a, b) => (b.hoehe_m > a.hoehe_m ? b : a)) : z.geschosse[0];
    return { geschoss: g, x: m.x, y: m.y, z: g ? m.z - g.hoehe_m : m.z };
  },

  uebernehmeFassadenelement(e) {
    const l = app.elementLage(e);
    if (!l.geschoss) return;
    if (l.geschoss.id !== z.aktivGeschoss) app.waehleGeschoss(l.geschoss.id);
    z.vorschau = { x: l.x, y: l.y, geschoss_id: l.geschoss.id };
    overlay.aktualisiere();
    const felder = { Fassade: e.name || '' };
    if (e.typ) felder.Elementtyp = e.typ;
    if (e.bereich) felder.Nutzungsbereich = e.bereich;
    const typ = [...z.typen.values()].find((x) => x.schluessel === 'fassade');
    panel.formular(null, {
      name: ['Fassadenelement', e.typ, e.name].filter(Boolean).join(' '), typ_id: typ?.id, geschoss_id: l.geschoss.id,
      x: round(l.x), y: round(l.y), z: round(Math.max(0, l.z)),
      raum: naechsterRaum(l.geschoss.id, l.x, l.y, 8)?.nummer || '', felder,
    });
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
    z.geraetAuswahl = null;
    if (z.elementAuswahl != null) { z.elementAuswahl = null; viewer.hebeElementHervor(null); }
    z.geraeteHervor = null;
    z.kette = null;
    z.hervorgehoben = null;
    if (z.netz) app.netzAus();
    app.beendeAktion();
    overlay.aktualisiere();
  },

  bauteilAktualisiert(b) {
    const kurz = { id: b.id, kennung: b.kennung, name: b.name, typ_id: b.typ_id, anlage_id: b.anlage_id,
      geschoss_id: b.geschoss_id, x: b.x, y: b.y, z: b.z, raum: b.raum, status: b.status,
      gewerk: b.gewerk_wirksam, gewerk_quelle: b.gewerk_quelle };
    if (b.status === 'entfernt') z.bauteile.delete(b.id); else z.bauteile.set(b.id, kurz);
    z.auswahl = b.id;
    z.vorschau = null;
    if (b.geschoss_id !== z.aktivGeschoss) app.waehleGeschoss(b.geschoss_id);
    overlay.baueMarker();
    zeichneGeschossLeiste();
    zeichneEbenen();
  },

  bauteilEntfernt(id) {
    z.bauteile.delete(id);
    overlay.baueMarker();
    zeichneGeschossLeiste();
    zeichneEbenen();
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
    app.zeigeAnlageImPlan(anlageId, { stillBeiLeer: true, leitungen: false });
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

  // Anlage samt Teilanlagen im Plan: ihre Leitungen aus dem Leitungsnetz (nur diese, gestrichelt = vermutet)
  // und ihre Bauteile; ohne Netz oder ohne zugeordnete Leitung wie früher nur die Bauteile hervorheben.
  // leitungen: false = nur Bauteile (Strang verbinden)
  async zeigeAnlageImPlan(id, { stillBeiLeer = false, leitungen = true } = {}) {
    const ids = anlagenBaum(z.anlagen).nachkommen(id);
    const liste = [...z.bauteile.values()].filter((b) => ids.has(b.anlage_id));
    if (leitungen && z.geschosse.some((g) => g.tga?.length)) {
      let d = null;
      try {
        d = await holeMitWarten(`/api/netz/anlage${api.qs({ gebaeude_id: z.gebaeude.id, anlage_id: id })}`);
      } catch (e) {
        if (e.status !== 404) fehler(e);
      }
      if (d === undefined) return;                       // inzwischen etwas anderes angefordert
      if (d?.medien?.length) { app.zeigeAnlagenLeitungen(d, liste); return; }
      if (d && liste.length && !stillBeiLeer) toast('Dieser Anlage ist keine Leitung zugeordnet – nur ihre Bauteile.');
    }
    if (z.netz || z.zaehler) app.netzAus();
    z.kette = null;
    z.auswahl = null;
    z.hervorgehoben = new Set(liste.map((b) => b.id));
    $('#overlay-linien').style.setProperty('--anlage', z.anlagen.get(id)?.farbe || '#1b5e7b');
    if (!liste.length) {
      if (!stillBeiLeer) toast('Dieser Anlage sind noch keine Bauteile zugeordnet.');
      overlay.aktualisiere();
      return;
    }
    app.holeInsBild(liste);
  },

  // Zusammenhänge eines Bauteils (regelt, überwacht …): Partner hervorheben, Linien nur zu ihnen
  zeigeZusammenhaenge(b, liste) {
    if (z.netz || z.zaehler) app.netzAus();
    app.geraeteAus();
    z.kette = null;
    z.auswahl = b.id;
    z.hervorgehoben = new Set([b.id, ...liste.map((v) => v.bauteil_id)]);
    z.bezuege = { zu: z.hervorgehoben, kanten: liste.map((v) => (v.richtung === 'aus'
      ? [b.id, v.bauteil_id, v.art !== 'gruppe'] : [v.bauteil_id, b.id, v.art !== 'gruppe'])) };
    $('#overlay-linien').style.setProperty('--anlage', '#6a3fa0');
    app.holeInsBild([...z.hervorgehoben].map((id) => z.bauteile.get(id)).filter(Boolean), 4);   // meist ein Raum: nah heran
  },

  // Bauteile ins Bild holen; über mehrere Geschosse in 3D mit genau diesen Geschossen
  holeInsBild(liste, randM = 12) {
    if (!liste.length) return;
    const geschosse = [...new Set(liste.map((b) => b.geschoss_id))];
    if (geschosse.length > 1) {
      // sonst verdecken die übrigen Geschosse alles
      setzeModus('3d');
      if (!geschosse.includes(z.aktivGeschoss)) {
        const index = (id) => z.geschosse.findIndex((g) => g.id === id);
        app.waehleGeschoss(geschosse.reduce((a, b) => (index(b) > index(a) ? b : a)));
      }
      setzeStapel({ stapel: 'eigene', ausgeblendet: new Set(z.geschosse.map((g) => g.id).filter((g) => !geschosse.includes(g))) });
    } else if (geschosse[0] !== z.aktivGeschoss) {
      app.waehleGeschoss(geschosse[0]);
    }
    const xs = liste.map((b) => b.x), ys = liste.map((b) => b.y);
    const hs = liste.map((b) => overlay.weltHoehe(b));
    const mitte = (w) => (Math.min(...w) + Math.max(...w)) / 2;
    const spanne = (w) => Math.max(...w) - Math.min(...w);
    const naheM = Math.max(spanne(xs), spanne(ys), spanne(hs)) * 1.2 + randM;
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
    if (fliegen) zeigeGeschosseUndBox(e.geschosse.map((g) => g.geschoss_id), e.box, e.bauteil.geschoss_id);
    zeichneEbenen();
    overlay.aktualisiere();
  },

  // --- Anlagen mit ihren Leitungen (0.26) -------------------------------------

  // eine Anlage (/api/netz/anlage): Farbe je Medium, übrige Leitungen aus (Schalter „blass zeigen“),
  // nur ihre Geschosse, Kamera auf Leitungen + Bauteile. liste = Bauteile der Anlage (Client)
  zeigeAnlagenLeitungen(d, liste = []) {
    app.geraeteAus();
    z.netz = { ...d, art: 'anlage' };
    z.zaehler = null;
    z.kette = null;
    z.auswahl = null;
    const geo = new Map(Object.entries(d.geometrie).map(([gid, g]) => [Number(gid),
      { seg: f32(g.seg), index: u8(g.farbe), vermutet: u8(g.vermutet) }]));
    viewer.setzeFarbNetz(geo, d.medien.map((m) => m.farbe));
    viewer.setzeNetzAn(true);
    viewer.setzeNetzAllein(true, speicher('anlage_rest') === '1');
    z.hervorgehoben = new Set([...d.bauteile, ...liste.map((b) => b.id)]);
    $('#overlay-linien').style.setProperty('--anlage', d.anlage.farbe || '#1b5e7b');
    const teile = new Map(d.geschosse.map((g) => [g.geschoss_id, g.teile]));
    let box = d.box ? [...d.box] : null;
    for (const b of liste) {
      if (!teile.has(b.geschoss_id)) teile.set(b.geschoss_id, 0);
      box = box ? [Math.min(box[0], b.x), Math.min(box[1], b.y), Math.max(box[2], b.x), Math.max(box[3], b.y)] : [b.x, b.y, b.x, b.y];
    }
    const meiste = [...teile].reduce((a, b) => (b[1] > a[1] ? b : a), [null, -1])[0];
    zeigeGeschosseUndBox([...teile.keys()], box, meiste);
    zeichneEbenen();
    overlay.aktualisiere();
  },

  // Übersicht: Leitungen eines Gewerks nach Anlage gefärbt, Liste im breiten Panel. Ansicht und Geschosse
  // bleiben (wie bei den Zählerbereichen), übrige Leitungen treten zurück.
  async zeigeAnlagenNetz(gewerk = null) {
    const d = await holeMitWarten(`/api/netz/anlagen${api.qs({ gebaeude_id: z.gebaeude.id, gewerk })}`);
    if (d === undefined) return false;
    if (d === null) { toast('Die Zuordnung dauert ungewöhnlich lange – bitte später noch einmal.', 'fehler'); return false; }
    if (!d.anlagen.length) { toast('Den Leitungen dieses Gewerks ist keine Anlage zugeordnet.'); return false; }
    app.geraeteAus();
    z.netz = { ...d, art: 'anlagen' };
    z.zaehler = null;
    z.kette = null;
    z.hervorgehoben = null;
    const geo = new Map(Object.entries(d.geometrie).map(([gid, g]) => [Number(gid),
      { seg: f32(g.seg), index: u16(g.anlage), vermutet: u8(g.vermutet) }]));
    viewer.setzeFarbNetz(geo, d.anlagen.map((a) => a.farbe));
    viewer.setzeNetzAn(true);
    z.netz.waehle = zeigeAnlagenUebersicht(panel, d);
    zeichneEbenen();
    overlay.aktualisiere();
    return true;
  },

  hebeNetzHervor(index) {
    if (z.netz?.art === 'anlagen') viewer.hebeZaehlerHervor(index);
  },

  netzAus() {
    if (!z.netz && !z.zaehler) return;
    z.netz = null;
    z.zaehler = null;
    z.hervorgehoben = null;
    viewer.setzeNetz(null);
    zeichneEbenen();
    overlay.aktualisiere();
  },

  // --- Zählerbereiche (je Zähler die Leitungen bis zum nächsten Zähler) -------------

  ladeZaehler(medium = null, bauteilId = null) {
    return api.get(`/api/netz/zaehler${api.qs({ gebaeude_id: z.gebaeude.id, medium, bauteil_id: bauteilId })}`);
  },

  ladeZaehlerschema(medium = null) {
    return api.get(`/api/em/schema${api.qs({ gebaeude_id: z.gebaeude.id, medium })}`);
  },

  // Zählerschema im Panel + Zählerbereiche in 3D. bauteilId: dieser Zähler vorgewählt
  // (sein Medium; hängt er in keinem Netz, das erste Medium mit Zählern)
  async zeigeZaehlerschema({ medium = null, bauteilId = null } = {}) {
    let d;
    try {
      d = await app.ladeZaehler(medium, bauteilId);
    } catch (e) {
      if (bauteilId === null || e.status !== 404) throw e;
      d = await app.ladeZaehler(medium);
    }
    if (d.zustand) { toast('Das Leitungsnetz wird noch berechnet – bitte gleich noch einmal.'); return false; }
    const sch = await app.ladeZaehlerschema(d.medium);
    if (!sch.knoten.length) { toast('Im Leitungsnetz hängen keine Zähler.'); return false; }
    if (d.zaehler.length) app.zeigeZaehlerBereiche(d);
    zeigeZaehlerschema(panel, d, sch, { hervor: bauteilId });
    return true;
  },

  // Lastgang eines EM-Zählers (Stundenwerte über zwei Jahre) im breiten Panel
  zeigeLastgang(emId, { zurueck = null } = {}) {
    return zeigeLastgang(app, panel, emId, { zurueck });
  },

  // Aus der Zähler-Karte
  async zeigeZaehlerVon(bauteilId) {
    try { await app.zeigeZaehlerschema({ bauteilId }); } catch (e) { fehler(e); }
  },

  zeigeZaehlerBereiche(d) {
    z.zaehler = d;
    z.netz = null;
    z.kette = null;
    const geo = new Map(Object.entries(d.geometrie || {}).map(([gid, g]) => [Number(gid), { seg: f32(g.seg), zaehler: u16(g.zaehler) }]));
    viewer.setzeZaehlerNetz(geo, d.zaehler.map((x) => x.farbe));
    viewer.setzeNetzAn(true);
    z.hervorgehoben = new Set(d.zaehler.map((x) => x.bauteil_id));
    zeichneEbenen();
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
    setzeStapel({ stapel: 'alle' });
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

  // --- Begehung ----------------------------------------------------------------------

  // Start in einem Raum ({raum}), vor einem Bauteil ({bauteilId}) oder an der Bildmitte ({} = „hier“)
  starteBegehung({ raum = null, bauteilId = null } = {}) {
    if (z.aktion) app.beendeAktion();
    const bauteil = bauteilId != null ? z.bauteile.get(bauteilId) : null;
    if (bauteilId != null && !bauteil) { toast('Bauteil nicht gefunden.', 'fehler'); return; }
    let gid = raum?.geschoss_id ?? bauteil?.geschoss_id ?? z.aktivGeschoss;
    if (gid == null) { toast('Erst ein Geschoss anlegen.', 'fehler'); return; }
    let x = raum?.x, y = raum?.y;
    if (!raum && !bauteil) {
      const t = viewer.steuerung.target;      // Bildmitte (2D wie 3D)
      x = t.x; y = -t.z;
    }
    if (gid !== z.aktivGeschoss) app.waehleGeschoss(gid);
    gid = z.aktivGeschoss;
    panel.verstecke();
    if (viewer.modus !== '3d') setzeModus('3d');
    if (bauteil) begehung.startVorBauteil(bauteil); else begehung.start({ geschossId: gid, x, y });
    zeigeModusKnopf('begehen');
    zeichneGeschossLeiste();
    overlay.aktualisiere();
    ladeLeitungen();
  },

  beendeBegehung() {
    if (!begehung?.aktiv) return;
    begehung.ende();
    zeigeModusKnopf('3d');
    zeichneGeschossLeiste();
    overlay.aktualisiere();
    ladeLeitungen();
  },

  // Raum-Link (?raum=EG-208): Raum im gewählten Gebäude, sonst in allen Gebäuden suchen und dorthin wechseln
  async begeheRaum(nummer) {
    const gleich = (a, b) => a.replace(/\s+/g, '').toLowerCase() === b.replace(/\s+/g, '').toLowerCase();
    let raum = z.raeume.find((r) => r.nummer === nummer) || z.raeume.find((r) => gleich(r.nummer, nummer));
    if (!raum) {
      let treffer;
      try { treffer = await api.get(`/api/raeume/finde${api.qs({ nummer })}`); } catch (e) { fehler(e); return; }
      if (!treffer.length) { toast(`Raum ${nummer} nicht gefunden.`, 'fehler'); return; }
      const f = treffer[0];
      if (f.gebaeude_id !== z.gebaeude.id) {
        try { await app.wechsleGebaeude(f.gebaeude_id); } catch (e) { fehler(e); return; }
      }
      raum = z.raeume.find((r) => r.id === f.id) || f;
    }
    app.starteBegehung({ raum });
  },

  raumLink(nummer) {
    const basis = qrBasis();
    return `${basis}${basis.includes('?') ? '&' : '?'}raum=${encodeURIComponent(nummer)}`;
  },

  druckeRaumEtiketten(nummern, groesse) {
    const cm = groesse || Number(speicher('etikett_cm')) || 4;
    window.open(api.url(`/api/etiketten/raeume${api.qs({ gebaeude_id: z.gebaeude.id, nummern: nummern.join(','), groesse_cm: cm, basis: qrBasis() })}`),
      '_blank', 'noopener');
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
begehung = new Begehung(app);
app.begehung = begehung;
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
  beiGeraet: (id) => {
    if (z.aktion) return;                            // beim Setzen/Verschieben/Messen nicht
    app.zeigeGeraet(id, { fliegen: false });
  },
});

// --- Pläne laden ----------------------------------------------------------

// Außenhaut des Gebäudes (Fassade, Dach, Fassadenelemente) – nur bei geändertem Stand neu laden
async function ladeHuelle() {
  const k = z.gebaeude?.huelle;
  const gid = z.gebaeude?.id;
  if (!k) { if (viewer.dach) viewer.setzeHuelle(null); return; }
  if (viewer.dach && viewer.dach.stand === k.stand && viewer.dach.gebaeude === gid) return;
  try {
    const d = await api.get(`/api/huelle${api.qs({ gebaeude_id: gid })}`);
    if (z.gebaeude?.id !== gid) return;
    const h = new Huelle(d);
    h.gebaeude = gid;
    z.elementAuswahl = null;
    viewer.setzeHuelle(h);
  } catch (e) { fehler(e); }
}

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

// Ebenen (Gebäude, Gewerke, Medien, Typen je Gewerk) – localStorage „ebenen_layer“
function ladeEbenenAus() {
  const gespeichert = speicher('ebenen_layer');
  if (gespeichert !== null) {
    try {
      const l = JSON.parse(gespeichert);
      if (Array.isArray(l)) return new Set(l.filter((k) => typeof k === 'string'));
    } catch { /* kaputt → alles an */ }
    return new Set();
  }
  // erstes Mal (vor 0.11): die alten Schalter übernehmen
  const aus = new Set();
  try { for (const m of JSON.parse(speicher('leitungen_aus') || '[]')) if (typeof m === 'string') aus.add(`med:${m}`); } catch { /* egal */ }
  if (speicher('zeige_raeume') === '0') aus.add('geb:raeume');
  if (speicher('zeige_tueren') === '0') aus.add('geb:tueren');
  return aus;
}

function setzeEbenenAus(aus) {
  z.ebenenAus = new Set(aus);
  speicher('ebenen_layer', JSON.stringify([...z.ebenenAus]));
  wendeEbenenAn();
}

// Ebenen-Schalter an Viewer und Overlay geben, fehlende Leitungen nachladen
function wendeEbenenAn() {
  const aus = z.ebenenAus;
  const mit = (praefix) => new Set([...aus].filter((k) => k.startsWith(praefix)).map((k) => k.slice(praefix.length)));
  z.filter.raeume = !aus.has('geb:raeume');
  z.filter.tueren = !aus.has('geb:tueren');
  viewer.setzeGebaeudeEbenen({ waende: !aus.has('geb:waende'), grundriss: !aus.has('geb:grundriss'), details: !aus.has('geb:details'),
    huelle: !aus.has('geb:huelle') });
  const gewerkeAus = new Set([...z.gewerke.map((g) => g.schluessel), ...mit('gew:')].filter((g) => !leitungenAn(g)));
  viewer.setzeLeitungsFilter({ an: true, aus: mit('med:'), gewerkeAus, alle: z.leitungenAlle });
  $('#btn-ebenen').classList.toggle('angepasst', aus.size > 0 || z.optionen.andereBauteile || !z.filter.ausserBetrieb);
  zeichneEbenen();
  begehung?.auffrischen();
  overlay?.aktualisiere();
  ladeLeitungen();
}

// Gewerke der Leitungen eines TGA-Plans (ein Heizungsplan kann auch Kälte tragen)
const planGewerke = (p) => (p.gewerke?.length ? p.gewerke : [p.gewerk || 'sonst']);
const planAn = (p) => planGewerke(p).some((k) => leitungenAn(k));

// Geschosse, deren Leitungen gerade zu sehen sind (gewähltes zuerst)
function leitungsGeschosse() {
  return [...z.geschosse].filter((g) => viewer.zeigtLeitungen(g.id))
    .sort((a, b) => (a.id === z.aktivGeschoss ? -1 : b.id === z.aktivGeschoss ? 1 : 0));
}

// Elektrogeräte der Geschosse, deren Plan-Ebenen zu sehen sind (Kurzliste je Geschoss, neu bei neuem Stand)
let geraeteLauf = null, geraeteNochmal = false;
function ladeGeraete() {
  if (geraeteLauf) { geraeteNochmal = true; return geraeteLauf; }
  geraeteLauf = (async () => {
    await null;
    do {
      geraeteNochmal = false;
      for (const id of [...z.geraete.keys()]) if (!z.geschossNachId(id)?.geraete) z.geraete.delete(id);
      if (![...KG_GEWERKE].some((k) => leitungenAn(k))) break;
      for (const g of leitungsGeschosse()) {
        const st = g.geraete;
        if (!st?.n || z.geraete.get(g.id)?.stand === st.stand) continue;
        try {
          const d = await api.get(`/api/geraete${api.qs({ geschoss_id: g.id })}`);
          Object.assign(z.geraeteFarben, d.farben || {});
          z.geraete.set(g.id, {
            stand: st.stand,
            liste: d.geraete.map((r) => ({ ...Object.fromEntries(d.spalten.map((s, i) => [s, r[i]])), geschoss_id: g.id })),
          });
          begehung?.auffrischen();
          overlay?.aktualisiere();
        } catch (e) { fehler(e); break; }
      }
    } while (geraeteNochmal);
  })().finally(() => { geraeteLauf = null; });
  return geraeteLauf;
}

let leitungenLauf = null, leitungenNochmal = false;
function ladeLeitungen() {
  ladeGeraete();
  // Pläne, die es nicht mehr gibt (gelöscht, neu umgewandelt), aus dem Viewer nehmen
  for (const g of z.geschosse) viewer.entferneLeitungen(g.id, new Set((g.tga || []).map((p) => p.id)));
  if (leitungenLauf) { leitungenNochmal = true; zeichneEbenen(); return leitungenLauf; }
  const lauf = (async () => {
    await null;                                     // erst loslegen, wenn leitungenLauf gesetzt ist
    do {
      leitungenNochmal = false;
      const offen = leitungsGeschosse().flatMap((g) => (g.tga || []).filter(planAn)
        .filter((p) => !viewer.hatLeitungen(g.id, p.id, p.ansicht_hash)).map((p) => ({ g, p })));
      if (!offen.length) break;
      z.leitungenLaden++;
      zeichneEbenen();
      try {
        for (const { g, p } of offen) {
          if (leitungenNochmal) break;              // Auswahl hat sich geändert → neu planen
          if (!viewer.zeigtLeitungen(g.id) || !planAn(p)) continue;
          const daten = await ladeAnsicht(p.id, p.ansicht_hash);
          viewer.setzeLeitungen(g.id, p.id, daten, p.ansicht_hash, { gewerk: p.gewerk || 'sonst', medienGewerk: z.medienGewerk });
          zeichneEbenen();
        }
      } catch (e) { fehler(e); } finally { z.leitungenLaden--; }
    } while (leitungenNochmal);
  })();
  leitungenLauf = lauf.finally(() => {
    leitungenLauf = null;
    zeichneEbenen();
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
const u8 = (b64) => new Uint8Array(bytes(b64));

// GET für Anlagen-Leitungen: 202 (Netz bzw. Zuordnung wird gerechnet – nach einem Neustart rund eine Minute) →
// alle 3 s nachfragen, Hinweis einmal. undefined = inzwischen neu angefordert, null = zu lange gewartet.
let netzAnfrage = 0;
async function holeMitWarten(url, maxS = 300) {
  const nr = ++netzAnfrage;
  const ende = Date.now() + maxS * 1000;
  let gemeldet = false;
  while (Date.now() < ende) {
    const d = await api.get(url);
    if (nr !== netzAnfrage) return undefined;
    if (!d?.zustand) return d;
    if (!gemeldet) {
      toast(d.zustand === 'rechnet' ? 'Leitungen werden den Anlagen zugeordnet – beim ersten Mal nach einem Neustart rund eine Minute …'
        : 'Das Leitungsnetz wird berechnet – bitte etwas Geduld …', 'info', 8000);
      gemeldet = true;
    }
    await new Promise((r) => setTimeout(r, 3000));
    if (nr !== netzAnfrage) return undefined;
  }
  return null;
}

// Netz über mehrere Geschosse: 3D mit genau diesen Geschossen (sonst verdecken die übrigen alles), das bevorzugte
// wählen, wenn das gewählte nicht dabei ist; Kamera auf box [minx, miny, maxx, maxy]
function zeigeGeschosseUndBox(geschosse, box, bevorzugt = null) {
  if (!geschosse.length) return;
  if (geschosse.length > 1) {
    setzeModus('3d');
    if (!geschosse.includes(z.aktivGeschoss)) app.waehleGeschoss(geschosse.includes(bevorzugt) ? bevorzugt : geschosse[0]);
    setzeStapel({ stapel: 'eigene', ausgeblendet: new Set(z.geschosse.map((g) => g.id).filter((g) => !geschosse.includes(g))) });
  } else if (geschosse[0] !== z.aktivGeschoss) {
    app.waehleGeschoss(geschosse[0]);
  }
  if (!box) return;
  const hs = geschosse.map((g) => viewer.hoehe(g));
  const unten = Math.min(...hs), oben = Math.max(...hs) + 3;
  const naheM = Math.max(box[2] - box[0], box[3] - box[1], viewer.modus === '3d' ? oben - unten : 0) * 1.15 + 8;
  viewer.fliegeZu((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, (unten + oben) / 2, { naheM, exakt: true });
}

// Netzbereich im Fenster „Ebenen“: Schalter, Legende, ausblenden
function netzAbschnitt() {
  if (z.geraeteHervor) {
    const h = z.geraeteHervor;
    return el('div', { class: 'netz-abschnitt' },
      el('strong', { text: h.titel }),
      el('p', { class: 'hinweistext', text: `${h.liste.length} Gerät${h.liste.length === 1 ? '' : 'e'} aus dem Plan hervorgehoben` }),
      el('button', { class: 'knopf', type: 'button', onclick: () => app.geraeteAus() }, 'Hervorhebung aus'));
  }
  if (z.zaehler) return zaehlerAbschnitt();
  const e = z.netz;
  if (!e) return null;
  if (e.art === 'anlage') return anlageAbschnitt(e);
  if (e.art === 'anlagen') return anlagenAbschnitt(e);
  const an = el('input', { type: 'checkbox', checked: viewer.netz.an });
  an.addEventListener('change', () => viewer.setzeNetzAn(an.checked));
  const titel = { auto: 'Bereich hinter', umgekehrt: 'Bereich vor', ganz: 'Netz an' }[e.richtung] || 'Bereich an';
  return el('div', { class: 'netz-abschnitt' },
    el('label', { class: 'ebene' }, an, el('strong', { text: `${titel} ${e.bauteil.kennung}` })),
    netzLegende(e),
    el('button', { class: 'knopf', type: 'button', onclick: () => app.netzAus() }, 'Bereich ausblenden'));
}

// Zählerbereiche im Fenster „Ebenen“: Schalter, Zähler mit Farbe, Zählerschema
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
      el('button', { class: 'knopf', type: 'button', onclick: () => app.zeigeZaehlerschema({ medium: d.medium }).catch(fehler) }, 'Zählerschema'),
      el('button', { class: 'knopf', type: 'button', onclick: () => app.netzAus() }, 'Ausblenden')));
}

// Anlage mit ihren Leitungen: Legende je Medium, übrige Leitungen blass, Karte, ausblenden
function anlageAbschnitt(e) {
  const an = el('input', { type: 'checkbox', checked: viewer.netz.an });
  an.addEventListener('change', () => viewer.setzeNetzAn(an.checked));
  const rest = el('input', { type: 'checkbox', checked: viewer.netz.blass });
  rest.addEventListener('change', () => {
    speicher('anlage_rest', rest.checked ? '1' : '0');
    viewer.setzeNetzAllein(true, rest.checked);
  });
  const vermutet = e.medien.some((m) => m.vermutet);
  return el('div', { class: 'netz-abschnitt' },
    el('label', { class: 'ebene' }, an, el('strong', { text: `Anlage ${e.anlage.name}` })),
    el('div', { class: 'ebenen-liste' }, e.medien.map((m) => el('div', { class: 'ebene medium' },
      el('i', { class: 'netz-linie', style: { '--farbe': m.farbe }, 'aria-hidden': 'true' }),
      el('span', { text: `${m.name}: ${m.teile} Teile${m.vermutet ? `, ${m.vermutet} vermutet` : ''}${m.laenge_m ? `, ca. ${Math.round(m.laenge_m)} m` : ''}` }))),
    vermutet ? el('div', { class: 'ebene medium' },
      el('i', { class: 'netz-linie gestrichelt', style: { '--farbe': '#5b6878' }, 'aria-hidden': 'true' }),
      el('span', { text: 'gestrichelt = vermutet' })) : null),
    vermutet ? el('p', { class: 'hinweistext', text: e.hinweise.find((h) => h.startsWith('Gestrichelt')) || '' }) : null,
    el('label', { class: 'ebene', title: 'Sonst sind nur die Leitungen dieser Anlage zu sehen' }, rest,
      el('span', { class: 'ebene-text', text: 'Übrige Leitungen blass zeigen' })),
    el('div', { class: 'knoepfe' },
      el('button', { class: 'knopf', type: 'button', onclick: () => app.zeigeAnlage(e.anlage.id) }, 'Karte'),
      el('button', { class: 'knopf', type: 'button', onclick: () => app.netzAus() }, 'Ausblenden')));
}

// Übersicht „Leitungen nach Anlage“: Schalter, Liste wieder öffnen, ausblenden
function anlagenAbschnitt(e) {
  const an = el('input', { type: 'checkbox', checked: viewer.netz.an });
  an.addEventListener('change', () => viewer.setzeNetzAn(an.checked));
  const name = e.gewerke.find((g) => g.gewerk === e.gewerk)?.name || e.gewerk;
  return el('div', { class: 'netz-abschnitt' },
    el('label', { class: 'ebene' }, an, el('strong', { text: `${name}: Leitungen nach Anlage (${e.anlagen.length})` })),
    el('p', { class: 'hinweistext', text: 'Leitung antippen wählt die Anlage, gestrichelt = vermutet.' }),
    el('div', { class: 'knoepfe' },
      el('button', { class: 'knopf', type: 'button', onclick: () => app.zeigeAnlagenNetz(e.gewerk).catch(fehler) }, 'Liste'),
      el('button', { class: 'knopf', type: 'button', onclick: () => app.netzAus() }, 'Ausblenden')));
}

// Knopf „Anlagen“ im Gewerk-Kopf: Leitungen nach Anlage färben (nur Gewerke mit Leitungsnetz)
function anlagenKnopf(i) {
  const s = i.schluessel;
  if (KG_GEWERKE.has(s) || !z.geschosse.some((g) => (g.tga || []).some((p) => planGewerke(p).includes(s)))) return null;
  const knopf = el('button', { class: 'gewerk-legende', type: 'button', title: 'Leitungen nach Anlage färben – eine Leitung antippen wählt die Anlage' },
    'Anlagen');
  knopf.addEventListener('click', async () => {
    knopf.disabled = true;
    try {
      if (await app.zeigeAnlagenNetz(s) && istHandy()) zeigeEbenenFenster(false);   // Liste steht jetzt im Panel
    } catch (e) { fehler(e); } finally { knopf.disabled = false; }
  });
  return knopf;
}

function netzLegende(e) {
  return el('div', { class: 'ebenen-liste' }, Object.entries(NETZ_STIL).filter(([art]) => e.summe[art]).map(([art, stil]) =>
    el('div', { class: 'ebene medium' },
      el('i', { class: `netz-linie${stil.strich ? ' gestrichelt' : ''}`, style: { '--farbe': stil.farbe }, 'aria-hidden': 'true' }),
      el('span', { text: `${stil.text} (${e.summe[art]})` }))));
}

// Knopf „Zählerschema“ (nur, wenn es TGA-Pläne gibt)
function zaehlerKnopf() {
  if (!z.geschosse.some((g) => g.tga?.length)) return null;
  const knopf = el('button', { class: 'knopf', type: 'button', title: 'Zähler als Baum (Einspeisung → Bereichszähler → Unterzähler), Bereiche farbig in 3D' },
    'Zählerschema');
  knopf.addEventListener('click', async () => {
    knopf.disabled = true;
    try {
      if (await app.zeigeZaehlerschema()) zeigeEbenenFenster(false);   // Schema steht jetzt im Panel
    } catch (e) { fehler(e); } finally { knopf.disabled = false; }
  });
  return el('div', { class: 'netz-abschnitt' }, knopf);
}

// --- Oberfläche ---------------------------------------------------------------

// --- Geschossleiste (links wie ein Aufzugstableau; am Handy aufklappbar) ----------

const AUGE = 'M12 5C6.5 5 2.7 8.6 1 12c1.7 3.4 5.5 7 11 7s9.3-3.6 11-7c-1.7-3.4-5.5-7-11-7zm0 11.5a4.5 4.5 0 1 1 0-9 '
  + '4.5 4.5 0 0 1 0 9zm0-7a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z';
const AUGE_ZU = 'M3.7 2.3 2.3 3.7l3.1 3.1A13 13 0 0 0 1 12c1.7 3.4 5.5 7 11 7 1.9 0 3.6-.4 5.1-1.1l3.2 3.2 1.4-1.4L3.7 '
  + '2.3zM12 16.5A4.5 4.5 0 0 1 7.5 12c0-.8.2-1.5.5-2.1l6.1 6.1c-.6.3-1.3.5-2.1.5zM12 5c-1.3 0-2.6.2-3.7.6l2 2A4.5 '
  + '4.5 0 0 1 16.4 13.7l3.1 3.1A13 13 0 0 0 23 12c-1.7-3.4-5.5-7-11-7z';

function symbol(pfad) {
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  const p = document.createElementNS(SVG_NS, 'path');
  p.setAttribute('d', pfad);
  svg.append(p);
  return svg;
}

const handyBreite = () => window.matchMedia('(max-width: 700px)').matches;

let leisteAktiv = null;
function zeichneGeschossLeiste() {
  const leiste = $('#geschoss-leiste');
  const dreiD = viewer.modus === '3d' && !begehung?.aktiv;   // Begehung: immer nur das eigene Geschoss
  const anzahl = new Map();
  for (const b of z.bauteile.values()) anzahl.set(b.geschoss_id, (anzahl.get(b.geschoss_id) || 0) + 1);
  // oben im Haus = oben in der Liste
  const zeilen = [...z.geschosse].reverse().map((g) => {
    const aktiv = g.id === z.aktivGeschoss;
    const sichtbar = viewer.istSichtbar(g.id);
    const n = anzahl.get(g.id);
    return el('div', { class: `gl-zeile${aktiv ? ' aktiv' : ''}${dreiD && !sichtbar ? ' verborgen' : ''}` },
      el('button', {
        class: 'gl-name', type: 'button', title: n ? `${g.name} – ${n} Bauteile` : g.name, 'aria-current': aktiv ? 'true' : null,
        onclick: () => { app.waehleGeschoss(g.id, { einpassen: viewer.modus === '2d' }); if (handyBreite()) zeigeGeschossListe(false); },
      }, el('span', { class: 'gl-kurz', text: g.kurz }), n ? el('span', { class: 'zahl', text: String(n) }) : null),
      dreiD ? el('button', {
        class: 'gl-auge', type: 'button', disabled: aktiv, 'aria-pressed': String(sichtbar),
        title: aktiv ? 'Das gewählte Geschoss ist immer zu sehen' : `${g.kurz} in 3D ${sichtbar ? 'ausblenden' : 'einblenden'}`,
        'aria-label': `${g.kurz} in 3D ${sichtbar ? 'ausblenden' : 'einblenden'}`,
        onclick: () => schalteGeschoss(g.id, !sichtbar),
      }, symbol(sichtbar ? AUGE : AUGE_ZU)) : null);
  });
  let fuss = null;
  if (dreiD && z.geschosse.length > 1) {
    const wahl = auswahl([['einzeln', 'Nur dieses'], ['darunter', 'Mit darunter'], ['alle', 'Alle'], ['eigene', 'Eigene']],
      z.stapel.stapel, { 'aria-label': 'Geschosse in 3D', title: 'Welche Geschosse in 3D zu sehen sind (Auge = einzeln)' });
    wahl.addEventListener('change', () => setzeStapel({ stapel: wahl.value }));
    const text = (m) => (m ? `${m} m` : 'aus');
    const wert = el('output', { text: text(z.stapel.spreizung) });
    const regler = el('input', {
      type: 'range', min: '0', max: String(SPREIZUNG_MAX), step: '1', value: String(z.stapel.spreizung),
      'aria-label': 'Geschosse auseinanderziehen (zusätzlicher Abstand je Geschoss)',
    });
    regler.addEventListener('input', () => {
      const m = Number(regler.value);
      wert.textContent = text(m);
      setzeStapel({ spreizung: m }, { neuZeichnen: false });
    });
    fuss = el('div', { class: 'gl-fuss' }, el('span', { class: 'gl-titel', text: 'In 3D' }), wahl,
      el('label', { class: 'gl-spreizung', title: 'Geschosse in 3D auseinanderziehen' }, el('span', {}, 'Abstand ', wert), regler));
  }
  setze(leiste, el('div', { class: 'gl-liste' }, zeilen), fuss);
  if (leisteAktiv !== z.aktivGeschoss) {
    leisteAktiv = z.aktivGeschoss;
    leiste.querySelector('.gl-zeile.aktiv')?.scrollIntoView({ block: 'nearest' });
  }
  const g = z.geschossNachId(z.aktivGeschoss);
  setze($('#btn-geschoss'), el('span', { text: g?.kurz || 'Geschosse' }), symbol('M7 10l5 5 5-5z'));
  $('#geschoss-name').textContent = g && g.name !== g.kurz ? g.name : '';
}

// Auge: dieses Geschoss in 3D ein-/ausblenden (aktueller Stand wird zur eigenen Auswahl)
function schalteGeschoss(id, an) {
  const aus = new Set(z.geschosse.filter((x) => !viewer.istSichtbar(x.id)).map((x) => x.id));
  if (an) aus.delete(id); else aus.add(id);
  setzeStapel({ stapel: aus.size ? 'eigene' : 'alle', ausgeblendet: aus });
}

// Geschossliste: am PC eine ein-/ausklappbare Spalte, am Handy ein Fenster über der Bühne
function geschossListeOffen() {
  return handyBreite() ? $('#haupt').classList.contains('liste-offen') : !$('#haupt').classList.contains('liste-zu');
}

function zeigeGeschossListe(an) {
  const haupt = $('#haupt');
  if (handyBreite()) {
    haupt.classList.toggle('liste-offen', an);
    if (an) leisteAktiv = null;
  } else {
    haupt.classList.toggle('liste-zu', !an);
    speicher('geschossleiste', an ? '1' : '0');
  }
  $('#btn-geschoss').setAttribute('aria-expanded', String(an));
  if (an) zeichneGeschossLeiste();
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
  // „Begehen“: erst fragen, wo es losgeht (die Ansicht 2D/3D bleibt bis zum Start)
  if (modus === 'begehen') { if (!begehung.aktiv) begehung.zeigeStart(); return; }
  if (begehung?.aktiv) app.beendeBegehung();
  speicher('modus', modus);
  zeigeModusKnopf(modus);
  if (viewer.modus !== modus) viewer.setzeModus(modus);
  zeichneGeschossLeiste();
  overlay.aktualisiere();
  ladeLeitungen();
}

function zeigeModusKnopf(modus) {
  for (const b of document.querySelectorAll('#modus-wahl button')) b.classList.toggle('aktiv', b.dataset.modus === modus);
}

// --- Geschosse in 3D: Stapel und Spreizung --------------------------------------

function ladeStapel() {
  let aus = [];
  try { aus = JSON.parse(speicher('ebenen_aus') || '[]'); } catch { /* kaputt → leer */ }
  const stapel = speicher('ebenen_stapel');
  return {
    stapel: STAPEL.includes(stapel) ? stapel : 'darunter',
    ausgeblendet: new Set(Array.isArray(aus) ? aus.filter(Number.isInteger) : []),
    spreizung: Math.min(SPREIZUNG_MAX, Math.max(0, Number(speicher('ebenen_spreizung')) || 0)),
  };
}

function setzeStapel(aenderung, { neuZeichnen = true } = {}) {
  Object.assign(z.stapel, aenderung);
  speicher('ebenen_stapel', z.stapel.stapel);
  speicher('ebenen_aus', JSON.stringify([...z.stapel.ausgeblendet]));
  speicher('ebenen_spreizung', String(z.stapel.spreizung));
  viewer.setzeEbenen(z.stapel);
  if (neuZeichnen) zeichneGeschossLeiste();
  overlay?.aktualisiere();
  ladeLeitungen();
}

// --- Fenster „Ebenen“: Gebäude, Gewerke (Leitungen je Medium, Bauteile je Typ), Anzeige ----

function zeigeEbenenFenster(an) {
  const pop = $('#ebenen');
  pop.hidden = !an;
  $('#btn-ebenen').setAttribute('aria-expanded', String(an));
  $('#btn-ebenen').classList.toggle('offen', an);
  zeichneEbenen();
}

const offeneGewerke = new Set();

// Gewerke mit Inhalt: Bauteile (wirksames Gewerk) je Typ, TGA-Pläne, geladene Leitungsmedien
function gewerkUebersicht() {
  const info = new Map(z.gewerke.map((g) => [g.schluessel, { ...g, bauteile: 0, typen: new Map(), plaene: 0, medien: [] }]));
  const von = (k) => info.get(k) || info.get('sonst');
  for (const b of z.bauteile.values()) {
    const i = von(b.gewerk);
    if (!i) continue;
    i.bauteile++;
    i.typen.set(b.typ_id, (i.typen.get(b.typ_id) || 0) + 1);
  }
  for (const g of z.geschosse) for (const p of g.tga || []) for (const k of planGewerke(p)) { const i = von(k); if (i) i.plaene++; }
  for (const [k, m] of Object.entries(viewer.leitungsMedien(z.geschosse.map((g) => g.id)))) {
    const i = von(m.gewerk);
    if (i) i.medien.push({ schluessel: k, ...m });
  }
  return [...info.values()].filter((i) => i.bauteile || i.plaene);
}

// Legenden des Gewerks (Symbolerklärung als Bild), aus der Verwaltung → Geschosse & Pläne
function legendenKnopf(i) {
  const eigene = (z.legenden || []).filter((l) => l.gewerke.includes(i.schluessel));
  if (!eigene.length) return null;
  return el('button', {
    class: 'gewerk-legende', type: 'button', title: eigene.map((l) => l.titel).join(' · '),
    onclick: () => zeigeLegende(eigene, { titel: `Legende ${i.name}` }),
  }, 'Legende');
}

function zeichneEbenen() {
  const pop = $('#ebenen');
  if (pop.hidden) return;
  const aus = z.ebenenAus;
  const schalte = (schluessel, an) => {
    const neu = new Set(aus);
    if (an) neu.delete(schluessel); else neu.add(schluessel);
    setzeEbenenAus(neu);
  };
  const haken = (schluessel, text, { titel = null, farbe = null, punkt = null, anzahl = null, gesperrt = false, klasse = '' } = {}) => {
    const cb = el('input', { type: 'checkbox', checked: !aus.has(schluessel), disabled: gesperrt });
    cb.addEventListener('change', () => schalte(schluessel, cb.checked));
    return el('label', { class: `ebene ${klasse}`.trim(), title: titel }, cb,
      farbe ? el('i', { class: 'farbe', style: { '--farbe': farbe }, 'aria-hidden': 'true' }) : null, punkt,
      el('span', { class: 'ebene-text', text }), anzahl != null ? el('span', { class: 'ebene-zahl', text: String(anzahl) }) : null);
  };

  const gebaeude = el('section', { class: 'ebenen-gruppe' }, el('h4', { text: 'Gebäude' }),
    el('div', { class: 'ebenen-liste zweispaltig' }, GEBAEUDE_EBENEN
      .filter(([k]) => k !== 'huelle' || z.gebaeude?.huelle)
      .map(([k, text, titel]) => haken(`geb:${k}`, text, { titel }))));

  // Teilschalter Bauteile/Leitungen (je Gewerk und für alle); gesperrt, wenn das Ganze aus ist
  const teilSchalter = (schluessel, text, { gesperrt = false, an = !aus.has(schluessel), titel = null } = {}) => {
    const cb = el('input', { type: 'checkbox', checked: an && !gesperrt, disabled: gesperrt });
    cb.addEventListener('change', () => schalte(schluessel, cb.checked));
    return el('label', { class: 'gewerk-schalter', title: titel }, cb, el('span', { text }));
  };
  const alleBtAus = aus.has('bt:*');
  const alleLtAus = aus.has('lt:*');

  const gewerke = gewerkUebersicht().map((i) => {
    const s = i.schluessel;
    const ganzAus = aus.has(`gew:${s}`);
    const btAus = ganzAus || alleBtAus || aus.has(`bt:${s}`);
    const ltAus = ganzAus || alleLtAus || aus.has(`lt:${s}`);
    const medien = new Set(i.medien.map((m) => `med:${m.schluessel}`));
    const teil = [...aus].filter((k) => k.startsWith(`typ:${s}:`) || medien.has(k) || k === `bt:${s}` || k === `lt:${s}`);
    const offen = offeneGewerke.has(s);
    // Starkstrom, Fernmelde, GA: Plan-Ebenen je Kostengruppe statt Leitungen je Medium
    const nurKg = KG_GEWERKE.has(s);
    const ltText = nurKg ? 'Plan-Ebenen' : 'Leitungen';
    // Gebäudeautomation: Ebenen je Thema der KG 480 (Feldgeräte, Schaltschränke …)
    const kgText = s === 'msr' ? 'Themen' : 'Kostengruppen';
    const cb = el('input', { type: 'checkbox', checked: !ganzAus, 'aria-label': i.name });
    cb.indeterminate = !ganzAus && teil.length > 0;
    cb.addEventListener('change', () => {
      const neu = new Set(aus);
      if (ganzAus || teil.length) { neu.delete(`gew:${s}`); for (const k of teil) neu.delete(k); } else neu.add(`gew:${s}`);
      setzeEbenenAus(neu);
    });
    const teile = el('div', { class: 'gewerk-teile' },
      i.bauteile ? teilSchalter(`bt:${s}`, `${i.bauteile} ${i.bauteile === 1 ? 'Bauteil' : 'Bauteile'}`,
        { gesperrt: ganzAus || alleBtAus, titel: `Pins der Bauteile „${i.name}“` }) : null,
      i.plaene ? teilSchalter(`lt:${s}`, ltText, { gesperrt: ganzAus || alleLtAus, titel: `${ltText} „${i.name}“` }) : null);
    let inhalt = null;
    if (offen) {
      const typen = [...i.typen.entries()].map(([id, n]) => [z.typen.get(id), n]).filter(([t]) => t).sort((a, b) => b[1] - a[1]);
      const leitungen = !i.plaene ? null : i.medien.length
        ? el('div', { class: 'ebenen-liste' }, [...i.medien]
          .sort((a, b) => (nurKg ? a.name.localeCompare(b.name, 'de') : b.segmente - a.segmente))
          .map((m) => haken(`med:${m.schluessel}`, m.name, { farbe: m.farbe, gesperrt: ltAus, klasse: 'medium' })))
        : el('p', { class: 'hinweistext', text: z.leitungenLaden ? `${ltText} werden geladen …`
          : `Die ${nurKg ? kgText : 'Medien'} erscheinen, sobald ein Geschoss mit TGA-Plan dieses Gewerks zu sehen ist.` });
      inhalt = el('div', { class: 'gewerk-inhalt' },
        i.plaene ? el('h5', { text: nurKg ? kgText : 'Leitungen' }) : null, leitungen,
        typen.length ? el('h5', { text: 'Bauteile' }) : null,
        typen.length ? el('div', { class: 'ebenen-liste' }, typen.map(([t, n]) => haken(`typ:${s}:${t.id}`, t.name, {
          punkt: el('span', { class: 'typ-punkt klein', style: { '--farbe': t.farbe }, 'aria-hidden': 'true' }), anzahl: n, gesperrt: btAus,
        }))) : null);
    }
    return el('section', { class: `gewerk${ganzAus ? ' aus' : ''}` },
      el('div', { class: 'gewerk-kopf' },
        el('label', { class: 'ebene', title: `${i.name}${i.kg ? ` (KG ${i.kg})` : ''}` }, cb,
          el('i', { class: 'gewerk-punkt', style: { '--farbe': i.farbe }, 'aria-hidden': 'true' }),
          el('strong', { text: i.name })),
        anlagenKnopf(i),
        legendenKnopf(i),
        el('button', {
          class: 'gewerk-auf', type: 'button', 'aria-expanded': String(offen), 'aria-label': `${i.name} ${offen ? 'zuklappen' : 'aufklappen'}`,
          onclick: () => { if (offen) offeneGewerke.delete(s); else offeneGewerke.add(s); zeichneEbenen(); },
        }, offen ? '▾' : '▸')),
      teile, inhalt);
  });

  const option = (an, text, titel, beiAenderung) => {
    const cb = el('input', { type: 'checkbox', checked: an });
    cb.addEventListener('change', () => beiAenderung(cb.checked));
    return el('label', { class: 'ebene', title: titel }, cb, el('span', { class: 'ebene-text', text }));
  };
  const anzeige = el('section', { class: 'ebenen-gruppe' }, el('h4', { text: 'Anzeige' }),
    el('div', { class: 'ebenen-liste' },
      option(z.leitungenAlle, 'Leitungen aller sichtbaren Geschosse (3D)', 'Sonst nur die Leitungen des gewählten Geschosses',
        (an) => { z.leitungenAlle = an; speicher('leitungen_alle', an ? '1' : '0'); wendeEbenenAn(); }),
      option(z.optionen.andereBauteile, 'Bauteile anderer Geschosse (3D)', 'Sonst nur die Pins des gewählten Geschosses',
        (an) => { z.optionen.andereBauteile = an; speicher('pins_andere', an ? '1' : '0'); wendeEbenenAn(); }),
      option(z.filter.ausserBetrieb, 'Bauteile „außer Betrieb“', null,
        (an) => { z.filter.ausserBetrieb = an; speicher('zeige_ausser_betrieb', an ? '1' : '0'); wendeEbenenAn(); })));

  const oben = pop.scrollTop;
  setze(pop,
    el('div', { class: 'ebenen-kopf' },
      el('strong', { text: 'Ebenen' }),
      el('button', { class: 'icon klein', type: 'button', 'aria-label': 'Schließen', onclick: () => zeigeEbenenFenster(false) }, '✕')),
    netzAbschnitt(),
    gebaeude,
    gewerke.length ? el('section', { class: 'ebenen-gruppe' }, el('h4', { text: 'Gewerke' }),
      el('div', { class: 'gewerk-teile alle' }, el('span', { text: 'Alle:' }),
        teilSchalter('bt:*', 'Bauteile', { titel: 'Pins aller Gewerke – ausgewählte und hervorgehobene bleiben sichtbar' }),
        teilSchalter('lt:*', 'Leitungen', { titel: 'Leitungen aller Gewerke' })),
      gewerke) : null,
    anzeige,
    z.netz || z.zaehler || z.geraeteHervor ? null : zaehlerKnopf(),
    aus.size ? el('button', { class: 'knopf', type: 'button', onclick: () => setzeEbenenAus(new Set()) }, 'Alle Ebenen zeigen') : null,
  );
  pop.scrollTop = oben;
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
  if (!a && begehung.aktiv) {
    // Begehung: Fassadenelement wie sonst, Boden antippen = hingehen
    const i = viewer.elementBei(cx, cy);
    if (i !== null) { app.zeigeFassadenelement(i); return; }
    begehung.tippe(cx, cy);
    return;
  }
  if (!a) {
    // Übersicht „Leitungen nach Anlage“: Leitung angetippt → Anlage wählen
    if (z.netz?.art === 'anlagen' && z.netz.waehle) {
      const i = viewer.netzIndexBei(cx, cy);
      if (i !== null) { z.netz.waehle(i, { vonPlan: true }); return; }
    }
    // Fassadenelement der Außenhaut angetippt (nur 3D, Hülle sichtbar)
    const i = viewer.elementBei(cx, cy);
    if (i !== null) { app.zeigeFassadenelement(i); return; }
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

// Raum-Link: ?raum=EG-208 startet die Begehung dort (Raum-Etikett); Parameter danach entfernen wie ?b=
function raumLink() {
  const quellen = [];
  try { if (window.top !== window) quellen.push(window.top.location); } catch (_) { /* fremder Ursprung */ }
  quellen.push(window.location);
  for (const ort of quellen) {
    const r = new URLSearchParams(ort.search).get('raum');
    if (r && r.trim()) {
      z.deepLink = { quelle: ort === window.location ? 'iframe' : 'haupt-url', wert: `raum=${r}` };
      try {
        const u = new URL(ort.href);
        u.searchParams.delete('raum');
        const h = ort === window.location ? window.history : window.top.history;
        h.replaceState(h.state, '', u.pathname + u.search + u.hash);
      } catch (_) { /* nicht schlimm */ }
      return r.trim().slice(0, 40);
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
  $('#btn-geschoss').addEventListener('click', () => zeigeGeschossListe(!geschossListeOffen()));
  // Handy: Tipp in die Bühne schließt die aufgeklappte Geschossliste
  leinwand.addEventListener('pointerdown', () => { if (handyBreite() && geschossListeOffen()) zeigeGeschossListe(false); });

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
  $('#btn-anlagen').addEventListener('click', () => app.zeigeAnlagen());
  $('#fab-neu').addEventListener('click', () => app.starteSetzen());
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    if (!$('#ebenen').hidden) zeigeEbenenFenster(false);
    else if (handyBreite() && geschossListeOffen()) zeigeGeschossListe(false);
    else if (z.aktion) app.beendeAktion();
    else if (begehung.aktiv && !e.target?.closest?.('input, textarea, select')) app.beendeBegehung();
  });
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
  if (speicher('geschossleiste') === '0') $('#haupt').classList.add('liste-zu');
  $('#btn-geschoss').setAttribute('aria-expanded', String(geschossListeOffen()));
  setzeStapel({});
  wendeEbenenAn();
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
  const raum = raumLink();
  if (k) app.zeigeKennung(k);
  else if (raum) app.begeheRaum(raum);
}

start();
