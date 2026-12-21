// anlagennetz.js – Anlagen mit ihren Leitungen (0.26): Übersicht eines Gewerks im breiten Panel.
//
// Daten von /api/netz/anlagen: je Anlage eine Farbe, die Leitungen in 3D danach gefärbt
// (viewer.setzeFarbNetz, gestrichelt = vermutet). Antippen in der Liste hebt die Anlage hervor,
// „Nur diese zeigen“ öffnet sie allein (app.zeigeAnlageImPlan). Eine Leitung in 3D antippen wählt
// die Anlage hier (Rückgabe `waehle`, main.js ruft sie aus tippen()). Nutzerdaten nur als Text.

import { el, setze, zahl, datum } from './dom.js';

// Geschoss-Kürzel kurz: bis 4 einzeln, sonst „erstes … letztes (n)“
function geschosseText(liste) {
  if (liste.length <= 4) return liste.join(', ');
  return `${liste[0]} … ${liste[liste.length - 1]} (${liste.length})`;
}

// Anzeigename: Name, AKS nur dazu, wenn der Name sie nicht schon nennt
function namen(a) {
  const name = a.name || a.aks || '?';
  return { name, aks: a.aks && !name.includes(a.aks) ? a.aks : '' };
}

export function zeigeAnlagenUebersicht(panel, d) {
  const app = panel.app;
  const zustand = { gewaehlt: null, suche: '' };
  const liste = el('div', { class: 'an-liste', role: 'list' });
  const anteil = (a) => (a.teile ? Math.round((100 * a.vermutet) / a.teile) : 0);

  const passt = (a) => {
    const s = zustand.suche;
    return !s || `${a.name || ''} ${a.aks || ''} ${a.geschosse.join(' ')}`.toLowerCase().includes(s);
  };

  const zeile = (a) => {
    const aktiv = zustand.gewaehlt === a.index;
    const { name, aks } = namen(a);
    return el('div', { class: `an-zeile${aktiv ? ' aktiv' : ''}`, role: 'listitem', 'data-index': String(a.index) },
      el('button', {
        class: 'an-wahl', type: 'button', 'aria-pressed': String(aktiv),
        onclick: () => waehle(aktiv ? null : a.index),
      },
      el('i', { class: 'farbe', style: { '--farbe': a.farbe }, 'aria-hidden': 'true' }),
      el('span', { class: 'an-name' }, el('strong', { text: name }), aks ? el('small', { text: aks }) : null),
      el('span', { class: 'an-zahlen' },
        el('span', { text: `${zahl(a.teile, 0)} Teile` }),
        a.vermutet ? el('small', { text: `${anteil(a)} % vermutet` }) : null),
      el('span', { class: 'an-geschosse', text: geschosseText(a.geschosse) })),
      aktiv ? el('div', { class: 'knoepfe an-knoepfe' },
        el('button', {
          class: 'knopf', type: 'button',
          onclick: async () => { await app.zeigeAnlageImPlan(a.id); app.zeigeAnlage(a.id); },   // Karte statt der Liste
        }, 'Nur diese zeigen'),
        el('button', { class: 'knopf', type: 'button', onclick: () => app.zeigeAnlage(a.id) }, 'Karte')) : null);
  };

  const zeichne = () => {
    const sichtbar = d.anlagen.filter((a) => passt(a) || a.index === zustand.gewaehlt);
    setze(liste, ...(sichtbar.length ? sichtbar.map(zeile) : [el('p', { class: 'hinweistext', text: 'Keine Anlage passt zur Suche.' })]));
  };

  // Anlage wählen (null = alle farbig); vonPlan: aus dem Antippen einer Leitung → Zeile ins Bild rollen
  function waehle(index, { vonPlan = false } = {}) {
    zustand.gewaehlt = index;
    app.hebeNetzHervor(index);
    zeichne();
    if (vonPlan && index !== null) {
      if (!liste.isConnected || panel.el.hidden) zeigen();      // Panel zeigt inzwischen etwas anderes / ist zu
      liste.querySelector('.an-zeile.aktiv')?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }
  }

  const suche = el('input', { type: 'search', class: 'an-suche', placeholder: 'Anlage suchen (Name, AKS, Geschoss)', 'aria-label': 'Anlage suchen' });
  suche.addEventListener('input', () => { zustand.suche = suche.value.trim().toLowerCase(); zeichne(); });

  const gewerke = d.gewerke.length > 1 ? el('div', { class: 'chips' }, d.gewerke.map((g) => el('button', {
    class: `chip${g.gewerk === d.gewerk ? ' aktiv' : ''}`, type: 'button', 'aria-pressed': String(g.gewerk === d.gewerk),
    onclick: () => { if (g.gewerk !== d.gewerk) app.zeigeAnlagenNetz(g.gewerk); },
  }, g.name))) : null;

  const verm = d.anlagen.reduce((s, a) => s + a.vermutet, 0), teile = d.anlagen.reduce((s, a) => s + a.teile, 0);
  const zeigen = () => {
    panel.zeige(
      el('h2', { text: 'Anlagen mit ihren Leitungen' }),
      gewerke,
      el('p', { class: 'hinweistext', text: 'Farbe je Anlage, gestrichelt = vermutet (kein Bauteil der Anlage daran, '
        + 'sondern Kennzeichnung oder Anschluss daneben). Eine Leitung in 3D antippen wählt die Anlage.' }),
      suche,
      liste,
      el('div', { class: 'knoepfe' },
        el('button', { class: 'knopf', type: 'button', onclick: () => waehle(null) }, 'Alle farbig'),
        el('button', { class: 'knopf', type: 'button', onclick: () => { app.netzAus(); panel.schliesse(); } }, 'Ausblenden')),
      el('p', { class: 'hinweistext', text: `${d.anlagen.length} Anlagen, ${zahl(teile, 0)} Netzteile`
        + (verm ? `, davon ${Math.round((100 * verm) / teile)} % vermutet` : '')
        + '. Grundlage: Leitungsnetz der TGA-Pläne, die Bauteile daran und die Kennzeichnungen der Pläne'
        + (d.netz_erstellt ? ` (Netzstand ${datum(d.netz_erstellt)}).` : '.') }),
    );
    panel.setzeBreit(true);
  };
  zeigen();
  zeichne();
  return waehle;
}
