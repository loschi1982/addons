"""Zusammenhänge zwischen Bauteilen aus der Kennzeichnung: was regelt, überwacht, misst, schaltet was?

Das Leitungsnetz (``fluss``) sagt, woher Wasser, Wärme und Luft kommen („versorgt“). Fühler, Regler und
Schalter hängen an keiner Leitung – wozu sie gehören, steht trotzdem im Plan:

1. **Etiketten-Stapel**: Kennzeichnungen einer Regelgruppe stehen im Plan als Stapel direkt übereinander
   (Ventil, Pumpe, Schmutzfänger, Zähler, Wärmetauscher), auch über Anlagen hinweg (Raumbediengerät, Heiz-
   und Kühlventil, Kühldecke, Feuchtefühler eines Zimmers).
2. **Gleiche Nummer**: Ventil und Verbraucher derselben Teilanlage tragen dieselbe Nummer
   (``WVA901HZF001RGV007`` regelt ``…UKG007``); GA-Pläne zählen dieselbe Komponente mit 7xx (RPS701 ↔ VEN001).
   Nur im selben Raum – in Kanälen und Verteilern ist die Nummer bloß fortlaufend.
3. **Zone**: die Nummer der Einzelraumregelung ist die Nummer der Heiz-/Kühlzone
   (``…EZR907RBG001`` regelt die Ventile von ``…RUL907``), ebenfalls nur im selben Raum.
4. **Register** eines Lüftungsgeräts (Teilanlage Zuluft): Nummer 001 = Erhitzer, 002 = Kühler,
   003 = Kreislaufverbund.
5. **Raum**: Ventile, die danach noch keinem Raumbediengerät gehören, kommen zu dem im selben Raum – als
   „vermutlich“ gekennzeichnet (bei mehreren nur, wenn sie eine Zone sind).

Ergebnis sind Verknüpfungen mit ``quelle='aks'`` und einer der Arten in ``ARTEN`` – **nie** „versorgt“:
Absperrkette, Schema und Zählerbereiche bleiben davon unberührt. Von Hand angelegte gehen vor, gelöschte
kommen nicht wieder (``verknuepfung_ausnahmen``). Abgeglichen wird nach jedem AKS-Import und mit den
Verknüpfungen aus dem Netz (``fluss.abgleich_jetzt``).
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass

from . import db
from .cad.aks import aus_kennzeichnung, stufen
from .jobs import plan_ordner

log = logging.getLogger("gebaeudenavigator.zusammenhaenge")

QUELLE = "aks"
ERSTELLER = "Kennzeichnung (AKS)"
REGELT, UEBERWACHT, SCHALTET, VERSTELLT, BEGRENZT, MISST, GRUPPE = (
    "regelt", "ueberwacht", "schaltet_ab", "verstellt", "begrenzt", "misst", "gruppe")
ARTEN = (REGELT, UEBERWACHT, SCHALTET, VERSTELLT, BEGRENZT, MISST, GRUPPE)

STAPEL_DX, STAPEL_DY = 0.06, 0.20     # m: Etiketten eines Stapels (gleiche Flucht, Zeilenabstand 0,15 m)
MAX_STAPEL = 20                       # mehr Etiketten übereinander sind eine Liste, keine Gruppe

#: Vorsatz im Grund, wenn der Plan es nur nahelegt (die Karte zeigt dann „vermutlich“)
VERMUTLICH = "vermutlich: "
MIN_ZONE = 100              # Zonennummern sind dreistellig; 001 steht überall und begründet keine Zone

#: Verbraucher, auf die ein Regelventil wirkt
_VERBRAUCHER = ("KUD", "UKG", "UFK", "HZK", "ERH", "KUH")
#: … mit Heiz- und Kühlventil aus verschiedenen Anlagen
_HEIZEN_KUEHLEN = frozenset({"UFK", "UKG"})
#: (Kürzel, Ziele, Art): es gilt das erste Ziel-Kürzel, das es gibt (Frequenzumformer → Ventilator, sonst Pumpe)
_REGELN: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("RGV", _VERBRAUCHER, REGELT),
    ("FQU", ("VEN", "PUM"), REGELT),
    ("RPS", ("VEN", "PUM"), SCHALTET),
    ("FTF", ("KUD",), UEBERWACHT),
    ("FSW", ("ERH",), UEBERWACHT),
    ("STM", ("RGV", "JSK"), VERSTELLT),
    ("VLB", ("UKG", "UFK"), BEGRENZT),
    ("TPF", ("RBG",), GRUPPE),
    ("SMF", ("PUM", "RGV"), GRUPPE),
    ("PUM", ("RGV",), GRUPPE),
    ("JSK", ("VEN",), GRUPPE),
)
#: Druckwächter: Filter- oder Ventilatorüberwachung – tragen beide die Nummer, bleibt es offen
_REGEL_OFFEN = ("DWS", ("FIL", "VEN"), UEBERWACHT)
#: nur im Etiketten-Stapel (ohne gleiche Nummer zu unsicher)
_REGELN_STAPEL = (
    ("RBG", ("RGV", "VVS"), REGELT),
    ("WMZ", (*_VERBRAUCHER, "WMT", "VEN"), MISST),
    ("KMZ", (*_VERBRAUCHER, "WMT"), MISST),
)
#: Hauptbauteil eines Stapels: daran hängen die Mitglieder, für die keine Regel gilt
_HAUPT = ("VEN", "ERH", "KUH", "KUD", "UKG", "UFK", "HZK", "WMT", "VET", "RKA", "PUM", "RGV", "RBG", "VVS")
_ZONE_ZIELE = ("RGV", "VVS")
_ZONE_REGLER = "EZR"
MAX_REGLER_RAUM = 3
#: Register eines Lüftungsgeräts (Teilanlage der Zuluft): Nummer → Kürzel
_REGISTER = {1: "ERH", 2: "KUH", 3: "WMT"}
_REGISTER_ART = {"RGV": REGELT, "WMZ": MISST, "KMZ": MISST, "PUM": GRUPPE, "SMF": GRUPPE}
_ZULUFT = "ZUA"


@dataclass(frozen=True)
class Teil:
    """Ein Bauteil mit dreistufiger AKS."""
    id: int
    kennung: str
    anlage: str         # erste Stufe (WVA901)
    teilanlage: str     # erste + zweite Stufe
    tei: str            # zweite Stufe (HZF001)
    kom: str            # Kürzel der Komponente (RGV)
    nr: int | None      # Nummer der Komponente, GA-Zählung 7xx auf 0xx gebracht
    raum: str           # Raum in Vergleichsform
    raum_basis: str     # … ohne Buchstaben am Ende (114a → 114)


def komponenten_nr(text: str) -> int | None:
    """„007“ → 7, „707“ (GA-Pläne) → 7, „34K“ → 34, Sondernummern → None."""
    m = re.fullmatch(r"(\d{3})|(\d{2})[A-Z]", text or "")
    if not m:
        return None
    n = int(m.group(1) or m.group(2))
    return n - 700 if 700 < n < 800 else n


def _raum(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").casefold())


def _basis(raum: str) -> str:
    return re.sub(r"(?<=\d)[a-z]$", "", raum)


def teil(bid: int, kennung: str, raum: str) -> Teil | None:
    st = stufen(kennung)
    if len(st) != 3:
        return None
    r = _raum(raum)
    return Teil(bid, kennung, st[0], st[0] + st[1], st[1], st[2][:3], komponenten_nr(st[2][3:]), r, _basis(r))


# ---------------------------------------------------------------------------
# Etiketten-Stapel aus den Plänen
# ---------------------------------------------------------------------------

def stapel(etiketten: list[tuple[float, float, str]], dx: float = STAPEL_DX, dy: float = STAPEL_DY) -> list[list[str]]:
    """[(x, y, AKS)] in m → AKS je Stapel (oben zuerst, ohne Doppelte), nur Stapel ab zwei AKS."""
    l = sorted(etiketten)
    eltern = list(range(len(l)))

    def f(i: int) -> int:
        while eltern[i] != i:
            eltern[i] = eltern[eltern[i]]
            i = eltern[i]
        return i

    for i, (x, y, _) in enumerate(l):
        for j in range(i + 1, len(l)):
            if l[j][0] - x > dx:
                break
            if abs(l[j][1] - y) <= dy:
                eltern[f(i)] = f(j)
    gruppen: dict[int, list] = defaultdict(list)
    for i, e in enumerate(l):
        gruppen[f(i)].append(e)
    out = []
    for g in gruppen.values():
        aks = list(dict.fromkeys(a for _, _, a in sorted(g, key=lambda e: -e[1])))
        if len(aks) > 1:
            out.append(aks)
    return out


_stapel_speicher: dict[str, tuple[tuple, list[list[str]]]] = {}


def _plan_stapel(pfad, faktor: float) -> list[list[str]]:
    """Stapel eines Plans (zwischengespeichert, bis sich ``aks.json`` ändert)."""
    try:
        s = pfad.stat()
    except OSError:
        return []
    schl = (s.st_mtime_ns, s.st_size, faktor)
    alt = _stapel_speicher.get(str(pfad))
    if alt and alt[0] == schl:
        return alt[1]
    liste = []
    for k in json.loads(pfad.read_text(encoding="utf-8")).get("kennzeichnungen", []):
        aks, _ = aus_kennzeichnung(k["a"])
        if aks:
            liste.append((float(k["x"]) * faktor, float(k["y"]) * faktor, aks))
    erg = stapel(liste)
    _stapel_speicher[str(pfad)] = (schl, erg)
    return erg


def plan_stapel(conn: sqlite3.Connection, gebaeude_id: int) -> list[list[str]]:
    out = []
    for p in conn.execute(
        "SELECT p.id, p.einheit_faktor FROM plaene p JOIN geschosse g ON g.id = p.geschoss_id WHERE g.gebaeude_id=? "
        "AND p.aktiv=1 AND p.status='fertig' AND p.art NOT IN ('architektur', 'deckenspiegel') ORDER BY p.id",
        (gebaeude_id,),
    ).fetchall():
        try:
            out += _plan_stapel(plan_ordner(p["id"]) / "aks.json", p["einheit_faktor"] or 1.0)
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("Kennzeichnungen von Plan %s nicht lesbar", p["id"], exc_info=True)
    return out


# ---------------------------------------------------------------------------
# Regeln
# ---------------------------------------------------------------------------

class Sammler:
    """Gefundene Zusammenhänge; je Paar der erste Grund, keine Gruppe neben einer echten Beziehung."""

    def __init__(self):
        self.paare: dict[tuple[int, int, str], str] = {}
        self._verbunden: set[frozenset[int]] = set()

    def dazu(self, von: Teil, zu: Teil, art: str, grund: str) -> None:
        if von.id == zu.id or frozenset((von.id, zu.id)) in self._verbunden:
            return
        self._verbunden.add(frozenset((von.id, zu.id)))
        self.paare[(von.id, zu.id, art)] = grund


def _im_stapel(gruppe: list[Teil], s: Sammler) -> None:
    je: dict[str, list[Teil]] = defaultdict(list)
    for t in gruppe:
        je[t.kom].append(t)
    if len(je) < 2:
        return                  # nur gleichartige Nachbarn (zwei Brandschutzklappen): kein Zusammenhang
    grund = "Etiketten im Plan beieinander"
    mit_bezug: set[int] = set()
    for kom, ziele, art in (*_REGELN, *_REGELN_STAPEL):
        for a in je.get(kom, ()):
            for k in ziele:
                kand = je.get(k, [])
                if a.tei.startswith(_ZULUFT) and a.nr in (1, 2) and k in ("ERH", "KUH") and _REGISTER[a.nr] != k:
                    continue                             # Zuluftgerät: Ventil 002 gehört nicht zum Erhitzer
                if not kand:
                    continue
                treffer = [b for b in kand if b.teilanlage == a.teilanlage and b.nr is not None and b.nr == a.nr]
                if not treffer and kom in ("RBG", "TPF"):
                    treffer = kand                       # Raumbediengerät: alle Ventile des Raums
                if not treffer and len(kand) == 1 and (
                        art in (GRUPPE, MISST) or a.anlage == kand[0].anlage or k in _HEIZEN_KUEHLEN):
                    treffer = kand
                for b in treffer:
                    s.dazu(a, b, art, grund)
                    mit_bezug |= {a.id, b.id}
                if treffer:
                    break
    haupt = next((je[k][0] for k in _HAUPT if k in je), None)
    if haupt is None:
        return
    for t in gruppe:
        if t.id not in mit_bezug and t.kom != haupt.kom:
            s.dazu(t, haupt, GRUPPE, grund)


def finde(teile: list[Teil], stapel_aks: list[list[str]]) -> dict[tuple[int, int, str], str]:
    """{(von, zu, Art): Grund} – reine Rechnung ohne Datenbank."""
    s = Sammler()
    nach_kennung = {t.kennung: t for t in teile}
    for aks in stapel_aks:
        gruppe = [nach_kennung[a] for a in aks if a in nach_kennung]
        if 2 <= len(gruppe) <= MAX_STAPEL:
            _im_stapel(gruppe, s)

    # gleiche Teilanlage, gleiche Nummer, gleicher Raum
    je: dict[tuple, dict[str, list[Teil]]] = defaultdict(lambda: defaultdict(list))
    for t in teile:
        if t.nr is not None and t.raum:
            je[(t.teilanlage, t.nr, t.raum_basis)][t.kom].append(t)
    for (_, nr, _), koms in je.items():
        for kom, ziele, art in _REGELN:
            for a in koms.get(kom, ()):
                if a.tei.startswith(_ZULUFT) and kom == "RGV":
                    continue        # Zuluftgerät: die Nummer ist das Register (001 Erhitzer, 002 Kühler)
                for b in next((koms[k] for k in ziele if k in koms), ()):
                    s.dazu(a, b, art, f"gleiche Nummer {nr:03d} in {a.teilanlage}")
        kom, ziele, art = _REGEL_OFFEN
        arten = [k for k in ziele if k in koms]
        for a in koms.get(kom, ()):
            for b in (b for k in arten for b in koms[k]):
                s.dazu(a, b, art, (VERMUTLICH + "Filter oder Ventilator, " if len(arten) > 1 else "")
                       + f"gleiche Nummer {nr:03d} in {a.teilanlage}")

    # Register eines Lüftungsgeräts
    register: dict[tuple[str, str, str], list[Teil]] = defaultdict(list)
    for t in teile:
        if t.kom in _REGISTER.values() and t.raum:
            register[(t.anlage, t.raum_basis, t.kom)].append(t)
    for t in teile:
        z = _REGISTER.get(t.nr or 0)
        if t.kom not in _REGISTER_ART or z is None or not t.tei.startswith(_ZULUFT) or not t.raum:
            continue
        kand = [k for k in register.get((t.anlage, t.raum_basis, z), [])
                if z == "WMT" or k.teilanlage == t.teilanlage]       # Kreislaufverbund: eigene Teilanlage (WRG)
        if kand:
            s.dazu(t, min(kand, key=lambda k: (k.nr or 999, k.kennung)), _REGISTER_ART[t.kom],
                   f"Register {t.nr:03d} in {t.teilanlage}")

    # Zone der Einzelraumregelung, danach – als Vermutung – der Raum
    regler = [t for t in teile if t.kom == "RBG" and t.raum]
    rbg_ids = {t.id for t in regler}
    geregelt = {zu for (von, zu, art) in s.paare if art == REGELT and von in rbg_ids}
    zone: dict[tuple[str, str], list[Teil]] = defaultdict(list)
    im_raum: dict[str, list[Teil]] = defaultdict(list)
    for r in regler:
        im_raum[r.raum].append(r)
        if r.tei.startswith(_ZONE_REGLER) and r.tei[3:].isdigit() and int(r.tei[3:]) >= MIN_ZONE:
            zone[(r.tei[3:], r.raum_basis)].append(r)
    for t in teile:
        if t.kom not in _ZONE_ZIELE or not t.raum or t.id in geregelt:
            continue                # geregelt: schon über den Etiketten-Stapel zugeordnet
        kand = zone.get((t.tei[3:], t.raum_basis), [])
        for r in [x for x in kand if x.raum == t.raum] or kand:
            s.dazu(r, t, REGELT, f"Zone {t.tei[3:]}")
        if kand:
            continue
        kand = im_raum.get(t.raum, [])
        if 1 <= len(kand) <= MAX_REGLER_RAUM and len({x.teilanlage for x in kand}) == 1:
            for r in kand:
                s.dazu(r, t, REGELT, VERMUTLICH + ("einziges Raumbediengerät im Raum" if len(kand) == 1
                                                   else f"eines von {len(kand)} Raumbediengeräten im Raum"))
    return s.paare


# ---------------------------------------------------------------------------
# Abgleich mit der Datenbank
# ---------------------------------------------------------------------------

def abgleichen(conn: sqlite3.Connection, gebaeude_id: int) -> dict:
    """Automatische Zusammenhänge an den aktuellen Stand anpassen (in der Verbindung des Aufrufers)."""
    teile = [t for r in conn.execute(
        "SELECT id, kennung, raum FROM bauteile WHERE gebaeude_id=? AND status<>'entfernt' ORDER BY id", (gebaeude_id,))
        if (t := teil(r["id"], r["kennung"], r["raum"])) is not None]
    soll = finde(teile, plan_stapel(conn, gebaeude_id)) if teile else {}
    ist, hand, versorgt = {}, set(), set()
    for r in conn.execute(
        "SELECT v.id, v.von_id, v.zu_id, v.art, v.notiz, v.quelle FROM verknuepfungen v "
        "JOIN bauteile a ON a.id = v.von_id WHERE a.gebaeude_id=?", (gebaeude_id,),
    ):
        if r["art"] == "versorgt":
            versorgt.add(frozenset((r["von_id"], r["zu_id"])))
        elif r["quelle"] == QUELLE:
            ist[(r["von_id"], r["zu_id"], r["art"])] = r
        elif not r["quelle"]:
            hand.add(frozenset((r["von_id"], r["zu_id"])))      # Hand geht vor, egal welche Art und Richtung
    aus = {(r["von_id"], r["zu_id"]) for r in conn.execute(
        "SELECT x.von_id, x.zu_id FROM verknuepfung_ausnahmen x JOIN bauteile a ON a.id = x.von_id "
        "WHERE x.art<>'versorgt' AND a.gebaeude_id=?", (gebaeude_id,))}
    # „gehört zusammen“ sagt nichts Neues, wo das Netz die beiden schon verbindet
    soll = {k: g for k, g in soll.items() if k[:2] not in aus and frozenset(k[:2]) not in hand
            and not (k[2] == GRUPPE and frozenset(k[:2]) in versorgt)}
    weg = [r["id"] for k, r in ist.items() if k not in soll]
    conn.executemany("DELETE FROM verknuepfungen WHERE id=?", [(i,) for i in weg])
    zeit = db.jetzt()
    neu = [(von, zu, art, g, ERSTELLER, zeit, QUELLE) for (von, zu, art), g in soll.items() if (von, zu, art) not in ist]
    conn.executemany("INSERT INTO verknuepfungen (von_id, zu_id, art, notiz, erstellt_von, erstellt_am, quelle) "
                     "VALUES (?,?,?,?,?,?,?)", neu)
    conn.executemany("UPDATE verknuepfungen SET notiz=? WHERE id=?",
                     [(soll[k], r["id"]) for k, r in ist.items() if k in soll and r["notiz"] != soll[k]])
    erg = {"zeit": zeit, "anzahl": len(soll), "neu": len(neu), "entfernt": len(weg),
           "bauteile": len({i for k in soll for i in k[:2]}), "arten": dict(Counter(k[2] for k in soll))}
    conn.execute("INSERT OR REPLACE INTO einstellungen (schluessel, wert) VALUES (?, ?)",
                 (f"zusammenhaenge:{gebaeude_id}", json.dumps(erg)))
    return erg


def zusammenfassung(conn: sqlite3.Connection, gebaeude_id: int) -> dict | None:
    row = conn.execute("SELECT wert FROM einstellungen WHERE schluessel=?", (f"zusammenhaenge:{gebaeude_id}",)).fetchone()
    return json.loads(row["wert"]) if row else None
