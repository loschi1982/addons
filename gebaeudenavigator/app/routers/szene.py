"""Alles, was die Ansicht zum Start braucht, plus Suche (Bauteile, Räume, Türen)."""

from __future__ import annotations

import json
import unicodedata

from fastapi import APIRouter, HTTPException

from .. import db, geraete, gewerke, huelle
from .bauteile import bauteil_kurz, verknuepfungen_liste
from .legenden import legende_kurz

router = APIRouter(prefix="/api")


def _gebaeude_id(conn, gebaeude_id: int | None) -> int:
    if gebaeude_id is not None:
        if not conn.execute("SELECT 1 FROM gebaeude WHERE id=?", (gebaeude_id,)).fetchone():
            raise HTTPException(404, "Gebäude nicht gefunden.")
        return gebaeude_id
    row = conn.execute("SELECT id FROM gebaeude ORDER BY id LIMIT 1").fetchone()
    if row is None:
        raise HTTPException(404, "Noch kein Gebäude angelegt.")
    return row["id"]


@router.get("/szene")
def szene(gebaeude_id: int | None = None):
    with db.verbindung() as conn:
        gid = _gebaeude_id(conn, gebaeude_id)
        geb = dict(conn.execute("SELECT * FROM gebaeude WHERE id=?", (gid,)).fetchone())
        geschosse = []
        geraete_stand = geraete.stand_je_geschoss(conn, gid)
        for g in conn.execute("SELECT * FROM geschosse WHERE gebaeude_id=? ORDER BY sortierung, hoehe_m", (gid,)):
            d = dict(g)
            plan = conn.execute(
                "SELECT id, status, ansicht_hash, dateiname FROM plaene WHERE geschoss_id=? AND art='architektur' AND aktiv=1",
                (g["id"],),
            ).fetchone()
            d["plan"] = dict(plan) if plan else None
            # TGA-Pläne (je Art der aktive) – Leitungen als zuschaltbare Ebene; `gewerke` = alle
            # Gewerke seiner Leitungen (Kälte steckt bei EPH in den Heizungsplänen)
            d["tga"] = [{
                "id": r["id"], "art": r["art"], "ansicht_hash": r["ansicht_hash"], "dateiname": r["dateiname"],
                "gewerk": gewerke.ART_GEWERK.get(r["art"], gewerke.SONST),
                "gewerke": gewerke.fuer_plan(r["art"], json.loads(r["layer_config"] or "{}")),
            } for r in conn.execute(
                "SELECT id, art, ansicht_hash, dateiname, layer_config FROM plaene WHERE geschoss_id=? "
                "AND art LIKE 'tga-%' AND aktiv=1 AND status='fertig' AND ansicht_hash IS NOT NULL ORDER BY art, id",
                (g["id"],),
            )]
            # Elektrogeräte aus den TGA-Plänen (Plan-Objekte; der Browser lädt sie je Geschoss nach)
            d["geraete"] = geraete_stand.get(g["id"])
            d["laeuft"] = bool(conn.execute(
                "SELECT 1 FROM plaene WHERE geschoss_id=? AND status='laeuft'", (g["id"],)
            ).fetchone())
            geschosse.append(d)
        typen = []
        for t in conn.execute("SELECT * FROM bauteiltypen ORDER BY sortierung, name"):
            d = dict(t)
            d["felder"] = json.loads(d["felder"] or "[]")
            typen.append(d)
        anlagen = [dict(r) for r in conn.execute(
            "SELECT * FROM anlagen WHERE gebaeude_id=? ORDER BY sortierung, name, id", (gid,))]
        zuordnung = gewerke.Zuordnung(conn, gid)
        bauteile = [
            bauteil_kurz(r, zuordnung) for r in conn.execute(
                "SELECT * FROM bauteile WHERE gebaeude_id=? AND status<>'entfernt' ORDER BY kennung", (gid,)
            )
        ]
        raeume = [
            dict(r) for r in conn.execute(
                "SELECT r.id, r.geschoss_id, r.nummer, r.name, r.flaeche, r.x, r.y FROM raeume r "
                "JOIN geschosse g ON g.id = r.geschoss_id WHERE g.gebaeude_id=? ORDER BY r.nummer",
                (gid,),
            )
        ]
        tueren = [
            dict(r) for r in conn.execute(
                "SELECT t.id, t.geschoss_id, t.nummer, t.x, t.y FROM tueren t "
                "JOIN geschosse g ON g.id = t.geschoss_id WHERE g.gebaeude_id=? ORDER BY t.nummer",
                (gid,),
            )
        ]
        alle_gebaeude = [dict(r) for r in conn.execute("SELECT id, name, kurz FROM gebaeude ORDER BY name, id")]
        legenden = [legende_kurz(r) for r in conn.execute(
            "SELECT * FROM legenden WHERE gebaeude_id=? AND status='fertig' ORDER BY titel, id", (gid,))]
        verknuepfungen = verknuepfungen_liste(conn, gid)
        # Außenhaut nur als Kurzform – die Geometrie lädt der Browser bei geändertem Stand (/api/huelle)
        h = huelle.lade(conn, gid)
        geb["huelle"] = huelle.zusammenfassung(h) if h else None
    return {
        "gebaeude": geb, "alle_gebaeude": alle_gebaeude, "geschosse": geschosse,
        "typen": typen, "anlagen": anlagen, "bauteile": bauteile, "raeume": raeume, "tueren": tueren,
        "verknuepfungen": verknuepfungen, "legenden": legenden, **gewerke.fuer_browser(),
    }


def _norm(text: str) -> str:
    """Kleinschreibung, Umlaute vereinheitlicht, Akzente weg (ä -> a, ß -> ss)."""
    t = (text or "").casefold().replace("ß", "ss")
    return "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))


@router.get("/raeume/finde")
def raum_finden(nummer: str):
    """Räume mit genau dieser Nummer in allen Gebäuden (Raum-Link ``?raum=`` → Begehung, auch in einem anderen
    Gebäude). Groß-/Kleinschreibung und Leerzeichen egal; gleiche Schreibweise zuerst."""
    ziel = _norm(nummer).replace(" ", "")
    if not ziel:
        return []
    with db.verbindung() as conn:
        out = [dict(r) for r in conn.execute(
            "SELECT r.id, g.gebaeude_id, r.geschoss_id, r.nummer, r.name, r.x, r.y FROM raeume r "
            "JOIN geschosse g ON g.id = r.geschoss_id ORDER BY g.gebaeude_id, g.sortierung, r.id")
            if _norm(r["nummer"]).replace(" ", "") == ziel]
    out.sort(key=lambda r: r["nummer"] != nummer.strip())
    return out


@router.get("/suche")
def suche(q: str, gebaeude_id: int | None = None, limit: int = 30):
    begriffe = [_norm(w) for w in q.split() if w.strip()]
    if not begriffe:
        return {"bauteile": [], "raeume": [], "tueren": [], "anlagen": [], "stromkreise": [], "andere_gebaeude": []}
    with db.verbindung() as conn:
        gid = _gebaeude_id(conn, gebaeude_id)
        typen = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM bauteiltypen")}
        # Anlagenpfade aller Gebäude: Bauteile werden auch in den anderen Gebäuden gesucht
        # (nur gezählt – „3 Treffer in Elbphilharmonie“).
        anlagen = {r["id"]: dict(r) for r in conn.execute(
            "SELECT id, gebaeude_id, eltern_id, name, gewerk, beschreibung, sortierung FROM anlagen")}
        pfad = {aid: _anlagen_pfad(anlagen, aid) for aid in anlagen}
        treffer, anderswo = [], {}
        for r in conn.execute("SELECT * FROM bauteile WHERE status<>'entfernt'"):
            kenn = _norm(r["kennung"])
            text = _norm(" ".join([
                r["kennung"], r["name"], r["raum"], r["zugang"], r["beschreibung"],
                typen.get(r["typ_id"], ""), " ".join(pfad.get(r["anlage_id"], [])),
                " ".join(json.loads(r["felder"] or "{}").values()),
            ]))
            if not all(b in text for b in begriffe):
                continue
            if r["gebaeude_id"] != gid:
                anderswo[r["gebaeude_id"]] = anderswo.get(r["gebaeude_id"], 0) + 1
                continue
            ganz = " ".join(begriffe)
            if kenn == ganz:
                rang = 0
            elif kenn.startswith(ganz) or kenn.endswith(ganz):
                rang = 1
            elif all(b in _norm(r["name"]) for b in begriffe):
                rang = 2
            else:
                rang = 3
            treffer.append((rang, r["kennung"], bauteil_kurz(r)))
        treffer.sort(key=lambda t: (t[0], t[1]))
        raeume = []
        for r in conn.execute(
            "SELECT r.id, r.geschoss_id, r.nummer, r.name, r.flaeche, r.x, r.y FROM raeume r "
            "JOIN geschosse g ON g.id = r.geschoss_id WHERE g.gebaeude_id=?",
            (gid,),
        ):
            text = _norm(f"{r['nummer']} {r['name']}")
            if all(b in text for b in begriffe):
                raeume.append(dict(r))
        raeume.sort(key=lambda r: (_norm(r["nummer"]) != " ".join(begriffe), r["nummer"]))
        # Türen: nur über die Nummer (z. B. „T-EG-208“ oder „208.1“)
        tueren = []
        for r in conn.execute(
            "SELECT t.id, t.geschoss_id, t.nummer, t.x, t.y FROM tueren t "
            "JOIN geschosse g ON g.id = t.geschoss_id WHERE g.gebaeude_id=?",
            (gid,),
        ):
            if all(b in _norm(r["nummer"]) for b in begriffe):
                tueren.append(dict(r))
        tueren.sort(key=lambda t: (_norm(t["nummer"]) != " ".join(begriffe), t["nummer"]))
        # Anlagen: eigener Name zuerst, dann über den Pfad („Heizung Strang 2“)
        gef = []
        for aid, a in anlagen.items():
            if a["gebaeude_id"] != gid:
                continue
            eigen = _norm(f"{a['name']} {a['gewerk']} {a['beschreibung']}")
            if all(b in _norm(" ".join(pfad[aid])) + " " + eigen for b in begriffe):
                gef.append((not all(b in eigen for b in begriffe), len(pfad[aid]), a["sortierung"], a["name"],
                            {"id": aid, "name": a["name"], "eltern_id": a["eltern_id"]}))
        gef.sort(key=lambda g: g[:4])
        stromkreise = geraete.suche(conn, gid, q)
        andere = [
            {"id": r["id"], "name": r["name"], "kurz": r["kurz"], "anzahl": anderswo[r["id"]]}
            for r in conn.execute("SELECT id, name, kurz FROM gebaeude ORDER BY name, id") if r["id"] in anderswo
        ]
    return {"bauteile": [t[2] for t in treffer[:limit]], "raeume": raeume[:20], "tueren": tueren[:20],
            "anlagen": [g[4] for g in gef[:20]], "stromkreise": stromkreise, "andere_gebaeude": andere}


def _anlagen_pfad(anlagen: dict, aid) -> list[str]:
    """Namen von der obersten Anlage bis zu dieser (zyklensicher)."""
    namen, gesehen = [], set()
    while aid in anlagen and aid not in gesehen:
        gesehen.add(aid)
        namen.append(anlagen[aid]["name"])
        aid = anlagen[aid]["eltern_id"]
    return namen[::-1]
