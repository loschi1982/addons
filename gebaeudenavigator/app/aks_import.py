"""AKS-Import: Anlagen und Bauteile aus den TGA-Plänen eines Gebäudes übernehmen.

Quelle sind die aktiven, umgewandelten TGA-Pläne (alle Arten außer Architektur) mit
``aks.json`` (siehe ``cad/aks.py``). Ablauf je AKS, z. B. ``WSA001KWL002KWZ003``:

- ``WSA001`` -> Anlage „WSA001 Wasseranlage“ (Name aus dem Katalog), ``anlagen.aks``
- ``WSA001KWL002`` -> Teilanlage „KWL002 Kaltwasserleitung“ darunter
- dreistufige AKS -> Bauteil mit **Kennung = AKS**, Typ nach Komponenten-Kürzel,
  Lage aus dem Datenblock (sonst aus der Kennzeichnung), Raum aus dem AKS-Ort
- zweistufige AKS mit Datenblock (oder Komponenten-Kürzel auf Teilanlagen-Stufe,
  z. B. ``WSA001DLE001``) -> ebenfalls Bauteil
- Kennzeichnungen nur auf Anlagen-/Teilanlagen-Stufe -> Ort in der Beschreibung
- Komponenten nur als Kennzeichnung (kein Datenblock, Etikett neben dem Bauteil): Zähler aufs
  Zählersymbol (Datenblock ohne AKS), Lüftungsbauteile (BSK, Klappen, Ventilatoren …) aufs
  nächste CATS-Objekt passender Klasse aus ``netz.npz`` – mit dessen Höhe
- Verteiler (Starkstrom, Teilanlage „…verteil…“ wie ``NSI001UNV001``) stehen im Plan nur zweistufig,
  sind aber ein Schrank -> Bauteil; Name und Zuleitung aus der Beschriftung daneben („03-B1S SV-Allg.
  Zul. aus 02-B1S-HV“ -> Felder „Verteiler“, „Einspeisung von“; daraus macht ``fluss.abgleichen``
  die „versorgt“-Verknüpfungen). Beschriftete Verteiler ohne AKS werden ebenfalls Bauteile.
- GA-Schaltschränke (Teilanlage „Schaltschrank“ einer GA-Anlage, KG 48x, wie ``LST901SSS001``) ebenso:
  zweistufig, aber ein Schrank -> Bauteil (Typ „Schaltschrank“), auch mit Komponenten darunter
- GA-Komponenten und -Schränke nur als Kennzeichnung: Lage des passenden Symbols daneben, das als
  Plan-Objekt (``geraete``, GA-Ebene) vorliegt – Raumbediengerät aufs Einzelraumregler-Symbol,
  Schrank aufs Schaltschrank-Symbol (dessen Layer verrät den Funktionserhalt E30/E90)

Armaturen **ohne** AKS (Datenblöcke ohne STLBNUM) werden nur für die gewählten
Produkte übernommen, Kennung ``<Kürzel>-0001`` fortlaufend, Herkunft in
``bauteile.quelle = plan:<geschoss_id>:<handle>``.

Erneuter Import ändert **keine Lage** und keine Angaben, die man von Hand pflegt
(Name, Typ, Anlage, Zugang …) – nur die Plan-Felder (Ort, Produkt, DN, Fabrikat, Typ).
Die Vorschau führt denselben Code aus und rollt danach zurück.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

import numpy as np

from . import db, gewerke, kennung
from .cad.aks import aus_kennzeichnung, aus_stlb, etage_von_geschoss, normgerecht, ort_schluessel, stufen
from .cad.geometrie_format import Transformation, lade_meta, lade_netz
from .cad.medien import glieder
from .hoehen import an_decke_vorschlag
from .jobs import plan_ordner

ZUGANG = "noch nicht erfasst (aus TGA-Plan übernommen)"
#: Vorauswahl der Armaturen ohne AKS (Rico: Absperrventile, Kugelhähne, Absperrklappen, Druckminderer)
VORSCHLAG = re.compile(r"absperr|kugelhahn|schieber|druckminder|^klappe", re.IGNORECASE)
_SCHIEBER = re.compile(r"absperr|kugelhahn|schieber|^klappe", re.IGNORECASE)
_ZAEHLER = {"KWZ": "Kaltwasser", "WWZ": "Warmwasser", "WMZ": "Wärme", "KMZ": "Kälte", "GAZ": "Gas",
            "ELZ": "Strom", "DFZ": "Durchfluss"}
#: Felder, die ein erneuter Import aktualisiert (alles andere pflegt man von Hand)
PLAN_FELDER = ("Ort (AKS)", "Produkt", "DN", "Fabrikat", "Typ", "FM-relevant", "Verteiler", "Einspeisung von",
               "Funktionserhalt")
#: Verteiler (Unterverteiler, NS-Hauptverteiler): Teilanlage einer Starkstromanlage (KG 44x), die ein
#: Schrank ist. Ohne Katalog über das Kürzel.
_VERTEILER_TEIL = re.compile(r"verteil", re.IGNORECASE)
_VERTEILER_KUERZEL = frozenset({"UNV", "NHV"})
#: Verteiler-Name in der Beschriftung: Etage-Kennung[-Zusatz] (03-B1S, U1-B1A-HV, UV-03-B1A). Danach
#: Leerzeichen/Zeilenende – außer „02-B1S-HV-Allgemein“ (→ 02-B1S-HV), „05-C2S-SV-Saal“ (Beschreibung
#: mit Bindestrich, → 05-C2S) und „02-X1A HV AV-Büro“ (→ 02-X1A-HV).
_VNAME = (r"((?:\d{2}|[A-Z]\d|EG|DA|DG)-[A-Z]{1,3}\d{1,3}[A-Z]?"
          r"(?:-HV(?=-[^\W\d_]{5})|-[A-Z]{2,4}(?![\w-])| HV(?![\w-])|(?![\w-])|(?=-(?:[ADS]V|SIBE)-[^\W\d_])))")
_VERTEILER_NAME = re.compile(rf"^\s*(?:UV[- ]?)?{_VNAME}", re.IGNORECASE)
_ZULEITUNG = re.compile(rf"\bZul(?:eitung)?\.?\s*(?:E\s?\d{{2,3}}\s*)?(?:aus|von)\s+(?:UV[- ]?)?{_VNAME}", re.IGNORECASE)
_ANZEIGE_ENDE = re.compile(r"\s*(?:\bZul|\bHxB|\bBxH|\bversorgt\b|\bOK\s*=).*$", re.IGNORECASE)
#: Beschriftungen von Strom-Verteilern (nicht Daten-/Antennen-/BSK-Verteiler); Hauptverteiler stehen
#: teils nur auf einem Schaltanlagen-Layer
_STROM_VERTEILER_LAYER = re.compile(r"(?:unter|haupt)verteil|nshv|schaltanlage|sicherheitsbel", re.IGNORECASE)
VERTEILER_TEXT_M = (3.0, 10.0)   # Beschriftung so weit vom Verteiler; zweiter Durchgang weiter (mit Warnung)


def _vname(m: re.Match | None) -> str | None:
    return re.sub(r"\s+", "-", m.group(1).upper()) if m else None


def verteiler_name(text: str) -> str | None:
    return _vname(_VERTEILER_NAME.match(text or ""))


def verteiler_schluessel(name: str | None) -> str:
    """Vergleichsform eines Verteiler-Namens (``UV-03-B1A`` = ``03-b1a``, ``02-X1A HV`` = ``02-X1A-HV``)."""
    return re.sub(r"\s*-\s*|\s+", "-", re.sub(r"^UV[-\s]+", "", (name or "").strip().upper()))


def zuleitung(text: str) -> str | None:
    return _vname(_ZULEITUNG.search(text or ""))


def anzeige(text: str) -> str:
    """Kurzname aus der Beschriftung (bis „Zul.“ bzw. zu den Maßen): „03-B1S SV-Allg.“."""
    return " ".join(_ANZEIGE_ENDE.sub("", text or "").split())[:80].rstrip(" :;,")
_TYP_FELDER = ["Produkt", "DN", "Fabrikat", "Typ"]
_KG_FARBE = {  # erste zwei Ziffern der Kostengruppe -> Farbe neuer Anlagen/Typen (Gewerk: gewerke.aus_kg)
    "41": "#1f6fb4", "42": "#c0392b", "43": "#0f7c8c", "44": "#b8860b", "45": "#6d4c41", "46": "#5f6368",
    "47": "#2a8a2a", "48": "#6a3fa0",
}
MAX_WARNUNGEN = 300
RAUM_RADIUS_M = 12.0
GLEICHE_STELLE_M = 0.02     # Armatur ohne Handle-Treffer: gleiche Stelle = gleiches Bauteil
MEHRFACH_M = 5.0            # gleiche AKS weiter auseinander -> Warnung
RAND_M = 15.0               # Plausibilität: Lage höchstens so weit außerhalb des Grundrisses
ZAEHLER_SYMBOL_M = 5.0      # Zähler nur als Kennzeichnung: Zählersymbol höchstens so weit daneben
_ZAEHLER_PRODUKT = re.compile(r"z(?:ä|ae)hler", re.IGNORECASE)
_MENGENZAEHLER = re.compile(r"mengenz(?:ä|ae)hler", re.IGNORECASE)
#: Komponenten, die im Plan nur als Kennzeichnung stehen (EPH-Lüftung: kein einziger Datenblock,
#: Etikett meist 0,5–1 m, selten 2 m neben dem Bauteil) -> CATS-Klasse des Bauteils im Plan
KENNZ_KLASSE: dict[str, re.Pattern] = {
    "BSK": re.compile(r"BRANDSCHUTZKLAPPE|RUNDBSK|FIRESMOKEPROTECTION|FIREDAMPER", re.I),
    "ERK": re.compile(r"SMOKEPROTECTIONVALVE|SMOKEDAMPER|ENTRAUCHUNGSKLAPPE", re.I),
    "JSK": re.compile(r"JALOUSIEKLAPPE", re.I),
    "VEN": re.compile(r"FAN|VENTILATOR", re.I),
    "VVS": re.compile(r"VARVFC|NETVVF|VOLUMENSTROMREGLER", re.I),
    "FIL": re.compile(r"FILTER", re.I),
    "ERH": re.compile(r"ERHITZER|HEATER", re.I),
    "KUH": re.compile(r"COOLER|K(?:UE|Ü)HLER", re.I),
}
KENNZ_BAUTEIL_M = 2.5       # Etikett höchstens so weit vom Bauteil (Draufsicht)
#: GA-Schaltschrank: Teilanlage einer GA-Anlage (KG 48x), die ein Schrank ist; ohne Katalog über das Kürzel
_SCHRANK_TEIL = re.compile(r"schaltschr", re.IGNORECASE)
_SCHRANK_KUERZEL = frozenset({"SSS"})
#: GA-Komponenten nur als Kennzeichnung (EPH: Etikett 0,5 m neben dem Raumgerät) -> Name des Plan-Objekts
#: (``cad.geraete.anzeige_name``) auf einer GA-Ebene; Komponenten an RLT-Geräten haben meist kein Symbol
SYMBOL_ART: dict[str, re.Pattern] = {
    "RBG": re.compile(r"einzelraumregler|raumbedien", re.I),
    "TPF": re.compile(r"^temperaturfühler", re.I),
    "TFF": re.compile(r"feuchtefühler", re.I),
    "FTF": re.compile(r"feuchtefühler", re.I),
    "LGF": re.compile(r"luftqualität", re.I),
    "TLG": re.compile(r"luftqualität", re.I),
    "TPW": re.compile(r"taupunkt", re.I),
    "DFU": re.compile(r"druckfühler", re.I),
    "MEL": re.compile(r"co-fühler|gas", re.I),
    "OSI": re.compile(r"warntransparent|signal", re.I),
    "HUP": re.compile(r"hupe", re.I),
    "LEK": re.compile(r"leckage", re.I),
    "RPS": re.compile(r"reparaturschalter", re.I),
    "FQU": re.compile(r"frequenz", re.I),
    "VEN": re.compile(r"ventilator", re.I),
}
_SCHRANK_SYMBOL = re.compile(r"schaltschrank", re.I)
SYMBOL_M = 1.5              # Etikett höchstens so weit vom GA-Symbol
SCHRANK_SYMBOL_M = 3.0      # … vom Schaltschrank-Symbol (EPH: Etikett 1–3 m neben dem Schrank)
_FUNKTIONSERHALT = re.compile(r"^E(30|60|90)$")
#: Höhe neuer Bauteile ohne Angabe (wie DB-Vorgabe); nur diese wird beim erneuten Import
#: durch die Höhe aus dem Plan ersetzt – nie eine von Hand gesetzte
STANDARD_Z = 1.0
HOEHE_BEREICH = (-3.0, 10.0)   # m über FFB; außerhalb gilt die Plan-Höhe als unplausibel


def _w(a: dict | None, k: str) -> str:
    v = ((a or {}).get(k) or "").strip()
    return "" if v in ("", "*", "-", "---") else v


def _kg_info(kg: str, name: str | None = None) -> tuple[str, str]:
    """(Gewerk-Schlüssel, Farbe) zur Kostengruppe; ``name`` (Anlage) trennt Kälte von Lüftung."""
    return gewerke.aus_kg(kg, name), _KG_FARBE.get((kg or "").strip()[:2], "#5f6368")


class Katalog:
    def __init__(self, conn):
        self.anlagen: dict[str, tuple[str, str]] = {}
        self.teil: dict[tuple[str, str], str] = {}
        self.kom: dict[tuple[str, str], tuple[str, int, str]] = {}
        self.teil_g: dict[str, str] = {}
        self.kom_g: dict[str, tuple[str, int, str]] = {}
        for r in conn.execute("SELECT art, anlage, kuerzel, name, kg, fm FROM aks_katalog ORDER BY id"):
            if r["art"] == "anlage":
                self.anlagen[r["kuerzel"]] = (r["name"], r["kg"])
            elif r["art"] == "teilanlage":
                self.teil[(r["anlage"], r["kuerzel"])] = r["name"]
                self.teil_g.setdefault(r["kuerzel"], r["name"])
            else:
                self.kom[(r["anlage"], r["kuerzel"])] = (r["name"], r["fm"], r["kg"])
                self.kom_g.setdefault(r["kuerzel"], (r["name"], r["fm"], r["kg"]))

    @property
    def leer(self) -> bool:
        return not self.anlagen

    def anlage(self, a: str) -> tuple[str, str] | None:
        return self.anlagen.get(a)

    def teilanlage(self, a: str, t: str) -> str | None:
        return self.teil.get((a, t)) or self.teil_g.get(t)

    def komponente(self, a: str, k: str) -> tuple[str, int, str] | None:
        return self.kom.get((a, k)) or self.kom_g.get(k)

    def ist_komponente_statt_teilanlage(self, a: str, t: str) -> bool:
        return self.teilanlage(a, t) is None and self.komponente(a, t) is not None


@dataclass
class Beschriftung:
    plan: dict
    x: float
    y: float
    h: str
    text: str
    layer: str
    name: str


@dataclass
class Fund:
    aks: str
    plan: dict
    x: float
    y: float
    h: str
    ort: str
    daten: dict | None       # Attribute des Datenblocks (None = nur Kennzeichnung)
    z: float | None = None   # Höhe über FFB in m aus dem Datenblock (None = keine)


def plan_hoehe(e: dict, faktor: float) -> float | None:
    """Höhe über FFB in m aus dem Einfügepunkt eines Datenblocks (EPH: mm, 0,05–3,5 m).
    0 heißt im Plan „nicht gesetzt“; Unplausibles fällt weg."""
    z = e.get("z")
    if not z:
        return None
    z = round(float(z) * faktor, 3)
    return z if HOEHE_BEREICH[0] <= z <= HOEHE_BEREICH[1] else None


class _Raeume:
    def __init__(self, conn, gebaeude_id: int):
        self.je_geschoss: dict[int, list[tuple[str, float, float]]] = defaultdict(list)
        self.ort: dict[tuple, str] = {}
        for r in conn.execute(
            "SELECT r.geschoss_id, r.nummer, r.x, r.y FROM raeume r JOIN geschosse g ON g.id = r.geschoss_id "
            "WHERE g.gebaeude_id=? ORDER BY r.id", (gebaeude_id,),
        ):
            self.je_geschoss[r["geschoss_id"]].append((r["nummer"], r["x"], r["y"]))
            k = ort_schluessel(r["nummer"])
            if k:
                self.ort.setdefault((r["geschoss_id"], k), r["nummer"])
                self.ort.setdefault((None, k), r["nummer"])

    def fuer_ort(self, geschoss_id: int, ort: str) -> str:
        k = ort_schluessel(ort)
        if not k:
            return ort
        return self.ort.get((geschoss_id, k)) or self.ort.get((None, k)) or ort

    def naechster(self, geschoss_id: int, x: float, y: float) -> str:
        best, d_best = "", RAUM_RADIUS_M
        for nummer, rx, ry in self.je_geschoss.get(geschoss_id, ()):
            d = math.hypot(rx - x, ry - y)
            if d < d_best:
                best, d_best = nummer, d
        return best


class Import:
    """Ein Lauf (Vorschau oder Import) für ein Gebäude."""

    def __init__(self, conn, gebaeude_id: int, produkte: list[str] | None, benutzer: str):
        self.conn = conn
        self.gid = gebaeude_id
        self.produkte_wahl = None if produkte is None else set(produkte)
        self.benutzer = benutzer
        self.jetzt = db.jetzt()
        self.warnungen: list[str] = []
        self.anzahl_warnungen = 0
        self._gewarnt: set = set()
        self._gezaehlt: set[str] = set()
        self.zahlen = {k: Counter() for k in ("anlagen", "teilanlagen", "bauteile", "armaturen", "verteiler")}
        self.typen_neu: list[str] = []
        self.hoehen = 0          # Bauteile, deren Höhe aus dem Plan kommt (neu oder nachgetragen)
        self.zaehler_symbol: dict[str, Fund] = {}   # AKS -> Lage des Zählersymbols daneben
        self.symbole_belegt: set[int] = set()       # Index in „ohne AKS“ – kein Armaturen-Bauteil
        self.am_bauteil: dict[str, Fund] = {}       # AKS -> Lage des CATS-Objekts neben dem Etikett
        self.am_symbol: dict[str, Fund] = {}        # AKS -> Lage des GA-Symbols (Plan-Objekt) neben dem Etikett
        self.schraenke: set[str] = set()            # AKS der GA-Schaltschränke (Bauteile)
        self.beschriftungen: list[Beschriftung] = []  # Verteiler-Beschriftungen (mit Namen)
        self.verteiler_text: dict[str, Beschriftung] = {}   # AKS -> Beschriftung daneben
        self.verteiler_belegt: set[int] = set()             # Index in ``beschriftungen``, schon zugeordnet
        self.produkte: Counter = Counter()
        self.plaene: list[dict] = []
        self.baum: dict[str, dict] = {}

    # --- Hilfen ------------------------------------------------------------

    def warne(self, text: str, schluessel=None) -> None:
        if schluessel is not None:
            if schluessel in self._gewarnt:
                return
            self._gewarnt.add(schluessel)
        self.anzahl_warnungen += 1
        if len(self.warnungen) < MAX_WARNUNGEN:
            self.warnungen.append(text)

    def _historie(self, bid: int, aktion: str, details: dict) -> None:
        self.conn.execute(
            "INSERT INTO historie (bauteil_id, benutzer, zeit, aktion, details) VALUES (?,?,?,?,?)",
            (bid, self.benutzer, self.jetzt, aktion, json.dumps(details, ensure_ascii=False)),
        )

    def _typ(self, schluessel: str, name: str, gewerk: str = "", symbol: str = "?", farbe: str = "#5f6368",
             felder: list[str] | None = None) -> int:
        if schluessel in self.typen:
            return self.typen[schluessel]
        sort = self.conn.execute("SELECT COALESCE(MAX(sortierung), 0) + 10 FROM bauteiltypen").fetchone()[0]
        cur = self.conn.execute(
            "INSERT INTO bauteiltypen (schluessel, name, gewerk, symbol, farbe, felder, sortierung, an_decke) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (schluessel, name[:60], gewerk, symbol[:4] or "?", farbe, json.dumps(felder or _TYP_FELDER, ensure_ascii=False), sort,
             int(an_decke_vorschlag(name))),
        )
        self.typen[schluessel] = cur.lastrowid
        self.typen_neu.append(name)
        return cur.lastrowid

    # --- Ablauf ------------------------------------------------------------

    def lauf(self) -> dict:
        conn = self.conn
        geb = conn.execute("SELECT * FROM gebaeude WHERE id=?", (self.gid,)).fetchone()
        if geb is None:
            raise LookupError("Gebäude nicht gefunden.")
        self.geb = geb
        self.kat = Katalog(conn)
        if self.kat.leer:
            self.warne("Kein AKS-Katalog geladen – Anlagen, Teilanlagen und Bauteile heißen nur nach ihren Kürzeln.")
        self.typen = {r["schluessel"]: r["id"] for r in conn.execute("SELECT id, schluessel FROM bauteiltypen")}
        self.raeume = _Raeume(conn, self.gid)
        self.anlagen_aks = {r["aks"]: r["id"] for r in conn.execute(
            "SELECT id, aks FROM anlagen WHERE gebaeude_id=? AND aks IS NOT NULL", (self.gid,))}

        funde, ohne_aks = self._lese_plaene()
        nach_aks: dict[str, list[Fund]] = defaultdict(list)
        for f in funde:
            nach_aks[f.aks].append(f)
        # Teilanlagen, unter denen im Plan Komponenten hängen (ZAE001LST026 ist dann Teilanlage, kein Bauteil)
        self.teil_praefixe = {t[0] + t[1] for t in map(stufen, nach_aks) if len(t) == 3}

        # Orte der Kennzeichnungen auf Anlagen-/Teilanlagen-Stufe -> Beschreibung
        self.orte: dict[str, list[str]] = defaultdict(list)
        for aks, liste in nach_aks.items():
            if len(stufen(aks)) < 3 and not any(f.daten for f in liste):
                for f in liste:
                    o = f"{f.plan['geschoss_kurz']} {f.ort}".strip()
                    if o not in self.orte[aks]:
                        self.orte[aks].append(o)

        self.zaehler_symbol = self._zaehler_symbole(nach_aks, ohne_aks)
        self.am_bauteil = self._kennz_am_bauteil(nach_aks)
        self.am_symbol = self._kennz_am_symbol(nach_aks)
        self.verteiler_text = self._verteiler_beschriftungen(nach_aks)
        for aks in sorted(nach_aks):
            self._aks(aks, nach_aks[aks])
        self._verteiler_ohne_aks()
        self._armaturen(ohne_aks)
        return self.bericht()

    def _lese_plaene(self) -> tuple[list[Fund], list[tuple[dict, dict, float, float]]]:
        conn = self.conn
        if self.geb["origin_x"] is None:
            raise ValueError("Für dieses Gebäude ist noch kein Plan umgewandelt.")
        ox, oy = self.geb["origin_x"], self.geb["origin_y"]
        rahmen = self.rahmen = self._grundrisse(ox, oy)
        funde: list[Fund] = []
        ohne: list[tuple[dict, dict, float, float]] = []
        for p in conn.execute(
            "SELECT p.*, g.kurz AS geschoss_kurz, g.sortierung AS geschoss_sort FROM plaene p "
            "JOIN geschosse g ON g.id = p.geschoss_id WHERE g.gebaeude_id=? AND p.aktiv=1 AND p.status='fertig' "
            "AND p.art NOT IN ('architektur', 'deckenspiegel') ORDER BY g.sortierung, p.id", (self.gid,),
        ):
            plan = dict(p)
            info = {"id": plan["id"], "dateiname": plan["dateiname"], "geschoss": plan["geschoss_kurz"],
                    "art": plan["art"], "kennzeichnungen": 0, "datenbloecke": 0, "uebersprungen": ""}
            self.plaene.append(info)
            pfad = plan_ordner(plan["id"]) / "aks.json"
            if not pfad.exists():
                meta = json.loads(plan["meta"] or "{}")
                if "aks" not in meta:
                    info["uebersprungen"] = "keine AKS-Daten – vor 0.6.0 umgewandelt? Dann „Neu umwandeln“"
                continue
            daten = json.loads(pfad.read_text(encoding="utf-8"))
            kennz, bloecke = daten.get("kennzeichnungen", []), daten.get("datenbloecke", [])
            info["kennzeichnungen"], info["datenbloecke"] = len(kennz), len(bloecke)
            alle = kennz + bloecke
            t = Transformation(plan["einheit_faktor"] or 1.0, plan["drehung_grad"], plan["versatz_x"],
                               plan["versatz_y"], ox, oy)
            texte = [b for b in daten.get("beschriftungen", []) if verteiler_name(b.get("t", ""))]
            if not alle:
                self._beschriftungen(plan, t, texte)
                continue
            xy = t.punkte(np.array([[e["x"], e["y"]] for e in alle], dtype=np.float64))
            r = rahmen.get(plan["geschoss_id"])
            if r is not None and len(alle) >= 5:
                innen = ((xy[:, 0] >= r[0] - RAND_M) & (xy[:, 0] <= r[2] + RAND_M)
                         & (xy[:, 1] >= r[1] - RAND_M) & (xy[:, 1] <= r[3] + RAND_M)).mean()
                if innen < 0.5:
                    info["uebersprungen"] = (f"nur {innen:.0%} der Kennzeichnungen liegen im Grundriss – "
                                             "Maßstab/Versatz im Layer-Dialog prüfen")
                    self.warne(f"{plan['geschoss_kurz']} {plan['dateiname']}: {info['uebersprungen']}.")
                    continue
            self._beschriftungen(plan, t, texte)
            unlesbar = 0
            for i, e in enumerate(alle):
                x, y = float(xy[i, 0]), float(xy[i, 1])
                if i < len(kennz):
                    aks, ort = aus_kennzeichnung(e["a"])
                    if not aks:
                        unlesbar += 1
                        continue
                    funde.append(Fund(aks, plan, x, y, e.get("h", ""), ort, None))
                else:
                    aks, ort = aus_stlb(e["a"].get("STLBNUM", ""))
                    if aks:
                        funde.append(Fund(aks, plan, x, y, e.get("h", ""), ort, e["a"],
                                          plan_hoehe(e, plan["einheit_faktor"] or 1.0)))
                    else:
                        ohne.append((plan, e, x, y))
            if unlesbar:
                self.warne(f"{plan['geschoss_kurz']}: {unlesbar} Kennzeichnungen ohne lesbare AKS übergangen.")
        return funde, ohne

    def _beschriftungen(self, plan: dict, t: Transformation, texte: list[dict]) -> None:
        if not texte:
            return
        xy = t.punkte(np.array([[b["x"], b["y"]] for b in texte], dtype=np.float64))
        for i, b in enumerate(texte):
            self.beschriftungen.append(Beschriftung(plan, float(xy[i, 0]), float(xy[i, 1]), b.get("h", ""),
                                                    b["t"], b.get("layer", ""), verteiler_name(b["t"])))
        info = self.plaene[-1]
        info["beschriftungen"] = info.get("beschriftungen", 0) + len(texte)

    def _grundrisse(self, ox: float, oy: float) -> dict[int, tuple[float, float, float, float]]:
        """Ausdehnung des aktiven Architekturplans je Geschoss in Gebäude-m."""
        erg = {}
        for p in self.conn.execute(
            "SELECT p.* FROM plaene p JOIN geschosse g ON g.id = p.geschoss_id WHERE g.gebaeude_id=? "
            "AND p.art='architektur' AND p.aktiv=1 AND p.status='fertig'", (self.gid,),
        ):
            try:
                bbox = lade_meta(plan_ordner(p["id"])).get("bbox")
            except (OSError, ValueError):
                continue
            if not bbox:
                continue
            t = Transformation(p["einheit_faktor"] or 1.0, p["drehung_grad"], p["versatz_x"], p["versatz_y"], ox, oy)
            ecken = t.punkte(np.array([[bbox[0], bbox[1]], [bbox[2], bbox[1]], [bbox[2], bbox[3]], [bbox[0], bbox[3]]]))
            erg[p["geschoss_id"]] = (*ecken.min(axis=0), *ecken.max(axis=0))
        return erg

    # --- Anlagen -----------------------------------------------------------

    def _anlage(self, aks: str, eltern_id: int | None, name: str, kg: str, art: str) -> int:
        if aks in self.anlagen_aks:
            if aks not in self._gezaehlt:
                self._gezaehlt.add(aks)
                self.zahlen[art]["vorhanden"] += 1
            return self.anlagen_aks[aks]
        gewerk, farbe = _kg_info(kg, name)
        if eltern_id is not None:   # Teilanlage: Farbe und Gewerk der Anlage („Kühler“ im RLT-Gerät bleibt Lüftung)
            gewerk, farbe = self.conn.execute("SELECT gewerk, farbe FROM anlagen WHERE id=?", (eltern_id,)).fetchone()
        orte = self.orte.get(aks, [])
        beschreibung = ("Kennzeichnung im Plan: " + ", ".join(orte[:20]) + (" …" if len(orte) > 20 else "")) if orte else ""
        sort = self.conn.execute(
            "SELECT COALESCE(MAX(sortierung) + 1, 0) FROM anlagen WHERE gebaeude_id=? AND eltern_id IS ?",
            (self.gid, eltern_id)).fetchone()[0]
        cur = self.conn.execute(
            "INSERT INTO anlagen (gebaeude_id, name, gewerk, farbe, beschreibung, eltern_id, sortierung, aks) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (self.gid, name[:80], gewerk, farbe, beschreibung, eltern_id, sort, aks),
        )
        self.anlagen_aks[aks] = cur.lastrowid
        self._gezaehlt.add(aks)
        self.zahlen[art]["neu"] += 1
        return cur.lastrowid

    def _anlagen_fuer(self, teile: list[str], bis: int) -> int:
        """Legt Anlage (und ggf. Teilanlage) an; gibt die ID der tiefsten an."""
        a_code = teile[0][:3]
        kat_a = self.kat.anlage(a_code)
        if kat_a is None and not self.kat.leer:
            self.warne(f"Anlagen-Kürzel {a_code} steht nicht im Katalog.", ("anl", a_code))
        kg = kat_a[1] if kat_a else ""
        name = f"{teile[0]} {kat_a[0]}".strip() if kat_a else teile[0]
        aid = self._anlage(teile[0], None, name, kg, "anlagen")
        if not normgerecht(teile[0]):
            self.warne(f"{teile[0]}: Nummer „{teile[0][3:]}“ entspricht nicht dem AKS-Schema "
                       "(drei Ziffern) – so übernommen.", ("nr", teile[0]))
        self._baum(teile[:1])
        if bis >= 2:
            t_code = teile[1][:3]
            t_name = self.kat.teilanlage(a_code, t_code)
            if t_name is None and not self.kat.leer:
                self.warne(f"Teilanlagen-Kürzel {a_code}/{t_code} steht nicht im Katalog.", ("tei", a_code, t_code))
            aid = self._anlage(teile[0] + teile[1], aid, f"{teile[1]} {t_name or ''}".strip(), kg, "teilanlagen")
            self._baum(teile[:2])
            if not normgerecht(teile[1]):
                self.warne(f"{teile[0]}{teile[1]}: Nummer „{teile[1][3:]}“ entspricht nicht dem AKS-Schema "
                           "(drei Ziffern) – so übernommen.", ("nr", teile[0] + teile[1]))
        return aid

    def _baum(self, teile: list[str], bauteil: bool = False) -> None:
        """Übersicht je Anlage für den Bericht."""
        e = self.baum.setdefault(teile[0], {"aks": teile[0], "teilanlagen": set(), "bauteile": 0})
        if len(teile) >= 2:
            e["teilanlagen"].add(teile[0] + teile[1])
        if bauteil:
            e["bauteile"] += 1

    # --- Bauteile mit AKS ----------------------------------------------------

    def _zaehler_symbole(self, nach_aks: dict[str, list[Fund]],
                         ohne: list[tuple[dict, dict, float, float]]) -> dict[str, Fund]:
        """Zähler, die im Plan nur als Kennzeichnung stehen (EPH-Heizung: WMZ/KMZ-Etikett 0,7–4 m
        neben dem Symbol, das Symbol selbst trägt keine AKS) → Lage und Daten des Zählersymbols
        (Datenblock ohne AKS, Produkt „…zähler“). Paare nach Abstand, je Symbol ein Zähler,
        gleicher Plan, Art passend (Wärme-/Kältemengenzähler ↔ WMZ/KMZ, sonst Wasserzähler …)."""
        symbole = [(i, plan, e, x, y) for i, (plan, e, x, y) in enumerate(ohne)
                   if _ZAEHLER_PRODUKT.search(_w(e["a"], "PRODUKT"))]
        if not symbole:
            return {}
        paare = []
        for aks, liste in nach_aks.items():
            t = stufen(aks)
            if len(t) != 3 or t[2][:3] not in _ZAEHLER or any(f.daten for f in liste):
                continue
            menge = t[2][:3] in ("WMZ", "KMZ")
            for j, f in enumerate(liste):
                for i, plan, e, x, y in symbole:
                    if plan["id"] != f.plan["id"] or bool(_MENGENZAEHLER.search(_w(e["a"], "PRODUKT"))) != menge:
                        continue
                    d = math.hypot(x - f.x, y - f.y)
                    if d <= ZAEHLER_SYMBOL_M:
                        paare.append((d, aks, i, j))
        out: dict[str, Fund] = {}
        for _, aks, i, j in sorted(paare):
            if aks in out or i in self.symbole_belegt:
                continue
            plan, e, x, y = ohne[i]
            out[aks] = Fund(aks, plan, x, y, e.get("h", ""), nach_aks[aks][j].ort, e["a"],
                            plan_hoehe(e, plan["einheit_faktor"] or 1.0))
            self.symbole_belegt.add(i)
        return out

    def _kennz_am_bauteil(self, nach_aks: dict[str, list[Fund]]) -> dict[str, Fund]:
        """Komponenten ohne Datenblock, deren Kürzel in ``KENNZ_KLASSE`` steht → Mitte und Höhe
        des nächsten CATS-Objekts passender Klasse im selben Plan (≤ ``KENNZ_BAUTEIL_M``).
        Paare global nach Abstand, je Objekt eine AKS. Ohne ``netz.npz`` bleibt das Etikett."""
        gesucht: dict[int, list[tuple[str, int, Fund]]] = defaultdict(list)
        for aks, liste in nach_aks.items():
            t = stufen(aks)
            if len(t) != 3 or t[2][:3] not in KENNZ_KLASSE or aks in self.zaehler_symbol or any(f.daten for f in liste):
                continue
            for j, f in enumerate(liste):
                gesucht[f.plan["id"]].append((aks, j, f))
        paare = []
        objekte: dict[int, tuple] = {}
        for pid, eintraege in gesucht.items():
            plan = eintraege[0][2].plan
            try:
                n = lade_netz(plan_ordner(pid))
            except (OSError, ValueError, KeyError):
                n = None
            if n is None or not len(n["start"]) > 1:
                continue
            p, st = n["punkte"], n["start"]
            ok = np.isfinite(p).all(axis=1)
            q = np.where(ok[:, None], p, 0.0)
            anz = np.add.reduceat(ok.astype(np.float64), st[:-1])
            mitte = np.add.reduceat(q, st[:-1], axis=0) / np.maximum(anz, 1)[:, None]
            klassen = [n["klassen"][k] if k >= 0 else "" for k in n["klasse_idx"]]
            t = Transformation(plan["einheit_faktor"] or 1.0, plan["drehung_grad"], plan["versatz_x"],
                               plan["versatz_y"], self.geb["origin_x"], self.geb["origin_y"])
            xy = t.punkte(mitte[:, :2])
            objekte[pid] = (xy, mitte[:, 2], klassen, plan)
            for aks, j, f in eintraege:
                muster = KENNZ_KLASSE[stufen(aks)[2][:3]]
                d = np.hypot(xy[:, 0] - f.x, xy[:, 1] - f.y)
                for i in np.flatnonzero((d <= KENNZ_BAUTEIL_M) & (anz > 0)):
                    if muster.search(klassen[i]):
                        paare.append((float(d[i]), aks, pid, int(i), j))
        out: dict[str, Fund] = {}
        belegt: set[tuple[int, int]] = set()
        for _, aks, pid, i, j in sorted(paare):
            if aks in out or (pid, i) in belegt:
                continue
            xy, z, klassen, plan = objekte[pid]
            out[aks] = Fund(aks, plan, float(xy[i, 0]), float(xy[i, 1]), nach_aks[aks][j].h, nach_aks[aks][j].ort,
                            {"KLASSE": klassen[i]}, plan_hoehe({"z": float(z[i])}, plan["einheit_faktor"] or 1.0))
            belegt.add((pid, i))
        return out

    def _kennz_am_symbol(self, nach_aks: dict[str, list[Fund]]) -> dict[str, Fund]:
        """GA: Komponenten (Kürzel in ``SYMBOL_ART``) und Schaltschränke ohne Datenblock → Lage des nächsten
        Plan-Objekts passender Art auf einer GA-Ebene im selben Plan (≤ ``SYMBOL_M`` bzw. ``SCHRANK_SYMBOL_M``).
        Paare global nach Abstand, je Symbol eine AKS. Der Fund trägt Name und Layer des Symbols."""
        gesucht: dict[int, list[tuple[str, int, Fund, re.Pattern, float]]] = defaultdict(list)
        for aks, liste in nach_aks.items():
            if aks in self.zaehler_symbol or aks in self.am_bauteil or any(f.daten for f in liste):
                continue
            t = stufen(aks)
            if len(t) == 3 and t[2][:3] in SYMBOL_ART:
                muster, grenze = SYMBOL_ART[t[2][:3]], SYMBOL_M
            elif len(t) == 2 and self._ist_schaltschrank(t[0][:3], t[1][:3]):
                muster, grenze = _SCHRANK_SYMBOL, SCHRANK_SYMBOL_M
            else:
                continue
            for j, f in enumerate(liste):
                gesucht[f.plan["id"]].append((aks, j, f, muster, grenze))
        if not gesucht:
            return {}
        symbole: dict[int, list] = defaultdict(list)
        for r in self.conn.execute(
            "SELECT g.id, g.plan_id, g.x, g.y, g.name, g.layer FROM geraete g JOIN geschosse s ON s.id = g.geschoss_id "
            "WHERE s.gebaeude_id=? AND g.ebene LIKE 'kg48%'", (self.gid,),
        ):
            if r["plan_id"] in gesucht:
                symbole[r["plan_id"]].append(r)
        paare = []
        for pid, eintraege in gesucht.items():
            for aks, j, f, muster, grenze in eintraege:
                for r in symbole.get(pid, ()):
                    d = math.hypot(r["x"] - f.x, r["y"] - f.y)
                    if d <= grenze and muster.search(r["name"]):
                        paare.append((d, aks, r["id"], j))
        rows = {r["id"]: r for liste in symbole.values() for r in liste}
        out: dict[str, Fund] = {}
        belegt: set[int] = set()
        for _, aks, sid, j in sorted(paare):
            if aks in out or sid in belegt:
                continue
            f, r = nach_aks[aks][j], rows[sid]
            out[aks] = Fund(aks, f.plan, float(r["x"]), float(r["y"]), f.h, f.ort,
                            {"SYMBOL": r["name"], "LAYER": r["layer"]})
            belegt.add(sid)
        return out

    def _ist_schaltschrank(self, a_code: str, t_code: str) -> bool:
        """Teilanlage, die ein GA-Schaltschrank ist (Katalog: Anlage KG 48x, Name „Schaltschrank…“)."""
        kat_a = self.kat.anlage(a_code)
        if kat_a is not None and kat_a[1] and not kat_a[1].startswith("48"):
            return False
        name = self.kat.teilanlage(a_code, t_code)
        return bool(_SCHRANK_TEIL.search(name)) if name else t_code in _SCHRANK_KUERZEL

    # --- Verteiler (Starkstrom) ----------------------------------------------

    def _ist_verteiler(self, a_code: str, t_code: str) -> bool:
        """Teilanlage, die ein Verteiler-Schrank ist (Katalog: Starkstromanlage, Name „…verteil…“)."""
        kat_a = self.kat.anlage(a_code)
        if kat_a is not None and kat_a[1] and not kat_a[1].startswith("44"):
            return False
        name = self.kat.teilanlage(a_code, t_code)
        return bool(_VERTEILER_TEIL.search(name)) if name else t_code in _VERTEILER_KUERZEL

    def _verteiler_beschriftungen(self, nach_aks: dict[str, list[Fund]]) -> dict[str, Beschriftung]:
        """Verteiler-AKS ↔ Beschriftung daneben (gleicher Plan): Paare global nach Abstand, je
        Beschriftung und AKS einmal; zweiter Durchgang mit größerem Abstand meldet eine Warnung."""
        kandidaten = {aks: liste for aks, liste in nach_aks.items()
                      if len(st := stufen(aks)) == 2 and self._ist_verteiler(st[0][:3], st[1][:3])}
        paare = []
        for aks, liste in kandidaten.items():
            for j, b in enumerate(self.beschriftungen):
                d = min((math.hypot(f.x - b.x, f.y - b.y) for f in liste if f.plan["id"] == b.plan["id"]),
                        default=None)
                if d is not None and d <= VERTEILER_TEXT_M[-1]:
                    paare.append((d, aks, j))
        erg: dict[str, Beschriftung] = {}
        belegt: set[int] = set()
        for grenze in VERTEILER_TEXT_M:
            for d, aks, j in sorted(paare):
                if d > grenze or aks in erg or j in belegt:
                    continue
                erg[aks], b = self.beschriftungen[j], self.beschriftungen[j]
                belegt.add(j)
                if d > VERTEILER_TEXT_M[0]:
                    self.warne(f"{aks}: Beschriftung „{anzeige(b.text)}“ steht {d:.1f} m daneben – "
                               "als Name übernommen, bitte prüfen.")
        self.verteiler_belegt = belegt
        return erg

    def _verteiler_felder(self, b: Beschriftung | None) -> dict:
        if b is None:
            return {}
        felder = {"Verteiler": b.name, "Einspeisung von": zuleitung(b.text) or ""}
        return {k: v for k, v in felder.items() if v}

    def _verteiler_typ(self, name: str, haupt: bool) -> int:
        if haupt:
            return self._typ("hv", "Hauptverteilung", "elt", "HV", "#7f1d1d", ["Einspeisung von"])
        return self._typ("uv", "Unterverteilung", "elt", "UV", "#c62828", ["Einspeisung von", "Absicherung"])

    def _verteiler_ohne_aks(self) -> None:
        """Beschriftete Strom-Verteiler ohne AKS (EPH: Hotel-/Gastro-UV) -> Bauteile, je Name einmal.
        Wiedererkennen über ``quelle`` (Handle der Beschriftung), sonst über den Namen im Geschoss."""
        rest = [b for j, b in enumerate(self.beschriftungen)
                if j not in self.verteiler_belegt and _STROM_VERTEILER_LAYER.search(b.layer)]
        if not rest:
            return
        vergeben: set[str] = set()
        aus_plan: dict[tuple[int, str], dict] = {}
        quellen: dict[str, dict] = {}
        for r in self.conn.execute("SELECT * FROM bauteile WHERE gebaeude_id=?", (self.gid,)):
            name = verteiler_schluessel(json.loads(r["felder"] or "{}").get("Verteiler"))
            if (r["quelle"] or "").startswith("plan:"):
                quellen[r["quelle"]] = dict(r)
                if name:
                    aus_plan[(r["geschoss_id"], name)] = dict(r)
            elif name:
                vergeben.add(name)
        gesehen: set[str] = set()
        for b in sorted(rest, key=lambda b: (b.plan["geschoss_sort"], -len(b.text))):
            schluessel = verteiler_schluessel(b.name)
            soll = etage_von_geschoss(b.plan["geschoss_kurz"])
            etage = schluessel.split("-", 1)[0]
            if schluessel in gesehen or (soll and etage != soll and not (soll == "00" and etage == "EG")):
                continue            # schon da bzw. Beschriftung eines anderen Geschosses
            gesehen.add(schluessel)
            quelle = f"plan:{b.plan['geschoss_id']}:{b.h or f'@{b.x:.2f},{b.y:.2f}'}"
            alt = quellen.get(quelle) or aus_plan.get((b.plan["geschoss_id"], schluessel))
            felder = self._verteiler_felder(b)
            if alt is not None:
                if alt["quelle"] != quelle:
                    self.conn.execute("UPDATE bauteile SET quelle=? WHERE id=?", (quelle, alt["id"]))
                self._aktualisiere(alt, felder, "verteiler", b.plan)
                continue
            if schluessel in vergeben:
                continue
            typ_id = self._verteiler_typ(b.name, schluessel.endswith("-HV"))
            raum = self.raeume.naechster(b.plan["geschoss_id"], b.x, b.y)
            self._neu(kennung.naechste(self.conn, self.gid), anzeige(b.text) or b.name, typ_id, None, b.plan,
                      b.x, b.y, raum, felder, quelle, "verteiler")

    def _aks(self, aks: str, liste: list[Fund]) -> None:
        teile = stufen(aks)
        if not teile:
            return
        if aks in self.zaehler_symbol:
            liste = [self.zaehler_symbol[aks], *liste]
        elif aks in self.am_bauteil:
            liste = [self.am_bauteil[aks], *liste]
        elif aks in self.am_symbol:
            liste = [self.am_symbol[aks], *liste]
        a_code = teile[0][:3]
        mit_daten = [f for f in liste if f.daten]
        # Komponente auf Teilanlagen-Stufe (WSA001DLE001) – nur bei bekannter Anlage, sonst
        # greift der globale Rückfall auf fremde Bedeutungen (ZAE fehlt im Katalog, LST = Leistungsschalter)
        abweichung = (len(teile) == 2 and aks not in self.teil_praefixe and self.kat.anlage(a_code) is not None
                      and self.kat.ist_komponente_statt_teilanlage(a_code, teile[1][:3]))
        # Verteiler-Schrank – auch wenn Komponenten darunter hängen (GA: Leckage-Melder im UV)
        verteiler = len(teile) == 2 and not mit_daten and not abweichung and self._ist_verteiler(a_code, teile[1][:3])
        # GA-Schaltschrank – ebenfalls ein Schrank (Leckage-Melder darunter); Daten kommen nur vom Symbol
        schrank = len(teile) == 2 and not abweichung and self._ist_schaltschrank(a_code, teile[1][:3])
        if len(teile) == 1 or (len(teile) == 2 and not mit_daten and not abweichung and not verteiler and not schrank):
            self._anlagen_fuer(teile, len(teile))
            return
        if abweichung:
            self.warne(f"{a_code}: Komponente {teile[1][:3]} steht im Plan auf Teilanlagen-Stufe (z. B. {aks}) – "
                       "als Bauteil direkt unter der Anlage übernommen.", ("abw", a_code, teile[1][:3]))
            anlage_id = self._anlagen_fuer(teile, 1)
            k_code = teile[1][:3]
        elif len(teile) == 2:
            anlage_id = self._anlagen_fuer(teile, 2)
            k_code = teile[1][:3]
        else:
            anlage_id = self._anlagen_fuer(teile, 2)
            k_code = teile[2][:3]
        self._baum(teile if len(teile) == 3 else teile[:1], bauteil=True)

        kennz = [k for k in liste if not k.daten]
        kandidaten = sorted(mit_daten or liste, key=lambda f: self._rang(f, kennz))
        f = kandidaten[0]
        weit = [k for k in kandidaten[1:] if k.plan["geschoss_id"] != f.plan["geschoss_id"]
                or math.hypot(k.x - f.x, k.y - f.y) > MEHRFACH_M]
        if weit:
            stellen = ", ".join(f"{k.plan['geschoss_kurz']} {k.ort}".strip() for k in [f, *weit][:4])
            self.warne(f"{aks} steht mehrfach im Plan ({stellen}) – übernommen: {f.plan['geschoss_kurz']} {f.ort}".rstrip() + ".")

        kat_k = self.kat.komponente(a_code, k_code)
        if kat_k is None and len(teile) == 3 and not self.kat.leer:
            self.warne(f"Komponenten-Kürzel {a_code}/{k_code} steht nicht im Katalog.", ("kom", a_code, k_code))
        if len(teile) == 2 and not abweichung:
            kat_name = self.kat.teilanlage(a_code, k_code)
            fm = 0
        else:
            kat_name, fm = (kat_k[0], kat_k[1]) if kat_k else (None, 0)
        kg = (self.kat.anlage(a_code) or ("", ""))[1] or (kat_k[2] if kat_k else "")
        produkt = _w(f.daten, "PRODUKT")
        name = kat_name or produkt or k_code
        felder = {"Ort (AKS)": f.ort, "Produkt": produkt, "DN": _w(f.daten, "DN"),
                  "Fabrikat": _w(f.daten, "FABRIKAT"), "Typ": _w(f.daten, "TYP"), "FM-relevant": "ja" if fm else ""}
        felder = {k: v for k, v in felder.items() if v}
        if verteiler:
            b = self.verteiler_text.get(aks)
            felder.update(self._verteiler_felder(b))
            if b is not None:
                name = anzeige(b.text) or name
        if schrank:
            self.schraenke.add(aks)
            fe = next((g for g in glieder(_w(f.daten, "LAYER")) if _FUNKTIONSERHALT.match(g)), "")
            if fe:
                felder["Funktionserhalt"] = fe
                name = f"{name} ({fe})"

        alt = self.conn.execute("SELECT * FROM bauteile WHERE kennung=?", (aks,)).fetchone()
        if alt is not None:
            self._aktualisiere(alt, felder, "bauteile", f.plan, f.z)
            return
        # Typ nach Komponenten-Kürzel
        if verteiler:
            typ_id = self._verteiler_typ(name, k_code == "NHV" or "haupt" in (kat_name or "").lower())
        elif schrank:
            gewerk, _ = _kg_info(kg)
            typ_id = self._typ("schaltschrank", "Schaltschrank", gewerk or "msr", "SS", "#8e24aa",
                               ["Funktionserhalt", "Abmessungen"])
        elif k_code in _ZAEHLER or (k_code.endswith("Z") and "zähler" in (name or "").lower()):
            typ_id = self._typ("zaehler", "Zähler")
            if k_code in _ZAEHLER:
                felder.setdefault("Medium", _ZAEHLER[k_code])
        elif k_code == "PUM":
            typ_id = self._typ("pumpe", "Pumpe")
        elif k_code == "BSK":
            typ_id = self._typ("bsk", "Brandschutzklappe")
        else:
            gewerk, farbe = _kg_info(kg)
            typ_id = self._typ(f"aks-{k_code.lower()}", kat_name or produkt or k_code, gewerk, k_code, farbe)
        raum = self.raeume.fuer_ort(f.plan["geschoss_id"], f.ort) if f.ort else \
            self.raeume.naechster(f.plan["geschoss_id"], f.x, f.y)
        self._neu(aks, name, typ_id, anlage_id, f.plan, f.x, f.y, raum, felder, "aks", "bauteile", f.z)

    def _rang(self, f: Fund, kennz: list[Fund]) -> tuple:
        """Welche Stelle gilt, wenn eine AKS mehrfach im Plan steht? Zuerst die, deren Etage zum
        Geschoss passt (Kopien aus anderen Geschossen), dann innerhalb des Grundrisses (nicht in
        Detailausschnitten daneben), dann nah an einer Kennzeichnung derselben AKS."""
        soll = etage_von_geschoss(f.plan["geschoss_kurz"])
        ort = ort_schluessel(f.ort)
        etage_falsch = bool(soll and ort and ort[1] != soll)
        r = self.rahmen.get(f.plan["geschoss_id"])
        aussen = bool(r) and not (r[0] - RAND_M <= f.x <= r[2] + RAND_M and r[1] - RAND_M <= f.y <= r[3] + RAND_M)
        abstand = min((math.hypot(k.x - f.x, k.y - f.y) for k in kennz if k.plan["id"] == f.plan["id"]), default=1e9)
        return etage_falsch, aussen, round(abstand, 1), f.plan["geschoss_sort"], f.plan["id"]

    def _neu(self, k: str, name: str, typ_id: int, anlage_id, plan: dict, x: float, y: float, raum: str,
             felder: dict, quelle: str, art: str, z: float | None = None) -> None:
        cur = self.conn.execute(
            """INSERT INTO bauteile (gebaeude_id, kennung, name, typ_id, anlage_id, geschoss_id, x, y, z, raum,
                   zugang, beschreibung, status, felder, version, erstellt_von, erstellt_am, geaendert_von,
                   geaendert_am, quelle)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,'','in_betrieb',?,1,?,?,?,?,?)""",
            (self.gid, k, name[:120], typ_id, anlage_id, plan["geschoss_id"], round(x, 3), round(y, 3),
             STANDARD_Z if z is None else z, raum[:80],
             ZUGANG, json.dumps(felder, ensure_ascii=False), self.benutzer, self.jetzt, self.benutzer, self.jetzt, quelle),
        )
        self.conn.execute("DELETE FROM vorrat WHERE kennung=?", (k,))
        self._historie(cur.lastrowid, "importiert", {"plan": plan["dateiname"], "kennung": k})
        self.zahlen[art]["neu"] += 1
        if z is not None:
            self.hoehen += 1

    def _hoehe_von_hand(self, bid: int) -> bool:
        """Wurde die Höhe je in der Karte geändert? (Bauteil-PATCH schreibt den Schlüssel „z“,
        der Import „Höhe (m)“.)"""
        return self.conn.execute(
            "SELECT 1 FROM historie WHERE bauteil_id=? AND aktion IN ('verschoben', 'geändert') "
            "AND details LIKE '%\"z\":%' LIMIT 1", (bid,),
        ).fetchone() is not None

    def _aktualisiere(self, alt, felder: dict, art: str, plan: dict, z: float | None = None) -> None:
        if alt["gebaeude_id"] != self.gid:
            self.warne(f"Kennung {alt['kennung']} gehört zu einem anderen Gebäude – übergangen.")
            self.zahlen[art]["konflikt"] += 1
            return
        if alt["status"] == "entfernt":
            self.zahlen[art]["entfernt"] += 1
            return
        vorher = json.loads(alt["felder"] or "{}")
        nachher = dict(vorher)
        for k in PLAN_FELDER:
            if felder.get(k):
                nachher[k] = felder[k]
        # Höhe nur nachtragen: Bauteil steht noch auf der Vorgabe und wurde nie von Hand gehoben
        hoehe = z if (z is not None and alt["z"] == STANDARD_Z and abs(z - STANDARD_Z) >= 0.005
                      and not self._hoehe_von_hand(alt["id"])) else None
        if nachher == vorher and hoehe is None:
            self.zahlen[art]["unveraendert"] += 1
            return
        diff = {k: [vorher.get(k, ""), v] for k, v in nachher.items() if vorher.get(k) != v}
        self.conn.execute(
            "UPDATE bauteile SET felder=?, z=?, version=version+1, geaendert_von=?, geaendert_am=? WHERE id=?",
            (json.dumps(nachher, ensure_ascii=False), alt["z"] if hoehe is None else hoehe,
             self.benutzer, self.jetzt, alt["id"]),
        )
        details = {"plan": plan["dateiname"]}
        if diff:
            details["felder"] = diff
        if hoehe is not None:
            details["Höhe (m)"] = [alt["z"], hoehe]
            self.hoehen += 1
        self._historie(alt["id"], "aus Plan aktualisiert", details)
        self.zahlen[art]["geaendert"] += 1

    # --- Armaturen ohne AKS --------------------------------------------------

    def _armaturen(self, ohne: list[tuple[dict, dict, float, float]]) -> None:
        # Zählersymbole, auf denen schon ein AKS-Zähler sitzt, sind keine eigenen Armaturen
        ohne = [o for i, o in enumerate(ohne) if i not in self.symbole_belegt]
        for _, e, _, _ in ohne:
            self.produkte[_w(e["a"], "PRODUKT") or "(ohne Produkt)"] += 1
        wahl = self.produkte_wahl
        if wahl is None:
            wahl = {p for p in self.produkte if VORSCHLAG.search(p)}
        self.gewaehlt = wahl
        if not any(_w(e["a"], "PRODUKT") in wahl for _, e, _, _ in ohne):
            return
        vorhanden = {}
        je_geschoss: dict[int, list] = defaultdict(list)
        for r in self.conn.execute(
            "SELECT * FROM bauteile WHERE gebaeude_id=? AND quelle LIKE 'plan:%'", (self.gid,)
        ):
            vorhanden[r["quelle"]] = r
            je_geschoss[r["geschoss_id"]].append(r)
        benutzt: set[int] = set()
        for plan, e, x, y in ohne:
            produkt = _w(e["a"], "PRODUKT")
            if produkt not in wahl:
                continue
            dn = _w(e["a"], "DN")
            felder = {"Produkt": produkt, "DN": dn, "Fabrikat": _w(e["a"], "FABRIKAT"), "Typ": _w(e["a"], "TYP")}
            felder = {k: v for k, v in felder.items() if v}
            name = f"{produkt} DN {dn}" if dn else produkt
            h = e.get("h") or f"@{x:.2f},{y:.2f}"
            quelle = f"plan:{plan['geschoss_id']}:{h}"
            alt = vorhanden.get(quelle)
            if alt is None or alt["id"] in benutzt:
                alt = next((r for r in je_geschoss.get(plan["geschoss_id"], ())
                            if r["id"] not in benutzt and r["name"] == name
                            and math.hypot(r["x"] - x, r["y"] - y) <= GLEICHE_STELLE_M), None)
                if alt is not None and alt["quelle"] != quelle:
                    self.conn.execute("UPDATE bauteile SET quelle=? WHERE id=?", (quelle, alt["id"]))
            z = plan_hoehe(e, plan["einheit_faktor"] or 1.0)
            if alt is not None:
                benutzt.add(alt["id"])
                self._aktualisiere(alt, felder, "armaturen", plan, z)
                continue
            if _SCHIEBER.search(produkt):
                typ_id = self._typ("schieber", "Schieber / Absperrarmatur")
            elif re.search(r"druckminder", produkt, re.IGNORECASE):
                typ_id = self._typ("druckminderer", "Druckminderer", "HLS", "DM", "#00838f")
            elif re.search(r"pumpe", produkt, re.IGNORECASE):
                typ_id = self._typ("pumpe", "Pumpe")
            elif re.search(r"zähler", produkt, re.IGNORECASE):
                typ_id = self._typ("zaehler", "Zähler")
            else:
                typ_id = self._typ("sonstiges", "Sonstiges")
            k = kennung.naechste(self.conn, self.gid)
            raum = self.raeume.naechster(plan["geschoss_id"], x, y)
            self._neu(k, name, typ_id, None, plan, x, y, raum, felder, quelle, "armaturen", z)

    # --- Ergebnis ------------------------------------------------------------

    def bericht(self) -> dict:
        baum = []
        for a in sorted(self.baum.values(), key=lambda e: e["aks"]):
            aid = self.anlagen_aks.get(a["aks"])
            row = self.conn.execute("SELECT name FROM anlagen WHERE id=?", (aid,)).fetchone() if aid else None
            baum.append({"aks": a["aks"], "name": row["name"] if row else a["aks"],
                         "teilanlagen": len(a["teilanlagen"]), "bauteile": a["bauteile"]})
        gewaehlt = getattr(self, "gewaehlt", set())
        return {
            "plaene": self.plaene,
            "zahlen": {k: dict(v) for k, v in self.zahlen.items()},
            "anlagen": baum,
            "typen_neu": self.typen_neu,
            "produkte": [{"produkt": p, "anzahl": n, "gewaehlt": p in gewaehlt, "vorschlag": bool(VORSCHLAG.search(p))}
                         for p, n in sorted(self.produkte.items(), key=lambda t: (-t[1], t[0]))],
            "katalog": not self.kat.leer,
            "warnungen": self.warnungen,
            "warnungen_gesamt": self.anzahl_warnungen,
            "hoehen": self.hoehen,
            "zaehler_am_symbol": len(self.zaehler_symbol),
            "am_bauteil": len(self.am_bauteil),
            "am_symbol": len(self.am_symbol),
            "schaltschraenke": len(self.schraenke),
            "verteiler_beschriftet": len(self.verteiler_text),
        }


def fuehre_aus(conn, gebaeude_id: int, produkte: list[str] | None, benutzer: str) -> dict:
    """Import in der übergebenen Verbindung (Commit/Rollback macht der Aufrufer)."""
    conn.execute("BEGIN IMMEDIATE")
    return Import(conn, gebaeude_id, produkte, benutzer).lauf()
