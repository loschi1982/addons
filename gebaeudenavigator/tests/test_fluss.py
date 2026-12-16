"""Fließrichtung im Leitungsnetz: abgeleitete Verknüpfungen, Ausnahmen, Einspeisung, Zählerbereiche.

Synthetisches Netz aus ``test_netz._anlegen`` (UG: Verteiler ─ A ─ Zähler ─ B ─ C, EG: D ─ E ─ J,
OG01: K ─ L über einen versetzten Schachtübergang).
"""

from __future__ import annotations

import base64

import numpy as np
import pytest

from test_netz import _anlegen, _warte_netz


@pytest.fixture
def ohne_timer(monkeypatch):
    """Abgleich nicht im Hintergrund (Timer) – die Tests rufen ihn selbst auf."""
    from app import fluss
    geplant = []
    monkeypatch.setattr(fluss, "plane_abgleich", lambda gid, verzoegerung=0: geplant.append((gid, verzoegerung)))
    return geplant


def _schieber(client, geschoss_id, x, y, name):
    typ = next(t["id"] for t in client.get("/api/typen").json() if t["schluessel"] == "schieber")
    r = client.post("/api/bauteile", json={"name": name, "typ_id": typ, "geschoss_id": geschoss_id,
                                           "x": x, "y": y, "z": 1.0, "zugang": "frei"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _netz_paare(client, gid) -> dict[tuple[int, int], dict]:
    return {(v["von_id"], v["zu_id"]): v for v in client.get("/api/verknuepfungen", params={"gebaeude_id": gid}).json()
            if v["art"] == "versorgt"}


def test_verknuepfungen_aus_dem_netz(client, ohne_timer):
    gid, gs, zaehler = _anlegen(client, None)
    vor = _schieber(client, gs[0], 1.0, 0.0, "Schieber vor Zähler")        # Rohr A
    hinter = _schieber(client, gs[1], 4.5, 0.0, "Schieber EG")             # Rohr E
    oben = _schieber(client, gs[2], 7.0, 0.0, "Schieber OG01")             # Rohr L (nur über den Versatz)
    client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": zaehler})
    assert _warte_netz(client, gid)["zustand"] == "aktuell"
    assert (gid, 1.0) in ohne_timer                  # nach dem Netzaufbau eingeplant

    erg = client.post("/api/netz/verknuepfungen", json={"gebaeude_id": gid}).json()
    assert erg["am_netz"] == 4 and erg["neu"] == 3 and erg["netz"] == 3 and not erg["em_verfuegbar"]
    paare = _netz_paare(client, gid)
    assert set(paare) == {(vor, zaehler), (zaehler, hinter), (hinter, oben)}
    assert all(v["quelle"] == "netz" for v in paare.values())
    assert "unsicher" in paare[(hinter, oben)]["notiz"] and "unsicher" not in paare[(vor, zaehler)]["notiz"]
    karte = client.get(f"/api/bauteile/{zaehler}").json()
    assert {v["quelle"] for v in karte["verknuepfungen"]} == {"netz"}
    # Gewerk aus dem angedockten Medium (twk → Sanitär), ohne Versionssprung
    assert erg["gewerke_geaendert"] == 4
    assert (karte["gewerk_netz"], karte["gewerk_wirksam"], karte["gewerk_quelle"], karte["version"]) == ("san", "san", "netz", 1)

    # zweiter Lauf ändert nichts; Status zeigt die Zusammenfassung
    erg = client.post("/api/netz/verknuepfungen", json={"gebaeude_id": gid}).json()
    assert (erg["neu"], erg["entfernt"]) == (0, 0)
    assert client.get("/api/netz", params={"gebaeude_id": gid}).json()["verknuepfungen"]["netz"] == 3

    # automatische Verknüpfung gelöscht → kommt nicht wieder; von Hand gegenläufig → bleibt allein
    r = client.delete(f"/api/verknuepfungen/{paare[(zaehler, hinter)]['id']}")
    assert r.status_code == 200
    r = client.post("/api/verknuepfungen", json={"von_id": oben, "zu_id": hinter, "art": "versorgt"})
    assert r.status_code == 201
    erg = client.post("/api/netz/verknuepfungen", json={"gebaeude_id": gid}).json()
    assert erg["ausnahmen"] == 1 and erg["netz"] == 1
    paare = _netz_paare(client, gid)
    assert set(paare) == {(vor, zaehler), (oben, hinter)} and paare[(oben, hinter)]["quelle"] is None

    # Bauteil entfernt → seine Verknüpfungen fallen weg, der nächste Abgleich wird geplant
    ohne_timer.clear()
    assert client.delete(f"/api/bauteile/{vor}").status_code == 200
    assert [g for g, _ in ohne_timer] == [gid]
    client.post("/api/netz/verknuepfungen", json={"gebaeude_id": gid})
    assert (vor, zaehler) not in _netz_paare(client, gid)


def test_zuleitungen_der_verteiler_aus_dem_plan(client, ohne_timer):
    """Starkstrom: Feld „Einspeisung von“ ↔ „Verteiler“ (aus der Beschriftung im Plan) →
    automatische „versorgt“-Verknüpfungen mit Quelle „plan“; Hand hat Vorrang, gelöschte kommen nicht wieder."""
    gid, gs, zaehler = _anlegen(client, None)
    typ = next(t["id"] for t in client.get("/api/typen").json() if t["schluessel"] == "uv")

    def uv(name, felder, x):
        r = client.post("/api/bauteile", json={"name": name, "typ_id": typ, "geschoss_id": gs[1], "x": x, "y": 9.0,
                                               "z": 1.0, "zugang": "frei", "felder": felder})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    hv = uv("HV", {"Verteiler": "00-A1A-HV"}, 1)
    a1 = uv("UV A1", {"Verteiler": "00-A1A", "Einspeisung von": "00-a1a-hv"}, 2)
    a2 = uv("UV A2", {"Verteiler": "UV-00-A2A", "Einspeisung von": "UV 00-A1A"}, 3)
    uv("UV fremd", {"Verteiler": "00-B1A", "Einspeisung von": "00-X9X"}, 4)          # Einspeisung unbekannt
    d1 = uv("doppelt 1", {"Verteiler": "00-D1A"}, 5)
    uv("doppelt 2", {"Verteiler": "00-D1A"}, 6)
    uv("hinter doppelt", {"Einspeisung von": "00-D1A"}, 7)                           # Name nicht eindeutig
    client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": zaehler})
    assert _warte_netz(client, gid)["zustand"] == "aktuell"

    erg = client.post("/api/netz/verknuepfungen", json={"gebaeude_id": gid}).json()
    assert erg["plan"] == 2 and erg["plan_neu"] == 2
    paare = {k: v for k, v in _netz_paare(client, gid).items() if v["quelle"] == "plan"}
    assert set(paare) == {(hv, a1), (a1, a2)} and "00-A1A-HV" in paare[(hv, a1)]["notiz"]
    erg = client.post("/api/netz/verknuepfungen", json={"gebaeude_id": gid}).json()
    assert (erg["plan_neu"], erg["plan_entfernt"]) == (0, 0)

    # gelöscht → Ausnahme; von Hand gegenläufig → automatische fällt weg; Feld geändert → nachgeführt
    assert client.delete(f"/api/verknuepfungen/{paare[(hv, a1)]['id']}").status_code == 200
    assert client.post("/api/verknuepfungen", json={"von_id": a2, "zu_id": a1, "art": "versorgt"}).status_code == 201
    v = client.get(f"/api/bauteile/{d1}").json()["version"]
    assert client.patch(f"/api/bauteile/{d1}", json={"version": v, "felder": {"Verteiler": "00-D9A"}}).status_code == 200
    erg = client.post("/api/netz/verknuepfungen", json={"gebaeude_id": gid}).json()
    paare = _netz_paare(client, gid)
    assert (hv, a1) not in paare and (a1, a2) not in paare and paare[(a2, a1)]["quelle"] is None
    assert erg["plan"] == 1                               # „hinter doppelt“ hängt jetzt eindeutig an 00-D1A


def test_einspeisung_dreht_die_fliessrichtung(client, ohne_timer):
    gid, gs, zaehler = _anlegen(client, None)
    hinter = _schieber(client, gs[1], 4.5, 0.0, "Schieber EG")
    client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": zaehler})
    _warte_netz(client, gid)
    client.post("/api/netz/verknuepfungen", json={"gebaeude_id": gid})
    assert set(_netz_paare(client, gid)) == {(zaehler, hinter)}

    r = client.post("/api/netz/einspeisung", json={"gebaeude_id": gid, "bauteil_id": hinter})
    assert r.status_code == 200 and r.json()["einspeisungen"] == [hinter]
    st = client.get("/api/netz", params={"gebaeude_id": gid}).json()
    assert [b["id"] for b in st["einspeisungen"]] == [hinter]
    # Bereich hinter dem Zähler ist jetzt die Verteilerseite (Zulauf kommt von oben)
    e = client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": zaehler}).json()
    assert e["summe"]["teile"] == 2 and not e["einspeisung"]
    assert client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": hinter}).json()["einspeisung"]
    erg = client.post("/api/netz/verknuepfungen", json={"gebaeude_id": gid}).json()
    assert erg["einspeisungen"] == [hinter] and (erg["neu"], erg["entfernt"]) == (1, 1)
    assert set(_netz_paare(client, gid)) == {(hinter, zaehler)}

    # zurücknehmen
    client.post("/api/netz/einspeisung", json={"gebaeude_id": gid, "bauteil_id": hinter, "an": False})
    client.post("/api/netz/verknuepfungen", json={"gebaeude_id": gid})
    assert set(_netz_paare(client, gid)) == {(zaehler, hinter)}


def test_zaehlerbereiche(client, ohne_timer):
    gid, gs, zaehler = _anlegen(client, None)
    r = client.get("/api/netz/zaehler", params={"gebaeude_id": gid})
    assert r.status_code == 202                       # noch kein Netz
    client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": zaehler})
    _warte_netz(client, gid)
    d = client.get("/api/netz/zaehler", params={"gebaeude_id": gid}).json()
    assert d["medium"] == "twk" and [m["medium"] for m in d["medien"]] == ["twk"]
    (z,) = d["zaehler"]
    assert z["bauteil_id"] == zaehler and z["eltern"] is None and z["kinder"] == []
    assert z["geschosse"] == ["UG", "EG", "OG01"] and z["unsicher"] == 2 and z["teile"] >= 8
    assert d["ungezaehlt"] >= 2                        # Verteiler + Rohr A
    ug = d["geometrie"][str(gs[0])]
    seg = np.frombuffer(base64.b64decode(ug["seg"]), dtype="<f4").reshape(-1, 6)
    idx = np.frombuffer(base64.b64decode(ug["zaehler"]), dtype="<u2")
    assert len(seg) == len(idx) and set(idx.tolist()) == {0}
    assert client.get("/api/netz/zaehler", params={"gebaeude_id": gid, "medium": "gibtsnicht"}).json()["zaehler"] == []
    # aus der Zähler-Karte: Medium aus dem Bauteil
    v = client.get("/api/netz/zaehler", params={"gebaeude_id": gid, "bauteil_id": zaehler}).json()
    assert v["medium"] == "twk" and [x["bauteil_id"] for x in v["zaehler"]] == [zaehler]
    assert client.get("/api/netz/zaehler", params={"gebaeude_id": gid, "bauteil_id": 999999}).status_code == 404
    # Bereich-Antwort kennt den Zähler
    e = client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": zaehler}).json()
    assert e["zaehler"] == {"medium": "twk", "eltern": None, "kinder": []}
    # Zählerschema ohne Energiemanager: nur die Netz-Zähler
    sch = client.get("/api/em/schema", params={"gebaeude_id": gid}).json()
    assert sch["em"]["konfiguriert"] is False and [n["bauteil_id"] for n in sch["knoten"]] == [zaehler]
    assert sch["knoten"][0]["eltern"] is None and sch["knoten"][0]["farbe"] == z["farbe"]
    # gewerke_aus_netz (einmalig nach Migration v6) schreibt nur die Gewerke
    from app import db, fluss
    with db.verbindung() as conn:
        conn.execute("UPDATE bauteile SET gewerk_netz=NULL")
    assert fluss.gewerke_aus_netz(gid) == 1
    assert client.get(f"/api/bauteile/{zaehler}").json()["gewerk_quelle"] == "netz"


def test_einspeisung_und_ableiten_nur_fuer_bearbeiter(client, monkeypatch, ohne_timer):
    gid, gs, zaehler = _anlegen(client, None)
    assert client.post("/api/netz/verknuepfungen", json={"gebaeude_id": gid}).status_code == 409   # noch kein Netz
    monkeypatch.setenv("GN_BEARBEITER", "jemand_anders")
    assert client.post("/api/netz/verknuepfungen", json={"gebaeude_id": gid}).status_code == 403
    assert client.post("/api/netz/einspeisung", json={"gebaeude_id": gid, "bauteil_id": zaehler}).status_code == 403


def test_heizkreis_zaehler_im_vor_und_ruecklauf(client, ohne_timer):
    """Wärmezähler sitzen im Vor- oder im Rücklauf – im Zählerschema ist beides „Heizung“."""
    import json

    from app import db
    from app.cad.geometrie_format import schreibe_netz
    from app.jobs import plan_ordner
    from test_netz import ring_rohr

    gid = client.post("/api/gebaeude", json={"name": "Heizhaus", "kurz": "HH"}).json()["id"]
    gs = client.post("/api/geschosse", json={"gebaeude_id": gid, "name": "UG", "kurz": "UG", "sortierung": 0,
                                             "hoehe_m": 0, "geschosshoehe_m": 4}).json()["id"]
    teile = []
    for y, layer in ((0, "K_422_VL_STATISCH"), (2000, "K_422_RL_STATISCH")):
        teile += [("K_422_OBJEKT", "CATSSANVERTEILER", ring_rohr((0, y, 500), (600, y, 500), r=50)),
                  (layer, "CATSSANROHR1", ring_rohr((600, y, 500), (1600, y, 500))),
                  ("K_422_OBJEKT", "CATSSANRLBFZW", ring_rohr((1600, y, 500), (1800, y, 500), r=40)),
                  (layer, "CATSSANROHR1", ring_rohr((1800, y, 500), (4000, y, 500)))]
    rollen = {"K_422_VL_STATISCH": "leitung", "K_422_RL_STATISCH": "leitung", "K_422_OBJEKT": "linie"}
    with db.verbindung() as conn:
        conn.execute("UPDATE gebaeude SET origin_x=0, origin_y=0 WHERE id=?", (gid,))
        pid = conn.execute(
            "INSERT INTO plaene (geschoss_id, art, dateiname, sha256, aktiv, status, layer_config, einheit_faktor, "
            "hochgeladen_am) VALUES (?, 'tga-hzg', 'h.dwg', 'h', 1, 'fertig', ?, 0.001, ?)",
            (gs, json.dumps(rollen), db.jetzt())).lastrowid
        ordner = plan_ordner(pid)
        ordner.mkdir(parents=True)
        schreibe_netz(ordner, teile)
        (ordner / "aks.json").write_text(json.dumps({"kennzeichnungen": [], "datenbloecke": []}), encoding="utf-8")
    typ = next(t["id"] for t in client.get("/api/typen").json() if t["schluessel"] == "zaehler")
    ids = []
    for name, y in (("WMZ Vorlauf", 0.02), ("WMZ Rücklauf", 2.02)):
        r = client.post("/api/bauteile", json={"name": name, "typ_id": typ, "geschoss_id": gs, "x": 1.7, "y": y,
                                               "z": 0.5, "zugang": "frei"})
        ids.append(r.json()["id"])
    client.post("/api/netz/aufbauen", json={"gebaeude_id": gid})
    _warte_netz(client, gid)
    d = client.get("/api/netz/zaehler", params={"gebaeude_id": gid}).json()
    assert d["medium"] == "hzg_vl" and d["medien"] == [{"medium": "hzg_vl", "name": "Heizung", "farbe": "#e53935",
                                                         "zaehler": 2}]
    assert sorted(z["bauteil_id"] for z in d["zaehler"]) == sorted(ids)
    assert all(z["teile"] >= 2 and z["eltern"] is None for z in d["zaehler"])   # Zähler + Rohr dahinter
    idx = np.frombuffer(base64.b64decode(d["geometrie"][str(gs)]["zaehler"]), dtype="<u2")
    assert set(idx.tolist()) == {0, 1}                  # Bereiche aus beiden Netzen, ein Index-Raum
    # Rücklauf-Schlüssel und Zähler-Karte landen beim selben Schema
    rl = client.get("/api/netz/zaehler", params={"gebaeude_id": gid, "medium": "hzg_rl"}).json()
    assert rl["medium"] == "hzg_vl" and len(rl["zaehler"]) == 2
    v = client.get("/api/netz/zaehler", params={"gebaeude_id": gid, "bauteil_id": ids[1]}).json()
    assert v["medium"] == "hzg_vl"
    e = client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": ids[1]}).json()
    assert e["medium"] == "hzg_rl" and e["zaehler"]["medium"] == "hzg_vl"
    sch = client.get("/api/em/schema", params={"gebaeude_id": gid, "medium": "hzg_vl"}).json()
    assert sorted(n["bauteil_id"] for n in sch["knoten"]) == sorted(ids)


def test_andocken_luft_und_wasser_getrennt(monkeypatch):
    from app import fluss
    from app.gewerke import Vorgabe
    abstand = {"twk": 0.0, "abluft": 0.1, "zuluft": 0.3}
    monkeypatch.setattr(fluss, "dock_medium", lambda n, m, b: fluss.Andock(m, 0, abstand[m], 1))
    netze = {m: None for m in abstand}
    typen = {1: {"schluessel": "aks-ven", "name": "Klappe"}, 2: {"schluessel": "zaehler", "name": "Zähler"}}
    bauteile = [{"id": 1, "typ_id": 1}, {"id": 2, "typ_id": 1}, {"id": 3, "typ_id": 2}]
    out = fluss.andocken(netze, bauteile, typen, {1: Vorgabe(True), 2: Vorgabe(True, "zuluft"), 3: Vorgabe()})
    assert out[1][0].medium == "abluft"          # nächstes Luftnetz, nicht das nähere Trinkwasser
    assert out[2][0].medium == "zuluft"          # Luftart der Anlage vor dem Abstand
    assert out[3][0].medium == "twk"             # Zähler nie an einen Luftkanal
    # Fühler, Schalter, Schränke (Vorgabe None) hängen an gar keiner Leitung
    assert fluss.andocken(netze, bauteile, typen, {1: None, 2: None, 3: None}) == {}
    # nur ein Luftnetz in Reichweite: der Zähler bleibt ohne Andocken
    assert [a.medium for a in fluss.andocken({"zuluft": None}, bauteile[2:], typen, {3: Vorgabe()}).get(3, [])] == []


def test_andocken_zaehler_nur_am_eigenen_medium(monkeypatch):
    from app import fluss
    from app.gewerke import Vorgabe
    abstand = {"twk": 0.1, "tww": 0.0, "sonstige": 0.0, "kaelte_rl": 0.4, "hzg_vl": 0.2, "zuluft": 0.0}
    monkeypatch.setattr(fluss, "dock_medium", lambda n, m, b: fluss.Andock(m, 0, abstand[m], 1))
    typen = {1: {"schluessel": "zaehler", "name": "Zähler"}}

    def an(art, *medien):
        out = fluss.andocken({m: None for m in medien or abstand}, [{"id": 1, "typ_id": 1}], typen, {1: Vorgabe(zaehler=art)})
        return [a.medium for a in out.get(1, [])]
    assert an("kaltwasser") == ["twk"]                      # nicht die nähere Warmwasserleitung
    assert an("warmwasser") == ["tww"]
    assert an("kaelte") == ["kaelte_rl"]                    # weiter weg als Trinkwasser und Heizung
    assert an("waerme") == ["hzg_vl"]
    assert an("waerme_kaelte") == ["hzg_vl"]                # beides erlaubt: die nähere
    assert an("kaelte", "twk", "tww", "hzg_vl", "zuluft") == []       # nichts Passendes → ohne Leitung
    assert an("kaelte", "twk", "sonstige") == ["sonstige"]  # Leitung ohne erkanntes Medium nur ersatzweise
    assert an("kaltwasser", "twk", "sonstige") == ["twk"]
    assert an(None) == ["sonstige"]                         # Medium des Zählers unbekannt: wie bisher die nächste
