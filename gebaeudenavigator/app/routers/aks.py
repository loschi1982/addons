"""AKS: Katalog hochladen, Import aus TGA-Plänen (Vorschau + Ausführen)."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from .. import aks_import, db, fluss, models, netz, zusammenhaenge
from ..aks_katalog import lese_katalog
from ..auth import Benutzer, bearbeiter

router = APIRouter(prefix="/api/aks")

MAX_KATALOG_BYTES = 10 * 1024 * 1024


def _katalog_info(conn) -> dict:
    zahlen = {r["art"]: r["n"] for r in conn.execute("SELECT art, COUNT(*) AS n FROM aks_katalog GROUP BY art")}
    row = conn.execute("SELECT wert FROM einstellungen WHERE schluessel='aks_katalog'").fetchone()
    info = json.loads(row["wert"]) if row else {}
    return {"vorhanden": bool(zahlen), "anlagen": zahlen.get("anlage", 0), "teilanlagen": zahlen.get("teilanlage", 0),
            "komponenten": zahlen.get("komponente", 0), **info}


@router.get("/katalog")
def katalog():
    with db.verbindung() as conn:
        return _katalog_info(conn)


@router.post("/katalog")
def katalog_hochladen(datei: UploadFile = File(...), b: Benutzer = Depends(bearbeiter)):
    daten = datei.file.read(MAX_KATALOG_BYTES + 1)
    if len(daten) > MAX_KATALOG_BYTES:
        raise HTTPException(413, "Katalog ist größer als 10 MB.")
    if not daten.startswith(b"PK\x03\x04"):
        raise HTTPException(415, "Bitte die Excel-Datei (.xlsx) hochladen.")
    try:
        zeilen = lese_katalog(daten)
    except ValueError as ex:
        raise HTTPException(422, str(ex)) from ex
    with db.verbindung() as conn:
        conn.execute("DELETE FROM aks_katalog")
        conn.executemany("INSERT INTO aks_katalog (art, anlage, kuerzel, name, kg, fm) VALUES (?,?,?,?,?,?)", zeilen)
        info = {"dateiname": (datei.filename or "")[:200], "hochgeladen_von": b.kurz, "hochgeladen_am": db.jetzt()}
        conn.execute("INSERT OR REPLACE INTO einstellungen (schluessel, wert) VALUES ('aks_katalog', ?)",
                     (json.dumps(info, ensure_ascii=False),))
        return _katalog_info(conn)


def _lauf(conn, daten: models.AksImport, b: Benutzer) -> dict:
    try:
        return aks_import.fuehre_aus(conn, daten.gebaeude_id, daten.produkte, b.kurz)
    except LookupError as ex:
        raise HTTPException(404, str(ex)) from ex
    except ValueError as ex:
        raise HTTPException(409, str(ex)) from ex


@router.post("/vorschau")
def vorschau(daten: models.AksImport, b: Benutzer = Depends(bearbeiter)):
    """Was ein Import jetzt tun würde – ändert nichts."""
    with db.probelauf() as conn:
        return _lauf(conn, daten, b)


@router.post("/import")
def importieren(daten: models.AksImport, b: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        erg = _lauf(conn, daten, b)
        erg["zusammenhaenge"] = zusammenhaenge.abgleichen(conn, daten.gebaeude_id)
    if netz.info(daten.gebaeude_id) is not None:      # neue/verschobene Bauteile → Verknüpfungen neu ableiten
        fluss.plane_abgleich(daten.gebaeude_id, 5.0)
    return erg
