"""Leitungsnetz aus den TGA-Plänen: Status, Neuberechnung, Bereich hinter einem Bauteil,
abgeleitete Verknüpfungen, Einspeisungen, Zählerbereiche und Anlagen mit ihren Leitungen."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .. import anlagennetz, db, fluss, netz, zusammenhaenge
from ..auth import Benutzer, bearbeiter

router = APIRouter(prefix="/api/netz")


class Aufbau(BaseModel):
    gebaeude_id: int


class Einspeisung(BaseModel):
    gebaeude_id: int
    bauteil_id: int
    an: bool = True


def _status(gebaeude_id: int) -> dict:
    try:
        return netz.status(gebaeude_id)
    except netz.NetzFehlt as ex:
        raise HTTPException(404, str(ex)) from ex


@router.get("")
def status(gebaeude_id: int = Query(...)):
    st = _status(gebaeude_id)
    with db.verbindung() as conn:
        st["verknuepfungen"] = fluss.zusammenfassung(conn, gebaeude_id)
        st["zusammenhaenge"] = zusammenhaenge.zusammenfassung(conn, gebaeude_id)
        st["einspeisungen"] = [dict(r) for r in conn.execute(
            f"SELECT id, kennung, name FROM bauteile WHERE id IN ({','.join('?' * len(e))})", e)]             if (e := fluss.einspeisungen(conn, gebaeude_id)) else []
    st["abgleich_geplant"] = fluss.abgleich_geplant(gebaeude_id)
    return st


def _netz_da(gebaeude_id: int) -> None:
    if netz.info(gebaeude_id) is None:
        raise HTTPException(409, "Für dieses Gebäude ist noch kein Leitungsnetz berechnet.")


@router.post("/verknuepfungen")
def verknuepfungen_ableiten(daten: Aufbau, b: Benutzer = Depends(bearbeiter)):
    """Verknüpfungen jetzt aus dem Netz (und dem Zählerbaum im EM) ableiten."""
    _status(daten.gebaeude_id)
    _netz_da(daten.gebaeude_id)
    return fluss.abgleich_jetzt(daten.gebaeude_id)


@router.post("/einspeisung")
def einspeisung(daten: Einspeisung, b: Benutzer = Depends(bearbeiter)):
    """Bauteil als Einspeisung (Wurzel der Fließrichtung) festlegen bzw. zurücknehmen."""
    with db.verbindung() as conn:
        row = conn.execute("SELECT gebaeude_id, kennung FROM bauteile WHERE id=?", (daten.bauteil_id,)).fetchone()
        if row is None or row["gebaeude_id"] != daten.gebaeude_id:
            raise HTTPException(404, "Bauteil nicht gefunden.")
        liste = fluss.setze_einspeisung(conn, daten.gebaeude_id, daten.bauteil_id, daten.an)
        conn.execute(
            "INSERT INTO historie (bauteil_id, benutzer, zeit, aktion, details) VALUES (?,?,?,?,?)",
            (daten.bauteil_id, b.kurz, db.jetzt(), "Einspeisung festgelegt" if daten.an else "Einspeisung zurückgenommen", "{}"),
        )
    if netz.info(daten.gebaeude_id) is not None:
        fluss.plane_abgleich(daten.gebaeude_id, 1.0)
    return {"einspeisungen": liste}


@router.get("/zaehler")
def zaehler(gebaeude_id: int = Query(...), medium: str | None = Query(None, max_length=40),
            bauteil_id: int | None = Query(None)):
    """Zähler eines Versorgungsmediums mit ihren Bereichen (bis zum nächsten Zähler).
    Mit ``bauteil_id`` (ohne ``medium``): das Medium, in dem dieser Zähler hängt."""
    _status(gebaeude_id)
    if netz.info(gebaeude_id) is None:
        return JSONResponse({"zustand": "fehlt"}, status_code=202)
    if bauteil_id is not None and medium is None:
        z = fluss.zaehler_von(gebaeude_id, bauteil_id)
        if z is None:
            raise HTTPException(404, "Der Zähler hängt in keinem Versorgungsnetz aus den TGA-Plänen.")
        medium = z["medium"]
    try:
        return fluss.zaehler_bereiche(gebaeude_id, medium)
    except netz.NetzFehlt as ex:
        raise HTTPException(404, str(ex)) from ex


@router.post("/aufbauen", status_code=202)
def aufbauen(daten: Aufbau, b: Benutzer = Depends(bearbeiter)):
    st = _status(daten.gebaeude_id)
    if st["zustand"] == "keine_plaene":
        raise HTTPException(409, "Für dieses Gebäude gibt es keine umgewandelten TGA-Pläne.")
    netz.starte_aufbau(daten.gebaeude_id)
    return _status(daten.gebaeude_id)


@router.get("/bereich")
def bereich(gebaeude_id: int = Query(...), bauteil_id: int = Query(...), medium: str | None = Query(None, max_length=40),
            richtung: str = Query("auto", pattern="^(auto|umgekehrt|ganz)$")):
    st = _status(gebaeude_id)
    z = st["zustand"]
    if z == "keine_plaene":
        raise HTTPException(404, "Für dieses Gebäude gibt es keine umgewandelten TGA-Pläne.")
    if z == "veraltet" and not st["geplant"]:
        netz.starte_aufbau(gebaeude_id)          # neu rechnen, solange mit dem alten Netz antworten
        z = "laeuft"
    if netz.info(gebaeude_id) is None:
        if z == "fehler":
            raise HTTPException(409, f"Leitungsnetz konnte nicht berechnet werden: {st['fehler']}")
        if z == "fehlt":
            netz.starte_aufbau(gebaeude_id)
        return JSONResponse({"zustand": "laeuft"}, status_code=202)
    try:
        erg = netz.bereich(gebaeude_id, bauteil_id, medium=medium, richtung=richtung)
    except netz.NetzFehlt as ex:
        raise HTTPException(404, str(ex)) from ex
    except LookupError as ex:
        raise HTTPException(404, str(ex)) from ex
    erg["zustand"] = z
    erg["veraltet"] = z != "aktuell"
    with db.verbindung() as conn:
        erg["einspeisung"] = bauteil_id in fluss.einspeisungen(conn, gebaeude_id)
    erg["zaehler"] = fluss.zaehler_von(gebaeude_id, bauteil_id)
    return erg


def _netz_bereit(gebaeude_id: int) -> JSONResponse | None:
    """Wie bei ``/bereich``: ohne Netz Aufbau anstoßen und 202 antworten; veraltet = altes Netz + Neubau."""
    st = _status(gebaeude_id)
    z = st["zustand"]
    if z == "keine_plaene":
        raise HTTPException(404, "Für dieses Gebäude gibt es keine umgewandelten TGA-Pläne.")
    if z == "veraltet" and not st["geplant"]:
        netz.starte_aufbau(gebaeude_id)
    if netz.info(gebaeude_id) is None:
        if z == "fehler":
            raise HTTPException(409, f"Leitungsnetz konnte nicht berechnet werden: {st['fehler']}")
        if z == "fehlt":
            netz.starte_aufbau(gebaeude_id)
        return JSONResponse({"zustand": "laeuft"}, status_code=202)
    return None


def _zuordnung_bereit(gebaeude_id: int) -> JSONResponse | None:
    """Netz da und Leitungen den Anlagen zugeordnet? Sonst 202 (Netz bzw. Zuordnung wird im Hintergrund gerechnet)."""
    warten = _netz_bereit(gebaeude_id)
    if warten is not None:
        return warten
    try:
        if anlagennetz.bereit(gebaeude_id) is None:
            return JSONResponse({"zustand": "rechnet"}, status_code=202)
    except netz.NetzFehlt as ex:
        raise HTTPException(404, str(ex)) from ex
    except RuntimeError as ex:
        raise HTTPException(409, f"Leitungen konnten den Anlagen nicht zugeordnet werden: {ex}") from ex
    return None


@router.get("/anlage")
def anlage(gebaeude_id: int = Query(...), anlage_id: int | None = Query(None), bauteil_id: int | None = Query(None)):
    """Leitungen einer Anlage samt Teilanlagen (sicher/vermutet je Medium und Geschoss).
    Mit ``bauteil_id`` statt ``anlage_id``: die oberste Anlage des Bauteils."""
    if anlage_id is None:
        if bauteil_id is None:
            raise HTTPException(422, "anlage_id oder bauteil_id angeben.")
        anlage_id = anlagennetz.anlage_von_bauteil(gebaeude_id, bauteil_id)
        if anlage_id is None:
            raise HTTPException(404, "Das Bauteil gehört zu keiner Anlage.")
    warten = _zuordnung_bereit(gebaeude_id)
    if warten is not None:
        return warten
    try:
        return anlagennetz.fuer_anlage(gebaeude_id, anlage_id)
    except (netz.NetzFehlt, LookupError) as ex:
        raise HTTPException(404, str(ex)) from ex


@router.get("/anlagen")
def anlagen(gebaeude_id: int = Query(...), gewerk: str | None = Query(None, max_length=20)):
    """Alle Anlagen eines Gewerks mit ihren Leitungen, je Anlage eine Farbe."""
    warten = _zuordnung_bereit(gebaeude_id)
    if warten is not None:
        return warten
    try:
        return anlagennetz.uebersicht(gebaeude_id, gewerk)
    except netz.NetzFehlt as ex:
        raise HTTPException(404, str(ex)) from ex
