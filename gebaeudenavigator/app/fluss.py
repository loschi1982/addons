"""Fließrichtung im Leitungsnetz, Bauteile am Netz, abgeleitete Verknüpfungen, Zählerbereiche.

Je Medium wird jedes zusammenhängende Netz von einer **Wurzel** aus als Baum durchlaufen
(Breitensuche, erst über sichere Kanten, versetzte Schachtübergänge nur, wenn nichts
anderes mehr geht). Wurzel, in dieser Reihenfolge:

1. eine von Hand festgelegte **Einspeisung** (Bauteil am Netz),
2. ein **Verteiler** (unterstes Geschoss, die meisten Anschlüsse),
3. ein **Erzeuger** (z. B. Durchlauferhitzer – Quelle eines Warmwassernetzes),
4. sonst das tiefste offene Rohrende im untersten Geschoss.

Richtung je Medium: **Versorgung** (Trinkwasser, Heizung-Vorlauf, Gas …) fließt von der
Wurzel weg, **Rücklauf** (Zirkulation, Heizung-Rücklauf) und **Ablauf** (Schmutz-,
Regenwasser, Kondensat, Entlüftung) zu ihr hin; bei Ablauf ist die Wurzel immer der
tiefste Punkt.

**Andocken**: Armaturen und Zähler stehen in den TGA-Plänen auf Geräte-Layern und sind
darum Knoten in *jedem* Medium ihrer Kostengruppe. Ein Bauteil gehört zu dem Medium, in
dem an seinem nächsten Netzteil auch Rohre hängen (über höchstens ``TIEFE_GERAET``
Geräte); bei gleichem Abstand gewinnt das mit mehr Anschlüssen. Nur Erzeuger docken in
mehrere Medien an (Durchlauferhitzer: kalt hinein, warm hinaus). Luft-Bauteile (Klappen,
Ventilatoren, Volumenstromregler, Filter) docken nur an Luftnetze, alle anderen nie
(``gewerke.luft_vorgabe``); nennt der Anlagenname eine Luftart, geht sie vor. Elektro- und
MSR-Bauteile (Fühler, Wächter, Schalter, Schränke, Stromzähler …) docken nirgends an
(``gewerke.ohne_rohr``) – was sie regeln oder überwachen, steht in ``zusammenhaenge``.

**Verknüpfung** „versorgt“ = nächstes angedocktes Bauteil stromauf → Bauteil (bei Rücklauf
und Ablauf umgekehrt, also immer in Fließrichtung). **Zählerbereich** eines Zählers = die
Netzteile stromab bis zum nächsten Zähler.
"""

from __future__ import annotations

import base64
import heapq
import json
import logging
import re
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np

from . import db, gewerke, stromanschluss
from .cad.rohrnetz import ART_UNSICHER, GERAET, punkt_strecke
from .gewerke import ist_zaehler

log = logging.getLogger("gebaeudenavigator.fluss")

VERSORGUNG, RUECKLAUF, ABLAUF = "versorgung", "ruecklauf", "ablauf"
_RICHTUNG = {"twz": RUECKLAUF, "hzg_rl": RUECKLAUF, "kaelte_rl": RUECKLAUF,
             "sw": ABLAUF, "rw": ABLAUF, "kondensat": ABLAUF, "entlueftung": ABLAUF,
             # Lüftung: Wurzel = Ventilator/Gerät; Zu- und Fortluft strömen von ihm weg, Ab-, Außen-,
             # Umluft und Entrauchung zu ihm hin
             "abluft": RUECKLAUF, "aussenluft": RUECKLAUF, "umluft": RUECKLAUF, "entrauchung": RUECKLAUF}
#: Rücklauf -> Vorlauf desselben Kreises: Wärme-/Kältezähler sitzen an beiden (EPH etwa
#: je zur Hälfte), im Zählerschema sind beide ein Medium unter dem Schlüssel des Vorlaufs
PAAR = {"hzg_rl": "hzg_vl", "kaelte_rl": "kaelte_vl"}
PAAR_NAME = {"hzg_vl": "Heizung", "kaelte_vl": "Kälte"}
NAH = 0.5               # m: Netzteil so nah (Draufsicht) am Bauteil
GEWICHT_Z = 0.3         # Höhe zählt gedämpft (Bauteile ohne Plan-Höhe stehen auf 1,0 m)
FAST_GLEICH = 0.05      # m: Kandidaten so nah am besten Teil zählen beim Anschluss-Vergleich mit
ERZEUGER_ZUGABE = 0.05  # m: weitere Medien eines Erzeugers höchstens so viel weiter weg
TIEFE_GERAET = 3        # Rohre hinter höchstens so vielen Geräten zählen als Anschluss
KOSTEN_GERAET = 4.0     # Weg durch ein Gerät „kostet“ so viele Rohrstücke mehr (Baum)
KOSTEN_UNSICHER = 1000.0  # unsichere Schachtübergänge nur, wenn es nicht anders geht
ERZEUGER = re.compile(r"durchlauferhitzer|w(?:ä|ae)rmetauscher|trinkwassererw|warmwasserbereit|"
                      r"speicher|boiler|kessel|w(?:ä|ae)rmeerzeuger|ventilator", re.I)


def richtung(medium: str) -> str:
    return _RICHTUNG.get(medium, VERSORGUNG)


def _mit_zaehlern(medium: str) -> bool:
    """Zählerbereiche gibt es in Versorgungsnetzen und im Rücklauf eines Heiz-/Kältekreises."""
    return richtung(medium) == VERSORGUNG or medium in PAAR


def schema_medium(medium: str | None) -> str | None:
    """Schlüssel, unter dem das Zählerschema ein Medium führt (Rücklauf → Vorlauf)."""
    return PAAR.get(medium, medium) if medium else medium


def ist_erzeuger(typ: dict | None) -> bool:
    return bool(typ) and bool(ERZEUGER.search(typ.get("name") or ""))


# ---------------------------------------------------------------------------
# Hilfsdaten je Netz (einmal je geladenem Netz)
# ---------------------------------------------------------------------------

def _hilfen(n) -> dict:
    h = getattr(n, "_fluss", None)
    if h is None:
        layer = n.namen["layer"]
        geraet_layer = np.array([bool(GERAET.search(l)) for l in layer], dtype=bool)
        h = {"geraet": geraet_layer[n.layer_idx] if len(layer) else np.zeros(n.n, dtype=bool),
             "geschoss": {}, "baeume": {}}
        n._fluss = h
    return h


def _je_geschoss(n, geschoss_id: int):
    """(Strecken flach, Strecken mit gedämpfter Höhe, lokaler Knotenindex, Knoten) eines Geschosses."""
    h = _hilfen(n)
    g = h["geschoss"].get(geschoss_id)
    if g is None:
        knoten = np.flatnonzero(n.geschoss_id == geschoss_id)
        maske = np.isin(n.seg_knoten, knoten)
        s = n.seg[maske].astype(np.float64)
        flach = s.copy()
        flach[:, 4:6] = 0.0
        gedaempft = s.copy()
        gedaempft[:, 4:6] *= GEWICHT_Z
        lokal = np.searchsorted(knoten, n.seg_knoten[maske])
        g = (flach, gedaempft, lokal, knoten)
        h["geschoss"][geschoss_id] = g
    return g


def anschluesse(n, k: int, tiefe: int = TIEFE_GERAET) -> int:
    """Leitungsteile (keine Geräte), die über höchstens ``tiefe`` Geräte an ``k`` hängen."""
    geraet = _hilfen(n)["geraet"]
    if not geraet[k]:
        return 1 + int(n.grad[k])
    gesehen, rand, rohre = {k}, [k], set()
    for _ in range(tiefe):
        neu = []
        for x in rand:
            for y in n.nachbarn(x).tolist():
                if y in gesehen:
                    continue
                gesehen.add(y)
                if geraet[y]:
                    neu.append(y)
                else:
                    rohre.add(y)
        rand = neu
    return len(rohre)


# ---------------------------------------------------------------------------
# Andocken
# ---------------------------------------------------------------------------

@dataclass
class Andock:
    medium: str
    knoten: int
    abstand: float          # gedämpfter 3D-Abstand (m)
    anschluesse: int


def dock_medium(n, medium: str, b: dict) -> Andock | None:
    """Bestes Netzteil des Mediums am Bauteil (oder None)."""
    flach, gedaempft, lokal, knoten = _je_geschoss(n, b["geschoss_id"])
    if not len(knoten) or not len(flach):
        return None
    z = float(b.get("z") or 0.0)
    d_plan = punkt_strecke(np.array([b["x"], b["y"], 0.0]), flach)
    d_gew = punkt_strecke(np.array([b["x"], b["y"], z * GEWICHT_Z]), gedaempft)
    plan = np.full(len(knoten), np.inf)
    gew = np.full(len(knoten), np.inf)
    np.minimum.at(plan, lokal, d_plan)
    np.minimum.at(gew, lokal, d_gew)
    gew = np.where(plan <= NAH, gew, np.inf)
    folge = np.argsort(gew)
    if not len(folge) or not np.isfinite(gew[folge[0]]):
        return None
    beste = gew[folge[0]]
    for j in folge:
        if gew[j] > beste + FAST_GLEICH:
            break
        a = anschluesse(n, int(knoten[j]))
        if a > 0:
            return Andock(medium, int(knoten[j]), float(gew[j]), a)
    return None


def andocken(netze: dict, bauteile: list[dict], typen: dict[int, dict],
             vorgaben: dict[int, gewerke.Vorgabe | None] | None = None) -> dict[int, list[Andock]]:
    """Je Bauteil die Medien/Netzteile, an denen es hängt (meist genau eins).
    ``vorgaben`` (``gewerke.andock_vorgaben``): Luft-Bauteile nur an Luftnetze, andere nie; Zähler nur an
    Leitungen mit dem Medium, das sie messen; bevorzugte Luftart bzw. passenderes Medium vor dem Abstand;
    None = Elektro-/MSR-Bauteil, hängt an keiner Leitung."""
    out: dict[int, list[Andock]] = {}
    for b in bauteile:
        vorgabe = (vorgaben or {}).get(b["id"], gewerke.Vorgabe())
        if vorgabe is None:
            continue
        rang = {m: r for m in netze if (r := gewerke.andock_rang(vorgabe, m)) is not None}
        kand = [a for m in rang if (a := dock_medium(netze[m], m, b)) is not None]
        if not kand:
            continue
        kand.sort(key=lambda a: (rang[a.medium], round(a.abstand, 2), -a.anschluesse, a.medium))
        beste = kand[0]
        dabei = [beste]
        if ist_erzeuger(typen.get(b["typ_id"])):
            dabei += [a for a in kand[1:] if a.abstand <= beste.abstand + ERZEUGER_ZUGABE]
        out[b["id"]] = dabei
    return out


# ---------------------------------------------------------------------------
# Baum je Medium
# ---------------------------------------------------------------------------

@dataclass
class Baum:
    eltern: np.ndarray                  # Knoten -> Elternknoten (stromauf bei Versorgung), -1 = Wurzel
    unsicher: np.ndarray                # Anzahl unsicherer Kanten auf dem Weg von der Wurzel
    ordnung: list[int]                  # Eltern vor Kindern
    wurzeln: list[int] = field(default_factory=list)


def wurzel(n, knoten: np.ndarray, art: str, rang: np.ndarray, einspeisung: set[int], erzeuger: set[int]) -> int:
    geraet = _hilfen(n)["geraet"]
    fest = [k for k in knoten.tolist() if k in einspeisung]
    if fest:
        return min(fest, key=lambda k: (rang[k], k))
    if art != ABLAUF:
        vt = knoten[n.verteiler[knoten]]
        if len(vt):
            return int(min(vt.tolist(), key=lambda k: (rang[k], -int(n.grad[k]), k)))
        erz = [k for k in knoten.tolist() if k in erzeuger]
        if erz:
            return min(erz, key=lambda k: (rang[k], k))
    unten = knoten[rang[knoten] == rang[knoten].min()]
    offen = unten[(n.grad[unten] <= 1) & ~geraet[unten]]
    kand = offen if len(offen) else unten
    return int(kand[np.lexsort((kand, n.mitte[kand, 2]))[0]])


def baue_baum(n, art: str, rang: np.ndarray, einspeisung: set[int] = frozenset(),
              erzeuger: set[int] = frozenset()) -> Baum:
    """Kürzeste Wege von der Wurzel (Dijkstra): jede Kante kostet 1, der Schritt in ein
    Gerät ``KOSTEN_GERAET`` mehr, ein unsicherer Schachtübergang ``KOSTEN_UNSICHER``.
    Geräte, die eine durchgehende Leitung nur berühren (Zähler neben dem Strang), werden so
    zu Abzweigen statt zur Engstelle, durch die das ganze Netz läuft."""
    geraet = _hilfen(n)["geraet"]
    eltern = np.full(n.n, -1, dtype=np.int64)
    unsicher = np.zeros(n.n, dtype=np.int32)
    kosten = np.full(n.n, np.inf)
    fertig = np.zeros(n.n, dtype=bool)
    ordnung: list[int] = []
    wurzeln: list[int] = []
    folge = np.argsort(n.komp, kind="stable")
    grenzen = np.flatnonzero(np.diff(n.komp[folge])) + 1
    for knoten in np.split(folge, grenzen):
        if not len(knoten):
            continue
        r = wurzel(n, knoten, art, rang, einspeisung, erzeuger)
        wurzeln.append(r)
        kosten[r] = 0.0
        haufen = [(0.0, r)]
        while haufen:
            c, k = heapq.heappop(haufen)
            if fertig[k]:
                continue
            fertig[k] = True
            ordnung.append(k)
            s, e = n.zeiger[k], n.zeiger[k + 1]
            for m, a in zip(n.nach[s:e].tolist(), n.art[s:e].tolist()):
                if fertig[m]:
                    continue
                neu = c + 1.0 + (KOSTEN_GERAET if geraet[m] else 0.0) + (KOSTEN_UNSICHER if a == ART_UNSICHER else 0.0)
                if neu < kosten[m]:
                    kosten[m] = neu
                    eltern[m] = k
                    unsicher[m] = unsicher[k] + (1 if a == ART_UNSICHER else 0)
                    heapq.heappush(haufen, (neu, m))
    return Baum(eltern, unsicher, ordnung, wurzeln)


def baum_fuer(n, medium: str, rang: np.ndarray, einspeisung: set[int], erzeuger: set[int]) -> Baum:
    """Baum mit Zwischenspeicher am Netz (gleiche Einspeisungen/Erzeuger → derselbe Baum)."""
    h = _hilfen(n)
    schl = (tuple(sorted(einspeisung)), tuple(sorted(erzeuger)))
    b = h["baeume"].get(schl)
    if b is None:
        b = baue_baum(n, richtung(medium), rang, einspeisung, erzeuger)
        h["baeume"] = {schl: b}
    return b


# ---------------------------------------------------------------------------
# Ableiten: Verknüpfungen + Zählerbereiche
# ---------------------------------------------------------------------------

@dataclass
class Ergebnis:
    medium: str
    art: str
    baum: Baum
    am_knoten: dict[int, list[int]]             # Knoten -> angedockte Bauteile (Kennungs-Reihenfolge)
    kanten: list[tuple[int, int, bool]]         # (von, zu, unsicher) in Fließrichtung
    zaehler: np.ndarray | None = None           # Knoten -> Zähler-Bauteil stromauf (Versorgung), -1 = keiner
    zaehler_eltern: dict[int, int | None] = field(default_factory=dict)


def ableiten(n, medium: str, baum: Baum, am_knoten: dict[int, list[int]], zaehler_ids: set[int]) -> Ergebnis:
    art = richtung(medium)
    rep = np.full(n.n, -1, dtype=np.int64)          # nächstes Bauteil stromauf (inkl. Knoten selbst)
    rep_knoten = np.full(n.n, -1, dtype=np.int64)
    zrep = np.full(n.n, -1, dtype=np.int64)
    kanten: list[tuple[int, int, bool]] = []
    z_eltern: dict[int, int | None] = {}
    for k in baum.ordnung:
        p = int(baum.eltern[k])
        oben = int(rep[p]) if p >= 0 else -1
        oben_k = int(rep_knoten[p]) if p >= 0 else -1
        zoben = int(zrep[p]) if p >= 0 else -1
        bids = am_knoten.get(k)
        if bids:
            for bid in bids:
                if oben >= 0 and oben != bid:
                    uns = bool(baum.unsicher[k] > baum.unsicher[oben_k]) if oben_k >= 0 else False
                    kanten.append((oben, bid, uns) if art == VERSORGUNG else (bid, oben, uns))
                oben, oben_k = bid, k
                if bid in zaehler_ids:
                    z_eltern[bid] = zoben if zoben >= 0 else None
                    zoben = bid
        rep[k], rep_knoten[k], zrep[k] = oben, oben_k, zoben
    # Bereich = Teilbaum hinter dem Zähler, von der Wurzel (Verteiler/Einspeisung) aus gesehen –
    # im Rücklauf dieselben Verbraucher wie im Vorlauf
    return Ergebnis(medium, art, baum, am_knoten, kanten, zrep if _mit_zaehlern(medium) else None, z_eltern)


def am_knoten_je_medium(andock: dict[int, list[Andock]], kennung: dict[int, str]) -> dict[str, dict[int, list[int]]]:
    out: dict[str, dict[int, list[int]]] = defaultdict(lambda: defaultdict(list))
    for bid, liste in andock.items():
        for a in liste:
            out[a.medium][a.knoten].append(bid)
    for m in out:
        for k in out[m]:
            out[m][k].sort(key=lambda b: kennung.get(b, ""))
    return out


# ---------------------------------------------------------------------------
# Gebäude: Lage aus Netz + Datenbank (mit Zwischenspeicher)
# ---------------------------------------------------------------------------

#: Kennzeichen automatisch angelegter Verknüpfungen (Spalte ``verknuepfungen.quelle``)
QUELLE_NETZ, QUELLE_EM, QUELLE_PLAN, QUELLE_STROM = "netz", "em", "plan", stromanschluss.QUELLE
ERSTELLER = {QUELLE_NETZ: "Leitungsnetz", QUELLE_EM: "Energiemanager", QUELLE_PLAN: "Plan (Zuleitung)",
             QUELLE_STROM: "Plan (Stromkreis)"}
#: Felder der Verteiler (``aks_import``): eigener Name und Name des einspeisenden Verteilers
FELD_VERTEILER, FELD_EINSPEISUNG = "Verteiler", "Einspeisung von"
#: Stand der Ableitungsregeln; erhöhen, wenn bestehende Verknüpfungen nach einem Update neu abzuleiten sind
#: (2 = Elektro-/MSR-Bauteile docken nicht an, Zusammenhänge, 0.22.0; 3 = Zähler nur am eigenen Medium, 0.22.1;
#: 4 = Stromkreise zu Durchlauferhitzern, Umluftkühlern …, 0.24.0)
REGELSTAND = 4
WARTEZEIT_S = 30.0       # nach Bauteil-Änderungen so lange warten, dann neu abgleichen
FARBEN = ("#1e88e5", "#e53935", "#43a047", "#fb8c00", "#8e24aa", "#00897b", "#c0ca33", "#d81b60",
          "#3949ab", "#6d4c41", "#00acc1", "#fdd835", "#5e35b1", "#7cb342", "#f4511e", "#546e7a")

_sperre = threading.Lock()
_rechnen = threading.Lock()
_lagen: dict[int, tuple[tuple, "Lage"]] = {}
_abgleich: dict[int, dict] = {}


@dataclass
class Lage:
    """Alles, was die Fließrichtung eines Gebäudes ausmacht (ein Stand von Netz und Bauteilen)."""
    gebaeude_id: int
    info: dict
    netze: dict
    bauteile: dict[int, dict]
    typen: dict[int, dict]
    geschosse: list[dict]
    andock: dict[int, list[Andock]]
    ergebnisse: dict[str, Ergebnis]
    einspeisungen: list[int]


def einspeisungen(conn, gebaeude_id: int) -> list[int]:
    row = conn.execute("SELECT wert FROM einstellungen WHERE schluessel=?", (f"einspeisungen:{gebaeude_id}",)).fetchone()
    try:
        return sorted({int(x) for x in json.loads(row["wert"])}) if row else []
    except (ValueError, TypeError):
        return []


def setze_einspeisung(conn, gebaeude_id: int, bauteil_id: int, an: bool) -> list[int]:
    liste = set(einspeisungen(conn, gebaeude_id))
    (liste.add if an else liste.discard)(bauteil_id)
    conn.execute("INSERT OR REPLACE INTO einstellungen (schluessel, wert) VALUES (?, ?)",
                 (f"einspeisungen:{gebaeude_id}", json.dumps(sorted(liste))))
    return sorted(liste)


def _stand_db(conn, gebaeude_id: int) -> tuple:
    r = conn.execute(
        "SELECT COUNT(*), MAX(geaendert_am), SUM(version), SUM(id) FROM bauteile WHERE gebaeude_id=? AND status<>'entfernt'",
        (gebaeude_id,)).fetchone()
    # Anlagen (Name, Gewerk, Eltern) steuern das Andocken mit – ohne Zeitstempel ein grober Fingerabdruck
    a = conn.execute("SELECT COUNT(*), TOTAL(id * length(name || '|' || gewerk || '|' || ifnull(eltern_id, ''))) "
                     "FROM anlagen WHERE gebaeude_id=?", (gebaeude_id,)).fetchone()
    return tuple(r) + tuple(a) + (tuple(einspeisungen(conn, gebaeude_id)),)


def lage_bereit(gebaeude_id: int) -> Lage | None:
    """Die zwischengespeicherte Lage, wenn sie zum aktuellen Stand passt – ohne zu rechnen; sonst None.
    ``netz.NetzFehlt`` ohne Netz."""
    from . import netz
    i = netz.info(gebaeude_id)
    if i is None:
        raise netz.NetzFehlt("Für dieses Gebäude ist noch kein Leitungsnetz berechnet.")
    with db.verbindung() as conn:
        schl = (i.get("erstellt"), i.get("stand")) + _stand_db(conn, gebaeude_id)
    with _sperre:
        alt = _lagen.get(gebaeude_id)
    return alt[1] if alt and alt[0] == schl else None


def vergiss() -> None:
    """Zwischengespeicherte Lagen verwerfen (nach dem Zurücksetzen der Datenbank)."""
    with _sperre:
        _lagen.clear()


def ermittle(gebaeude_id: int) -> Lage:
    """Andocken, Bäume und abgeleitete Kanten aller Medien (zwischengespeichert, bis sich
    Netz, Bauteile oder Einspeisungen ändern). ``netz.NetzFehlt`` ohne Netz."""
    from . import netz
    i = netz.info(gebaeude_id)
    if i is None:
        raise netz.NetzFehlt("Für dieses Gebäude ist noch kein Leitungsnetz berechnet.")
    with db.verbindung() as conn:
        schl = (i.get("erstellt"), i.get("stand")) + _stand_db(conn, gebaeude_id)
    with _sperre:
        alt = _lagen.get(gebaeude_id)
    if alt and alt[0] == schl:
        return alt[1]
    with _rechnen:
        with _sperre:
            alt = _lagen.get(gebaeude_id)
        if alt and alt[0] == schl:
            return alt[1]
        with db.verbindung() as conn:
            bauteile = {r["id"]: dict(r) for r in conn.execute(
                "SELECT id, kennung, name, typ_id, anlage_id, gewerk, geschoss_id, x, y, z, felder FROM bauteile "
                "WHERE gebaeude_id=? AND status<>'entfernt' ORDER BY id", (gebaeude_id,))}
            typen = {r["id"]: dict(r) for r in conn.execute("SELECT id, schluessel, name, gewerk FROM bauteiltypen")}
            anlagen = {r["id"]: dict(r) for r in conn.execute(
                "SELECT id, eltern_id, name, gewerk FROM anlagen WHERE gebaeude_id=?", (gebaeude_id,))}
            geschosse = [dict(r) for r in conn.execute(
                "SELECT id, kurz, name FROM geschosse WHERE gebaeude_id=? ORDER BY sortierung, hoehe_m, id", (gebaeude_id,))]
            einsp = einspeisungen(conn, gebaeude_id)
        netze = {m: netz.lade(gebaeude_id, m) for m in i.get("medien", {})}
        index = {g["id"]: n for n, g in enumerate(geschosse)}
        andock = andocken(netze, list(bauteile.values()), typen,
                          gewerke.andock_vorgaben(bauteile.values(), typen, anlagen))
        kennung = {b: x["kennung"] for b, x in bauteile.items()}
        amk = am_knoten_je_medium(andock, kennung)
        zaehler_ids = {b for b, x in bauteile.items() if ist_zaehler(typen.get(x["typ_id"]))}
        ergebnisse = {}
        for m, n in netze.items():
            ids, inv = np.unique(n.geschoss_id, return_inverse=True)
            rang = np.array([index.get(int(g), 0) for g in ids], dtype=np.int64)[inv]
            fest = {a.knoten for b in einsp for a in andock.get(b, []) if a.medium == m}
            erz = {a.knoten for b, liste in andock.items() for a in liste
                   if a.medium == m and ist_erzeuger(typen.get(bauteile[b]["typ_id"]))}
            baum = baum_fuer(n, m, rang, fest, erz)
            ergebnisse[m] = ableiten(n, m, baum, amk.get(m, {}), zaehler_ids)
        lage = Lage(gebaeude_id, i, netze, bauteile, typen, geschosse, andock, ergebnisse, einsp)
        with _sperre:
            _lagen[gebaeude_id] = (schl, lage)
        return lage


def wurzel_seite(gebaeude_id: int, medium: str, seiten: list[np.ndarray]) -> int | None:
    """Index der Seite, in der die Wurzel des Netzes liegt (für „Bereich dahinter“), sonst None."""
    try:
        lage = ermittle(gebaeude_id)
    except Exception:  # ohne Fließrichtung bleibt es bei der Faustregel
        log.debug("Fließrichtung nicht verfügbar", exc_info=True)
        return None
    e = lage.ergebnisse.get(medium)
    if e is None:
        return None
    for w in e.baum.wurzeln:
        treffer = [j for j, s in enumerate(seiten) if s[w]]
        if treffer:
            return treffer[0]
    return None


# ---------------------------------------------------------------------------
# Abgleich: abgeleitete Verknüpfungen in die Datenbank
# ---------------------------------------------------------------------------

def _notiz(name: str, unsicher: bool) -> str:
    return f"Leitungsnetz {name}" + (" (über versetzten Schachtübergang, unsicher)" if unsicher else "")


def gewuenschte(lage: Lage) -> dict[tuple[int, int], tuple[str, bool]]:
    """{(von, zu): (Medium, unsicher)} – je Paar das erste sichere Medium."""
    out: dict[tuple[int, int], tuple[str, bool]] = {}
    for m in sorted(lage.ergebnisse):
        for von, zu, uns in lage.ergebnisse[m].kanten:
            alt = out.get((von, zu))
            if alt is None or (alt[1] and not uns):
                out[(von, zu)] = (m, uns)
    # gegenläufige Paare (Bauteil in zwei Medien mit entgegengesetzter Richtung): das sichere zählt
    for (a, b), (m, uns) in list(out.items()):
        r = out.get((b, a))
        if r is not None and (a, b) in out:
            if uns and not r[1]:
                del out[(a, b)]
            elif r[1] == uns:
                del out[(b, a) if (b, a) > (a, b) else (a, b)]
    return out


def zuleitungen(conn, gebaeude_id: int) -> dict[tuple[int, int], str]:
    """{(Einspeisender, Verteiler): Notiz} aus den Feldern „Einspeisung von“ ↔ „Verteiler“
    (Starkstrom: „03-B1S … Zul. aus 02-B1S-HV“), dazu Elektro-Bauteile mit Feld „Stromkreis“. Nur eindeutige
    Namen; ohne Treffer nichts."""
    from .aks_import import verteiler_schluessel
    namen: dict[str, list[int]] = defaultdict(list)
    einspeisung: list[tuple[int, str]] = []
    for r in conn.execute("SELECT id, felder FROM bauteile WHERE gebaeude_id=? AND status<>'entfernt'", (gebaeude_id,)):
        f = json.loads(r["felder"] or "{}") or {}
        if n := verteiler_schluessel(f.get(FELD_VERTEILER)):
            namen[n].append(r["id"])
        if e := verteiler_schluessel(f.get(FELD_EINSPEISUNG)):
            einspeisung.append((r["id"], e))
    out = {}
    for zu, e in einspeisung:
        von = namen.get(e, [])
        if len(von) == 1 and von[0] != zu:
            out[(von[0], zu)] = f"Zuleitung laut Plan aus {e}"
    for paar, notiz in stromanschluss.zuleitungen(conn, gebaeude_id).items():
        out.setdefault(paar, notiz)
    return out


def _erreichbar(adj: dict[int, set[int]], von: int, zu: int, tiefe: int = 200) -> bool:
    rand, gesehen = [von], {von}
    for _ in range(tiefe):
        neu = []
        for x in rand:
            for y in adj.get(x, ()):
                if y == zu:
                    return True
                if y not in gesehen:
                    gesehen.add(y)
                    neu.append(y)
        if not neu:
            return False
        rand = neu
    return False


def abgleichen(gebaeude_id: int, em_paare: list[tuple[int, int]] | None = None) -> dict:
    """Automatische Verknüpfungen (``quelle`` netz/plan/strom/em) an den aktuellen Stand anpassen.

    Von Hand angelegte Verknüpfungen (auch gegenläufige) bleiben unangetastet und
    verhindern eine automatische; gelöschte automatische stehen in
    ``verknuepfung_ausnahmen`` und kommen nicht wieder. ``em_paare`` = (Eltern-, Kind-Zähler)
    aus dem Energiemanager; None = EM nicht verfügbar → EM-Verknüpfungen bleiben, wie sie sind.
    """
    from . import netz
    t0 = time.time()
    lage = ermittle(gebaeude_id)
    soll = gewuenschte(lage)
    namen = {m: v.get("name", m) for m, v in lage.info.get("medien", {}).items()}
    zeit = db.jetzt()
    neu = entfernt = geaendert = em_neu = em_weg = 0
    plan_neu, plan_weg = {QUELLE_PLAN: 0, QUELLE_STROM: 0}, {QUELLE_PLAN: 0, QUELLE_STROM: 0}
    with netz_sperre(gebaeude_id), db.verbindung() as conn:
        conn.execute("BEGIN IMMEDIATE")
        ist = {(r["von_id"], r["zu_id"]): dict(r) for r in conn.execute(
            """SELECT v.id, v.von_id, v.zu_id, v.notiz, v.quelle FROM verknuepfungen v JOIN bauteile a ON a.id = v.von_id
                WHERE v.art='versorgt' AND a.gebaeude_id=?""", (gebaeude_id,))}
        aus = {(r["von_id"], r["zu_id"]) for r in conn.execute(
            """SELECT x.von_id, x.zu_id FROM verknuepfung_ausnahmen x JOIN bauteile a ON a.id = x.von_id
                WHERE x.art='versorgt' AND a.gebaeude_id=?""", (gebaeude_id,))}
        def von_hand_gegenlaeufig(paar):
            r = ist.get((paar[1], paar[0]))
            return r is not None and not r.get("quelle")

        for paar, v in list(ist.items()):
            if v["quelle"] == QUELLE_NETZ and (paar not in soll or paar in aus or von_hand_gegenlaeufig(paar)):
                conn.execute("DELETE FROM verknuepfungen WHERE id=?", (v["id"],))
                del ist[paar]
                entfernt += 1
        for (von, zu), (m, uns) in soll.items():
            notiz = _notiz(namen.get(m, m), uns)
            v = ist.get((von, zu))
            if v is not None:
                if v["quelle"] == QUELLE_NETZ and v["notiz"] != notiz:
                    conn.execute("UPDATE verknuepfungen SET notiz=? WHERE id=?", (notiz, v["id"]))
                    geaendert += 1
                continue
            if (von, zu) in aus or (zu, von) in ist:
                continue
            conn.execute(
                "INSERT INTO verknuepfungen (von_id, zu_id, art, notiz, erstellt_von, erstellt_am, quelle) "
                "VALUES (?,?,?,?,?,?,?)", (von, zu, "versorgt", notiz, ERSTELLER[QUELLE_NETZ], zeit, QUELLE_NETZ))
            ist[(von, zu)] = {"quelle": QUELLE_NETZ}
            neu += 1
        # Starkstromplan: Zuleitungen der Verteiler, dann Verteiler → Gerät über den Stromkreis; beides vor dem EM,
        # dessen Kanten kommen nur dazu, wo der Plan nichts sagt
        for quelle, plan_soll in ((QUELLE_PLAN, zuleitungen(conn, gebaeude_id)),
                                  (QUELLE_STROM, stromanschluss.verknuepfungen(conn, gebaeude_id))):
            for paar, v in list(ist.items()):
                if v["quelle"] == quelle and (paar not in plan_soll or paar in aus or von_hand_gegenlaeufig(paar)):
                    conn.execute("DELETE FROM verknuepfungen WHERE id=?", (v["id"],))
                    del ist[paar]
                    plan_weg[quelle] += 1
            for (von, zu), notiz in sorted(plan_soll.items()):
                v = ist.get((von, zu))
                if v is not None:
                    if v["quelle"] == quelle and v["notiz"] != notiz:
                        conn.execute("UPDATE verknuepfungen SET notiz=? WHERE id=?", (notiz, v["id"]))
                    continue
                if (von, zu) in aus or (zu, von) in ist:
                    continue
                conn.execute(
                    "INSERT INTO verknuepfungen (von_id, zu_id, art, notiz, erstellt_von, erstellt_am, quelle) "
                    "VALUES (?,?,?,?,?,?,?)", (von, zu, "versorgt", notiz, ERSTELLER[quelle], zeit, quelle))
                ist[(von, zu)] = {"quelle": quelle}
                plan_neu[quelle] += 1
        if em_paare is not None:
            em_soll = {(a, b) for a, b in em_paare if a != b and a in lage.bauteile and b in lage.bauteile}
            for paar, v in list(ist.items()):
                if v["quelle"] == QUELLE_EM and (paar not in em_soll or paar in aus):
                    conn.execute("DELETE FROM verknuepfungen WHERE id=?", (v["id"],))
                    del ist[paar]
                    em_weg += 1
            adj: dict[int, set[int]] = defaultdict(set)
            for (a, b), v in ist.items():
                if v["quelle"] != QUELLE_STROM:          # Strom endet am Gerät
                    adj[a].add(b)
            for a, b in sorted(em_soll):
                if (a, b) in ist or (a, b) in aus or (b, a) in ist or _erreichbar(adj, a, b):
                    continue
                conn.execute(
                    "INSERT INTO verknuepfungen (von_id, zu_id, art, notiz, erstellt_von, erstellt_am, quelle) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (a, b, "versorgt", "Zählerbaum im Energiemanager", ERSTELLER[QUELLE_EM], zeit, QUELLE_EM))
                ist[(a, b)] = {"quelle": QUELLE_EM}
                adj[a].add(b)
                em_neu += 1
        je_medium: dict[str, dict] = {}
        for (von, zu), (m, uns) in soll.items():
            if ist.get((von, zu), {}).get("quelle") == QUELLE_NETZ:
                d = je_medium.setdefault(m, {"name": namen.get(m, m), "anzahl": 0, "unsicher": 0})
                d["anzahl"] += 1
                d["unsicher"] += uns
        zusammenfassung = {
            "zeit": zeit, "dauer_s": round(time.time() - t0, 2), "netz_erstellt": lage.info.get("erstellt"),
            "regelstand": REGELSTAND,
            "bauteile": len(lage.bauteile), "am_netz": len(lage.andock),
            "netz": sum(d["anzahl"] for d in je_medium.values()), "medien": je_medium,
            "em": sum(1 for v in ist.values() if v.get("quelle") == QUELLE_EM),
            "plan": sum(1 for v in ist.values() if v.get("quelle") == QUELLE_PLAN),
            "plan_neu": plan_neu[QUELLE_PLAN], "plan_entfernt": plan_weg[QUELLE_PLAN],
            "strom": sum(1 for v in ist.values() if v.get("quelle") == QUELLE_STROM),
            "strom_neu": plan_neu[QUELLE_STROM], "strom_entfernt": plan_weg[QUELLE_STROM],
            "em_verfuegbar": em_paare is not None,
            "neu": neu, "entfernt": entfernt, "geaendert": geaendert, "em_neu": em_neu, "em_entfernt": em_weg,
            "ausnahmen": len(aus), "einspeisungen": lage.einspeisungen,
            "gewerke_geaendert": _gewerke_schreiben(conn, lage),
        }
        conn.execute("INSERT OR REPLACE INTO einstellungen (schluessel, wert) VALUES (?, ?)",
                     (f"verknuepfungen:{gebaeude_id}", json.dumps(zusammenfassung, ensure_ascii=False)))
    log.info("Verknüpfungen Gebäude %s: %s neu, %s entfernt, %s EM neu (%.1f s)",
             gebaeude_id, neu, entfernt, em_neu, time.time() - t0)
    return zusammenfassung


def zusammenfassung(conn, gebaeude_id: int) -> dict | None:
    row = conn.execute("SELECT wert FROM einstellungen WHERE schluessel=?", (f"verknuepfungen:{gebaeude_id}",)).fetchone()
    return json.loads(row["wert"]) if row else None


_netz_sperren: dict[int, threading.Lock] = {}


def netz_sperre(gebaeude_id: int) -> threading.Lock:
    with _sperre:
        return _netz_sperren.setdefault(gebaeude_id, threading.Lock())


def em_paare(gebaeude_id: int) -> list[tuple[int, int]] | None:
    """(Eltern-, Kind-Bauteil) aus dem Zählerbaum des EM; None, wenn der EM nicht verfügbar ist."""
    from . import em
    if not em.konfiguriert():
        return None
    try:
        liste = em.zaehler_liste()
    except em.EmFehler as ex:
        log.warning("Zählerbaum aus dem Energiemanager nicht verfügbar: %s", ex)
        return None
    with db.verbindung() as conn:
        rows = conn.execute("SELECT id, felder FROM bauteile WHERE gebaeude_id=? AND status<>'entfernt'",
                            (gebaeude_id,)).fetchall()
    je_em: dict[str, list[int]] = defaultdict(list)
    for r in rows:
        wert = (json.loads(r["felder"] or "{}") or {}).get(em.FELD)
        m = em.zuordnen(wert, liste) if wert else None
        if m:
            je_em[m["id"]].append(r["id"])
    paare = []
    nach_id = {m["id"]: m for m in liste}
    for mid, bids in je_em.items():
        eltern = nach_id[mid]["eltern_id"]
        while eltern and eltern not in je_em and eltern in nach_id:   # virtuelle/fremde Zwischenzähler überspringen
            eltern = nach_id[eltern]["eltern_id"]
        if eltern and eltern in je_em:
            paare += [(a, b) for a in je_em[eltern] for b in bids if a != b]
    return paare


def _gewerke_schreiben(conn, lage: Lage) -> int:
    """``bauteile.gewerk_netz`` aus den angedockten Medien (kein ``version``-Sprung, keine
    Historie – abgeleitet wie die automatischen Verknüpfungen). Gibt die Zahl der Änderungen."""
    soll = {b: gewerke.aus_medien(a.medium for a in liste) for b, liste in lage.andock.items()}
    n = 0
    for r in conn.execute("SELECT id, gewerk_netz FROM bauteile WHERE gebaeude_id=? AND status<>'entfernt'",
                          (lage.gebaeude_id,)).fetchall():
        g = soll.get(r["id"])
        if r["gewerk_netz"] != g:
            conn.execute("UPDATE bauteile SET gewerk_netz=? WHERE id=?", (g, r["id"]))
            n += 1
    return n


def gewerke_aus_netz(gebaeude_id: int) -> int:
    """Nur die Gewerke aus dem Netz schreiben (ohne Verknüpfungen), z. B. nach Migration v6."""
    lage = ermittle(gebaeude_id)
    with netz_sperre(gebaeude_id), db.verbindung() as conn:
        conn.execute("BEGIN IMMEDIATE")
        n = _gewerke_schreiben(conn, lage)
    log.info("Gewerke aus dem Leitungsnetz für Gebäude %s: %s Bauteile geändert", gebaeude_id, n)
    return n


def plane_gewerke(verzoegerung: float = 30.0) -> None:
    """Einmal im Hintergrund für alle Gebäude mit Netz ``gewerke_aus_netz`` (nach dem Update auf v6)."""
    def lauf():
        from . import auslastung, netz
        auslastung.niedriger_thread()
        with db.verbindung() as conn:
            ids = [r["id"] for r in conn.execute("SELECT id FROM gebaeude ORDER BY id")]
        for gid in ids:
            try:
                if netz.info(gid) is not None:
                    with auslastung.schwer("gewerke", gid, "Gewerke aus dem Netz", auslastung.MIN_FREI_KLEIN_MB):
                        gewerke_aus_netz(gid)
            except Exception:  # Hintergrund: nie abstürzen
                log.exception("Gewerke aus dem Netz für Gebäude %s fehlgeschlagen", gid)
    t = threading.Timer(verzoegerung, lauf)
    t.daemon = True
    t.start()


def abgleich_jetzt(gebaeude_id: int) -> dict:
    from . import zusammenhaenge
    erg = abgleichen(gebaeude_id, em_paare(gebaeude_id))
    with db.verbindung() as conn:
        zusammenhaenge.plan_stapel(conn, gebaeude_id)      # Pläne lesen (Zwischenspeicher), bevor die DB gesperrt ist
        conn.execute("BEGIN IMMEDIATE")
        erg["zusammenhaenge"] = zusammenhaenge.abgleichen(conn, gebaeude_id)
    return erg


def plane_regelstand(verzoegerung: float = 60.0) -> None:
    """Nach einem Update mit geänderten Ableitungsregeln (``REGELSTAND``) alle Gebäude mit Netz, deren letzter
    Abgleich älter ist, einmal im Hintergrund neu abgleichen."""
    with db.verbindung() as conn:
        for r in conn.execute("SELECT id FROM gebaeude ORDER BY id").fetchall():
            z = zusammenfassung(conn, r["id"])
            if z is not None and z.get("regelstand") != REGELSTAND:
                plane_abgleich(r["id"], verzoegerung)


def plane_abgleich(gebaeude_id: int, verzoegerung: float = WARTEZEIT_S) -> None:
    """Abgleich im Hintergrund nach ``verzoegerung`` s (jede weitere Änderung schiebt ihn)."""
    with _sperre:
        job = _abgleich.setdefault(gebaeude_id, {})
        if job.get("timer"):
            job["timer"].cancel()
        t = threading.Timer(verzoegerung, _abgleich_faellig, args=(gebaeude_id,))
        t.daemon = True
        job["timer"] = t
        t.start()


def _abgleich_faellig(gebaeude_id: int) -> None:
    """Abgleich im Hintergrund (Timer-Thread) – in der Warteschlange, danach gleich die Anlagen zuordnen
    (die Lage ist dann frisch, so wartet der nächste Aufruf nicht)."""
    from . import anlagennetz, auslastung, netz
    auslastung.niedriger_thread()
    with _sperre:
        _abgleich.setdefault(gebaeude_id, {})["timer"] = None
    if auslastung.wartet_schon("abgleich", gebaeude_id):
        return                          # der wartende liest beim Start den dann aktuellen Stand
    try:
        if netz.info(gebaeude_id) is None:
            return
        with auslastung.schwer("abgleich", gebaeude_id, "Verknüpfungen ableiten", auslastung.MIN_FREI_KLEIN_MB):
            if netz.info(gebaeude_id) is None:
                return
            abgleich_jetzt(gebaeude_id)
            anlagennetz.vorrechnen_jetzt(gebaeude_id)
    except Exception:  # Hintergrund: nie abstürzen
        log.exception("Abgleich der Verknüpfungen für Gebäude %s fehlgeschlagen", gebaeude_id)


def abgleich_geplant(gebaeude_id: int) -> bool:
    with _sperre:
        return bool(_abgleich.get(gebaeude_id, {}).get("timer"))


# ---------------------------------------------------------------------------
# Zählerbereiche je Medium (für die Zählerübersicht und die eingefärbte Ebene)
# ---------------------------------------------------------------------------

def _b64(a: np.ndarray, typ: str) -> str:
    return base64.b64encode(np.ascontiguousarray(a, dtype=typ).tobytes()).decode("ascii")


def zaehler_bereiche(gebaeude_id: int, medium: str | None = None, geometrie: bool = True) -> dict:
    """Zähler eines Versorgungsmediums mit ihrem Bereich (bis zum nächsten Zähler) und Geometrie.

    Ohne ``medium``: das Medium mit den meisten Zählern. Heiz-/Kältekreise sind **ein**
    Medium (Schlüssel des Vorlaufs, ``PAAR``): Zähler aus Vor- und Rücklauf, Eltern nur
    innerhalb ihres Netzes. ``geometrie=False``: nur die Zählerliste (Zählerschema)."""
    lage = ermittle(gebaeude_id)
    ist_z = lambda b: ist_zaehler(lage.typen.get(lage.bauteile[b]["typ_id"]))  # noqa: E731
    je: dict[str, dict] = {}
    for m, e in lage.ergebnisse.items():
        if not _mit_zaehlern(m):
            continue
        sm = schema_medium(m)
        info = lage.info["medien"].get(sm) or lage.info["medien"][m]
        x = je.setdefault(sm, {"medium": sm, "name": PAAR_NAME.get(sm) or info["name"], "farbe": info["farbe"],
                               "zaehler": 0})
        x["zaehler"] += sum(1 for liste in e.am_knoten.values() for b in liste if ist_z(b))
    medien = sorted(je.values(), key=lambda x: (-x["zaehler"], x["medium"]))
    medium = schema_medium(medium)
    if medium is None:
        medium = medien[0]["medium"] if medien and medien[0]["zaehler"] else None
    antwort = {"medium": medium, "medien": medien, "zaehler": [], "geometrie": {}, "box": None,
               "netz_erstellt": lage.info.get("erstellt")}
    teile = [(m, e) for m, e in lage.ergebnisse.items()
             if medium and schema_medium(m) == medium and e.zaehler is not None]
    if not teile:
        return antwort
    ids = sorted({b for _, e in teile for b in e.zaehler_eltern}, key=lambda b: lage.bauteile[b]["kennung"])
    pos = {b: j for j, b in enumerate(ids)}
    gkurz = {g["id"]: g["kurz"] for g in lage.geschosse}
    grang = {g["id"]: j for j, g in enumerate(lage.geschosse)}
    kinder: dict[int, list[int]] = defaultdict(list)
    eltern: dict[int, int | None] = {}
    for _, e in teile:
        for b, el in e.zaehler_eltern.items():
            eltern.setdefault(b, el)
            if el is not None:
                kinder[el].append(b)
    werte: dict[int, dict] = {}
    geo: dict[int, list[tuple[np.ndarray, np.ndarray]]] = defaultdict(list)
    ungezaehlt = 0
    for m, e in teile:
        n = lage.netze[m]
        zrep = e.zaehler
        knoten_von = {b: k for k, liste in e.am_knoten.items() for b in liste}
        s = n.seg.astype(np.float64)
        l_seg = np.sqrt((s[:, 2] - s[:, 0]) ** 2 + (s[:, 3] - s[:, 1]) ** 2 + (s[:, 5] - s[:, 4]) ** 2)
        laenge = np.zeros(n.n)
        np.add.at(laenge, n.seg_knoten, np.where(n.rohr[n.seg_knoten], l_seg, 0.0))
        # Bauteile je Bereich: am Knoten angedockt (nur Bauteile dieses Netzes)
        bauteile_je: dict[int, int] = defaultdict(int)
        for k, liste in e.am_knoten.items():
            z = int(zrep[k])
            if z >= 0:
                bauteile_je[z] += sum(1 for b in liste if b != z)
        for b in e.zaehler_eltern:
            if b in werte:
                continue
            im = zrep == b
            k0 = knoten_von.get(b)
            werte[b] = {
                "teile": int(im.sum()),
                "unsicher": int((im & (e.baum.unsicher > (e.baum.unsicher[k0] if k0 is not None else 0))).sum()),
                "laenge_m": round(float(laenge[im].sum()), 1),
                "geschosse": [gkurz.get(g, "?") for g in sorted({int(g) for g in np.unique(n.geschoss_id[im])},
                                                                 key=lambda g: grang.get(g, 0))],
                "bauteile": bauteile_je.get(b, 0),
            }
        ungezaehlt += int((zrep < 0).sum())
        if geometrie:
            seg_z = zrep[n.seg_knoten]
            mit = seg_z >= 0
            for g in lage.geschosse:
                sel = mit & (n.geschoss_id[n.seg_knoten] == g["id"])
                if sel.any():
                    geo[g["id"]].append((n.seg[sel], np.array([pos[int(z)] for z in seg_z[sel]], dtype=np.uint16)))
    for j, b in enumerate(ids):
        bt = lage.bauteile[b]
        antwort["zaehler"].append({
            "bauteil_id": b, "kennung": bt["kennung"], "name": bt["name"], "geschoss_id": bt["geschoss_id"],
            "em_feld": (json.loads(bt["felder"] or "{}") or {}).get("EM-Zähler"),
            "farbe": FARBEN[j % len(FARBEN)], "index": j,
            "eltern": eltern.get(b), "kinder": sorted(kinder.get(b, []), key=lambda x: lage.bauteile[x]["kennung"]),
            **werte[b],
        })
    # Geometrie: je Geschoss alle Linien mit Zähler, dazu der Index des Zählers je Linie
    box = None
    for gid, stuecke in geo.items():
        seg = np.concatenate([a for a, _ in stuecke])
        idx = np.concatenate([b for _, b in stuecke])
        antwort["geometrie"][str(gid)] = {"seg": _b64(seg, "<f4"), "zaehler": _b64(idx, "<u2")}
        sg = seg.astype(np.float64)
        xy = np.concatenate([sg[:, 0:2], sg[:, 2:4]])
        lo, hi = xy.min(axis=0), xy.max(axis=0)
        box = [min(box[0], lo[0]), min(box[1], lo[1]), max(box[2], hi[0]), max(box[3], hi[1])] if box else [*lo, *hi]
    antwort["box"] = [round(float(v), 2) for v in box] if box else None
    antwort["ungezaehlt"] = ungezaehlt
    return antwort


def zaehler_von(gebaeude_id: int, bauteil_id: int) -> dict | None:
    """Zähler-Info eines Bauteils (Medium, Eltern, Kinder) – für Karte und Bereich; None, wenn nicht am Netz."""
    try:
        lage = ermittle(gebaeude_id)
    except Exception:
        return None
    for m, e in lage.ergebnisse.items():
        if _mit_zaehlern(m) and bauteil_id in e.zaehler_eltern:
            kinder = [b for b, el in e.zaehler_eltern.items() if el == bauteil_id]
            kurz = lambda b: {"id": b, "kennung": lage.bauteile[b]["kennung"], "name": lage.bauteile[b]["name"]}  # noqa: E731
            el = e.zaehler_eltern[bauteil_id]
            return {"medium": schema_medium(m), "eltern": kurz(el) if el is not None else None,
                    "kinder": [kurz(b) for b in sorted(kinder, key=lambda b: lage.bauteile[b]["kennung"])]}
    return None
