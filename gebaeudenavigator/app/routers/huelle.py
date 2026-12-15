"""Außenhaut je Gebäude: laden, importieren (JSON), löschen, einzelne Höhenpunkte ändern."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import db, huelle
from ..auth import Benutzer, bearbeiter

router = APIRouter(prefix="/api/huelle")


class Hoehenpunkt(BaseModel):
    name: str = Field(default="", max_length=huelle.MAX_TEXT)
    x: float = Field(ge=-huelle.BEREICH, le=huelle.BEREICH)
    y: float = Field(ge=-huelle.BEREICH, le=huelle.BEREICH)
    z: float = Field(ge=-huelle.HOEHE, le=huelle.HOEHE)


def _gebaeude(conn, gebaeude_id: int) -> None:
    if not conn.execute("SELECT 1 FROM gebaeude WHERE id=?", (gebaeude_id,)).fetchone():
        raise HTTPException(404, "Gebäude nicht gefunden.")


@router.get("")
def laden(gebaeude_id: int):
    """Ganze Außenhaut (Kante, Punkte, Elemente, Dreiecke) – 404, wenn es keine gibt."""
    with db.verbindung() as conn:
        _gebaeude(conn, gebaeude_id)
        d = huelle.lade(conn, gebaeude_id)
    if d is None:
        raise HTTPException(404, "Keine Außenhaut.")
    return d


@router.get("/kurz")
def kurz(gebaeude_id: int):
    with db.verbindung() as conn:
        _gebaeude(conn, gebaeude_id)
        d = huelle.lade(conn, gebaeude_id)
    return huelle.zusammenfassung(d) if d else None


@router.put("")
def importieren(gebaeude_id: int, daten: dict, b: Benutzer = Depends(bearbeiter)):
    """Ersetzt die Außenhaut des Gebäudes (Format ``gn-huelle-1``)."""
    try:
        geprueft = huelle.pruefe(daten)
    except huelle.HuellenFehler as e:
        raise HTTPException(422, str(e)) from None
    with db.verbindung() as conn:
        _gebaeude(conn, gebaeude_id)
        return huelle.speichere(conn, gebaeude_id, geprueft, b.kurz)


@router.delete("")
def loeschen(gebaeude_id: int, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        _gebaeude(conn, gebaeude_id)
        conn.execute("DELETE FROM huelle WHERE gebaeude_id=?", (gebaeude_id,))
    return {"ok": True}


@router.post("/punkte")
def punkt_neu(gebaeude_id: int, p: Hoehenpunkt, b: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        _gebaeude(conn, gebaeude_id)
        try:
            return huelle.punkt_aendern(conn, gebaeude_id, b.kurz, neu=p.model_dump())
        except huelle.HuellenFehler as e:
            raise HTTPException(422, str(e)) from None


@router.delete("/punkte/{index}")
def punkt_loeschen(gebaeude_id: int, index: int, b: Benutzer = Depends(bearbeiter),
                   name: Optional[str] = None):
    """Höhenpunkt per Index; ``name`` (optional) schützt vor dem falschen, wenn sich die Liste geändert hat."""
    with db.verbindung() as conn:
        _gebaeude(conn, gebaeude_id)
        d = huelle.lade(conn, gebaeude_id)
        if d and name is not None and 0 <= index < len(d["punkte"]) and d["punkte"][index]["name"] != name:
            raise HTTPException(409, "Die Höhenpunkte wurden inzwischen geändert – bitte neu laden.")
        try:
            return huelle.punkt_aendern(conn, gebaeude_id, b.kurz, loeschen=index)
        except huelle.HuellenFehler as e:
            raise HTTPException(422, str(e)) from None
