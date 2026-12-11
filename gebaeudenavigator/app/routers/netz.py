"""Leitungsnetz aus den TGA-Plänen: Status, Neuberechnung, Bereich hinter einem Bauteil."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .. import netz
from ..auth import Benutzer, bearbeiter

router = APIRouter(prefix="/api/netz")


class Aufbau(BaseModel):
    gebaeude_id: int


def _status(gebaeude_id: int) -> dict:
    try:
        return netz.status(gebaeude_id)
    except netz.NetzFehlt as ex:
        raise HTTPException(404, str(ex)) from ex


@router.get("")
def status(gebaeude_id: int = Query(...)):
    return _status(gebaeude_id)


@router.post("/aufbauen", status_code=202)
def aufbauen(daten: Aufbau, b: Benutzer = Depends(bearbeiter)):
    st = _status(daten.gebaeude_id)
    if st["zustand"] == "keine_plaene":
        raise HTTPException(409, "Für dieses Gebäude gibt es keine umgewandelten TGA-Pläne.")
    netz.starte_aufbau(daten.gebaeude_id)
    return _status(daten.gebaeude_id)


@router.get("/bereich")
def bereich(gebaeude_id: int = Query(...), bauteil_id: int = Query(...), medium: str | None = Query(None, max_length=40),
            richtung: str = Query("auto", pattern="^(auto|umgekehrt|ganz)$")):
    st = _status(gebaeude_id)
    z = st["zustand"]
    if z == "keine_plaene":
        raise HTTPException(404, "Für dieses Gebäude gibt es keine umgewandelten TGA-Pläne.")
    if z == "veraltet" and not st["geplant"]:
        netz.starte_aufbau(gebaeude_id)          # neu rechnen, solange mit dem alten Netz antworten
        z = "laeuft"
    if netz.info(gebaeude_id) is None:
        if z == "fehler":
            raise HTTPException(409, f"Leitungsnetz konnte nicht berechnet werden: {st['fehler']}")
        if z == "fehlt":
            netz.starte_aufbau(gebaeude_id)
        return JSONResponse({"zustand": "laeuft"}, status_code=202)
    try:
        erg = netz.bereich(gebaeude_id, bauteil_id, medium=medium, richtung=richtung)
    except netz.NetzFehlt as ex:
        raise HTTPException(404, str(ex)) from ex
    except LookupError as ex:
        raise HTTPException(404, str(ex)) from ex
    erg["zustand"] = z
    erg["veraltet"] = z != "aktuell"
    return erg
