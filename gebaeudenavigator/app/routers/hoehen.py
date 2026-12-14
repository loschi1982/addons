"""Höhen aus Deckenspiegeln: Vorschläge je Geschoss, übernehmen, Bauteile an die Decke."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from .. import db, hoehen, models
from ..auth import Benutzer, bearbeiter

router = APIRouter(prefix="/api/hoehen")


def _gebaeude(conn, gid: int) -> None:
    if not conn.execute("SELECT 1 FROM gebaeude WHERE id=?", (gid,)).fetchone():
        raise HTTPException(404, "Gebäude nicht gefunden.")


@router.get("")
def stand(gebaeude_id: int):
    with db.verbindung() as conn:
        _gebaeude(conn, gebaeude_id)
        geschosse = hoehen.als_json(hoehen.auswerten(conn, gebaeude_id))
        bauteile = hoehen.bauteile_an_die_decke(conn, gebaeude_id, "", nur_zaehlen=True)
    return {"geschosse": geschosse, "bauteile": bauteile,
            "deckenspiegel": sum(g["plaene"] for g in geschosse)}


@router.post("/uebernehmen")
def uebernehmen(daten: models.HoehenUebernahme, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        _gebaeude(conn, daten.gebaeude_id)
        n = hoehen.uebernehmen(conn, daten.gebaeude_id, daten.geschoss_ids)
    return {"geschosse": n}


@router.post("/bauteile")
def bauteile_an_die_decke(daten: models.GebaeudeAuswahl, b: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        _gebaeude(conn, daten.gebaeude_id)
        return hoehen.bauteile_an_die_decke(conn, daten.gebaeude_id, b.kurz)
