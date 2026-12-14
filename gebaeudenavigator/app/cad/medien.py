"""Medium einer TGA-Leitung aus dem Layernamen – für Farbe und Legende.

TGA-Layer heißen meist ``<Bereich>_<Kostengruppe>_<Medium>[_Zusatz]``
(Elbphilharmonie: ``K_412_TWK``, ``A_411_SW_HOCH_DRUCKLTG``, ``H_411_ENTLUEFTUNG``).
Erkannt wird über einzelne Namensglieder, damit „SW“ nicht in „SWP-…“ trifft.
Farben lehnen sich an die übliche TGA-Darstellung an (Trinkwasser kalt grün,
warm rot, Zirkulation violett, Schmutzwasser braun, Regenwasser blau).

Heizung und Kälte stehen oft in denselben Plänen und heißen beide nur ``VL``/``RL``
(EPH: ``K_422_VL_STATISCH`` Heizung, ``K_435_VL_6-12`` Kaltwasser). Unterschieden wird
über die Kostengruppe (43x = Kälte) oder ein Kälte-Namensglied. Kältemittel (``KAELTEMITTEL``,
in Kälteplänen auch Saug-/Flüssigkeits-/Druckleitung ``SL``/``FL``/``DL`` neben einem
…KÜHLUNG-Glied) ist ein eigenes Medium; Begleitheizung ist ein Heizband, keine Leitung.

Lüftung nach Luftart (EPH: ``K_432_ZULUFT``, ``H_431_AUSSENLUFT``, ``A_431_ABLUFT-FORTLUFT``,
``K_431_ENTRAUCHUNG``); Entrauchungszonen (``…ENTRAUCHUNGSZONEN``) sind Umrisse, kein Kanal.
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
    "kaeltemittel": ("Kältemittel", "#7cb342", frozenset({"KAELTEMITTEL", "KÄLTEMITTEL"})),
    # Kälte-VL/-RL: nur über die Regel in ``medium`` (VL/RL + KG 43x oder Kälte-Glied)
    "kaelte_vl": ("Kälte Vorlauf", "#0277bd", frozenset()),
    "kaelte_rl": ("Kälte Rücklauf", "#4dd0e1", frozenset()),
    "kaelte": ("Kälte", "#00acc1", frozenset({"KAELTE", "KÄLTE", "KLT", "KT", "KALT"})),
    "hzg_vl": ("Heizung Vorlauf", "#e53935", frozenset({"VL", "HVL", "VORLAUF"})),
    "hzg_rl": ("Heizung Rücklauf", "#1e88e5", frozenset({"RL", "HRL", "RUECKLAUF", "RÜCKLAUF"})),
    "heizung": ("Heizung", "#ef6c00", frozenset({"HZG", "HEIZUNG", "HZ", "FBH"})),
    # Lüftung (KG 431–434) nach Luftart, Farben angelehnt an die übliche RLT-Darstellung;
    # „ABLUFT-FORTLUFT“ (Abluft direkt ins Freie) zählt als Fortluft
    "zuluft": ("Zuluft", "#3949ab", frozenset({"ZUL", "ZULUFT"})),
    "fortluft": ("Fortluft", "#8d6e63", frozenset({"FOL", "FORTLUFT", "FOLUFT"})),
    "abluft": ("Abluft", "#ffb300", frozenset({"ABL", "ABLUFT", "FETTABLUFT", "SPUELLUFT", "SPÜLLUFT"})),
    "aussenluft": ("Außenluft", "#66bb6a", frozenset({"AUL", "AUSSENLUFT", "AUẞENLUFT"})),
    "umluft": ("Umluft", "#ab47bc", frozenset({"UML", "UMLUFT", "MIL", "MISCHLUFT"})),
    "entrauchung": ("Entrauchung", "#616161", frozenset({"ENTRAUCHUNG", "RAUCHABZUG"})),
    "luft": ("Luft", "#5c6bc0", frozenset({"LUFT", "LUEFTUNG", "LÜFTUNG"})),
}
SONSTIGE = ("sonstige", "Sonstige Leitung", "#546e7a")

#: CATS-Klassen der Lüftung (Kanäle, Formstücke, Klappen). Anzeige: immer Umriss/Kasten
#: (``dxf_lesen``); Netz: Geschossübergang über den Querschnitt (``rohrnetz``)
KANAL_KLASSE = re.compile(r"^(CATS_LUFT_|CTS_AIR_|CTS_CLLUFT_)", re.I)

#: DIN-276-Kostengruppe der Technik (410 Wasser … 480 Gebäudeautomation) als Namensglied
_KG = re.compile(r"^4[1-8]\d$")
_TRENNER = re.compile(r"[^0-9A-ZÄÖÜ]+")


def glieder(layer: str) -> list[str]:
    return [g for g in _TRENNER.split((layer or "").upper()) if g]


_KAELTE_KG = re.compile(r"^43\d$")
_KAELTEMITTEL_LTG = frozenset({"SL", "FL", "DL"})   # Saug-, Flüssigkeits-, Druckleitung
_VL, _RL = MEDIEN["hzg_vl"][2], MEDIEN["hzg_rl"][2]


def medium(layer: str) -> str | None:
    """Schlüssel des Mediums oder None, wenn der Name keins verrät."""
    liste = glieder(layer)
    teile = set(liste)
    if any(g.startswith("BEGLEIT") for g in teile):
        return None                                  # Begleitheizung = elektrisches Heizband
    if teile & _KAELTEMITTEL_LTG and any("KUEHL" in g or "KÜHL" in g for g in teile):
        return "kaeltemittel"
    kaelte = bool(teile & MEDIEN["kaelte"][2]) or any(_KAELTE_KG.match(g) for g in liste)
    for schluessel, (_, _, namen) in MEDIEN.items():
        if teile & namen:
            if schluessel == "kaelte" or (kaelte and schluessel in ("hzg_vl", "hzg_rl")):
                # Kälte-Vor-/Rücklauf ist Kälte, nicht Heizung
                if teile & _VL:
                    return "kaelte_vl"
                if teile & _RL:
                    return "kaelte_rl"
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
