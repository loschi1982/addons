"""Bauteile, Verknüpfungen, Ketten, Historie und Anhänge."""

from __future__ import annotations

import json
import sqlite3
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from .. import db, fluss, gewerke, kennung, models, netz, stromanschluss, zusammenhaenge
from ..auth import Benutzer, bearbeiter
from ..config import get_settings

router = APIRouter(prefix="/api")

MAX_ANHANG_BYTES = 25 * 1024 * 1024
#: erlaubte Anhänge: Signatur -> (MIME, Endung). Kein SVG/HTML (Skripte im HA-Ursprung!).
_SIGNATUREN = [
    (b"\xff\xd8\xff", "image/jpeg", ".jpg"),
    (b"\x89PNG\r\n\x1a\n", "image/png", ".png"),
    (b"%PDF-", "application/pdf", ".pdf"),
]

_FELDER_LISTE = ("id", "kennung", "name", "typ_id", "anlage_id", "geschoss_id", "x", "y", "z", "raum", "status")


def bauteil_kurz(row, zuordnung: gewerke.Zuordnung | None = None) -> dict:
    """Kurzform für Szene/Listen; mit ``zuordnung`` auch das wirksame Gewerk (+ Quelle)."""
    d = {k: row[k] for k in _FELDER_LISTE}
    if zuordnung is not None:
        d["gewerk"], d["gewerk_quelle"] = zuordnung(row)
    return d


def _bauteil_voll(conn: sqlite3.Connection, bid: int) -> dict:
    row = conn.execute("SELECT * FROM bauteile WHERE id=?", (bid,)).fetchone()
    if row is None:
        raise HTTPException(404, "Bauteil nicht gefunden.")
    d = dict(row)
    d["felder"] = json.loads(d["felder"] or "{}")
    d["gewerk_wirksam"], d["gewerk_quelle"] = gewerke.Zuordnung(conn, d["gebaeude_id"])(row)
    d["anhaenge"] = [
        dict(r) for r in conn.execute(
            "SELECT id, mime, groesse, titel, erstellt_von, erstellt_am FROM anhaenge WHERE bauteil_id=? ORDER BY id",
            (bid,),
        )
    ]
    d["verknuepfungen"] = [
        dict(r) for r in conn.execute(
            """SELECT v.id, v.art, v.notiz, v.quelle, 'aus' AS richtung, b.id AS bauteil_id, b.kennung, b.name, b.typ_id, b.status,
                      b.geschoss_id, b.raum
                 FROM verknuepfungen v JOIN bauteile b ON b.id = v.zu_id WHERE v.von_id=?
               UNION ALL
               SELECT v.id, v.art, v.notiz, v.quelle, 'ein' AS richtung, b.id, b.kennung, b.name, b.typ_id, b.status,
                      b.geschoss_id, b.raum
                 FROM verknuepfungen v JOIN bauteile b ON b.id = v.von_id WHERE v.zu_id=?
               ORDER BY 2, 7""",
            (bid, bid),
        )
    ]
    typ = conn.execute("SELECT name FROM bauteiltypen WHERE id=?", (d["typ_id"],)).fetchone()
    d["stromanschluss"] = stromanschluss.fuer_bauteil(conn, d, typ["name"] if typ else "")
    d["historie"] = [
        {**dict(r), "details": json.loads(r["details"] or "{}")}
        for r in conn.execute(
            "SELECT benutzer, zeit, aktion, details FROM historie WHERE bauteil_id=? ORDER BY id DESC LIMIT 30", (bid,)
        )
    ]
    return d


def _neu_ableiten(gebaeude_id: int) -> None:
    """Nach Änderungen an Bauteilen die Verknüpfungen aus dem Netz verzögert neu ableiten."""
    if netz.info(gebaeude_id) is not None:
        fluss.plane_abgleich(gebaeude_id)


#: Änderungen, die Andocken/Fließrichtung/Zählerbaum beeinflussen
_NETZ_FELDER = {"x", "y", "z", "geschoss_id", "typ_id", "felder", "status"}


def _historie(conn, bid: int, b: Benutzer, aktion: str, details: dict | None = None) -> None:
    conn.execute(
        "INSERT INTO historie (bauteil_id, benutzer, zeit, aktion, details) VALUES (?,?,?,?,?)",
        (bid, b.kurz, db.jetzt(), aktion, json.dumps(details or {}, ensure_ascii=False)),
    )


def _pruefe_bezuege(conn, gebaeude_id: int, typ_id=None, geschoss_id=None, anlage_id=None) -> None:
    if typ_id is not None and not conn.execute("SELECT 1 FROM bauteiltypen WHERE id=?", (typ_id,)).fetchone():
        raise HTTPException(422, "Unbekannter Bauteiltyp.")
    if geschoss_id is not None and not conn.execute(
        "SELECT 1 FROM geschosse WHERE id=? AND gebaeude_id=?", (geschoss_id, gebaeude_id)
    ).fetchone():
        raise HTTPException(422, "Geschoss gehört nicht zum Gebäude.")
    if anlage_id is not None and not conn.execute(
        "SELECT 1 FROM anlagen WHERE id=? AND gebaeude_id=?", (anlage_id, gebaeude_id)
    ).fetchone():
        raise HTTPException(422, "Anlage gehört nicht zum Gebäude.")


# --- Bauteile --------------------------------------------------------------

@router.get("/bauteile")
def bauteile(gebaeude_id: int, geschoss_id: int | None = None, mit_entfernten: bool = False):
    sql = "SELECT * FROM bauteile WHERE gebaeude_id=?"
    args: list = [gebaeude_id]
    if geschoss_id is not None:
        sql += " AND geschoss_id=?"
        args.append(geschoss_id)
    if not mit_entfernten:
        sql += " AND status<>'entfernt'"
    with db.verbindung() as conn:
        zu = gewerke.Zuordnung(conn, gebaeude_id)
        return [bauteil_kurz(r, zu) for r in conn.execute(sql + " ORDER BY kennung", args)]


@router.get("/bauteile/kennung/{k}")
def bauteil_nach_kennung(k: str):
    k = k.strip().upper()
    with db.verbindung() as conn:
        row = conn.execute("SELECT id FROM bauteile WHERE kennung=?", (k,)).fetchone()
        if row is not None:
            return _bauteil_voll(conn, row["id"])
        vorrat = conn.execute("SELECT * FROM vorrat WHERE kennung=?", (k,)).fetchone()
    if vorrat is not None:
        return JSONResponse(
            status_code=404,
            content={"detail": "Etikett ist noch keinem Bauteil zugeordnet.", "vorrat": True,
                     "kennung": k, "gebaeude_id": vorrat["gebaeude_id"]},
        )
    raise HTTPException(404, f"Kennung {k} ist unbekannt.")


@router.get("/bauteile/{bid}")
def bauteil(bid: int):
    with db.verbindung() as conn:
        return _bauteil_voll(conn, bid)


@router.post("/bauteile", status_code=201)
def bauteil_neu(daten: models.BauteilNeu, b: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        g = conn.execute("SELECT gebaeude_id FROM geschosse WHERE id=?", (daten.geschoss_id,)).fetchone()
        if g is None:
            raise HTTPException(422, "Geschoss nicht gefunden.")
        gebaeude_id = g["gebaeude_id"]
        _pruefe_bezuege(conn, gebaeude_id, daten.typ_id, daten.geschoss_id, daten.anlage_id)
        if daten.kennung:
            if kennung.ist_belegt(conn, daten.kennung):
                raise HTTPException(409, f"Kennung {daten.kennung} ist schon vergeben.")
            k = daten.kennung
            conn.execute("DELETE FROM vorrat WHERE kennung=?", (k,))
        else:
            k = kennung.naechste(conn, gebaeude_id)
        jetzt = db.jetzt()
        cur = conn.execute(
            """INSERT INTO bauteile (gebaeude_id, kennung, name, typ_id, anlage_id, geschoss_id, x, y, z, raum,
                   zugang, beschreibung, status, felder, gewerk, version, erstellt_von, erstellt_am, geaendert_von, geaendert_am)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?,?)""",
            (gebaeude_id, k, daten.name, daten.typ_id, daten.anlage_id, daten.geschoss_id, daten.x, daten.y, daten.z,
             daten.raum, daten.zugang, daten.beschreibung, daten.status,
             json.dumps(daten.felder, ensure_ascii=False), daten.gewerk or None, b.kurz, jetzt, b.kurz, jetzt),
        )
        bid = cur.lastrowid
        _historie(conn, bid, b, "angelegt", {"kennung": k})
        antwort = _bauteil_voll(conn, bid)
    _neu_ableiten(gebaeude_id)
    return antwort


@router.patch("/bauteile/{bid}")
def bauteil_aendern(bid: int, daten: models.BauteilAenderung, b: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        alt = conn.execute("SELECT * FROM bauteile WHERE id=?", (bid,)).fetchone()
        if alt is None:
            raise HTTPException(404, "Bauteil nicht gefunden.")
        if alt["version"] != daten.version:
            return JSONResponse(
                status_code=409,
                content={"detail": "Das Bauteil wurde inzwischen von jemand anderem geändert.",
                         "aktuell": _bauteil_voll(conn, bid)},
            )
        neu = daten.model_dump(exclude={"version", "anlage_entfernen"}, exclude_none=True)
        if daten.anlage_entfernen:
            neu["anlage_id"] = None
        _pruefe_bezuege(conn, alt["gebaeude_id"], neu.get("typ_id"), neu.get("geschoss_id"), neu.get("anlage_id"))
        if "felder" in neu:
            neu["felder"] = json.dumps(neu["felder"], ensure_ascii=False)
        if "gewerk" in neu:
            neu["gewerk"] = neu["gewerk"] or None      # "" = wieder automatisch
        diff = {k: [alt[k], v] for k, v in neu.items() if alt[k] != v}
        if not diff:
            return _bauteil_voll(conn, bid)
        neu = {k: neu[k] for k in diff}
        neu.update(version=alt["version"] + 1, geaendert_von=b.kurz, geaendert_am=db.jetzt())
        conn.execute(
            f"UPDATE bauteile SET {', '.join(f'{k}=?' for k in neu)} WHERE id=? AND version=?",
            (*neu.values(), bid, alt["version"]),
        )
        aktion = "verschoben" if set(diff) <= {"x", "y", "z", "geschoss_id"} else "geändert"
        if "felder" in diff:
            diff["felder"] = [json.loads(diff["felder"][0] or "{}"), json.loads(diff["felder"][1])]
        _historie(conn, bid, b, aktion, diff)
        antwort = _bauteil_voll(conn, bid)
    if set(diff) & _NETZ_FELDER:
        _neu_ableiten(alt["gebaeude_id"])
    return antwort


@router.delete("/bauteile/{bid}")
def bauteil_entfernen(bid: int, b: Benutzer = Depends(bearbeiter)):
    """Weiches Löschen: Kennung bleibt reserviert, Historie bleibt erhalten."""
    with db.verbindung() as conn:
        alt = conn.execute("SELECT status, version, gebaeude_id FROM bauteile WHERE id=?", (bid,)).fetchone()
        if alt is None:
            raise HTTPException(404, "Bauteil nicht gefunden.")
        if alt["status"] != "entfernt":
            conn.execute(
                "UPDATE bauteile SET status='entfernt', version=version+1, geaendert_von=?, geaendert_am=? WHERE id=?",
                (b.kurz, db.jetzt(), bid),
            )
            _historie(conn, bid, b, "entfernt", {"status": [alt["status"], "entfernt"]})
    _neu_ableiten(alt["gebaeude_id"])
    return {"ok": True}


# --- Ketten ----------------------------------------------------------------

def kette(conn: sqlite3.Connection, bid: int, richtung: str, max_tiefe: int = 60) -> dict:
    """Alle Bauteile stromauf-/abwärts über „versorgt“-Verknüpfungen (zyklensicher).

    Der Stromkreis eines Geräts (``quelle='strom'``) zählt nur am Gerät selbst: Sein Verteiler schaltet den
    Durchlauferhitzer ab, sperrt aber keinen Schieber dahinter – und hinter dem Gerät beginnt das Wassernetz."""
    if richtung == "auf":
        schritt = ("SELECT v.von_id, k.tiefe + 1, 0 FROM verknuepfungen v JOIN kette k ON v.zu_id = k.id "
                   "AND (k.tiefe = 0 OR v.quelle IS NOT 'strom')")
    else:
        schritt = ("SELECT v.zu_id, k.tiefe + 1, v.quelle IS 'strom' FROM verknuepfungen v JOIN kette k ON v.von_id = k.id "
                   "AND k.ende = 0")
    knoten = conn.execute(
        f"""WITH RECURSIVE kette(id, tiefe, ende) AS (
                SELECT ?, 0, 0
                UNION
                {schritt} WHERE v.art = 'versorgt' AND k.tiefe < ?
            )
            SELECT b.id, b.kennung, b.name, b.typ_id, b.geschoss_id, b.x, b.y, b.z, b.status, MIN(k.tiefe) AS tiefe
              FROM kette k JOIN bauteile b ON b.id = k.id
             GROUP BY b.id ORDER BY tiefe, b.kennung""",
        (bid, max_tiefe),
    ).fetchall()
    ids = [r["id"] for r in knoten]
    kanten = []
    if ids:
        platz = ",".join("?" * len(ids))
        kanten = [
            [r["von_id"], r["zu_id"]] for r in conn.execute(
                f"SELECT von_id, zu_id FROM verknuepfungen WHERE art='versorgt' AND von_id IN ({platz}) AND zu_id IN ({platz})",
                (*ids, *ids),
            )
        ]
    return {"richtung": richtung, "knoten": [dict(r) for r in knoten], "kanten": kanten}


@router.get("/bauteile/{bid}/kette")
def bauteil_kette(bid: int, richtung: str = "auf"):
    if richtung not in ("auf", "ab"):
        raise HTTPException(422, "richtung muss 'auf' oder 'ab' sein.")
    with db.verbindung() as conn:
        if not conn.execute("SELECT 1 FROM bauteile WHERE id=?", (bid,)).fetchone():
            raise HTTPException(404, "Bauteil nicht gefunden.")
        return kette(conn, bid, richtung)


# --- Verknüpfungen ---------------------------------------------------------

def verknuepfungen_liste(conn: sqlite3.Connection, gebaeude_id: int) -> list[dict]:
    """Alle Verknüpfungen zwischen (nicht entfernten) Bauteilen eines Gebäudes – für Schema und Plan.
    Ohne die automatischen Zusammenhänge (regelt, überwacht …) und ohne Verteiler → Gerät (Stromkreis): beides
    steht in der Bauteilkarte; im Schema der Absperrkette wären es Tausende Striche bzw. fremde Verteiler."""
    return [dict(r) for r in conn.execute(
        """SELECT v.id, v.von_id, v.zu_id, v.art, v.notiz, v.quelle FROM verknuepfungen v
             JOIN bauteile a ON a.id = v.von_id JOIN bauteile z ON z.id = v.zu_id
            WHERE a.gebaeude_id = ? AND a.status <> 'entfernt' AND z.status <> 'entfernt'
              AND (v.quelle IS NULL OR v.quelle NOT IN (?, ?))
            ORDER BY v.id""", (gebaeude_id, zusammenhaenge.QUELLE, stromanschluss.QUELLE))]


@router.get("/verknuepfungen")
def verknuepfungen(gebaeude_id: int):
    with db.verbindung() as conn:
        return verknuepfungen_liste(conn, gebaeude_id)


@router.post("/verknuepfungen", status_code=201)
def verknuepfung_neu(daten: models.VerknuepfungNeu, b: Benutzer = Depends(bearbeiter)):
    if daten.von_id == daten.zu_id:
        raise HTTPException(422, "Ein Bauteil kann nicht mit sich selbst verknüpft werden.")
    with db.verbindung() as conn:
        ends = conn.execute(
            "SELECT id, gebaeude_id, kennung FROM bauteile WHERE id IN (?, ?)", (daten.von_id, daten.zu_id)
        ).fetchall()
        if len(ends) != 2:
            raise HTTPException(404, "Bauteil nicht gefunden.")
        if ends[0]["gebaeude_id"] != ends[1]["gebaeude_id"]:
            raise HTTPException(422, "Bauteile liegen in verschiedenen Gebäuden.")
        try:
            cur = conn.execute(
                "INSERT INTO verknuepfungen (von_id, zu_id, art, notiz, erstellt_von, erstellt_am) VALUES (?,?,?,?,?,?)",
                (daten.von_id, daten.zu_id, daten.art, daten.notiz, b.kurz, db.jetzt()),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Diese Verknüpfung gibt es schon.")
        kennungen = {r["id"]: r["kennung"] for r in ends}
        _historie(conn, daten.von_id, b, "verknüpft", {"art": daten.art, "zu": kennungen[daten.zu_id]})
        _historie(conn, daten.zu_id, b, "verknüpft", {"art": daten.art, "von": kennungen[daten.von_id]})
        return {"id": cur.lastrowid}


@router.delete("/verknuepfungen/{vid}")
def verknuepfung_loeschen(vid: int, b: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        row = conn.execute(
            """SELECT v.*, a.kennung AS von_k, z.kennung AS zu_k FROM verknuepfungen v
               JOIN bauteile a ON a.id = v.von_id JOIN bauteile z ON z.id = v.zu_id WHERE v.id=?""",
            (vid,),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Verknüpfung nicht gefunden.")
        conn.execute("DELETE FROM verknuepfungen WHERE id=?", (vid,))
        if row["quelle"]:
            # automatisch angelegt → merken, sonst legt der nächste Abgleich sie wieder an
            conn.execute(
                "INSERT OR REPLACE INTO verknuepfung_ausnahmen (von_id, zu_id, art, benutzer, zeit) VALUES (?,?,?,?,?)",
                (row["von_id"], row["zu_id"], row["art"], b.kurz, db.jetzt()),
            )
        _historie(conn, row["von_id"], b, "Verknüpfung gelöst", {"art": row["art"], "zu": row["zu_k"]})
        _historie(conn, row["zu_id"], b, "Verknüpfung gelöst", {"art": row["art"], "von": row["von_k"]})
    return {"ok": True}


# --- Anhänge ---------------------------------------------------------------

@router.post("/bauteile/{bid}/anhaenge", status_code=201)
async def anhang_hochladen(
    bid: int, datei: UploadFile = File(...), titel: str = Form(""), b: Benutzer = Depends(bearbeiter)
):
    with db.verbindung() as conn:
        if not conn.execute("SELECT 1 FROM bauteile WHERE id=?", (bid,)).fetchone():
            raise HTTPException(404, "Bauteil nicht gefunden.")
    inhalt = await datei.read(MAX_ANHANG_BYTES + 1)
    if len(inhalt) > MAX_ANHANG_BYTES:
        raise HTTPException(413, "Anhang ist größer als 25 MB.")
    treffer = next(((m, e) for sig, m, e in _SIGNATUREN if inhalt.startswith(sig)), None)
    if treffer is None:
        raise HTTPException(415, "Erlaubt sind Fotos (JPEG, PNG) und PDF.")
    mime, endung = treffer
    s = get_settings()
    rel = f"{bid}/{uuid.uuid4().hex}{endung}"
    ziel = s.anhang_ordner / rel
    ziel.parent.mkdir(parents=True, exist_ok=True)
    ziel.write_bytes(inhalt)
    with db.verbindung() as conn:
        cur = conn.execute(
            "INSERT INTO anhaenge (bauteil_id, datei, mime, groesse, titel, erstellt_von, erstellt_am) VALUES (?,?,?,?,?,?,?)",
            (bid, rel, mime, len(inhalt), titel.strip()[:120], b.kurz, db.jetzt()),
        )
        _historie(conn, bid, b, "Anhang hinzugefügt", {"titel": titel.strip()[:120], "typ": mime})
        return {"id": cur.lastrowid, "mime": mime, "groesse": len(inhalt)}


@router.get("/anhaenge/{aid}/datei")
def anhang_datei(aid: int):
    with db.verbindung() as conn:
        row = conn.execute("SELECT * FROM anhaenge WHERE id=?", (aid,)).fetchone()
    if row is None:
        raise HTTPException(404, "Anhang nicht gefunden.")
    pfad = (get_settings().anhang_ordner / row["datei"]).resolve()
    if get_settings().anhang_ordner.resolve() not in pfad.parents or not pfad.exists():
        raise HTTPException(404, "Datei fehlt.")
    return FileResponse(
        pfad, media_type=row["mime"],
        headers={"Cache-Control": "private, max-age=86400", "Content-Disposition": "inline"},
    )


@router.delete("/anhaenge/{aid}")
def anhang_loeschen(aid: int, b: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        row = conn.execute("SELECT * FROM anhaenge WHERE id=?", (aid,)).fetchone()
        if row is None:
            raise HTTPException(404, "Anhang nicht gefunden.")
        conn.execute("DELETE FROM anhaenge WHERE id=?", (aid,))
        _historie(conn, row["bauteil_id"], b, "Anhang gelöscht", {"titel": row["titel"]})
    (get_settings().anhang_ordner / row["datei"]).unlink(missing_ok=True)
    return {"ok": True}
