"""Gewerke nach DIN 276: Schlüssel, alte Freitexte, Rangfolge je Bauteil, Szene."""

from __future__ import annotations

import sqlite3

import pytest


def test_normalisiere_kg_medien():
    from app import gewerke
    assert [gewerke.normalisiere(x) for x in ("HLS", "Sanitär", " elt ", "MSR", "RLT", "BAU", "FÖR", "hzg", "", None, "xyz")] == [
        "san", "san", "elt", "msr", "rlt", "bau", "foer", "hzg", "", "", ""]
    assert (gewerke.aus_kg("412"), gewerke.aus_kg("42x"), gewerke.aus_kg("444"), gewerke.aus_kg("481"), gewerke.aus_kg("")) == (
        "san", "hzg", "elt", "msr", "")
    # erstes Medium nach der Reihenfolge in MEDIEN; „sonstige“ verrät nichts
    assert gewerke.aus_medien(["heizung", "tww"]) == "san"
    assert gewerke.aus_medien(["hzg_vl"]) == "hzg" and gewerke.aus_medien(["luft"]) == "rlt"
    assert gewerke.aus_medien(["sonstige"]) is None and gewerke.aus_medien([]) is None
    assert set(gewerke.MEDIUM_GEWERK.values()) <= gewerke.SCHLUESSEL
    assert set(gewerke.ART_GEWERK.values()) <= gewerke.SCHLUESSEL


def test_sql_normalisiere_wie_python():
    from app import gewerke
    conn = sqlite3.connect(":memory:")
    for text in ("HLS", "hls", "Sanitär", "SANITÄR", "Lüftung", "LÜFTUNG", "Heizung", "ga", "GLT", "x", ""):
        sql = conn.execute(f"SELECT {gewerke.sql_normalisiere('?')}".replace("lower(trim(?))", "lower(trim(:t))"),
                           {"t": text}).fetchone()[0]
        assert sql == gewerke.normalisiere(text), text


def _gid(client):
    return client.get("/api/gebaeude").json()[0]["id"]


def _typ(client, schluessel):
    return next(t for t in client.get("/api/typen").json() if t["schluessel"] == schluessel)


def _bauteil(client, geschoss, typ_id, anlage_id=None, **extra):
    r = client.post("/api/bauteile", json={"name": "B", "typ_id": typ_id, "geschoss_id": geschoss, "x": 0, "y": 0,
                                           "zugang": "frei", "anlage_id": anlage_id, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _szene_bauteil(client, bid):
    return next(b for b in client.get("/api/szene").json()["bauteile"] if b["id"] == bid)


def test_rangfolge_und_eingaben(client):
    from app import db
    gid = _gid(client)
    g = client.post("/api/geschosse", json={"gebaeude_id": gid, "name": "EG", "kurz": "EG"}).json()["id"]
    # Anlage „Heizung“ (alter Freitext → Schlüssel), Teilanlage ohne Gewerk erbt
    heiz = client.post("/api/anlagen", json={"gebaeude_id": gid, "name": "Heizung", "gewerk": "Heizung"}).json()
    assert heiz["gewerk"] == "hzg"
    teil = client.post("/api/anlagen", json={"gebaeude_id": gid, "name": "Strang", "eltern_id": heiz["id"]}).json()
    assert client.post("/api/anlagen", json={"gebaeude_id": gid, "name": "X", "gewerk": "Quatsch"}).status_code == 422

    schieber, sonst = _typ(client, "schieber"), _typ(client, "sonstiges")
    assert schieber["gewerk"] == "san" and sonst["gewerk"] == ""
    in_anlage = _bauteil(client, g, schieber["id"], teil["id"])
    nur_typ = _bauteil(client, g, schieber["id"])
    nichts = _bauteil(client, g, sonst["id"])
    assert (in_anlage["gewerk_wirksam"], in_anlage["gewerk_quelle"], in_anlage["gewerk"]) == ("hzg", "anlage", None)
    s = {b["id"]: b for b in client.get("/api/szene").json()["bauteile"]}
    assert (s[in_anlage["id"]]["gewerk"], s[in_anlage["id"]]["gewerk_quelle"]) == ("hzg", "anlage")
    assert (s[nur_typ["id"]]["gewerk"], s[nur_typ["id"]]["gewerk_quelle"]) == ("san", "typ")
    assert (s[nichts["id"]]["gewerk"], s[nichts["id"]]["gewerk_quelle"]) == ("sonst", "sonst")

    # Netz schlägt Anlage, Hand schlägt Netz; "" = wieder automatisch
    with db.verbindung() as conn:
        conn.execute("UPDATE bauteile SET gewerk_netz='san' WHERE id=?", (in_anlage["id"],))
    assert _szene_bauteil(client, in_anlage["id"])["gewerk_quelle"] == "netz"
    r = client.patch(f"/api/bauteile/{in_anlage['id']}", json={"version": in_anlage["version"], "gewerk": "elt"})
    assert r.status_code == 200 and (r.json()["gewerk"], r.json()["gewerk_wirksam"], r.json()["gewerk_quelle"]) == (
        "elt", "elt", "hand")
    r = client.patch(f"/api/bauteile/{in_anlage['id']}", json={"version": r.json()["version"], "gewerk": ""})
    assert (r.json()["gewerk"], r.json()["gewerk_wirksam"]) == (None, "san")
    assert client.patch(f"/api/bauteile/{nur_typ['id']}", json={"version": 1, "gewerk": "xyz"}).status_code == 422
    assert client.get("/api/bauteile", params={"gebaeude_id": gid}).json()[0]["gewerk"] in {"san", "hzg", "sonst"}

    # Typ-Gewerk: altes Kürzel wird umgeschrieben, Unbekanntes abgelehnt
    r = client.patch(f"/api/typen/{sonst['id']}", json={"gewerk": "ELT"})
    assert r.status_code == 200 and _typ(client, "sonstiges")["gewerk"] == "elt"
    assert _szene_bauteil(client, nichts["id"])["gewerk"] == "elt"
    assert client.patch(f"/api/typen/{sonst['id']}", json={"gewerk": "irgendwas"}).status_code == 422
    assert client.post("/api/typen", json={"name": "Neu", "gewerk": "Kälte"}).json()["gewerk"] == "rlt"


def test_szene_liefert_gewerke_und_tga_gewerk(client):
    from app import db
    gid = _gid(client)
    g = client.post("/api/geschosse", json={"gebaeude_id": gid, "name": "EG", "kurz": "EG"}).json()["id"]
    with db.verbindung() as conn:
        conn.execute("INSERT INTO plaene (geschoss_id, art, dateiname, sha256, aktiv, status, ansicht_hash, hochgeladen_am) "
                     "VALUES (?, 'tga-hzg', 'h.dwg', 'x', 1, 'fertig', 'abc', ?)", (g, db.jetzt()))
    s = client.get("/api/szene").json()
    assert [x["schluessel"] for x in s["gewerke"]][:2] == ["san", "hzg"] and s["gewerke"][-1]["schluessel"] == "sonst"
    assert s["medien_gewerk"]["twk"] == "san" and s["art_gewerk"]["tga-elt"] == "elt"
    (geschoss,) = [x for x in s["geschosse"] if x["id"] == g]
    assert geschoss["tga"][0]["gewerk"] == "hzg"


@pytest.mark.parametrize("kg, erwartet", [("412", "san"), ("421", "hzg"), ("434", "rlt"), ("", "")])
def test_aks_kg(kg, erwartet):
    from app.aks_import import _kg_info
    assert _kg_info(kg)[0] == erwartet
