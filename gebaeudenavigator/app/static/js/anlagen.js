// anlagen.js – Anlagenstruktur als Baum: Anlage → Teilanlage → … (bis 8 Ebenen).
// Die Gliederungsnummer (1, 1.1, 1.2.3) ergibt sich aus der Reihenfolge je Ebene
// und wird nicht gespeichert. Bauteile hängen an jeder Ebene (bauteil.anlage_id)
// und behalten ihre feste Kennung (QR-Etikett).

import * as api from './api.js';
import { el, toast, fehler, auswahl } from './dom.js';

const EINZUG = '   ';

export function anlagenBaum(anlagen) {
  const liste = [...(anlagen instanceof Map ? anlagen.values() : anlagen)];
  const nachId = new Map(liste.map((a) => [a.id, a]));
  const kinder = new Map();
  for (const a of liste) {
    const e = a.eltern_id != null && nachId.has(a.eltern_id) ? a.eltern_id : null;
    if (!kinder.has(e)) kinder.set(e, []);
    kinder.get(e).push(a);
  }
  for (const k of kinder.values()) {
    k.sort((a, b) => (a.sortierung ?? 0) - (b.sortierung ?? 0) || a.name.localeCompare(b.name, 'de') || a.id - b.id);
  }
  const nummer = new Map(), tiefe = new Map(), reihenfolge = [];
  const lauf = (eltern, praefix, t) => {
    (kinder.get(eltern) || []).forEach((a, i) => {
      if (nummer.has(a.id)) return;                       // zyklensicher
      const n = praefix ? `${praefix}.${i + 1}` : String(i + 1);
      nummer.set(a.id, n);
      tiefe.set(a.id, t);
      reihenfolge.push(a);
      lauf(a.id, n, t + 1);
    });
  };
  lauf(null, '', 0);

  const baum = {
    nachId,
    reihenfolge,                                          // Tiefensuche: so wie im Baum zu lesen
    kinder: (id) => kinder.get(id ?? null) || [],
    nummer: (id) => nummer.get(id) || '',
    tiefe: (id) => tiefe.get(id) ?? 0,
    titel: (id) => (nachId.has(id) ? `${nummer.get(id)} ${nachId.get(id).name}` : ''),
    // oberste Anlage … diese Anlage
    pfad(id) {
      const p = [];
      let a = nachId.get(id);
      while (a && !p.includes(a)) { p.unshift(a); a = nachId.get(a.eltern_id); }
      return p;
    },
    // die Anlage selbst + alle Teilanlagen (ids)
    nachkommen(id) {
      const s = new Set([id]), offen = [id];
      while (offen.length) {
        for (const k of baum.kinder(offen.pop())) if (!s.has(k.id)) { s.add(k.id); offen.push(k.id); }
      }
      return s;
    },
    // Farbe: eigene, sonst die der obersten Anlage
    farbe: (id) => nachId.get(id)?.farbe || '#1f6fb4',
  };
  return baum;
}

// Optionen für <select>: eingerückt mit Nummer („1.1 Heizungsstrang 1“)
export function anlagenOptionen(baum, ohne = new Set()) {
  return baum.reihenfolge.filter((a) => !ohne.has(a.id))
    .map((a) => [a.id, EINZUG.repeat(baum.tiefe(a.id)) + baum.titel(a.id)]);
}

// Bauteile je Anlage (direkt zugeordnet)
export function bauteileJeAnlage(bauteile) {
  const m = new Map();
  for (const b of bauteile.values()) {
    if (b.anlage_id == null) continue;
    if (!m.has(b.anlage_id)) m.set(b.anlage_id, []);
    m.get(b.anlage_id).push(b);
  }
  for (const l of m.values()) l.sort((a, b) => a.kennung.localeCompare(b.kennung, 'de', { numeric: true }));
  return m;
}

// Gewerk-Auswahl (feste Liste nach DIN 276 aus der Szene); leer = keins bzw. automatisch
export function gewerkWahl(gewerke, wert, leer = '– keins –') {
  return auswahl([['', leer], ...gewerke.map((g) => [g.schluessel, g.kg ? `${g.name} (${g.kg})` : g.name])], wert || '');
}

export function gewerkName(gewerke, schluessel) {
  return gewerke.find((g) => g.schluessel === schluessel)?.name || schluessel || '';
}

// Formular zum Anlegen/Bearbeiten (Panel und Verwaltung)
export function anlageFormular({ anlage = null, elternId = null, baum, gebaeudeId, gewerke = [], beiFertig, beiAbbruch }) {
  const eltern = anlage ? anlage.eltern_id : elternId;
  const vorlage = anlage || baum.nachId.get(elternId) || {};
  const f = {
    name: el('input', { type: 'text', value: anlage?.name || '', maxlength: 80, required: true,
      placeholder: eltern ? 'z. B. Heizungsstrang 1' : 'z. B. Heizungsanlage' }),
    // Teilanlagen erben das Gewerk der übergeordneten Anlage, solange hier keins steht
    gewerk: gewerkWahl(gewerke, anlage ? anlage.gewerk : (eltern ? '' : vorlage.gewerk), eltern ? '– wie übergeordnete Anlage –' : '– keins –'),
    farbe: el('input', { type: 'color', value: vorlage.farbe || '#1f6fb4', class: 'farbwahl' }),
    beschreibung: el('textarea', { maxlength: 2000, placeholder: 'z. B. versorgt Großen Saal und Foyers' }, anlage?.beschreibung || ''),
  };
  // nicht unter sich selbst oder eine eigene Teilanlage hängen
  const gesperrt = anlage ? baum.nachkommen(anlage.id) : new Set();
  const elternWahl = auswahl([['', '– oberste Ebene –'], ...anlagenOptionen(baum, gesperrt)], eltern ?? '');

  const speichern = el('button', { class: 'knopf primaer', type: 'submit' }, anlage ? 'Speichern' : 'Anlegen');
  const loeschen = anlage ? el('button', { class: 'knopf gefahr', type: 'button', onclick: async () => {
    const oben = baum.nachId.get(anlage.eltern_id);
    const wohin = oben ? `zu „${oben.name}“` : 'auf die oberste Ebene (Bauteile dann ohne Anlage)';
    if (!confirm(`„${anlage.name}“ löschen?\nTeilanlagen und Bauteile rücken eine Ebene nach oben – ${wohin}.`)) return;
    try {
      await api.del(`/api/anlagen/${anlage.id}`);
      toast(`${anlage.name} gelöscht.`);
      beiFertig(null);
    } catch (e) { fehler(e); }
  } }, 'Löschen') : null;

  const form = el('form', { class: 'formular anlage-formular', novalidate: true },
    el('label', {}, el('span', { class: 'pflicht', text: 'Name' }), f.name),
    el('label', {}, 'Gehört zu', elternWahl),
    el('div', { class: 'zwei' }, el('label', {}, 'Gewerk', f.gewerk), el('label', {}, 'Farbe', f.farbe)),
    el('label', {}, 'Beschreibung', f.beschreibung),
    el('div', { class: 'knoepfe' }, speichern,
      el('button', { class: 'knopf', type: 'button', onclick: () => beiAbbruch?.() }, 'Abbrechen'), loeschen));

  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const name = f.name.value.trim();
    if (!name) { toast('Bitte einen Namen angeben.', 'fehler'); f.name.focus(); return; }
    const daten = { name, gewerk: f.gewerk.value, farbe: f.farbe.value, beschreibung: f.beschreibung.value.trim() };
    const neuEltern = elternWahl.value ? Number(elternWahl.value) : null;
    speichern.disabled = true;
    try {
      let erg;
      if (anlage) {
        if (neuEltern !== (anlage.eltern_id ?? null)) {
          if (neuEltern) daten.eltern_id = neuEltern; else daten.oberste_ebene = true;
        }
        erg = await api.patch(`/api/anlagen/${anlage.id}`, daten);
        toast(`${name} gespeichert.`);
      } else {
        erg = await api.post('/api/anlagen', { gebaeude_id: gebaeudeId, eltern_id: neuEltern, ...daten });
        toast(`${name} angelegt.`);
      }
      beiFertig(erg);
    } catch (e) { fehler(e); } finally { speichern.disabled = false; }
  });
  setTimeout(() => f.name.focus(), 0);
  return form;
}
