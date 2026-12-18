// zaehlerschema.js – Zähler als liegender Baum: Einspeisung → Bereichszähler → Unterzähler.
//
// Knoten kommen von /api/em/schema (Zähler im Leitungsnetz + zugeordnete EM-Zähler + EM-Zähler
// darüber ohne Bauteil), die Werte über app.ladeEmWerte (zaehler je Bauteil, vorfahren je
// EM-Zähler). Ebenen = Spalten von links nach rechts, Blätter untereinander, Eltern mittig
// vor ihren Kindern. Kästen sind HTML (el(), Nutzerdaten nur als Text), Linien SVG aus Zahlen.
// Antippen färbt in 3D nur diesen Bereich und die Bereiche dahinter.

import { el, setze, toast, zahl, datum, speicher } from './dom.js';
import { kurzEm, menge } from './em.js';

const BREITE = 200, HOEHE = 84, GRUPPE_H = 40, DX = 40, DY = 12, RAND = 8;
const PLAN_GRUPPE_AB = 6;      // so viele Plan-Zähler ohne EM unter einem Eltern mit EM → alle eingeklappt
const PLAN_ZEIGEN = 5;         // ohne EM ringsum: die größten Bereiche bleiben stehen …
const PLAN_REST_AB = 3;        // … der Rest wird eingeklappt, wenn es mindestens so viele sind
const SVG = 'http://www.w3.org/2000/svg';

function s(tag, attrs = {}) {
  const e = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  return e;
}

const zoomGrenzen = (v) => Math.min(1.4, Math.max(0.55, Number(v) || 1));

// „X01001-…ZZZ101 - Trinkwasser Haus A“ → „Trinkwasser Haus A“
const emName = (name) => { const t = String(name || ''); const i = t.indexOf(' - '); return i >= 0 ? t.slice(i + 3) : t; };

// panel: Panel (app über panel.app); d: /api/netz/zaehler (Medien, Hinweise); sch: /api/em/schema
export function zeigeZaehlerschema(panel, d, sch, { hervor = null } = {}) {
  const app = panel.app;
  const nach = new Map(sch.knoten.map((n) => [n.id, n]));
  const kinder = new Map();
  for (const n of sch.knoten) {
    const e = n.eltern && nach.has(n.eltern) ? n.eltern : null;
    if (!kinder.has(e)) kinder.set(e, []);
    kinder.get(e).push(n);
  }
  const zustand = {
    zoom: zoomGrenzen(speicher('zschema_zoom')),
    offen: new Set(),                       // aufgeklappte Gruppen: „still:<eltern>“, „plan:<eltern>“
    gewaehlt: null,                         // Knoten-ID
    werte: null, emText: null,
  };

  const titel = (n) => (n.em ? kurzEm(n.em.name) : n.em_feld ? kurzEm(n.em_feld) : n.kennung) || '?';
  const name = (n) => {
    if (n.bauteil_id !== null) return n.name || '';
    const t = emName(n.em?.name);
    return t && t !== titel(n) ? t : 'Zähler im Energiemanager';
  };
  const wert = (n) => {
    const w = zustand.werte;
    if (!w) return null;
    return n.bauteil_id !== null ? w.zaehler?.[String(n.bauteil_id)] : n.em ? w.vorfahren?.[String(n.em.id)] : null;
  };
  const reihe = (a, b) => (a.still - b.still) || ((b.em ? 1 : 0) - (a.em ? 1 : 0)) || (b.teile - a.teile)
    || titel(a).localeCompare(titel(b), 'de', { numeric: true });

  // Hat der Knoten oder ein Knoten darunter eine EM-Zuordnung? (zyklensicher, gemerkt)
  const mitEm = new Map();
  const hatEm = (n, gesehen = new Set()) => {
    if (mitEm.has(n.id)) return mitEm.get(n.id);
    if (gesehen.has(n.id)) return false;
    gesehen.add(n.id);
    const ja = !!n.em || (kinder.get(n.id) || []).some((c) => hatEm(c, gesehen));
    mitEm.set(n.id, ja);
    return ja;
  };

  // Kinder für die Anzeige, außer aufgeklappt zusammengefasst:
  // - stille (ohne Werte, ohne eigenen Bereich) ab zwei → „+ n weitere“
  // - Plan-Zähler ohne EM (auch darunter keiner):
  //   · stehen Eltern oder Geschwister im EM, ab PLAN_GRUPPE_AB alle → „+ n Plan-Zähler ohne EM-Werte“
  //     (EPH: ~50 Wohnungs-/Hotelzähler unter einem Bereichszähler)
  //   · sonst (kein EM ringsum, z. B. Warmwasser) bleiben die PLAN_ZEIGEN größten Bereiche stehen,
  //     der Rest → „+ n weitere Plan-Zähler“ (sortiert ist schon nach Teilen absteigend)
  const sichtbar = (schluessel) => {
    const alle = [...(kinder.get(schluessel) || [])].sort(reihe);
    const still = alle.filter((n) => n.still);
    const rest = alle.filter((n) => !n.still);
    const plan = rest.filter((n) => !hatEm(n));
    const elternEm = schluessel !== null && !!nach.get(schluessel)?.em;
    const mitEm = elternEm || plan.length < rest.length;
    let versteckt = [];
    if (mitEm && plan.length >= PLAN_GRUPPE_AB) versteckt = plan;
    else if (!mitEm && plan.length - PLAN_ZEIGEN >= PLAN_REST_AB) versteckt = plan.slice(PLAN_ZEIGEN);
    const weg = new Set(versteckt);
    const out = rest.filter((n) => !weg.has(n)).map((n) => ({ n }));
    if (versteckt.length) {
      const offen = zustand.offen.has(`plan:${schluessel}`);
      if (offen) out.push(...versteckt.map((n) => ({ n })));
      out.push({ gruppe: `plan:${schluessel}`, anzahl: versteckt.length, offen, art: mitEm ? 'plan' : 'plan-rest' });
    }
    if (still.length < 2) out.push(...still.map((n) => ({ n })));
    else {
      const offen = zustand.offen.has(`still:${schluessel}`);
      if (offen) out.push(...still.map((n) => ({ n })));
      out.push({ gruppe: `still:${schluessel}`, anzahl: still.length, offen, art: 'still' });
    }
    return out;
  };

  // Gruppen auf dem Weg zu einem Knoten aufklappen (Vorauswahl aus der Karte)
  const oeffnePfad = (id) => {
    const gesehen = new Set();
    let n = nach.get(id);
    while (n && !gesehen.has(n.id)) {
      gesehen.add(n.id);
      const e = n.eltern && nach.has(n.eltern) ? n.eltern : null;
      zustand.offen.add(`still:${e}`);
      zustand.offen.add(`plan:${e}`);
      n = e === null ? null : nach.get(e);
    }
  };

  // Alle Knoten im Zweig (auch eingeklappte), zyklensicher
  const zweig = (id) => {
    const out = new Set(), stapel = [id];
    while (stapel.length) {
      const k = stapel.pop();
      if (out.has(k)) continue;
      out.add(k);
      for (const c of kinder.get(k) || []) stapel.push(c.id);
    }
    return out;
  };

  const flaeche = el('div', { class: 'zs-flaeche' });
  const emZeile = el('p', { class: 'hinweistext zs-em' });

  function waehle(id) {
    if (id !== null) {
      const indizes = new Set([...zweig(id)].map((k) => nach.get(k).index).filter((i) => i !== null && i !== undefined));
      if (!indizes.size) { toast('Dieser Zähler hat keinen Bereich im Leitungsnetz.'); return; }
      zustand.gewaehlt = id;
      app.hebeZaehlerHervor(indizes);
    } else {
      zustand.gewaehlt = null;
      app.hebeZaehlerHervor(null);
    }
    zeichne();
  }

  function kasten(n, x, y) {
    const w = wert(n);
    const e = n.em?.einheit || w?.em?.einheit || '';
    let zeile3, trend = null;
    if (w && w.j12 !== null && w.j12 !== undefined) {
      zeile3 = menge(w.j12, e);
      if (w.aenderung !== null && w.aenderung !== undefined) {
        const auf = w.aenderung > 0;
        trend = el('span', { class: `zs-trend ${auf ? 'auf' : 'ab'}`, title: '12 Monate gegenüber den 12 Monaten davor',
          text: `${auf ? '▲' : '▼'} ${zahl(Math.abs(w.aenderung), 0)} %` });
      }
    } else if (w) zeile3 = 'keine Werte im EM';
    else if (n.em_feld && zustand.werte?.ohne_treffer?.[String(n.bauteil_id)]) zeile3 = 'im EM nicht gefunden';
    else if (n.em && !zustand.werte && zustand.emText) zeile3 = 'Werte …';
    else if (n.teile > 1) {
      const g = n.geschosse.length > 1 ? `${n.geschosse[0]} … ${n.geschosse.at(-1)}` : n.geschosse[0] || '';
      zeile3 = `${g} · ca. ${zahl(n.laenge_m, 0)} m Rohr`;
    } else zeile3 = n.index === null || n.index === undefined ? (n.bauteil_id === null ? 'nur im Energiemanager' : 'nicht im Leitungsnetz') : 'kein Bereich im Plan';

    const neben = [];
    if (w?.unterzaehler_em && w.rest_anteil !== null && w.rest_anteil !== undefined) {
      neben.push(el('span', { title: 'Anteil, den keiner der Unterzähler im EM erfasst', text: `ungezählt ${zahl(w.rest_anteil, 0)} %` }));
    }
    if (w?.grundlast?.gestiegen) neben.push(el('span', { class: 'badge fehler', text: 'Grundlast ↑', title: 'Kleinster Stundenwert nachts höher als vor einem Jahr' }));
    else if (w?.grundlast?.dauerlauf) neben.push(el('span', { class: 'badge laeuft', text: 'Dauerlauf', title: 'An den letzten 7 Tagen auch nachts in jeder Stunde Verbrauch' }));
    if (n.em && n.bauteil_id !== null && n.index !== null && n.teile <= 1) {
      neben.push(el('span', { class: 'badge', text: 'kein Bereich', title: 'Im Plan am Leitungsende oder neben dem Strang – kein eigener Bereich' }));
    }

    const t = titel(n);
    const klassen = ['zs-kasten'];
    if (n.bauteil_id === null) klassen.push('nur-em');
    if (n.still) klassen.push('still');
    if (n.index === null || n.index === undefined || n.teile <= 1) klassen.push('ohne-bereich');
    if (zustand.gewaehlt === n.id) klassen.push('aktiv');
    else if (zustand.gewaehlt && zustand.imZweig.has(n.id)) klassen.push('zweig');
    else if (zustand.gewaehlt) klassen.push('blass');
    const k = el('div', {
      class: klassen.join(' '), role: 'button', tabindex: '0', dataset: { id: n.id },
      style: { left: `${x}px`, top: `${y}px`, width: `${BREITE}px`, height: `${HOEHE}px`, '--farbe': n.farbe || '#c9d1db' },
      title: [n.kennung, name(n)].filter(Boolean).join(' – '),
      onclick: () => waehle(zustand.gewaehlt === n.id ? null : n.id),
      onkeydown: (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); waehle(zustand.gewaehlt === n.id ? null : n.id); } },
    },
    el('div', { class: 'zs-kopf' },
      el('strong', { text: t }),
      n.kennung && n.kennung !== t ? el('small', { text: n.kennung }) : null,
      n.em ? el('button', {
        class: 'zs-karte', type: 'button', title: 'Lastgang (Stundenwerte)', 'aria-label': `Lastgang ${t}`,
        onclick: (ev) => { ev.stopPropagation(); app.zeigeLastgang(n.em.id, { zurueck: () => app.zeigeZaehlerschema({ medium: d.medium }) }); },
      }, '∿') : null,
      n.bauteil_id !== null ? el('button', {
        class: 'zs-karte', type: 'button', title: 'Karte des Zählers', 'aria-label': `Karte ${n.kennung}`,
        onclick: (ev) => { ev.stopPropagation(); app.zeigeBauteil(n.bauteil_id); },
      }, '›') : null),
    el('div', { class: 'zs-name', text: name(n) }),
    el('div', { class: 'zs-wert' }, el('span', { text: zeile3 }), trend),
    neben.length ? el('div', { class: 'zs-neben' }, neben) : null);
    return k;
  }

  function gruppenKasten(g, x, y) {
    const schalte = () => { if (g.offen) zustand.offen.delete(g.gruppe); else zustand.offen.add(g.gruppe); zeichne(); };
    return el('button', {
      class: 'zs-gruppe', type: 'button', style: { left: `${x}px`, top: `${y}px`, width: `${BREITE}px`, height: `${GRUPPE_H}px` },
      title: g.art === 'plan' ? 'Zähler aus den TGA-Plänen ohne Gegenstück im Energiemanager – ihre Bereiche sind in 3D trotzdem farbig'
        : g.art === 'plan-rest' ? `Weitere Zähler aus den TGA-Plänen mit kleineren Bereichen – oben stehen die ${PLAN_ZEIGEN} größten`
          : 'Zähler ohne EM-Werte und ohne eigenen Bereich im Plan',
      onclick: schalte,
    }, g.offen ? `▴ ${g.anzahl} einklappen`
      : g.art === 'plan' ? `+ ${g.anzahl} Plan-Zähler ohne EM-Werte`
        : g.art === 'plan-rest' ? `+ ${g.anzahl} weitere Plan-Zähler` : `+ ${g.anzahl} weitere`);
  }

  function zeichne() {
    zustand.imZweig = zustand.gewaehlt ? zweig(zustand.gewaehlt) : new Set();
    const elemente = [];       // {e, x, y, h}
    const linien = [];         // [x1, y1, x2, y2]
    let y = RAND, breite = 0;

    // legt einen Eintrag samt Kindern, gibt die senkrechte Mitte zurück
    const lege = (eintrag, tiefe, besucht) => {
      const x = RAND + tiefe * (BREITE + DX);
      breite = Math.max(breite, x + BREITE);
      if (eintrag.gruppe !== undefined) {
        elemente.push({ e: gruppenKasten(eintrag, x, y), x, y, h: GRUPPE_H });
        y += GRUPPE_H + DY;
        return elemente.at(-1).y + GRUPPE_H / 2;
      }
      const n = eintrag.n;
      const ks = besucht.has(n.id) ? [] : sichtbar(n.id);
      if (!ks.length) {
        elemente.push({ n, x, y, h: HOEHE });
        y += HOEHE + DY;
        return elemente.at(-1).y + HOEHE / 2;
      }
      const eintragN = { n, x, y: 0, h: HOEHE };
      elemente.push(eintragN);
      const start = y, ab = elemente.length, linienAb = linien.length;
      const nb = new Set(besucht).add(n.id);
      const mitten = ks.map((k) => lege(k, tiefe + 1, nb));
      let mitte = (mitten[0] + mitten.at(-1)) / 2;
      // Eltern dürfen nicht über den vorigen Zweig ragen → ganzen Zweig nach unten schieben
      const versatz = Math.max(0, start - (mitte - HOEHE / 2));
      if (versatz) {
        for (let i = ab; i < elemente.length; i++) elemente[i].y += versatz;
        for (let i = linienAb; i < linien.length; i++) { linien[i][1] += versatz; linien[i][3] += versatz; }
        for (let i = 0; i < mitten.length; i++) mitten[i] += versatz;
        mitte += versatz;
        y += versatz;
      }
      const top = mitte - HOEHE / 2;
      eintragN.y = top;
      for (const m of mitten) linien.push([x + BREITE, mitte, x + BREITE + DX, m]);
      y = Math.max(y, top + HOEHE + DY);
      return mitte;
    };
    for (const w of sichtbar(null)) { lege(w, 0, new Set()); y += DY; }
    const hoehe = y + RAND, weite = breite + RAND;

    const svg = s('svg', { class: 'zs-linien', width: weite, height: hoehe, viewBox: `0 0 ${weite} ${hoehe}`, 'aria-hidden': 'true' });
    for (const [x1, y1, x2, y2] of linien) {
      const xm = x1 + DX / 2;
      svg.append(s('path', { d: `M${x1} ${y1}H${xm}V${y2}H${x2}` }));
    }
    const ebene = el('div', { class: 'zs-ebene', style: { width: `${weite}px`, height: `${hoehe}px`, transform: `scale(${zustand.zoom})` } },
      svg, elemente.map((p) => p.e || kasten(p.n, p.x, p.y)));
    const links = flaeche.scrollLeft;
    setze(flaeche, el('div', { class: 'zs-inhalt', style: { width: `${Math.ceil(weite * zustand.zoom)}px`, height: `${Math.ceil(hoehe * zustand.zoom)}px` } }, ebene));
    flaeche.scrollLeft = links;
  }

  const zoom = (f) => () => {
    zustand.zoom = zoomGrenzen(zustand.zoom * f);
    speicher('zschema_zoom', String(zustand.zoom));
    zeichne();
  };

  const mitZaehlern = d.medien.filter((m) => m.zaehler);
  const medien = mitZaehlern.length > 1 ? el('div', { class: 'chips' }, mitZaehlern.map((m) => el('button', {
    class: `chip${m.medium === d.medium ? ' aktiv' : ''}`, type: 'button', 'aria-pressed': String(m.medium === d.medium),
    onclick: () => { if (m.medium !== d.medium) app.zeigeZaehlerschema({ medium: m.medium }); },
  }, `${m.name} (${m.zaehler})`))) : null;

  panel.zeige(
    el('div', { class: 'zs-titel' },
      el('h2', { text: 'Zählerschema' }),
      el('button', { class: 'icon klein', type: 'button', 'aria-label': 'Verkleinern', title: 'Verkleinern', onclick: zoom(1 / 1.15) }, '−'),
      el('button', { class: 'icon klein', type: 'button', 'aria-label': 'Vergrößern', title: 'Vergrößern', onclick: zoom(1.15) }, '+')),
    medien,
    el('p', { class: 'hinweistext', text: 'Einspeisung → Bereichszähler → Unterzähler. Antippen färbt den Bereich in 3D, › öffnet die Karte, '
      + 'gestrichelt = nur im Energiemanager.' }),
    emZeile,
    flaeche,
    el('div', { class: 'knoepfe' },
      el('button', { class: 'knopf', type: 'button', onclick: () => waehle(null) }, 'Alle farbig'),
      el('button', { class: 'knopf', type: 'button', onclick: () => { app.netzAus(); panel.schliesse(); } }, 'Ausblenden')),
    d.ungezaehlt !== undefined ? el('p', { class: 'hinweistext', text: `${d.ungezaehlt} Netzteile liegen vor dem ersten Zähler bzw. in Netzen ohne Zähler. `
      + 'Grundlage: Leitungsnetz der TGA-Pläne, die Zähler-Bauteile darin und der Zählerbaum im Energiemanager'
      + (d.netz_erstellt ? ` (Netzstand ${datum(d.netz_erstellt)}).` : '.') }) : null,
  );
  panel.setzeBreit(true);

  // Vorauswahl (aus der Karte eines Zählers)
  const start = hervor !== null ? nach.get(`b${hervor}`) : null;
  if (start) {
    const indizes = new Set([...zweig(start.id)].map((k) => nach.get(k).index).filter((i) => i !== null && i !== undefined));
    zustand.gewaehlt = start.id;
    if (indizes.size) app.hebeZaehlerHervor(indizes);
    // eingeklappt? Eltern aufklappen, damit der Kasten zu sehen ist
    oeffnePfad(start.id);
  }
  zeichne();
  if (start) flaeche.querySelector('.zs-kasten.aktiv')?.scrollIntoView({ block: 'center', inline: 'nearest' });

  // Werte aus dem Energiemanager (im Hintergrund, Fortschritt in der Zeile über dem Schema)
  if (sch.em?.fehler) setze(emZeile, `Energiemanager: ${sch.em.fehler}`);
  else if (!sch.em?.konfiguriert) {
    setze(emZeile, 'Verbräuche aus dem Energiemanager erscheinen hier, sobald in den Add-on-Optionen em_url, em_benutzer und em_passwort gesetzt sind.');
  } else if (sch.knoten.some((n) => n.em || n.em_feld)) {
    zustand.emText = 'Energiemanager: Werte werden geholt …';
    setze(emZeile, zustand.emText);
    app.ladeEmWerte({ fortschritt: (st) => { if (emZeile.isConnected) setze(emZeile, `Energiemanager: Werte werden geholt (${st.fertig} von ${st.gesamt}) …`); } })
      .then((w) => {
        if (!flaeche.isConnected) return;
        zustand.werte = w || null;
        zustand.emText = null;
        setze(emZeile, w?.stand ? `Verbrauch der letzten 12 Monate aus dem Energiemanager (Stand ${w.stand.split('-').reverse().join('.')}), ▲/▼ gegenüber dem Jahr davor.` : '');
        zeichne();
      })
      .catch((e) => { if (emZeile.isConnected) setze(emZeile, `Energiemanager: ${e.message}`); });
  } else {
    setze(emZeile, 'An keinem dieser Zähler ist ein „EM-Zähler“ eingetragen.');
  }
}
