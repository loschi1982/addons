"""Gewerke nach DIN 276 (Kostengruppen 410–480, dazu Bau und Sonstige).

Einzige Quelle für Server und Browser (die Szene liefert ``GEWERKE`` und
``MEDIUM_GEWERK`` mit). Bauteiltypen und Anlagen speichern den Schlüssel
(``san``, ``hzg`` …), Bauteile bekommen ihr **wirksames** Gewerk in dieser Rangfolge:

1. von Hand gesetzt (``bauteile.gewerk``),
2. Anlage (eigenes Gewerk, sonst das der übergeordneten Anlage),
3. Medium des Netzes, an dem das Bauteil andockt (``bauteile.gewerk_netz``, schreibt
   ``fluss.gewerke_aus_netz``) – seit 0.15 erst nach der Anlage: das Netz ist nur der nächste
   Strang (EPH: Kältezähler neben dem Luftkanal, Filter am Trinkwasserrohr), die Anlage steht
   im AKS-Katalog,
4. Bauteiltyp,
5. ``sonst``.

Derselbe Typ (Absperrventil) kommt so in mehreren Gewerken vor – die Oberfläche
filtert deshalb je Paar (Gewerk, Typ).
"""

from __future__ import annotations

import json
import re
from typing import NamedTuple

from .cad.medien import KG_EBENEN, MEDIEN, SONSTIGE, medium

#: (Schlüssel, Name, Kostengruppe, Farbe) – Reihenfolge = Anzeige
GEWERKE: list[tuple[str, str, str, str]] = [
    ("san", "Sanitär", "410", "#1f6fb4"),
    ("hzg", "Heizung", "420", "#c0392b"),
    ("rlt", "Lüftung", "431–434", "#0f7c8c"),
    ("klt", "Kälte", "435", "#039be5"),
    ("elt", "Elektro", "440", "#b8860b"),
    ("fm", "Fernmelde/IT", "450", "#00838f"),
    ("foer", "Förderanlagen", "460", "#6d4c41"),
    ("nutz", "Nutzungsspezifisch", "470", "#2a8a2a"),
    ("msr", "Gebäudeautomation", "480", "#6a3fa0"),
    ("bau", "Bau", "", "#8d6e63"),
    ("sonst", "Sonstige", "", "#5f6368"),
]
SCHLUESSEL = frozenset(g[0] for g in GEWERKE)
NAME = {g[0]: g[1] for g in GEWERKE}
SONST = "sonst"

#: Medium (Schlüssel aus ``cad/medien.py``) -> Gewerk; „sonstige“ verrät nichts
MEDIUM_GEWERK: dict[str, str] = {
    "tww": "san", "twz": "san", "twk": "san", "sw": "san", "rw": "san", "kondensat": "san",
    "entlueftung": "san", "gas": "san", "loeschwasser": "san",
    "hzg_vl": "hzg", "hzg_rl": "hzg", "heizung": "hzg",
    "kaeltemittel": "klt", "kaelte_vl": "klt", "kaelte_rl": "klt", "kaelte": "klt", "luft": "rlt",
    "zuluft": "rlt", "abluft": "rlt", "aussenluft": "rlt", "fortluft": "rlt", "umluft": "rlt", "entrauchung": "rlt",
}
_MEDIEN_RANG = {m: i for i, m in enumerate(MEDIEN)}

#: Art eines TGA-Plans -> Gewerk (Leitungen ohne erkanntes Medium)
ART_GEWERK: dict[str, str] = {
    "tga-san": "san", "tga-hls": "san", "tga-hzg": "hzg", "tga-klt": "klt", "tga-rlt": "rlt", "tga-elt": "elt",
    "tga-fm": "fm", "tga-msr": "msr",
}

#: erste zwei Ziffern der Kostengruppe -> Gewerk (430 genauer: ``aus_kg``)
_KG = {"41": "san", "42": "hzg", "43": "rlt", "44": "elt", "45": "fm", "46": "foer", "47": "nutz", "48": "msr"}
#: Ebenen je Kostengruppe (Starkstrom, Fernmelde, Gebäudeautomation) gehören zum Gewerk ihrer KG
MEDIUM_GEWERK.update({f"kg{kg}": _KG[kg[:2]] for kg in KG_EBENEN})

#: alte Freitexte (vor 0.11.0) -> Schlüssel; verglichen wird klein geschrieben und getrimmt
_ALIASE: dict[str, tuple[str, ...]] = {
    "san": ("sanitär", "sanitaer", "sanitar", "wasser", "hls", "410"),
    "hzg": ("heizung", "wärme", "waerme", "420"),
    "rlt": ("lüftung", "lueftung", "klima", "raumlufttechnik", "lüftung / kälte", "430"),
    "klt": ("kälte", "kaelte", "kühlung", "kuehlung", "435"),
    "elt": ("elektro", "strom", "starkstrom", "440"),
    "fm": ("fernmelde", "fernmeldetechnik", "informationstechnik", "fernmelde/it", "450"),
    "foer": ("för", "förderanlagen", "foerderanlagen", "aufzug", "460"),
    "nutz": ("470",),
    "msr": ("ga", "glt", "gebäudeautomation", "gebaeudeautomation", "480"),
    "bau": ("baulich",),
    "sonst": ("sonstige", "sonstiges"),
}
_NACH_ALIAS = {a: s for s, liste in _ALIASE.items() for a in (s, *liste)}


def normalisiere(text: str | None) -> str:
    """Alter Freitext oder Schlüssel -> Schlüssel; leer/unbekannt -> ''."""
    return _NACH_ALIAS.get((text or "").strip().lower(), "")


#: Kälte in KG 430: alte DIN 276 (EPH-Pläne) 435 = Kälteanlagen; neue DIN zählt sie als 434,
#: dort hilft nur der Name der Anlage (434 ist bei EPH Prozessluft/Außenluft)
_KAELTE_NAME = re.compile(r"k(?:ä|ae)lte|k(?:ü|ue)hl", re.IGNORECASE)


def aus_kg(kg: str | None, name: str | None = None) -> str:
    """Kostengruppe (``"412"``, ``"42x"``) -> Gewerk; unbekannt -> ''.

    In KG 430 ist Kälte ein eigenes Gewerk: KG 435 oder ein Anlagenname mit „Kälte“/„Kühl…“.
    """
    k = (kg or "").strip()
    if k.startswith("435") or (k.startswith("43") and name and _KAELTE_NAME.search(name)):
        return "klt"
    return _KG.get(k[:2], "")


def aus_medien(medien) -> str | None:
    """Gewerk aus den angedockten Medien (das erste nach der Reihenfolge in ``MEDIEN``)."""
    for m in sorted(set(medien), key=lambda x: _MEDIEN_RANG.get(x, 999)):
        g = MEDIUM_GEWERK.get(m)
        if g:
            return g
    return None


#: Luft-Bauteile (Typ-Schlüssel; der AKS-Import legt „aks-<kürzel>“ an): Brandschutz-,
#: Entrauchungs-, Jalousieklappe, Ventilator, Volumenstromregler (variabel/konstant), Filter,
#: Lüftungsgerät. Sie docken nur an Luftnetze, alle anderen Bauteile nie – EPH: Kältezähler
#: neben dem Luftkanal, Filter am Trinkwasserrohr, Ventilator am Trinkwasser-Strang
LUFT_TYP = re.compile(r"^(?:aks-)?(?:bsk|erk|jsk|ven|vvs|kvs|fil|rlt)$", re.I)
#: Luftart aus dem Anlagennamen („Zuluftanlage“, „Abluftkanal“ …); Fortluft vor Abluft
#: (wie ``ABLUFT-FORTLUFT`` in den Layern)
_LUFTART = (("fortluft", re.compile(r"fortluft", re.I)), ("aussenluft", re.compile(r"au(?:ß|ss)enluft", re.I)),
            ("umluft", re.compile(r"umluft", re.I)), ("entrauchung", re.compile(r"entrauch", re.I)),
            ("zuluft", re.compile(r"zuluft", re.I)), ("abluft", re.compile(r"abluft", re.I)))


#: Elektro-, MSR- und Bau-Teile ohne Rohr oder Kanal (Fühler, Wächter, Schalter, Schränke, Raumbediengeräte …).
#: Sie stehen im Plan neben Leitungen, hängen aber nicht daran – angedockt stünden sie als „versorgt“ in der
#: Absperrkette. Was sie regeln oder überwachen, steht in ``zusammenhaenge.py``.
_OHNE_ROHR = re.compile(
    r"f(?:ü|ue)hler|w(?:ä|ae)chter|schalter|melder|hupe|signal|bedien|einzelraumregler|umformer|hygrostat|"
    r"(?:unter|haupt)verteil|schrank|zentraleinheit|tableau|serverstation|steuereinrichtung|stromschiene|"
    r"^stell(?:antrieb|motor)|begleitheizung|leuchte|lautsprecher|steckdose|sicherung|not\s*-\s*aus|t(?:ü|ue)r\b|vorhang", re.I)
#: … aber mit Rohr, auch wenn der Name eines der Wörter enthält („Klappe inkl. Endschalter“)
_DOCH_ROHR = re.compile(r"ventil(?!ator)|klappe|schieber|pumpe|z(?:ä|ae)hler", re.I)
_OHNE_ROHR_TYP = re.compile(r"^(?:aks-)?(?:uv|hv|unv|nhv|nvs|sss)$", re.I)
_OHNE_ROHR_GEWERK = frozenset({"elt", "fm", "foer", "bau"})
_STROM = re.compile(r"\bstrom|elektr", re.I)


def ohne_rohr(typ: dict | None, gewerk: str | None = None, kennung: str = "", felder: dict | None = None) -> bool:
    """Bauteil ohne Anschluss an Rohr- oder Luftnetz. ``gewerk`` = von Hand gesetzt bzw. das der Anlage
    (nicht das des Netzes), ``typ`` = {schluessel, name, gewerk}."""
    typ = typ or {}
    name, schluessel = typ.get("name") or "", typ.get("schluessel") or ""
    if gewerk in _OHNE_ROHR_GEWERK:
        return True
    if schluessel == "zaehler" or _DOCH_ROHR.search(name):      # Zähler: nur Stromzähler hängen nicht am Rohr
        return re.search(r"ELZ\d{3}$", kennung or "") is not None or (
            schluessel == "zaehler" and bool(_STROM.search(str((felder or {}).get("Medium") or ""))))
    return bool(_OHNE_ROHR_TYP.match(schluessel) or _OHNE_ROHR.search(name)
                or normalisiere(typ.get("gewerk")) in _OHNE_ROHR_GEWERK)


def ist_luftnetz(medium_schluessel: str | None) -> bool:
    return MEDIUM_GEWERK.get(medium_schluessel or "") == "rlt"


def ist_zaehler(typ: dict | None) -> bool:
    return bool(typ) and (typ.get("schluessel") == "zaehler" or "zähler" in (typ.get("name") or "").lower())


#: Was ein Zähler misst → Leitungen, an denen er hängen darf (Medium → Rang, 0 zuerst). Ohne das gewann die
#: nächste Leitung: Kältezähler am Trinkwasserrohr, Kaltwasserzähler an der Warmwasserleitung daneben.
_HEIZUNG, _KAELTE = ("hzg_vl", "hzg_rl", "heizung"), ("kaelte_vl", "kaelte_rl", "kaelte")
_ZAEHLER_MEDIEN: dict[str, dict[str, int]] = {
    "kaltwasser": {"twk": 0, "loeschwasser": 1},
    "warmwasser": {"tww": 0, "twz": 1},
    "wasser": {"twk": 0, "tww": 0, "twz": 1, "loeschwasser": 1, "rw": 1},
    "regenwasser": {"rw": 0},
    "abwasser": {"sw": 0, "rw": 1},
    "loeschwasser": {"loeschwasser": 0, "twk": 1},
    "waerme": dict.fromkeys(_HEIZUNG, 0),
    "kaelte": dict.fromkeys(_KAELTE, 0),
    "waerme_kaelte": dict.fromkeys(_HEIZUNG + _KAELTE, 0),
    "gas": {"gas": 0},
}
#: Leitungen ohne erkanntes Medium („sonstige“) widersprechen keinem Zähler, kommen aber zuletzt
_RANG_SONSTIGE = 2
_ZAEHLER_KUERZEL = {"KWZ": "kaltwasser", "WWZ": "warmwasser", "WAZ": "wasser", "WZA": "wasser", "WMZ": "waerme",
                    "KMZ": "kaelte", "GAZ": "gas", "GZA": "gas"}
#: Feld „Medium“ am Zähler (Freitext), erster Treffer zählt – „Heizungswasser“ ist Heizung, „Kaltwasser“ Trinkwasser
_ZAEHLER_TEXT = (
    ("waerme", re.compile(r"w(?:ä|ae)rme|heiz", re.I)), ("kaelte", re.compile(r"k(?:ä|ae)lte|k(?:ü|ue)hl", re.I)),
    ("loeschwasser", re.compile(r"l(?:ö|oe)sch|sprinkler", re.I)), ("regenwasser", re.compile(r"regen", re.I)),
    ("abwasser", re.compile(r"abwasser|schmutz", re.I)),
    ("warmwasser", re.compile(r"warmwasser|wasser,?\s*warm|zirkulation|\bTWW\b|\bPWH", re.I)),
    ("kaltwasser", re.compile(r"kaltwasser|wasser,?\s*kalt|\bTWK\b|\bPWC\b", re.I)),
    ("wasser", re.compile(r"wasser", re.I)), ("gas", re.compile(r"\b(?:erd)?gas\b", re.I)))


def zaehler_medium(kennung: str = "", felder: dict | None = None, gewerk: str | None = None) -> str | None:
    """Was ein Zähler misst (Schlüssel aus ``_ZAEHLER_MEDIEN``): Feld „Medium“ (von Hand änderbar), sonst das
    Kürzel der AKS. None = unbekannt, dann gilt keine Einschränkung. ``gewerk`` = das der Anlage: ein
    Wärmemengenzähler (WMZ) misst in einer Kälteanlage Kälte, in einem Lüftungsgerät je nach Register beides."""
    m = re.search(r"([A-Z]{3})\d{3}$", kennung or "")
    kuerzel = m.group(1) if m else ""
    text = str((felder or {}).get("Medium") or "").strip()
    art = next((k for k, muster in _ZAEHLER_TEXT if muster.search(text)), None) if text else _ZAEHLER_KUERZEL.get(kuerzel)
    if art == "waerme" and kuerzel == "WMZ":
        return {"klt": "kaelte", "rlt": "waerme_kaelte"}.get(gewerk or "", art)
    return art


ZAEHLER_MEDIUM_NAME = {"kaltwasser": "Kaltwasser", "warmwasser": "Warmwasser", "wasser": "Wasser",
                       "regenwasser": "Regenwasser", "abwasser": "Abwasser", "loeschwasser": "Löschwasser",
                       "waerme": "Wärme", "kaelte": "Kälte", "waerme_kaelte": "Wärme oder Kälte", "gas": "Gas"}


class Vorgabe(NamedTuple):
    """Woran ein Bauteil hängen darf: nur Luftnetze bzw. nie, bevorzugte Luftart, bei Zählern was sie messen."""
    luft: bool = False
    luftart: str | None = None
    zaehler: str | None = None


def andock_rang(v: Vorgabe | None, medium_schluessel: str) -> int | None:
    """Rang einer Leitung für das Andocken (kleiner = zuerst, dann der Abstand); None = nicht erlaubt."""
    if v is None or ist_luftnetz(medium_schluessel) != v.luft:
        return None
    if v.zaehler:
        return _RANG_SONSTIGE if medium_schluessel == SONSTIGE[0] else _ZAEHLER_MEDIEN[v.zaehler].get(medium_schluessel)
    return int(medium_schluessel != v.luftart)


def luft_vorgabe(typ_schluessel: str | None, anlage_gewerk: str | None,
                 anlage_namen: list[str] = ()) -> tuple[bool, str | None]:
    """(nur Luftnetze?, bevorzugte Luftart) für das Andocken eines Bauteils.

    Luft-Bauteil = Typ aus ``LUFT_TYP`` in einer Lüftungsanlage oder ohne Anlage-Gewerk
    (ein Filter einer Sanitäranlage ist ein Wasserfilter). Die Luftart kommt aus dem ersten
    Anlagennamen (innerste zuerst), der eine nennt – ein Lüftungsgerät steht in jedem Luftnetz,
    sonst gewann bei Gleichstand alphabetisch „abluft“.
    """
    if not LUFT_TYP.match(typ_schluessel or "") or (anlage_gewerk or "rlt") != "rlt":
        return False, None
    for name in anlage_namen:
        for m, muster in _LUFTART:
            if muster.search(name or ""):
                return True, m
    return True, None


def andock_vorgaben(bauteile, typen: dict[int, dict], anlagen: dict[int, dict]) -> dict[int, Vorgabe | None]:
    """``Vorgabe`` je Bauteil (id → Vorgabe), None = gar nicht andocken (``ohne_rohr``). Ein von Hand
    gesetztes Gewerk zählt wie das der Anlage; ``anlagen`` = id → {id, eltern_id, name, gewerk}."""
    ag = anlagen_gewerke(anlagen)
    erg = {}
    for b in bauteile:
        namen, gesehen, a = [], set(), anlagen.get(b.get("anlage_id"))
        while a is not None and a["id"] not in gesehen:       # Anlagenpfad, innerste zuerst (zyklensicher)
            gesehen.add(a["id"])
            namen.append(a.get("name") or "")
            a = anlagen.get(a.get("eltern_id"))
        typ = typen.get(b.get("typ_id")) or {}
        g = normalisiere(b.get("gewerk")) or ag.get(b.get("anlage_id"))
        felder = b.get("felder")
        if isinstance(felder, str):
            felder = json.loads(felder or "{}")
        kennung = b.get("kennung") or ""
        if ohne_rohr(typ, g, kennung, felder):
            erg[b["id"]] = None
        elif ist_zaehler(typ):
            erg[b["id"]] = Vorgabe(zaehler=zaehler_medium(kennung, felder, g))
        else:
            erg[b["id"]] = Vorgabe(*luft_vorgabe(typ.get("schluessel"), g, namen))
    return erg


def fuer_plan(art: str, rollen: dict[str, str] | None) -> list[str]:
    """Gewerke der Leitungen eines TGA-Plans (Reihenfolge wie ``GEWERKE``).

    Ein Plan kann mehrere Gewerke tragen (EPH: Kälte steckt in den Heizungsplänen);
    Leitungen ohne erkanntes Gewerk zählen zur Planart.
    """
    eigen = ART_GEWERK.get(art, SONST)
    gefunden = {MEDIUM_GEWERK.get(medium(name) or "", eigen)
                for name, rolle in (rollen or {}).items() if rolle == "leitung"}
    return [g[0] for g in GEWERKE if g[0] in (gefunden or {eigen})]


def anlagen_gewerke(anlagen: dict[int, dict]) -> dict[int, str]:
    """Gewerk je Anlage, geerbt von der übergeordneten, falls leer (zyklensicher)."""
    erg: dict[int, str] = {}
    for aid in anlagen:
        gesehen, a = set(), anlagen.get(aid)
        while a is not None and a["id"] not in gesehen:
            gesehen.add(a["id"])
            g = normalisiere(a.get("gewerk"))
            if g:
                erg[aid] = g
                break
            a = anlagen.get(a.get("eltern_id"))
    return erg


def fuer_bauteil(b: dict, anlage_gewerk: dict[int, str], typ_gewerk: dict[int, str]) -> tuple[str, str]:
    """(Gewerk, Quelle) eines Bauteils; Quelle = hand | netz | anlage | typ | sonst."""
    if normalisiere(b.get("gewerk")):
        return normalisiere(b["gewerk"]), "hand"
    g = anlage_gewerk.get(b.get("anlage_id"))
    if g:
        return g, "anlage"
    if normalisiere(b.get("gewerk_netz")):
        return normalisiere(b["gewerk_netz"]), "netz"
    g = typ_gewerk.get(b.get("typ_id"))
    if g:
        return g, "typ"
    return SONST, "sonst"


class Zuordnung:
    """Anlagen- und Typ-Gewerke eines Gebäudes, einmal gelesen für viele Bauteile."""

    def __init__(self, conn, gebaeude_id: int):
        anlagen = {r["id"]: dict(r) for r in conn.execute(
            "SELECT id, eltern_id, gewerk FROM anlagen WHERE gebaeude_id=?", (gebaeude_id,))}
        self.anlage = anlagen_gewerke(anlagen)
        self.typ = {r["id"]: normalisiere(r["gewerk"]) for r in conn.execute("SELECT id, gewerk FROM bauteiltypen")}

    def __call__(self, b) -> tuple[str, str]:
        return fuer_bauteil(dict(b), self.anlage, self.typ)


def fuer_browser() -> dict:
    return {
        "gewerke": [{"schluessel": s, "name": n, "kg": kg, "farbe": f} for s, n, kg, f in GEWERKE],
        "medien_gewerk": MEDIUM_GEWERK,
        "art_gewerk": ART_GEWERK,
    }


def _sqlite_klein(text: str) -> str:
    """Wie SQLite ``lower()``: nur ASCII wird klein (``SANITÄR`` -> ``sanitÄr``)."""
    return "".join(c.lower() if c.isascii() else c for c in text)


def sql_normalisiere(spalte: str) -> str:
    """CASE-Ausdruck für die Migration (alte Freitexte -> Schlüssel, sonst '')."""
    zweige = []
    for s, liste in _ALIASE.items():
        formen = set()
        for a in (s, *liste):
            for v in (a, a.upper(), a.capitalize()):
                formen.add(_sqlite_klein(v))
        werte = ", ".join("'" + f.replace("'", "''") + "'" for f in sorted(formen))
        zweige.append(f"WHEN lower(trim({spalte})) IN ({werte}) THEN '{s}'")
    return "CASE " + " ".join(zweige) + " ELSE '' END"
