"""Begehung: Raum über die Nummer finden (auch in einem anderen Gebäude) und Raum-Etiketten mit QR auf ``?raum=``."""

from __future__ import annotations

from test_api import _geschoss


def _raum(geschoss_id: int, nummer: str, name: str, x: float = 1.0, y: float = 2.0) -> None:
    from app import db
    with db.verbindung() as conn:
        conn.execute("INSERT INTO raeume (geschoss_id, nummer, name, x, y) VALUES (?,?,?,?,?)",
                     (geschoss_id, nummer, name, x, y))


def test_raum_finden_ueber_gebaeude(client):
    eg = _geschoss(client)
    zweites = client.post("/api/gebaeude", json={"name": "Probehaus", "kurz": "PH"}).json()["id"]
    og = _geschoss(client, kurz="OG1", gebaeude_id=zweites)
    _raum(eg["id"], "EG-101", "Büro", 3.0, -4.0)
    _raum(og["id"], "eg-101", "Lager")          # andere Schreibweise im anderen Gebäude
    _raum(og["id"], "EG-1010", "Flur")

    treffer = client.get("/api/raeume/finde", params={"nummer": "EG-101"}).json()
    assert [(t["gebaeude_id"], t["nummer"]) for t in treffer] == [(eg["gebaeude_id"], "EG-101"), (zweites, "eg-101")]
    assert treffer[0]["geschoss_id"] == eg["id"] and (treffer[0]["x"], treffer[0]["y"]) == (3.0, -4.0)
    # gleiche Schreibweise zuerst, Leerzeichen egal
    assert client.get("/api/raeume/finde", params={"nummer": "eg-101"}).json()[0]["gebaeude_id"] == zweites
    assert len(client.get("/api/raeume/finde", params={"nummer": " EG - 101 "}).json()) == 2
    assert client.get("/api/raeume/finde", params={"nummer": "EG-999"}).json() == []
    assert client.get("/api/raeume/finde", params={"nummer": "  "}).json() == []


def test_raum_etiketten(client):
    eg = _geschoss(client)
    gid = eg["gebaeude_id"]
    _raum(eg["id"], "EG-101", "Büro <Leitung>")
    basis = "https://beispiel.invalid/abc_gebaeudenavigator"
    seite = client.get("/api/etiketten/raeume", params={"gebaeude_id": gid, "nummern": "EG-101,EG-102", "basis": basis})
    assert seite.status_code == 200, seite.text
    assert seite.text.count("<svg") == 2
    assert "Büro &lt;Leitung&gt;" in seite.text and "<Leitung>" not in seite.text    # Raumname escaped
    assert "Raum · EG · Begehung starten" in seite.text and "Raum · Begehung starten" in seite.text   # 102 unbekannt
    from app.routers.etiketten import qr_raum_ziel
    assert qr_raum_ziel(basis, "1.OG-3+4") == f"{basis}?raum=1.OG-3%2B4"
    assert qr_raum_ziel(basis + "?x=1", "EG-1") == f"{basis}?x=1&raum=EG-1"
    for falsch in ("EG 101", "<b>", "x" * 41):
        r = client.get("/api/etiketten/raeume", params={"gebaeude_id": gid, "nummern": falsch, "basis": basis})
        assert r.status_code == 422, falsch
    assert client.get("/api/etiketten/raeume", params={"gebaeude_id": gid, "nummern": ",", "basis": basis}).status_code == 422
    assert client.get("/api/etiketten/raeume", params={"gebaeude_id": gid, "nummern": "EG-101", "groesse_cm": 7,
                                                       "basis": basis}).status_code == 422
    assert client.get("/api/etiketten/raeume", params={"gebaeude_id": gid, "nummern": "EG-101",
                                                       "basis": "javascript:alert(1)"}).status_code == 400
    # Bauteil-Etiketten unverändert (gemeinsame Druckseite)
    client.post("/api/vorrat", json={"gebaeude_id": gid, "anzahl": 1})
    alt = client.get("/api/etiketten", params={"kennungen": "LH-0001", "basis": basis})
    assert alt.status_code == 200 and alt.text.count("<svg") == 1 and "Etiketten (1)" in alt.text
