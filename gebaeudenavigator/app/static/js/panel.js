// panel.js – Seitenpanel (PC) bzw. Bottom-Sheet (Handy):
// Suchtreffer, Bauteil-Karte, Formular, Ketten, Verknüpfen, Räume, Türen, Anlagen.

import * as api from './api.js';
import { el, setze, $, toast, fehler, zahl, datum, auswahl } from './dom.js';
import { verkleinereBild } from './foto.js';
import { anlagenOptionen, bauteileJeAnlage, anlageFormular, gewerkWahl, gewerkName } from './anlagen.js';
import { emAbschnitt, kurzZeile, hinweise } from './em.js';

const ART_TEXT = {
  versorgt: { aus: 'versorgt →', ein: '← versorgt von' },
  gehoert_zu: { aus: 'gehört zu →', ein: '← umfasst' },
  siehe_auch: { aus: 'siehe auch', ein: 'siehe auch' },
};
// Zusammenhänge neben dem Leitungsnetz (zusammenhaenge.ARTEN) in Anzeige-Reihenfolge: [Art, Richtung, Überschrift]
const ZUSAMMENHANG = [
  ['regelt', 'aus', 'Regelt'], ['regelt', 'ein', 'Wird geregelt von'],
  ['verstellt', 'aus', 'Verstellt'], ['verstellt', 'ein', 'Wird verstellt von'],
  ['begrenzt', 'aus', 'Begrenzt'], ['begrenzt', 'ein', 'Wird begrenzt von'],
  ['schaltet_ab', 'aus', 'Schaltet ab'], ['schaltet_ab', 'ein', 'Wird abgeschaltet von'],
  ['ueberwacht', 'aus', 'Überwacht'], ['ueberwacht', 'ein', 'Wird überwacht von'],
  ['misst', 'aus', 'Misst'], ['misst', 'ein', 'Wird gemessen von'],
  ['gruppe', null, 'Gehört zusammen mit'],
];
const ZUSAMMENHANG_ARTEN = new Set(ZUSAMMENHANG.map(([art]) => art));
const VERMUTLICH = 'vermutlich: ';
const ABSPERR_TYPEN = new Set(['schieber', 'sicherung', 'uv', 'hv']);
const STATUS_TEXT = { in_betrieb: 'in Betrieb', ausser_betrieb: 'außer Betrieb', entfernt: 'entfernt' };
const QUELLE_TEXT = { netz: 'aus dem Leitungsnetz', em: 'aus dem Zählerbaum im Energiemanager', plan: 'aus der Zuleitung im Plan', strom: 'aus dem Stromkreis im Plan', aks: 'aus der Kennzeichnung im Plan' };
const GEWERK_QUELLE = { hand: 'von Hand', netz: 'aus dem Leitungsnetz', anlage: 'aus der Anlage', typ: 'aus dem Bauteiltyp' };
const EM_FELD = 'EM-Zähler';
// Stromkreise/hervorgehobene Geräte: Magenta – keine Plan-Ebene hat diese Farbe (445 Beleuchtung ist gelb)
const KREIS_FARBE = '#d6008f';
const istZaehler = (typ) => typ?.schluessel === 'zaehler' || /zähler/i.test(typ?.name || '');

export class Panel {
  constructor(app) {
    this.app = app;
    this.el = $('#panel');
    this.inhalt = $('#panel-inhalt');
    this.b = null;
    $('#panel-zu').addEventListener('click', () => this.schliesse());
    $('#panel-groesse').addEventListener('click', () => this.el.classList.toggle('gross'));
  }

  get z() { return this.app.z; }
  get darf() { return !!this.z.info?.darf_bearbeiten; }

  zeige(...kinder) {
    setze(this.inhalt, ...kinder);
    this.setzeBreit(false);
    this.el.hidden = false;
    this.inhalt.scrollTop = 0;
    $('#fab-neu').classList.add('panel-offen');
  }

  // breit (Zählerschema): am PC bis 820 px, das 3D-Bild bleibt links sichtbar
  setzeBreit(an) {
    this.el.classList.toggle('breit', !!an);
    $('#fab-neu').classList.toggle('panel-breit', !!an);
  }

  // ausblenden, ohne Auswahl/Aktion zu beenden (Handy: Plan frei zum Antippen)
  verstecke() {
    this.el.hidden = true;
    $('#fab-neu').classList.remove('panel-offen');
  }

  schliesse() {
    this.el.hidden = true;
    this.el.classList.remove('gross');
    $('#fab-neu').classList.remove('panel-offen');
    this.b = null;
    this.app.auswahlAufheben();
  }

  typ(id) { return this.z.typen.get(id) || { name: '?', symbol: '?', farbe: '#5f6368', felder: [], schluessel: '' }; }

  punkt(typ) {
    return el('span', { class: 'typ-punkt', style: { '--farbe': typ.farbe } }, typ.symbol);
  }

  ortText(b) {
    const g = this.z.geschossNachId(b.geschoss_id);
    return [g?.kurz || g?.name, b.raum].filter(Boolean).join(' · ');
  }

  // --- Suchtreffer --------------------------------------------------------

  zeigeTreffer(erg, q) {
    const teile = [el('h2', { text: `Suche „${q}“` })];
    const andere = erg.andere_gebaeude || [];
    if (!erg.bauteile.length && !erg.raeume.length && !erg.tueren?.length && !erg.anlagen?.length && !erg.stromkreise?.length) {
      teile.push(el('p', { class: 'hinweistext', text: andere.length ? `In ${this.z.gebaeude.name} nichts gefunden.` : 'Nichts gefunden.' }));
    }
    if (andere.length) {
      teile.push(el('h3', { text: 'In anderen Gebäuden' }));
      teile.push(el('ul', { class: 'liste' }, andere.map((g) => el('li', { onclick: () => this.app.sucheIn(g.id, q) },
        el('span', { class: 'geb-zeichen', text: g.kurz }),
        el('div', { class: 'haupt' }, el('div', { text: g.name }),
          el('div', { class: 'neben', text: `${g.anzahl} Bauteil${g.anzahl === 1 ? '' : 'e'} – dorthin wechseln` }))))));
    }
    const gefAnlagen = (erg.anlagen || []).filter((a) => this.z.anlagen.has(a.id));
    if (gefAnlagen.length) {
      const baum = this.app.anlagenBaum();
      teile.push(el('h3', { text: `Anlagen (${gefAnlagen.length})` }));
      teile.push(el('ul', { class: 'liste' }, gefAnlagen.map((a) => el('li', { onclick: () => this.app.zeigeAnlage(a.id) },
        el('span', { class: 'typ-punkt', style: { '--farbe': baum.farbe(a.id) } }, 'A'),
        el('div', { class: 'haupt' }, el('div', { text: baum.titel(a.id) }),
          el('div', { class: 'neben', text: baum.pfad(a.id).slice(0, -1).map((x) => x.name).join(' › ') || 'Anlage' }))))));
    }
    if (erg.bauteile.length) {
      teile.push(el('h3', { text: `Bauteile (${erg.bauteile.length})` }));
      teile.push(el('ul', { class: 'liste' }, erg.bauteile.map((b) => this.bauteilZeile(b))));
    }
    if (erg.stromkreise?.length) {
      teile.push(el('h3', { text: `Stromkreise (${erg.stromkreise.length})` }));
      teile.push(el('ul', { class: 'liste' }, erg.stromkreise.map((k) => el('li', { onclick: () => this.app.zeigeStromkreis(k.stromkreis) },
        el('span', { class: 'typ-punkt', style: { '--farbe': KREIS_FARBE } }, 'S'),
        el('div', { class: 'haupt' }, el('div', { text: k.stromkreis }),
          el('div', { class: 'neben', text: `${k.geraete} Gerät${k.geraete === 1 ? '' : 'e'} im Plan` }))))));
    }
    if (erg.raeume.length) {
      teile.push(el('h3', { text: `Räume (${erg.raeume.length})` }));
      teile.push(el('ul', { class: 'liste' }, erg.raeume.map((r) => el('li', { onclick: () => this.app.zeigeRaum(r.nummer, r.geschoss_id) },
        el('span', { class: 'typ-punkt', style: { '--farbe': '#8796a8' } }, 'R'),
        el('div', { class: 'haupt' }, el('div', { text: r.nummer }),
          el('div', { class: 'neben', text: [r.name, this.z.geschossNachId(r.geschoss_id)?.kurz].filter(Boolean).join(' · ') }))))));
    }
    if (erg.tueren?.length) {
      teile.push(el('h3', { text: `Türen (${erg.tueren.length})` }));
      teile.push(el('ul', { class: 'liste' }, erg.tueren.map((t) => el('li', { onclick: () => this.app.zeigeTuer(t.id) },
        el('span', { class: 'typ-punkt', style: { '--farbe': '#6d4c41' } }, 'T'),
        el('div', { class: 'haupt' }, el('div', { text: t.nummer }),
          el('div', { class: 'neben', text: this.z.geschossNachId(t.geschoss_id)?.name || '' }))))));
    }
    this.zeige(...teile);
  }

  bauteilZeile(b, extra) {
    const typ = this.typ(b.typ_id);
    return el('li', { onclick: () => this.app.zeigeBauteil(b.id) },
      this.punkt(typ),
      el('div', { class: 'haupt' },
        el('div', { text: `${b.kennung} – ${b.name}` }),
        el('div', { class: 'neben', text: [typ.name, this.ortText(b)].filter(Boolean).join(' · ') })),
      extra || null);
  }

  // --- Bauteil-Karte ------------------------------------------------------

  async zeigeBauteil(id) {
    this.ladeId = id;
    if (!this.b || this.b.id !== id) this.zeige(el('p', { class: 'hinweistext' }, el('span', { class: 'lade' }), ' lädt …'));
    try {
      const b = await api.get(`/api/bauteile/${id}`);
      if (this.ladeId !== id) return;
      this.b = b;
      this.render(b);
    } catch (e) { fehler(e); }
  }

  render(b) {
    const typ = this.typ(b.typ_id);
    const baum = this.app.anlagenBaum();
    const anlage = baum.nachId.get(b.anlage_id);
    const oberste = anlage ? baum.pfad(anlage.id)[0] : null;
    const anlageLink = anlage ? el('span', { class: 'anlage-wert' },
      el('a', { href: '#', onclick: (ev) => { ev.preventDefault(); this.app.zeigeAnlage(anlage.id); } },
        `${baum.nummer(anlage.id)} ${baum.pfad(anlage.id).map((x) => x.name).join(' › ')}`),
      el('button', {
        class: 'knopf klein', type: 'button', title: `${oberste.name}: Bauteile und Leitungen der Anlage im Plan`,
        onclick: () => this.app.zeigeAnlageImPlan(oberste.id),
      }, 'Anlage im Plan')) : '–';
    const g = this.z.geschossNachId(b.geschoss_id);
    const raum = this.z.raeume.find((r) => r.nummer === b.raum && r.geschoss_id === b.geschoss_id);
    const eig = [
      ['Geschoss', g ? `${g.name}` : '–'],
      ['Raum', b.raum ? (raum?.name ? `${b.raum} (${raum.name})` : b.raum) : '–'],
      ['Höhe über Boden', `${zahl(b.z)} m`],
      ['Anlage', anlageLink],
      ['Gewerk', b.gewerk_wirksam ? `${gewerkName(this.z.gewerke, b.gewerk_wirksam)}${GEWERK_QUELLE[b.gewerk_quelle] ? ` (${GEWERK_QUELLE[b.gewerk_quelle]})` : ''}` : '–'],
      ...Object.entries(b.felder || {}).filter(([, w]) => w).map(([k, w]) => [k, w]),
    ];
    const strom = b.stromanschluss;
    if (strom) eig.push([strom.kreise.length > 1 ? 'Stromkreise' : 'Stromkreis', this.stromanschluss(strom)]);
    if (b.beschreibung) eig.push(['Beschreibung', b.beschreibung]);

    const knoepfe = [
      el('button', { class: 'knopf', type: 'button', onclick: () => this.app.zeigeBauteil(b.id, { fliegen: true }) }, 'Im Plan zeigen'),
      el('button', {
        class: 'knopf', type: 'button', title: 'Begehung 1,5 m vor diesem Bauteil beginnen, Blick darauf',
        onclick: () => this.app.starteBegehung({ bauteilId: b.id }),
      }, 'Von hier begehen'),
      el('button', { class: 'knopf kette', type: 'button', onclick: () => this.zeigeKette('auf') }, 'Was sperrt das ab?'),
      el('button', { class: 'knopf kette', type: 'button', onclick: () => this.zeigeKette('ab') }, 'Was hängt dran?'),
      this.z.geschosse.some((g) => g.tga?.length) ? el('button', {
        class: 'knopf netz', type: 'button', title: 'Leitungsnetz hinter diesem Bauteil aus den TGA-Plänen, über alle Geschosse',
        onclick: () => this.zeigeNetzBereich(b),
      }, 'Bereich dahinter') : null,
      istZaehler(typ) && this.z.geschosse.some((g) => g.tga?.length) ? el('button', {
        class: 'knopf netz', type: 'button', title: 'Zählerschema dieses Netzes, dieser Zähler mit seinem Bereich hervorgehoben',
        onclick: () => this.app.zeigeZaehlerVon(b.id),
      }, 'Zählerschema') : null,
      b.felder?.Verteiler && this.z.geschosse.some((g) => g.geraete?.n) ? el('button', {
        class: 'knopf netz', type: 'button', title: 'Stromkreise dieser Verteilung laut Plan, die Geräte im Plan hervorgehoben',
        onclick: () => this.app.zeigeVerteilerGeraete(b.id),
      }, 'Stromkreise (Plan)') : null,
      b.felder?.Stromkreis ? el('button', {
        class: 'knopf netz', type: 'button', title: 'Alle Geräte dieses Stromkreises im Plan hervorheben',
        onclick: () => this.app.zeigeStromkreis(b.felder.Stromkreis.split(',')[0].trim()),
      }, 'Stromkreis zeigen') : null,
    ];
    const bearbeiten = this.darf && b.status !== 'entfernt' ? [
      el('button', { class: 'knopf', type: 'button', onclick: () => this.formular(b) }, 'Bearbeiten'),
      el('button', { class: 'knopf', type: 'button', onclick: () => this.app.starteVerschieben(b) }, 'Verschieben'),
      el('button', { class: 'knopf', type: 'button', onclick: () => this.verknuepfen(b) }, 'Verknüpfen'),
      this.fotoKnopf(b),
      el('button', { class: 'knopf', type: 'button', onclick: () => this.app.druckeEtiketten([b.kennung]) }, 'Etikett'),
      el('button', { class: 'knopf gefahr', type: 'button', onclick: () => this.entfernen(b) }, 'Entfernen'),
    ] : [];

    this.zeige(
      el('div', { class: 'kopfzeile' }, this.punkt(typ),
        el('div', {}, el('div', { class: 'kennung-gross', text: b.kennung }), el('div', { class: 'unterzeile', text: typ.name }))),
      el('h2', { text: b.name }),
      b.status !== 'in_betrieb' ? el('span', { class: 'badge fehler', text: STATUS_TEXT[b.status] || b.status }) : null,
      b.zugang ? el('div', { class: 'zugang' }, el('b', { text: 'Zugang' }), b.zugang) : null,
      el('dl', { class: 'eigenschaften' }, eig.map(([k, w]) => [el('dt', { text: k }), el('dd', {}, w)])),
      el('div', { class: 'knoepfe' }, knoepfe),
      bearbeiten.length ? el('div', { class: 'knoepfe' }, bearbeiten) : null,
      istZaehler(typ) && b.felder?.[EM_FELD] && this.z.info?.em_konfiguriert ? emAbschnitt(this.app, b) : null,
      this.anhaenge(b),
      this.zusammenhaenge(b),
      this.verknuepfungen(b),
      this.historie(b),
    );
  }

  // Stromkreis laut Plan: Anschluss-Symbol neben dem Bauteil, dessen Text das Gerät nennt („DLE 21 kW“)
  stromanschluss(s) {
    return [
      s.kreise.map((k) => el('div', {},
        el('a', { href: '#', title: 'Alle Geräte dieses Stromkreises im Plan hervorheben',
          onclick: (ev) => { ev.preventDefault(); this.app.zeigeStromkreis(k.stromkreis); } }, k.stromkreis),
        ' aus ', this.verteilerLink(k))),
      el('div', { class: 'neben' }, 'laut Plan: ',
        el('a', { href: '#', title: 'Anschluss-Symbol im Plan zeigen',
          onclick: (ev) => { ev.preventDefault(); this.app.zeigeGeraet(s.geraet_id, { fliegen: true }); } }, `„${s.text}“`),
        `, ${zahl(s.abstand)} m daneben`),
    ];
  }

  anhaenge(b) {
    if (!b.anhaenge.length) return null;
    return el('section', {},
      el('h3', { text: `Fotos & Dokumente (${b.anhaenge.length})` }),
      el('div', { class: 'fotos' }, b.anhaenge.map((a) => {
        const href = api.url(`/api/anhaenge/${a.id}/datei`);
        const inhalt = a.mime.startsWith('image/')
          ? el('a', { href, target: '_blank', rel: 'noopener', title: a.titel || 'Foto' }, el('img', { src: href, alt: a.titel || 'Foto', loading: 'lazy' }))
          : el('a', { class: 'datei', href, target: '_blank', rel: 'noopener', title: a.titel || 'PDF' }, 'PDF');
        return inhalt;
      })));
  }

  // Was regelt, überwacht, schaltet, misst dieses Bauteil – und umgekehrt (aus der Kennzeichnung oder von Hand)
  zusammenhaenge(b) {
    const liste = b.verknuepfungen.filter((v) => ZUSAMMENHANG_ARTEN.has(v.art) && v.status !== 'entfernt');
    if (!liste.length) return null;
    return el('section', { class: 'zusammenhaenge' },
      el('h3', { text: `Zusammenhänge (${liste.length})` }),
      ZUSAMMENHANG.map(([art, richtung, titel]) => {
        const teil = liste.filter((v) => v.art === art && (!richtung || v.richtung === richtung));
        if (!teil.length) return null;
        return [el('h4', { text: titel }), el('ul', { class: 'liste' }, teil.map((v) => this.zusammenhangZeile(b, v)))];
      }),
      el('div', { class: 'knoepfe' }, el('button', {
        class: 'knopf', type: 'button', title: 'Diese Bauteile im Plan hervorheben, mit Linien zu diesem Bauteil',
        onclick: () => this.app.zeigeZusammenhaenge(b, liste),
      }, 'Zusammenhänge im Plan')));
  }

  zusammenhangZeile(b, v) {
    const vermutlich = v.quelle && v.notiz.startsWith(VERMUTLICH);
    const grund = vermutlich ? v.notiz.slice(VERMUTLICH.length) : v.notiz;
    const ort = v.geschoss_id !== b.geschoss_id || v.raum !== b.raum ? this.ortText(v) : '';
    return el('li', { onclick: () => this.app.zeigeBauteil(v.bauteil_id) },
      this.punkt(this.typ(v.typ_id)),
      el('div', { class: 'haupt' }, el('div', { text: `${v.kennung} – ${v.name}` }),
        el('div', { class: 'neben', title: grund || null },
          vermutlich ? [el('span', { class: 'badge vermutlich', text: 'vermutlich', title: 'Der Plan legt es nahe, sagt es aber nicht eindeutig' }), ' '] : null,
          v.quelle ? null : [el('span', { class: 'badge', text: 'von Hand' }), ' '],
          [ort, grund].filter(Boolean).join(' · '))),
      this.darf ? el('button', {
        class: 'weg', type: 'button', title: 'Zusammenhang lösen', 'aria-label': 'Zusammenhang lösen',
        onclick: (ev) => { ev.stopPropagation(); this.loeseVerknuepfung(v); },
      }, '×') : null);
  }

  verknuepfungen(b) {
    const liste = b.verknuepfungen.filter((v) => !ZUSAMMENHANG_ARTEN.has(v.art));
    return el('section', {},
      el('h3', { text: `Verknüpfungen (${liste.length})` }),
      liste.length ? el('ul', { class: 'liste' }, liste.map((v) => el('li', { onclick: () => this.app.zeigeBauteil(v.bauteil_id) },
        el('span', { class: 'richtung', text: ART_TEXT[v.art]?.[v.richtung] || v.art }),
        this.punkt(this.typ(v.typ_id)),
        el('div', { class: 'haupt' }, el('div', { text: `${v.kennung} – ${v.name}` }),
          v.notiz || v.quelle ? el('div', { class: 'neben' },
            v.quelle ? el('span', { class: 'badge auto', text: 'automatisch', title: QUELLE_TEXT[v.quelle] || v.quelle }) : null,
            v.quelle && v.notiz ? ' ' : null, v.notiz || null) : null),
        this.darf ? el('button', {
          class: 'weg', type: 'button', title: 'Verknüpfung lösen', 'aria-label': 'Verknüpfung lösen',
          onclick: (ev) => { ev.stopPropagation(); this.loeseVerknuepfung(v); },
        }, '×') : null)))
        : el('p', { class: 'hinweistext', text: 'Noch keine. Über „Verknüpfen“ z. B. festhalten, welcher Schieber diesen Strang absperrt.' }));
  }

  historie(b) {
    if (!b.historie.length) return null;
    return el('details', {},
      el('summary', { class: 'hinweistext', text: `Historie (${b.historie.length})` }),
      el('ul', { class: 'liste historie' }, b.historie.map((h) => el('li', {},
        `${datum(h.zeit)} · ${h.benutzer || '?'} · ${h.aktion}`,
        Object.keys(h.details || {}).length ? el('div', { text: beschreibeDetails(h.details) }) : null))));
  }

  fotoKnopf(b) {
    const eingabe = el('input', { type: 'file', accept: 'image/*,application/pdf', hidden: true });
    eingabe.addEventListener('change', async () => {
      const datei = eingabe.files[0];
      if (!datei) return;
      try {
        toast('Wird hochgeladen …');
        const blob = datei.type.startsWith('image/') ? await verkleinereBild(datei) : datei;
        const form = new FormData();
        form.append('datei', blob, blob.name || datei.name || 'foto.jpg');
        form.append('titel', '');
        await api.api(`/api/bauteile/${b.id}/anhaenge`, { methode: 'POST', form });
        toast('Gespeichert.');
        this.zeigeBauteil(b.id);
      } catch (e) { fehler(e); }
    });
    return el('button', { class: 'knopf', type: 'button', onclick: () => eingabe.click() }, 'Foto', eingabe);
  }

  async loeseVerknuepfung(v) {
    const auto = v.quelle ? `\n\nSie wurde automatisch ${QUELLE_TEXT[v.quelle] || ''} abgeleitet und wird danach nicht wieder angelegt.` : '';
    if (!confirm(`Verknüpfung mit ${v.kennung} lösen?${auto}`)) return;
    try {
      await api.del(`/api/verknuepfungen/${v.id}`);
      this.app.ladeVerknuepfungen();
      this.zeigeBauteil(this.b.id);
    } catch (e) { fehler(e); }
  }

  async entfernen(b) {
    if (!confirm(`${b.kennung} „${b.name}“ als entfernt markieren? (Historie und Kennung bleiben erhalten.)`)) return;
    try {
      await api.del(`/api/bauteile/${b.id}`);
      this.app.bauteilEntfernt(b.id);
      this.schliesse();
      toast(`${b.kennung} entfernt.`);
    } catch (e) { fehler(e); }
  }

  // --- Ketten -------------------------------------------------------------

  async zeigeKette(richtung) {
    const b = this.b;
    if (!b) return;
    try {
      const k = await api.get(`/api/bauteile/${b.id}/kette?richtung=${richtung}`);
      this.app.setzeKette(k);
      const andere = k.knoten.filter((x) => x.id !== b.id);
      const geschosse = new Set(k.knoten.map((x) => x.geschoss_id));
      const titel = richtung === 'auf' ? `Was versorgt ${b.kennung}?` : `Was hängt an ${b.kennung}?`;
      const teile = [
        el('button', { class: 'knopf', type: 'button', onclick: () => { this.app.setzeKette(null); this.render(b); } }, '← zurück'),
        el('h2', { text: titel }),
      ];
      if (!andere.length) {
        const bezug = b.verknuepfungen.some((v) => ZUSAMMENHANG_ARTEN.has(v.art))
          && !b.verknuepfungen.some((v) => v.art === 'versorgt');
        teile.push(el('p', { class: 'hinweistext', text: bezug
          ? 'Dieses Bauteil hängt laut Plan an keiner Leitung. Wozu es gehört, steht in der Karte unter „Zusammenhänge“.'
          : richtung === 'auf'
          ? 'Keine vorgelagerten Bauteile verknüpft. Mit „Verknüpfen → wird versorgt von …“ festhalten, woher dieses Bauteil kommt.'
          : 'Nichts verknüpft, was von diesem Bauteil versorgt wird.' }));
      } else {
        if (richtung === 'auf') {
          const sperren = andere.filter((x) => ABSPERR_TYPEN.has(this.typ(x.typ_id).schluessel));
          if (sperren.length) {
            teile.push(el('h3', { text: 'Absperren / Abschalten über' }));
            teile.push(el('ul', { class: 'liste' }, sperren.map((x) => this.bauteilZeile(x, el('span', { class: 'neben', text: `Stufe ${x.tiefe}` })))));
          }
        }
        teile.push(el('h3', { text: `Ganze Kette (${andere.length})` }));
        teile.push(el('ul', { class: 'liste' }, andere.map((x) => this.bauteilZeile(x, el('span', { class: 'neben', text: `Stufe ${x.tiefe}` })))));
        if (geschosse.size > 1) {
          teile.push(el('div', { class: 'warnung' }, 'Die Kette geht über mehrere Geschosse. ',
            el('button', { class: 'knopf', type: 'button', onclick: () => this.app.zeigeAlle3D() }, 'In 3D zeigen')));
        }
      }
      this.zeige(...teile);
    } catch (e) { fehler(e); }
  }

  // --- Netzbereich (aus den TGA-Plänen) --------------------------------------

  async zeigeNetzBereich(b, { medium = null, richtung = 'auto' } = {}, versuch = 0) {
    const token = {};
    this.netzToken = token;
    const zurueck = el('button', { class: 'knopf', type: 'button', onclick: () => { this.netzToken = null; this.render(b); } }, '← zurück');
    if (!versuch) this.zeige(zurueck, el('p', { class: 'hinweistext' }, el('span', { class: 'lade' }), ' Bereich wird ermittelt …'));
    let e;
    try {
      e = await this.app.ladeNetzBereich(b.id, { medium, richtung });
    } catch (err) {
      if (this.netzToken !== token) return;
      this.zeige(zurueck, el('h2', { text: `Bereich hinter ${b.kennung}` }),
        el('p', { class: 'warnung', text: err.message || 'Bereich konnte nicht ermittelt werden.' }));
      return;
    }
    if (this.netzToken !== token) return;
    if (e.zustand === 'laeuft' && !e.geschosse) {
      // Netz wird gerade (erstmals) berechnet – nachfragen, solange diese Ansicht offen ist
      this.zeige(zurueck, el('h2', { text: `Bereich hinter ${b.kennung}` }),
        el('p', { class: 'hinweistext' }, el('span', { class: 'lade' }),
          ' Das Leitungsnetz aller TGA-Pläne wird berechnet (einmalig nach Planänderungen, etwa eine Minute) …'));
      if (versuch < 200) {
        setTimeout(() => { if (this.netzToken === token) this.zeigeNetzBereich(b, { medium, richtung }, versuch + 1); }, 3000);
      }
      return;
    }
    this.app.zeigeNetzBereich(e);
    this.renderNetzBereich(b, e);
  }

  renderNetzBereich(b, e) {
    const s = e.summe;
    const titel = { auto: `Bereich hinter ${b.kennung}`, umgekehrt: `Bereich vor ${b.kennung}`, ganz: `Netz an ${b.kennung}` }[e.richtung];
    const neu = (opt) => this.zeigeNetzBereich(b, { medium: e.medium, richtung: e.richtung, ...opt });
    const kurz = e.geschosse.map((g) => g.kurz);
    const knoepfe = [
      e.richtung !== 'ganz' ? el('button', { class: 'knopf', type: 'button', title: 'Die andere Seite des Bauteils (Zulauf)',
        onclick: () => neu({ richtung: e.richtung === 'umgekehrt' ? 'auto' : 'umgekehrt' }) }, 'Richtung umkehren') : null,
      e.richtung === 'ganz'
        ? el('button', { class: 'knopf', type: 'button', onclick: () => neu({ richtung: 'auto' }) }, 'Nur dahinter')
        : el('button', { class: 'knopf', type: 'button', onclick: () => neu({ richtung: 'ganz' }) }, 'Ganzes Netz'),
      el('button', { class: 'knopf', type: 'button', onclick: () => this.app.zeigeNetzBereich(e) }, 'Ganzen Bereich zeigen'),
      el('button', { class: 'knopf', type: 'button', onclick: () => { this.app.netzAus(); this.netzToken = null; this.render(b); } }, 'Ausblenden'),
      this.darf ? el('button', {
        class: 'knopf', type: 'button',
        title: e.einspeisung ? 'Fließrichtung wieder automatisch bestimmen (Verteiler bzw. tiefster Punkt)'
          : 'Hier beginnt das Netz (z. B. Hausanschluss): Fließrichtung, „Bereich dahinter“ und die abgeleiteten Verknüpfungen richten sich danach',
        onclick: async (ev) => {
          const knopf = ev.currentTarget;
          knopf.disabled = true;
          try {
            await api.post('/api/netz/einspeisung', { gebaeude_id: this.z.gebaeude.id, bauteil_id: b.id, an: !e.einspeisung });
            toast(e.einspeisung ? 'Einspeisung zurückgenommen.' : `${b.kennung} ist jetzt Einspeisung – Verknüpfungen werden neu abgeleitet.`);
            setTimeout(() => this.app.ladeVerknuepfungen(), 4000);
            neu({});
          } catch (err) { fehler(err); knopf.disabled = false; }
        },
      }, e.einspeisung ? 'Einspeisung zurücknehmen' : 'Als Einspeisung festlegen') : null,
    ];
    const zaehlerInfo = e.zaehler ? el('p', { class: 'hinweistext' }, 'Zähler im Netz: ',
      e.zaehler.eltern ? ['hinter ', this.bauteilLink(e.zaehler.eltern)] : 'kein Zähler davor',
      e.zaehler.kinder.length ? [`; ${e.zaehler.kinder.length} Zähler dahinter: `,
        e.zaehler.kinder.map((k, i) => [i ? ', ' : '', this.bauteilLink(k)])] : '; kein Zähler dahinter', '.') : null;
    const emZeile = b.felder?.[EM_FELD] && this.z.info?.em_konfiguriert ? el('p', { class: 'hinweistext' }, el('span', { class: 'lade' }), ' Energiemanager …') : null;
    if (emZeile) {
      this.app.ladeEmWerte({ fortschritt: (s) => setze(emZeile, el('span', { class: 'lade' }), ` Energiemanager: Werte werden geholt (${s.fertig} von ${s.gesamt}) …`) }).then((d) => {
        const w = d?.zaehler?.[String(b.id)];
        setze(emZeile, el('strong', { text: 'Energiemanager: ' }), w ? kurzZeile(w) : 'kein passender EM-Zähler', ' ', w ? hinweise(w) : null);
      }).catch((err) => setze(emZeile, `Energiemanager: ${err.message}`));
    }
    const medien = e.medien.length > 1 ? el('div', { class: 'chips' }, e.medien.map((m) => el('button', {
      class: `chip${m.medium === e.medium ? ' aktiv' : ''}`, type: 'button', 'aria-pressed': String(m.medium === e.medium),
      onclick: () => { if (m.medium !== e.medium) neu({ medium: m.medium }); },
    }, m.name))) : null;
    const zeile = (g) => el('tr', { class: 'klickbar', onclick: () => this.app.waehleGeschoss(g.geschoss_id) },
      el('td', {}, el('strong', { text: g.kurz })),
      el('td', { class: 'zahl', text: String(g.teile) }),
      el('td', { class: 'zahl', text: g.unsicher ? String(g.unsicher) : '' }),
      el('td', { class: 'zahl', text: g.aks ? String(g.aks) : '' }),
      el('td', { class: 'zahl', text: zahl(g.laenge_m, 0) }),
      el('td', { class: 'zahl', text: String(g.raeume.length) }),
      el('td', { class: 'zahl', text: String(g.bauteile.length) }));
    const tabelle = el('div', { class: 'scroll-x' }, el('table', { class: 'tabelle netz-tabelle' },
      el('thead', {}, el('tr', {}, [['Geschoss'], ['Teile', 'im Plan verbunden'], ['unsicher', 'nur über versetzte Schachtübergänge'],
        ['AKS', 'nicht verbunden, per AKS zugeordnet'], ['Rohr m', 'Rohrlänge ca.'], ['Räume'], ['Bauteile']].map(([t, tip]) =>
        el('th', { text: t, title: tip || '' })))),
      el('tbody', {}, e.geschosse.map(zeile))));
    const details = e.geschosse.map((g) => {
      const bauteile = g.bauteile.map((id) => this.z.bauteile.get(id)).filter(Boolean);
      return el('details', { class: 'netz-geschoss' },
        el('summary', {}, `${g.kurz} – ${g.raeume.length} Räume, ${bauteile.length} Bauteile`),
        g.raeume.length ? el('p', { class: 'raumliste' }, g.raeume.map((r, i) => [i ? ', ' : '',
          el('a', { href: '#', onclick: (ev) => { ev.preventDefault(); this.app.zeigeRaum(r.nummer, g.geschoss_id); } }, r.nummer),
          r.name ? ` ${r.name}` : ''])) : null,
        bauteile.length ? el('ul', { class: 'liste' }, bauteile.map((x) => this.bauteilZeile(x))) : null);
    });
    this.zeige(
      el('button', { class: 'knopf', type: 'button', onclick: () => { this.netzToken = null; this.render(b); } }, '← zurück'),
      el('h2', { text: titel }),
      el('p', { class: 'unterzeile' },
        el('span', { class: 'typ-punkt klein', style: { '--farbe': e.farbe } }, ''), ` ${e.medium_name}`,
        e.anlage ? ` · Anlage ${e.anlage}` : ''),
      medien,
      e.veraltet ? el('p', { class: 'warnung', text: 'Die TGA-Pläne haben sich geändert – das Leitungsnetz wird gerade neu berechnet. '
        + 'Gezeigt wird der letzte Stand.' }) : null,
      ...e.hinweise.map((h) => el('p', { class: 'warnung', text: h })),
      e.einspeisung ? el('p', { class: 'badges' }, el('span', { class: 'badge ok', text: 'Einspeisung', title: 'Von hier aus wird die Fließrichtung bestimmt' })) : null,
      zaehlerInfo,
      emZeile,
      el('dl', { class: 'eigenschaften' },
        el('dt', { text: 'Geschosse' }), el('dd', { text: kurz.length > 1 ? `${kurz.length} (${kurz[0]} … ${kurz.at(-1)})` : (kurz[0] || '–') }),
        el('dt', { text: 'Rohrlänge' }), el('dd', { text: `ca. ${zahl(s.laenge_m, 0)} m` }),
        el('dt', { text: 'Netzteile' }), el('dd', { text: `${s.verbunden} verbunden${s.unsicher ? `, ${s.unsicher} unsicher` : ''}${s.aks ? `, ${s.aks} per AKS` : ''}` })),
      this.app.netzLegende(e),
      el('div', { class: 'knoepfe' }, knoepfe),
      el('h3', { text: 'Je Geschoss' }),
      tabelle,
      ...details,
      el('p', { class: 'hinweistext', text: 'Automatisch aus den Rohren der TGA-Pläne: am Bauteil aufgetrennt; Zulauf ist die Seite '
        + 'mit der Einspeisung (sonst mit dem Verteiler bzw. zum tiefsten Geschoss), die andere ist der Bereich dahinter. '
        + 'Räume = nächster Raumstempel an den Rohren (ungefähr). '
        + (e.netz_erstellt ? `Netzstand ${datum(e.netz_erstellt)}.` : '') }),
    );
  }

  // --- Verknüpfen -----------------------------------------------------------

  verknuepfen(b) {
    const art = auswahl([
      ['wird_versorgt', `${b.kennung} wird versorgt von … (z. B. Schieber, UV)`],
      ['versorgt', `${b.kennung} versorgt … (z. B. Strang, Verbraucher)`],
      ['gehoert_zu', `${b.kennung} gehört zu …`],
      ['regelt', `${b.kennung} regelt … (z. B. Ventil, Ventilator)`],
      ['ueberwacht', `${b.kennung} überwacht …`],
      ['schaltet_ab', `${b.kennung} schaltet … ab`],
      ['misst', `${b.kennung} misst …`],
      ['gruppe', `${b.kennung} gehört zusammen mit …`],
      ['siehe_auch', 'siehe auch …'],
    ], 'wird_versorgt');
    const notiz = el('input', { type: 'text', maxlength: 500, placeholder: 'Notiz (optional), z. B. „sperrt Strang Ost“' });
    const suche = el('input', { type: 'search', placeholder: 'Anderes Bauteil suchen (Kennung, Name …)' });
    const treffer = el('ul', { class: 'liste' });
    const anlegen = async (zielId) => {
      const a = art.value;
      const daten = a === 'wird_versorgt'
        ? { von_id: zielId, zu_id: b.id, art: 'versorgt' }
        : { von_id: b.id, zu_id: zielId, art: a };
      try {
        await api.post('/api/verknuepfungen', { ...daten, notiz: notiz.value.trim() });
        toast('Verknüpft.');
        this.app.ladeVerknuepfungen();
        this.app.beendeAktion();
        this.zeigeBauteil(b.id);
      } catch (e) { fehler(e); }
    };
    let timer = null;
    suche.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        const q = suche.value.trim();
        if (!q) { treffer.replaceChildren(); return; }
        try {
          const erg = await api.get(`/api/suche${api.qs({ q, gebaeude_id: this.z.gebaeude.id })}`);
          setze(treffer, erg.bauteile.filter((x) => x.id !== b.id).map((x) => {
            const li = this.bauteilZeile(x);
            li.onclick = () => anlegen(x.id);
            return li;
          }));
        } catch (e) { fehler(e); }
      }, 250);
    });
    this.zeige(
      el('button', { class: 'knopf', type: 'button', onclick: () => { this.app.beendeAktion(); this.render(b); } }, '← zurück'),
      el('h2', { text: `${b.kennung} verknüpfen` }),
      el('div', { class: 'formular' },
        el('label', {}, 'Beziehung', art),
        el('label', {}, 'Notiz', notiz),
        el('button', {
          class: 'knopf primaer', type: 'button',
          onclick: () => this.app.starteVerknuepfen(b, (zielId) => anlegen(zielId)),
        }, 'Ziel im Plan antippen'),
        el('label', {}, 'oder suchen', suche)),
      treffer,
    );
    suche.focus();
  }

  // --- Räume ----------------------------------------------------------------

  zeigeRaum(raum) {
    const liste = [...this.z.bauteile.values()].filter((b) => b.raum === raum.nummer && b.geschoss_id === raum.geschoss_id);
    const g = this.z.geschossNachId(raum.geschoss_id);
    this.zeige(
      el('div', { class: 'kopfzeile' }, el('span', { class: 'typ-punkt', style: { '--farbe': '#8796a8' } }, 'R'),
        el('div', {}, el('div', { class: 'kennung-gross', text: raum.nummer }), el('div', { class: 'unterzeile', text: g?.name || '' }))),
      el('h2', { text: raum.name || 'Raum' }),
      raum.flaeche ? el('p', { class: 'hinweistext', text: `Fläche laut Plan: ${zahl(raum.flaeche)} m²` }) : null,
      el('div', { class: 'knoepfe' },
        el('button', {
          class: 'knopf primaer', type: 'button', title: 'Begehung in diesem Raum beginnen',
          onclick: () => this.app.starteBegehung({ raum }),
        }, 'Hier begehen'),
        el('button', {
          class: 'knopf', type: 'button', title: 'Link, der die Begehung in diesem Raum startet',
          onclick: () => kopiere(this.app.raumLink(raum.nummer)),
        }, 'Link kopieren'),
        el('button', {
          class: 'knopf', type: 'button', title: 'Etikett mit QR-Code für die Tür – startet die Begehung in diesem Raum',
          onclick: () => this.app.druckeRaumEtiketten([raum.nummer]),
        }, 'QR-Etikett')),
      this.darf ? el('div', { class: 'knoepfe' }, el('button', {
        class: 'knopf', type: 'button', onclick: () => this.app.starteSetzen({ raum: raum.nummer }),
      }, '+ Bauteil in diesem Raum')) : null,
      el('h3', { text: `Bauteile im Raum (${liste.length})` }),
      liste.length ? el('ul', { class: 'liste' }, liste.map((b) => this.bauteilZeile(b)))
        : el('p', { class: 'hinweistext', text: 'Noch keine Bauteile mit dieser Raumnummer.' }),
    );
  }

  // --- Türen (aus dem Plan) -------------------------------------------------

  zeigeTuer(t) {
    const z = this.z;
    const g = z.geschossNachId(t.geschoss_id);
    const raum = this.app.raumFuerTuer(t);
    const bauteil = [...z.bauteile.values()].find((b) => b.kennung === t.nummer);
    const nah = [...z.bauteile.values()]
      .filter((b) => b.geschoss_id === t.geschoss_id && b.kennung !== t.nummer)
      .map((b) => ({ b, d: Math.hypot(b.x - t.x, b.y - t.y) }))
      .filter((x) => x.d <= 6)
      .sort((a, c) => a.d - c.d);
    this.zeige(
      el('div', { class: 'kopfzeile' }, el('span', { class: 'typ-punkt', style: { '--farbe': '#6d4c41' } }, 'T'),
        el('div', {}, el('div', { class: 'kennung-gross', text: t.nummer }),
          el('div', { class: 'unterzeile', text: ['Tür aus dem Plan', g?.name].filter(Boolean).join(' · ') }))),
      raum ? el('p', {}, 'Raum: ', el('a', { href: '#', onclick: (ev) => { ev.preventDefault(); this.app.zeigeRaum(raum.nummer, raum.geschoss_id); } },
        `${raum.nummer}${raum.name ? ` (${raum.name})` : ''}`)) : null,
      el('div', { class: 'knoepfe' },
        bauteil
          ? el('button', { class: 'knopf primaer', type: 'button', onclick: () => this.app.zeigeBauteil(bauteil.id) }, 'Bauteil öffnen')
          : (this.darf ? el('button', { class: 'knopf primaer', type: 'button', onclick: () => this.app.uebernehmeTuer(t) }, 'Als Bauteil übernehmen') : null)),
      bauteil ? null : el('p', { class: 'hinweistext', text: 'Als Bauteil bekommt die Tür eine eigene Karte mit Fotos, Zugang, QR-Etikett und Verknüpfungen.' }),
      el('h3', { text: `Bauteile in der Nähe (${nah.length})` }),
      nah.length ? el('ul', { class: 'liste' }, nah.map(({ b, d }) => this.bauteilZeile(b, `${zahl(d, 1)} m`)))
        : el('p', { class: 'hinweistext', text: 'Keine Bauteile im Umkreis von 6 m.' }),
    );
  }

  // --- Fassadenelemente (Außenhaut) ---------------------------------------------

  zeigeFassadenelement(e, lage) {
    const g = lage.geschoss;
    const breite = Math.hypot(e.x1 - e.x0, e.y1 - e.y0);
    // schon übernommen? Bauteil im selben Geschoss ≤ 0,5 m von der Stelle, an der es stünde
    const bauteil = [...this.z.bauteile.values()].find((b) => b.geschoss_id === g?.id
      && Math.hypot(b.x - lage.x, b.y - lage.y) <= 0.5 && /fassade/i.test(b.name));
    const r = g ? this.app.raumBei(g.id, lage.x, lage.y) : null;
    const eig = [
      ['Fassade', e.name || '–'],
      e.typ ? ['Elementtyp', e.typ] : null,
      e.bereich ? ['Nutzungsbereich', e.bereich] : null,
      ['Breite', `${zahl(breite)} m`],
      ['Höhe', `${zahl(e.z0)} … ${zahl(e.z1)} m (${zahl(e.z1 - e.z0)} m hoch)`],
      ['Geschoss', g ? `${g.kurz} – ${g.name}` : '–'],
      ['Raum (nächster)', r ? el('a', { href: '#', onclick: (ev) => { ev.preventDefault(); this.app.zeigeRaum(r.nummer, r.geschoss_id); } },
        `${r.nummer}${r.name ? ` (${r.name})` : ''}`) : '–'],
    ].filter(Boolean);
    this.zeige(
      el('div', { class: 'kopfzeile' }, el('span', { class: 'typ-punkt', style: { '--farbe': '#6f8aa1' } }, 'F'),
        el('div', {}, el('div', { class: 'kennung-gross', text: e.typ ? `Fassadenelement ${e.typ}` : 'Fassadenelement' }),
          el('div', { class: 'unterzeile', text: ['Außenhaut', e.name].filter(Boolean).join(' · ') }))),
      el('dl', { class: 'eigenschaften' }, eig.map(([k, w]) => [el('dt', { text: k }), el('dd', {}, w)])),
      el('p', { class: 'hinweistext', text: 'Höhen wie die Geschosshöhen (relativ zum Bezug des Gebäudes).' }),
      el('div', { class: 'knoepfe' },
        bauteil
          ? el('button', { class: 'knopf primaer', type: 'button', onclick: () => this.app.zeigeBauteil(bauteil.id) }, 'Bauteil öffnen')
          : (this.darf && g ? el('button', { class: 'knopf', type: 'button', onclick: () => this.app.uebernehmeFassadenelement(e) }, 'Als Bauteil übernehmen') : null)),
      bauteil ? el('p', { class: 'hinweistext', text: `Schon als Bauteil übernommen: ${bauteil.kennung} – ${bauteil.name}` })
        : el('p', { class: 'hinweistext', text: 'Als Bauteil bekommt das Element eine eigene Karte mit Fotos, Zugang, QR-Etikett und Verknüpfungen (Pin knapp hinter der Fassade im Geschoss).' }),
    );
  }

  // --- Elektrogeräte (aus dem Plan) -------------------------------------------

  // Verweis auf das UV-Bauteil eines Stromkreises (oder Hinweis, wenn es keins gibt)
  verteilerLink(k) {
    if (k.bauteil) {
      return el('a', { href: '#', onclick: (ev) => { ev.preventDefault(); this.app.zeigeBauteil(k.bauteil.id, { fliegen: true }); } },
        `${k.bauteil.kennung} – ${k.bauteil.name}`);
    }
    return el('span', { class: 'neben', text: k.verteiler ? `${k.verteiler} (kein Verteiler-Bauteil mit diesem Namen)` : 'nicht erkennbar' });
  }

  zeigeGeraet(d) {
    const r = this.app.raumBei(d.geschoss_id, d.x, d.y);
    const attr = Object.entries(d.attribute || {}).filter(([, w]) => w && String(w).trim());
    const eig = [
      ['Geschoss', d.geschoss_name || d.geschoss_kurz || '–'],
      ['Raum (nächster)', r ? el('a', { href: '#', onclick: (ev) => { ev.preventDefault(); this.app.zeigeRaum(r.nummer, r.geschoss_id); } },
        `${r.nummer}${r.name ? ` (${r.name})` : ''}`) : '–'],
      ['Ebene', d.ebene_name || d.ebene],
      d.z != null ? ['Höhe über Boden', `${zahl(d.z)} m (Decke laut Deckenspiegel)`] : null,
      ['Block im Plan', d.block],
      ['Plan', d.plan_datei || '–'],
    ].filter(Boolean);
    const kreise = d.stromkreise || [];
    // Gebäudeautomation: Symbole ohne Stromkreis – dort ist der Abschnitt nur Rauschen
    const ga = String(d.ebene || '').startsWith('kg48');
    const ohneKreis = ga && !kreise.length;
    this.zeige(
      el('div', { class: 'kopfzeile' }, el('span', { class: 'typ-punkt', style: { '--farbe': d.farbe || '#5f6368' } }, ga ? 'GA' : 'E'),
        el('div', {}, el('div', { class: 'kennung-gross', text: d.name }),
          el('div', { class: 'unterzeile', text: ['Gerät aus dem Plan', d.geschoss_kurz].filter(Boolean).join(' · ') }))),
      ohneKreis ? null : el('h3', { text: kreise.length > 1 ? `Stromkreise (${kreise.length})` : 'Stromkreis' }),
      ohneKreis ? null : kreise.length ? el('ul', { class: 'liste' }, kreise.map((k) => el('li', {},
        el('span', { class: 'typ-punkt', style: { '--farbe': KREIS_FARBE } }, 'S'),
        el('div', { class: 'haupt' },
          el('div', { text: k.stromkreis }),
          el('div', { class: 'neben' }, 'Verteiler: ', this.verteilerLink(k))),
        el('button', { class: 'knopf klein', type: 'button', title: 'Alle Geräte dieses Stromkreises im Plan hervorheben',
          onclick: () => this.app.zeigeStromkreis(k.stromkreis) }, `${k.geraete} Gerät${k.geraete === 1 ? '' : 'e'}`))))
        : el('p', { class: 'hinweistext', text: 'Im Plan steht an diesem Gerät kein Stromkreis.' }),
      d.anschluss ? [el('h3', { text: 'Anschluss für' }), el('ul', { class: 'liste' },
        this.z.bauteile.get(d.anschluss.id) ? this.bauteilZeile(this.z.bauteile.get(d.anschluss.id), el('span', { class: 'neben', text: `${zahl(d.anschluss.abstand)} m` })) : null)] : null,
      el('dl', { class: 'eigenschaften' }, eig.map(([k, w]) => [el('dt', { text: k }), el('dd', {}, w)])),
      attr.length ? el('details', {}, el('summary', { text: `Angaben im Plan (${attr.length})` }),
        el('dl', { class: 'eigenschaften' }, attr.map(([k, w]) => [el('dt', { text: k }), el('dd', { text: String(w) })]))) : null,
      el('div', { class: 'knoepfe' },
        d.bauteil
          ? el('button', { class: 'knopf primaer', type: 'button', onclick: () => this.app.zeigeBauteil(d.bauteil.id) }, 'Bauteil öffnen')
          : (this.darf ? el('button', { class: 'knopf', type: 'button', onclick: () => this.app.uebernehmeGeraet(d) }, 'Als Bauteil übernehmen') : null)),
      d.bauteil ? el('p', { class: 'hinweistext', text: `Schon als Bauteil übernommen: ${d.bauteil.kennung} – ${d.bauteil.name}` })
        : d.anschluss ? el('p', { class: 'hinweistext', text: 'Das Gerät dazu gibt es schon als Bauteil (siehe oben), übernehmen ist nicht nötig.' })
        : el('p', { class: 'hinweistext', text: ga
          ? 'Nur nötig, wenn das Gerät Fotos, Zugang, QR-Etikett oder Verknüpfungen braucht. Komponenten mit AKS-Kennzeichnung legt der AKS-Import an.'
          : 'Nur nötig, wenn das Gerät Fotos, Zugang, QR-Etikett oder Verknüpfungen braucht. Die Verbindung zur UV kommt über den Stromkreis von selbst.' }),
    );
  }

  zeigeStromkreis(d) {
    const z = this.z;
    const je = new Map();
    for (const g of d.geraete) {
      const k = `${g.geschoss_id}`;
      if (!je.has(k)) je.set(k, []);
      je.get(k).push(g);
    }
    const arten = new Map();
    for (const g of d.geraete) arten.set(g.name, (arten.get(g.name) || 0) + 1);
    this.zeige(
      el('div', { class: 'kopfzeile' }, el('span', { class: 'typ-punkt', style: { '--farbe': KREIS_FARBE } }, 'S'),
        el('div', {}, el('div', { class: 'kennung-gross', text: d.stromkreis }),
          el('div', { class: 'unterzeile', text: `Stromkreis · ${d.geraete.length} Gerät${d.geraete.length === 1 ? '' : 'e'} im Plan` }))),
      el('p', {}, 'Verteiler: ', this.verteilerLink(d)),
      d.bauteil ? el('div', { class: 'knoepfe' },
        el('button', { class: 'knopf', type: 'button', onclick: () => this.app.zeigeVerteilerGeraete(d.bauteil.id) }, 'Alle Stromkreise dieser UV')) : null,
      el('h3', { text: 'Geräte' }),
      el('p', { class: 'hinweistext', text: [...arten].sort((a, b) => b[1] - a[1]).map(([n, c]) => `${c} × ${n}`).join(', ') }),
      d.versorgt?.length ? [el('h3', { text: `Versorgte Bauteile (${d.versorgt.length})` }),
        el('ul', { class: 'liste' }, d.versorgt.map((id) => z.bauteile.get(id)).filter(Boolean).map((b) => this.bauteilZeile(b)))] : null,
      [...je].map(([gid, liste]) => [
        el('h3', { text: `${z.geschossNachId(Number(gid))?.name || '?'} (${liste.length})` }),
        el('ul', { class: 'liste' }, liste.map((g) => el('li', { onclick: () => this.app.zeigeGeraet(g.id) },
          el('span', { class: 'typ-punkt', style: { '--farbe': z.geraeteFarben[g.ebene] || '#5f6368' } }, 'E'),
          el('div', { class: 'haupt' }, el('div', { text: g.name }),
            el('div', { class: 'neben', text: this.app.raumBei(g.geschoss_id, g.x, g.y)?.nummer || '' }))))),
      ]),
      d.bauteile?.length ? [el('h3', { text: `Übernommene Bauteile (${d.bauteile.length})` }),
        el('ul', { class: 'liste' }, d.bauteile.map((id) => z.bauteile.get(id)).filter(Boolean).map((b) => this.bauteilZeile(b)))] : null,
    );
  }

  zeigeVerteilerKreise(d) {
    const b = d.bauteil ? this.z.bauteile.get(d.bauteil.id) : null;
    this.zeige(
      el('div', { class: 'kopfzeile' }, el('span', { class: 'typ-punkt', style: { '--farbe': KREIS_FARBE } }, 'UV'),
        el('div', {}, el('div', { class: 'kennung-gross', text: d.bauteil?.verteiler || d.bauteil?.kennung || 'Verteiler' }),
          el('div', { class: 'unterzeile', text: `${d.stromkreise.length} Stromkreise · ${d.anzahl} Geräte im Plan` }))),
      b ? el('p', {}, el('a', { href: '#', onclick: (ev) => { ev.preventDefault(); this.app.zeigeBauteil(b.id); } }, `${b.kennung} – ${b.name}`)) : null,
      d.abgeschnitten ? el('p', { class: 'hinweistext', text: `Im Plan hervorgehoben sind nur die ersten ${d.geraete.length} Geräte.` }) : null,
      el('p', { class: 'hinweistext', text: 'Stromkreis antippen: nur dessen Geräte hervorheben, mit Linien zur UV.' }),
      el('ul', { class: 'liste' }, d.stromkreise.map((k) => el('li', { onclick: () => this.app.zeigeStromkreis(k.stromkreis) },
        el('span', { class: 'typ-punkt', style: { '--farbe': KREIS_FARBE } }, 'S'),
        el('div', { class: 'haupt' }, el('div', { text: k.stromkreis }),
          el('div', { class: 'neben', text: [k.arten.map(([n, c]) => `${c} × ${n}`).join(', '), k.geschosse.join(', ')].filter(Boolean).join(' · ') })),
        el('span', { class: 'badge', text: String(k.geraete) })))),
    );
  }

  // --- Anlagen (Baum: Anlage → Teilanlage → … → Bauteile) --------------------

  zeigeAnlagen() {
    const baum = this.app.anlagenBaum();
    const je = bauteileJeAnlage(this.z.bauteile);
    const ohne = [...this.z.bauteile.values()].filter((b) => b.anlage_id == null).length;
    this.zeige(
      el('h2', { text: 'Anlagen' }),
      this.darf ? el('div', { class: 'knoepfe' },
        el('button', { class: 'knopf primaer', type: 'button', onclick: () => this.anlageBearbeiten(null) }, '+ Neue Anlage')) : null,
      baum.reihenfolge.length
        ? el('ul', { class: 'anlagen-baum' }, baum.reihenfolge.map((a) => el('li', {},
          this.anlageKopf(baum, a, this.anzahlBauteile(baum, a.id, je), { tiefe: baum.tiefe(a.id) }))))
        : el('p', { class: 'hinweistext', text: this.darf
          ? 'Noch keine Anlagen. Lege z. B. „Heizungsanlage“ an und darunter die Teilanlagen „Heizungsstrang 1“, „Heizungsstrang 2“ …'
          : 'Noch keine Anlagen angelegt.' }),
      ohne ? el('p', { class: 'hinweistext', text: `${ohne} Bauteil${ohne === 1 ? '' : 'e'} ohne Anlage.` }) : null,
    );
  }

  // --- Gebäude -------------------------------------------------------------

  async zeigeGebaeude() {
    let liste;
    try { liste = await api.get('/api/gebaeude'); } catch (e) { fehler(e); return; }
    const aktiv = this.z.gebaeude?.id;
    this.zeige(
      el('h2', { text: 'Gebäude' }),
      el('ul', { class: 'liste' }, liste.map((g) => el('li', {
        class: g.id === aktiv ? 'aktiv' : '', 'aria-current': g.id === aktiv ? 'true' : null,
        onclick: () => { if (g.id === aktiv) this.verstecke(); else this.app.wechsleGebaeude(g.id).catch(fehler); },
      },
      el('span', { class: 'geb-zeichen', text: g.kurz }),
      el('div', { class: 'haupt' },
        el('div', { text: g.name }),
        el('div', { class: 'neben', text: [
          `${g.anzahl_geschosse} Geschoss${g.anzahl_geschosse === 1 ? '' : 'e'}`,
          `${g.anzahl_bauteile} Bauteil${g.anzahl_bauteile === 1 ? '' : 'e'}`,
          g.id === aktiv ? 'geöffnet' : null,
        ].filter(Boolean).join(' · ') }))))),
      this.darf ? el('div', { class: 'knoepfe' },
        el('button', { class: 'knopf', type: 'button', onclick: () => this.app.oeffneVerwaltung('gebaeude') }, 'Gebäude verwalten …')) : null,
    );
  }

  anzahlBauteile(baum, id, je) {
    let n = 0;
    for (const a of baum.nachkommen(id)) n += je.get(a)?.length || 0;
    return n;
  }

  // Kopfzeile einer Anlage im Baum: Farbe, Nummer, Name, Anzahl Bauteile
  anlageKopf(baum, a, anzahl, { tiefe = 0 } = {}) {
    return el('button', { type: 'button', class: 'anlage-kopf', style: { '--tiefe': tiefe },
      onclick: () => this.app.zeigeAnlage(a.id), title: a.beschreibung || a.name },
    el('span', { class: 'anlage-farbe', style: { '--farbe': a.farbe } }),
    el('span', { class: 'anlage-nr', text: baum.nummer(a.id) }),
    el('span', { class: 'anlage-name', text: a.name }),
    el('span', { class: 'anlage-zahl', text: anzahl ? String(anzahl) : '', title: 'Bauteile inkl. Teilanlagen' }));
  }

  zeigeAnlage(id) {
    const baum = this.app.anlagenBaum();
    const a = baum.nachId.get(id);
    if (!a) { this.zeigeAnlagen(); return; }
    this.b = null;
    const je = bauteileJeAnlage(this.z.bauteile);
    const gesamt = this.anzahlBauteile(baum, id, je);
    const pfad = baum.pfad(id);
    const link = (x) => el('a', { href: '#', onclick: (ev) => { ev.preventDefault(); this.app.zeigeAnlage(x.id); } }, baum.titel(x.id));
    this.zeige(
      el('div', { class: 'kopfzeile' }, el('span', { class: 'typ-punkt', style: { '--farbe': a.farbe } }, 'A'),
        el('div', {}, el('div', { class: 'kennung-gross', text: baum.nummer(id) }),
          el('div', { class: 'unterzeile', text: [pfad.length > 1 ? 'Teilanlage' : 'Anlage', gewerkName(this.z.gewerke, a.gewerk)].filter(Boolean).join(' · ') }))),
      el('h2', { text: a.name }),
      el('nav', { class: 'pfad', 'aria-label': 'Anlagenpfad' },
        el('a', { href: '#', onclick: (ev) => { ev.preventDefault(); this.zeigeAnlagen(); } }, 'Alle Anlagen'),
        pfad.slice(0, -1).map((x) => [' › ', link(x)])),
      a.beschreibung ? el('p', { class: 'beschreibung', text: a.beschreibung }) : null,
      el('div', { class: 'knoepfe' },
        el('button', {
          class: 'knopf primaer', type: 'button', disabled: !gesamt && !this.z.geschosse.some((g) => g.tga?.length),
          title: 'Bauteile und Leitungen der Anlage im Plan', onclick: () => this.app.zeigeAnlageImPlan(id),
        }, 'Im Plan zeigen'),
        el('button', { class: 'knopf', type: 'button', disabled: !gesamt, onclick: () => this.app.oeffneSchema(id) }, 'Schema'),
        this.darf && gesamt ? el('button', { class: 'knopf', type: 'button', onclick: () => this.app.starteStrang(id),
          title: 'Bauteile im Plan in Fließrichtung nacheinander antippen' }, 'Strang verbinden') : null,
        this.darf ? el('button', { class: 'knopf', type: 'button', onclick: () => this.app.starteSetzen({ anlage_id: id }) }, '+ Bauteil') : null,
        this.darf && baum.tiefe(id) < 7
          ? el('button', { class: 'knopf', type: 'button', onclick: () => this.anlageBearbeiten(null, id) }, '+ Teilanlage') : null,
        this.darf ? el('button', { class: 'knopf', type: 'button', onclick: () => this.anlageBearbeiten(a) }, 'Bearbeiten') : null),
      el('h3', { text: `Aufbau (${gesamt} Bauteil${gesamt === 1 ? '' : 'e'})` }),
      this.anlageAufbau(baum, id, je, true),
    );
  }

  // direkte Bauteile, darunter die Teilanlagen mit ihren Bauteilen (rekursiv)
  anlageAufbau(baum, id, je, oben = false) {
    const direkt = je.get(id) || [];
    const kinder = baum.kinder(id);
    if (!direkt.length && !kinder.length) {
      return el('p', { class: 'hinweistext', text: oben ? 'Noch keine Bauteile oder Teilanlagen.' : 'keine Bauteile' });
    }
    return el('div', { class: 'aufbau' },
      direkt.length ? el('ul', { class: 'liste' }, direkt.map((b) => this.bauteilZeile(b))) : null,
      kinder.map((k) => el('section', { class: 'teilanlage', style: { '--farbe': k.farbe } },
        this.anlageKopf(baum, k, this.anzahlBauteile(baum, k.id, je)),
        this.anlageAufbau(baum, k.id, je))));
  }

  anlageBearbeiten(anlage, elternId = null) {
    const baum = this.app.anlagenBaum();
    const zurueck = () => {
      if (anlage) this.zeigeAnlage(anlage.id);
      else if (elternId) this.zeigeAnlage(elternId);
      else this.zeigeAnlagen();
    };
    this.zeige(
      el('h2', { text: anlage ? `${baum.titel(anlage.id)} bearbeiten`
        : elternId ? `Neue Teilanlage in ${baum.titel(elternId)}` : 'Neue Anlage' }),
      anlageFormular({
        anlage, elternId, baum, gebaeudeId: this.z.gebaeude.id, gewerke: this.z.gewerke, beiAbbruch: zurueck,
        beiFertig: async (erg) => {
          // Szene neu: gelöscht = Bauteile umgehängt, geändert = Gewerk der Bauteile kann sich ändern
          try { await this.app.ladeSzene(); } catch (e) { fehler(e); }
          if (erg) this.zeigeAnlage(erg.id);
          else if (anlage?.eltern_id && this.z.anlagen.has(anlage.eltern_id)) this.zeigeAnlage(anlage.eltern_id);
          else this.zeigeAnlagen();
        },
      }),
    );
  }

  bauteilLink(x) {
    return el('a', { href: '#', onclick: (ev) => { ev.preventDefault(); this.app.zeigeBauteil(x.id ?? x.bauteil_id); } }, x.kennung);
  }

  // --- Formular -------------------------------------------------------------

  formular(b, vorgabe = {}) {
    const neu = !b;
    const z = this.z;
    const w = neu ? { z: 1.0, status: 'in_betrieb', felder: {}, ...vorgabe } : { ...b };
    const typen = [...z.typen.values()];
    const typWahl = auswahl(typen.map((t) => [t.id, `${t.name}${t.gewerk ? ` (${gewerkName(z.gewerke, t.gewerk)})` : ''}`]), w.typ_id ?? typen[0]?.id, { required: true });
    // Gewerk: automatisch (Anlage > Netz > Typ) oder von Hand
    const auto = !neu && b.gewerk_quelle !== 'hand' && b.gewerk_wirksam ? ` (jetzt ${gewerkName(z.gewerke, b.gewerk_wirksam)})` : '';
    const gewerkSel = gewerkWahl(z.gewerke, neu ? '' : b.gewerk, `automatisch${auto}`);
    const anlageWahl = auswahl([['', '– keine –'], ...anlagenOptionen(this.app.anlagenBaum())], w.anlage_id ?? '');
    const geschossWahl = auswahl(z.geschosse.map((g) => [g.id, g.name]), w.geschoss_id);
    const raumListe = el('datalist', { id: 'raum-liste' });
    const fuelleRaeume = () => setze(raumListe, z.raeume.filter((r) => r.geschoss_id === Number(geschossWahl.value))
      .map((r) => el('option', { value: r.nummer }, r.name)));
    fuelleRaeume();
    geschossWahl.addEventListener('change', fuelleRaeume);

    const f = {
      kennung: el('input', { type: 'text', value: w.kennung || '', maxlength: 40, placeholder: 'automatisch (z. B. LH-0042)', autocapitalize: 'characters' }),
      name: el('input', { type: 'text', value: w.name || '', maxlength: 120, required: true, placeholder: 'z. B. Schieber Trinkwasser kalt Strang 3' }),
      raum: el('input', { type: 'text', value: w.raum || '', maxlength: 80, list: 'raum-liste', placeholder: 'z. B. EG-312' }),
      z: el('input', { type: 'number', value: w.z ?? 1, step: '0.1', min: -10, max: 100 }),
      zugang: el('textarea', { maxlength: 1000, required: true, placeholder: 'Wie kommt man ran? z. B. „Deckenrevision über Tür, Leiter nötig, Schlüssel T12“' }, w.zugang || ''),
      beschreibung: el('textarea', { maxlength: 5000, placeholder: 'Weitere Hinweise' }, w.beschreibung || ''),
      status: auswahl([['in_betrieb', 'in Betrieb'], ['ausser_betrieb', 'außer Betrieb']], w.status),
    };
    const felderBox = el('div', { class: 'formular' });
    const felderWerte = { ...(w.felder || {}) };
    const zeigeFelder = () => {
      for (const inp of felderBox.querySelectorAll('input')) felderWerte[inp.dataset.feld] = inp.value;
      const typ = z.typen.get(Number(typWahl.value));
      setze(felderBox, (typ?.felder || []).map((name) => el('label', {}, name,
        el('input', { type: 'text', maxlength: 200, value: felderWerte[name] || '', dataset: { feld: name },
          list: name === EM_FELD && z.info?.em_konfiguriert ? 'em-liste' : null,
          placeholder: name === EM_FELD && z.info?.em_konfiguriert ? 'Zählername im Energiemanager (Auswahl)' : null }),
        name === EM_FELD ? emListe : null)));
    };
    const emListe = el('datalist', { id: 'em-liste' });
    if (z.info?.em_konfiguriert) {
      this.app.emListe().then((liste) => setze(emListe, liste.map((m) => el('option', { value: m.name },
        [m.nummer, m.einheit].filter(Boolean).join(' · ')))));
    }
    zeigeFelder();
    typWahl.addEventListener('change', zeigeFelder);

    const speichern = el('button', { class: 'knopf primaer', type: 'submit' }, neu ? 'Anlegen' : 'Speichern');
    const form = el('form', { class: 'formular', novalidate: true },
      neu ? el('p', { class: 'hinweistext', text: `Position: ${z.geschossNachId(w.geschoss_id)?.name || ''}, x ${zahl(w.x, 1)} m / y ${zahl(w.y, 1)} m` }) : null,
      // vorgegebene Felder, die kein Typ-Feld sind (z. B. Stromkreis aus dem Plan), bleiben beim Speichern erhalten
      neu && Object.keys(w.felder || {}).length ? el('p', { class: 'hinweistext',
        text: `Aus dem Plan übernommen: ${Object.entries(w.felder).map(([k, v]) => `${k} ${v}`).join(' · ')}` }) : null,
      el('label', {}, el('span', { class: 'pflicht', text: 'Name' }), f.name),
      el('label', {}, el('span', { class: 'pflicht', text: 'Typ' }), typWahl),
      el('label', {}, el('span', { class: 'pflicht', text: 'Zugang' }), f.zugang),
      el('div', { class: 'zwei' },
        el('label', {}, 'Raum', f.raum, raumListe),
        el('label', {}, 'Höhe über Boden (m)', f.z)),
      neu ? null : el('label', {}, 'Geschoss', geschossWahl),
      el('label', {}, 'Anlage', anlageWahl),
      el('label', { title: 'Automatisch: Medium des Leitungsnetzes, sonst Anlage, sonst Bauteiltyp' }, 'Gewerk', gewerkSel),
      felderBox,
      el('label', {}, 'Beschreibung', f.beschreibung),
      el('div', { class: 'zwei' },
        el('label', {}, 'Status', f.status),
        neu ? el('label', {}, 'Kennung', f.kennung) : null),
      el('div', { class: 'knoepfe' }, speichern,
        el('button', { class: 'knopf', type: 'button', onclick: () => (neu ? this.schliesse() : this.render(b)) }, 'Abbrechen')),
    );
    form.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      if (!f.name.value.trim()) { toast('Bitte einen Namen angeben.', 'fehler'); f.name.focus(); return; }
      if (!f.zugang.value.trim()) { toast('Bitte beschreiben, wie man an das Bauteil herankommt.', 'fehler'); f.zugang.focus(); return; }
      for (const inp of felderBox.querySelectorAll('input')) felderWerte[inp.dataset.feld] = inp.value;
      const typ = z.typen.get(Number(typWahl.value));
      const typFelder = new Set([...(typ?.felder || []), ...(z.typen.get(w.typ_id)?.felder || [])]);
      const felder = {};
      // Angaben, die kein Typ-Feld sind (z. B. „Ort (AKS)“ aus dem AKS-Import), bleiben erhalten
      for (const [name, wert] of Object.entries(w.felder || {})) if (!typFelder.has(name) && wert) felder[name] = wert;
      for (const name of typ?.felder || []) if ((felderWerte[name] || '').trim()) felder[name] = felderWerte[name].trim();
      const daten = {
        name: f.name.value.trim(), typ_id: Number(typWahl.value), raum: f.raum.value.trim(),
        z: Number(f.z.value || 0), zugang: f.zugang.value.trim(), beschreibung: f.beschreibung.value.trim(),
        status: f.status.value, felder, gewerk: gewerkSel.value,
      };
      speichern.disabled = true;
      try {
        let erg;
        if (neu) {
          Object.assign(daten, { geschoss_id: w.geschoss_id, x: w.x, y: w.y });
          if (f.kennung.value.trim()) daten.kennung = f.kennung.value.trim();
          if (anlageWahl.value) daten.anlage_id = Number(anlageWahl.value);
          erg = await api.post('/api/bauteile', daten);
          toast(`${erg.kennung} angelegt.`);
        } else {
          Object.assign(daten, { version: b.version, geschoss_id: Number(geschossWahl.value) });
          if (anlageWahl.value) daten.anlage_id = Number(anlageWahl.value); else daten.anlage_entfernen = true;
          erg = await api.patch(`/api/bauteile/${b.id}`, daten);
          toast('Gespeichert.');
        }
        this.app.bauteilAktualisiert(erg);
        this.b = erg;
        this.render(erg);
      } catch (e) {
        if (e.status === 409 && e.daten?.aktuell) {
          toast('Jemand anderes hat das Bauteil inzwischen geändert – bitte erneut bearbeiten.', 'fehler', 6000);
          this.b = e.daten.aktuell;
          this.render(e.daten.aktuell);
        } else fehler(e);
      } finally { speichern.disabled = false; }
    });
    this.zeige(el('h2', { text: neu ? 'Neues Bauteil' : `${b.kennung} bearbeiten` }), form);
    if (neu) f.name.focus();
  }
}

function beschreibeDetails(d) {
  return Object.entries(d).map(([k, v]) => {
    if (Array.isArray(v) && v.length === 2 && typeof v[0] !== 'object') return `${k}: ${v[0] ?? '–'} → ${v[1] ?? '–'}`;
    if (Array.isArray(v)) return `${k} geändert`;
    if (v && typeof v === 'object') return `${k}: ${beschreibeDetails(v)}`;
    return `${k}: ${v}`;
  }).join('; ');
}

// Text in die Zwischenablage (im HA-Panel ist die Clipboard-API manchmal gesperrt → Rückfall über ein Textfeld)
async function kopiere(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast('Link kopiert.');
    return;
  } catch (_) { /* Rückfall */ }
  const feld = el('textarea', { readonly: true, style: { position: 'fixed', left: '-9999px' } });
  feld.value = text;
  document.body.append(feld);
  feld.select();
  let ok = false;
  try { ok = document.execCommand('copy'); } catch (_) { ok = false; }
  feld.remove();
  if (ok) toast('Link kopiert.');
  else window.prompt('Link zum Kopieren:', text);
}
