"""Energiemanager: Status, Zählerliste (Auswahl im Formular), Kennzahlen je Zähler-Bauteil,
Zählerschema (Baum aus EM-Zählerbaum + Zählern im Leitungsnetz), Zuordnungsvorschläge EM ↔ Bauteil,
Lastgang (Stundenwerte über zwei Jahre) je EM-Zähler."""

from __future__ import annotations

import json
from datetime import date

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

from .. import db, em, em_zuordnung, fluss, lastgang as lastgang_rechnung, netz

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
    """Alle EM-Zähler (Auswahl im Formular) mit Standort-Text, Elternzähler und „virtuell“."""
    return [{**_kurz(m), "standort": em_zuordnung.standort(m), "eltern_id": m.get("eltern_id"), "virtuell": m.get("virtuell", False)}
            for m in sorted(_liste(), key=lambda m: m["name"])]


def _vorfahren(treffer: dict[int, dict], nach_id: dict[str, dict]) -> dict[str, dict]:
    """Echte EM-Zähler über den zugeordneten, die selbst keinem Bauteil zugeordnet sind
    (Einspeisung, Hauswasserzähler) – eigene Kästen im Zählerschema."""
    zugeordnet = {m["id"] for m in treffer.values()}
    return {p["id"]: p for m in treffer.values() for p in em_eltern(m, nach_id) if p["id"] not in zugeordnet}


@router.get("/werte")
def werte(gebaeude_id: int = Query(...)):
    """Kennzahlen aller Zähler-Bauteile mit „EM-Zähler“ (12 Monate, Vorjahr, Rest, Grundlast),
    dazu ``vorfahren`` = Kennzahlen der EM-Zähler darüber ohne eigenes Bauteil."""
    liste = _liste()
    treffer, ohne = _zuordnung(gebaeude_id, liste)
    kinder = em.kinder(liste)
    nach_id = {x["id"]: x for x in liste}
    vorfahren = _vorfahren(treffer, nach_id)
    ids = {m["id"] for m in treffer.values()}
    oben = ids | set(vorfahren)
    alle = oben | {k["id"] for mid in oben for k in kinder.get(mid, [])}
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
    for bid, m in treffer.items():
        k = [x["id"] for x in kinder.get(m["id"], [])]
        ist_unter = ist_unterzaehler(m, nach_id)
        out[str(bid)] = {"em": _kurz(m), "unterzaehler_em": len(k), **em.kennzahlen(m["id"], monate, k),
                         "grundlast": _grundlast_info(grund.get(m["id"]), ist_unter)}
    vor = {}
    for mid, m in vorfahren.items():
        k = [x["id"] for x in kinder.get(mid, [])]
        vor[mid] = {"em": _kurz(m), "unterzaehler_em": len(k), **em.kennzahlen(mid, monate, k)}
    return {"zaehler": out, "vorfahren": vor, "ohne_treffer": {str(b): w for b, w in ohne.items()},
            "stand": date.today().isoformat()}


@router.get("/schema")
def schema(gebaeude_id: int = Query(...), medium: str | None = None):
    """Zählerschema als Baum: Knoten = Zähler im Leitungsnetz (``medium``) + zugeordnete
    EM-Zähler desselben EM-Teilbaums + EM-Zähler darüber ohne Bauteil (Einspeisung …).

    Eltern: mit EM-Zuordnung der nächste echte EM-Zähler darüber (der EM-Baum ist maßgeblich),
    sonst der Zähler davor im Netz. ``still`` = ohne EM, ohne eigenen Bereich (≤ 1 Netzteil)
    und nur mit stillen Kindern – im Schema eingeklappt („+ n weitere“). Werte holt der
    Browser über ``/werte`` (``zaehler`` je Bauteil, ``vorfahren`` je EM-Zähler)."""
    try:
        bereiche = fluss.zaehler_bereiche(gebaeude_id, medium, geometrie=False)
    except netz.NetzFehlt:
        bereiche = {"medium": None, "medien": [], "zaehler": []}
    knoten: dict[str, dict] = {}
    for z in bereiche["zaehler"]:
        knoten[f"b{z['bauteil_id']}"] = {
            "id": f"b{z['bauteil_id']}", "bauteil_id": z["bauteil_id"], "kennung": z["kennung"], "name": z["name"],
            "em_feld": z["em_feld"], "em": None, "index": z["index"], "farbe": z["farbe"], "teile": z["teile"],
            "laenge_m": z["laenge_m"], "geschosse": z["geschosse"], "bauteile": z["bauteile"], "unsicher": z["unsicher"],
            "netz_eltern": z["eltern"],
        }
    em_info = {"konfiguriert": em.konfiguriert(), "fehler": None}
    nach_id: dict[str, dict] = {}
    treffer: dict[int, dict] = {}
    if em_info["konfiguriert"]:
        try:
            liste = em.zaehler_liste()
            nach_id = {x["id"]: x for x in liste}
            treffer, _ = _zuordnung(gebaeude_id, liste)
        except em.EmFehler as ex:
            em_info["fehler"] = str(ex)
    if treffer:
        def wurzel(m):
            kette = em_eltern(m, nach_id)
            return kette[-1]["id"] if kette else m["id"]
        im_netz = [treffer[int(k[1:])] for k in knoten if int(k[1:]) in treffer]
        # Zähler-Bauteile ohne Netz aus demselben EM-Teilbaum dazu; ganz ohne Netz alle zugeordneten.
        # Hat das Netz Zähler, aber keiner ist zugeordnet, bleibt unklar, welcher Teilbaum passt → keine.
        wurzeln = {wurzel(m) for m in im_netz} if im_netz else (set() if knoten else {wurzel(m) for m in treffer.values()})
        if wurzeln:
            with db.verbindung() as conn:
                namen = {r["id"]: dict(r) for r in conn.execute(
                    "SELECT id, kennung, name, felder FROM bauteile WHERE gebaeude_id=? AND status<>'entfernt'",
                    (gebaeude_id,))}
            for bid, m in treffer.items():
                if f"b{bid}" in knoten or wurzel(m) not in wurzeln or bid not in namen:
                    continue
                r = namen[bid]
                knoten[f"b{bid}"] = {
                    "id": f"b{bid}", "bauteil_id": bid, "kennung": r["kennung"], "name": r["name"],
                    "em_feld": (json.loads(r["felder"] or "{}") or {}).get(em.FELD), "em": None, "index": None,
                    "farbe": None, "teile": 0, "laenge_m": 0, "geschosse": [], "bauteile": 0, "unsicher": 0,
                    "netz_eltern": None,
                }
        knoten_von_em: dict[str, str] = {}
        for k in list(knoten):
            m = treffer.get(knoten[k]["bauteil_id"])
            if m is not None:
                knoten[k]["em"] = _kurz(m)
                knoten_von_em.setdefault(m["id"], k)
        for mid, p in _vorfahren({b: treffer[b] for b in treffer if f"b{b}" in knoten}, nach_id).items():
            knoten[f"em:{mid}"] = {
                "id": f"em:{mid}", "bauteil_id": None, "kennung": None, "name": p["name"], "em_feld": None,
                "em": _kurz(p), "index": None, "farbe": None, "teile": 0, "laenge_m": 0, "geschosse": [],
                "bauteile": 0, "unsicher": 0, "netz_eltern": None,
            }
            knoten_von_em.setdefault(mid, f"em:{mid}")
    else:
        knoten_von_em = {}
    for k, n in knoten.items():
        eltern = None
        m = nach_id.get(n["em"]["id"]) if n["em"] else None
        if m is not None:
            eltern = next((knoten_von_em[p["id"]] for p in em_eltern(m, nach_id) if p["id"] in knoten_von_em), None)
        elif n["netz_eltern"] is not None and f"b{n['netz_eltern']}" in knoten:
            eltern = f"b{n['netz_eltern']}"
        n["eltern"] = eltern if eltern != k else None
    kinder: dict[str | None, list[str]] = {}
    for k, n in knoten.items():
        kinder.setdefault(n["eltern"], []).append(k)
    still: dict[str, bool] = {}

    def ist_still(k, gesehen=frozenset()):
        if k in still:
            return still[k]
        n = knoten[k]
        eigen = n["em"] is None and n["teile"] <= 1
        still[k] = eigen and all(ist_still(c, gesehen | {k}) for c in kinder.get(k, []) if c not in gesehen)
        return still[k]
    for k, n in knoten.items():
        n["still"] = ist_still(k)
        n.pop("netz_eltern", None)
    return {"medium": bereiche["medium"], "medien": bereiche["medien"], "em": em_info,
            "knoten": sorted(knoten.values(), key=lambda n: (n["kennung"] or "", n["name"] or ""))}


@router.get("/zuordnung")
def zuordnung(gebaeude_id: int = Query(...)):
    """Vorschläge für EM-Zähler ohne Bauteil (Standort-Text, Räume/Anlagen dahinter, Raum, Nummer,
    Elternzähler) – nur lesend; übernommen wird im Browser per Bauteil-PATCH (Feld „EM-Zähler“)."""
    liste = _liste()
    treffer, _ = _zuordnung(gebaeude_id, liste)
    with db.verbindung() as conn:
        if conn.execute("SELECT 1 FROM gebaeude WHERE id=?", (gebaeude_id,)).fetchone() is None:
            raise HTTPException(404, "Gebäude nicht gefunden.")
        return em_zuordnung.vorschlaege(conn, gebaeude_id, liste, treffer)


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


@router.get("/kurz/{bauteil_id}")
def zaehler_kurz(bauteil_id: int):
    """Wenige Werte für die Begehung (Zähler in Sichtweite): EM-Zähler, 13 Monate mit Vorjahr, 12-Monats-Verbrauch.
    Ohne Grundlast (Stundenwerte), Netz und Unterzähler – kommt meist aus dem Zwischenspeicher. Zähler ohne EM-Feld
    bzw. ohne Treffer im EM: ``em`` null + ``grund`` (kein 404 – die Begehung fragt jeden Zähler in Sichtweite)."""
    with db.verbindung() as conn:
        row = conn.execute("SELECT felder FROM bauteile WHERE id=?", (bauteil_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Bauteil nicht gefunden.")
    wert = (json.loads(row["felder"] or "{}") or {}).get(em.FELD)
    if not wert:
        return {"bauteil_id": bauteil_id, "em": None, "grund": "Am Bauteil ist kein EM-Zähler eingetragen."}
    m = em.zuordnen(str(wert), _liste())
    if m is None:
        return {"bauteil_id": bauteil_id, "em": None, "grund": f"Im Energiemanager gibt es keinen Zähler „{wert}“."}
    try:
        monate = em.monatswerte([m["id"]])
    except em.EmFehler as ex:
        raise HTTPException(502, str(ex)) from None
    heute = date.today()
    w = monate.get(m["id"], {})
    reihe = []
    for i in range(12, -1, -1):
        mon = em.monatsanfang(heute, i).isoformat()[:7]
        reihe.append({"monat": mon, "wert": w.get(mon), "vorjahr": w.get(em.monatsanfang(heute, i + 12).isoformat()[:7]),
                      "laufend": i == 0})
    kz = em.kennzahlen(m["id"], monate, [])
    return {"bauteil_id": bauteil_id, "em": _kurz(m), "monate": reihe,
            **{k: kz[k] for k in ("j12", "vj12", "aenderung", "daten_bis", "zeitraum")}}


@router.get("/lastgang")
def lastgang(em_id: str = Query(..., min_length=1, max_length=64), gebaeude_id: int | None = None):
    """Lastgang eines EM-Zählers (auch ohne Bauteil): Tageswerte, Stundenmatrix (base64 float32,
    Tage × 24 Ortsstunden), Sprünge, Datenqualität; dazu EM-Eltern und Unterzähler zum Weiterklicken
    (mit ``gebaeude_id`` samt zugeordnetem Bauteil). Erstes Laden: 202 mit Fortschritt in Stücken."""
    liste = _liste()
    nach_id = {x["id"]: x for x in liste}
    m = nach_id.get(em_id)
    if m is None:
        raise HTTPException(404, "Im Energiemanager gibt es keinen Zähler mit dieser ID.")
    try:
        erg, lauf = em.lastgang(em_id)
    except em.EmFehler as ex:
        raise HTTPException(502, str(ex)) from None
    if lauf:
        return JSONResponse({"zustand": "laedt", **lauf}, status_code=202)
    bauteil_von: dict[str, int] = {}
    if gebaeude_id is not None:
        treffer, _ = _zuordnung(gebaeude_id, liste)
        bauteil_von = {mm["id"]: b for b, mm in treffer.items()}
    kinder = sorted(em.kinder(liste).get(em_id, []), key=lambda k: k["name"])
    return {
        "em": {**_kurz(m), "standort": em_zuordnung.standort(m), "virtuell": bool(m.get("virtuell"))},
        "bauteil_id": bauteil_von.get(em_id),
        "eltern": [{**_kurz(p), "bauteil_id": bauteil_von.get(p["id"])} for p in em_eltern(m, nach_id)],
        "kinder": [{**_kurz(k), "bauteil_id": bauteil_von.get(k["id"]), "virtuell": bool(k.get("virtuell"))} for k in kinder],
        "einheit": m["einheit"], "leistung_einheit": lastgang_rechnung.leistung_einheit(m["einheit"]),
        **erg, "stand": date.today().isoformat(),
    }
