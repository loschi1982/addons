"""Stammdaten: Gebäude, Geschosse, Bauteiltypen, Anlagen."""

from __future__ import annotations

import json
import re
import shutil
import threading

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

# Kennungen und Etiketten tragen das Kürzel (LH-0042) – sobald eine vergeben ist,
# bleibt das Kürzel fest. Gelöscht werden nur leere Gebäude, das letzte nie.
_GEBAEUDE_SQL = """
    SELECT g.*,
      (SELECT COUNT(*) FROM geschosse x WHERE x.gebaeude_id = g.id) AS anzahl_geschosse,
      (SELECT COUNT(*) FROM bauteile x WHERE x.gebaeude_id = g.id AND x.status <> 'entfernt') AS anzahl_bauteile,
      (SELECT COUNT(*) FROM anlagen x WHERE x.gebaeude_id = g.id) AS anzahl_anlagen,
      (g.zaehler > 0
        OR EXISTS (SELECT 1 FROM bauteile x WHERE x.gebaeude_id = g.id)
        OR EXISTS (SELECT 1 FROM vorrat x WHERE x.gebaeude_id = g.id)) AS kurz_fest
    FROM gebaeude g"""


def _gebaeude(conn, gid: int) -> dict:
    row = conn.execute(_GEBAEUDE_SQL + " WHERE g.id=?", (gid,)).fetchone()
    if row is None:
        raise HTTPException(404, "Gebäude nicht gefunden.")
    d = dict(row)
    d["kurz_fest"] = bool(d["kurz_fest"])
    return d


def _kurz_frei(conn, kurz: str, ausser: int | None = None) -> None:
    if conn.execute("SELECT 1 FROM gebaeude WHERE kurz=? AND id IS NOT ?", (kurz, ausser)).fetchone():
        raise HTTPException(409, f"Kürzel {kurz} ist schon vergeben.")


@router.get("/gebaeude")
def gebaeude_liste():
    with db.verbindung() as conn:
        return [_gebaeude(conn, r["id"]) for r in conn.execute("SELECT id FROM gebaeude ORDER BY name, id")]


@router.post("/gebaeude", status_code=201)
def gebaeude_neu(daten: models.GebaeudeNeu, _: Benutzer = Depends(bearbeiter)):
    kurz = daten.kurz.upper()
    with db.verbindung() as conn:
        _kurz_frei(conn, kurz)
        cur = conn.execute(
            "INSERT INTO gebaeude (name, kurz, erstellt_am) VALUES (?, ?, ?)",
            (daten.name.strip(), kurz, db.jetzt()),
        )
        return _gebaeude(conn, cur.lastrowid)


@router.patch("/gebaeude/{gid}")
def gebaeude_aendern(gid: int, daten: models.GebaeudeAenderung, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        alt = _gebaeude(conn, gid)
        felder = {}
        if daten.name is not None:
            felder["name"] = daten.name.strip()
        if daten.kurz is not None and daten.kurz.upper() != alt["kurz"]:
            kurz = daten.kurz.upper()
            if alt["kurz_fest"]:
                raise HTTPException(
                    409, f"Kürzel {alt['kurz']} steht schon in Kennungen bzw. auf Etiketten und bleibt fest.")
            _kurz_frei(conn, kurz, ausser=gid)
            felder["kurz"] = kurz
        _update(conn, "gebaeude", gid, felder)
        return _gebaeude(conn, gid)


@router.delete("/gebaeude/{gid}")
def gebaeude_loeschen(gid: int, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        g = _gebaeude(conn, gid)
        if conn.execute("SELECT COUNT(*) FROM gebaeude").fetchone()[0] <= 1:
            raise HTTPException(409, "Das letzte Gebäude kann nicht gelöscht werden.")
        rest = [
            f"{n} {wort}" for n, wort in (
                (g["anzahl_geschosse"], "Geschoss(e)"),
                (conn.execute("SELECT COUNT(*) FROM bauteile WHERE gebaeude_id=?", (gid,)).fetchone()[0],
                 "Bauteil(e) (auch entfernte)"),
                (g["anzahl_anlagen"], "Anlage(n)"),
                (conn.execute("SELECT COUNT(*) FROM vorrat WHERE gebaeude_id=?", (gid,)).fetchone()[0],
                 "Etikett(en) im Vorrat"),
            ) if n
        ]
        if rest:
            raise HTTPException(409, f"Gebäude ist nicht leer: {', '.join(rest)}.")
        legenden = [r["id"] for r in conn.execute("SELECT id FROM legenden WHERE gebaeude_id=?", (gid,))]
        conn.execute("DELETE FROM gebaeude WHERE id=?", (gid,))       # Legenden fallen per FK mit weg
    for lid in legenden:
        shutil.rmtree(jobs.legenden_ordner(lid), ignore_errors=True)
    return {"ok": True}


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
            "INSERT INTO geschosse (gebaeude_id, name, kurz, sortierung, hoehe_m, geschosshoehe_m, auf_dach) "
            "VALUES (?,?,?,?,?,?,?)",
            (daten.gebaeude_id, daten.name, daten.kurz, daten.sortierung, daten.hoehe_m, daten.geschosshoehe_m,
             int(daten.auf_dach)),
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
        neu = dict(conn.execute("SELECT * FROM geschosse WHERE id=?", (gid,)).fetchone())
        # ohne eigene OKFF-Kote rechnet die Deckenhöhe mit der Geschosshöhe → Decken-Ebenen neu bauen
        ds = abs(neu["hoehe_m"] - row["hoehe_m"]) > 1e-6 and conn.execute(
            "SELECT 1 FROM plaene WHERE geschoss_id=? AND art='deckenspiegel' AND status='fertig'", (gid,)).fetchone()
    if ds:
        from .. import hoehen
        threading.Thread(target=hoehen.ansichten_neu, args=(gid,), daemon=True).start()
    return neu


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
    d["an_decke"] = bool(d.get("an_decke"))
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
            "INSERT INTO bauteiltypen (schluessel, name, gewerk, symbol, farbe, felder, sortierung, an_decke) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (schluessel, daten.name, daten.gewerk, daten.symbol, daten.farbe, json.dumps(daten.felder, ensure_ascii=False), sort,
             int(daten.an_decke)),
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

# Anlagen bilden einen Baum: Anlage → Teilanlage → … (eltern_id). Bauteile können
# an jeder Ebene hängen. Die Gliederungsnummer (1, 1.1, 1.2.3) ergibt sich im
# Browser aus der Reihenfolge (sortierung je Ebene).

MAX_EBENEN = 8
# Bauteile einmal für alle zählen: je Anlage gezählt lief die Liste bei 3000 Anlagen und 15 000 Bauteilen über 30 s
_ANLAGEN_SQL = (
    "SELECT a.*, COALESCE(n.anzahl, 0) AS bauteile FROM anlagen a LEFT JOIN (SELECT anlage_id, COUNT(*) AS anzahl "
    "FROM bauteile WHERE status <> 'entfernt' AND anlage_id IS NOT NULL GROUP BY anlage_id) n ON n.anlage_id = a.id "
    "WHERE {bedingung} ORDER BY a.sortierung, a.name, a.id"
)


def _anlage(conn, aid: int) -> dict:
    row = conn.execute(_ANLAGEN_SQL.format(bedingung="a.id=?"), (aid,)).fetchone()
    if row is None:
        raise HTTPException(404, "Anlage nicht gefunden.")
    return dict(row)


def _ebene(conn, aid: int) -> int:
    """1 = oberste Ebene."""
    return conn.execute(
        "WITH RECURSIVE k(id, eltern_id, n) AS (SELECT id, eltern_id, 1 FROM anlagen WHERE id=? "
        "UNION ALL SELECT a.id, a.eltern_id, k.n + 1 FROM anlagen a JOIN k ON a.id = k.eltern_id WHERE k.n < 64) "
        "SELECT MAX(n) FROM k", (aid,)).fetchone()[0] or 0


def _unterbaum(conn, aid: int) -> dict[int, int]:
    """Anlage selbst + alle Teilanlagen -> relative Tiefe (0 = sie selbst)."""
    return {r[0]: r[1] for r in conn.execute(
        "WITH RECURSIVE b(id, n) AS (SELECT id, 0 FROM anlagen WHERE id=? "
        "UNION ALL SELECT a.id, b.n + 1 FROM anlagen a JOIN b ON a.eltern_id = b.id WHERE b.n < 64) "
        "SELECT id, MIN(n) FROM b GROUP BY id", (aid,))}


def _naechste_sortierung(conn, gebaeude_id: int, eltern_id: int | None) -> int:
    return conn.execute("SELECT COALESCE(MAX(sortierung) + 1, 0) FROM anlagen WHERE gebaeude_id=? AND eltern_id IS ?",
                        (gebaeude_id, eltern_id)).fetchone()[0]


def _pruefe_eltern(conn, gebaeude_id: int, eltern_id: int, aid: int | None = None) -> None:
    eltern = conn.execute("SELECT gebaeude_id FROM anlagen WHERE id=?", (eltern_id,)).fetchone()
    if eltern is None or eltern[0] != gebaeude_id:
        raise HTTPException(422, "Übergeordnete Anlage nicht gefunden.")
    unten = 1
    if aid is not None:
        teil = _unterbaum(conn, aid)
        if eltern_id in teil:
            raise HTTPException(422, "Eine Anlage kann nicht unter sich selbst oder einer ihrer Teilanlagen hängen.")
        unten = max(teil.values()) + 1
    if _ebene(conn, eltern_id) + unten > MAX_EBENEN:
        raise HTTPException(422, f"Höchstens {MAX_EBENEN} Ebenen.")


@router.get("/anlagen")
def anlagen(gebaeude_id: int):
    with db.verbindung() as conn:
        return [dict(r) for r in conn.execute(_ANLAGEN_SQL.format(bedingung="a.gebaeude_id=?"), (gebaeude_id,))]


@router.post("/anlagen", status_code=201)
def anlage_neu(daten: models.AnlageNeu, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        if not conn.execute("SELECT 1 FROM gebaeude WHERE id=?", (daten.gebaeude_id,)).fetchone():
            raise HTTPException(404, "Gebäude nicht gefunden.")
        if daten.eltern_id is not None:
            _pruefe_eltern(conn, daten.gebaeude_id, daten.eltern_id)
        cur = conn.execute(
            "INSERT INTO anlagen (gebaeude_id, name, gewerk, farbe, beschreibung, eltern_id, sortierung) "
            "VALUES (?,?,?,?,?,?,?)",
            (daten.gebaeude_id, daten.name, daten.gewerk, daten.farbe, daten.beschreibung, daten.eltern_id,
             _naechste_sortierung(conn, daten.gebaeude_id, daten.eltern_id)),
        )
        return _anlage(conn, cur.lastrowid)


@router.patch("/anlagen/{aid}")
def anlage_aendern(aid: int, daten: models.AnlageAenderung, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        alt = _anlage(conn, aid)
        felder = _aenderungen(daten.model_dump(exclude={"eltern_id", "oberste_ebene"}))
        neue_eltern = None if daten.oberste_ebene else (daten.eltern_id if daten.eltern_id is not None else alt["eltern_id"])
        if neue_eltern != alt["eltern_id"]:
            if neue_eltern is not None:
                _pruefe_eltern(conn, alt["gebaeude_id"], neue_eltern, aid)
            # in der neuen Ebene hinten anstellen
            felder.update(eltern_id=neue_eltern, sortierung=_naechste_sortierung(conn, alt["gebaeude_id"], neue_eltern))
        _update(conn, "anlagen", aid, felder)
        return _anlage(conn, aid)


@router.post("/anlagen/{aid}/verschieben")
def anlage_verschieben(aid: int, daten: models.AnlageVerschieben, _: Benutzer = Depends(bearbeiter)):
    """Innerhalb derselben Ebene eine Position nach oben/unten."""
    with db.verbindung() as conn:
        a = _anlage(conn, aid)
        ebene = [r[0] for r in conn.execute(
            "SELECT id FROM anlagen WHERE gebaeude_id=? AND eltern_id IS ? ORDER BY sortierung, name, id",
            (a["gebaeude_id"], a["eltern_id"]))]
        i = ebene.index(aid)
        j = i + daten.richtung
        if 0 <= j < len(ebene):
            ebene[i], ebene[j] = ebene[j], ebene[i]
        conn.executemany("UPDATE anlagen SET sortierung=? WHERE id=?", [(n, x) for n, x in enumerate(ebene)])
    return {"ok": True}


@router.delete("/anlagen/{aid}")
def anlage_loeschen(aid: int, _: Benutzer = Depends(bearbeiter)):
    """Teilanlagen und Bauteile rücken eine Ebene nach oben (oberste Ebene: Bauteile ohne Anlage)."""
    with db.verbindung() as conn:
        a = _anlage(conn, aid)
        basis = _naechste_sortierung(conn, a["gebaeude_id"], a["eltern_id"])
        conn.execute("UPDATE anlagen SET eltern_id=?, sortierung=sortierung + ? WHERE eltern_id=?",
                     (a["eltern_id"], basis, aid))
        conn.execute("UPDATE bauteile SET anlage_id=? WHERE anlage_id=?", (a["eltern_id"], aid))
        conn.execute("DELETE FROM anlagen WHERE id=?", (aid,))
    return {"ok": True}
