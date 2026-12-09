"""Stammdaten: Gebäude, Geschosse, Bauteiltypen, Anlagen."""

from __future__ import annotations

import json
import re
import shutil

from fastapi import APIRouter, Depends, HTTPException

from .. import db, jobs, models
from ..auth import Benutzer, bearbeiter

router = APIRouter(prefix="/api")


def _aenderungen(daten: dict) -> dict:
    return {k: v for k, v in daten.items() if v is not None}


def _update(conn, tabelle: str, id_: int, felder: dict) -> None:
    if not felder:
        return
    spalten = ", ".join(f"{k}=?" for k in felder)
    conn.execute(f"UPDATE {tabelle} SET {spalten} WHERE id=?", (*felder.values(), id_))


# --- Gebäude ---------------------------------------------------------------

@router.get("/gebaeude")
def gebaeude_liste():
    with db.verbindung() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM gebaeude ORDER BY id")]


@router.post("/gebaeude", status_code=201)
def gebaeude_neu(daten: models.GebaeudeNeu, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        if conn.execute("SELECT 1 FROM gebaeude WHERE kurz=?", (daten.kurz.upper(),)).fetchone():
            raise HTTPException(409, "Kürzel ist schon vergeben.")
        cur = conn.execute(
            "INSERT INTO gebaeude (name, kurz, erstellt_am) VALUES (?, ?, ?)",
            (daten.name, daten.kurz.upper(), db.jetzt()),
        )
        return dict(conn.execute("SELECT * FROM gebaeude WHERE id=?", (cur.lastrowid,)).fetchone())


@router.patch("/gebaeude/{gid}")
def gebaeude_aendern(gid: int, daten: models.GebaeudeAenderung, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        _update(conn, "gebaeude", gid, _aenderungen(daten.model_dump()))
        row = conn.execute("SELECT * FROM gebaeude WHERE id=?", (gid,)).fetchone()
        if row is None:
            raise HTTPException(404, "Gebäude nicht gefunden.")
        return dict(row)


# --- Geschosse -------------------------------------------------------------

@router.post("/geschosse", status_code=201)
def geschoss_neu(daten: models.GeschossNeu, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        if not conn.execute("SELECT 1 FROM gebaeude WHERE id=?", (daten.gebaeude_id,)).fetchone():
            raise HTTPException(404, "Gebäude nicht gefunden.")
        if conn.execute(
            "SELECT 1 FROM geschosse WHERE gebaeude_id=? AND kurz=?", (daten.gebaeude_id, daten.kurz)
        ).fetchone():
            raise HTTPException(409, f"Geschoss „{daten.kurz}“ gibt es schon.")
        cur = conn.execute(
            "INSERT INTO geschosse (gebaeude_id, name, kurz, sortierung, hoehe_m, geschosshoehe_m) VALUES (?,?,?,?,?,?)",
            (daten.gebaeude_id, daten.name, daten.kurz, daten.sortierung, daten.hoehe_m, daten.geschosshoehe_m),
        )
        return dict(conn.execute("SELECT * FROM geschosse WHERE id=?", (cur.lastrowid,)).fetchone())


@router.patch("/geschosse/{gid}")
def geschoss_aendern(gid: int, daten: models.GeschossAenderung, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        row = conn.execute("SELECT * FROM geschosse WHERE id=?", (gid,)).fetchone()
        if row is None:
            raise HTTPException(404, "Geschoss nicht gefunden.")
        felder = _aenderungen(daten.model_dump())
        if "kurz" in felder and conn.execute(
            "SELECT 1 FROM geschosse WHERE gebaeude_id=? AND kurz=? AND id<>?", (row["gebaeude_id"], felder["kurz"], gid)
        ).fetchone():
            raise HTTPException(409, f"Geschoss „{felder['kurz']}“ gibt es schon.")
        _update(conn, "geschosse", gid, felder)
        return dict(conn.execute("SELECT * FROM geschosse WHERE id=?", (gid,)).fetchone())


@router.delete("/geschosse/{gid}")
def geschoss_loeschen(gid: int, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        if conn.execute("SELECT 1 FROM bauteile WHERE geschoss_id=? AND status<>'entfernt'", (gid,)).fetchone():
            raise HTTPException(409, "Im Geschoss sind noch Bauteile gesetzt.")
        if conn.execute("SELECT 1 FROM bauteile WHERE geschoss_id=?", (gid,)).fetchone():
            raise HTTPException(409, "Im Geschoss gibt es entfernte Bauteile mit Historie – Geschoss bitte behalten.")
        plan_ids = [r["id"] for r in conn.execute("SELECT id FROM plaene WHERE geschoss_id=?", (gid,))]
        conn.execute("DELETE FROM raeume WHERE geschoss_id=?", (gid,))
        conn.execute("DELETE FROM tueren WHERE geschoss_id=?", (gid,))
        conn.execute("DELETE FROM plaene WHERE geschoss_id=?", (gid,))
        conn.execute("DELETE FROM geschosse WHERE id=?", (gid,))
    for pid in plan_ids:
        shutil.rmtree(jobs.plan_ordner(pid), ignore_errors=True)
    return {"ok": True}


# --- Bauteiltypen ----------------------------------------------------------

def _typ(row) -> dict:
    d = dict(row)
    d["felder"] = json.loads(d["felder"] or "[]")
    return d


@router.get("/typen")
def typen():
    with db.verbindung() as conn:
        return [_typ(r) for r in conn.execute("SELECT * FROM bauteiltypen ORDER BY sortierung, name")]


@router.post("/typen", status_code=201)
def typ_neu(daten: models.TypNeu, _: Benutzer = Depends(bearbeiter)):
    basis = re.sub(r"[^a-z0-9]+", "_", daten.name.lower()).strip("_") or "typ"
    with db.verbindung() as conn:
        schluessel, n = basis, 1
        while conn.execute("SELECT 1 FROM bauteiltypen WHERE schluessel=?", (schluessel,)).fetchone():
            n += 1
            schluessel = f"{basis}_{n}"
        sort = conn.execute("SELECT COALESCE(MAX(sortierung), 0) + 10 FROM bauteiltypen").fetchone()[0]
        cur = conn.execute(
            "INSERT INTO bauteiltypen (schluessel, name, gewerk, symbol, farbe, felder, sortierung) VALUES (?,?,?,?,?,?,?)",
            (schluessel, daten.name, daten.gewerk, daten.symbol, daten.farbe, json.dumps(daten.felder, ensure_ascii=False), sort),
        )
        return _typ(conn.execute("SELECT * FROM bauteiltypen WHERE id=?", (cur.lastrowid,)).fetchone())


@router.patch("/typen/{tid}")
def typ_aendern(tid: int, daten: models.TypAenderung, _: Benutzer = Depends(bearbeiter)):
    felder = _aenderungen(daten.model_dump())
    if "felder" in felder:
        felder["felder"] = json.dumps(felder["felder"], ensure_ascii=False)
    with db.verbindung() as conn:
        _update(conn, "bauteiltypen", tid, felder)
        row = conn.execute("SELECT * FROM bauteiltypen WHERE id=?", (tid,)).fetchone()
        if row is None:
            raise HTTPException(404, "Typ nicht gefunden.")
        return _typ(row)


# --- Anlagen ---------------------------------------------------------------

@router.get("/anlagen")
def anlagen(gebaeude_id: int):
    with db.verbindung() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM anlagen WHERE gebaeude_id=? ORDER BY name", (gebaeude_id,))]


@router.post("/anlagen", status_code=201)
def anlage_neu(daten: models.AnlageNeu, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        if not conn.execute("SELECT 1 FROM gebaeude WHERE id=?", (daten.gebaeude_id,)).fetchone():
            raise HTTPException(404, "Gebäude nicht gefunden.")
        cur = conn.execute(
            "INSERT INTO anlagen (gebaeude_id, name, gewerk, farbe, beschreibung) VALUES (?,?,?,?,?)",
            (daten.gebaeude_id, daten.name, daten.gewerk, daten.farbe, daten.beschreibung),
        )
        return dict(conn.execute("SELECT * FROM anlagen WHERE id=?", (cur.lastrowid,)).fetchone())


@router.patch("/anlagen/{aid}")
def anlage_aendern(aid: int, daten: models.AnlageAenderung, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        _update(conn, "anlagen", aid, _aenderungen(daten.model_dump()))
        row = conn.execute("SELECT * FROM anlagen WHERE id=?", (aid,)).fetchone()
        if row is None:
            raise HTTPException(404, "Anlage nicht gefunden.")
        return dict(row)


@router.delete("/anlagen/{aid}")
def anlage_loeschen(aid: int, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        conn.execute("UPDATE bauteile SET anlage_id=NULL WHERE anlage_id=?", (aid,))
        conn.execute("DELETE FROM anlagen WHERE id=?", (aid,))
    return {"ok": True}
