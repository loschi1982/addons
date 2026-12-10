"""Medium einer TGA-Leitung aus dem Layernamen – für Farbe und Legende.

TGA-Layer heißen meist ``<Bereich>_<Kostengruppe>_<Medium>[_Zusatz]``
(Elbphilharmonie: ``K_412_TWK``, ``A_411_SW_HOCH_DRUCKLTG``, ``H_411_ENTLUEFTUNG``).
Erkannt wird über einzelne Namensglieder, damit „SW“ nicht in „SWP-…“ trifft.
Farben lehnen sich an die übliche TGA-Darstellung an (Trinkwasser kalt grün,
warm rot, Zirkulation violett, Schmutzwasser braun, Regenwasser blau).
"""

from __future__ import annotations

import re

#: Schlüssel -> (Name, Farbe, Namensglieder). Reihenfolge = Vorrang (TWW vor TW, SW vor DRUCK …).
MEDIEN: dict[str, tuple[str, str, frozenset[str]]] = {
    "tww": ("Trinkwasser warm", "#d32f2f", frozenset({"TWW", "PWH", "WARMWASSER", "WW"})),
    "twz": ("Zirkulation", "#8e24aa", frozenset({"TWZ", "PWHC", "ZIR", "ZIRK", "ZIRKULATION"})),
    "twk": ("Trinkwasser kalt", "#2e7d32", frozenset({"TWK", "PWC", "TW", "KALTWASSER", "TRINKWASSER"})),
    # „FETT“ allein nicht: bei eingebundenen Fremdplänen heißt das „fette Linie“ (EPH: SW_FETT hat ohnehin SW)
    "sw": ("Schmutzwasser", "#795548", frozenset({"SW", "AW", "SCHMUTZWASSER", "ABWASSER"})),
    "rw": ("Regenwasser", "#0277bd", frozenset({"RW", "REGENWASSER", "REGEN", "DACHENTWAESSERUNG"})),
    "kondensat": ("Kondensat", "#00897b", frozenset({"KONDENSAT", "KOND", "KONDENSWASSER"})),
    "entlueftung": ("Entlüftung", "#78909c", frozenset({"ENTLUEFTUNG", "ENTLÜFTUNG", "LUEFTUNGSLEITUNG"})),
    "gas": ("Gas", "#f9a825", frozenset({"GAS", "ERDGAS"})),
    "loeschwasser": ("Lösch-/Sprinklerwasser", "#b71c1c", frozenset({"SPRINKLER", "SPR", "LOESCHWASSER", "LÖSCHWASSER", "LW"})),
    "kaelte": ("Kälte", "#00acc1", frozenset({"KAELTE", "KÄLTE", "KLT", "KT", "KALT"})),
    "hzg_vl": ("Heizung Vorlauf", "#e53935", frozenset({"VL", "HVL", "VORLAUF"})),
    "hzg_rl": ("Heizung Rücklauf", "#1e88e5", frozenset({"RL", "HRL", "RUECKLAUF", "RÜCKLAUF"})),
    "heizung": ("Heizung", "#ef6c00", frozenset({"HZG", "HEIZUNG", "HZ", "FBH"})),
    "luft": ("Luft", "#5c6bc0", frozenset({"ZUL", "ABL", "AUL", "FOL", "ZULUFT", "ABLUFT", "AUSSENLUFT", "FORTLUFT"})),
}
SONSTIGE = ("sonstige", "Sonstige Leitung", "#546e7a")

#: DIN-276-Kostengruppe der Technik (410 Wasser … 480 Gebäudeautomation) als Namensglied
_KG = re.compile(r"^4[1-8]\d$")
_TRENNER = re.compile(r"[^0-9A-ZÄÖÜ]+")


def glieder(layer: str) -> list[str]:
    return [g for g in _TRENNER.split((layer or "").upper()) if g]


def medium(layer: str) -> str | None:
    """Schlüssel des Mediums oder None, wenn der Name keins verrät."""
    teile = set(glieder(layer))
    for schluessel, (_, _, namen) in MEDIEN.items():
        if teile & namen:
            # Kälte-Vor-/Rücklauf bleibt Kälte, nicht Heizung
            if schluessel in ("hzg_vl", "hzg_rl") and teile & MEDIEN["kaelte"][2]:
                return "kaelte"
            return schluessel
    return None


def ist_tga_layer(layer: str) -> bool:
    """Kostengruppe 41x–48x als Namensglied oder ein erkanntes Medium."""
    return any(_KG.match(g) for g in glieder(layer)) or medium(layer) is not None


def beschreibung(schluessel: str) -> dict:
    """{name, farbe} für die Legende."""
    if schluessel in MEDIEN:
        name, farbe, _ = MEDIEN[schluessel]
        return {"name": name, "farbe": farbe}
    return {"name": SONSTIGE[1], "farbe": SONSTIGE[2]}
