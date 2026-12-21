"""Legende als Bild: ``python -m app.cad.legende <eingabe> <ausgabeordner> [dwg2dxf]`` (``--selbsttest`` beim Image-Bau).

Eine Legende (Symbolerklärung eines Plansatzes) ist keine Plan-Ebene, sondern wird als Bild
gezeigt: DWG/DXF → SVG über das Zeichnungs-Addon von ezdxf. Texte werden dabei zu Pfaden
(braucht eine Schrift im Container; Arial fällt auf DejaVu Sans Condensed zurück), der
Hintergrund ist schwarz wie im CAD – die Planfarben sind dafür gewählt (Farbe 7 = weiß).

Linienbreiten: ezdxf rechnet sie in Seiten-Millimeter um; im Browser wird die Legende aber
stark gezoomt, dünne Linien verschwänden beim Einpassen. Daher bekommen alle Striche
``vector-effect: non-scaling-stroke`` und eine Breite von 1–4 Pixeln (relativ zur dünnsten).

Ausgabe: ``legende.svg.gz`` im Ausgabeordner, letzte Zeile auf stdout = JSON
(``ok``, ``breite``/``hoehe`` der viewBox, ``bytes``, ``dauer_s``).
"""

from __future__ import annotations

import gzip
import json
import re
import sys
import tempfile
import time
from pathlib import Path

from .worker import KonvertierungsFehler, dwg_zu_dxf

#: Ist der Modellbereich so leer, steht die Legende im Papierbereich (Layout mit den meisten Objekten)
MIN_MODELL = 20
MAX_SVG_BYTES = 60 * 1024 * 1024
_STRICH = re.compile(r"stroke-width:\s*([0-9.]+)")


def zeichne(doc) -> str:
    """SVG-Text der Legende (schwarzer Hintergrund, Planfarben)."""
    from ezdxf.addons.drawing import Frontend, RenderContext, config, layout, svg

    ziel = doc.modelspace()
    if len(ziel) < MIN_MODELL:
        papier = [l for l in doc.layouts if not l.is_modelspace]
        if papier and max(len(l) for l in papier) > len(ziel):
            ziel = max(papier, key=len)
    if len(ziel) == 0:
        raise KonvertierungsFehler("Die Zeichnung ist leer.")
    backend = svg.SVGBackend()
    cfg = config.Configuration(background_policy=config.BackgroundPolicy.BLACK)
    Frontend(RenderContext(doc), backend, config=cfg).draw_layout(ziel)
    return backend.get_string(layout.Page(0, 0, layout.Units.mm, margins=layout.Margins.all(2)),
                              settings=layout.Settings(fit_page=False, scale=1.0))


def feste_striche(text: str) -> str:
    """Strichbreiten in Bildschirm-Pixeln, unabhängig vom Zoom (s. Moduldoku)."""
    breiten = [float(w) for w in _STRICH.findall(text) if float(w) > 0]
    if not breiten:
        return text
    duennste = min(breiten)

    def ersetze(m: re.Match) -> str:
        px = min(4.0, max(1.0, float(m.group(1)) / duennste))
        return f"stroke-width: {px:.1f}px; vector-effect: non-scaling-stroke"
    return _STRICH.sub(ersetze, text)


def ausmass(text: str) -> tuple[float, float]:
    m = re.search(r'viewBox="0 0 ([0-9.]+) ([0-9.]+)"', text[:2000])
    return (float(m.group(1)), float(m.group(2))) if m else (0.0, 0.0)


def verarbeite(eingabe: Path, ausgabe: Path, dwg2dxf: str | None) -> dict:
    import ezdxf
    from ezdxf import recover

    t0 = time.time()
    ausgabe.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        dxf = eingabe
        if eingabe.suffix.lower() == ".dwg":
            if not dwg2dxf:
                raise KonvertierungsFehler("DWG-Konverter (dwg2dxf) nicht verfügbar – bitte als DXF hochladen.")
            dxf = Path(tmp) / "legende.dxf"
            dwg_zu_dxf(dwg2dxf, eingabe, dxf)
        try:
            doc = ezdxf.readfile(dxf)
        except ezdxf.DXFStructureError:
            doc, _ = recover.readfile(dxf)
        text = feste_striche(zeichne(doc))
    daten = text.encode("utf-8")
    if len(daten) > MAX_SVG_BYTES:
        raise KonvertierungsFehler(f"Die Legende ergibt ein zu großes Bild ({len(daten) // 2**20} MB).")
    (ausgabe / "legende.svg.gz").write_bytes(gzip.compress(daten, 6))
    breite, hoehe = ausmass(text)
    return {"ok": True, "breite": breite, "hoehe": hoehe, "bytes": len(daten), "dauer_s": round(time.time() - t0, 1)}


def selbsttest() -> str | None:
    """Für den Image-Bau: läuft das Zeichnungs-Addon (braucht Pillow) und wird Text gezeichnet (Schrift)?
    Rückgabe: Fehlertext oder None."""
    import ezdxf

    def svg(mit_text: bool) -> str:
        doc = ezdxf.new("R2010")
        m = doc.modelspace()
        m.add_line((0, 0), (40, 0))
        if mit_text:
            m.add_text("Legende Steckdose", height=2.5, dxfattribs={"insert": (0, 2)})
        return zeichne(doc)
    try:
        ohne, mit = svg(False), svg(True)
    except Exception as ex:
        return f"Zeichnen fehlgeschlagen – {type(ex).__name__}: {ex}"
    if len(mit) < len(ohne) + 500:
        return "Text wird nicht gezeichnet – keine Schrift gefunden (Paket font-dejavu?)."
    return None


def main(argv: list[str]) -> int:
    from ..auslastung import als_hintergrund
    als_hintergrund()           # niedrige Priorität, bei Speichernot zuerst beendet (nicht HA)
    if len(argv) > 1 and argv[1] == "--selbsttest":
        fehler = selbsttest()
        print(fehler or "Legenden-Selbsttest ok")
        return 1 if fehler else 0
    eingabe, ausgabe = Path(argv[1]), Path(argv[2])
    dwg2dxf = argv[3] if len(argv) > 3 and argv[3] else None
    try:
        ergebnis = verarbeite(eingabe, ausgabe, dwg2dxf)
    except KonvertierungsFehler as ex:
        ergebnis = {"ok": False, "fehler": str(ex)}
    except Exception as ex:  # Unterprozess: immer ein lesbares Ergebnis liefern
        ergebnis = {"ok": False, "fehler": f"{type(ex).__name__}: {ex}"}
    print(json.dumps(ergebnis, ensure_ascii=False))
    return 0 if ergebnis.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
