"""Vorschlag, welche Rolle ein Layer in der Ansicht spielt.

Rollen:
- ``wand``   – wird hochgezogen (Schraffur = Wandquerschnitt, sonst Linien als dünne Wände)
- ``linie``  – Grundrisslinie (Türen, Fenster, Treppen, Schächte …)
- ``detail`` – nur im aktiven Geschoss und dezent (Möbel, Achsen …)
- ``aus``    – nicht anzeigen (Texte, Bemaßung, Plankopf, Projektlayer)

Der Vorschlag richtet sich nur nach dem Layernamen und der Art der Objekte;
im Layer-Dialog kann alles umgestellt werden.
"""

from __future__ import annotations

import re

ROLLEN = ("wand", "linie", "detail", "aus")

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
_DAEMMUNG = re.compile(r"(insul|d(ä|ae)mm)", re.I)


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
