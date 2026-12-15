"""Außenhaut: Prüfen, Dreiecksnetz, Höhe auf der Dachfläche, API (Import, Höhenpunkte), Geschoss „auf dem Dach“.

Nur synthetische Daten: ein 40 × 20 m großes Haus mit einem First in der Mitte."""

import math

import numpy as np
import pytest

from app import huelle


def _haus(mit_elementen=True) -> dict:
    """Rechteck 40 × 20 m; Traufe 10 m, an den Giebeln (x = ±20) steigt die Kante bis 15 m an."""
    kante = []
    for x in range(-20, 21, 5):                      # Süden, West → Ost
        kante.append([x, -10, 10.0])
    for y in (-5, 0, 5):                             # Ostgiebel
        kante.append([20, y, 15.0 - abs(y)])
    for x in range(20, -21, -5):                     # Norden, Ost → West
        kante.append([x, 10, 10.0])
    for y in (5, 0, -5):                             # Westgiebel
        kante.append([-20, y, 15.0 - abs(y)])
    daten = {"format": "gn-huelle-1", "kante": kante, "unten": 0,
             # Grate als Punktreihe – das Netz verbindet sonst Traufe mit Traufe und der First sackt ab
             "punkte": [{"name": f"First {x}", "x": x, "y": 0, "z": 15} for x in (-15, -10, -5, 0, 5, 10, 15)]}
    if mit_elementen:
        daten["elemente"] = [{"x0": -20, "y0": -10, "x1": -17.5, "y1": -10, "z0": 3, "z1": 6, "typ": "F1", "name": "Süd 1"}]
    return daten


def test_pruefen():
    g = huelle.pruefe(_haus())
    assert len(g["kante"]) == 24
    assert all(math.dist(a[:2], b[:2]) >= 0.01 for a, b in zip(g["kante"], g["kante"][1:]))
    assert g["elemente"][0]["typ"] == "F1" and g["unten"] == 0
    for kaputt, text in [
        ({"kante": [[0, 0, 1], [1, 0, 1]]}, "kante"),
        ({"kante": [[0, 0, 1], [1, 0, 1], [2, 0, 1]]}, "keine Fläche"),
        ({"kante": [[0, 0, 1], [9, 0, "x"], [0, 9, 1]]}, "keine gültige Zahl"),
        ({"kante": [[0, 0, 1], [9, 0, float("nan")], [0, 9, 1]]}, "keine gültige Zahl"),
        ({**_haus(), "format": "anders"}, "Format"),
        ({**_haus(), "unten": 12}, "unten"),
        ({**_haus(), "elemente": [{"x0": 0, "y0": 0, "x1": 1, "y1": 0, "z0": 5, "z1": 5}]}, "Breite oder Höhe"),
    ]:
        with pytest.raises(huelle.HuellenFehler, match=text):
            huelle.pruefe(kaputt)


def test_delaunay_wie_erwartet():
    # Quadrat mit Mittelpunkt → 4 Dreiecke
    t = huelle.delaunay(np.array([[0, 0], [10, 0], [10, 10], [0, 10], [5, 5]], float))
    assert len(t) == 4 and all(4 in d for d in t.tolist())
    # Zufallspunkte: Euler – 2n − 2 − h Dreiecke (h = Punkte der konvexen Hülle)
    p = np.random.default_rng(3).random((400, 2)) * 50
    t = huelle.delaunay(p)
    assert 2 * 400 - 2 - 40 <= len(t) <= 2 * 400 - 2 - 3
    # leerer Umkreis (Stichprobe)
    for a, b, c in t[:50]:
        ux, uy, r2 = huelle._umkreis(p, (a, b, c))
        d2 = ((p[:, 0] - ux) ** 2 + (p[:, 1] - uy) ** 2)
        assert (d2 < r2 * (1 - 1e-9)).sum() == 0


def test_dachflaeche_und_hoehe():
    g = huelle.pruefe(_haus())
    g["dreiecke"] = huelle.dreiecke(g["kante"], g["punkte"])
    assert g["dreiecke"] and all(len(d) == 3 for d in g["dreiecke"])
    assert huelle.hoehe_bei(g, -10, 0) == pytest.approx(15)            # auf dem First
    assert huelle.hoehe_bei(g, 0, -10) == pytest.approx(10)            # an der Traufe
    assert huelle.hoehe_bei(g, 2.5, -5) == pytest.approx(12.5)        # Dachfläche zwischen First und Traufe
    assert huelle.hoehe_bei(g, 0, 30) is None                          # außerhalb
    # Höhenpunkte außerhalb der Kante zählen nicht (Dreiecke mit Schwerpunkt draußen fallen weg)
    g2 = huelle.pruefe({**_haus(), "punkte": [{"name": "draußen", "x": 0, "y": 40, "z": 99}]})
    g2["dreiecke"] = huelle.dreiecke(g2["kante"], g2["punkte"])
    assert huelle.hoehe_bei(g2, 0, 0) <= 15


def test_api_import_und_punkte(client):
    gid = client.get("/api/gebaeude").json()[0]["id"]
    assert client.get(f"/api/huelle?gebaeude_id={gid}").status_code == 404
    assert client.get("/api/szene", params={"gebaeude_id": gid}).json()["gebaeude"]["huelle"] is None
    r = client.put(f"/api/huelle?gebaeude_id={gid}", json={"kante": [[0, 0, 1]]})
    assert r.status_code == 422 and "kante" in r.json()["detail"]
    r = client.put(f"/api/huelle?gebaeude_id={gid}", json=_haus())
    assert r.status_code == 200, r.text
    k = r.json()
    assert k["punkte"] == 7 and k["elemente"] == 1 and k["dreiecke"] > 10 and k["z_max"] == 15 and k["stand"]
    voll = client.get(f"/api/huelle?gebaeude_id={gid}").json()
    assert len(voll["dreiecke"]) == k["dreiecke"] and voll["geaendert_von"] == "Rico"
    assert client.get("/api/szene", params={"gebaeude_id": gid}).json()["gebaeude"]["huelle"]["stand"] == k["stand"]
    # Höhenpunkt dazu, falscher Name beim Löschen → 409, richtig → weg
    r = client.post(f"/api/huelle/punkte?gebaeude_id={gid}", json={"name": "Mitte", "x": 0, "y": 3, "z": 16})
    assert r.status_code == 200 and r.json()["punkte"] == 8 and r.json()["stand"] != k["stand"]
    assert client.delete(f"/api/huelle/punkte/7?gebaeude_id={gid}&name=anders").status_code == 409
    r = client.delete(f"/api/huelle/punkte/7?gebaeude_id={gid}&name=Mitte")
    assert r.status_code == 200 and r.json()["punkte"] == 7
    assert client.delete(f"/api/huelle/punkte/99?gebaeude_id={gid}").status_code == 422
    assert client.delete(f"/api/huelle?gebaeude_id={gid}").json() == {"ok": True}
    assert client.get(f"/api/huelle/kurz?gebaeude_id={gid}").json() is None
    assert client.post(f"/api/huelle/punkte?gebaeude_id={gid}", json={"x": 0, "y": 0, "z": 1}).status_code == 422
    assert client.get("/api/huelle?gebaeude_id=999").status_code == 404


def test_geschoss_auf_dach(client):
    gid = client.get("/api/gebaeude").json()[0]["id"]
    g = client.post("/api/geschosse", json={"gebaeude_id": gid, "name": "Dach", "kurz": "DA", "hoehe_m": 10,
                                            "auf_dach": True}).json()
    assert g["auf_dach"] == 1
    assert client.patch(f"/api/geschosse/{g['id']}", json={"auf_dach": False}).json()["auf_dach"] == 0
    szene = client.get("/api/szene", params={"gebaeude_id": gid}).json()
    assert next(x for x in szene["geschosse"] if x["id"] == g["id"])["auf_dach"] == 0


def test_typ_fassadenelement(client):
    typen = {t["schluessel"]: t for t in client.get("/api/typen").json()}
    t = typen["fassade"]
    assert t["gewerk"] == "bau"
    assert t["felder"] == ["Fassade", "Elementtyp", "Nutzungsbereich"]
