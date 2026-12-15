"""Elektrogeräte aus TGA-Plänen: Leuchten, Steckdosen, Schalter, Melder … als Plan-Objekte.

Die Geräte stehen als Blöcke auf den Ebenen je Kostengruppe (``H_444_INSTALLATIONSGERAETE``,
``A_445_BELEUCHTUNG``). Viele tragen Attribute; das wichtigste ist der **Stromkreis** (``SKN1`` …
``SKN5``): ``01-X1A-12`` = Stromkreis 12 aus dem Verteiler ``01-X1A``. Raum, Typ, Hersteller
sind oft leer; gefüllt sind meist Etage und Bereich.

Jeder Block auf einer KG-Ebene zählt als Gerät (auch ohne Attribute – Leuchten-Symbole ohne
Stromkreis), außer AKS-Kennzeichnungen und -Datenblöcken (die werden über den AKS-Import Bauteile).
"""

from __future__ import annotations

import re

from .aks import ist_datenblock, ist_kennzeichnung, tag_normal
from .medien import KG_EBENEN, glieder, medium

#: höchstens so viele Geräte je Plan (Sicherung gegen entartete Pläne)
MAX_GERAETE = 40000
#: Attribute je Gerät / Textlänge
MAX_ATTRIBUTE, MAX_TEXT = 30, 120
_LEER = frozenset({"", "-", "--", "---", "?"})
_SKN = re.compile(r"^SKN\d*$")
#: Verteiler im Stromkreis: Etage-Kennung + Verteiler („01-X1A“, „U1-X2A“, „EG-X1B“, „UG-X3A“), danach der Kreis
#: („-432“, „-213+2“, „.12“); ein Zusatz wie „-UV“ zwischen beiden gehört zum Verteiler-Namen
_VERTEILER = re.compile(r"^\s*(?:UV[- ]?)?((?:\d{2}|[A-Z]\d|EG|UG|DA|DG)-[A-Z]{1,3}\d{1,3}[A-Z]?)"
                        r"(?:-(?:UV|HV|SV|GV|AV|NV))?\s*[-./ ]\s*\S", re.IGNORECASE)


def ebene(layer: str) -> str | None:
    """KG-Ebene (``kg445`` …) eines Layers – nur dort stehen Geräte."""
    m = medium(layer)
    return m if m and m.startswith("kg") and m[2:] in KG_EBENEN else None


def normal(stromkreis: str) -> str:
    """Vergleichsform: Großbuchstaben, ohne Leerzeichen."""
    return re.sub(r"\s+", "", (stromkreis or "").upper())


def stromkreise(attribute: dict[str, str]) -> list[str]:
    """Alle Stromkreise eines Geräts (SKN1, SKN2 …), Reihenfolge wie im Block, ohne Dubletten."""
    erg: list[str] = []
    for tag in sorted((t for t in attribute if _SKN.match(t)), key=lambda t: int(t[3:] or 0)):
        s = normal(attribute[tag])
        if s and s not in _LEER and s not in erg:
            erg.append(s)
    return erg


def verteiler_von(stromkreis: str) -> str:
    """Verteiler eines Stromkreises („01-X1A-12“ → „01-X1A“), sonst ''."""
    m = _VERTEILER.match(stromkreis or "")
    return m.group(1).upper() if m else ""


# Gerätenamen aus dem Blocknamen: Vorsilbe weg, Abkürzungen ausgeschrieben
_VORSILBE = re.compile(r"^(?:ELT-Kuechenplanung_|ELT_|Inst_|EIB_|SiBel_|Bel_|d-lampe-|Lampe_)", re.IGNORECASE)
_WOERTER = [
    (re.compile(r"\bCEE-SD\b", re.I), "CEE-Steckdose"),
    (re.compile(r"\bSD\b", re.I), "Steckdose"),
    (re.compile(r"\b(\d)fach\b", re.I), r"\1-fach"),
    (re.compile(r"\b(230|400)V\b", re.I), r"\1 V"),
    (re.compile(r"\bBM\b", re.I), "Bewegungsmelder"),
    (re.compile(r"\bFE-PA-Schiene\b", re.I), "Funktionserdungsschiene"),
    (re.compile(r"\bPA-Schiene\b|\bPA\b", re.I), "Potentialausgleich"),
    (re.compile(r"\bKV\b", re.I), "Kleinverteiler"),
    (re.compile(r"\bFWP\b", re.I), "Fluchtwegpiktogramm"),
    (re.compile(r"^Aus\b", re.I), "Ausschalter"),
    (re.compile(r"^Wechsel\b", re.I), "Wechselschalter"),
    (re.compile(r"\bFR\b", re.I), "Fluchtweg"),
]
#: Gebäudeautomation (Ebenen ``kg48…``): Kurzformen der Feldgeräte und Schränke
_WOERTER_GA = [
    (re.compile(r"^SS[- ]ERR\b", re.I), "Schaltschrank ERR"),
    (re.compile(r"^SS\b", re.I), "Schaltschrank"),
    (re.compile(r"\bT-Feuchte-F\b", re.I), "Temperatur-/Feuchtefühler"),
    (re.compile(r"\bT-LQ-F(?:ühler)?(?!\w)", re.I), "Temperatur-/Luftqualitätsfühler"),
    (re.compile(r"\bTemp-F\b", re.I), "Temperaturfühler"),
    (re.compile(r"\bFeuchte-F\b", re.I), "Feuchtefühler"),
    (re.compile(r"\bLQ-F\b", re.I), "Luftqualitätsfühler"),
    (re.compile(r"\bDruck-F\b", re.I), "Druckfühler"),
    (re.compile(r"\bRep-Schalter\b", re.I), "Reparaturschalter"),
    (re.compile(r"^EZR\b", re.I), "Einzelraumregler"),
    (re.compile(r"\bCO Fühler\b", re.I), "CO-Fühler"),
    (re.compile(r"\bNach-Strömung\b", re.I), "Nachströmung"),
    (re.compile(r"\bRevi-Öffnung\b", re.I), "Revisionsöffnung"),
    (re.compile(r"\b1tür\b", re.I), "1-türig"),
    (re.compile(r"\bre$", re.I), "rechts"),
    (re.compile(r"\bli$", re.I), "links"),
    (re.compile(r"(?<=\d)x(?=\d)", re.I), " × "),
]
_ART = {"kg445": "Leuchte", "kg445s": "Sicherheitsleuchte", "kg480ss": "Schaltschrank", "kg480bsk": "BSK-Verteiler",
        "kg480feld": "Feldgerät", "kg480ezr": "Einzelraumregelung"}
#: anonyme Blöcke (AutoCAD „*U12“, „A$C42EF401B“) sagen nichts über das Gerät
_ANONYM = re.compile(r"^\*|^A\$C[0-9A-F]{6,}$", re.IGNORECASE)
#: Funktionserhalt im Layernamen (``K_480_Schaltschrank_E90``)
_FUNKTIONSERHALT = re.compile(r"^E(30|60|90)$")


def anzeige_name(block: str, eb: str | None, layer: str = "") -> str:
    """Lesbarer Name aus dem Blocknamen („Inst_SD_2fach“ → „Steckdose 2-fach“,
    „SiBel_separat“ → „Sicherheitsleuchte separat“, „L42“ auf der Beleuchtung → „Leuchte L42“,
    GA: „SS 800x400“ auf einem E90-Layer → „Schaltschrank 800 × 400 (E90)“)."""
    roh = (block or "").strip()
    eb = eb or ""
    ga = eb.startswith("kg48")
    if _ANONYM.match(roh):
        name = _ART.get(eb) or "Gerät"
    else:
        sibel = roh.lower().startswith("sibel_")
        rest = _VORSILBE.sub("", roh).replace("_", " ").strip()
        for muster, ersatz in (_WOERTER_GA if ga else []) + _WOERTER:
            rest = muster.sub(ersatz, rest)
        rest = " ".join(rest.split()).strip(" -") or roh or "Gerät"
        art = _ART.get(eb)
        if sibel:
            name = f"Sicherheitsleuchte {rest}"
        elif art and not ga and not re.search(r"[A-Za-zÄÖÜäöü]{4,}", rest):
            name = f"{art} {rest}"      # kryptische Namen („L42“, „33_D“, „96“) bekommen die Art davor
        else:
            name = rest
    if ga:
        fe = next((g for g in glieder(layer) if _FUNKTIONSERHALT.match(g)), None)
        if fe and fe not in name:
            name = f"{name} ({fe})"
    return name[:80]


def _attribute(e) -> dict[str, str]:
    a: dict[str, str] = {}
    for att in e.attribs:
        tag = tag_normal(att.dxf.get("tag", ""))
        text = " ".join((att.dxf.get("text", "") or "").split())[:MAX_TEXT]
        if tag and tag not in a and text not in _LEER:
            a[tag] = text
            if len(a) >= MAX_ATTRIBUTE:
                break
    return a


def lese_geraete(msp) -> list[dict]:
    """Geräte der obersten Ebene: ``{"x", "y", "z", "h", "layer", "block", "a"}`` (Planeinheiten,
    ``a`` = nicht leere Attribute, Namen normalisiert)."""
    erg: list[dict] = []
    for e in msp.query("INSERT"):
        if len(erg) >= MAX_GERAETE:
            break
        try:
            layer = e.dxf.get("layer", "")
            if ebene(layer) is None:
                continue
            a = _attribute(e) if e.attribs else {}
            if a and (ist_kennzeichnung(a) or ist_datenblock(a)):
                continue
            p = e.dxf.insert
            erg.append({"x": round(float(p.x), 4), "y": round(float(p.y), 4), "z": round(float(p.z), 4),
                        "h": str(e.dxf.get("handle", "") or ""), "layer": layer, "block": e.dxf.name, "a": a})
        except Exception:  # einzelne kaputte Einfügung überspringen
            continue
    return erg
