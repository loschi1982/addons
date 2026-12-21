"""Kopien der Datenbank: Liste, Kopie von Hand, Herunterladen, Zurücksetzen (nur Bearbeiter)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from .. import sicherung
from ..auth import Benutzer, bearbeiter

router = APIRouter(prefix="/api/sicherung")


@router.get("")
def liste(_: Benutzer = Depends(bearbeiter)):
    return sicherung.liste()


@router.post("", status_code=201)
def jetzt_kopieren(_: Benutzer = Depends(bearbeiter)):
    ziel = sicherung.kopie("hand")
    return {"name": ziel.name}


@router.get("/{name}")
def herunterladen(name: str, _: Benutzer = Depends(bearbeiter)):
    try:
        p = sicherung.pfad(name)
    except FileNotFoundError:
        raise HTTPException(404, "Kopie nicht gefunden.") from None
    # als Download, nie im Browser öffnen
    return FileResponse(p, media_type="application/octet-stream", filename=f"gebaeudenavigator-{name}")


@router.post("/{name}/zuruecksetzen")
def zuruecksetzen(name: str, b: Benutzer = Depends(bearbeiter)):
    try:
        return sicherung.zuruecksetzen(name, b.kurz)
    except FileNotFoundError:
        raise HTTPException(404, "Kopie nicht gefunden.") from None
    except sicherung.Konflikt as e:
        raise HTTPException(409, str(e)) from None
