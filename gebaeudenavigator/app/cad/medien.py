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

Starkstrom, Fernmelde und Gebäudeautomation (KG 44x, 45x, 48x) haben keine Medien, sondern
**je Kostengruppe eine Ebene** (``kg444``, ``kg445`` …; EPH: ``H_445_BELEUCHTUNG``,
``K_444_INSTALLATIONSGERAETE``, ``A_444_VERLEGESYSTEME``). Die Kostengruppe geht vor allen
Namensgliedern; Sicherheitsbeleuchtung (``…_445_SICHERHEITSBEL``) ist eine eigene Ebene.
Diese Ebenen sind nur Anzeige – kein Leitungsnetz (``nur_ebene``).

Gebäudeautomation steht oft nur unter der Sammel-KG 480, dafür mit dem Thema im Layernamen
(``H_480_Feldgeraete``, ``K_480_Schaltschrank_E90``, ``A_480_CO-Warnanlage``) → **je Thema eine
Ebene** (``GA_THEMEN``); Schaltschränke mit und ohne Funktionserhalt teilen sich eine Ebene.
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

#: Ebenen je Kostengruppe (DIN 276) für Starkstrom, Fernmelde, Gebäudeautomation: KG -> (Name, Farbe).
#: Fehlt eine KG, gilt „…9 sonstiges“ der Gruppe; „445s“ = Sicherheitsbeleuchtung.
KG_EBENEN: dict[str, tuple[str, str]] = {
    "440": ("440 Starkstrom allgemein", "#8d6e63"),
    "441": ("441 Hoch-/Mittelspannung", "#c62828"),
    "442": ("442 Eigenstromversorgung", "#ef6c00"),
    "443": ("443 NS-Schaltanlagen", "#6a1b9a"),
    "444": ("444 NS-Installation", "#1565c0"),
    "445": ("445 Beleuchtung", "#f9a825"),
    "445s": ("445 Sicherheitsbeleuchtung", "#2e7d32"),
    "446": ("446 Blitzschutz/Erdung", "#5d4037"),
    "449": ("449 Starkstrom sonstiges", "#78909c"),
    "450": ("450 Fernmelde allgemein", "#8d6e63"),
    "451": ("451 Telekommunikation", "#00838f"),
    "452": ("452 Such-/Signalanlagen", "#ad1457"),
    "453": ("453 Zeitdienst", "#795548"),
    "454": ("454 Elektroakustik", "#3949ab"),
    "455": ("455 Antennen/AV", "#00897b"),
    "456": ("456 Gefahrenmelde/Alarm", "#d32f2f"),
    "457": ("457 Übertragungsnetze", "#455a64"),
    "459": ("459 Fernmelde sonstiges", "#78909c"),
    "480": ("480 Gebäudeautomation sonstiges", "#6a3fa0"),
    # Themen der Sammel-KG 480 (``GA_THEMEN``)
    "480feld": ("480 Feldgeräte", "#7b1fa2"),
    "480ezr": ("480 Einzelraumregelung", "#00897b"),
    "480ss": ("480 Schaltschränke", "#8e24aa"),
    "480bsk": ("480 BSK-Verteiler", "#c2185b"),
    "480co": ("480 CO-Warnanlage", "#e65100"),
    "480hupe": ("480 Hupen / Not-Aus", "#d32f2f"),
    "480nach": ("480 Nachströmung", "#0288d1"),
    "480zone": ("480 Regelzonen", "#9e9d24"),
    "480revi": ("480 Revisionsöffnungen", "#6d4c41"),
    "481": ("481 Automationssysteme", "#5e35b1"),
    "482": ("482 Schaltschränke/Leistungsteile", "#8e24aa"),
    "483": ("483 Zentrale Einrichtungen", "#3949ab"),
    "484": ("484 Raumautomation", "#00897b"),
    "485": ("485 Übertragungsnetze", "#455a64"),
    "489": ("489 Gebäudeautomation sonstiges", "#78909c"),
}
for _kg, (_name, _farbe) in KG_EBENEN.items():
    MEDIEN[f"kg{_kg}"] = (_name, _farbe, frozenset())
#: Plan-Ebenen an der Decke (Leuchten, Lautsprecher, Melder): ohne eigene Höhe im Plan bekommen sie in 3D
#: die Deckenhöhe aus den Deckenspiegeln (``hoehen.py``, ``geometrie_format.baue_ansicht``)
DECKEN_MEDIEN = frozenset({"kg445", "kg445s", "kg454", "kg456"})
#: … so weit unter der Deckenkote (m)
UNTER_DECKE = 0.05
#: Kostengruppen mit Ebene statt Medium (Starkstrom, Fernmelde, Gebäudeautomation)
_EBENEN_KG = re.compile(r"^4[458]\d$")
_SICHERHEITSBEL = ("SICHERHEITSBEL", "NOTBEL", "NOTLICHT")
#: Thema hinter der Sammel-KG 480 (Namensglieder dahinter, mit Leerzeichen verbunden) -> Ebene;
#: erster Treffer zählt (BSK-Verteiler vor Schaltschrank, Einzelraum-Schränke bleiben Einzelraumregelung)
GA_THEMEN: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\bBSK\b"), "480bsk"),
    (re.compile(r"EINZELRAUM|RAUMREGEL|RAUMAUTOMATION|\bERR\b|\bEZR\b"), "480ezr"),
    (re.compile(r"SCHALTSCHR|\bISP\b|\bASP\b"), "480ss"),
    (re.compile(r"\bCO2?\b|GASWARN|WARNANLAGE"), "480co"),
    (re.compile(r"HUPE|SIGNALGEBER|NOTAUS|\bNOT AUS\b"), "480hupe"),
    (re.compile(r"NACHSTR"), "480nach"),
    (re.compile(r"ZONE"), "480zone"),
    (re.compile(r"REVI"), "480revi"),
    (re.compile(r"FELDGER|F(UE|Ü)HLER|SENSOR|AKTOR"), "480feld"),
]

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


def kg_ebene(liste: list[str]) -> str | None:
    """Ebene je Kostengruppe (``kg445`` …) aus den Namensgliedern; None ohne KG 44x/45x/48x.
    Hinter der Sammel-KG 480 entscheidet das Thema (``kg480feld`` …)."""
    for i, g in enumerate(liste):
        if _EBENEN_KG.match(g):
            if g == "445" and any(x.startswith(_SICHERHEITSBEL) or x in ("SIBE", "SIBEL") for x in liste):
                return "kg445s"
            if g == "480":
                rest = " ".join(liste[i + 1:])
                for muster, schluessel in GA_THEMEN:
                    if muster.search(rest):
                        return f"kg{schluessel}"
            return f"kg{g}" if g in KG_EBENEN else f"kg{g[:2]}9"
    return None


def nur_ebene(schluessel: str | None) -> bool:
    """Ebene je Kostengruppe: nur Anzeige, kein Leitungsnetz."""
    return bool(schluessel) and schluessel.startswith("kg")


def medium(layer: str) -> str | None:
    """Schlüssel des Mediums (bzw. der KG-Ebene) oder None, wenn der Name keins verrät.

    Bei eingebundenen Plänen (``<datei>$0$<layer>``) zählt nur der Layer.
    """
    liste = glieder((layer or "").rsplit("$0$", 1)[-1])
    if (kg := kg_ebene(liste)) is not None:
        return kg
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
