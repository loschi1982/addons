"""Legenden: Symbolerklärung eines Plansatzes je Gebäude und Gewerk, als Bild (SVG) gezeigt.

Upload DWG/DXF → ``jobs.starte_legende`` (Unterprozess ``app.cad.legende``) → ``legende.svg.gz``.
Das Bild geht gepackt als ``application/octet-stream`` raus (wie die Plan-Ansichten; der Browser
entpackt selbst und zeigt es über eine blob:-URL in einem ``<img>``) – so wird es nie als
Dokument im HA-Ursprung geöffnet.
"""

from __future__ import annotations

import json
import re
import shutil
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import auslastung, db, gewerke, jobs
from ..auth import Benutzer, bearbeiter
from ..config import get_settings
from .plaene import _pruefe_format

router = APIRouter(prefix="/api/legenden")

MAX_LEGENDE_BYTES = 50 * 1024 * 1024


class LegendeAenderung(BaseModel):
    titel: str | None = Field(default=None, min_length=1, max_length=80)
    gewerke: list[str] | None = None


def _gewerke(liste: list[str]) -> list[str]:
    liste = [g.strip() for g in liste if g and g.strip()]
    falsch = [g for g in liste if g not in gewerke.SCHLUESSEL]
    if falsch:
        raise HTTPException(422, f"Unbekanntes Gewerk: {', '.join(falsch)}")
    return list(dict.fromkeys(liste))


def legende_kurz(row) -> dict:
    """Für die Szene und die Liste: ``stand`` ändert sich mit jeder neuen Umwandlung (Cache)."""
    d = {k: row[k] for k in ("id", "titel", "status", "fehlertext", "dateiname", "hochgeladen_von", "hochgeladen_am")}
    d["gewerke"] = json.loads(row["gewerke"] or "[]")
    d["vor"] = auslastung.vor("legende", row["id"]) if row["status"] == "neu" else None   # wartet: so viele davor
    d["meta"] = json.loads(row["meta"] or "null")
    bild = jobs.legenden_ordner(row["id"]) / "legende.svg.gz"
    d["stand"] = format(bild.stat().st_mtime_ns, "x") if row["status"] == "fertig" and bild.exists() else None
    return d


def _zeile(conn, lid: int):
    row = conn.execute("SELECT * FROM legenden WHERE id=?", (lid,)).fetchone()
    if row is None:
        raise HTTPException(404, "Legende nicht gefunden.")
    return row


@router.get("")
def liste(gebaeude_id: int):
    with db.verbindung() as conn:
        return [legende_kurz(r) for r in conn.execute(
            "SELECT * FROM legenden WHERE gebaeude_id=? ORDER BY titel, id", (gebaeude_id,))]


@router.post("", status_code=202)
async def hochladen(
    gebaeude_id: int = Form(...),
    titel: str = Form(..., min_length=1, max_length=80),
    gewerke_liste: str = Form("", alias="gewerke"),
    datei: UploadFile = File(...),
    b: Benutzer = Depends(bearbeiter),
):
    gew = _gewerke(gewerke_liste.split(","))
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", datei.filename or "legende")[:200]
    endung = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    with db.verbindung() as conn:
        if not conn.execute("SELECT 1 FROM gebaeude WHERE id=?", (gebaeude_id,)).fetchone():
            raise HTTPException(404, "Gebäude nicht gefunden.")
    tmp = get_settings().legenden_ordner / f"upload-{uuid.uuid4().hex}.tmp"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    groesse, kopf = 0, b""
    try:
        with tmp.open("wb") as fh:
            while chunk := await datei.read(1024 * 1024):
                if not kopf:
                    kopf = chunk[:4096]
                groesse += len(chunk)
                if groesse > MAX_LEGENDE_BYTES:
                    raise HTTPException(413, "Die Legende ist größer als 50 MB.")
                fh.write(chunk)
        _pruefe_format(endung, kopf)
        with db.verbindung() as conn:
            lid = conn.execute(
                "INSERT INTO legenden (gebaeude_id, titel, gewerke, dateiname, status, hochgeladen_von, hochgeladen_am) "
                "VALUES (?, ?, ?, ?, 'neu', ?, ?)",
                (gebaeude_id, titel.strip(), json.dumps(gew), name, b.kurz, db.jetzt()),
            ).lastrowid
        ordner = jobs.legenden_ordner(lid)
        shutil.rmtree(ordner, ignore_errors=True)    # verwaist (Datenbank zurückgesetzt)
        ordner.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp), ordner / f"quelle{endung}")
    finally:
        tmp.unlink(missing_ok=True)
    jobs.starte_legende(lid)
    return {"id": lid, "status": "laeuft"}


@router.get("/{lid}")
def legende(lid: int):
    with db.verbindung() as conn:
        return legende_kurz(_zeile(conn, lid))


@router.patch("/{lid}")
def aendern(lid: int, daten: LegendeAenderung, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        _zeile(conn, lid)
        if daten.titel is not None:
            conn.execute("UPDATE legenden SET titel=? WHERE id=?", (daten.titel.strip(), lid))
        if daten.gewerke is not None:
            conn.execute("UPDATE legenden SET gewerke=? WHERE id=?", (json.dumps(_gewerke(daten.gewerke)), lid))
        return legende_kurz(_zeile(conn, lid))


@router.post("/{lid}/konvertieren", status_code=202)
def neu_umwandeln(lid: int, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        if _zeile(conn, lid)["status"] in ("laeuft", "neu"):
            raise HTTPException(409, "Umwandlung läuft bereits oder wartet.")
    jobs.starte_legende(lid)
    return {"id": lid, "status": "laeuft"}


@router.delete("/{lid}")
def loeschen(lid: int, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        if _zeile(conn, lid)["status"] == "laeuft":
            raise HTTPException(409, "Umwandlung läuft noch.")
        conn.execute("DELETE FROM legenden WHERE id=?", (lid,))
    shutil.rmtree(jobs.legenden_ordner(lid), ignore_errors=True)
    return {"ok": True}


@router.get("/{lid}/bild")
def bild(lid: int):
    """SVG gepackt (gzip) – der Browser entpackt selbst (s. Moduldoku)."""
    pfad = jobs.legenden_ordner(lid) / "legende.svg.gz"
    if not pfad.exists():
        raise HTTPException(404, "Die Legende ist (noch) nicht umgewandelt.")
    return FileResponse(pfad, media_type="application/octet-stream",
                        headers={"Cache-Control": "private, max-age=86400", "Content-Disposition": "attachment"})
