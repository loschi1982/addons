"""Leitungsnetz aus TGA-Proxys: Sammeln, Speichern, Graph, Bereich hinter einem Bauteil.

Alles synthetisch (keine Plandaten im Repository): Rohre als Ringe wie die CATS-Proxys,
Maße in mm, Faktor 0,001.
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import ezdxf
import numpy as np

from app.cad.dxf_lesen import _Leser
from app.cad.geometrie_format import lade_netz, schreibe_netz
from app.cad.rohrnetz import enden
from test_leitungen import _rohr_netz


def ring_rohr(a, b, r=25.0, n=12) -> np.ndarray:
    """Zylinder nur aus zwei Ringen (so zeichnen die Proxys lange gerade Rohre)."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    v = (b - a) / np.linalg.norm(b - a)
    h = np.array([0, 0, 1.0]) if abs(v[2]) < 0.9 else np.array([1.0, 0, 0])
    u = np.cross(v, h)
    u /= np.linalg.norm(u)
    w = np.cross(v, u)
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    ring = r * (np.outer(np.cos(t), u) + np.outer(np.sin(t), w))
    return np.vstack([a + ring, b + ring])


# --- Sammeln und Speichern -------------------------------------------------------------

def test_proxy_netzpunkte_mit_klasse():
    doc = ezdxf.new()
    msp = doc.modelspace()
    leser = _Leser(doc)
    leser._klassen = ["AcDbIrgendwas", "CATSSANROHR1"]
    netz = _rohr_netz(msp, (0, 0, 3000), (4000, 0, 3000))
    proxy = SimpleNamespace(dxftype=lambda: "ACAD_PROXY_ENTITY",
                            dxf=SimpleNamespace(get=lambda k, d=None: {"layer": "K_412_TWK"}.get(k, d)),
                            virtual_entities=lambda: iter([netz]),
                            acdb_proxy_entity=[SimpleNamespace(code=90, value=1), SimpleNamespace(code=91, value=501)])
    leser.entity(proxy, None, 0)
    assert len(leser.netz_teile) == 1
    layer, klasse, punkte = leser.netz_teile[0]
    assert (layer, klasse) == ("K_412_TWK", "CATSSANROHR1") and punkte.shape[1] == 3
    assert np.isclose(punkte[:, 2].min(), 2950, atol=1) and np.isclose(punkte[:, 0].max(), 4000, atol=1)
    # Netz außerhalb eines Proxys wird nicht gesammelt
    leser.entity(_rohr_netz(msp, (0, 0, 0), (100, 0, 0)), None, 0)
    assert len(leser.netz_teile) == 1


def test_netz_npz_bezug_und_nan(tmp_path):
    gross = ring_rohr((5.9e6, 1.2e5, 3000), (5.9e6 + 4000, 1.2e5, 3000))
    kaputt = np.array([[np.nan, np.nan, 1.0], [np.nan, 2.0, 3.0], [1.0, np.inf, 0.0]])
    schreibe_netz(tmp_path, [("K_412_TWK", "CATSSANROHR1", gross), ("K_412_TWK", "", kaputt)])
    n = lade_netz(tmp_path)
    assert n["layer"] == ["K_412_TWK"] and n["klassen"] == ["CATSSANROHR1", ""]
    p = n["punkte"][n["start"][0]:n["start"][1]]
    assert np.isfinite(p).all() and np.abs(p - gross).max() < 0.01       # float32 relativ zum Bezug
    assert lade_netz(tmp_path / "fehlt") is None


def test_enden_steigleitung_aus_zwei_ringen():
    # 35 mm × 4,1 m senkrecht, nur zwei Ringe, in m und float32 wie im Netz – vorher wurde
    # daraus ein 4 cm kurzes waagerechtes „Rohr“ mit 2 m Radius
    p = (ring_rohr((61500, -4200, 0), (61500, -4200, 4100), r=17.5) / 1000).astype(np.float32)
    e0, e1, guete, r, laenge = enden(p)
    assert np.allclose(sorted([e0[2], e1[2]]), [0, 4.1], atol=1e-3)
    assert np.isclose(r, 0.0175, atol=1e-3) and np.isclose(laenge, 4.1, atol=1e-3)
    # kurzer, dicker Stummel: Achse ist die kleinste Hauptachse
    p = ring_rohr((0, 0, 1000), (30, 0, 1000), r=50) / 1000
    e0, e1, *_ = enden(p)
    assert np.isclose(abs(e1[0] - e0[0]), 0.03, atol=1e-3)


# --- Graph und Bereich über die API -----------------------------------------------------

def _anlegen(client, daten) -> tuple[int, list[int], int]:
    """Gebäude mit drei Geschossen und je einem TGA-Plan mit Netzdaten.

    UG:   Verteiler ─ Rohr A ─ Zähler ─ Rohr B ─ Steigleitung C (bis 3,0 m)
    EG:   Steigleitung D (0–1 m, genau über C) ─ Rohr E ─ Steigleitung J (bis 3,5 m)
          Rohr F weit weg, nicht verbunden, Datenblock WSA001
    OG01: Steigleitung K 0,5 m versetzt über J (unsicher) ─ Rohr L
    """
    from app import db
    from app.jobs import plan_ordner

    gid = client.post("/api/gebaeude", json={"name": "Netzhaus", "kurz": "NH"}).json()["id"]
    gs = []
    for i, kurz in enumerate(("UG", "EG", "OG01")):
        r = client.post("/api/geschosse", json={"gebaeude_id": gid, "name": kurz, "kurz": kurz, "sortierung": i,
                                                "hoehe_m": 4.0 * i, "geschosshoehe_m": 4})
        assert r.status_code == 201, r.text
        gs.append(r.json()["id"])
    teile = {
        0: [("K_412_OBJEKT", "CATSSANVERTEILER", ring_rohr((0, 0, 500), (600, 0, 500), r=50)),
            ("K_412_TWK", "CATSSANROHR1", ring_rohr((600, 0, 500), (1600, 0, 500))),
            ("K_412_OBJEKT", "CATSSANRLBFRZ", ring_rohr((1600, 0, 500), (1800, 0, 500), r=40)),
            ("K_412_TWK", "CATSSANROHR1", ring_rohr((1800, 0, 500), (3000, 0, 500))),
            ("K_412_TWK", "CATSSANROHR1", ring_rohr((3000, 0, 500), (3000, 0, 3000)))],
        1: [("K_412_TWK", "CATSSANROHR1", ring_rohr((3000, 0, 0), (3000, 0, 1000))),
            ("K_412_TWK", "CATSSANROHR1", ring_rohr((3000, 0, 1000), (6000, 0, 1000))),
            ("K_412_TWK", "CATSSANROHR1", ring_rohr((6000, 0, 1000), (6000, 0, 3500))),
            ("K_412_TWK", "CATSSANROHR1", ring_rohr((8000, 5000, 1000), (9000, 5000, 1000)))],
        2: [("K_412_TWK", "CATSSANROHR1", ring_rohr((6500, 0, 0), (6500, 0, 800))),
            ("K_412_TWK", "CATSSANROHR1", ring_rohr((6500, 0, 800), (7500, 0, 800)))],
    }
    bloecke = {0: [(2400, 0, 500)], 1: [(4500, 0, 1000), (3000, 0, 600), (8500, 5000, 1000)], 2: []}
    rollen = {"K_412_TWK": "leitung", "K_412_OBJEKT": "linie"}
    with db.verbindung() as conn:
        conn.execute("UPDATE gebaeude SET origin_x=0, origin_y=0 WHERE id=?", (gid,))
        for i, g in enumerate(gs):
            pid = conn.execute(
                "INSERT INTO plaene (geschoss_id, art, dateiname, sha256, aktiv, status, layer_config, einheit_faktor, "
                "hochgeladen_am) VALUES (?, 'tga-san', 'x.dwg', 'x', 1, 'fertig', ?, 0.001, ?)",
                (g, json.dumps(rollen), db.jetzt())).lastrowid
            ordner = plan_ordner(pid)
            ordner.mkdir(parents=True)
            schreibe_netz(ordner, teile[i])
            db_ = [{"x": x, "y": y, "z": z, "h": "", "layer": "K_412_OBJEKT",
                    "a": {"STLBNUM": f"E0010{i}WSA001KWL001HYS00{n + 1}"}} for n, (x, y, z) in enumerate(bloecke[i])]
            (ordner / "aks.json").write_text(json.dumps({"kennzeichnungen": [], "datenbloecke": db_}), encoding="utf-8")
    typ = next(t["id"] for t in client.get("/api/typen").json() if t["schluessel"] == "zaehler")
    r = client.post("/api/bauteile", json={"name": "Wasserzähler", "typ_id": typ, "geschoss_id": gs[0],
                                           "x": 1.7, "y": 0.02, "z": 1.0, "zugang": "frei"})
    assert r.status_code == 201, r.text
    return gid, gs, r.json()["id"]


def _warte_netz(client, gid) -> dict:
    ende = time.time() + 60
    while time.time() < ende:
        st = client.get("/api/netz", params={"gebaeude_id": gid}).json()
        if st["zustand"] in ("aktuell", "fehler"):
            return st
        time.sleep(0.2)
    raise AssertionError("Netz wurde nicht fertig")


def test_bereich_hinter_zaehler(client):
    gid, gs, bid = _anlegen(client, None)
    st = client.get("/api/netz", params={"gebaeude_id": gid}).json()
    assert st["zustand"] == "fehlt" and st["plaene"] == 3

    # erste Abfrage startet den Aufbau
    r = client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": bid})
    assert r.status_code == 202 and r.json()["zustand"] == "laeuft"
    st = _warte_netz(client, gid)
    assert st["zustand"] == "aktuell", st
    assert st["medien"]["twk"]["teile"] == 11 and st["medien"]["twk"]["unsicher"] == 1

    r = client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": bid})
    assert r.status_code == 200, r.text
    e = r.json()
    assert e["medium"] == "twk" and e["richtung"] == "auto" and not e["veraltet"]
    # hinter dem Zähler: B, C (UG), D, E, J (EG) verbunden; K, L (OG01) nur über den Versatz;
    # F ist nicht verbunden, trägt aber nur WSA001 – wie der Bereich
    assert e["summe"]["verbunden"] == 5 and e["summe"]["unsicher"] == 2 and e["summe"]["aks"] == 1
    assert e["summe"]["zulauf"] == 2 and e["anlage"] == "WSA001"
    zeilen = {z["kurz"]: z for z in e["geschosse"]}
    assert set(zeilen) == {"UG", "EG", "OG01"}
    assert (zeilen["EG"]["teile"], zeilen["EG"]["aks"], zeilen["OG01"]["unsicher"]) == (3, 1, 2)
    assert bid in zeilen["UG"]["bauteile"]
    assert np.isclose(zeilen["UG"]["laenge_m"], 1.2 + 2.5, atol=0.05)
    geo = e["geometrie"]
    import base64
    ug = np.frombuffer(base64.b64decode(geo[str(gs[0])]["verbunden"]), dtype="<f4").reshape(-1, 6)
    assert len(ug) == 2 and ug[:, [0, 2]].max() > 2.9                     # Rohr B + Steigleitung C
    assert set(geo[str(gs[2])]) == {"unsicher"} and set(geo[str(gs[1])]) == {"verbunden", "aks"}

    # umgekehrt: Verteilerseite; ganz: alles Zusammenhängende
    e = client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": bid, "richtung": "umgekehrt"}).json()
    assert e["richtung"] == "umgekehrt" and e["summe"]["teile"] == 2
    e = client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": bid, "richtung": "ganz"}).json()
    assert e["richtung"] == "ganz" and e["summe"]["teile"] == 10 and e["summe"]["unsicher"] == 2
    r = client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": bid, "richtung": "quer"})
    assert r.status_code == 422

    # Bauteil ohne Leitung daneben
    typ = next(t["id"] for t in client.get("/api/typen").json() if t["schluessel"] == "schieber")
    weit = client.post("/api/bauteile", json={"name": "S", "typ_id": typ, "geschoss_id": gs[0], "x": 30, "y": 30,
                                              "zugang": "frei"}).json()["id"]
    r = client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": weit})
    assert r.status_code == 404 and "keine Leitung" in r.json()["detail"]
    # Luft-Bauteil (Brandschutzklappe) direkt am Trinkwasserrohr: dockt nicht an (0.15)
    bsk = next(t["id"] for t in client.get("/api/typen").json() if t["schluessel"] == "bsk")
    klappe = client.post("/api/bauteile", json={"name": "BSK", "typ_id": bsk, "geschoss_id": gs[0], "x": 1.0, "y": 0.0,
                                                "z": 0.5, "zugang": "frei"}).json()["id"]
    r = client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": klappe})
    assert r.status_code == 404 and "keine Luftleitung" in r.json()["detail"]
    # ausdrücklich gewähltes Medium gilt trotzdem
    r = client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": klappe, "medium": "twk"})
    assert r.status_code == 200 and r.json()["medium"] == "twk"
    # Zähler nur an Leitungen mit seinem Medium (0.22.1), Elektro-Bauteile an gar keiner
    typ = {t["schluessel"]: t["id"] for t in client.get("/api/typen").json()}
    for schluessel, felder, text in (("zaehler", {"Medium": "Kälte"}, "Der Zähler misst Kälte"),
                                     ("uv", {}, "Elektro-Bauteile")):
        x = client.post("/api/bauteile", json={"name": "X", "typ_id": typ[schluessel], "geschoss_id": gs[0], "x": 1.0, "y": 0.0,
                                               "z": 0.5, "zugang": "frei", "felder": felder}).json()["id"]
        r = client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": x})
        assert r.status_code == 404 and text in r.json()["detail"], r.text
        r = client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": x, "medium": "twk"})
        assert r.status_code == 200 and r.json()["medium"] == "twk"

    # Layer-Rolle geändert → veraltet: Antwort aus dem alten Netz, Neuaufbau läuft
    from app import db
    with db.verbindung() as conn:
        conn.execute("UPDATE plaene SET layer_config=? WHERE geschoss_id=?",
                     (json.dumps({"K_412_TWK": "leitung", "K_412_OBJEKT": "aus"}), gs[2]))
    e = client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": bid}).json()
    assert e["veraltet"] and e["summe"]["verbunden"] == 5
    assert _warte_netz(client, gid)["zustand"] == "aktuell"


def test_bereich_ohne_tga_und_schreibschutz(client, monkeypatch):
    lh = client.get("/api/gebaeude").json()[0]["id"]
    assert client.get("/api/netz", params={"gebaeude_id": lh}).json()["zustand"] == "keine_plaene"
    r = client.get("/api/netz/bereich", params={"gebaeude_id": lh, "bauteil_id": 1})
    assert r.status_code == 404
    assert client.post("/api/netz/aufbauen", json={"gebaeude_id": lh}).status_code == 409
    assert client.get("/api/netz", params={"gebaeude_id": 999}).status_code == 404
    monkeypatch.setenv("GN_BEARBEITER", "jemand_anders")
    assert client.post("/api/netz/aufbauen", json={"gebaeude_id": lh}).status_code == 403


def test_aufbau_verzoegert_und_nach_umwandlung(client, monkeypatch):
    from app import netz
    gid, gs, bid = _anlegen(client, None)
    gestartet = []
    monkeypatch.setattr(netz, "starte_aufbau", lambda g, synchron=False: gestartet.append(g) or True)
    netz.plane_aufbau(gid, verzoegerung=0.05)
    netz.plane_aufbau(gid, verzoegerung=0.05)       # schiebt nur, startet nicht zweimal
    ende = time.time() + 5
    while not gestartet and time.time() < ende:
        time.sleep(0.05)
    time.sleep(0.2)
    assert gestartet == [gid]


# ---------------------------------------------------------------------------
# Luftkanäle über die Decke (0.15)
# ---------------------------------------------------------------------------

def _kasten(x0, y0, z0, x1, y1, z1) -> np.ndarray:
    return np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)], dtype=float)


def _graph(*teile, ohne_kanal_regel=False, monkeypatch=None):
    from app.cad import rohrnetz as rn
    T = rn.Teile()
    for g, klasse, medium, punkte in teile:
        T.punkte.append(punkte)
        T.geschoss.append(g)
        T.plan.append(g)
        T.layer.append("K_432_ZULUFT" if medium else "K_432_OBJEKT")
        T.klasse.append(klasse)
        T.medium.append(medium)
        T.geraet.append(medium is None)
        T.kg.append("432")
    T.merkmale()
    if ohne_kanal_regel:
        monkeypatch.setattr(rn.Graph, "kanal_uebergaenge", lambda self, unten, oben: None)
    G = rn.Graph(T, np.arange(len(T)), 2)
    G.baue()
    return G


def test_kanal_ueber_die_decke(monkeypatch):
    # Steigkanal 60 × 40 cm im UG bis 3 m, im Geschoss darüber liegt der Kanal am Fußboden weiter
    steig = (0, "CATS_LUFT_KT", "zuluft", _kasten(0, 0, 1.0, 0.6, 0.4, 3.0))
    weiter = (1, "CATS_LUFT_KT", "zuluft", _kasten(0, 0, 0.0, 2.0, 0.4, 0.4))
    assert 1 in _graph(steig, weiter).nachbarn[0]
    # die Rohr-Regel allein trifft es nicht: die Eckpunkte liegen 36 cm von der Achse
    assert not _graph(steig, weiter, ohne_kanal_regel=True, monkeypatch=monkeypatch).nachbarn[0]
    monkeypatch.undo()
    # daneben (1 m versetzt) → nichts
    assert not _graph(steig, (1, "CATS_LUFT_KT", "zuluft", _kasten(1.0, 0, 0.0, 3.0, 0.4, 0.4))).nachbarn[0]
    # oben schon im Geschoss angeschlossen (Kanal an den Ecken) → kein Steigende
    oben = (0, "CATS_LUFT_KT", "zuluft", _kasten(0, 0, 2.6, 2.0, 0.4, 3.0))
    G = _graph(steig, oben, weiter)
    assert G.nachbarn[0] == {1} and not G.nachbarn[2]
    # Rohre und Geräte starten die Regel nicht
    assert not _graph((0, "CATSSANROHR1", "twk", steig[3]), (1, "CATSSANROHR1", "twk", weiter[3])).nachbarn[0]
    assert not _graph((0, "CATS_LUFT_KT", None, steig[3]), weiter).nachbarn[0]
    # umgekehrt: offenes Kanalende unten im OG trifft den Kanal unter der Decke darunter
    unten = (0, "CATS_LUFT_KT", "zuluft", _kasten(0, 0, 2.6, 2.0, 0.4, 3.0))
    hoch = (1, "CATS_LUFT_KT", "zuluft", _kasten(0, 0, 0.0, 0.6, 0.4, 2.0))
    assert 0 in _graph(unten, hoch).nachbarn[1]
