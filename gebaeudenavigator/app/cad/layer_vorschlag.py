"""Vorschlag, welche Rolle ein Layer in der Ansicht spielt.

Rollen:
- ``wand``   – wird hochgezogen (Schraffur = Wandquerschnitt, sonst Linien als dünne Wände)
- ``linie``  – Grundrisslinie (Türen, Fenster, Treppen, Schächte …)
- ``detail`` – nur im aktiven Geschoss und dezent (Möbel, Achsen …)
- ``aus``    – nicht anzeigen (Texte, Bemaßung, Plankopf, Projektlayer)
- ``leitung`` – nur TGA-Pläne: Rohrleitung, farbig nach Medium (``medien.py``); bei Starkstrom,
  Fernmelde und Gebäudeautomation eine Ebene je Kostengruppe (Leuchten, Steckdosen, Trassen …)

Der Vorschlag richtet sich nur nach dem Layernamen und der Art der Objekte;
im Layer-Dialog kann alles umgestellt werden.
"""

from __future__ import annotations

import re

from ..gewerke import ART_GEWERK, aus_kg
from .medien import ist_tga_layer, medium, nur_ebene

ROLLEN = ("wand", "linie", "detail", "aus", "leitung")

#: Wand im Namen; „wa“ als eigenes Namensglied wie in A-WA-CONC / l-hatch-wa-brick (Elbphilharmonie)
_WAND = re.compile(r"(w(ä|ae|a)nd|mauer|wall|tragend|\bstb\b|\bmw\b|beton|(^|[-_ ])wa([-_ ]|$))", re.I)
#: Wandbezug im Namen, aber keine Wand (Dämmung, Fliesen, Bekleidung, Wandleuchten, Beschriftung)
_KEINE_WAND = re.compile(
    r"(insul|d(ä|ae)mm|tile|fliese|bekleid|verkleid|quality|qualit(ä|ae)t|lighting|leuchte|\btags?\b|sym)",
    re.I,
)
_AUS = re.compile(
    r"(text|bema(ß|ss)|\bma(ß|ss)|dim|legende|plankopf|layout|rahmen|nonplot|defpoint|"
    r"abbruch|\bneu\b|bodenbelag|terrazzo|kernbohr|ma(ß|ss)nahme|schnitt|stempel|"
    r"t(ü|ue)rnummer|hilf|help|bgf|ngf|fl(ä|ae)che|viewport|ansichtsfenster|quality|qualit(ä|ae)t)",
    re.I,
)
_DETAIL = re.compile(
    r"(m(ö|oe)bel|m(ö|oe)bl|furn|einbau|achse|raster|sani|hewi|ausstattung|oben|decke|luke|"
    r"vorh(ä|ae)ng|k(ü|ue)che|seat|lighting|leuchte)",
    re.I,
)
#: Dämmung und Brandschutzbekleidung (Promat-Platten um Lüftungskanäle) doppeln die Leitung
_DAEMMUNG = re.compile(r"(insul|d(ä|ae)mm|promat)", re.I)


def schlage_vor(name: str, anzahl: dict[str, int], hat_flaechen: bool, status: dict | None = None) -> str:
    """Rolle für einen Layer vorschlagen."""
    if status and (status.get("aus") or status.get("gefroren")):
        return "aus"
    gesamt = sum(anzahl.values())
    texte = anzahl.get("TEXT", 0) + anzahl.get("MTEXT", 0)
    if gesamt and texte == gesamt:
        return "aus"
    if (_WAND.search(name) and not _KEINE_WAND.search(name)
            and not _AUS.search(name.replace("Schraffur", "").replace("schraffur", ""))):
        return "wand"
    if _AUS.search(name):
        return "aus"
    if _DAEMMUNG.search(name):
        # Dämmschraffuren füllen sonst die Wandaufbauten grau; Dämmlinien nur dezent
        return "aus" if hat_flaechen else "detail"
    if _DETAIL.search(name):
        return "detail"
    if hat_flaechen and not any(anzahl.get(t, 0) for t in ("LINE", "LWPOLYLINE", "ARC")):
        # reine Schraffur-Layer ohne Wandbezug (Bodenbeläge, Markierungen)
        return "aus"
    return "linie"


#: Objekte (Sanitärgegenstände, Geräte) auf TGA-Layern: grau statt farbig
_TGA_OBJEKT = re.compile(r"(obj|ojekt|ger(ä|ae)t|einrichtung|apparat)", re.I)
#: Beschriftung und Unsichtbares in TGA-Plänen (Strangbezeichnungen, „…_UNSICHTBAR“)
_TGA_AUS = re.compile(r"(strangbez|beschrift|bezeichn|(^|[-_ ])bez([-_ ]|$)|(^|[-_ ])bem([-_ ]|$)|unsichtbar|"
                      r"invisible|kommentar)", re.I)
#: Planer-Layer „<Bereich>_<KG>_<Thema>“ (EPH: ``K_444_UNTERVERTEILER-AV``) – in eingebundenen Plänen
_PLANER_KG = re.compile(r"^_?[A-Z]{1,2}_(4\d\d)(?:[-_ ]|$)", re.I)


def _eigene_kg(layer: str, art: str | None) -> bool:
    """Planer-Layer einer Kostengruppe, die zum Gewerk der Planart gehört (``tga-elt`` ↔ 44x)."""
    m = _PLANER_KG.match(layer)
    return bool(m and art and ART_GEWERK.get(art) and aus_kg(m.group(1)) == ART_GEWERK[art])


def schlage_vor_tga(name: str, anzahl: dict[str, int], hat_flaechen: bool, status: dict | None = None,
                    art: str | None = None) -> str:
    """Rolle in einem TGA-Plan: Leitungen farbig, Rest (Architektur-Hintergrund, Texte) aus.

    Die Architektur steckt in den TGA-Plänen meist als Block mit (Wände kommen aber aus
    dem Architekturplan des Geschosses), Dämmung (``_ISO``) doppelt die Rohre.
    ``art`` = Planart (``tga-elt`` …): in eingebundenen Plänen (``…$0$…``) bleiben Planer-Layer
    der eigenen Kostengruppen an (EPH-Starkstrom: Verteilerplan mit NSHV, Unterverteilern, Trassen).
    """
    if status and (status.get("aus") or status.get("gefroren")):
        return "aus"
    gesamt = sum(anzahl.values())
    texte = anzahl.get("TEXT", 0) + anzahl.get("MTEXT", 0)
    if gesamt and texte == gesamt:
        return "aus"
    if "$0$" in name:
        # eingebundene Fremdzeichnung (XREF gebunden: „<datei>$0$<layer>“) – Hintergrund anderer Planer
        innen = name.rsplit("$0$", 1)[-1]
        if not _eigene_kg(innen, art):
            return "aus"
        name = innen
    if (not ist_tga_layer(name) or _AUS.search(name) or _TGA_AUS.search(name) or _DAEMMUNG.search(name)
            or re.search(r"iso([-_ ]|$)", name, re.I)):
        return "aus"
    m = medium(name)
    if nur_ebene(m):
        return "leitung"            # Ebene je Kostengruppe – auch Geräte (Leuchten, Steckdosen)
    if _TGA_OBJEKT.search(name):
        return "linie"
    if m:
        return "leitung"
    return "linie"
