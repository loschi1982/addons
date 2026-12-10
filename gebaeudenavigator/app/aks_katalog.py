"""AKS-Stammdatenkatalog (Excel) einlesen: Kürzel -> Klartext je Anlage.

Erwartet wird eine Tabelle mit einer Kopfzeile, in der die Spalten
„Kurzzeichen Anlage“, „Kurzzeichen Teilanlage“ und „Kurzzeichen Komponente“
stehen; rechts daneben jeweils die Bezeichnung. Optional „Kostengruppe“ (DIN 276)
und FM-Spalten (Kreuze) zwischen der Komponenten-Bezeichnung und „Bemerkung“.

Teilanlagen und Komponenten stehen je Anlage **nebeneinander** (nicht verschachtelt):
eine Zeile kann eine Teilanlage und eine Komponente zugleich enthalten. Die Anlage gilt,
bis die nächste kommt. Mehrfache Kürzel je Anlage: der erste Eintrag zählt.

Der Katalog liegt nur in der Datenbank des Add-ons (nicht im Repository).
"""

from __future__ import annotations

import io
import re

MAX_ZEILEN = 20000
_KUERZEL = re.compile(r"^[A-Z0-9]{2,4}$")
_NICHT_FM = ("bemerkung", "status", "geändert", "geaendert")


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return " ".join(str(v).split())


def _kopf(zeilen: list[tuple]) -> tuple[int, dict] | None:
    """Kopfzeile + Spaltenindizes finden (in den ersten 30 Zeilen)."""
    for i, z in enumerate(zeilen[:30]):
        k = {j: _text(c).lower() for j, c in enumerate(z)}
        anl = [j for j, t in k.items() if "kurzzeichen" in t and "anlage" in t and "teil" not in t]
        tei = [j for j, t in k.items() if "kurzzeichen" in t and "teilanlage" in t]
        kom = [j for j, t in k.items() if "kurzzeichen" in t and "komponente" in t]
        if anl and tei and kom:
            kg = next((j for j, t in k.items() if "kostengruppe" in t), None)
            ende = next((j for j, t in k.items() if j > kom[0] + 1 and "bemerkung" in t), len(z))
            fm = [j for j in range(kom[0] + 2, ende) if k.get(j) and not any(w in k[j] for w in _NICHT_FM)]
            return i, {"kg": kg, "anl": anl[0], "tei": tei[0], "kom": kom[0], "fm": fm}
    return None


def lese_katalog(daten: bytes) -> list[tuple[str, str, str, str, str, int]]:
    """Liefert Zeilen ``(art, anlage, kuerzel, name, kg, fm)``.

    Wirft ``ValueError`` mit verständlicher Meldung, wenn die Datei nicht passt.
    """
    import openpyxl  # erst hier: wird nur beim Katalog-Upload gebraucht

    try:
        wb = openpyxl.load_workbook(io.BytesIO(daten), read_only=True, data_only=True)
    except Exception as ex:
        raise ValueError(f"Datei ist keine lesbare Excel-Arbeitsmappe ({type(ex).__name__}).") from ex
    try:
        blaetter = sorted(wb.worksheets, key=lambda ws: ws.title.lower() != "stammdaten")
        for ws in blaetter:
            zeilen = []
            for n, z in enumerate(ws.iter_rows(values_only=True)):
                if n >= MAX_ZEILEN:
                    break
                zeilen.append(z)
            kopf = _kopf(zeilen)
            if kopf is None:
                continue
            return _zeilen(zeilen[kopf[0] + 1:], kopf[1])
    finally:
        wb.close()
    raise ValueError("Keine Tabelle mit den Spalten „Kurzzeichen Anlage / Teilanlage / Komponente“ gefunden.")


def _zeilen(zeilen: list[tuple], sp: dict) -> list[tuple[str, str, str, str, str, int]]:
    def zelle(z, j):
        return _text(z[j]) if j is not None and j < len(z) else ""

    erg: dict[tuple[str, str, str], tuple] = {}
    kg = anlage = ""
    for z in zeilen:
        if sp["kg"] is not None and zelle(z, sp["kg"]):
            kg = zelle(z, sp["kg"])
        a = zelle(z, sp["anl"]).upper()
        if a:
            if not _KUERZEL.match(a):
                anlage = ""
                continue
            anlage = a
            erg.setdefault(("anlage", a, a), ("anlage", a, a, zelle(z, sp["anl"] + 1), kg, 0))
        if not anlage:
            continue
        t = zelle(z, sp["tei"]).upper()
        if _KUERZEL.match(t):
            erg.setdefault(("teilanlage", anlage, t), ("teilanlage", anlage, t, zelle(z, sp["tei"] + 1), kg, 0))
        k = zelle(z, sp["kom"]).upper()
        if _KUERZEL.match(k):
            fm = int(any(zelle(z, j) for j in sp["fm"]))
            erg.setdefault(("komponente", anlage, k), ("komponente", anlage, k, zelle(z, sp["kom"] + 1), kg, fm))
    if not erg:
        raise ValueError("Die Tabelle enthält keine Kürzel.")
    return list(erg.values())
