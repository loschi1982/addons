"""Klartextnamen für Anlagen: Vorschläge aus Plantexten und Energiemanager, Übernahme auf Knopfdruck."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from .. import anlagennamen, db, em, fluss, models, netz
from ..auth import Benutzer, bearbeiter

router = APIRouter(prefix="/api/anlagennamen")


def _gebaeude(conn, gid: int) -> None:
    if not conn.execute("SELECT 1 FROM gebaeude WHERE id=?", (gid,)).fetchone():
        raise HTTPException(404, "Gebäude nicht gefunden.")


@router.get("")
def vorschlaege(gebaeude_id: int):
    liste, em_fehler = [], None
    if em.konfiguriert():
        try:
            liste = em.zaehler_liste()
        except em.EmFehler as ex:          # ohne EM geht es auch, nur mit weniger Namen
            em_fehler = str(ex)
    with db.verbindung() as conn:
        _gebaeude(conn, gebaeude_id)
        texte = anlagennamen.lies_texte(conn, gebaeude_id)
        erg = anlagennamen.vorschlaege(conn, gebaeude_id, texte, liste)
    return {**erg, "plaene": len(texte), "em_fehler": em_fehler}


@router.post("")
def uebernehmen(daten: models.AnlagenNamen, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        _gebaeude(conn, daten.gebaeude_id)
        erg = anlagennamen.uebernimm(conn, daten.gebaeude_id, [n.model_dump() for n in daten.namen])
    if erg["uebernommen"] and netz.info(daten.gebaeude_id) is not None:
        fluss.plane_abgleich(daten.gebaeude_id)      # der Anlagenname kann die Luftart nennen (gewerke.luft_vorgabe)
    return erg
