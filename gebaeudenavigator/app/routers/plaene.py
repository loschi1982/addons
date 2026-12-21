"""Pläne: Upload (DWG/DXF), Umwandlung, Layer-Zuordnung, Ansichtsdatei."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from .. import auslastung, db, jobs, models
from ..auth import Benutzer, bearbeiter
from ..config import get_settings

router = APIRouter(prefix="/api")

MAX_PLAN_BYTES = 150 * 1024 * 1024
_ARTEN = {"architektur", "tga-san", "tga-hzg", "tga-klt", "tga-hls", "tga-elt", "tga-fm", "tga-msr", "tga-rlt",
          "deckenspiegel", "sonstiges"}


def _plan_dict(row, mit_meta: bool = False) -> dict:
    d = dict(row)
    d["vor"] = auslastung.vor("plan", row["id"]) if row["status"] == "neu" else None   # wartet: so viele davor
    meta = json.loads(d.pop("meta") or "null")
    config = json.loads(d.pop("layer_config") or "{}")
    if mit_meta and meta:
        layer = []
        for l in meta.get("layer", []):
            layer.append({**l, "rolle": config.get(l["name"], l["vorschlag"])})
        d["meta"] = {
            "layer": layer,
            "warnungen": meta.get("warnungen", []),
            "einheit": meta.get("einheit"),
            "einheit_faktor": meta.get("einheit_faktor"),
            "einheit_hinweis": meta.get("einheit_hinweis"),
            "raeume": len(meta.get("raeume", [])),
            "tueren": len(meta.get("tueren", [])),
            "geraete": meta.get("geraete", 0),
            "bbox": meta.get("bbox"),
            "dxf_version": meta.get("dxf_version"),
            "dauer_s": meta.get("dauer_s"),
        }
    elif meta:
        d["warnungen"] = meta.get("warnungen", [])
    d["aks"] = (meta or {}).get("aks")     # Anzahl Kennzeichnungen/Datenblöcke (TGA-Pläne)
    d["koten"] = (meta or {}).get("koten")  # Höhenkoten (Deckenspiegel)
    d["geraete"] = (meta or {}).get("geraete")  # Elektrogeräte (TGA-Pläne)
    return d


@router.get("/plaene")
def plaene(geschoss_id: int | None = None, gebaeude_id: int | None = None):
    with db.verbindung() as conn:
        sql = "SELECT p.* FROM plaene p JOIN geschosse g ON g.id = p.geschoss_id WHERE 1=1"
        args: list = []
        if geschoss_id is not None:
            sql += " AND p.geschoss_id=?"
            args.append(geschoss_id)
        if gebaeude_id is not None:
            sql += " AND g.gebaeude_id=?"
            args.append(gebaeude_id)
        sql += " ORDER BY g.sortierung, p.id DESC"
        return [_plan_dict(r) for r in conn.execute(sql, args)]


@router.get("/plaene/{pid}")
def plan(pid: int):
    with db.verbindung() as conn:
        row = conn.execute("SELECT * FROM plaene WHERE id=?", (pid,)).fetchone()
    if row is None:
        raise HTTPException(404, "Plan nicht gefunden.")
    return _plan_dict(row, mit_meta=True)


def _pruefe_format(endung: str, kopf: bytes) -> None:
    if endung == ".dwg":
        if not kopf.startswith(b"AC10"):
            raise HTTPException(415, "Die Datei ist keine DWG-Zeichnung.")
    elif endung == ".dxf":
        if b"SECTION" not in kopf[:4096] and not kopf.startswith(b"AutoCAD Binary DXF"):
            raise HTTPException(415, "Die Datei ist keine DXF-Zeichnung.")
    else:
        raise HTTPException(415, "Bitte eine .dwg- oder .dxf-Datei hochladen.")


@router.post("/plaene", status_code=202)
async def plan_hochladen(
    geschoss_id: int = Form(...),
    art: str = Form("architektur"),
    datei: UploadFile = File(...),
    b: Benutzer = Depends(bearbeiter),
):
    if art not in _ARTEN:
        raise HTTPException(422, "Unbekannte Planart.")
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", datei.filename or "plan")[:200]
    endung = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    with db.verbindung() as conn:
        if not conn.execute("SELECT 1 FROM geschosse WHERE id=?", (geschoss_id,)).fetchone():
            raise HTTPException(404, "Geschoss nicht gefunden.")

    s = get_settings()
    tmp = s.plan_ordner / f"upload-{uuid.uuid4().hex}.tmp"
    sha = hashlib.sha256()
    groesse = 0
    kopf = b""
    try:
        with tmp.open("wb") as fh:
            while chunk := await datei.read(1024 * 1024):
                if not kopf:
                    kopf = chunk[:4096]
                groesse += len(chunk)
                if groesse > MAX_PLAN_BYTES:
                    raise HTTPException(413, "Plan ist größer als 150 MB.")
                sha.update(chunk)
                fh.write(chunk)
        _pruefe_format(endung, kopf)
        with db.verbindung() as conn:
            cur = conn.execute(
                "INSERT INTO plaene (geschoss_id, art, dateiname, sha256, status, hochgeladen_von, hochgeladen_am) "
                "VALUES (?, ?, ?, ?, 'neu', ?, ?)",
                (geschoss_id, art, name, sha.hexdigest(), b.kurz, db.jetzt()),
            )
            pid = cur.lastrowid
        ordner = jobs.plan_ordner(pid)
        shutil.rmtree(ordner, ignore_errors=True)    # verwaist (Datenbank zurückgesetzt): nichts davon übernehmen
        ordner.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp), ordner / f"quelle{endung}")
    finally:
        tmp.unlink(missing_ok=True)
    jobs.starte_konvertierung(pid)
    return {"id": pid, "status": "laeuft"}


@router.post("/plaene/{pid}/konvertieren", status_code=202)
def plan_neu_umwandeln(pid: int, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        row = conn.execute("SELECT status FROM plaene WHERE id=?", (pid,)).fetchone()
    if row is None:
        raise HTTPException(404, "Plan nicht gefunden.")
    if row["status"] in ("laeuft", "neu"):
        raise HTTPException(409, "Umwandlung läuft bereits oder wartet.")
    jobs.starte_konvertierung(pid)
    return {"id": pid, "status": "laeuft"}


@router.patch("/plaene/{pid}")
def plan_aendern(pid: int, daten: models.PlanAenderung, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        row = conn.execute("SELECT * FROM plaene WHERE id=?", (pid,)).fetchone()
        if row is None:
            raise HTTPException(404, "Plan nicht gefunden.")
        if row["status"] != "fertig":
            raise HTTPException(409, "Plan ist noch nicht umgewandelt.")
        felder: dict = {}
        if daten.layer_config is not None:
            config = json.loads(row["layer_config"] or "{}")
            config.update(daten.layer_config)
            felder["layer_config"] = json.dumps(config, ensure_ascii=False)
        for k in ("einheit_faktor", "versatz_x", "versatz_y", "drehung_grad"):
            v = getattr(daten, k)
            if v is not None:
                felder[k] = v
        if felder:
            conn.execute(
                f"UPDATE plaene SET {', '.join(f'{k}=?' for k in felder)} WHERE id=?", (*felder.values(), pid)
            )
        if daten.aktiv:
            conn.execute(
                "UPDATE plaene SET aktiv=0 WHERE geschoss_id=? AND art=? AND id<>?", (row["geschoss_id"], row["art"], pid)
            )
            conn.execute("UPDATE plaene SET aktiv=1 WHERE id=?", (pid,))
    jobs.aktualisiere_ansicht(pid)
    return plan(pid)


@router.delete("/plaene/{pid}")
def plan_loeschen(pid: int, _: Benutzer = Depends(bearbeiter)):
    with db.verbindung() as conn:
        row = conn.execute("SELECT * FROM plaene WHERE id=?", (pid,)).fetchone()
        if row is None:
            raise HTTPException(404, "Plan nicht gefunden.")
        if row["status"] == "laeuft":
            raise HTTPException(409, "Umwandlung läuft noch.")
        conn.execute("DELETE FROM plaene WHERE id=?", (pid,))
        if row["aktiv"] and row["art"] == "architektur":
            conn.execute("DELETE FROM raeume WHERE geschoss_id=?", (row["geschoss_id"],))
            conn.execute("DELETE FROM tueren WHERE geschoss_id=?", (row["geschoss_id"],))
    shutil.rmtree(jobs.plan_ordner(pid), ignore_errors=True)
    if row["art"] == "deckenspiegel" and row["status"] == "fertig":
        # Plan-Ebenen an der Decke verlieren ihre Höhe (bzw. bekommen die des übrigen Deckenspiegels)
        from .. import hoehen
        threading.Thread(target=hoehen.ansichten_neu, args=(row["geschoss_id"],), daemon=True).start()
    return {"ok": True}


@router.get("/plaene/{pid}/ansicht/{hash_}")
def plan_ansicht(pid: int, hash_: str):
    if not re.fullmatch(r"[0-9a-f]{16}", hash_):
        raise HTTPException(404, "Unbekannte Ansicht.")
    pfad = jobs.plan_ordner(pid) / f"ansicht-{hash_}.bin.gz"
    if not pfad.exists():
        raise HTTPException(404, "Ansicht nicht (mehr) vorhanden – bitte neu laden.")
    return FileResponse(
        pfad,
        media_type="application/octet-stream",
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )
