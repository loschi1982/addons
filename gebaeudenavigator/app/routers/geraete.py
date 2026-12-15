"""Elektrogeräte aus den TGA-Plänen: je Geschoss für den Plan, Karte, Stromkreis, Verteiler."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from .. import db, geraete

router = APIRouter(prefix="/api/geraete")


@router.get("")
def liste(geschoss_id: int):
    with db.verbindung() as conn:
        if not conn.execute("SELECT 1 FROM geschosse WHERE id=?", (geschoss_id,)).fetchone():
            raise HTTPException(404, "Geschoss nicht gefunden.")
        return geraete.fuer_geschoss(conn, geschoss_id)


@router.get("/stromkreis")
def stromkreis(gebaeude_id: int, stromkreis: str):
    with db.verbindung() as conn:
        if not conn.execute("SELECT 1 FROM gebaeude WHERE id=?", (gebaeude_id,)).fetchone():
            raise HTTPException(404, "Gebäude nicht gefunden.")
        return geraete.stromkreis(conn, gebaeude_id, stromkreis)


@router.get("/verteiler/{bauteil_id}")
def am_verteiler(bauteil_id: int):
    with db.verbindung() as conn:
        erg = geraete.am_verteiler(conn, bauteil_id)
    if erg is None:
        raise HTTPException(404, "Bauteil nicht gefunden.")
    return erg


@router.get("/{geraet_id}")
def detail(geraet_id: int):
    with db.verbindung() as conn:
        erg = geraete.detail(conn, geraet_id)
    if erg is None:
        raise HTTPException(404, "Gerät nicht gefunden – der Plan wurde vielleicht neu eingelesen.")
    return erg
