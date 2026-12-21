"""Konvertierung als eigener Prozess: ``python -m app.cad.worker <eingabe> <ausgabeordner> [dwg2dxf]``.

ezdxf ist CPU-lastig und hält den GIL – im Hauptprozess würde es die API
blockieren. Der Worker schreibt nur Dateien (``roh.npz``, ``meta.json``,
``texte.json``, bei TGA-Plänen ``aks.json``) und meldet das Ergebnis als eine JSON-Zeile auf stdout.
Die DB schreibt ausschließlich der Hauptprozess.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path


class KonvertierungsFehler(Exception):
    pass


def dwg_zu_dxf(dwg2dxf: str, eingabe: Path, ziel: Path, timeout: int = 300) -> None:
    """Ruft LibreDWG ``dwg2dxf`` auf (``-y`` = überschreiben)."""
    try:
        lauf = subprocess.run(
            [dwg2dxf, "-y", "-o", str(ziel), str(eingabe)],
            # dwg2dxf meldet Layer-/Blocknamen im Zeichensatz der DWG (z. B. Latin-1 „ä“) –
            # strikt als UTF-8 gelesen brach die Umwandlung ab (EPH-Wasserplan OG11 auf HA)
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
    except FileNotFoundError as ex:
        raise KonvertierungsFehler("DWG-Konverter (dwg2dxf) nicht gefunden.") from ex
    except subprocess.TimeoutExpired as ex:
        raise KonvertierungsFehler(f"DWG-Umwandlung nach {timeout} s abgebrochen.") from ex
    if not ziel.exists() or ziel.stat().st_size == 0:
        meldung = (lauf.stderr or lauf.stdout or "").strip().splitlines()[-3:]
        raise KonvertierungsFehler(
            "DWG konnte nicht umgewandelt werden"
            + (f": {' | '.join(meldung)}" if meldung else ".")
            + " Ausweg: am PC mit dem kostenlosen ODA File Converter als DXF speichern und die DXF hochladen."
        )


def verarbeite(eingabe: Path, ausgabe: Path, dwg2dxf: str | None) -> dict:
    from .dxf_lesen import lese_dxf
    from .geometrie_format import speichere_roh

    t0 = time.time()
    endung = eingabe.suffix.lower()
    with tempfile.TemporaryDirectory() as tmp:
        if endung == ".dwg":
            if not dwg2dxf:
                raise KonvertierungsFehler(
                    "DWG-Umwandlung ist in dieser Installation nicht verfügbar – bitte DXF hochladen."
                )
            dxf = Path(tmp) / "plan.dxf"
            dwg_zu_dxf(dwg2dxf, eingabe, dxf)
        elif endung == ".dxf":
            dxf = eingabe
        else:
            raise KonvertierungsFehler(f"Unbekanntes Dateiformat „{endung}“ (erlaubt: .dwg, .dxf).")
        erg = lese_dxf(str(dxf))
    meta = speichere_roh(erg, ausgabe)
    meta["dauer_s"] = round(time.time() - t0, 1)
    (ausgabe / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return {"ok": True, "dauer_s": meta["dauer_s"]}


def main(argv: list[str]) -> int:
    from ..auslastung import als_hintergrund
    als_hintergrund()           # niedrige Priorität, bei Speichernot zuerst beendet (nicht HA)
    eingabe, ausgabe = Path(argv[1]), Path(argv[2])
    dwg2dxf = argv[3] if len(argv) > 3 and argv[3] else None
    try:
        ergebnis = verarbeite(eingabe, ausgabe, dwg2dxf)
    except KonvertierungsFehler as ex:
        ergebnis = {"ok": False, "fehler": str(ex)}
    except Exception as ex:  # unerwartet: knapp melden, Details ins Log
        import traceback

        traceback.print_exc(file=sys.stderr)
        ergebnis = {"ok": False, "fehler": f"Plan konnte nicht gelesen werden ({type(ex).__name__}: {ex})."}
    print(json.dumps(ergebnis, ensure_ascii=False))
    return 0 if ergebnis.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
