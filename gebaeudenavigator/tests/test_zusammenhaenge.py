"""Zusammenhänge aus der Kennzeichnung: Etiketten-Stapel, gleiche Nummer, Zone, Register, Abgleich.

Nur erfundene Nummern (9xx) – echte Kennzeichnungen gehören nicht ins Repository.
"""

from __future__ import annotations

import json

import pytest

from app import zusammenhaenge as zh


def _teile(*eintraege) -> tuple[list[zh.Teil], dict[str, int]]:
    """(Kennung, Raum) … → Teile mit ids ab 1 und Kennung → id."""
    teile = [zh.teil(i, k, r) for i, (k, r) in enumerate(eintraege, 1)]
    assert all(teile)
    return teile, {t.kennung: t.id for t in teile}


def _finde(eintraege, stapel=()) -> dict[tuple[str, str], tuple[str, str]]:
    """{(Kennung von, Kennung zu): (Art, Grund)}"""
    teile, _ = _teile(*eintraege)
    k = {t.id: t.kennung for t in teile}
    return {(k[v], k[z]): (art, g) for (v, z, art), g in zh.finde(teile, list(stapel)).items()}


def test_komponenten_nummer_und_teil():
    assert [zh.komponenten_nr(x) for x in ("007", "707", "34K", "700", "812", "XY9", "")] == [7, 7, 34, 700, 812, None, None]
    t = zh.teil(1, "WVA901HZF002RGV007", "X-01-114a")
    assert (t.anlage, t.teilanlage, t.tei, t.kom, t.nr) == ("WVA901", "WVA901HZF002", "HZF002", "RGV", 7)
    assert (t.raum, t.raum_basis) == ("x01114a", "x01114")
    assert zh.teil(1, "WVA901HZF002", "") is None and zh.teil(1, "LH-0001", "") is None


def test_stapel():
    """Gleiche Flucht und Zeilenabstand; Doppelte fallen weg, Nachbarspalte und Lücke trennen."""
    l = [(0.0, 1.00, "A"), (0.01, 0.85, "B"), (0.0, 0.85, "B"), (0.0, 0.70, "C"),
         (0.5, 0.85, "D"),                       # Spalte daneben
         (0.0, 0.30, "E"), (0.0, 0.15, "F")]     # Lücke > 0,2 m
    assert sorted(zh.stapel(l)) == [["A", "B", "C"], ["E", "F"]]
    assert zh.stapel([(0, 0, "A"), (0, 0, "A")]) == []


def test_gleiche_nummer_nur_im_selben_raum():
    r = _finde([
        ("KAE901UKA001RGV004", "X-01-010"), ("KAE901UKA001UKG004", "X-01-010b"),    # gleicher Raum (Buchstabe egal)
        ("KAE901UKA001RGV005", "X-01-011"), ("KAE901UKA001UKG005", "X-02-011"),     # anderer Raum
        ("KAE901UKA001RGV006", ""), ("KAE901UKA001UKG006", ""),                     # Raum unbekannt
        ("RLT905ABA001VEN001", "X-03-001"), ("RLT905ABA001RPS701", "X-03-001"),     # GA zählt mit 7xx
        ("RLT905ABA001FQU701", "X-03-001"), ("RLT905ABA001PUM001", "X-03-001"),
    ])
    assert r[("KAE901UKA001RGV004", "KAE901UKA001UKG004")] == ("regelt", "gleiche Nummer 004 in KAE901UKA001")
    assert r[("RLT905ABA001RPS701", "RLT905ABA001VEN001")][0] == "schaltet_ab"
    assert r[("RLT905ABA001FQU701", "RLT905ABA001VEN001")][0] == "regelt"           # Ventilator vor Pumpe
    assert ("RLT905ABA001FQU701", "RLT905ABA001PUM001") not in r
    assert len(r) == 3


def test_druckwaechter_filter_oder_ventilator_bleibt_offen():
    r = _finde([("RLT905ABA001DWS001", "X-03-001"), ("RLT905ABA001FIL001", "X-03-001"), ("RLT905ABA001VEN001", "X-03-001"),
                ("RLT906ABA001DWS001", "X-03-001"), ("RLT906ABA001VEN001", "X-03-001")])
    beide = [g for (v, _), (a, g) in r.items() if v == "RLT905ABA001DWS001"]
    assert len(beide) == 2 and all(g.startswith(zh.VERMUTLICH) for g in beide)
    assert r[("RLT906ABA001DWS001", "RLT906ABA001VEN001")] == ("ueberwacht", "gleiche Nummer 001 in RLT906ABA001")


def test_register_im_zuluftgeraet():
    """Zuluft: Nummer = Register. Ventil 001 regelt nie den Kühler, auch wenn der Erhitzer fehlt."""
    raum = "X-07-001"
    r = _finde([(k, raum) for k in (
        "RLT905ZUA001ERH001", "RLT905ZUA001KUH001", "RLT905WRG001WMT001", "RLT905ZUA001RGV001", "RLT905ZUA001RGV002",
        "RLT905ZUA001WMZ001", "RLT905ZUA001KMZ002", "RLT905ZUA001WMZ003", "RLT905ZUA001PUM001",
        "RLT906ZUA001KUH001", "RLT906ZUA001RGV001")])
    assert r[("RLT905ZUA001RGV001", "RLT905ZUA001ERH001")] == ("regelt", "Register 001 in RLT905ZUA001")
    assert r[("RLT905ZUA001RGV002", "RLT905ZUA001KUH001")][0] == "regelt"
    assert r[("RLT905ZUA001WMZ001", "RLT905ZUA001ERH001")][0] == "misst"
    assert r[("RLT905ZUA001KMZ002", "RLT905ZUA001KUH001")][0] == "misst"
    assert r[("RLT905ZUA001WMZ003", "RLT905WRG001WMT001")][0] == "misst"            # Kreislaufverbund, eigene Teilanlage
    assert r[("RLT905ZUA001PUM001", "RLT905ZUA001ERH001")][0] == "gruppe"
    assert not any(v == "RLT906ZUA001RGV001" for v, _ in r)
    # … auch nicht über den Etiketten-Stapel
    s = _finde([("RLT907ZUA001ERH001", raum), ("RLT907ZUA001RGV002", raum)], [["RLT907ZUA001ERH001", "RLT907ZUA001RGV002"]])
    assert s == {("RLT907ZUA001RGV002", "RLT907ZUA001ERH001"): ("gruppe", "Etiketten im Plan beieinander")}


def test_etikettenstapel_ueber_anlagen():
    """Zimmer: Raumbediengerät, Fühler, Heiz- und Kühlventil, Kühldecke, Feuchtefühler in einem Stapel."""
    zimmer = ["AMS901EZR907RBG001", "AMS901EZR907TPF001", "WVA901RUL907RGV001", "KAE901KDA907KUD001",
              "KAE901RUL907RGV001", "KAE901RUL907RGV002", "KAE901VOL907FTF001"]
    r = _finde([(k, "X-14-003") for k in zimmer], [zimmer])
    rbg, tpf, heiz, kud, k1, k2, ftf = zimmer
    assert {z for (v, z), (a, _) in r.items() if v == rbg and a == "regelt"} == {heiz, k1, k2}
    assert r[(tpf, rbg)][0] == "gruppe" and r[(ftf, kud)][0] == "ueberwacht"
    assert r[(k1, kud)][0] == r[(k2, kud)][0] == "regelt"
    assert (heiz, kud) not in r                                # Heizventil und Kühldecke: andere Anlage
    assert all(g == "Etiketten im Plan beieinander" for _, g in r.values()) and len(r) == 7


def test_stapel_ohne_aussage_und_zaehler():
    # gleichartige Nachbarn sagen nichts; unbekannte Kennungen im Stapel stören nicht
    assert _finde([("RLT905ABK001BSK001", ""), ("RLT905ZUK001BSK001", "")],
                  [["RLT905ABK001BSK001", "RLT905ZUK001BSK001", "RLT999ZUK001BSK009"]]) == {}
    # ein Zähler der Zähleranlage im Stapel eines Umluftkühlers misst diesen
    r = _finde([("ZAE901LST002KMZ025", "X-06-001"), ("KAE901UKA001UKG004", "X-06-001"), ("KAE901UKA001VLB004", "X-06-001")],
               [["ZAE901LST002KMZ025", "KAE901UKA001UKG004", "KAE901UKA001VLB004"]])
    assert r == {("ZAE901LST002KMZ025", "KAE901UKA001UKG004"): ("misst", "Etiketten im Plan beieinander"),
                 ("KAE901UKA001VLB004", "KAE901UKA001UKG004"): ("begrenzt", "Etiketten im Plan beieinander")}


def test_zone_und_raum():
    r = _finde([
        ("AMS901EZR907RBG001", "X-14-003"), ("WVA901RUL907RGV001", "X-14-003a"),        # gleiche Zone, gleicher Raum
        ("AMS901EZR712RBG001", "X-14-004"), ("WVA901RUL712RGV001", "X-14-004"),         # 7xx ist hier keine GA-Zählung
        ("WVA901RUL907RGV009", "X-15-001"),                                             # Zone, aber anderer Raum
        ("AMS901EZR001RBG004", "X-02-001"), ("KAE901KKS001RGV031", "X-02-001"),         # nur der Raum: vermutlich
        ("AMS901EZR908RBG001", "X-03-001"), ("AMS901EZR908RBG002", "X-03-001"), ("KAE901KKS001RGV032", "X-03-001"),
        ("AMS901EZR910RBG001", "X-04-001"), ("AMS901EZR911RBG001", "X-04-001"), ("KAE901KKS001RGV033", "X-04-001"),
    ])
    assert r[("AMS901EZR907RBG001", "WVA901RUL907RGV001")] == ("regelt", "Zone 907")
    assert r[("AMS901EZR712RBG001", "WVA901RUL712RGV001")] == ("regelt", "Zone 712")
    assert r[("AMS901EZR001RBG004", "KAE901KKS001RGV031")] == ("regelt", "vermutlich: einziges Raumbediengerät im Raum")
    zwei = [g for (v, z), (_, g) in r.items() if z == "KAE901KKS001RGV032"]
    assert zwei == ["vermutlich: eines von 2 Raumbediengeräten im Raum"] * 2
    assert not any(z in ("WVA901RUL907RGV009", "KAE901KKS001RGV033") for _, z in r)     # fremder Raum; zwei Zonen


# --- Datenbank und API -----------------------------------------------------------

@pytest.fixture
def zimmer(client, monkeypatch):
    """Geschoss mit Raumbediengerät, Ventil, Kühldecke (gleiche Nummer) – Stapel kommen aus einer Liste."""
    from app import fluss
    monkeypatch.setattr(fluss, "plane_abgleich", lambda gid, verzoegerung=0: None)
    gid = client.get("/api/gebaeude").json()[0]["id"]
    g = client.post("/api/geschosse", json={"gebaeude_id": gid, "name": "OG01", "kurz": "OG01", "sortierung": 0}).json()["id"]
    typ = next(t["id"] for t in client.get("/api/typen").json() if t["schluessel"] == "sonstiges")

    def bt(kennung, raum="X-01-010"):
        r = client.post("/api/bauteile", json={"kennung": kennung, "name": kennung, "typ_id": typ, "geschoss_id": g,
                                               "x": 0, "y": 0, "raum": raum, "zugang": "frei"})
        assert r.status_code == 201, r.text
        return r.json()["id"]
    return gid, bt


def _abgleich(gid):
    from app import db
    with db.verbindung() as conn:
        return zh.abgleichen(conn, gid)


def test_abgleich_hand_ausnahme_und_karte(client, zimmer):
    gid, bt = zimmer
    v, k, f = bt("KAE901KDA001RGV004"), bt("KAE901KDA001KUD004"), bt("KAE901KDA001FTF004")
    erg = _abgleich(gid)
    assert (erg["anzahl"], erg["neu"], erg["bauteile"]) == (2, 2, 3) and erg["arten"] == {"regelt": 1, "ueberwacht": 1}
    karte = client.get(f"/api/bauteile/{k}").json()["verknuepfungen"]
    assert {(x["art"], x["richtung"], x["bauteil_id"], x["quelle"]) for x in karte} == {
        ("regelt", "ein", v, "aks"), ("ueberwacht", "ein", f, "aks")}
    assert karte[0]["raum"] == "X-01-010"
    # Schema/Plan und die Absperrkette bleiben davon frei
    assert client.get("/api/verknuepfungen", params={"gebaeude_id": gid}).json() == []
    assert [x["id"] for x in client.get(f"/api/bauteile/{k}/kette", params={"richtung": "auf"}).json()["knoten"]] == [k]
    assert _abgleich(gid)["neu"] == 0                                   # zweiter Lauf ändert nichts

    # gelöscht → kommt nicht wieder; von Hand angelegt → verdrängt die automatische, egal welche Richtung
    weg = next(x["id"] for x in karte if x["art"] == "regelt")
    assert client.delete(f"/api/verknuepfungen/{weg}").status_code == 200
    r = client.post("/api/verknuepfungen", json={"von_id": k, "zu_id": f, "art": "gruppe", "notiz": "geprüft"})
    assert r.status_code == 201
    assert (_abgleich(gid)["anzahl"], len(client.get(f"/api/bauteile/{k}").json()["verknuepfungen"])) == (0, 1)
    # von Hand Angelegtes zeigt auch der Plan
    assert [x["art"] for x in client.get("/api/verknuepfungen", params={"gebaeude_id": gid}).json()] == ["gruppe"]
    assert client.post("/api/verknuepfungen", json={"von_id": v, "zu_id": f, "art": "unsinn"}).status_code == 422


def test_abgleich_gruppe_nicht_neben_versorgt_und_entfernte(client, zimmer):
    gid, bt = zimmer
    p, v = bt("KAE901KUE001PUM001"), bt("KAE901KUE001RGV001")
    assert _abgleich(gid)["arten"] == {"gruppe": 1}
    client.post("/api/verknuepfungen", json={"von_id": p, "zu_id": v, "art": "versorgt"})
    erg = _abgleich(gid)
    assert (erg["anzahl"], erg["entfernt"]) == (0, 1)                   # das Netz verbindet die beiden schon
    k = bt("KAE901KUE001KUH001")
    assert _abgleich(gid)["arten"] == {"regelt": 1}
    client.delete(f"/api/bauteile/{k}")
    assert _abgleich(gid)["entfernt"] == 1


def test_stapel_aus_dem_plan(client, zimmer, tmp_path):
    """Kennzeichnungen eines aktiven Plans (Planeinheit mm) → Stapel → Verknüpfung; geänderte Datei wird neu gelesen."""
    from app import db, jobs
    gid, bt = zimmer
    a, b = bt("WVA901HZK001WMZ007", ""), bt("WVA901HZF002WMT001", "")

    def etikett(y, anl, tei, kom):
        return {"x": 5000.0, "y": y, "z": 0, "h": "1", "layer": "aks",
                "a": {"ANL": anl[:3], "AN": anl[3:], "TEI": tei[:3], "TN": tei[3:], "KOM": kom[:3], "KNR": kom[3:]}}
    with db.verbindung() as conn:
        g = conn.execute("SELECT id FROM geschosse WHERE gebaeude_id=?", (gid,)).fetchone()["id"]
        pid = conn.execute("INSERT INTO plaene (geschoss_id, art, dateiname, sha256, aktiv, status, einheit_faktor, hochgeladen_am) "
                           "VALUES (?, 'tga-hzg', 'h.dwg', 'x', 1, 'fertig', 0.001, 'jetzt')", (g,)).lastrowid
    pfad = jobs.plan_ordner(pid)
    pfad.mkdir(parents=True, exist_ok=True)
    etiketten = [etikett(1000.0, "WVA901", "HZK001", "WMZ007"), etikett(850.0, "WVA901", "HZF002", "WMT001")]
    (pfad / "aks.json").write_text(json.dumps({"kennzeichnungen": etiketten, "datenbloecke": []}), encoding="utf-8")
    assert _abgleich(gid)["arten"] == {"misst": 1}
    k = client.get(f"/api/bauteile/{a}").json()["verknuepfungen"][0]
    assert (k["art"], k["richtung"], k["bauteil_id"], k["notiz"]) == ("misst", "aus", b, "Etiketten im Plan beieinander")
    (pfad / "aks.json").write_text(json.dumps({"kennzeichnungen": etiketten[:1], "datenbloecke": []}), encoding="utf-8")
    assert _abgleich(gid)["entfernt"] == 1


def test_regelstand_nach_update(client, zimmer, monkeypatch):
    """Alter Abgleich ohne bzw. mit anderem Regelstand → einmal neu ableiten; ohne Abgleich nichts."""
    from app import db, fluss
    gid, _ = zimmer
    geplant = []
    monkeypatch.setattr(fluss, "plane_abgleich", lambda g, verzoegerung=0: geplant.append(g))
    fluss.plane_regelstand()
    assert geplant == []
    for stand, erwartet in (({}, [gid]), ({"regelstand": fluss.REGELSTAND}, [])):
        geplant.clear()
        with db.verbindung() as conn:
            conn.execute("INSERT OR REPLACE INTO einstellungen VALUES (?, ?)", (f"verknuepfungen:{gid}", json.dumps(stand)))
        fluss.plane_regelstand()
        assert geplant == erwartet
