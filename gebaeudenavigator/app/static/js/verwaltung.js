// verwaltung.js – Vollbild-Verwaltung: Gebäude, Geschosse & Pläne (inkl. Layer-Dialog),
// Bauteiltypen, Anlagen, Etiketten, Diagnose.

import * as api from './api.js';
import { el, setze, $, toast, fehler, zahl, datum, auswahl, speicher } from './dom.js';
import { kameraTest } from './scanner.js';
import { zeigeLegende } from './legende.js';
import { anlagenBaum, anlageFormular, gewerkWahl, gewerkName } from './anlagen.js';

const ROLLEN = [['wand', 'Wand (3D hochziehen)'], ['linie', 'Linie'], ['detail', 'Detail (nur aktives Geschoss)'], ['aus', 'ausblenden']];
// TGA-Pläne: keine Wände (die kommen aus dem Architekturplan), dafür Leitungen farbig nach Medium
const ROLLEN_TGA = [['leitung', 'Leitung/Ebene (farbig)'], ['linie', 'Linie (grau)'], ['detail', 'Detail (blass)'], ['aus', 'ausblenden']];
const ARTEN = [['architektur', 'Architektur'], ['tga-san', 'TGA Sanitär (Wasser/Gas)'], ['tga-hzg', 'TGA Heizung'],
  ['tga-klt', 'TGA Kälte'], ['tga-rlt', 'TGA Lüftung'], ['tga-elt', 'TGA Elektro (Starkstrom)'], ['tga-fm', 'TGA Fernmelde/IT'],
  ['tga-msr', 'TGA Gebäudeautomation'], ['tga-hls', 'TGA Heizung/Lüftung/Sanitär'], ['deckenspiegel', 'Deckenspiegel (Höhen)'],
  ['sonstiges', 'Sonstiges']];
const STATUS = { neu: ['wartet', 'laeuft'], laeuft: ['wird umgewandelt …', 'laeuft'], fertig: ['fertig', 'ok'], fehler: ['Fehler', 'fehler'] };
// Umwandlungen laufen nacheinander (Warteschlange auf dem Server): „wartet (2 davor)“
const statusText = (x) => {
  const [text, klasse] = STATUS[x.status] || [x.status, ''];
  return [x.status === 'neu' && x.vor > 0 ? `${text} (${x.vor} davor)` : text, klasse];
};
// Plansatz Laeiszhalle (Übersichtsgrundrisse UG 3 … DG); Höhen nur geschätzt
const VORLAGE = [
  ['Untergeschoss 3', 'UG3', -12], ['Untergeschoss 2', 'UG2', -8], ['Untergeschoss 1', 'UG1', -4],
  ['Erdgeschoss', 'EG', 0], ['1. Obergeschoss', '1OG', 4.5], ['2. Obergeschoss', '2OG', 9], ['Dachgeschoss (3.OG)', 'DG', 13.5],
];

let app = null;
let reiter = null;
let abfrage = null;           // Timer für laufende Umwandlungen
let geaendert = false;        // Szene beim Schließen neu laden?

export function oeffneVerwaltung(a, start) {
  app = a;
  geaendert = false;
  const darf = !!app.z.info?.darf_bearbeiten;
  const reiterListe = darf
    ? [['gebaeude', 'Gebäude'], ['plaene', 'Geschosse & Pläne'], ['typen', 'Bauteiltypen'], ['anlagen', 'Anlagen'],
      ['aks', 'AKS-Import'], app.z.info?.em_konfiguriert ? ['zaehler', 'EM-Zähler'] : null,
      ['etiketten', 'Etiketten'], ['diagnose', 'Diagnose']].filter(Boolean)
    : [['etiketten', 'Etiketten'], ['diagnose', 'Diagnose']];
  const vb = $('#vollbild');
  const leiste = el('div', { class: 'reiter', role: 'tablist' });
  const inhalt = el('div', { class: 'vb-inhalt' });
  setze(vb,
    el('div', { class: 'vb-kopf' },
      // Geschosse, Anlagen und Etiketten gelten fürs geöffnete Gebäude → im Kopf zeigen
      el('h2', { text: `Verwaltung · ${app.z.gebaeude?.name || ''}` }),
      el('span', { class: 'hinweistext', text: `${app.z.info?.benutzer?.anzeige || ''} · v${api.version}` }),
      el('button', { class: 'icon klein', type: 'button', 'aria-label': 'Schließen', onclick: schliessen }, '✕')),
    leiste, inhalt);
  vb.hidden = false;

  const zeigeReiter = (schluessel) => {
    reiter = schluessel;
    speicher('verwaltung_reiter', schluessel);
    for (const b of leiste.children) b.classList.toggle('aktiv', b.dataset.r === schluessel);
    clearTimeout(abfrage);
    setze(inhalt, el('p', { class: 'hinweistext', text: 'Lade …' }));
    const f = { gebaeude: zeigeGebaeude, plaene: zeigePlaene, typen: zeigeTypen, anlagen: zeigeAnlagen, aks: zeigeAks,
      zaehler: zeigeEmZuordnung, etiketten: zeigeEtiketten, diagnose: zeigeDiagnose }[schluessel];
    f(inhalt).catch((e) => { fehler(e); setze(inhalt, el('p', { class: 'warnung', text: e.message })); });
  };
  setze(leiste, reiterListe.map(([k, t]) => el('button', { type: 'button', role: 'tab', dataset: { r: k }, onclick: () => zeigeReiter(k) }, t)));
  const gemerkt = start || speicher('verwaltung_reiter');
  zeigeReiter(reiterListe.some(([k]) => k === gemerkt) ? gemerkt : reiterListe[0][0]);
}

async function schliessen() {
  clearTimeout(abfrage);
  const vb = $('#vollbild');
  vb.hidden = true;
  vb.replaceChildren();
  if (geaendert) {
    try { await app.ladeSzene({ einpassen: !app.viewer.hatIrgendeinPlan() }); } catch (e) { fehler(e); }
  }
}

function abschnitt(titel, ...kinder) {
  return el('section', {}, titel ? el('h3', { text: titel }) : null, ...kinder);
}

function knopf(text, onclick, klasse = '') {
  return el('button', { class: `knopf ${klasse}`.trim(), type: 'button', onclick }, text);
}

async function mitSperre(knopfEl, f) {
  knopfEl.disabled = true;
  try { return await f(); } finally { knopfEl.disabled = false; }
}

// --- Gebäude ------------------------------------------------------------------

async function zeigeGebaeude(ziel) {
  const liste = await api.get('/api/gebaeude');
  if (reiter !== 'gebaeude') return;
  const aktiv = app.z.gebaeude?.id;
  // nach dem Wechsel die Verwaltung fürs neue Gebäude neu aufbauen (Kopf, Reiter)
  const wechsle = async (id, naechster) => {
    await app.wechsleGebaeude(id);
    oeffneVerwaltung(app, naechster);
  };
  const zeilen = liste.map((g) => {
    const name = el('input', { type: 'text', value: g.name, maxlength: 80 });
    const kurz = el('input', {
      type: 'text', value: g.kurz, maxlength: 6, size: 6, autocapitalize: 'characters', disabled: g.kurz_fest,
      title: g.kurz_fest ? 'Steht schon in Kennungen bzw. auf Etiketten – bleibt fest.' : 'Präfix der Kennungen, z. B. LH → LH-0042',
    });
    const speichern = knopf('Speichern', async () => mitSperre(speichern, async () => {
      try {
        const daten = { name: name.value.trim() };
        if (!g.kurz_fest) daten.kurz = kurz.value.trim();
        await api.patch(`/api/gebaeude/${g.id}`, daten);
        if (g.id === aktiv) geaendert = true;
        toast(`${daten.name} gespeichert.`);
        zeigeGebaeude(ziel);
      } catch (e) { fehler(e); }
    }));
    const leer = !g.anzahl_geschosse && !g.anzahl_bauteile && !g.anzahl_anlagen;
    const loeschen = leer && liste.length > 1 ? knopf('Löschen', async () => {
      if (!confirm(`Gebäude „${g.name}“ löschen?`)) return;
      try {
        await api.del(`/api/gebaeude/${g.id}`);
        if (g.id === aktiv) await wechsle(liste.find((x) => x.id !== g.id).id, 'gebaeude');
        else zeigeGebaeude(ziel);
      } catch (e) { fehler(e); }
    }, 'gefahr') : null;
    const oeffnen = g.id === aktiv ? el('span', { class: 'hinweistext', text: 'geöffnet' })
      : knopf('Öffnen', async (ev) => mitSperre(ev.currentTarget, () => wechsle(g.id, 'gebaeude').catch(fehler)));
    const n = (zahl1, eins, viele) => `${zahl1} ${zahl1 === 1 ? eins : viele}`;
    const zahlen = [n(g.anzahl_geschosse, 'Geschoss', 'Geschosse'), n(g.anzahl_bauteile, 'Bauteil', 'Bauteile'),
      n(g.anzahl_anlagen, 'Anlage', 'Anlagen')].join(' · ');
    return el('tr', { class: g.id === aktiv ? 'aktiv' : '' },
      el('td', {}, name), el('td', {}, kurz), el('td', { class: 'hinweistext', text: zahlen }),
      el('td', {}, el('div', { class: 'knoepfe' }, speichern, oeffnen, loeschen)));
  });

  const neu = {
    name: el('input', { type: 'text', placeholder: 'Neues Gebäude', maxlength: 80 }),
    kurz: el('input', { type: 'text', placeholder: 'Kürzel', maxlength: 6, size: 6, autocapitalize: 'characters' }),
  };
  const anlegen = knopf('Anlegen', async () => mitSperre(anlegen, async () => {
    if (!neu.name.value.trim() || !neu.kurz.value.trim()) { toast('Name und Kürzel angeben.', 'fehler'); return; }
    try {
      const g = await api.post('/api/gebaeude', { name: neu.name.value.trim(), kurz: neu.kurz.value.trim() });
      toast(`${g.name} angelegt – jetzt Geschosse anlegen und Pläne hochladen.`, 'info', 6000);
      await wechsle(g.id, 'plaene');
    } catch (e) { fehler(e); }
  }), 'primaer');

  setze(ziel, abschnitt('Gebäude',
    el('p', { class: 'hinweistext', text: 'Jedes Gebäude hat eigene Geschosse, Pläne, Anlagen und Bauteile. Das Kürzel steht vor jeder Kennung (LH-0042) und damit auf den QR-Etiketten – es lässt sich nur ändern, solange im Gebäude noch keine Kennung vergeben ist. Bauteiltypen gelten für alle Gebäude.' }),
    el('div', { class: 'scroll-x' }, el('table', { class: 'tabelle' },
      el('thead', {}, el('tr', {}, ['Name', 'Kürzel', 'Inhalt', ''].map((t) => el('th', { text: t })))),
      el('tbody', {}, zeilen,
        el('tr', {}, el('td', {}, neu.name), el('td', {}, neu.kurz), el('td', {}), el('td', {}, anlegen)))))));
}

// --- Geschosse & Pläne ---------------------------------------------------------

async function zeigePlaene(ziel) {
  const z = app.z;
  const [geschosse, plaene, netz, em, legenden, hoehen, huelle] = await Promise.all([
    api.get(`/api/szene${api.qs({ gebaeude_id: z.gebaeude.id })}`).then((s) => s.geschosse),
    api.get(`/api/plaene${api.qs({ gebaeude_id: z.gebaeude.id })}`),
    api.get(`/api/netz${api.qs({ gebaeude_id: z.gebaeude.id })}`).catch(() => null),
    z.info?.em_konfiguriert ? api.get('/api/em/status').catch(() => null) : Promise.resolve({ konfiguriert: false }),
    api.get(`/api/legenden${api.qs({ gebaeude_id: z.gebaeude.id })}`).catch(() => []),
    api.get(`/api/hoehen${api.qs({ gebaeude_id: z.gebaeude.id })}`).catch(() => null),
    api.get(`/api/huelle/kurz${api.qs({ gebaeude_id: z.gebaeude.id })}`).catch(() => null),
  ]);
  if (reiter !== 'plaene') return;

  // Geschoss-Tabelle
  const zeilen = geschosse.map((g) => {
    const f = {
      name: el('input', { type: 'text', value: g.name, maxlength: 60 }),
      kurz: el('input', { type: 'text', value: g.kurz, maxlength: 10 }),
      sortierung: el('input', { type: 'number', value: g.sortierung, step: 1 }),
      hoehe_m: el('input', { type: 'number', value: g.hoehe_m, step: 0.01 }),
      geschosshoehe_m: el('input', { type: 'number', value: g.geschosshoehe_m, step: 0.01, min: 0.6 }),
      auf_dach: el('input', { type: 'checkbox', checked: !!g.auf_dach,
        title: 'Plan-Ebenen, Geräte und Bauteile liegen auf der Dachfläche der Außenhaut (Höhe je Stelle)' }),
    };
    const speichern = knopf('Speichern', async () => mitSperre(speichern, async () => {
      try {
        await api.patch(`/api/geschosse/${g.id}`, {
          name: f.name.value.trim(), kurz: f.kurz.value.trim(), sortierung: Number(f.sortierung.value),
          hoehe_m: Number(f.hoehe_m.value), geschosshoehe_m: Number(f.geschosshoehe_m.value), auf_dach: f.auf_dach.checked,
        });
        geaendert = true;
        toast(`${f.kurz.value} gespeichert.`);
      } catch (e) { fehler(e); }
    }));
    const loeschen = knopf('Löschen', async () => {
      if (!confirm(`Geschoss „${g.name}“ mit allen Plänen löschen? (Nur möglich, wenn keine Bauteile darauf liegen.)`)) return;
      try { await api.del(`/api/geschosse/${g.id}`); geaendert = true; zeigePlaene(ziel); } catch (e) { fehler(e); }
    }, 'gefahr');
    return el('tr', {}, el('td', {}, f.name), el('td', {}, f.kurz), el('td', {}, f.sortierung),
      el('td', {}, f.hoehe_m), el('td', {}, f.geschosshoehe_m), el('td', { class: 'mitte' }, f.auf_dach),
      el('td', {}, el('div', { class: 'knoepfe' }, speichern, loeschen)));
  });

  const neu = {
    name: el('input', { type: 'text', placeholder: 'z. B. 2. Obergeschoss', maxlength: 60 }),
    kurz: el('input', { type: 'text', placeholder: '2OG', maxlength: 10 }),
    sortierung: el('input', { type: 'number', value: geschosse.length ? Math.max(...geschosse.map((g) => g.sortierung)) + 1 : 0, step: 1 }),
    hoehe_m: el('input', { type: 'number', value: 0, step: 0.01 }),
    geschosshoehe_m: el('input', { type: 'number', value: 3.5, step: 0.01, min: 0.6 }),
  };
  const anlegen = knopf('Anlegen', async () => mitSperre(anlegen, async () => {
    if (!neu.name.value.trim() || !neu.kurz.value.trim()) { toast('Name und Kürzel angeben.', 'fehler'); return; }
    try {
      await api.post('/api/geschosse', {
        gebaeude_id: z.gebaeude.id, name: neu.name.value.trim(), kurz: neu.kurz.value.trim(),
        sortierung: Number(neu.sortierung.value), hoehe_m: Number(neu.hoehe_m.value), geschosshoehe_m: Number(neu.geschosshoehe_m.value),
      });
      geaendert = true;
      zeigePlaene(ziel);
    } catch (e) { fehler(e); }
  }), 'primaer');

  // Vorlage nur für die Laeiszhalle (deren Plansatz); andere Gebäude legen ihre Geschosse selbst an
  const vorlage = geschosse.length ? null : z.gebaeude.kurz !== 'LH'
    ? el('div', { class: 'warnung', text: `${z.gebaeude.name}: noch keine Geschosse – unten in der Tabelle anlegen (von unten nach oben).` })
    : el('div', { class: 'warnung' },
    'Noch keine Geschosse. ',
    knopf('Vorlage Laeiszhalle anlegen (UG 3 … DG)', async (ev) => mitSperre(ev.currentTarget, async () => {
      try {
        for (const [i, [name, kurz, hoehe]] of VORLAGE.entries()) {
          await api.post('/api/geschosse', { gebaeude_id: z.gebaeude.id, name, kurz, sortierung: i, hoehe_m: hoehe, geschosshoehe_m: 4 });
        }
        geaendert = true;
        toast('Geschosse angelegt – Höhen bitte aus Schnitt/Plankopf korrigieren.', 'info', 6000);
        zeigePlaene(ziel);
      } catch (e) { fehler(e); }
    })),
    el('div', { class: 'hinweistext', text: 'Die Höhen (OKFF) sind nur geschätzt und müssen danach angepasst werden.' }));

  const geschossTabelle = abschnitt('Geschosse',
    vorlage,
    el('p', { class: 'hinweistext', text: 'Höhe = Oberkante Fertigfußboden (OKFF) in m relativ zum EG; Geschosshöhe = Wandhöhe in 3D. Sortierung bestimmt die Reihenfolge von unten nach oben. „Auf Dach“: das Geschoss liegt auf der Dachfläche der Außenhaut (z. B. die Dachaufsicht).' }),
    el('div', { class: 'scroll-x' }, el('table', { class: 'tabelle' },
      el('thead', {}, el('tr', {}, ['Name', 'Kürzel', 'Sortierung', 'Höhe OKFF (m)', 'Geschosshöhe (m)', 'Auf Dach', ''].map((t) => el('th', { text: t })))),
      el('tbody', {}, zeilen,
        el('tr', {}, el('td', {}, neu.name), el('td', {}, neu.kurz), el('td', {}, neu.sortierung), el('td', {}, neu.hoehe_m),
          el('td', {}, neu.geschosshoehe_m), el('td', {}), el('td', {}, anlegen))))));

  // Pläne je Geschoss
  const planListe = geschosse.map((g) => {
    const eigene = plaene.filter((p) => p.geschoss_id === g.id);
    const datei = el('input', { type: 'file', accept: '.dwg,.dxf', hidden: true });
    // zuletzt gewaehlte Art merken (ganzer TGA-Plansatz nacheinander)
    const art = auswahl(ARTEN, ARTEN.some(([k]) => k === speicher('plan_art')) ? speicher('plan_art') : 'architektur');
    art.addEventListener('change', () => speicher('plan_art', art.value));
    const hoch = knopf('DWG/DXF hochladen …', () => datei.click(), 'primaer');
    const fortschritt = el('span', { class: 'hinweistext' });
    datei.addEventListener('change', async () => {
      const d = datei.files[0];
      if (!d) return;
      const form = new FormData();
      form.append('geschoss_id', g.id);
      form.append('art', art.value);
      form.append('datei', d);
      hoch.disabled = true;
      fortschritt.textContent = `Lade ${d.name} hoch (${zahl(d.size / 1e6, 1)} MB) …`;
      try {
        await api.api('/api/plaene', { methode: 'POST', form });
        geaendert = true;
        toast('Hochgeladen – Umwandlung läuft.');
        zeigePlaene(ziel);
      } catch (e) {
        fehler(e);
        fortschritt.textContent = '';
      } finally { hoch.disabled = false; datei.value = ''; }
    });
    return el('div', { class: 'plan-geschoss' },
      el('h4', {}, `${g.kurz} – ${g.name}`),
      eigene.length ? el('ul', { class: 'liste' }, eigene.map((p) => planZeile(p, ziel)))
        : el('p', { class: 'hinweistext', text: 'Noch kein Plan.' }),
      app.z.info.dwg_verfuegbar ? null : el('p', { class: 'warnung', text: 'DWG-Umwandlung ist hier nicht verfügbar – bitte DXF hochladen.' }),
      el('div', { class: 'knoepfe' }, art, hoch, fortschritt, datei));
  });

  setze(ziel, geschossTabelle, abschnitt('Pläne', el('p', {
    class: 'hinweistext',
    text: 'Je Geschoss den Architektur-Grundriss hochladen (DWG bis 150 MB oder DXF). Danach unter „Layer“ festlegen, was Wand ist und was ausgeblendet wird. Alle Geschosse müssen im selben Koordinatensystem liegen. TGA-Pläne (Art „TGA …“) erscheinen nicht im Modell – aus ihnen übernimmt der Reiter „AKS-Import“ Anlagen und Bauteile.',
  }), planListe), hoehenAbschnitt(hoehen, ziel), huellenAbschnitt(huelle, ziel), legendenAbschnitt(legenden, ziel), netzAbschnitt(netz, ziel),
  verknuepfungsAbschnitt(netz, em, ziel));

  const laeuft = (x) => x.status === 'laeuft' || x.status === 'neu';
  if (plaene.some(laeuft) || legenden.some(laeuft) || netz?.zustand === 'laeuft') {
    abfrage = setTimeout(() => { if (reiter === 'plaene' && !$('#vollbild').hidden) zeigePlaene(ziel); }, 2500);
  }
}

// Außenhaut: Import (JSON gn-huelle-1), Zusammenfassung, Höhenpunkte der Dachfläche von Hand
function huellenAbschnitt(k, ziel) {
  const gid = app.z.gebaeude.id;
  const datei = el('input', { type: 'file', accept: '.json,application/json', hidden: true });
  const hoch = knopf(k ? 'Neue Daten importieren …' : 'Außenhaut importieren (JSON) …', () => datei.click(), k ? '' : 'primaer');
  datei.addEventListener('change', async () => {
    const d = datei.files[0];
    datei.value = '';
    if (!d) return;
    if (k && !confirm('Die vorhandene Außenhaut wird ersetzt (auch von Hand gesetzte Höhenpunkte). Weiter?')) return;
    try {
      const daten = JSON.parse(await d.text());
      const erg = await mitSperre(hoch, () => api.put(`/api/huelle${api.qs({ gebaeude_id: gid })}`, daten));
      geaendert = true;
      toast(`Außenhaut übernommen: ${erg.kante} Kantenpunkte, ${erg.punkte} Höhenpunkte, ${erg.elemente} Fassadenelemente.`, 'info', 6000);
      zeigePlaene(ziel);
    } catch (e) { fehler(e instanceof SyntaxError ? new Error('Keine gültige JSON-Datei.') : e); }
  });
  const loeschen = k ? knopf('Löschen', async () => {
    if (!confirm('Außenhaut des Gebäudes löschen?')) return;
    try { await api.del(`/api/huelle${api.qs({ gebaeude_id: gid })}`); geaendert = true; zeigePlaene(ziel); } catch (e) { fehler(e); }
  }, 'gefahr') : null;
  const info = k ? el('dl', { class: 'eigenschaften' },
    [['Dachkante', `${zahl(k.kante, 0)} Punkte`], ['Höhenpunkte', zahl(k.punkte, 0)], ['Dachfläche', `${zahl(k.dreiecke, 0)} Dreiecke`],
      ['Höhe', `${zahl(k.z_min)} … ${zahl(k.z_max)} m`], ['Fassadenelemente', zahl(k.elemente, 0)],
      ['Quelle', k.quelle || '–'], ['Stand', `${datum(k.geaendert_am)} · ${k.geaendert_von || ''}`]]
      .map(([a, b]) => [el('dt', { text: a }), el('dd', { text: String(b) })]))
    : el('p', { class: 'hinweistext', text: 'Noch keine Außenhaut.' });
  // Höhenpunkte: erst beim Aufklappen laden
  const punkteBox = el('div', {});
  const ladePunkte = async () => {
    try {
      const d = await api.get(`/api/huelle${api.qs({ gebaeude_id: gid })}`);
      const f = { name: el('input', { type: 'text', placeholder: 'Bezeichnung', maxlength: 80 }),
        x: el('input', { type: 'number', step: 0.01, placeholder: 'x' }), y: el('input', { type: 'number', step: 0.01, placeholder: 'y' }),
        z: el('input', { type: 'number', step: 0.01, placeholder: 'Höhe' }) };
      const neu = knopf('Hinzufügen', async () => mitSperre(neu, async () => {
        const w = { name: f.name.value.trim(), x: Number(f.x.value), y: Number(f.y.value), z: Number(f.z.value) };
        if ([f.x, f.y, f.z].some((i) => i.value === '')) { toast('x, y und Höhe angeben.', 'fehler'); return; }
        try { await api.post(`/api/huelle/punkte${api.qs({ gebaeude_id: gid })}`, w); geaendert = true; zeigePlaene(ziel); } catch (e) { fehler(e); }
      }), 'primaer');
      setze(punkteBox,
        el('p', { class: 'hinweistext', text: 'Lage in Gebäudekoordinaten (m, wie „Messen“), Höhe wie die Geschosshöhen. Grate als Punktreihe angeben – die Fläche wird zwischen den Punkten eben aufgespannt.' }),
        el('div', { class: 'scroll-x' }, el('table', { class: 'tabelle' },
          el('thead', {}, el('tr', {}, ['Bezeichnung', 'x', 'y', 'Höhe', ''].map((t) => el('th', { text: t })))),
          el('tbody', {}, d.punkte.map((p, i) => el('tr', {}, el('td', { text: p.name || '–' }), el('td', { text: zahl(p.x) }),
            el('td', { text: zahl(p.y) }), el('td', { text: zahl(p.z) }),
            el('td', {}, knopf('Löschen', async () => {
              try {
                await api.del(`/api/huelle/punkte/${i}${api.qs({ gebaeude_id: gid, name: p.name })}`);
                geaendert = true; zeigePlaene(ziel);
              } catch (e) { fehler(e); }
            }, 'klein')))),
          el('tr', {}, el('td', {}, f.name), el('td', {}, f.x), el('td', {}, f.y), el('td', {}, f.z), el('td', {}, neu))))));
    } catch (e) { fehler(e); }
  };
  const details = k ? el('details', {}, el('summary', { text: `Höhenpunkte der Dachfläche (${k.punkte})` }), punkteBox) : null;
  details?.addEventListener('toggle', () => { if (details.open && !punkteBox.childElementCount) ladePunkte(); });
  return abschnitt('Außenhaut (Fassade und Dach)',
    el('p', { class: 'hinweistext', text: 'Dachkante entlang der Fassade, Höhenpunkte der Dachfläche und Fassadenelemente als JSON (Format gn-huelle-1, Lagen in Gebäudekoordinaten, Höhen wie die Geschosshöhen). In 3D zu sehen als Ebene „Außenhaut“; Geschosse mit „Auf Dach“ folgen der Dachfläche.' }),
    info, details, el('div', { class: 'knoepfe' }, hoch, loeschen, datei));
}

// Höhen aus Deckenspiegeln: OKFF-Vorschläge je Geschoss (erst auf Knopfdruck übernommen) und
// Bauteile „an der Decke“ (Typ-Merkmal) auf die Deckenhöhe ihres Standorts
const m2 = (v) => (v == null ? '–' : zahl(v, 2));
const anders = (a, b) => b != null && Math.abs(a - b) > 0.005;

function hoehenAbschnitt(st, ziel) {
  if (!st || !st.deckenspiegel) {
    return abschnitt('Höhen aus Deckenspiegeln', el('p', { class: 'hinweistext',
      text: 'Deckenspiegel mit Höhenkoten (OKFF, UKRD, UKAD) als Art „Deckenspiegel (Höhen)“ hochladen. Daraus kommen Vorschläge für die Geschosshöhen; Leuchten- und Melder-Ebenen der Elektropläne und Bauteile „an der Decke“ bekommen die Deckenhöhe.' }));
  }
  const uebernimm = async (knopfEl, ids, text) => mitSperre(knopfEl, async () => {
    try {
      const r = await api.post('/api/hoehen/uebernehmen', { gebaeude_id: app.z.gebaeude.id, geschoss_ids: ids });
      geaendert = true;
      toast(text || `${r.geschosse} Geschoss(e) übernommen.`);
      zeigePlaene(ziel);
    } catch (e) { fehler(e); }
  });
  const offen = st.geschosse.filter((g) => anders(g.hoehe_m, g.vorschlag_hoehe_m) || anders(g.geschosshoehe_m, g.vorschlag_geschosshoehe_m));
  const zeilen = [...st.geschosse].reverse().map((g) => {
    const neuH = anders(g.hoehe_m, g.vorschlag_hoehe_m);
    const neuGh = anders(g.geschosshoehe_m, g.vorschlag_geschosshoehe_m);
    const k = neuH || neuGh ? knopf('Übernehmen', (ev) => uebernimm(ev.currentTarget, [g.id], `${g.kurz} übernommen.`)) : null;
    const wert = (jetzt, vorschlag, neu) => el('td', { class: 'zahl' }, m2(jetzt),
      neu ? el('div', { class: 'vorschlag', text: `→ ${m2(vorschlag)}` }) : null);
    return el('tr', {},
      el('td', { text: g.kurz }),
      el('td', { class: 'zahl', text: g.koten ? `${g.koten}` : g.plaene ? '0' : '–' }),
      el('td', { class: 'zahl', title: g.quelle ? `${g.quelle} (${g.anzahl}×)` : '' }, m2(g.okff),
        g.quelle && g.quelle !== 'OKFF-Koten' ? el('div', { class: 'hinweistext', text: g.quelle }) : null,
        g.koten && g.okff == null ? el('div', { class: 'hinweistext', text: 'keine Fußbodenkote – Höhe von Hand' }) : null),
      wert(g.hoehe_m, g.vorschlag_hoehe_m, neuH),
      wert(g.geschosshoehe_m, g.vorschlag_geschosshoehe_m, neuGh),
      el('td', { class: 'zahl', title: g.decken_koten ? `${g.decken_koten} Koten mit UKAD/UKRD` : '' }, m2(g.decke_median)),
      el('td', {}, k));
  });
  const alle = offen.length ? knopf(`Alle Vorschläge übernehmen (${offen.length})`, (ev) => uebernimm(ev.currentTarget, null), 'primaer') : null;
  const b = st.bauteile;
  const decke = knopf(`Bauteile an der Decke auf Deckenhöhe setzen (${b.gesetzt})`, (ev) => mitSperre(ev.currentTarget, async () => {
    if (!confirm(`${b.gesetzt} Bauteile („an der Decke“, noch auf 1,0 m) auf die Deckenhöhe aus den Deckenspiegeln setzen?`)) return;
    try {
      const r = await api.post('/api/hoehen/bauteile', { gebaeude_id: app.z.gebaeude.id });
      geaendert = true;
      toast(`${r.gesetzt} Bauteile auf Deckenhöhe gesetzt.`);
      zeigePlaene(ziel);
    } catch (e) { fehler(e); }
  }));
  decke.disabled = !b.gesetzt;
  const rest = [b.ohne_koten ? `${b.ohne_koten} ohne Deckenspiegel im Geschoss` : '', b.von_hand ? `${b.von_hand} von Hand in der Höhe geändert (bleiben)` : '']
    .filter(Boolean).join(' · ');
  return abschnitt('Höhen aus Deckenspiegeln',
    el('p', { class: 'hinweistext', text: `${st.deckenspiegel} Deckenspiegel. OKFF = häufigste Fußbodenkote (absolut). Vorschlag Höhe = OKFF relativ zum Bezugsgeschoss (Höhe 0), Geschosshöhe = bis zur OKFF darüber. Decke = typische Höhe UKAD/UKRD über OKFF. Geändert wird erst mit „Übernehmen“.` }),
    el('div', { class: 'scroll-x' }, el('table', { class: 'tabelle' },
      el('thead', {}, el('tr', {}, ['Geschoss', 'Koten', 'OKFF (abs.)', 'Höhe (m)', 'Geschosshöhe (m)', 'Decke (m)', '']
        .map((t) => el('th', { text: t })))),
      el('tbody', {}, zeilen))),
    el('div', { class: 'knoepfe' }, alle, decke),
    el('p', { class: 'hinweistext', text: `Leuchten- und Melder-Ebenen (KG 445/454/456) der Elektropläne hängen automatisch unter der Decke. Bauteile: nur Typen mit „an der Decke“ (Reiter Bauteiltypen), die noch auf 1,0 m stehen.${rest ? ` ${rest}.` : ''}` }));
}

// Legenden: Symbolerklärung eines Plansatzes als Bild, im Ebenen-Fenster je Gewerk („Legende“)
function gewerkHaken(gewaehlt) {
  const haken = app.z.gewerke.filter((g) => g.schluessel !== 'sonst').map((g) => {
    const cb = el('input', { type: 'checkbox', value: g.schluessel, checked: gewaehlt.includes(g.schluessel) });
    return el('label', { class: 'haken' }, cb, g.kg ? `${g.name} (${g.kg})` : g.name);
  });
  const box = el('div', { class: 'haken-liste' }, haken);
  box.werte = () => haken.map((h) => h.firstChild).filter((cb) => cb.checked).map((cb) => cb.value);
  return box;
}

function legendenAbschnitt(legenden, ziel) {
  const darf = app.z.info?.darf_bearbeiten;
  const name = (s) => gewerkName(app.z.gewerke, s);
  const zeilen = legenden.map((l) => {
    const [stText, stKlasse] = statusText(l);
    const knoepfe = [];
    let form = null;
    if (l.status === 'fertig') knoepfe.push(knopf('Anzeigen', () => zeigeLegende([l], { titel: 'Legende' }), 'primaer'));
    if (darf) {
      form = el('div', { class: 'formular', hidden: true });
      const titel = el('input', { type: 'text', value: l.titel, maxlength: 120 });
      const gew = gewerkHaken(l.gewerke);
      const speichern = knopf('Speichern', async () => mitSperre(speichern, async () => {
        try {
          await api.patch(`/api/legenden/${l.id}`, { titel: titel.value.trim(), gewerke: gew.werte() });
          geaendert = true;
          zeigePlaene(ziel);
        } catch (e) { fehler(e); }
      }), 'primaer');
      setze(form, el('label', {}, 'Titel', titel), el('div', {}, el('span', { class: 'hinweistext', text: 'Zeigen bei' }), gew),
        el('div', { class: 'knoepfe' }, speichern));
      knoepfe.push(knopf('Bearbeiten', () => { form.hidden = !form.hidden; }));
      if (l.status === 'fertig' || l.status === 'fehler') {
        knoepfe.push(knopf('Neu umwandeln', async () => {
          try { await api.post(`/api/legenden/${l.id}/konvertieren`); geaendert = true; zeigePlaene(ziel); } catch (e) { fehler(e); }
        }));
      }
      knoepfe.push(knopf('Löschen', async () => {
        if (!confirm(`Legende „${l.titel}“ löschen?`)) return;
        try { await api.del(`/api/legenden/${l.id}`); geaendert = true; zeigePlaene(ziel); } catch (e) { fehler(e); }
      }, 'gefahr'));
    }
    return el('li', { class: 'plan-zeile' }, el('div', { class: 'haupt' },
      el('div', {}, l.titel, ' ', el('span', { class: `badge ${stKlasse}`, text: stText }),
        ...l.gewerke.map((s) => el('span', { class: 'badge', text: name(s) }))),
      el('div', { class: 'neben', text: `${l.dateiname} · ${l.hochgeladen_von || ''} · ${datum(l.hochgeladen_am)}` }),
      l.fehlertext ? el('div', { class: 'warnung', text: l.fehlertext }) : null,
      el('div', { class: 'knoepfe' }, knoepfe), form));
  });

  let neu = null;
  if (darf) {
    const titel = el('input', { type: 'text', placeholder: 'z. B. Legende Starkstrom', maxlength: 120 });
    const gew = gewerkHaken([]);
    const datei = el('input', { type: 'file', accept: '.dwg,.dxf', hidden: true });
    const fortschritt = el('span', { class: 'hinweistext' });
    const hoch = knopf('DWG/DXF hochladen …', () => {
      if (!titel.value.trim()) { toast('Bitte einen Titel angeben.', 'fehler'); titel.focus(); return; }
      if (!gew.werte().length) { toast('Bitte mindestens ein Gewerk wählen.', 'fehler'); return; }
      datei.click();
    }, 'primaer');
    datei.addEventListener('change', async () => {
      const d = datei.files[0];
      if (!d) return;
      const form = new FormData();
      form.append('gebaeude_id', app.z.gebaeude.id);
      form.append('titel', titel.value.trim());
      form.append('gewerke', gew.werte().join(','));
      form.append('datei', d);
      hoch.disabled = true;
      fortschritt.textContent = `Lade ${d.name} hoch (${zahl(d.size / 1e6, 1)} MB) …`;
      try {
        await api.api('/api/legenden', { methode: 'POST', form });
        geaendert = true;
        toast('Hochgeladen – die Legende wird umgewandelt.');
        zeigePlaene(ziel);
      } catch (e) {
        fehler(e);
        fortschritt.textContent = '';
      } finally { hoch.disabled = false; datei.value = ''; }
    });
    neu = el('div', { class: 'formular legende-neu' },
      el('h4', { text: 'Neue Legende' }),
      el('label', {}, 'Titel', titel),
      el('div', {}, el('span', { class: 'hinweistext', text: 'Zeigen bei' }), gew),
      el('div', { class: 'knoepfe' }, hoch, fortschritt, datei));
  }
  return abschnitt('Legenden',
    el('p', { class: 'hinweistext', text: 'Die Symbolerklärung eines Plansatzes (DWG/DXF bis 50 MB) wird als Bild gezeigt – im Fenster „Ebenen“ '
      + 'über den Knopf „Legende“ beim Gewerk. Eine Legende kann zu mehreren Gewerken gehören (z. B. Starkstrom und Fernmelde).' }),
    zeilen.length ? el('ul', { class: 'liste' }, zeilen) : el('p', { class: 'hinweistext', text: 'Noch keine Legende.' }),
    neu);
}

// Leitungsnetz aus allen TGA-Plänen (für „Bereich dahinter“): Stand + neu berechnen
const NETZ_ZUSTAND = {
  aktuell: ['aktuell', 'ok'], veraltet: ['veraltet – wird bei der nächsten Abfrage neu berechnet', 'laeuft'],
  laeuft: ['wird berechnet …', 'laeuft'], fehlt: ['noch nicht berechnet', ''], fehler: ['Fehler', 'fehler'],
};

function netzAbschnitt(st, ziel) {
  if (!st || st.zustand === 'keine_plaene') return null;
  const [zText, klasse] = NETZ_ZUSTAND[st.zustand] || [st.zustand, ''];
  const text = st.zustand === 'laeuft' && st.vor > 0 ? `wartet (${st.vor} davor)` : zText;
  const medien = Object.values(st.medien || {}).sort((a, b) => b.teile - a.teile);
  const neu = knopf('Jetzt neu berechnen', async () => mitSperre(neu, async () => {
    try {
      await api.post('/api/netz/aufbauen', { gebaeude_id: app.z.gebaeude.id });
      toast('Leitungsnetz wird berechnet.');
      zeigePlaene(ziel);
    } catch (e) { fehler(e); }
  }));
  return abschnitt('Leitungsnetz',
    el('p', { class: 'hinweistext', text: 'Aus den Rohren aller aktiven TGA-Pläne, über alle Geschosse – Grundlage für „Bereich dahinter“ '
      + 'in der Bauteil-Karte. Wird nach dem Umwandeln von TGA-Plänen automatisch neu berechnet (nach 1,5 min Ruhe).' }),
    el('dl', { class: 'eigenschaften' },
      el('dt', { text: 'Stand' }), el('dd', {}, el('span', { class: `badge ${klasse}`.trim(), text: text }),
        st.geplant ? ' (Neuberechnung geplant)' : ''),
      st.erstellt ? [el('dt', { text: 'Berechnet' }), el('dd', { text: `${datum(st.erstellt)} (${zahl(st.dauer_s, 0)} s)` })] : null,
      el('dt', { text: 'TGA-Pläne' }), el('dd', { text: `${st.plaene}${st.ohne_netzdaten.length
        ? ` – ${st.ohne_netzdaten.length} ohne Rohrnetzdaten (vor Version 0.9 umgewandelt → neu umwandeln)` : ''}` }),
      medien.length ? [el('dt', { text: 'Medien' }), el('dd', { text: medien.map((m) => `${m.name} ${m.teile}`).join(' · ') })] : null),
    st.fehler ? el('p', { class: 'warnung', text: st.fehler }) : null,
    app.z.info?.darf_bearbeiten && st.zustand !== 'laeuft' ? el('div', { class: 'knoepfe' }, neu) : null);
}

// Verknüpfungen aus dem Netz (Fließrichtung) und dem Zählerbaum im Energiemanager
function verknuepfungsAbschnitt(st, em, ziel) {
  if (!st || st.zustand === 'keine_plaene') return null;
  const v = st.verknuepfungen;
  const darf = app.z.info?.darf_bearbeiten;
  const ableiten = knopf('Jetzt ableiten', async () => mitSperre(ableiten, async () => {
    try {
      const erg = await api.post('/api/netz/verknuepfungen', { gebaeude_id: app.z.gebaeude.id });
      toast(`Verknüpfungen: ${erg.neu} neu, ${erg.entfernt} entfernt${erg.plan_neu ? `, ${erg.plan_neu} Zuleitungen` : ''}${erg.strom_neu ? `, ${erg.strom_neu} über Stromkreise` : ''}${erg.em_neu ? `, ${erg.em_neu} aus dem EM` : ''}.`);
      await app.ladeVerknuepfungen();
      zeigePlaene(ziel);
    } catch (e) { fehler(e); }
  }));
  const medien = v ? Object.values(v.medien || {}).sort((a, b) => b.anzahl - a.anzahl) : [];
  const emText = !em?.konfiguriert ? 'nicht eingerichtet (Add-on-Optionen em_url, em_benutzer, em_passwort)'
    : em.erreichbar ? `verbunden, ${em.zaehler} Zähler` : `nicht erreichbar – ${em.fehler || ''}`;
  return abschnitt('Verknüpfungen aus dem Netz',
    el('p', { class: 'hinweistext', text: 'Aus der Fließrichtung im Leitungsnetz entstehen „versorgt“-Verknüpfungen zwischen den Bauteilen '
      + '(Schema, „Was sperrt das ab?“, „Was hängt dran?“), dazu die Zuleitungen der Stromverteiler aus dem Plan '
      + '(Feld „Einspeisung von“) und die Unter-/Hauptzähler aus dem Energiemanager. Fühler, Regler und Schalter hängen an keiner '
      + 'Leitung; was sie regeln, überwachen oder schalten, kommt aus den Kennzeichnungen im Plan (Karte: „Zusammenhänge“). Sie werden nach '
      + 'jeder Netzberechnung und nach Änderungen an Bauteilen automatisch nachgeführt. Von Hand angelegte Verknüpfungen bleiben '
      + 'unberührt; gelöschte automatische kommen nicht wieder. Die Fließrichtung beginnt am Verteiler (bzw. tiefsten Punkt) – '
      + 'oder an einem Bauteil, das im „Bereich dahinter“ als Einspeisung festgelegt ist.' }),
    el('dl', { class: 'eigenschaften' },
      el('dt', { text: 'Stand' }), el('dd', { text: v ? `${datum(v.zeit)}${st.abgleich_geplant ? ' (Abgleich geplant)' : ''}` : (st.abgleich_geplant ? 'Abgleich geplant' : 'noch nicht abgeleitet') }),
      v ? [el('dt', { text: 'Bauteile am Netz' }), el('dd', { text: `${v.am_netz} von ${v.bauteile}` }),
        el('dt', { text: 'Aus dem Netz' }), el('dd', { text: `${v.netz}${medien.length ? ` (${medien.map((m) => `${m.name} ${m.anzahl}${m.unsicher ? `, davon ${m.unsicher} unsicher` : ''}`).join(' · ')})` : ''}` }),
        v.plan ? [el('dt', { text: 'Zuleitungen (Plan)' }), el('dd', { text: String(v.plan) })] : null,
        v.strom ? [el('dt', { text: 'Stromkreise (Plan)' }), el('dd', { text: `${v.strom} Geräte mit ihrem Verteiler verbunden` })] : null,
        el('dt', { text: 'Aus dem EM' }), el('dd', { text: v.em_verfuegbar ? String(v.em) : `${v.em} (EM beim letzten Abgleich nicht verfügbar)` }),
        st.zusammenhaenge?.anzahl ? [el('dt', { text: 'Zusammenhänge' }), el('dd', { text: zusammenhangText(st.zusammenhaenge) })] : null,
        v.ausnahmen ? [el('dt', { text: 'Gelöscht' }), el('dd', { text: `${v.ausnahmen} automatische Verknüpfungen von Hand gelöscht` })] : null] : null,
      st.einspeisungen?.length ? [el('dt', { text: 'Einspeisungen' }), el('dd', {}, st.einspeisungen.map((b, i) => [i ? ', ' : '',
        el('a', { href: '#', onclick: (ev) => { ev.preventDefault(); app.zeigeBauteil(b.id); } }, b.kennung)]))] : null,
      el('dt', { text: 'Energiemanager' }), el('dd', { text: emText })),
    darf && netzDa(st) ? el('div', { class: 'knoepfe' }, ableiten) : null);
}

// „120 zwischen 150 Bauteilen: regelt 80 · überwacht 40“
const ZUSAMMENHANG_NAME = { regelt: 'regelt', ueberwacht: 'überwacht', schaltet_ab: 'schaltet ab', verstellt: 'verstellt',
  begrenzt: 'begrenzt', misst: 'misst', gruppe: 'gehört zusammen' };
const zusammenhangText = (z) => `${zahl(z.anzahl, 0)} zwischen ${zahl(z.bauteile, 0)} Bauteilen: `
  + Object.entries(z.arten || {}).sort((a, b) => b[1] - a[1]).map(([a, n]) => `${ZUSAMMENHANG_NAME[a] || a} ${zahl(n, 0)}`).join(' · ');

const netzDa = (st) => !!st.erstellt;

function planZeile(p, ziel) {
  const [stText, stKlasse] = statusText(p);
  const warnungen = p.warnungen || [];
  const knoepfe = [];
  if (p.status === 'fertig') {
    knoepfe.push(knopf('Layer & Einstellungen', () => layerDialog(p.id, ziel), 'primaer'));
    if (!p.aktiv) {
      knoepfe.push(knopf('Aktiv setzen', async () => {
        try { await api.patch(`/api/plaene/${p.id}`, { aktiv: true }); geaendert = true; zeigePlaene(ziel); } catch (e) { fehler(e); }
      }));
    }
  }
  if (p.status === 'fertig' || p.status === 'fehler') {
    knoepfe.push(knopf('Neu umwandeln', async () => {
      try { await api.post(`/api/plaene/${p.id}/konvertieren`); geaendert = true; zeigePlaene(ziel); } catch (e) { fehler(e); }
    }));
  }
  knoepfe.push(knopf('Löschen', async () => {
    if (!confirm(`Plan „${p.dateiname}“ löschen? Bauteile bleiben erhalten.`)) return;
    try { await api.del(`/api/plaene/${p.id}`); geaendert = true; zeigePlaene(ziel); } catch (e) { fehler(e); }
  }, 'gefahr'));
  return el('li', { class: 'plan-zeile' },
    el('div', { class: 'haupt' },
      el('div', {}, p.dateiname, ' ', el('span', { class: `badge ${stKlasse}`, text: stText }), p.aktiv ? el('span', { class: 'badge ok', text: 'aktiv' }) : null,
        ' ', el('span', { class: 'badge', text: (ARTEN.find(([k]) => k === p.art) || [, p.art])[1] }),
        p.aks?.kennzeichnungen || p.aks?.datenbloecke ? el('span', { class: 'badge', title: 'AKS-Kennzeichnungen / Bauteil-Datenblöcke – Übernahme unter „AKS-Import“',
          text: `AKS ${p.aks.kennzeichnungen} · Daten ${p.aks.datenbloecke}` }) : null,
        p.art === 'deckenspiegel' && p.status === 'fertig' ? el('span', { class: p.koten ? 'badge' : 'badge fehler',
          title: 'Höhenkoten im Plan – Auswertung unter „Höhen aus Deckenspiegeln“', text: `Koten ${p.koten || 0}` }) : null,
        p.geraete ? el('span', { class: 'badge', title: 'Elektrogeräte (Leuchten, Steckdosen, Melder …) – im Plan anklickbar', text: `Geräte ${p.geraete}` }) : null),
      el('div', { class: 'neben', text: `${p.hochgeladen_von || ''} · ${datum(p.hochgeladen_am)}` }),
      p.fehlertext ? el('div', { class: 'warnung', text: p.fehlertext }) : null,
      warnungen.length ? el('div', { class: 'warnung' }, warnungen.slice(0, 3).map((w) => el('div', { text: w })),
        warnungen.length > 3 ? el('div', { text: `… und ${warnungen.length - 3} weitere` }) : null) : null,
      el('div', { class: 'knoepfe' }, knoepfe)));
}

async function layerDialog(planId, ziel) {
  clearTimeout(abfrage);
  const p = await api.get(`/api/plaene/${planId}`);
  const m = p.meta;
  if (!m) { toast('Plan hat keine Layer-Daten.', 'fehler'); return; }
  const istTga = p.art?.startsWith('tga-');
  // Wände zeigt ein TGA-Plan nie (alte Umwandlungen hatten noch Architektur-Rollen)
  const rollen = new Map(m.layer.map((l) => [l.name, istTga && l.rolle === 'wand' ? 'aus' : l.rolle]));
  const suche = el('input', { type: 'search', placeholder: 'Layer filtern …' });
  const nurAktive = el('input', { type: 'checkbox' });
  const tbody = el('tbody');
  const summe = el('span', { class: 'hinweistext' });

  const anzahlText = (l) => Object.entries(l.anzahl || {}).sort((a, b) => b[1] - a[1]).slice(0, 3).map(([k, v]) => `${v} ${k}`).join(', ');
  const zaehle = () => {
    const n = { wand: 0, linie: 0, detail: 0, aus: 0, leitung: 0 };
    for (const r of rollen.values()) n[r] = (n[r] || 0) + 1;
    summe.textContent = `${istTga ? `${n.leitung} Leitung` : `${n.wand} Wand`} · ${n.linie} Linie · ${n.detail} Detail · ${n.aus} aus`;
  };
  const zeichne = () => {
    const q = suche.value.trim().toLowerCase();
    const liste = m.layer.filter((l) => (!q || l.name.toLowerCase().includes(q)) && (!nurAktive.checked || rollen.get(l.name) !== 'aus'));
    setze(tbody, liste.map((l) => {
      const wahl = auswahl(istTga ? ROLLEN_TGA : ROLLEN, rollen.get(l.name));
      wahl.addEventListener('change', () => { rollen.set(l.name, wahl.value); zaehle(); tr.className = wahl.value === 'aus' ? 'aus' : ''; });
      const status = [l.status?.aus ? 'ausgeschaltet' : '', l.status?.gefroren ? 'gefroren' : ''].filter(Boolean).join(', ');
      const tr = el('tr', { class: rollen.get(l.name) === 'aus' ? 'aus' : '' },
        el('td', {}, el('div', { text: l.name }), status ? el('div', { class: 'hinweistext', text: `im DWG ${status}` }) : null),
        el('td', { class: 'zahl', text: zahl(l.segmente, 0) }),
        el('td', { class: 'zahl', text: zahl(l.dreiecke, 0) }),
        el('td', { class: 'hinweistext', text: anzahlText(l) }),
        el('td', {}, wahl),
        el('td', { class: 'hinweistext', text: l.vorschlag === rollen.get(l.name) ? '' : `Vorschlag: ${l.vorschlag}` }));
      return tr;
    }));
  };
  suche.addEventListener('input', zeichne);
  nurAktive.addEventListener('change', zeichne);

  const f = {
    einheit_faktor: el('input', { type: 'number', value: p.einheit_faktor ?? m.einheit_faktor, step: 'any', min: 0 }),
    versatz_x: el('input', { type: 'number', value: p.versatz_x || 0, step: 'any' }),
    versatz_y: el('input', { type: 'number', value: p.versatz_y || 0, step: 'any' }),
    drehung_grad: el('input', { type: 'number', value: p.drehung_grad || 0, step: 'any' }),
  };
  const breite = m.bbox ? (m.bbox[2] - m.bbox[0]) * (p.einheit_faktor ?? m.einheit_faktor) : null;
  const tiefe = m.bbox ? (m.bbox[3] - m.bbox[1]) * (p.einheit_faktor ?? m.einheit_faktor) : null;

  const speichern = knopf('Speichern & ansehen', () => mitSperre(speichern, async () => {
    const layer_config = {};
    for (const l of m.layer) layer_config[l.name] = rollen.get(l.name);
    try {
      await api.patch(`/api/plaene/${planId}`, {
        layer_config,
        einheit_faktor: Number(f.einheit_faktor.value),
        versatz_x: Number(f.versatz_x.value), versatz_y: Number(f.versatz_y.value), drehung_grad: Number(f.drehung_grad.value),
      });
      geaendert = true;
      toast('Gespeichert – Ansicht neu erzeugt.');
      const g = app.z.geschossNachId(p.geschoss_id);
      await schliessen();
      if (g) app.waehleGeschoss(g.id, { einpassen: true });
    } catch (e) { fehler(e); }
  }), 'primaer');

  setze(ziel,
    abschnitt(null,
      el('div', { class: 'knoepfe' }, knopf('← zurück', () => zeigePlaene(ziel))),
      el('h3', { text: `Layer: ${p.dateiname}` }),
      el('p', { class: 'hinweistext', text: `${m.layer.length} Layer · ${m.raeume} Raumstempel · ${m.tueren ?? 0} Türnummern${m.geraete ? ` · ${m.geraete} Geräte` : ''} erkannt · DXF ${m.dxf_version || '?'}${m.dauer_s ? ` · Umwandlung ${zahl(m.dauer_s, 1)} s` : ''}` }),
      (m.warnungen || []).length ? el('div', { class: 'warnung' }, m.warnungen.map((w) => el('div', { text: w }))) : null),
    abschnitt('Maßstab und Lage',
      el('p', { class: 'hinweistext', text: [
        `Erkannte Einheit: ${m.einheit || '?'}${m.einheit_hinweis ? ` (${m.einheit_hinweis.replace(/\.$/, '')})` : ''}.`,
        breite ? `Ausdehnung damit ca. ${zahl(breite, 0)} × ${zahl(tiefe, 0)} m.` : '',
      ].join(' ') }),
      el('div', { class: 'formular' },
        el('div', { class: 'zwei' },
          el('label', {}, 'Meter je Zeichnungseinheit', f.einheit_faktor),
          el('label', {}, 'Drehung (Grad)', f.drehung_grad)),
        el('div', { class: 'zwei' },
          el('label', {}, 'Versatz x (m)', f.versatz_x),
          el('label', {}, 'Versatz y (m)', f.versatz_y))),
      el('p', { class: 'hinweistext', text: 'Normalerweise nichts ändern: Liegen alle Geschoss-DWGs im selben Koordinatensystem, passen sie automatisch übereinander. Prüfen mit dem Messwerkzeug an einem bekannten Maß.' })),
    abschnitt('Layer-Rollen',
      el('div', { class: 'knoepfe' }, suche,
        el('label', { style: { display: 'flex', gap: '6px', alignItems: 'center' } }, nurAktive, 'nur sichtbare'),
        knopf('Alle Vorschläge übernehmen', () => { for (const l of m.layer) rollen.set(l.name, l.vorschlag); zaehle(); zeichne(); }),
        summe),
      el('div', { class: 'scroll-x' }, el('table', { class: 'tabelle' },
        el('thead', {}, el('tr', {}, ['Layer', 'Linien', 'Flächen', 'Inhalt', 'Rolle', ''].map((t) => el('th', { text: t })))),
        tbody)),
      el('div', { class: 'knoepfe' }, speichern)));
  zaehle();
  zeichne();
}

// --- EM-Zähler zuordnen --------------------------------------------------------

// Feld „EM-Zähler“ an einem Bauteil setzen (wie im Formular: Version mitschicken, übrige Felder behalten)
async function emFeldSetzen(bauteilId, emName) {
  const b = await api.get(`/api/bauteile/${bauteilId}`);
  await api.patch(`/api/bauteile/${bauteilId}`, { version: b.version, felder: { ...(b.felder || {}), 'EM-Zähler': emName } });
}

async function zeigeEmZuordnung(ziel) {
  const d = await api.get(`/api/em/zuordnung${api.qs({ gebaeude_id: app.z.gebaeude.id })}`);
  if (reiter !== 'zaehler') return;
  const medien = [...new Set(d.offen.map((e) => e.medium_name))].sort();
  const filter = auswahl([['', 'alle Medien'], ...medien.map((m) => [m, m])], speicher('emz_medium') || '');
  const nurVorschlag = el('input', { type: 'checkbox', checked: speicher('emz_nur') !== '0' });
  const tbody = el('tbody');
  const zaehlerText = el('span', { class: 'hinweistext' });

  const zeile = (e) => {
    const k = e.kandidaten;
    const wahl = k.length ? auswahl(k.map((c) => [c.bauteil_id,
      `${c.kennung}${c.name && c.name !== c.kennung ? ` – ${c.name}` : ''}${c.raum ? ` (${c.raum}${c.raum_name ? ` ${c.raum_name}` : ''})` : ''} · ${zahl(c.punkte, 1)} P.`
      + (c.vergeben_an ? ' · auch Vorschlag für anderen' : '')]), e.vorschlag ?? k[0].bauteil_id) : null;
    const gruende = el('ul', { class: 'gruende' });
    const zeigeGruende = () => {
      const c = k.find((x) => String(x.bauteil_id) === wahl.value);
      setze(gruende, c ? [...c.gruende.map((g) => el('li', { text: g })),
        c.em_feld ? el('li', { class: 'warnung', text: `Feld EM-Zähler steht schon auf „${c.em_feld}“ (ohne Treffer) – wird ersetzt` }) : null,
        c.vergeben_an ? el('li', { class: 'warnung', text: `passt auch zu ${c.vergeben_an}` }) : null] : []);
    };
    if (wahl) { wahl.addEventListener('change', zeigeGruende); zeigeGruende(); }
    const uebernehmen = wahl ? knopf('Übernehmen', async () => mitSperre(uebernehmen, async () => {
      try {
        await emFeldSetzen(Number(wahl.value), e.em.name);
        geaendert = true;
        toast(`${e.em.name} → ${k.find((x) => String(x.bauteil_id) === wahl.value)?.kennung}`);
        zeigeEmZuordnung(ziel);
      } catch (err) { fehler(err); }
    }), 'primaer') : null;
    const zeigen = wahl ? knopf('Im Plan', async () => { const id = Number(wahl.value); await schliessen(); app.zeigeBauteil(id); }) : null;
    return el('tr', {},
      el('td', {},
        el('div', { text: e.em.name }),
        e.em.standort ? el('div', { class: 'hinweistext', text: e.em.standort }) : null,
        e.em.eltern?.length ? el('div', { class: 'hinweistext', text: `unter: ${e.em.eltern.join(' → ')}` }) : null),
      el('td', {}, el('span', { class: 'badge', text: e.medium_name }),
        e.vorschlag != null ? el('span', { class: `badge ${e.sicher ? 'ok' : ''}`.trim(), text: e.sicher ? 'sicher' : 'möglich' })
          : e.gleichstand ? el('span', { class: 'badge laeuft', text: 'Gleichstand', title: 'mehrere Plan-Zähler gleich gut – bitte selbst wählen' }) : null),
      el('td', {}, wahl || el('span', { class: 'hinweistext', text: 'kein passender Plan-Zähler' }), gruende),
      el('td', {}, el('div', { class: 'knoepfe' }, uebernehmen, zeigen)));
  };
  const zeichne = () => {
    speicher('emz_medium', filter.value);
    speicher('emz_nur', nurVorschlag.checked ? '1' : '0');
    const liste = d.offen.filter((e) => (!filter.value || e.medium_name === filter.value) && (!nurVorschlag.checked || e.kandidaten.length));
    zaehlerText.textContent = `${liste.length} von ${d.offen.length}`;
    setze(tbody, liste.map(zeile));
  };
  filter.addEventListener('change', zeichne);
  nurVorschlag.addEventListener('change', zeichne);

  const sichere = d.offen.filter((e) => e.sicher);
  const alleSicheren = sichere.length ? knopf(`Alle sicheren übernehmen (${sichere.length})`, async () => mitSperre(alleSicheren, async () => {
    if (!confirm(`${sichere.length} Zuordnungen mit „sicher“ übernehmen? Das Feld „EM-Zähler“ wird an den Bauteilen gesetzt.`)) return;
    let ok = 0;
    for (const e of sichere) {
      try { await emFeldSetzen(e.vorschlag, e.em.name); ok += 1; } catch (err) { fehler(err); }
    }
    geaendert = true;
    toast(`${ok} von ${sichere.length} übernommen.`);
    zeigeEmZuordnung(ziel);
  }), 'primaer') : null;

  setze(ziel, abschnitt('EM-Zähler zuordnen',
    el('p', { class: 'hinweistext', text: 'Zähler-Bauteile sind über das Feld „EM-Zähler“ mit dem Energiemanager verbunden. '
      + 'Für EM-Zähler ohne Bauteil schlägt das Add-on Plan-Zähler gleichen Mediums vor: nach dem Standort-Text im EM '
      + '(Raumnamen, Anlagennummern und Geschosse der Bauteile dahinter), dem Raum im EM-Namen, gleicher Zählernummer und dem '
      + 'EM-Elternzähler (Zähler davor im Netz). „Sicher“ = deutlich mehr Punkte als der nächstbeste, „Gleichstand“ = mehrere '
      + 'gleich gut, bitte selbst wählen. Erst „Übernehmen“ schreibt das Feld.' }),
    el('dl', { class: 'eigenschaften' },
      el('dt', { text: 'EM-Zähler' }), el('dd', { text: `${d.em_gesamt} (ohne virtuelle), davon ${d.em_mit_bauteil} mit Bauteil` }),
      el('dt', { text: 'Ohne Bauteil' }), el('dd', { text: `${d.offen.length} – Vorschläge ${d.vorschlaege}, davon sicher ${d.sicher}${d.gleichstand ? ` · Gleichstand ${d.gleichstand}` : ''}` }),
      el('dt', { text: 'Plan-Zähler ohne EM' }), el('dd', { text: String(d.kandidaten) })),
    el('div', { class: 'knoepfe' }, filter,
      el('label', { style: { display: 'flex', gap: '6px', alignItems: 'center' } }, nurVorschlag, 'nur mit Vorschlag'),
      zaehlerText, alleSicheren),
    el('div', { class: 'scroll-x' }, el('table', { class: 'tabelle em-zuordnung' },
      el('thead', {}, el('tr', {}, ['EM-Zähler', '', 'Vorschlag', ''].map((t) => el('th', { text: t })))),
      tbody))));
  zeichne();
}

// --- Bauteiltypen ------------------------------------------------------------

async function zeigeTypen(ziel) {
  const typen = await api.get('/api/typen');
  if (reiter !== 'typen') return;
  const zeile = (t) => {
    const f = {
      name: el('input', { type: 'text', value: t?.name || '', maxlength: 60, placeholder: 'z. B. Rückschlagklappe' }),
      gewerk: gewerkWahl(app.z.gewerke, t?.gewerk),
      symbol: el('input', { type: 'text', value: t?.symbol || '', maxlength: 4, placeholder: 'RK', style: { maxWidth: '70px' } }),
      farbe: el('input', { type: 'color', value: t?.farbe || '#5f6368', style: { width: '52px', padding: '2px' } }),
      felder: el('input', { type: 'text', value: (t?.felder || []).join(', '), placeholder: 'DN, Medium, …' }),
      an_decke: el('input', { type: 'checkbox', checked: !!t?.an_decke, title: 'Hängt an der Decke (Leuchte, Melder …): Höhe aus den Deckenspiegeln' }),
    };
    const daten = () => ({
      name: f.name.value.trim(), gewerk: f.gewerk.value, symbol: f.symbol.value.trim() || '?', farbe: f.farbe.value,
      felder: f.felder.value.split(',').map((s) => s.trim()).filter(Boolean), an_decke: f.an_decke.checked,
    });
    const k = t
      ? knopf('Speichern', () => mitSperre(k, async () => {
        try { await api.patch(`/api/typen/${t.id}`, daten()); geaendert = true; toast(`${f.name.value} gespeichert.`); } catch (e) { fehler(e); }
      }))
      : knopf('Anlegen', () => mitSperre(k, async () => {
        if (!f.name.value.trim()) { toast('Namen angeben.', 'fehler'); return; }
        try { await api.post('/api/typen', daten()); geaendert = true; zeigeTypen(ziel); } catch (e) { fehler(e); }
      }), 'primaer');
    return el('tr', {}, el('td', {}, f.symbol), el('td', {}, f.farbe), el('td', {}, f.name), el('td', {}, f.gewerk), el('td', {}, f.felder),
      el('td', { class: 'mitte' }, f.an_decke), el('td', {}, k));
  };
  setze(ziel, abschnitt('Bauteiltypen',
    el('p', { class: 'hinweistext', text: 'Symbol (1–4 Zeichen) und Farbe erscheinen als Pin im Plan. „Felder“ sind zusätzliche Angaben je Typ, durch Komma getrennt. '
      + 'Das Gewerk des Typs gilt nur, wenn ein Bauteil weder an einem Leitungsnetz hängt noch einer Anlage mit Gewerk angehört. '
      + '„Decke“: Bauteile dieses Typs bekommen die Deckenhöhe aus den Deckenspiegeln (Geschosse & Pläne → Höhen).' }),
    el('div', { class: 'scroll-x' }, el('table', { class: 'tabelle' },
      el('thead', {}, el('tr', {}, ['Symbol', 'Farbe', 'Name', 'Gewerk', 'Felder', 'Decke', ''].map((t) => el('th', { text: t })))),
      el('tbody', {}, typen.map((t) => zeile(t)), zeile(null))))));
}

// --- Anlagen -----------------------------------------------------------------

async function zeigeAnlagen(ziel, offen = null) {
  // offen: {art: 'neu'|'teil'|'bearbeiten', id} – welches Formular aufgeklappt ist
  const liste = await api.get(`/api/anlagen${api.qs({ gebaeude_id: app.z.gebaeude.id })}`);
  if (reiter !== 'anlagen') return;
  const baum = anlagenBaum(liste);
  const neuLaden = (o = null) => zeigeAnlagen(ziel, o).catch(fehler);
  const fertig = () => { geaendert = true; neuLaden(); };
  const formular = (o) => el('div', { class: 'anlage-editor-form' }, anlageFormular({
    anlage: o.art === 'bearbeiten' ? baum.nachId.get(o.id) : null,
    elternId: o.art === 'teil' ? o.id : null,
    baum, gebaeudeId: app.z.gebaeude.id, gewerke: app.z.gewerke, beiFertig: fertig, beiAbbruch: () => neuLaden(),
  }));
  const verschiebe = (a, richtung) => async (ev) => mitSperre(ev.currentTarget, async () => {
    try { await api.post(`/api/anlagen/${a.id}/verschieben`, { richtung }); geaendert = true; neuLaden(); } catch (e) { fehler(e); }
  });

  const zeilen = baum.reihenfolge.map((a) => {
    const geschwister = baum.kinder(a.eltern_id);
    const i = geschwister.indexOf(a);
    const kopf = el('div', { class: 'anlage-editor-zeile', style: { '--tiefe': baum.tiefe(a.id) } },
      el('span', { class: 'anlage-farbe', style: { '--farbe': a.farbe } }),
      el('span', { class: 'anlage-nr', text: baum.nummer(a.id) }),
      el('span', { class: 'anlage-name' }, a.name, a.gewerk ? el('small', { text: ` ${gewerkName(app.z.gewerke, a.gewerk)}` }) : null),
      el('span', { class: 'anlage-zahl', text: a.bauteile ? `${a.bauteile} BT` : '', title: 'direkt zugeordnete Bauteile' }),
      el('span', { class: 'anlage-aktionen' },
        el('button', { class: 'icon klein', type: 'button', title: 'nach oben', 'aria-label': `${a.name} nach oben`,
          disabled: i <= 0, onclick: verschiebe(a, -1) }, '↑'),
        el('button', { class: 'icon klein', type: 'button', title: 'nach unten', 'aria-label': `${a.name} nach unten`,
          disabled: i >= geschwister.length - 1, onclick: verschiebe(a, 1) }, '↓'),
        baum.tiefe(a.id) < 7 ? knopf('+ Teilanlage', () => neuLaden({ art: 'teil', id: a.id })) : null,
        knopf('Bearbeiten', () => neuLaden({ art: 'bearbeiten', id: a.id }))));
    const form = offen && offen.id === a.id && offen.art !== 'neu' ? formular(offen) : null;
    return el('li', {}, kopf, form);
  });

  setze(ziel, abschnitt('Anlagen',
    el('p', { class: 'hinweistext', text: 'Anlagen sind gegliedert: Anlage → Teilanlage → … (bis 8 Ebenen), z. B. '
      + '„1 Heizungsanlage“ mit „1.1 Heizungsstrang 1“ und „1.2 Heizungsstrang 2“. Die Nummern ergeben sich aus der '
      + 'Reihenfolge (↑ ↓). Bauteile ordnet man in ihrer Karte einer Anlage oder Teilanlage zu. Die Kette „Was sperrt das '
      + 'ab?“ läuft über Verknüpfungen, nicht über Anlagen.' }),
    liste.some((a) => a.aks) ? el('div', { class: 'knoepfe' },
      knopf('Namen aus den Plänen …', () => zeigeAnlagenNamen(ziel).catch(fehler))) : null,
    zeilen.length ? el('ul', { class: 'anlage-editor' }, zeilen) : el('p', { class: 'hinweistext', text: 'Noch keine Anlagen.' }),
    offen?.art === 'neu' ? formular(offen)
      : el('div', { class: 'knoepfe' }, knopf('+ Neue Anlage', () => neuLaden({ art: 'neu' }), 'primaer'))));
  if (offen) ziel.querySelector('.anlage-editor-form')?.scrollIntoView({ block: 'nearest' });
}

// Klartextnamen aus Plantexten („Anl. 95 - Archiv“) und EM-Standorten: ansehen, ändern, übernehmen
async function zeigeAnlagenNamen(ziel) {
  const zurueck = knopf('‹ Zurück zu den Anlagen', () => zeigeAnlagen(ziel).catch(fehler));
  setze(ziel, abschnitt('Namen aus den Plänen', el('p', { class: 'hinweistext', text: 'Plantexte werden gelesen …' }),
    el('div', { class: 'knoepfe' }, zurueck)));
  const d = await api.get(`/api/anlagennamen${api.qs({ gebaeude_id: app.z.gebaeude.id })}`);
  if (reiter !== 'anlagen' || !ziel.contains(zurueck)) return;      // inzwischen woanders
  const ohne = d.anlagen.filter((a) => !a.namen.length);
  const auchOhne = el('input', { type: 'checkbox', checked: speicher('anlnamen_ohne') === '1' });
  const tbody = el('tbody');

  const zeilen = d.anlagen.map((a) => {
    const haken = el('input', { type: 'checkbox', checked: a.deutlich, 'aria-label': `${a.aks} übernehmen` });
    const name = el('input', { type: 'text', value: a.namen[0]?.name || '', maxlength: 80 - a.aks.length - 1,
      placeholder: 'Name eintragen', 'aria-label': `Name für ${a.aks}` });
    const stellen = el('ul', { class: 'gruende' });
    const wahl = a.namen.length > 1 ? el('div', { class: 'namenwahl' }, a.namen.map((n) => el('button', {
      class: 'chip', type: 'button', onclick: () => { name.value = n.name; haken.checked = true; aktualisiere(); } },
    n.name, el('span', { class: 'zahl', text: `${n.anzahl}×` })))) : null;
    const aktualisiere = () => {
      const n = a.namen.find((x) => x.name === name.value) || null;
      wahl?.childNodes.forEach((k, i) => k.classList.toggle('aktiv', a.namen[i] === n));
      setze(stellen, (n || a.namen[0])?.fundstellen.map((f) => el('li', { text: `${f.quelle}: „${f.text}“` })) || []);
      zaehle();
    };
    name.addEventListener('input', () => { haken.checked = !!name.value.trim(); aktualisiere(); });
    haken.addEventListener('change', () => zaehle());
    const raeume = a.raeume.length && !a.deutlich
      ? el('div', { class: 'hinweistext', text: `Bauteile in: ${a.raeume.map((r) => `${r.name} (${r.anzahl})`).join(', ')}` }) : null;
    const tr = el('tr', {},
      el('td', { class: 'mitte' }, haken),
      el('td', {}, el('div', { text: a.aks }), el('div', { class: 'hinweistext', text: `${a.bauteile} Bauteile` })),
      el('td', {}, name, wahl),
      el('td', {}, a.namen.length ? stellen : el('span', { class: 'hinweistext', text: 'kein Name im Plan gefunden' }),
        a.gleich.length ? el('div', { class: 'hinweistext warnung', text: `Gleicher Name auch bei ${a.gleich.join(', ')}` }) : null, raeume),
      el('td', {}, a.bauteile ? knopf('Im Plan', async () => { await schliessen(); app.zeigeAnlageImPlan(a.anlage_id); }) : null));
    return { a, haken, name, tr, aktualisiere };
  });
  const gewaehlt = () => zeilen.filter((x) => x.tr.isConnected && x.haken.checked && x.name.value.trim());
  const uebernehmen = knopf('', async () => mitSperre(uebernehmen, async () => {
    const w = gewaehlt();
    if (!w.length || !confirm(`${w.length} ${w.length === 1 ? 'Anlage' : 'Anlagen'} umbenennen? Die Kennzeichnung bleibt vorn stehen, z. B. „${w[0].a.aks} ${w[0].name.value.trim()}“.`)) return;
    try {
      const erg = await api.post('/api/anlagennamen', { gebaeude_id: app.z.gebaeude.id,
        namen: w.map((x) => ({ anlage_id: x.a.anlage_id, name: x.name.value.trim(), alt: x.a.alt })) });
      geaendert = true;
      toast(`${erg.uebernommen} umbenannt.${erg.uebersprungen.length ? ` Inzwischen geändert, nicht angefasst: ${erg.uebersprungen.join(', ')}.` : ''}`);
      zeigeAnlagenNamen(ziel).catch(fehler);
    } catch (e) { fehler(e); }
  }), 'primaer');
  const zaehle = () => {
    const n = gewaehlt().length;
    uebernehmen.textContent = `Ausgewählte übernehmen (${n})`;
    uebernehmen.disabled = !n;
  };
  const zeichne = () => {
    speicher('anlnamen_ohne', auchOhne.checked ? '1' : '0');
    setze(tbody, zeilen.filter((x) => x.a.namen.length || auchOhne.checked).map((x) => x.tr));
    zaehle();
  };
  auchOhne.addEventListener('change', zeichne);

  setze(ziel, abschnitt('Namen aus den Plänen',
    el('p', { class: 'hinweistext', text: 'Nach dem AKS-Import heißen alle Anlagen einer Art gleich. Wofür eine Lüftungsanlage da ist, steht in den '
      + 'Lüftungs-, Heizungs- und Kälteplänen neben ihrer Kurznummer („Anl. 95 - Archiv“) und im Standort-Text des '
      + 'Energiemanagers. Angehakt sind Namen ohne Widerspruch, die nur einmal vorkommen. Vor dem Übernehmen kann jeder Name geändert '
      + 'werden. Danach findet ihn auch die Suche.' }),
    d.em_fehler ? el('p', { class: 'warnung', text: `Ohne Energiemanager: ${d.em_fehler}` }) : null,
    el('dl', { class: 'eigenschaften' },
      el('dt', { text: 'Mit Vorschlag' }), el('dd', { text: `${d.anlagen.length - ohne.length}, davon eindeutig ${d.anlagen.filter((a) => a.deutlich).length}` }),
      el('dt', { text: 'Ohne Namen im Plan' }), el('dd', { text: String(ohne.length) }),
      el('dt', { text: 'Schon benannt' }), el('dd', { text: String(d.benannt) })),
    el('div', { class: 'knoepfe' }, zurueck,
      ohne.length ? el('label', { style: { display: 'flex', gap: '6px', alignItems: 'center' } }, auchOhne, 'auch Anlagen ohne Namen im Plan') : null,
      uebernehmen),
    d.anlagen.length ? el('div', { class: 'scroll-x' }, el('table', { class: 'tabelle anlagen-namen' },
      el('thead', {}, el('tr', {}, ['', 'Anlage', 'Name', 'Fundstelle', ''].map((t) => el('th', { text: t })))), tbody))
      : el('p', { class: 'hinweistext', text: d.plaene ? 'Keine Anlage ohne Namen.' : 'Keine Lüftungs-, Heizungs- oder Kältepläne vorhanden.' })));
  zeichne();
  zeilen.forEach((x) => x.aktualisiere());
}

// --- AKS-Import --------------------------------------------------------------

const AKS_ZAHLEN = [['neu', 'neu'], ['geaendert', 'aktualisiert'], ['unveraendert', 'unverändert'], ['vorhanden', 'vorhanden'],
  ['entfernt', 'entfernt – übergangen'], ['konflikt', 'anderes Gebäude – übergangen']];

async function zeigeAks(ziel) {
  const katalog = await api.get('/api/aks/katalog');
  if (reiter !== 'aks') return;
  const gid = app.z.gebaeude.id;

  const datei = el('input', { type: 'file', accept: '.xlsx', hidden: true });
  const hoch = knopf(katalog.vorhanden ? 'Neuen Katalog hochladen …' : 'Katalog hochladen (.xlsx) …', () => datei.click(),
    katalog.vorhanden ? '' : 'primaer');
  datei.addEventListener('change', async () => {
    const d = datei.files[0];
    if (!d) return;
    const form = new FormData();
    form.append('datei', d);
    hoch.disabled = true;
    try {
      const k = await api.api('/api/aks/katalog', { methode: 'POST', form });
      toast(`Katalog geladen: ${k.anlagen} Anlagen, ${k.teilanlagen} Teilanlagen, ${k.komponenten} Komponenten.`);
      zeigeAks(ziel);
    } catch (e) { fehler(e); } finally { hoch.disabled = false; datei.value = ''; }
  });

  const ergebnis = el('div', { class: 'gruppe' });   // Abschnitte darin wie direkte Karten
  let wahl = null;              // gewaehlte Produkte ohne AKS (null = Vorschlag des Servers)
  const vorschauKnopf = knopf('Vorschau berechnen', (ev) => lauf(false, ev.currentTarget), 'primaer');

  const lauf = (ausfuehren, knopfEl) => mitSperre(knopfEl, async () => {
    setze(ergebnis, el('p', { class: 'hinweistext', text: ausfuehren ? 'Importiere …' : 'Berechne Vorschau …' }));
    try {
      const v = await api.post(ausfuehren ? '/api/aks/import' : '/api/aks/vorschau', { gebaeude_id: gid, produkte: wahl });
      if (reiter !== 'aks') return;
      if (ausfuehren) { geaendert = true; toast('AKS-Import abgeschlossen.'); }
      zeigeBericht(v, ausfuehren);
    } catch (e) { fehler(e); setze(ergebnis, el('p', { class: 'warnung', text: e.message })); }
  });

  const zahlText = (z) => AKS_ZAHLEN.filter(([k]) => z?.[k]).map(([k, t]) => `${z[k]} ${t}`).join(' · ') || '–';

  const zeigeBericht = (v, ausgefuehrt) => {
    wahl = v.produkte.filter((p) => p.gewaehlt).map((p) => p.produkt);
    const plaene = v.plaene.length ? el('div', { class: 'scroll-x' }, el('table', { class: 'tabelle' },
      el('thead', {}, el('tr', {}, [['Geschoss'], ['Plan'], ['Kennz.', 'zahl'], ['Daten', 'zahl'], ['']].map(([t, k]) => el('th', { text: t, class: k })))),
      el('tbody', {}, v.plaene.map((p) => el('tr', {},
        el('td', { text: p.geschoss }), el('td', { text: p.dateiname }),
        el('td', { class: 'zahl', text: zahl(p.kennzeichnungen, 0) }), el('td', { class: 'zahl', text: zahl(p.datenbloecke, 0) }),
        el('td', { class: p.uebersprungen ? 'warnung' : 'hinweistext', text: p.uebersprungen || '' }))))))
      : el('p', { class: 'warnung', text: 'Keine aktiven TGA-Pläne. Unter „Geschosse & Pläne“ je Geschoss den TGA-Plan mit passender Art (z. B. „TGA Sanitär“) hochladen.' });

    const zahlen = el('table', { class: 'tabelle' }, el('tbody', {},
      [['anlagen', 'Anlagen'], ['teilanlagen', 'Teilanlagen'], ['bauteile', 'Bauteile mit AKS'], ['armaturen', 'Armaturen ohne AKS'],
        ['verteiler', 'Stromverteiler ohne AKS']]
        .filter(([k]) => k !== 'verteiler' || Object.keys(v.zahlen[k] || {}).length)
        .map(([k, t]) => el('tr', {}, el('th', { text: t }), el('td', { text: zahlText(v.zahlen[k]) })))));

    const produktListe = el('ul', { class: 'liste' }, v.produkte.length ? v.produkte.map((p) => {
      const cb = el('input', { type: 'checkbox', checked: p.gewaehlt });
      cb.addEventListener('change', () => {
        wahl = wahl.filter((x) => x !== p.produkt);
        if (cb.checked) wahl.push(p.produkt);
      });
      return el('li', {}, el('label', { style: { display: 'flex', gap: '10px', alignItems: 'center', flex: '1' } }, cb,
        el('span', { text: p.produkt }), el('span', { class: 'hinweistext', text: `${zahl(p.anzahl, 0)}×${p.vorschlag ? ' · Vorschlag' : ''}` })));
    }) : el('li', { class: 'hinweistext', text: 'Keine Datenblöcke ohne AKS.' }));

    const anlagen = v.anlagen.length ? el('div', { class: 'scroll-x' }, el('table', { class: 'tabelle' },
      el('thead', {}, el('tr', {}, [['Anlage'], ['Teilanlagen', 'zahl'], ['Bauteile', 'zahl']].map(([t, k]) => el('th', { text: t, class: k })))),
      el('tbody', {}, v.anlagen.map((a) => el('tr', {}, el('td', { text: a.name }),
        el('td', { class: 'zahl', text: zahl(a.teilanlagen, 0) }), el('td', { class: 'zahl', text: zahl(a.bauteile, 0) }))))))
      : null;

    const importKnopf = knopf('Jetzt importieren', (ev) => {
      const z = v.zahlen;
      const n = (k) => (z[k]?.neu || 0);
      if (!confirm(`Import ausführen?\n\n${n('anlagen')} Anlagen, ${n('teilanlagen')} Teilanlagen, ${n('bauteile')} Bauteile mit AKS `
        + `und ${n('armaturen')} Armaturen${n('verteiler') ? ` sowie ${n('verteiler')} Stromverteiler ohne AKS` : ''} werden neu angelegt; `
        + 'vorhandene behalten Lage und eigene Angaben.')) return;
      lauf(true, ev.currentTarget);
    }, 'primaer');

    setze(ergebnis,
      abschnitt(ausgefuehrt ? 'Ergebnis des Imports' : 'Vorschau (noch nichts geändert)',
        v.katalog ? null : el('p', { class: 'warnung', text: 'Ohne Katalog heißen Anlagen und Bauteile nur nach ihren Kürzeln.' }),
        zahlen,
        v.typen_neu.length ? el('p', { class: 'hinweistext', text: `Neue Bauteiltypen: ${v.typen_neu.join(', ')}` }) : null,
        v.hoehen ? el('p', { class: 'hinweistext', text: `Höhe aus dem Plan: ${zahl(v.hoehen, 0)} Bauteile (von Hand gesetzte Höhen bleiben).` }) : null,
        v.zaehler_am_symbol ? el('p', { class: 'hinweistext', text: `Zähler am Symbol: ${zahl(v.zaehler_am_symbol, 0)} Zähler standen nur als Kennzeichnung im Plan und sitzen jetzt auf dem Zählersymbol daneben.` }) : null,
        v.verteiler_beschriftet ? el('p', { class: 'hinweistext', text: `Stromverteiler: ${zahl(v.verteiler_beschriftet, 0)} Verteiler mit AKS haben Namen und Zuleitung aus der Beschriftung daneben (Felder „Verteiler“, „Einspeisung von“ → „versorgt“-Verknüpfungen).` }) : null,
        v.am_bauteil ? el('p', { class: 'hinweistext', text: `Bauteile am Plan-Objekt: ${zahl(v.am_bauteil, 0)} Bauteile (Klappen, Ventilatoren …) standen nur als Kennzeichnung im Plan und sitzen jetzt auf dem Objekt daneben, mit dessen Höhe.` }) : null,
        v.schaltschraenke ? el('p', { class: 'hinweistext', text: `GA-Schaltschränke: ${zahl(v.schaltschraenke, 0)} Schränke (zweistufige AKS „…SSS…“) werden Bauteile vom Typ „Schaltschrank“; Funktionserhalt (E90) aus dem Layer des Schrank-Symbols.` }) : null,
        v.zusammenhaenge?.anzahl ? el('p', { class: 'hinweistext', text: `Zusammenhänge aus der Kennzeichnung: ${zusammenhangText(v.zusammenhaenge)}.` }) : null,
        v.am_symbol ? el('p', { class: 'hinweistext', text: `GA am Symbol: ${zahl(v.am_symbol, 0)} Bauteile (Raumbediengeräte, Fühler, Schränke …) standen nur als Kennzeichnung im Plan und sitzen jetzt auf dem GA-Symbol daneben.` }) : null,
        el('h4', { text: 'Pläne' }), plaene,
        anlagen ? el('h4', { text: 'Anlagen' }) : null, anlagen,
        v.warnungen_gesamt ? el('details', {},
          el('summary', { text: `${v.warnungen_gesamt} Hinweise` }),
          el('ul', { class: 'liste' }, v.warnungen.map((w) => el('li', { text: w }))),
          v.warnungen_gesamt > v.warnungen.length ? el('p', { class: 'hinweistext', text: `… und ${v.warnungen_gesamt - v.warnungen.length} weitere` }) : null)
          : null),
      abschnitt('Armaturen ohne AKS',
        el('p', { class: 'hinweistext', text: 'Datenblöcke ohne AKS-Nummer. Nur angehakte Produkte werden als Bauteil übernommen (Kennung fortlaufend, z. B. EPH-0001). Nach Änderung „Vorschau aktualisieren“.' }),
        produktListe),
      el('div', { class: 'knoepfe' }, knopf(ausgefuehrt ? 'Neue Vorschau' : 'Vorschau aktualisieren', (ev) => lauf(false, ev.currentTarget)),
        ausgefuehrt ? null : importKnopf));
  };

  setze(ziel,
    abschnitt('AKS-Katalog',
      el('p', { class: 'hinweistext', text: 'Stammdaten-Katalog des Anlagenkennzeichnungssystems (Excel): Kürzel → Klartext, z. B. WSA → Wasseranlage, KWZ → Kaltwasserzähler. Gilt für alle Gebäude; liegt nur in der Datenbank des Add-ons.' }),
      el('p', { text: katalog.vorhanden
        ? `${katalog.anlagen} Anlagen · ${katalog.teilanlagen} Teilanlagen · ${katalog.komponenten} Komponenten${katalog.dateiname ? ` – ${katalog.dateiname}` : ''}${katalog.hochgeladen_am ? `, ${datum(katalog.hochgeladen_am)}` : ''}`
        : 'Noch kein Katalog geladen.' }),
      el('div', { class: 'knoepfe' }, hoch, datei)),
    abschnitt('Import aus TGA-Plänen',
      el('p', { class: 'hinweistext', text: 'Liest die AKS-Kennzeichnungen und Bauteil-Datenblöcke aller aktiven TGA-Pläne dieses Gebäudes: Anlage → Teilanlage als Anlagenstruktur, Komponenten als Bauteile mit der AKS als Kennung. Ein erneuter Import (z. B. nach neuer Planrevision) legt nur Neues an und aktualisiert Produkt/DN/Fabrikat – Lage, Zugang und eigene Angaben bleiben.' }),
      el('div', { class: 'knoepfe' }, vorschauKnopf)),
    ergebnis);
}

// --- Etiketten ---------------------------------------------------------------

async function zeigeEtiketten(ziel) {
  const z = app.z;
  const darf = !!z.info.darf_bearbeiten;
  const basisEingabe = el('input', { type: 'url', value: app.qrBasis(), placeholder: 'https://…/gebaeudenavigator' });
  const groesse = el('select');
  const ladeGroessen = async () => {
    try {
      const info = await api.get(`/api/etiketten/info${api.qs({ basis: basisEingabe.value.trim() })}`);
      const gemerkt = Number(speicher('etikett_cm')) || 4;
      setze(groesse, info.groessen.map((g) => el('option', { value: g.cm, selected: g.cm === gemerkt },
        `${zahl(g.cm, 0)} cm – lesbar bis ca. ${zahl(g.lesedistanz_cm, 0)} cm`)));
    } catch (e) { fehler(e); }
  };
  basisEingabe.addEventListener('change', () => {
    const v = basisEingabe.value.trim();
    speicher('qr_basis', v);
    ladeGroessen();
  });
  groesse.addEventListener('change', () => speicher('etikett_cm', groesse.value));
  await ladeGroessen();

  const drucke = (kennungen) => {
    if (!kennungen.length) { toast('Nichts ausgewaehlt.', 'fehler'); return; }
    speicher('qr_basis', basisEingabe.value.trim());
    app.druckeEtiketten(kennungen, Number(groesse.value));
  };

  // Bauteile auswählen
  const geschossWahl = auswahl([['', 'alle Geschosse'], ...z.geschosse.map((g) => [g.id, g.name])], '');
  const liste = el('ul', { class: 'liste' });
  const gewaehlt = new Set();
  const zeichneListe = () => {
    const gid = Number(geschossWahl.value) || null;
    const bt = [...z.bauteile.values()].filter((b) => !gid || b.geschoss_id === gid).sort((a, b) => a.kennung.localeCompare(b.kennung));
    setze(liste, bt.length ? bt.map((b) => {
      const cb = el('input', { type: 'checkbox', checked: gewaehlt.has(b.kennung) });
      cb.addEventListener('change', () => { if (cb.checked) gewaehlt.add(b.kennung); else gewaehlt.delete(b.kennung); });
      const t = z.typen.get(b.typ_id);
      return el('li', {}, el('label', { style: { display: 'flex', gap: '10px', alignItems: 'center', flex: '1' } }, cb,
        el('span', { class: 'typ-punkt', style: { '--farbe': t?.farbe || '#5f6368' } }, t?.symbol || '?'),
        el('div', { class: 'haupt' }, el('div', { text: `${b.kennung} · ${b.name}` }),
          el('div', { class: 'neben', text: [z.geschossNachId(b.geschoss_id)?.kurz, b.raum].filter(Boolean).join(' · ') }))));
    }) : el('li', { class: 'hinweistext', text: 'Keine Bauteile.' }));
  };
  geschossWahl.addEventListener('change', zeichneListe);
  zeichneListe();

  // Vorrat
  let vorratBox = null;
  if (darf) {
    const vorrat = await api.get(`/api/vorrat${api.qs({ gebaeude_id: z.gebaeude.id })}`);
    const anzahl = el('input', { type: 'number', value: 20, min: 1, max: 500, style: { maxWidth: '90px' } });
    const reservieren = knopf('Reservieren & drucken', () => mitSperre(reservieren, async () => {
      try {
        const erg = await api.post('/api/vorrat', { gebaeude_id: z.gebaeude.id, anzahl: Number(anzahl.value) });
        toast(`${erg.kennungen.length} Kennungen reserviert.`);
        drucke(erg.kennungen);
        zeigeEtiketten(ziel);
      } catch (e) { fehler(e); }
    }), 'primaer');
    vorratBox = abschnitt('Etiketten-Vorrat',
      el('p', { class: 'hinweistext', text: 'Leere Etiketten vorab drucken und beim Rundgang direkt aufkleben. Wird ein Vorrats-Etikett gescannt, legt man das Bauteil an Ort und Stelle an – die Kennung ist dann schon vergeben.' }),
      el('div', { class: 'knoepfe' }, el('label', { style: { display: 'flex', gap: '8px', alignItems: 'center' } }, 'Anzahl', anzahl), reservieren),
      vorrat.length ? el('p', {}, `${vorrat.length} Kennungen im Vorrat (noch keinem Bauteil zugeordnet): ${vorrat[0]} … ${vorrat[vorrat.length - 1]} `,
        knopf('alle nochmal drucken', () => drucke(vorrat))) : el('p', { class: 'hinweistext', text: 'Kein Vorrat reserviert.' }));
  }

  setze(ziel,
    abschnitt('Einstellungen',
      el('div', { class: 'formular' },
        el('label', {}, 'Adresse im QR-Code (Home-Assistant-Seite des Gebäudenavigators)', basisEingabe),
        el('label', {}, 'Etikettengröße (QR-Kante)', groesse)),
      el('p', { class: 'hinweistext', text: 'Die Adresse muss am Handy erreichbar sein (z. B. die externe HA-Adresse + /gebaeudenavigator). Vor dem großen Druck einmal testen: Etikett drucken und abgemeldet mit der Handykamera scannen.' })),
    abschnitt('Etiketten für Bauteile',
      el('div', { class: 'knoepfe' }, geschossWahl,
        knopf('alle wählen', () => { for (const b of z.bauteile.values()) if (!Number(geschossWahl.value) || b.geschoss_id === Number(geschossWahl.value)) gewaehlt.add(b.kennung); zeichneListe(); }),
        knopf('keine', () => { gewaehlt.clear(); zeichneListe(); }),
        knopf('Ausgewaehlte drucken', () => drucke([...gewaehlt]), 'primaer')),
      liste),
    vorratBox);
}

// --- Diagnose ----------------------------------------------------------------

const gb = (mb) => `${zahl(mb / 1000, 1)} GB`;
const groesse = (mb) => (mb >= 1000 ? gb(mb) : `${zahl(mb, mb < 10 ? 1 : 0)} MB`);
const dauer = (s) => (s >= 90 ? `${zahl(s / 60, 0)} min` : `${zahl(s, 0)} s`);

// Kerne, Arbeitsspeicher, Warteschlange und belegter Platz je Datenart (/api/diagnose/auslastung)
function auslastungInhalt(a) {
  const sp = a.speicher;
  const w = a.warteschlange;
  const auftrag = (x) => `${x.name}${x.laeuft_s != null ? ` – seit ${dauer(x.laeuft_s)}` : ` – wartet seit ${dauer(x.wartet_s)}`}`
    + (x.wartet_auf_speicher ? ' (wartet auf freien Arbeitsspeicher)' : '');
  const d = a.daten;
  return [
    el('p', { class: 'hinweistext', text: 'Umwandeln, Leitungsnetz und Ableiten laufen nacheinander und mit niedriger Priorität, damit '
      + 'Home Assistant flüssig bleibt. Werte der Maschine, auf der das Add-on läuft (bei HA: die ganze VM).' }),
    el('dl', { class: 'eigenschaften' },
      el('dt', { text: 'Prozessorkerne' }), el('dd', { text: `${a.kerne ?? '–'}${a.last ? ` · Last ${a.last.map((x) => zahl(x, 1)).join(' / ')} (1/5/15 min)` : ''}` }),
      el('dt', { text: 'Arbeitsspeicher' }), el('dd', { text: sp ? `${gb(sp.frei_mb)} frei von ${gb(sp.gesamt_mb)}` : '–' }),
      el('dt', { text: 'Add-on belegt' }), el('dd', { text: a.prozess_mb != null ? groesse(a.prozess_mb) : '–' }),
      el('dt', { text: 'Warteschlange' }), el('dd', {},
        !w.aktiv && !w.wartend.length ? 'leer' : null,
        w.aktiv ? el('div', { text: `läuft: ${auftrag(w.aktiv)}` }) : null,
        ...w.wartend.map((x, i) => el('div', { text: `${i + 1}. ${auftrag(x)}` }))),
      el('dt', { text: 'Platte' }), el('dd', { text: `${gb(d.platte_frei_mb)} frei von ${gb(d.platte_gesamt_mb)}` })),
    el('div', { class: 'scroll-x' }, el('table', { class: 'tabelle' },
      el('thead', {}, el('tr', {}, ['Daten des Add-ons', 'Größe', 'Dateien'].map((t) => el('th', { text: t })))),
      el('tbody', {},
        ...d.arten.map((x) => el('tr', {}, el('td', { text: x.name }), el('td', { class: 'zahl', text: groesse(x.mb) }),
          el('td', { class: 'zahl', text: zahl(x.dateien, 0) }))),
        el('tr', {}, el('td', {}, el('strong', { text: 'zusammen' })), el('td', { class: 'zahl' }, el('strong', { text: groesse(d.gesamt_mb) })),
          el('td', {}))))),
  ];
}

// Kopien der Datenbank (/api/sicherung): jede Nacht, von Hand, vor Updates, vor dem Zurücksetzen
const KOPIE_ART = { nacht: 'Nacht', hand: 'von Hand', 'vor-migration': 'vor Update', 'vor-ruecksetzen': 'vor dem Zurücksetzen' };

async function zeigeSicherung(ziel) {
  const s = await api.get('/api/sicherung');
  const neuLaden = () => zeigeSicherung(ziel).catch((e) => setze(ziel, el('p', { class: 'warnung', text: e.message })));
  const jetzt = knopf('Jetzt eine Kopie anlegen', () => mitSperre(jetzt, async () => {
    try { const r = await api.post('/api/sicherung'); toast(`Kopie angelegt (${r.name}).`); neuLaden(); } catch (e) { fehler(e); }
  }));
  const titel = (k) => `${KOPIE_ART[k.art] || k.art} · ${datum(k.zeit)}`;
  const zeilen = s.kopien.map((k) => {
    const knoepfe = [el('a', { class: 'knopf', href: api.url(`/api/sicherung/${encodeURIComponent(k.name)}`), download: k.name }, 'Herunterladen')];
    if (k.zuruecksetzbar) {
      const zurueck = knopf('Auf diesen Stand zurücksetzen', () => mitSperre(zurueck, async () => {
        if (!confirm(`Datenbank auf die Kopie „${titel(k)}“ zurücksetzen?\n\n`
          + `Bauteile, Anlagen, Verknüpfungen und Felder bekommen den Stand der Kopie${k.stand ? ` (letzte Bauteil-Änderung ${datum(k.stand)})` : ''}. `
          + 'Was seitdem geändert wurde, geht verloren. Pläne, Fotos und Legenden bleiben, wie sie sind.\n\n'
          + 'Der jetzige Stand wird vorher als Kopie abgelegt – damit lässt sich das Zurücksetzen rückgängig machen.')) return;
        try {
          const r = await api.post(`/api/sicherung/${encodeURIComponent(k.name)}/zuruecksetzen`);
          geaendert = true;
          const hinweise = [
            r.plaene_ohne_dateien ? `${r.plaene_ohne_dateien} Pläne ohne Dateien` : '',
            r.legenden_ohne_dateien ? `${r.legenden_ohne_dateien} Legenden ohne Dateien` : '',
            r.unterbrochen ? `${r.unterbrochen} Umwandlungen neu starten` : '',
            r.anhaenge_ohne_datei ? `${r.anhaenge_ohne_datei} Anhänge ohne Datei` : ''].filter(Boolean);
          toast(`Zurückgesetzt.${hinweise.length ? ` ${hinweise.join(', ')} – siehe Pläne.` : ''}`, 'info', 8000);
          neuLaden();
        } catch (e) { fehler(e); }
      }), 'gefahr');
      knoepfe.push(zurueck);
    }
    return el('li', { class: 'plan-zeile' }, el('div', { class: 'haupt' },
      el('div', {}, titel(k), ' ', k.zuruecksetzbar ? null : el('span', { class: 'badge', text: `andere Version (v${k.schema ?? '?'})` })),
      el('div', { class: 'neben', text: [k.bauteile != null ? `${zahl(k.bauteile, 0)} Bauteile` : '',
        k.stand ? `letzte Bauteil-Änderung ${datum(k.stand)}` : '', groesse(k.mb)].filter(Boolean).join(' · ') }),
      el('div', { class: 'knoepfe' }, knoepfe)));
  });
  const z = s.zurueckgesetzt;
  setze(ziel,
    el('p', { class: 'hinweistext', text: `Jede Nacht ab ${s.nacht_stunde} Uhr legt das Add-on eine Kopie der Datenbank ab (die letzten `
      + `${s.behalten.nacht} bleiben). Damit lässt sich ein Bedienfehler – etwa ein falscher Import – auf den Stand einer Kopie zurücksetzen. `
      + 'Pläne, Fotos und Legenden sind Dateien und werden dabei nicht zurückgesetzt.' }),
    z ? el('p', { class: 'hinweistext', text: `Zuletzt zurückgesetzt am ${datum(z.zeit)} von ${z.benutzer || '?'} auf „${z.kopie}“ `
      + `(der Stand davor liegt als „${z.sicherung}“ bereit).` }) : null,
    el('div', { class: 'knoepfe' }, jetzt),
    zeilen.length ? el('div', { class: 'kopien' }, el('ul', { class: 'liste' }, zeilen)) : el('p', { class: 'hinweistext', text: 'Noch keine Kopie.' }));
}

async function zeigeDiagnose(ziel) {
  const z = app.z;
  const ausgabe = el('pre', { class: 'diagnose', text: 'Lade …' });
  const client = {};
  try {
    client.top_gleicher_ursprung = window.top === window ? 'kein iframe' : (window.top.location.origin === location.origin);
    client.top_url_pfad = window.top.location.pathname;
    client.top_url_abfrage = window.top.location.search || '(leer)';
  } catch (e) { client.top_zugriff = `nicht möglich: ${e.name}`; }
  client.eigene_url = location.pathname + location.search;
  client.qr_link_beim_start = z.deepLink || '(keiner – Seite über ein Etikett öffnen)';
  client.qr_basis = app.qrBasis();
  client.barcode_detector = 'BarcodeDetector' in window;
  client.kamera_api = !!navigator.mediaDevices?.getUserMedia;
  client.decompression_stream = 'DecompressionStream' in window;
  client.webgl2 = (() => { try { return !!document.createElement('canvas').getContext('webgl2'); } catch (_) { return false; } })();
  client.pixel_ratio = window.devicePixelRatio;
  client.bildschirm = `${screen.width}×${screen.height}`;
  client.browser = navigator.userAgent;

  const kameraErg = el('span', { class: 'hinweistext' });
  const kamera = knopf('Kamera testen', async () => {
    kameraErg.textContent = '…';
    try { kameraErg.textContent = `OK: ${await kameraTest()}`; } catch (e) { kameraErg.textContent = `Fehler: ${e.name || ''} ${e.message}`; }
  });

  const uploadErg = el('span', { class: 'hinweistext' });
  const mb = auswahl([[5, '5 MB'], [30, '30 MB'], [100, '100 MB']], 30);
  const upload = knopf('Upload testen', () => mitSperre(upload, async () => {
    const n = Number(mb.value) * 1024 * 1024;
    const form = new FormData();
    form.append('datei', new Blob([new Uint8Array(n)], { type: 'application/octet-stream' }), 'test.bin');
    const t0 = performance.now();
    uploadErg.textContent = 'läuft …';
    try {
      const erg = await api.api('/api/diagnose/upload', { methode: 'POST', form });
      const s = (performance.now() - t0) / 1000;
      uploadErg.textContent = erg.empfangen_bytes === n
        ? `OK: ${zahl(n / 1e6, 0)} MB in ${zahl(s, 1)} s angekommen.`
        : `Nur ${erg.empfangen_bytes} von ${n} Bytes angekommen!`;
    } catch (e) { uploadErg.textContent = `Fehler: ${e.message}`; }
  }));

  const kopieren = knopf('Alles kopieren', async () => {
    try { await navigator.clipboard.writeText(ausgabe.textContent); toast('Kopiert.'); } catch (_) { toast('Kopieren nicht möglich – Text markieren.', 'fehler'); }
  });

  const auslastung = el('div', {}, el('p', { class: 'hinweistext', text: 'Lade …' }));
  const kopien = z.info.darf_bearbeiten ? el('div', {}, el('p', { class: 'hinweistext', text: 'Lade …' })) : null;
  setze(ziel,
    abschnitt('Auslastung und Speicher', auslastung),
    kopien ? abschnitt('Kopien der Datenbank', kopien) : null,
    abschnitt('Geräte-Test',
      el('p', { class: 'hinweistext', text: 'Auf jedem Diensthandy einmal öffnen: Kamera und (für Bearbeiter) Upload testen. Für den QR-Test ein Etikett scannen und danach hier nachsehen: bei qr_link_beim_start muss die Kennung stehen.' }),
      el('div', { class: 'knoepfe' }, kamera, kameraErg),
      z.info.darf_bearbeiten ? el('div', { class: 'knoepfe' }, mb, upload, uploadErg) : null),
    abschnitt('Technische Angaben', el('div', { class: 'knoepfe' }, kopieren), ausgabe));

  api.get('/api/diagnose/auslastung').then((a) => setze(auslastung, ...auslastungInhalt(a)))
    .catch((e) => setze(auslastung, el('p', { class: 'warnung', text: e.message })));
  if (kopien) zeigeSicherung(kopien).catch((e) => setze(kopien, el('p', { class: 'warnung', text: e.message })));
  try {
    const server = await api.get('/api/diagnose');
    ausgabe.textContent = JSON.stringify({ server, browser: client }, null, 2);
  } catch (e) {
    ausgabe.textContent = JSON.stringify({ server_fehler: e.message, browser: client }, null, 2);
  }
}
