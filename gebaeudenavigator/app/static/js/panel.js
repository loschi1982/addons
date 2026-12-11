// panel.js – Seitenpanel (PC) bzw. Bottom-Sheet (Handy):
// Suchtreffer, Bauteil-Karte, Formular, Ketten, Verknüpfen, Räume, Türen, Anlagen.

import * as api from './api.js';
import { el, setze, $, toast, fehler, zahl, datum, auswahl } from './dom.js';
import { verkleinereBild } from './foto.js';
import { anlagenOptionen, bauteileJeAnlage, anlageFormular } from './anlagen.js';
import { emAbschnitt, kurzZeile, hinweise, kurzEm } from './em.js';

const ART_TEXT = {
  versorgt: { aus: 'versorgt →', ein: '← versorgt von' },
  gehoert_zu: { aus: 'gehört zu →', ein: '← umfasst' },
  siehe_auch: { aus: 'siehe auch', ein: 'siehe auch' },
};
const ABSPERR_TYPEN = new Set(['schieber', 'sicherung', 'uv', 'hv']);
const STATUS_TEXT = { in_betrieb: 'in Betrieb', ausser_betrieb: 'außer Betrieb', entfernt: 'entfernt' };
const QUELLE_TEXT = { netz: 'aus dem Leitungsnetz', em: 'aus dem Zählerbaum im Energiemanager' };
const EM_FELD = 'EM-Zähler';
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
    this.el.hidden = false;
    this.inhalt.scrollTop = 0;
    $('#fab-neu').classList.add('panel-offen');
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
    if (!erg.bauteile.length && !erg.raeume.length && !erg.tueren?.length && !erg.anlagen?.length) {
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
    const anlageLink = anlage ? el('a', { href: '#', onclick: (ev) => { ev.preventDefault(); this.app.zeigeAnlage(anlage.id); } },
      `${baum.nummer(anlage.id)} ${baum.pfad(anlage.id).map((x) => x.name).join(' › ')}`) : '–';
    const g = this.z.geschossNachId(b.geschoss_id);
    const raum = this.z.raeume.find((r) => r.nummer === b.raum && r.geschoss_id === b.geschoss_id);
    const eig = [
      ['Geschoss', g ? `${g.name}` : '–'],
      ['Raum', b.raum ? (raum?.name ? `${b.raum} (${raum.name})` : b.raum) : '–'],
      ['Höhe über Boden', `${zahl(b.z)} m`],
      ['Anlage', anlageLink],
      ...Object.entries(b.felder || {}).filter(([, w]) => w).map(([k, w]) => [k, w]),
    ];
    if (b.beschreibung) eig.push(['Beschreibung', b.beschreibung]);

    const knoepfe = [
      el('button', { class: 'knopf', type: 'button', onclick: () => this.app.zeigeBauteil(b.id, { fliegen: true }) }, 'Im Plan zeigen'),
      el('button', { class: 'knopf kette', type: 'button', onclick: () => this.zeigeKette('auf') }, 'Was sperrt das ab?'),
      el('button', { class: 'knopf kette', type: 'button', onclick: () => this.zeigeKette('ab') }, 'Was hängt dran?'),
      this.z.geschosse.some((g) => g.tga?.length) ? el('button', {
        class: 'knopf netz', type: 'button', title: 'Leitungsnetz hinter diesem Bauteil aus den TGA-Plänen, über alle Geschosse',
        onclick: () => this.zeigeNetzBereich(b),
      }, 'Bereich dahinter') : null,
      istZaehler(typ) && this.z.geschosse.some((g) => g.tga?.length) ? el('button', {
        class: 'knopf netz', type: 'button', title: 'Alle Zählerbereiche dieses Netzes, dieser Zähler hervorgehoben',
        onclick: () => this.app.zeigeZaehlerVon(b.id),
      }, 'Zählerbereiche') : null,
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
      this.verknuepfungen(b),
      this.historie(b),
    );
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

  verknuepfungen(b) {
    const liste = b.verknuepfungen;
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
        teile.push(el('p', { class: 'hinweistext', text: richtung === 'auf'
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
      this.darf ? el('div', { class: 'knoepfe' }, el('button', {
        class: 'knopf primaer', type: 'button', onclick: () => this.app.starteSetzen({ raum: raum.nummer }),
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
          el('div', { class: 'unterzeile', text: [pfad.length > 1 ? 'Teilanlage' : 'Anlage', a.gewerk].filter(Boolean).join(' · ') }))),
      el('h2', { text: a.name }),
      el('nav', { class: 'pfad', 'aria-label': 'Anlagenpfad' },
        el('a', { href: '#', onclick: (ev) => { ev.preventDefault(); this.zeigeAnlagen(); } }, 'Alle Anlagen'),
        pfad.slice(0, -1).map((x) => [' › ', link(x)])),
      a.beschreibung ? el('p', { class: 'beschreibung', text: a.beschreibung }) : null,
      el('div', { class: 'knoepfe' },
        el('button', { class: 'knopf primaer', type: 'button', disabled: !gesamt, onclick: () => this.app.zeigeAnlageImPlan(id) },
          'Im Plan zeigen'),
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
        anlage, elternId, baum, gebaeudeId: this.z.gebaeude.id, beiAbbruch: zurueck,
        beiFertig: async (erg) => {
          // gelöscht: Bauteile sind umgehängt -> ganze Szene neu, sonst nur die Anlagen
          try { if (erg) await this.app.ladeAnlagen(); else await this.app.ladeSzene(); } catch (e) { fehler(e); }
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

  // --- Zählerübersicht (Zählerbereiche aus dem Leitungsnetz + Werte aus dem EM) -----

  zeigeZaehler(d, hervor = null) {
    const z = this.z;
    const nachId = new Map(d.zaehler.map((x) => [x.bauteil_id, x]));
    const kinder = new Map();
    for (const x of d.zaehler) {
      const el_ = x.eltern !== null && nachId.has(x.eltern) ? x.eltern : null;
      if (!kinder.has(el_)) kinder.set(el_, []);
      kinder.get(el_).push(x);
    }
    const reihe = (a, b) => (b.teile - a.teile) || a.kennung.localeCompare(b.kennung, 'de', { numeric: true });
    const emFelder = new Map();     // bauteil_id -> Element für die EM-Zeile
    let gewaehlt = hervor;
    const zeile = (x, tiefe) => {
      const emEl = x.em_feld && z.info?.em_konfiguriert ? el('div', { class: 'neben em-zeile', text: 'Energiemanager …' }) : null;
      if (emEl) emFelder.set(x.bauteil_id, emEl);
      const li = el('li', { class: `zaehler-zeile${x.teile <= 1 ? ' still' : ''}${x.index === hervor ? ' aktiv' : ''}`, style: { '--tiefe': String(tiefe) } },
        el('i', { class: 'farbe', style: { '--farbe': x.farbe }, 'aria-hidden': 'true' }),
        el('div', { class: 'haupt' },
          el('div', {}, el('strong', { text: x.kennung }), x.em_feld ? ` (${kurzEm(x.em_feld)})` : '', ` – ${x.name}`),
          el('div', { class: 'neben', text: x.teile <= 1 ? 'kein eigener Bereich im Plan (Zähler am Leitungsende oder neben dem Strang)'
            : `${x.geschosse.length > 1 ? `${x.geschosse[0]} … ${x.geschosse.at(-1)}` : x.geschosse[0]} · ca. ${zahl(x.laenge_m, 0)} m Rohr`
              + ` · ${x.bauteile} Bauteile${x.unsicher ? ` · ${x.unsicher} Teile unsicher` : ''}` }),
          emEl),
        el('button', { class: 'knopf klein', type: 'button', title: 'Karte des Zählers', onclick: (ev) => { ev.stopPropagation(); this.app.zeigeBauteil(x.bauteil_id); } }, 'Karte'));
      li.addEventListener('click', () => {
        gewaehlt = gewaehlt === x.index ? null : x.index;
        this.app.hebeZaehlerHervor(gewaehlt);
        for (const l of liste.querySelectorAll('.zaehler-zeile')) l.classList.remove('aktiv');
        if (gewaehlt !== null) li.classList.add('aktiv');
      });
      return [li, ...(kinder.get(x.bauteil_id) || []).sort(reihe).map((k) => zeile(k, tiefe + 1))];
    };
    const liste = el('ul', { class: 'liste zaehler-baum' }, (kinder.get(null) || []).sort(reihe).map((x) => zeile(x, 0)));
    const medien = d.medien.filter((m) => m.zaehler).length > 1 ? el('div', { class: 'chips' }, d.medien.filter((m) => m.zaehler).map((m) => el('button', {
      class: `chip${m.medium === d.medium ? ' aktiv' : ''}`, type: 'button', 'aria-pressed': String(m.medium === d.medium),
      onclick: async () => {
        if (m.medium === d.medium) return;
        try { const n = await this.app.ladeZaehler(m.medium); this.app.zeigeZaehlerBereiche(n); this.zeigeZaehler(n); } catch (e) { fehler(e); }
      },
    }, `${m.name} (${m.zaehler})`))) : null;
    const emHinweis = z.info?.em_konfiguriert ? null : el('p', { class: 'hinweistext',
      text: 'Verbräuche aus dem Energiemanager erscheinen hier, sobald in den Add-on-Optionen em_url, em_benutzer und em_passwort gesetzt sind.' });
    this.zeige(
      el('h2', { text: 'Zählerbereiche' }),
      medien,
      el('p', { class: 'hinweistext', text: 'Je Zähler die Leitungen stromab bis zum nächsten Zähler – Farben wie im Plan. '
        + 'Eingerückt = hängt im Netz hinter dem Zähler darüber. Zeile antippen hebt den Bereich hervor.' }),
      emHinweis,
      liste,
      el('div', { class: 'knoepfe' },
        el('button', { class: 'knopf', type: 'button', onclick: () => { gewaehlt = null; this.app.hebeZaehlerHervor(null); for (const l of liste.querySelectorAll('.aktiv')) l.classList.remove('aktiv'); } }, 'Alle farbig'),
        el('button', { class: 'knopf', type: 'button', onclick: () => { this.app.netzAus(); this.schliesse(); } }, 'Ausblenden')),
      el('p', { class: 'hinweistext', text: `${d.ungezaehlt} Netzteile liegen vor dem ersten Zähler bzw. in Netzen ohne Zähler. `
        + 'Grundlage: Leitungsnetz der TGA-Pläne und die Zähler-Bauteile darin' + (d.netz_erstellt ? ` (Netzstand ${datum(d.netz_erstellt)}).` : '.') }),
    );
    liste.querySelector('.aktiv')?.scrollIntoView({ block: 'center' });
    if (emFelder.size) {
      const lauf = (s) => { for (const ziel of emFelder.values()) setze(ziel, `Energiemanager: Werte werden geholt (${s.fertig} von ${s.gesamt}) …`); };
      this.app.ladeEmWerte({ fortschritt: lauf }).then((w) => {
        for (const [bid, ziel] of emFelder) {
          const x = w?.zaehler?.[String(bid)];
          if (x) setze(ziel, kurzZeile(x), ' ', hinweise(x));
          else setze(ziel, w?.ohne_treffer?.[String(bid)] ? `EM-Zähler „${w.ohne_treffer[String(bid)]}“ im Energiemanager nicht gefunden` : '');
        }
      }).catch((e) => { for (const ziel of emFelder.values()) setze(ziel, `Energiemanager: ${e.message}`); });
    }
  }

  // --- Formular -------------------------------------------------------------

  formular(b, vorgabe = {}) {
    const neu = !b;
    const z = this.z;
    const w = neu ? { z: 1.0, status: 'in_betrieb', felder: {}, ...vorgabe } : { ...b };
    const typen = [...z.typen.values()];
    const typWahl = auswahl(typen.map((t) => [t.id, `${t.name}${t.gewerk ? ` (${t.gewerk})` : ''}`]), w.typ_id ?? typen[0]?.id, { required: true });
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
      el('label', {}, el('span', { class: 'pflicht', text: 'Name' }), f.name),
      el('label', {}, el('span', { class: 'pflicht', text: 'Typ' }), typWahl),
      el('label', {}, el('span', { class: 'pflicht', text: 'Zugang' }), f.zugang),
      el('div', { class: 'zwei' },
        el('label', {}, 'Raum', f.raum, raumListe),
        el('label', {}, 'Höhe über Boden (m)', f.z)),
      neu ? null : el('label', {}, 'Geschoss', geschossWahl),
      el('label', {}, 'Anlage', anlageWahl),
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
        status: f.status.value, felder,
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
