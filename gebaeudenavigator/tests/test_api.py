"""Integrationstests der API (TestClient, gefälschte Ingress-Header)."""

from __future__ import annotations

import gzip
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import __version__
from app.cad.geometrie_format import lese_ansicht
from conftest import warte_auf_plan

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 100


def _lh(client) -> int:
    return next(g["id"] for g in client.get("/api/gebaeude").json() if g["kurz"] == "LH")


def _geschoss(client, kurz="EG", sort=0, hoehe=0.0, gebaeude_id=None) -> dict:
    gid = gebaeude_id or _lh(client)
    r = client.post("/api/geschosse", json={"gebaeude_id": gid, "name": kurz, "kurz": kurz,
                                            "sortierung": sort, "hoehe_m": hoehe, "geschosshoehe_m": 4})
    assert r.status_code == 201, r.text
    return r.json()


def _typ_id(client, schluessel="schieber") -> int:
    return next(t["id"] for t in client.get("/api/typen").json() if t["schluessel"] == schluessel)


def _bauteil(client, geschoss_id, name="Schieber TW", **extra) -> dict:
    daten = {"name": name, "typ_id": _typ_id(client), "geschoss_id": geschoss_id, "x": 1.5, "y": -2.0,
             "z": 0.8, "zugang": "hinter Revisionsklappe", **extra}
    r = client.post("/api/bauteile", json=daten)
    assert r.status_code == 201, r.text
    return r.json()


# --- Grundgerüst ------------------------------------------------------------

def test_version_passt_zu_config_yaml():
    text = (Path(__file__).parent.parent / "config.yaml").read_text(encoding="utf-8")
    assert re.search(r'^version:\s*"?([^"\n]+)"?', text, re.M).group(1) == __version__


def test_index_mit_ingress_pfad_und_csp(client):
    r = client.get("/")
    assert r.status_code == 200
    assert '<base href="/api/hassio_ingress/abc/">' in r.text
    nonce = re.search(r"'nonce-([^']+)'", r.headers["content-security-policy"]).group(1)
    assert f'nonce="{nonce}"' in r.text
    assert f"static/{__version__}/js/main.js" in r.text
    assert r.headers["x-content-type-options"] == "nosniff"
    assert client.get(f"/static/{__version__}/js/main.js").status_code == 200


def test_fremde_absender_werden_abgewiesen(client, monkeypatch):
    # TestClient meldet sich als Host "testclient" – nur das Ingress-Gateway ist vertraut
    monkeypatch.setenv("GN_VERTRAUTE_IPS", "172.30.32.2")
    assert client.get("/api/info").status_code == 403
    assert client.get("/").status_code == 403
    monkeypatch.setenv("GN_VERTRAUTE_IPS", "172.30.32.2,testclient")
    assert client.get("/api/info").status_code == 200


def test_info_benutzer_aus_headern(client):
    info = client.get("/api/info").json()
    assert info["benutzer"]["name"] == "rico"
    assert info["darf_bearbeiten"] is True
    assert info["dwg_verfuegbar"] is False


def test_bearbeiter_option_beschraenkt_schreiben(client, monkeypatch):
    g = _geschoss(client)
    monkeypatch.setenv("GN_BEARBEITER", "kunze, Toepfer")
    assert client.get("/api/info").json()["darf_bearbeiten"] is False
    r = client.post("/api/bauteile", json={"name": "x", "typ_id": 1, "geschoss_id": g["id"], "x": 0, "y": 0, "zugang": "z"})
    assert r.status_code == 403
    assert client.get("/api/szene").status_code == 200   # lesen geht
    ok = client.get("/api/info", headers={"X-Remote-User-Name": "Kunze"}).json()
    assert ok["darf_bearbeiten"] is True


# --- Bauteile ---------------------------------------------------------------

def test_bauteil_anlegen_kennung_und_historie(client):
    g = _geschoss(client)
    a = _bauteil(client, g["id"])
    b = _bauteil(client, g["id"], name="UV Technik", typ_id=_typ_id(client, "uv"))
    assert a["kennung"] == "LH-0001" and b["kennung"] == "LH-0002"
    assert a["historie"][0]["aktion"] == "angelegt"
    assert a["erstellt_von"] == "Rico"
    szene = client.get("/api/szene").json()
    assert [x["kennung"] for x in szene["bauteile"]] == ["LH-0001", "LH-0002"]


def test_zugang_ist_pflicht(client):
    g = _geschoss(client)
    r = client.post("/api/bauteile", json={"name": "x", "typ_id": _typ_id(client), "geschoss_id": g["id"],
                                           "x": 0, "y": 0, "zugang": ""})
    assert r.status_code == 422


def test_aenderung_mit_veralteter_version_gibt_409(client):
    g = _geschoss(client)
    a = _bauteil(client, g["id"])
    r1 = client.patch(f"/api/bauteile/{a['id']}", json={"version": 1, "x": 5.0})
    assert r1.status_code == 200 and r1.json()["version"] == 2
    assert r1.json()["historie"][0]["aktion"] == "verschoben"
    r2 = client.patch(f"/api/bauteile/{a['id']}", json={"version": 1, "name": "alt"})
    assert r2.status_code == 409
    assert r2.json()["aktuell"]["x"] == 5.0


def test_entfernen_ist_weich_und_kennung_bleibt_belegt(client):
    g = _geschoss(client)
    a = _bauteil(client, g["id"])
    assert client.delete(f"/api/bauteile/{a['id']}").status_code == 200
    assert client.get("/api/szene").json()["bauteile"] == []
    assert client.get(f"/api/bauteile/{a['id']}").json()["status"] == "entfernt"
    assert _bauteil(client, g["id"])["kennung"] == "LH-0002"


def test_eigene_kennung_und_dublette(client):
    g = _geschoss(client)
    a = _bauteil(client, g["id"], kennung="sch-tw-12")
    assert a["kennung"] == "SCH-TW-12"
    r = client.post("/api/bauteile", json={"kennung": "SCH-TW-12", "name": "x", "typ_id": _typ_id(client),
                                           "geschoss_id": g["id"], "x": 0, "y": 0, "zugang": "z"})
    assert r.status_code == 409
    assert client.get("/api/bauteile/kennung/sch-tw-12").json()["id"] == a["id"]


def test_kette_auf_und_ab_mit_zyklus(client):
    g = _geschoss(client)
    hv = _bauteil(client, g["id"], name="HV")
    schieber = _bauteil(client, g["id"], name="Schieber")
    wc = _bauteil(client, g["id"], name="WC")
    for von, zu in ((hv, schieber), (schieber, wc), (wc, hv)):   # Zyklus!
        assert client.post("/api/verknuepfungen", json={"von_id": von["id"], "zu_id": zu["id"]}).status_code == 201
    auf = client.get(f"/api/bauteile/{wc['id']}/kette?richtung=auf").json()
    tiefe = {k["name"]: k["tiefe"] for k in auf["knoten"]}
    assert tiefe == {"WC": 0, "Schieber": 1, "HV": 2}
    assert len(auf["kanten"]) == 3
    ab = client.get(f"/api/bauteile/{hv['id']}/kette?richtung=ab").json()
    assert [k["name"] for k in ab["knoten"]] == ["HV", "Schieber", "WC"]
    # doppelte Verknüpfung, Selbstverknüpfung
    assert client.post("/api/verknuepfungen", json={"von_id": hv["id"], "zu_id": schieber["id"]}).status_code == 409
    assert client.post("/api/verknuepfungen", json={"von_id": hv["id"], "zu_id": hv["id"]}).status_code == 422
    detail = client.get(f"/api/bauteile/{schieber['id']}").json()
    assert {(v["richtung"], v["name"]) for v in detail["verknuepfungen"]} == {("ein", "HV"), ("aus", "WC")}
    # Gesamtliste fürs Schema (auch in der Szene); entfernte Bauteile fallen heraus
    gid = g["gebaeude_id"]
    liste = client.get(f"/api/verknuepfungen?gebaeude_id={gid}").json()
    assert {(v["von_id"], v["zu_id"], v["art"]) for v in liste} == {
        (hv["id"], schieber["id"], "versorgt"), (schieber["id"], wc["id"], "versorgt"), (wc["id"], hv["id"], "versorgt")}
    assert len(client.get("/api/szene").json()["verknuepfungen"]) == 3
    assert client.delete(f"/api/bauteile/{wc['id']}", params={"version": wc["version"]}).status_code == 200
    assert len(client.get(f"/api/verknuepfungen?gebaeude_id={gid}").json()) == 1


def test_suche_kennung_zuerst_und_umlaute(client):
    g = _geschoss(client)
    _bauteil(client, g["id"], name="Absperrung Küche", raum="EG-313")
    _bauteil(client, g["id"], name="Strang LH-0001 Nachbar")
    r = client.get("/api/suche", params={"q": "lh-0001"}).json()
    assert r["bauteile"][0]["kennung"] == "LH-0001"
    assert client.get("/api/suche", params={"q": "kuche"}).json()["bauteile"][0]["name"] == "Absperrung Küche"


# --- Anhänge ----------------------------------------------------------------

def test_anhang_nur_bilder_und_pdf(client):
    g = _geschoss(client)
    a = _bauteil(client, g["id"])
    ok = client.post(f"/api/bauteile/{a['id']}/anhaenge", files={"datei": ("f.jpg", JPEG, "image/jpeg")},
                     data={"titel": "Foto"})
    assert ok.status_code == 201
    datei = client.get(f"/api/anhaenge/{ok.json()['id']}/datei")
    assert datei.status_code == 200 and datei.headers["content-type"] == "image/jpeg"
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    r = client.post(f"/api/bauteile/{a['id']}/anhaenge", files={"datei": ("x.jpg", svg, "image/jpeg")})
    assert r.status_code == 415


# --- Pläne ------------------------------------------------------------------

def test_plan_upload_dxf_bis_ansicht(client, test_dxf):
    g = _geschoss(client)
    with test_dxf.open("rb") as fh:
        r = client.post("/api/plaene", data={"geschoss_id": str(g["id"])}, files={"datei": ("EG.dxf", fh)})
    assert r.status_code == 202, r.text
    plan = warte_auf_plan(client, r.json()["id"])
    assert plan["status"] == "fertig", plan.get("fehlertext")
    assert plan["aktiv"] == 1
    rollen = {l["name"]: l["rolle"] for l in plan["meta"]["layer"]}
    assert rollen["A_Wände_Schraffur"] == "wand"
    assert any("Vorababgabe" in w for w in plan["meta"]["warnungen"])

    szene = client.get("/api/szene").json()
    assert szene["gebaeude"]["origin_x"] is not None
    eg = szene["geschosse"][0]
    assert eg["plan"]["ansicht_hash"] == plan["ansicht_hash"]
    assert szene["raeume"][0]["nummer"] == "EG-101"
    raum = next(r for r in szene["raeume"] if r["nummer"] == "EG-102")
    assert (raum["name"], raum["flaeche"]) == ("Technik Lüftung", 12.5)
    assert [t["nummer"] for t in szene["tueren"]] == ["T-EG-102.1"]
    # Türen/Räume relativ zum Gebäude-Ursprung wie die Geometrie
    tuer = szene["tueren"][0]
    assert abs(tuer["x"]) < 100 and abs(tuer["y"]) < 100
    assert plan["meta"]["tueren"] == 1

    # Suche findet die Tür über Nummer und Teilnummer
    assert client.get("/api/suche", params={"q": "t-eg-102.1"}).json()["tueren"][0]["nummer"] == "T-EG-102.1"
    assert client.get("/api/suche", params={"q": "102.1"}).json()["tueren"]
    # Tür als Bauteil übernehmen: Kennung = Türnummer, Typ „Tür“ aus Migration 2
    tuer_typ = next(t for t in szene["typen"] if t["schluessel"] == "tuer")
    b = client.post("/api/bauteile", json={"kennung": "T-EG-102.1", "name": "Tür T-EG-102.1", "typ_id": tuer_typ["id"],
                                           "geschoss_id": eg["id"], "x": tuer["x"], "y": tuer["y"], "zugang": "Flur"})
    assert b.status_code == 201, b.text
    assert b.json()["kennung"] == "T-EG-102.1"

    roh = client.get(f"/api/plaene/{plan['id']}/ansicht/{plan['ansicht_hash']}").content
    header, seg, tri = lese_ansicht(gzip.decompress(roh))
    assert len(tri) > 0

    # Layer umstellen -> neue Ansicht, neuer Hash
    r = client.patch(f"/api/plaene/{plan['id']}", json={"layer_config": {"A_Wände_Schraffur": "aus"}})
    assert r.status_code == 200
    assert r.json()["ansicht_hash"] != plan["ansicht_hash"]
    assert client.get(f"/api/plaene/{plan['id']}/ansicht/{plan['ansicht_hash']}").status_code == 404


def test_plan_upload_falsches_format_und_dwg_ohne_konverter(client):
    g = _geschoss(client)
    r = client.post("/api/plaene", data={"geschoss_id": str(g["id"])}, files={"datei": ("x.dwg", b"kein dwg")})
    assert r.status_code == 415
    r = client.post("/api/plaene", data={"geschoss_id": str(g["id"])}, files={"datei": ("x.dwg", b"AC1027" + b"\0" * 50)})
    plan = warte_auf_plan(client, r.json()["id"])
    assert plan["status"] == "fehler"
    assert "DXF" in plan["fehlertext"]


def test_haengender_job_wird_beim_start_zurueckgesetzt(daten):
    from app import db, jobs
    from app.main import app

    with TestClient(app) as c:
        pass
    with db.verbindung() as conn:
        geb = conn.execute("SELECT id FROM gebaeude").fetchone()["id"]
        gid = conn.execute("INSERT INTO geschosse (gebaeude_id, name, kurz) VALUES (?, 'EG', 'EG')", (geb,)).lastrowid
        conn.execute("INSERT INTO plaene (geschoss_id, dateiname, sha256, status, hochgeladen_am) "
                     "VALUES (?, 'x.dwg', '0', 'laeuft', 'jetzt')", (gid,))
    with TestClient(app, headers={"X-Remote-User-Id": "u"}) as c:
        plan = c.get("/api/plaene").json()[0]
    assert plan["status"] == "fehler" and "Neustart" in plan["fehlertext"]


# --- Etiketten --------------------------------------------------------------

def test_vorrat_und_etiketten(client):
    g = _geschoss(client)
    gid = g["gebaeude_id"]
    vorrat = client.post("/api/vorrat", json={"gebaeude_id": gid, "anzahl": 3}).json()["kennungen"]
    assert vorrat == ["LH-0001", "LH-0002", "LH-0003"]
    r = client.get("/api/bauteile/kennung/LH-0002")
    assert r.status_code == 404 and r.json()["vorrat"] is True
    a = _bauteil(client, g["id"])
    assert a["kennung"] == "LH-0004"              # Vorrat wird übersprungen
    b = _bauteil(client, g["id"], kennung="LH-0002")   # Etikett vor Ort zugeordnet
    assert b["kennung"] == "LH-0002"
    assert client.get("/api/vorrat", params={"gebaeude_id": gid}).json() == ["LH-0001", "LH-0003"]

    basis = "https://homeassistant.elphi.musik/abc_gebaeudenavigator"
    seite = client.get("/api/etiketten", params={"kennungen": "LH-0002,LH-0003", "groesse_cm": 4, "basis": basis})
    assert seite.status_code == 200
    assert seite.text.count("<svg") == 2
    assert "Schieber TW" in seite.text and "Etikett-Vorrat" in seite.text
    # Anlage für zwei Geräte: „+“ steht im Link kodiert (sonst läse der Browser ein Leerzeichen)
    _bauteil(client, g["id"], kennung="RLT8+9ZUA001VEN001")
    assert client.get("/api/bauteile/kennung/RLT8+9ZUA001VEN001").status_code == 200
    assert client.get("/api/etiketten", params={"kennungen": "RLT8+9ZUA001VEN001", "basis": basis}).status_code == 200
    from app.routers.etiketten import qr_ziel
    assert qr_ziel(basis, "RLT8+9ZUA001VEN001").endswith("?b=RLT8%2B9ZUA001VEN001")
    info = client.get("/api/etiketten/info", params={"basis": basis}).json()
    assert [g["cm"] for g in info["groessen"]] == [2, 3, 4, 5, 6]
    assert client.get("/api/etiketten", params={"kennungen": "LH-0002", "basis": "javascript:alert(1)"}).status_code == 400


# --- Migration -----------------------------------------------------------------

def test_migration_v1_auf_aktuell_mit_sicherung(daten):
    import sqlite3

    from app import db
    from app.config import get_settings

    s = get_settings()
    s.daten_ordner.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(s.db_pfad)
    conn.executescript("BEGIN;\n" + db.migrationen()[0] + "\nPRAGMA user_version = 1;\nCOMMIT;")
    conn.execute("INSERT INTO geschosse (gebaeude_id, name, kurz) VALUES (1, 'EG', 'EG')")
    conn.execute("INSERT INTO raeume (geschoss_id, nummer, name, x, y) VALUES (1, 'EG-1', 'Alt', 0, 0)")
    conn.executemany("INSERT INTO anlagen (gebaeude_id, name, gewerk) VALUES (1, ?, ?)",
                     [("Trinkwasser", "HLS"), ("Heizung", "Heizung"), ("Lüftung", "irgendwas")])
    conn.commit()
    conn.close()

    assert db.init_db() == len(db.migrationen()) == 12
    with db.verbindung() as c:
        # v3: Anlagen behalten ihre alphabetische Reihenfolge, alle auf oberster Ebene
        assert [tuple(r) for r in c.execute("SELECT name, eltern_id FROM anlagen ORDER BY sortierung")] == [
            ("Heizung", None), ("Lüftung", None), ("Trinkwasser", None)]
        assert c.execute("SELECT nummer, flaeche FROM raeume").fetchone()[:] == ("EG-1", None)
        assert c.execute("SELECT COUNT(*) FROM tueren").fetchone()[0] == 0
        assert c.execute("SELECT name FROM bauteiltypen WHERE schluessel='tuer'").fetchone()[0] == "Tür"
        # v4: EM-Zähler am Zähler, Druckminderer, AKS-Spalten
        assert json.loads(c.execute("SELECT felder FROM bauteiltypen WHERE schluessel='zaehler'").fetchone()[0]) == [
            "Medium", "Zählernummer", "EM-Zähler"]
        assert c.execute("SELECT symbol FROM bauteiltypen WHERE schluessel='druckminderer'").fetchone()[0] == "DM"
        assert c.execute("SELECT COUNT(*) FROM anlagen WHERE aks IS NULL").fetchone()[0] == 3
        # v5: Herkunft automatischer Verknüpfungen + Ausnahmen
        assert "quelle" in [r[1] for r in c.execute("PRAGMA table_info(verknuepfungen)")]
        assert c.execute("SELECT COUNT(*) FROM verknuepfung_ausnahmen").fetchone()[0] == 0
        # v6: Gewerke als Schlüssel (alte Freitexte umgeschrieben, Unbekanntes leer), Bauteil-Spalten
        typen = dict(c.execute("SELECT schluessel, gewerk FROM bauteiltypen").fetchall())
        assert (typen["schieber"], typen["uv"], typen["zaehler"], typen["bsk"], typen["tuer"], typen["sonstiges"]) == (
            "san", "elt", "msr", "rlt", "bau", "")
        assert dict(c.execute("SELECT name, gewerk FROM anlagen").fetchall()) == {
            "Trinkwasser": "san", "Heizung": "hzg", "Lüftung": ""}
        spalten = [r[1] for r in c.execute("PRAGMA table_info(bauteile)")]
        assert "gewerk" in spalten and "gewerk_netz" in spalten
    assert list(s.backup_ordner.glob("vor-migration-v1-*.db"))


# --- Anlagenstruktur ----------------------------------------------------------

def _anlage(client, name, eltern_id=None, **extra) -> dict:
    gid = client.get("/api/gebaeude").json()[0]["id"]
    r = client.post("/api/anlagen", json={"gebaeude_id": gid, "name": name, "eltern_id": eltern_id, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _anlagen(client) -> list[dict]:
    gid = client.get("/api/gebaeude").json()[0]["id"]
    return client.get(f"/api/anlagen?gebaeude_id={gid}").json()


def test_anlagen_baum_reihenfolge_und_zyklen(client):
    heizung = _anlage(client, "Heizungsanlage", gewerk="HLS")
    s1 = _anlage(client, "Heizungsstrang 1", heizung["id"])
    s2 = _anlage(client, "Heizungsstrang 2", heizung["id"])
    v1 = _anlage(client, "Verteiler Nord", s1["id"])
    assert (s1["eltern_id"], s1["sortierung"], s2["sortierung"], v1["eltern_id"]) == (heizung["id"], 0, 1, s1["id"])

    # Strang 2 nach oben -> Reihenfolge in der Ebene getauscht
    assert client.post(f"/api/anlagen/{s2['id']}/verschieben", json={"richtung": -1}).status_code == 200
    ebene = [a["name"] for a in _anlagen(client) if a["eltern_id"] == heizung["id"]]
    assert ebene == ["Heizungsstrang 2", "Heizungsstrang 1"]
    # am Rand passiert nichts
    assert client.post(f"/api/anlagen/{s2['id']}/verschieben", json={"richtung": -1}).status_code == 200

    # Zyklen: unter sich selbst oder unter eine eigene Teilanlage -> 422
    assert client.patch(f"/api/anlagen/{heizung['id']}", json={"eltern_id": heizung["id"]}).status_code == 422
    assert client.patch(f"/api/anlagen/{heizung['id']}", json={"eltern_id": v1["id"]}).status_code == 422
    assert client.post("/api/anlagen", json={"gebaeude_id": heizung["gebaeude_id"], "name": "X", "eltern_id": 9999}).status_code == 422

    # umhängen: Verteiler direkt unter die Heizungsanlage (hinten angestellt), dann auf oberste Ebene
    r = client.patch(f"/api/anlagen/{v1['id']}", json={"eltern_id": heizung["id"]})
    assert r.status_code == 200 and r.json()["eltern_id"] == heizung["id"] and r.json()["sortierung"] == 2
    r = client.patch(f"/api/anlagen/{v1['id']}", json={"oberste_ebene": True, "name": "Verteiler"})
    assert r.json()["eltern_id"] is None and r.json()["name"] == "Verteiler"


def test_anlagen_hoechstens_acht_ebenen(client):
    eltern = None
    for i in range(8):
        eltern = _anlage(client, f"Ebene {i + 1}", eltern and eltern["id"])
    gid = eltern["gebaeude_id"]
    r = client.post("/api/anlagen", json={"gebaeude_id": gid, "name": "Ebene 9", "eltern_id": eltern["id"]})
    assert r.status_code == 422 and "8 Ebenen" in r.json()["detail"]
    # ein Zweig mit zwei Ebenen passt nicht unter Ebene 7
    a = _anlage(client, "Zweig")
    _anlage(client, "Zweig unten", a["id"])
    sieben = next(x for x in _anlagen(client) if x["name"] == "Ebene 7")
    assert client.patch(f"/api/anlagen/{a['id']}", json={"eltern_id": sieben["id"]}).status_code == 422


def test_anlagen_zaehlt_bauteile_in_einem_durchgang(client):
    from app import db
    from app.routers.stamm import _ANLAGEN_SQL
    g = _geschoss(client)
    a, leer = _anlage(client, "Heizungsanlage"), _anlage(client, "Ohne Bauteile")
    for name in ("Pumpe 1", "Pumpe 2", "Pumpe 3"):
        b = _bauteil(client, g["id"], name=name, anlage_id=a["id"])
    _bauteil(client, g["id"], name="Ohne Anlage")
    assert client.delete(f"/api/bauteile/{b['id']}").status_code == 200      # entfernte zählen nicht
    assert {x["id"]: x["bauteile"] for x in _anlagen(client)} == {a["id"]: 2, leer["id"]: 0}
    # je Anlage einzeln gezählt brauchte die Liste eines großen Hauses über 30 s
    with db.verbindung() as conn:
        plan = [r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + _ANLAGEN_SQL.format(bedingung="a.gebaeude_id=?"), (1,))]
    assert not any("CORRELATED" in z for z in plan), plan


def test_anlage_loeschen_rueckt_nach_oben_und_suche(client):
    g = _geschoss(client)
    heizung = _anlage(client, "Heizungsanlage")
    s1 = _anlage(client, "Heizungsstrang 1", heizung["id"])
    v = _anlage(client, "Verteiler Nord", s1["id"])
    b = _bauteil(client, g["id"], name="Schieber Vorlauf", anlage_id=s1["id"])
    lose = _bauteil(client, g["id"], name="Pumpe", anlage_id=heizung["id"])

    # Suche über den Anlagenpfad: „Heizungsanlage“ findet auch Bauteile der Teilanlagen
    erg = client.get("/api/suche", params={"q": "Heizungsanlage"}).json()
    assert {x["kennung"] for x in erg["bauteile"]} == {b["kennung"], lose["kennung"]}
    assert erg["anlagen"][0]["name"] == "Heizungsanlage"
    erg = client.get("/api/suche", params={"q": "heizung strang"}).json()
    assert [a["name"] for a in erg["anlagen"]][:1] == ["Heizungsstrang 1"]
    zahl = {a["name"]: a["bauteile"] for a in _anlagen(client)}
    assert zahl == {"Heizungsanlage": 1, "Heizungsstrang 1": 1, "Verteiler Nord": 0}

    # Strang löschen: Verteiler und Bauteil rücken zur Heizungsanlage
    assert client.delete(f"/api/anlagen/{s1['id']}").status_code == 200
    rest = {a["name"]: a for a in _anlagen(client)}
    assert rest["Verteiler Nord"]["eltern_id"] == heizung["id"]
    assert client.get(f"/api/bauteile/{b['id']}").json()["anlage_id"] == heizung["id"]
    # oberste Ebene löschen: Bauteile ohne Anlage
    assert client.delete(f"/api/anlagen/{heizung['id']}").status_code == 200
    assert client.get(f"/api/bauteile/{lose['id']}").json()["anlage_id"] is None
    assert _anlagen(client)[0]["eltern_id"] is None


# --- Mehrere Gebäude -------------------------------------------------------------

def test_mehrere_gebaeude_getrennt(client):
    lh = _lh(client)
    assert client.post("/api/gebaeude", json={"name": "Doppelt", "kurz": "lh"}).status_code == 409
    ep = client.post("/api/gebaeude", json={"name": "Elbphilharmonie", "kurz": "ep"}).json()
    assert ep["kurz"] == "EP" and ep["anzahl_bauteile"] == 0 and ep["kurz_fest"] is False
    assert [g["name"] for g in client.get("/api/gebaeude").json()] == ["Elbphilharmonie", "Laeiszhalle"]

    g_lh, g_ep = _geschoss(client), _geschoss(client, gebaeude_id=ep["id"])
    a = _bauteil(client, g_lh["id"], name="Schieber Kälte")
    b = _bauteil(client, g_ep["id"], name="Schieber Kälte Nord")
    assert (a["kennung"], b["kennung"]) == ("LH-0001", "EP-0001")   # Zähler je Gebäude

    s_lh = client.get("/api/szene", params={"gebaeude_id": lh}).json()
    s_ep = client.get("/api/szene", params={"gebaeude_id": ep["id"]}).json()
    assert [x["kennung"] for x in s_lh["bauteile"]] == ["LH-0001"]
    assert [x["kennung"] for x in s_ep["bauteile"]] == ["EP-0001"]
    assert [g["kurz"] for g in s_ep["alle_gebaeude"]] == ["EP", "LH"]
    assert client.get("/api/szene").json()["gebaeude"]["id"] == lh          # ohne Angabe: das erste

    # QR/Deep-Link: Kennung ist eindeutig, die Antwort sagt, in welchem Gebäude sie liegt
    assert client.get("/api/bauteile/kennung/ep-0001").json()["gebaeude_id"] == ep["id"]

    # Suche: Treffer im eigenen Gebäude, aus den anderen nur die Anzahl
    erg = client.get("/api/suche", params={"q": "kälte", "gebaeude_id": lh}).json()
    assert [x["kennung"] for x in erg["bauteile"]] == ["LH-0001"]
    assert erg["andere_gebaeude"] == [{"id": ep["id"], "name": "Elbphilharmonie", "kurz": "EP", "anzahl": 1}]
    assert client.get("/api/suche", params={"q": "nord", "gebaeude_id": lh}).json()["bauteile"] == []

    # keine Bezüge quer über Gebäude
    r = client.post("/api/verknuepfungen", json={"von_id": a["id"], "zu_id": b["id"]})
    assert r.status_code == 422
    anlage_ep = client.post("/api/anlagen", json={"gebaeude_id": ep["id"], "name": "Kälte EP"}).json()
    r = client.patch(f"/api/bauteile/{a['id']}", json={"version": a["version"], "anlage_id": anlage_ep["id"]})
    assert r.status_code == 422
    r = client.patch(f"/api/bauteile/{a['id']}", json={"version": a["version"], "geschoss_id": g_ep["id"]})
    assert r.status_code == 422


def test_gebaeude_kuerzel_und_loeschen(client):
    lh = _lh(client)
    neu = client.post("/api/gebaeude", json={"name": "Probe", "kurz": "PR"}).json()
    # Kürzel änderbar, solange keine Kennung vergeben ist
    r = client.patch(f"/api/gebaeude/{neu['id']}", json={"name": "Probebühne", "kurz": "pb"})
    assert r.status_code == 200 and r.json()["kurz"] == "PB" and r.json()["name"] == "Probebühne"
    assert client.patch(f"/api/gebaeude/{neu['id']}", json={"kurz": "LH"}).status_code == 409
    g = _geschoss(client, gebaeude_id=neu["id"])
    bt = _bauteil(client, g["id"])
    assert bt["kennung"] == "PB-0001"
    r = client.patch(f"/api/gebaeude/{neu['id']}", json={"kurz": "XY"})
    assert r.status_code == 409 and "bleibt fest" in r.json()["detail"]
    assert client.patch(f"/api/gebaeude/{neu['id']}", json={"name": "Probenzentrum"}).status_code == 200

    # Löschen nur leer – auch ein entferntes Bauteil hält die Kennung
    r = client.delete(f"/api/gebaeude/{neu['id']}")
    assert r.status_code == 409 and "Geschoss" in r.json()["detail"]
    client.delete(f"/api/bauteile/{bt['id']}")
    leer = client.post("/api/gebaeude", json={"name": "Leer", "kurz": "LE"}).json()
    assert client.delete(f"/api/gebaeude/{leer['id']}").status_code == 200
    assert client.delete(f"/api/gebaeude/{neu['id']}").status_code == 409
    ids = [x["id"] for x in client.get("/api/gebaeude").json()]
    assert lh in ids and leer["id"] not in ids


def test_letztes_gebaeude_bleibt(client):
    r = client.delete(f"/api/gebaeude/{_lh(client)}")
    assert r.status_code == 409 and "letzte" in r.json()["detail"]
