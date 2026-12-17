"""Welcher Stromkreis versorgt welches Bauteil? (0.24.0)

Durchlauferhitzer, Umluftkühler oder Hygienespülungen kommen aus den Sanitär-, Heizungs- und Kälteplänen; ihr
Stromanschluss steht im Starkstromplan als eigenes Symbol („230 V Anschluss“) mit Stromkreis („01-X1A-12“) und
oft einem Klartext, wofür er da ist („DLE 21 kW“, „Anschl. Hygienespuelung“). ``finde`` bringt beides zusammen:

- **Text** des Symbols (Blockname und Attribute) nennt eine Geräteart aus ``ARTEN``,
- das **Bauteil** hat diese Art (letztes Kürzel der AKS, ohne AKS der Name des Bauteiltyps),
- beide liegen im selben Geschoss höchstens ``ABSTAND_M`` auseinander.

Vergeben wird global nach Abstand, jedes Symbol und jedes Bauteil einmal. Nur die Nähe reicht nicht: neben fast
jedem Bauteil liegt irgendeine Steckdose. Steht am Bauteil von Hand ein Stromkreis, gilt der.

Gespeichert wird hier nichts. ``fluss.abgleichen`` legt daraus „versorgt“-Verknüpfungen Verteiler → Bauteil an
(``quelle='strom'``), Karten rechnen für ihr Geschoss frisch. **Strom endet am Gerät**: Die Absperrkette folgt diesen
Verknüpfungen bis zum Gerät, aber nicht weiter ins Wasser- oder Kältenetz (``routers/bauteile.kette``) – den
Schieber hinter einem Durchlauferhitzer sperrt kein Stromverteiler ab.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import defaultdict
from typing import NamedTuple

from . import gewerke
from .cad import geraete as cad
from .cad.aks import stufen

#: Verknüpfungen Verteiler → Gerät (Spalte ``verknuepfungen.quelle``)
QUELLE = "strom"
FELD_STROMKREIS = "Stromkreis"
#: Symbol und Bauteil höchstens so weit auseinander; darüber steigen fast nur die Zufallstreffer
ABSTAND_M = 1.5
#: nur Ebenen der Starkstromanlagen (Anschlüsse, Motoren), keine Leuchten (445) und keine GA-Symbole
_EBENEN = ("kg441", "kg442", "kg443", "kg444", "kg449")
#: Angaben zur Lage oder zum Stromkreis selbst, kein Hinweis auf das Gerät
_KEIN_TEXT = re.compile(r"^(?:SKN\d*|ETAGE|BEREICH|RAUM.*|GESCHOSS)$")


class Art(NamedTuple):
    name: str
    text: re.Pattern          # im gefalteten Text des Symbols
    kuerzel: frozenset        # letzte Stufe der AKS
    typ: re.Pattern           # gefalteter Typname, wenn die Kennung keine AKS ist


class Anschluss(NamedTuple):
    bauteil_id: int
    geraet_id: int
    kreise: tuple             # Stromkreise des Symbols („01-X1A-12“, …)
    text: str                 # wie es im Plan steht
    abstand: float


def _art(name: str, text: str, kuerzel: str, typ: str) -> Art:
    return Art(name, re.compile(text), frozenset(kuerzel.split()), re.compile(typ))


ARTEN = (
    _art("Durchlauferhitzer", r"\bdle\b|durchlauferh", "DLE", r"durchlauferh"),
    # der Spülkasten eines WC-Elements hat nur für die Hygienespülung einen Stromanschluss
    _art("Hygienespülung", r"hygiene|zwangsspuel|spuelkasten", "HYS", r"hygienesp"),
    _art("Umluftkühler", r"\bulk\b|umluftkuehl|klimagera|\bkuehlung\b", "UKG", r"umluftkuehl|klimagera"),
    _art("Splitgerät", r"split-?(?:ger|aggr|klima)", "RKA UKG", r"split|rueckkuehl|umluftkuehl|klimagera"),
    _art("Pumpe", r"(?<!waerme)pumpen?\b", "PUM VKP", r"(?<!waerme)pumpe"),
    _art("Hebeanlage", r"hebeanl", "HEB PUM", r"hebeanl"),
    _art("Ventilator", r"ventilator(?!konv)", "VEN", r"ventilator(?!konv)"),
    _art("Rohrbegleitheizung", r"rohrbegl|begleitheiz|heizband", "RBH", r"begleitheiz"),
    _art("Druckhaltung", r"druckhalt", "ADH", r"druckhalt"),
    _art("Druckerhöhung", r"druckerhoeh", "DHA", r"druckerhoeh"),
    _art("Lufterhitzer", r"lufterhitz", "ELH", r"elektr\w*\s*lufterhitz"),
    _art("Leckagemelder", r"leckage", "LEK", r"leckage"),
    _art("Rauchschutzvorhang", r"(?:rauch\w*|\brs)-?\s?(?:vorhang|schuerze)", "BSV", r"rauch\w*-?\s?(?:vorhang|schuerze)"),
    _art("Enthärtung", r"enthaert", "EHA", r"enthaert"),
    _art("Osmose", r"osmose", "OMA", r"osmose"),
    _art("Fettabscheider", r"fettabsch", "FAB", r"fettabsch"),
)
_IRGENDEINE = re.compile("|".join(f"(?:{a.text.pattern})" for a in ARTEN))
_UMLAUTE = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "_": " "})


def _falte(text: str) -> str:
    return (text or "").casefold().translate(_UMLAUTE)


def arten_text(text: str) -> tuple[Art, ...]:
    """Gerätearten, die ein Text nennt („Anschl. ULK 2,1kW“ → Umluftkühler)."""
    t = _falte(text)
    return tuple(a for a in ARTEN if a.text.search(t))


def arten_bauteil(kennung: str, typname: str) -> tuple[Art, ...]:
    """Gerätearten eines Bauteils: letztes AKS-Kürzel, ohne AKS der Typname."""
    if st := stufen(kennung):
        return tuple(a for a in ARTEN if st[-1][:3] in a.kuerzel)
    t = _falte(typname)
    return tuple(a for a in ARTEN if a.typ.search(t))


def _symbole(conn: sqlite3.Connection, gid: int, geschoss_id: int | None) -> list[tuple]:
    """Plan-Geräte mit Stromkreis, deren Text eine Geräteart nennt: (id, Geschoss, x, y, Arten, Kreise, Text)."""
    out = []
    for r in conn.execute(
        "SELECT g.id, g.geschoss_id, g.x, g.y, g.block, g.name, g.attribute FROM geraete g "
        "JOIN geschosse s ON s.id = g.geschoss_id "
        f"WHERE s.gebaeude_id=? AND (? IS NULL OR g.geschoss_id=?) AND g.stromkreis<>'' AND g.ebene IN ({','.join('?' * len(_EBENEN))})",
        (gid, geschoss_id, geschoss_id, *_EBENEN),
    ):
        if not _IRGENDEINE.search(_falte(f"{r['block']} {r['attribute']}")):      # Vorauswahl ohne JSON
            continue
        a = json.loads(r["attribute"] or "{}") or {}
        worte = [(str(w), arten_text(str(w))) for k, w in a.items() if not _KEIN_TEXT.match(k)]
        treffer = next(((w, x) for w, x in worte if x), None) or (r["name"], arten_text(r["block"]))
        kreise = tuple(k for k in cad.stromkreise(a) if cad.verteiler_von(k))
        if treffer[1] and kreise:
            out.append((r["id"], r["geschoss_id"], r["x"], r["y"], treffer[1], kreise, treffer[0].strip()))
    return out


def finde(conn: sqlite3.Connection, gid: int, geschoss_id: int | None = None) -> dict[int, Anschluss]:
    """{Bauteil: Anschluss} für ein Gebäude oder nur ein Geschoss."""
    symbole = _symbole(conn, gid, geschoss_id)
    if not symbole:
        return {}
    je_geschoss: dict[int, list[tuple]] = defaultdict(list)
    von_hand: set[int] = set()
    for b in conn.execute(
        "SELECT b.id, b.geschoss_id, b.x, b.y, b.kennung, b.felder, t.name AS typ FROM bauteile b "
        "JOIN bauteiltypen t ON t.id = b.typ_id WHERE b.gebaeude_id=? AND (? IS NULL OR b.geschoss_id=?) AND b.status<>'entfernt'",
        (gid, geschoss_id, geschoss_id),
    ):
        if arten := arten_bauteil(b["kennung"], b["typ"]):
            je_geschoss[b["geschoss_id"]].append((b["id"], b["x"], b["y"], arten))
            if FELD_STROMKREIS in (b["felder"] or "") and cad.normal((json.loads(b["felder"]) or {}).get(FELD_STROMKREIS) or ""):
                von_hand.add(b["id"])
    paare = []
    for s in symbole:
        sid, g, sx, sy, arten, *_ = s
        for bid, x, y, b_arten in je_geschoss.get(g, ()):
            d = ((x - sx) ** 2 + (y - sy) ** 2) ** 0.5
            if d <= ABSTAND_M and any(a is b for a in arten for b in b_arten):
                paare.append((d, sid, bid, s))
    out: dict[int, Anschluss] = {}
    vergeben: set[int] = set()
    for d, sid, bid, s in sorted(paare, key=lambda p: p[:3]):
        if sid not in vergeben and bid not in out:
            vergeben.add(sid)
            out[bid] = Anschluss(bid, sid, s[5], s[6], round(d, 2))
    # auch Bauteile mit eigenem Stromkreis belegen ihr Symbol, bekommen aber nichts aus dem Plan
    return {bid: a for bid, a in out.items() if bid not in von_hand}


def _am_verteiler(conn: sqlite3.Connection, gid: int, wunsch: list[tuple[int, str, str]]) -> dict[tuple[int, int], str]:
    """(Bauteil, Stromkreis, Notiz) → {(Verteiler-Bauteil, Bauteil): Notiz}; ohne eindeutigen Verteiler nichts."""
    from . import geraete
    out: dict[tuple[int, int], str] = {}
    vt = geraete.Verteiler(conn, gid) if wunsch else None
    for bid, sk, notiz in wunsch:
        uv = vt.finde(cad.verteiler_von(sk))
        if uv and uv["id"] != bid:
            out.setdefault((uv["id"], bid), notiz)
    return out


def _aus_feld(conn: sqlite3.Connection, gid: int, elektro: bool) -> list[tuple[int, str, str]]:
    """Bauteile mit Feld „Stromkreis“: ``elektro`` = ohne Rohr- oder Kanalanschluss (Leuchte, kleine
    Unterverteilung …), sonst die mit (Durchlauferhitzer, Pumpe …)."""
    from . import geraete
    kreise = geraete.kreise_der_bauteile(conn, gid)
    if not kreise:
        return []
    ids = {bid for bid, _ in kreise}
    typen = {r["id"]: dict(r) for r in conn.execute("SELECT id, schluessel, name, gewerk FROM bauteiltypen")}
    anlagen = {r["id"]: dict(r) for r in conn.execute("SELECT id, eltern_id, name, gewerk FROM anlagen WHERE gebaeude_id=?", (gid,))}
    vorgaben = gewerke.andock_vorgaben([dict(r) for r in conn.execute(
        "SELECT id, kennung, typ_id, anlage_id, gewerk, felder FROM bauteile WHERE gebaeude_id=? AND felder LIKE ?",
        (gid, f'%"{FELD_STROMKREIS}"%')) if r["id"] in ids], typen, anlagen)
    return [(bid, sk, f"Stromkreis {sk} laut Plan") for bid, sk in kreise if (vorgaben.get(bid) is None) is elektro]


def zuleitungen(conn: sqlite3.Connection, gid: int) -> dict[tuple[int, int], str]:
    """{(Verteiler, Elektro-Bauteil): Notiz} aus dem Feld „Stromkreis“. Hier bleibt es beim Strom – eine kleine
    Unterverteilung gibt ihn weiter –, deshalb gewöhnliche Zuleitungen (``fluss.zuleitungen``)."""
    return _am_verteiler(conn, gid, _aus_feld(conn, gid, elektro=True))


def verknuepfungen(conn: sqlite3.Connection, gid: int) -> dict[tuple[int, int], str]:
    """{(Verteiler, Gerät): Notiz} für Geräte an Rohr oder Kanal: Feld „Stromkreis“ und Anschluss-Symbole im Plan."""
    return _am_verteiler(conn, gid, _aus_feld(conn, gid, elektro=False) + [
        (a.bauteil_id, k, f"Stromkreis {k} laut Plan („{a.text}“)") for a in finde(conn, gid).values() for k in a.kreise])


def _geloest(conn: sqlite3.Connection, bid: int) -> set[int]:
    """Verteiler, deren automatische Verknüpfung zu diesem Bauteil jemand gelöst hat."""
    return {r["von_id"] for r in conn.execute(
        "SELECT von_id FROM verknuepfung_ausnahmen WHERE zu_id=? AND art='versorgt'", (bid,))}


def fuer_bauteil(conn: sqlite3.Connection, b: dict, typname: str) -> dict | None:
    """Stromanschluss für die Bauteil-Karte; None = keiner erkannt, von Hand eingetragen oder gelöst."""
    if not arten_bauteil(b["kennung"], typname):
        return None
    a = finde(conn, b["gebaeude_id"], b["geschoss_id"]).get(b["id"])
    if a is None:
        return None
    from . import geraete
    vt, geloest = geraete.Verteiler(conn, b["gebaeude_id"]), _geloest(conn, b["id"])
    kreise = []
    for k in a.kreise:
        uv = vt.finde(cad.verteiler_von(k))
        if uv and uv["id"] in geloest:
            continue
        kreise.append({"stromkreis": k, "verteiler": cad.verteiler_von(k), "bauteil": uv})
    return {"geraet_id": a.geraet_id, "text": a.text, "abstand": a.abstand, "kreise": kreise} if kreise else None


def bauteil_am_symbol(conn: sqlite3.Connection, gid: int, geschoss_id: int, geraet_id: int) -> dict | None:
    """Bauteil, das dieses Anschluss-Symbol versorgt – für die Geräte-Karte."""
    a = next((a for a in finde(conn, gid, geschoss_id).values() if a.geraet_id == geraet_id), None)
    if a is None:
        return None
    b = conn.execute("SELECT id, kennung, name FROM bauteile WHERE id=?", (a.bauteil_id,)).fetchone()
    return {**dict(b), "abstand": a.abstand}


def bauteile_am_kreis(conn: sqlite3.Connection, gid: int, stromkreis: str) -> list[int]:
    """Bauteile, deren Anschluss-Symbol an diesem Stromkreis hängt."""
    return sorted(bid for bid, a in finde(conn, gid).items() if stromkreis in a.kreise)
