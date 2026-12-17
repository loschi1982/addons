"""Klartextnamen für Anlagen aus Plantexten und EM-Standorten (nur erfundene Anlagen und Räume)."""

from __future__ import annotations

import json

import pytest

from app import anlagennamen as an
from app import db, jobs


def _n(text):
    return [(x.schluessel, x.name, x.ort) for x in an.nennungen(text)]


@pytest.mark.parametrize("text, erwartet", [
    # hinter der Nummer, mit Luftweg-Kürzeln, Werten und Umbrüchen dazwischen
    ("Anl. 95 - Archiv\nZU=4.000 m³/h", [("095", "Archiv", "dahinter")]),
    ("Anl.95-ZU/AB: Archiv 2. OG", [("095", "Archiv 2.OG", "dahinter")]),
    ("Anlage 95 - Archiv- \nund Lagerräume", [("095", "Archiv- und Lagerräume", "dahinter")]),
    ("Anlage 95 - Archiv- \nBereich", [("095", "Archiv-Bereich", "dahinter")]),
    ("Anlage 95: Archiv neben Werkstatt\n1.UG + EG\n400 m³/h", [("095", "Archiv neben Werkstatt 1.UG + EG", "dahinter")]),
    ("KVS DN 80 Anlage 95 Archiv", [("095", "Archiv", "dahinter")]),
    # Zeile darunter
    ("Lüftungsgerät Anl. 95\nArchiv 2. OG", [("095", "Archiv 2.OG", "darunter")]),
    ("ABLUFT -ANLAGE 95\nKANTINE - LAGER - WC\nV = 4.100 m³/h", [("095", "Kantine - Lager - WC", "darunter")]),
    # davor bzw. Zeile darüber
    ("Zuluft Archiv 2. + 3. OG\nAnlage 95 ZU - 900 m³/h\nRaum Nr. X-02-11", [("095", "Archiv 2. + 3.OG", "davor")]),
    ("Werkstatt   (Anl. 95)    VFO= 760m³/h", [("095", "Werkstatt", "davor")]),
    # mehrere Nummern, mehrere Anlagen in einem Text
    ("Anlage 95/96 - Archiv", [("095", "Archiv", "dahinter"), ("096", "Archiv", "dahinter")]),
    ("Anlage 95 - Archiv\nAnlage 96 - Werkstatt EG\nV= 40 m³/h",
     [("095", "Archiv", "dahinter"), ("096", "Werkstatt EG", "dahinter")]),
    # Funktion statt Ort bleibt, wenn sie mehr sagt als der Luftweg
    ("Anlage 95.1\nEntrauchung - Archiv\nAxialventilator", [("951", "Entrauchung - Archiv", "darunter")]),
])
def test_name_gefunden(text, erwartet):
    assert _n(text) == erwartet


@pytest.mark.parametrize("text", [
    "Anlage 95\nRohrventilator\nFabr.: Muster", "Anl. 95 - AB", "Anl.95 ZU (4.)", "Anlage 95: 35.547 m³/h\nLA: 50 dB(A)",
    "Regelgruppe\nErhitzer Anl. 95", "Anschluss an\nAnlage 95", "Anl.95-ZU\nins 3.OG", "Außenluft 1.500 m³/h\nfür Anlage 95",
    "Rest über RLT-Anl. 3.210 W", "Rest über RLT-Anl. 95 W", "Anl.95 Entrauchung\naus 4.OG", "KVS-System DN80-Anlage 95",
    "Anlage 95\nBrandschutzklappe\nArchiv", "VAnl.95 = 100 m³/h", "Nebenanlage 95 Archiv", "Kabelkanal Archiv", "",
])
def test_kein_name(text):
    assert _n(text) == []


def test_kurznummern():
    def s(t):
        return an.schluessel(an._NR.match(t))
    assert [s(x) for x in ("5", "95", "103", "9.5", "9.50", "95.1", "95(1)", "95a", "95 a", "95.a", "95z", "WC05", "WC 5")] \
        == ["005", "095", "103", "950", "950", "951", "951", "95A", "95A", "95A", "095", "WC5", "WC5"]
    assert s("95.12") is None and s("WC 12") is None and s("103a") is None      # passt in kein AKS-Schema
    assert an._NR.match("3.210 W") is None and an._NR.match("95 W") is None


def _haus(client):
    """Gebäude mit Katalog, fünf Lüftungsanlagen, einer Sanitäranlage und je einem Lüftungs-/Sanitärplan."""
    gid = client.get("/api/gebaeude").json()[0]["id"]
    with db.verbindung() as c:
        c.execute("DELETE FROM aks_katalog")
        c.executemany("INSERT INTO aks_katalog (art, anlage, kuerzel, name, kg, fm) VALUES ('anlage', '', ?, ?, ?, 0)",
                      [("RLT", "Lufttechnische Anlagen", "430"), ("WSA", "Wasseranlage", "410")])
        ids = {}
        for aks, name, gewerk in (("RLT095", "RLT095 Lufttechnische Anlagen", "rlt"), ("RLT905", "RLT905 Lufttechnische Anlagen", "rlt"),
                                  ("RLT950", "RLT950 Lufttechnische Anlagen", "rlt"), ("RLT95A", "RLT95A Lufttechnische Anlagen", "rlt"),
                                  ("RLT097", "RLT097 Schon benannt", "rlt"), ("WSA095", "WSA095 Wasseranlage", "san")):
            ids[aks] = c.execute("INSERT INTO anlagen (gebaeude_id, name, gewerk, aks) VALUES (?,?,?,?)",
                                 (gid, name, gewerk, aks)).lastrowid
        teil = c.execute("INSERT INTO anlagen (gebaeude_id, name, gewerk, aks, eltern_id) VALUES (?,?,?,?,?)",
                         (gid, "ZUA001 Zuluftanlage", "rlt", "RLT905ZUA001", ids["RLT905"])).lastrowid
        g = c.execute("INSERT INTO geschosse (gebaeude_id, name, kurz, sortierung, hoehe_m, geschosshoehe_m) "
                      "VALUES (?, 'Erdgeschoss', 'E0', 0, 0, 4)", (gid,)).lastrowid
        c.execute("INSERT INTO raeume (geschoss_id, nummer, name, x, y) VALUES (?, 'X-00-01', 'Werkstatt', 0, 0)", (g,))
        typ = c.execute("SELECT id FROM bauteiltypen LIMIT 1").fetchone()[0]
        for i in range(2):
            c.execute("INSERT INTO bauteile (gebaeude_id, kennung, name, typ_id, anlage_id, geschoss_id, x, y, z, raum, zugang, "
                      "erstellt_am, geaendert_am) VALUES (?,?,?,?,?,?,0,0,1,'X-00-001','frei','x','x')",
                      (gid, f"RLT905ZUA001VEN00{i + 1}", "Ventilator", typ, teil, g))
        plaene = {}
        for art, texte in (("tga-rlt", ["Anl. 95 - Archiv", "Lueftungsgeraet Anlage 95\nArchiv", "Anl.9.5-Kueche EG\nZU=1.000 m³/h",
                                        "Anschluss Anlage 9.5\nKüche EG", "Anl. 95a - Labor", "Anl. 95a - Büro", "Anl. 97 - Lager",
                                        "Anl. 99 - Unbekannt"]),
                           ("tga-san", ["Anlage 95 - Hebewerk"])):
            pid = c.execute("INSERT INTO plaene (geschoss_id, art, dateiname, sha256, status, aktiv, hochgeladen_am) "
                            "VALUES (?, ?, 'p.dxf', '', 'fertig', 1, 'x')", (g, art)).lastrowid
            plaene[pid] = [{"layer": "T", "x": 0, "y": 0, "h": 1, "text": t} for t in texte]
    for pid, texte in plaene.items():
        ordner = jobs.plan_ordner(pid)
        ordner.mkdir(parents=True, exist_ok=True)
        (ordner / "texte.json").write_text(json.dumps(texte, ensure_ascii=False), encoding="utf-8")
    return gid, ids


def test_vorschlagen_und_uebernehmen(client):
    gid, ids = _haus(client)
    d = client.get("/api/anlagennamen", params={"gebaeude_id": gid}).json()
    assert d["art"] == "RLT" and d["plaene"] == 1 and d["benannt"] == 1 and d["em_fehler"] is None
    a = {x["aks"]: x for x in d["anlagen"]}
    assert set(a) == {"RLT095", "RLT905", "RLT950", "RLT95A"}                 # Sanitäranlage und Benannte nicht
    assert [(n["name"], n["anzahl"]) for n in a["RLT095"]["namen"]] == [("Archiv", 2)] and a["RLT095"]["deutlich"]
    assert a["RLT095"]["namen"][0]["fundstellen"][0] == {"quelle": "E0", "text": "Anl. 95 - Archiv"}
    assert [n["name"] for n in a["RLT950"]["namen"]] == ["Küche EG"]          # „Kueche“ = „Küche“
    assert [n["name"] for n in a["RLT95A"]["namen"]] == ["Büro", "Labor"] and not a["RLT95A"]["deutlich"]
    # ohne Fund: kein Vorschlag, nur die Räume der Bauteile als Hinweis
    assert a["RLT905"]["namen"] == [] and a["RLT905"]["bauteile"] == 2 and not a["RLT905"]["deutlich"]
    assert a["RLT905"]["raeume"] == [{"name": "Werkstatt", "anzahl": 2}]

    r = client.post("/api/anlagennamen", json={"gebaeude_id": gid, "namen": [
        {"anlage_id": ids["RLT095"], "name": "  Archiv  Nord ", "alt": a["RLT095"]["alt"]},
        {"anlage_id": ids["RLT950"], "name": "RLT950 Küche EG", "alt": a["RLT950"]["alt"]},      # Kennzeichnung nicht doppelt
        {"anlage_id": ids["RLT905"], "name": "Werkstatt", "alt": "inzwischen anders"}]}).json()
    assert r == {"uebernommen": 2, "uebersprungen": ["RLT905 Lufttechnische Anlagen"]}
    namen = {x["aks"]: x["name"] for x in client.get("/api/anlagen", params={"gebaeude_id": gid}).json()}
    assert namen["RLT095"] == "RLT095 Archiv Nord" and namen["RLT950"] == "RLT950 Küche EG"
    d = client.get("/api/anlagennamen", params={"gebaeude_id": gid}).json()
    assert d["benannt"] == 3 and {x["aks"] for x in d["anlagen"]} == {"RLT905", "RLT95A"}


def test_em_standort_als_quelle(client, monkeypatch):
    gid, _ = _haus(client)
    from app import em
    liste = [{"ort": o} for o in ("RLT905 Erhitzer Werkstatt 1. OG", "RLT905 Zul./Abl. Werkstatt 1.OG, VE KVS", "RLT95 Lager",
                                  "RLT904/905 Technik", "Kühler RLT905 Flur", "NULL", "", None)]
    monkeypatch.setattr(em, "konfiguriert", lambda: True)
    monkeypatch.setattr(em, "zaehler_liste", lambda: liste)
    a = {x["aks"]: x for x in client.get("/api/anlagennamen", params={"gebaeude_id": gid}).json()["anlagen"]}
    n = a["RLT905"]["namen"]
    assert [(x["name"], x["anzahl"]) for x in n] == [("Werkstatt 1.OG", 2)] and n[0]["fundstellen"][0]["quelle"] == "EM"
    assert [x["name"] for x in a["RLT095"]["namen"]] == ["Archiv"]            # „RLT95“ ist mehrdeutig → zählt nicht

    liste[:] = [{"ort": "RLT905 Archiv"}]                                    # gleicher Name wie RLT095 → beide nicht angehakt
    a = {x["aks"]: x for x in client.get("/api/anlagennamen", params={"gebaeude_id": gid}).json()["anlagen"]}
    assert [(a[k]["gleich"], a[k]["deutlich"]) for k in ("RLT095", "RLT905", "RLT950")] \
        == [(["RLT905"], False), (["RLT095"], False), ([], True)]

    def kaputt():
        raise em.EmFehler("EM antwortet nicht")
    monkeypatch.setattr(em, "zaehler_liste", kaputt)
    d = client.get("/api/anlagennamen", params={"gebaeude_id": gid}).json()
    assert d["em_fehler"] == "EM antwortet nicht" and any(x["namen"] for x in d["anlagen"])


def test_nur_fuer_bearbeiter_und_unbekanntes_gebaeude(client, monkeypatch):
    assert client.get("/api/anlagennamen", params={"gebaeude_id": 999}).status_code == 404
    assert client.post("/api/anlagennamen", json={"gebaeude_id": 999, "namen": []}).status_code == 422
    monkeypatch.setenv("GN_BEARBEITER", "jemand-anders")
    r = client.post("/api/anlagennamen", json={"gebaeude_id": 1, "namen": [{"anlage_id": 1, "name": "x", "alt": "y"}]})
    assert r.status_code == 403
