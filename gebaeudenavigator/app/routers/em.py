"""Energiemanager: Status, Zählerliste (Auswahl im Formular), Kennzahlen je Zähler-Bauteil."""

from __future__ import annotations

import json
from datetime import date

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

from .. import db, em, fluss

router = APIRouter(prefix="/api/em")


def _liste() -> list[dict]:
    if not em.konfiguriert():
        raise HTTPException(409, "Energiemanager ist nicht eingerichtet (Add-on-Optionen em_url, em_benutzer, em_passwort).")
    try:
        return em.zaehler_liste()
    except em.EmFehler as ex:
        raise HTTPException(502, str(ex)) from None


def _kurz(m: dict) -> dict:
    return {"id": m["id"], "name": m["name"], "nummer": m["nummer"], "einheit": m["einheit"], "art": m["art"]}


def _zuordnung(gebaeude_id: int, liste: list[dict]) -> tuple[dict[int, dict], dict[int, str]]:
    """({Bauteil: EM-Zähler}, {Bauteil: Feldwert ohne Treffer})."""
    with db.verbindung() as conn:
        rows = conn.execute("SELECT id, felder FROM bauteile WHERE gebaeude_id=? AND status<>'entfernt'",
                            (gebaeude_id,)).fetchall()
    treffer, ohne = {}, {}
    for r in rows:
        wert = (json.loads(r["felder"] or "{}") or {}).get(em.FELD)
        if not wert or not str(wert).strip():
            continue
        m = em.zuordnen(str(wert), liste)
        if m:
            treffer[r["id"]] = m
        else:
            ohne[r["id"]] = str(wert)
    return treffer, ohne


def em_eltern(m: dict, nach_id: dict[str, dict]) -> list[dict]:
    """Echte (nicht virtuelle) EM-Zähler über diesem, vom nächsten aufwärts (zyklensicher)."""
    out, gesehen = [], {m["id"]}
    p = nach_id.get(m.get("eltern_id") or "")
    while p is not None and p["id"] not in gesehen:
        gesehen.add(p["id"])
        if not p.get("virtuell"):
            out.append(p)
        p = nach_id.get(p.get("eltern_id") or "")
    return out


def ist_unterzaehler(m: dict, nach_id: dict[str, dict]) -> bool:
    """Unterzähler = mindestens zwei echte Zähler darüber im EM-Baum (Hauswasserzähler →
    Bereichszähler → Unterzähler). Hauptzähler = oberster echter Zähler oder direkt darunter –
    bei EPH die 7 Bereichszähler am Kaltwasserverteiler 7.OG (Konzert, Hotel, Wohnen …), die alle
    unter dem Hauswasserzähler hängen (mit „EM-Eltern vorhanden“ galt jeder Zähler als Unterzähler)."""
    return len(em_eltern(m, nach_id)) >= 2


def _grundlast_info(g: dict | None, unterzaehler: bool) -> dict | None:
    if not g:
        return None
    a, v = g.get("aktuell"), g.get("vorjahr")
    tage = g.get("tage") or []
    return {
        "aktuell": a, "vorjahr": v, "daten_bis": g.get("daten_bis"), "unterzaehler": unterzaehler,
        # jede Nacht Durchfluss > 0 → Dauerlauf; nur bei Unterzählern gemeldet (Hauptzähler laufen nachts oft durch – Rico)
        "dauerlauf": unterzaehler and bool(tage) and len(tage) >= 7 and all(x > 0 for _, x in tage[-7:]),
        "gestiegen": a is not None and v is not None and a > 0 and a > v * 1.5 and a - v > 0.005,
    }


@router.get("/status")
def status():
    if not em.konfiguriert():
        return {"konfiguriert": False}
    try:
        liste = em.zaehler_liste()
    except em.EmFehler as ex:
        return {"konfiguriert": True, "erreichbar": False, "fehler": str(ex)}
    return {"konfiguriert": True, "erreichbar": True, "zaehler": len(liste)}


@router.get("/liste")
def liste():
    return [_kurz(m) for m in sorted(_liste(), key=lambda m: m["name"])]


@router.get("/werte")
def werte(gebaeude_id: int = Query(...)):
    """Kennzahlen aller Zähler-Bauteile mit „EM-Zähler“ (12 Monate, Vorjahr, Rest, Grundlast)."""
    liste = _liste()
    treffer, ohne = _zuordnung(gebaeude_id, liste)
    kinder = em.kinder(liste)
    ids = {m["id"] for m in treffer.values()}
    alle = ids | {k["id"] for mid in ids for k in kinder.get(mid, [])}
    try:
        # Werte fehlen im Zwischenspeicher → im Hintergrund holen, der Browser fragt nach
        lauf = em.vorladen(sorted(alle), sorted(ids))
        if lauf:
            return JSONResponse({"zustand": "laedt", **lauf}, status_code=202)
        monate = em.monatswerte(sorted(alle))
        grund = em.grundlast(sorted(ids))
    except em.EmFehler as ex:
        raise HTTPException(502, str(ex)) from None
    out = {}
    nach_id = {x["id"]: x for x in liste}
    for bid, m in treffer.items():
        k = [x["id"] for x in kinder.get(m["id"], [])]
        ist_unter = ist_unterzaehler(m, nach_id)
        out[str(bid)] = {"em": _kurz(m), "unterzaehler_em": len(k), **em.kennzahlen(m["id"], monate, k),
                         "grundlast": _grundlast_info(grund.get(m["id"]), ist_unter)}
    return {"zaehler": out, "ohne_treffer": {str(b): w for b, w in ohne.items()}, "stand": date.today().isoformat()}


@router.get("/zaehler/{bauteil_id}")
def zaehler(bauteil_id: int):
    """Ein Zähler im Detail: Monate (mit Vorjahr), Unterzähler im EM, Rest, Grundlast je Tag."""
    with db.verbindung() as conn:
        row = conn.execute("SELECT id, gebaeude_id, felder FROM bauteile WHERE id=?", (bauteil_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Bauteil nicht gefunden.")
    wert = (json.loads(row["felder"] or "{}") or {}).get(em.FELD)
    if not wert:
        raise HTTPException(404, "Am Bauteil ist kein EM-Zähler eingetragen.")
    liste = _liste()
    m = em.zuordnen(str(wert), liste)
    if m is None:
        raise HTTPException(404, f"Im Energiemanager gibt es keinen Zähler „{wert}“.")
    kinder = em.kinder(liste).get(m["id"], [])
    treffer, _ = _zuordnung(row["gebaeude_id"], liste)
    bauteil_von = {mm["id"]: b for b, mm in treffer.items()}
    try:
        monate = em.monatswerte([m["id"]] + [k["id"] for k in kinder])
        grund = em.grundlast([m["id"]])
    except em.EmFehler as ex:
        raise HTTPException(502, str(ex)) from None
    heute = date.today()
    reihe = []
    for i in range(12, -1, -1):
        mon = em.monatsanfang(heute, i).isoformat()[:7]
        vj = em.monatsanfang(heute, i + 12).isoformat()[:7]
        w = monate.get(m["id"], {})
        unter = [monate.get(k["id"], {}).get(mon) for k in kinder]
        reihe.append({"monat": mon, "wert": w.get(mon), "vorjahr": w.get(vj),
                      "unterzaehler": round(sum(x for x in unter if x is not None), 3) if kinder and any(x is not None for x in unter) else None,
                      "laufend": i == 0})
    kz = em.kennzahlen(m["id"], monate, [k["id"] for k in kinder])
    zwoelf = [r["monat"] for r in reihe[:-1]]
    unter = []
    for k in sorted(kinder, key=lambda x: x["name"]):
        w = monate.get(k["id"], {})
        da = [w[x] for x in zwoelf if x in w]
        unter.append({**_kurz(k), "j12": round(sum(da), 3) if da else None, "bauteil_id": bauteil_von.get(k["id"])})
    g = grund.get(m["id"]) or {}
    nach_id = {x["id"]: x for x in liste}
    eltern = em_eltern(m, nach_id)
    return {
        "bauteil_id": bauteil_id, "em": _kurz(m), "monate": reihe, **kz, "unterzaehler": unter,
        "em_eltern": [_kurz(p) for p in eltern],
        "grundlast": {**(_grundlast_info(g, ist_unterzaehler(m, nach_id)) or {}), "tage": g.get("tage", [])},
        "netz": fluss.zaehler_von(row["gebaeude_id"], bauteil_id),
    }
