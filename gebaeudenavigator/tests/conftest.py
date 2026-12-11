"""Gemeinsame Fixtures: temporäres Datenverzeichnis, TestClient, Test-DXF."""

from __future__ import annotations

import time

import ezdxf
import pytest
from ezdxf import const
from fastapi.testclient import TestClient

UTM_X, UTM_Y = 565000.0, 5935000.0   # große Koordinaten wie in echten Lageplänen


def baue_test_dxf(pfad, einheit_mm: bool = False, mit_xref: bool = True) -> None:
    """Kleiner Grundriss mit allen Sonderfällen aus der P0-Analyse.

    - Wände als Schraffur mit Loch (Layer ``A_Wände_Schraffur``)
    - zusätzliche Wandlinien (Layer ``Waende``)
    - verschachtelte, gedrehte Blöcke mit Inhalt auf Layer 0 (erbt ``A_Türen``)
    - Raumstempel-Block mit ATTRIB, LWPOLYLINE mit Bogen, Bemaßung, XREF
    """
    f = 1000.0 if einheit_mm else 1.0
    doc = ezdxf.new("R2013", setup=True)
    doc.header["$INSUNITS"] = 4 if einheit_mm else 6
    msp = doc.modelspace()

    def p(x, y):
        return (UTM_X * f + x * f, UTM_Y * f + y * f)

    # Wandschraffur 20 x 10 m Rahmen, 0,5 m stark (außen minus innen) -> Fläche 29 m²
    h = msp.add_hatch(dxfattribs={"layer": "A_Wände_Schraffur"})
    h.set_solid_fill()
    h.paths.add_polyline_path([p(0, 0), p(20, 0), p(20, 10), p(0, 10)], is_closed=True,
                              flags=const.BOUNDARY_PATH_EXTERNAL)
    h.paths.add_polyline_path([p(0.5, 0.5), p(19.5, 0.5), p(19.5, 9.5), p(0.5, 9.5)], is_closed=True,
                              flags=const.BOUNDARY_PATH_OUTERMOST)

    msp.add_line(p(10, 0), p(10, 10), dxfattribs={"layer": "Waende"})
    msp.add_line(p(10, 0), p(10, 10), dxfattribs={"layer": "Waende"})   # Dublette
    msp.add_line(p(5, 5), p(5.001, 5), dxfattribs={"layer": "Waende"})  # 1 mm -> fällt weg

    tuer = doc.blocks.new("TUER")
    tuer.add_line((0, 0), (1 * f, 0), dxfattribs={"layer": "0"})
    gruppe = doc.blocks.new("TUERGRUPPE")
    gruppe.add_blockref("TUER", (0, 0), dxfattribs={"layer": "0", "rotation": 90})
    msp.add_blockref("TUERGRUPPE", p(3, 2), dxfattribs={"layer": "A_Türen"})

    stempel = doc.blocks.new("RAUMSTEMPEL")
    stempel.add_attdef("ROOM_NUMBER", (0, 0))
    stempel.add_attdef("ROOM_NAME", (0, -1))
    ref = msp.add_blockref("RAUMSTEMPEL", p(4, 4), dxfattribs={"layer": "SWP-Raumstempel"})
    ref.add_auto_attribs({"ROOM_NUMBER": "EG-101", "ROOM_NAME": "Heizungsraum"})

    # Aufgelöster Raumstempel wie in den LH-Türplänen: Name 0,23 über der Nummer,
    # „F:“ + Fläche 0,2 darunter – alles lose MTEXTe auf dem Stempel-Layer
    def mtext(text, x, y, h, layer):
        msp.add_mtext(text, dxfattribs={"layer": layer, "insert": p(x, y), "char_height": h * f})

    mtext("Technik Lüftung", 15, 6.23, 0.125, "SWP-Raumstempel")
    mtext("EG-102", 15, 6, 0.1, "SWP-Raumstempel")
    mtext("F: ", 15, 5.8, 0.1, "SWP-Raumstempel")
    mtext("12,50", 15.38, 5.8, 0.1, "SWP-Raumstempel")
    mtext("T-EG-102.1", 14, 0.5, 0.125, "SWP-Türnummer")
    mtext("TS5 ", 14.3, 0.2, 0.125, "SWP-Türnummer")      # Kürzel -> kein Türnummer-Muster

    pl = msp.add_lwpolyline([(*p(12, 2), 0, 0, 1.0), (*p(14, 2), 0, 0, 0)], format="xyseb",
                            dxfattribs={"layer": "A_Treppen"})
    pl.closed = False
    msp.add_linear_dim(base=p(0, -2), p1=p(0, 0), p2=p(20, 0), dxfattribs={"layer": "Bemaßung"}).render()
    msp.add_text("Nur Text", dxfattribs={"layer": "SWP-Text", "insert": p(1, 1)})

    if mit_xref:
        xr = doc.blocks.new("Vorababgabe_Test")
        xr.block.dxf.flags = xr.block.dxf.flags | const.BLK_XREF
        xr.block.dxf.xref_path = "Vorababgabe_Test.dwg"
        msp.add_blockref("Vorababgabe_Test", (0, 0))
    doc.saveas(pfad)


@pytest.fixture
def daten(tmp_path, monkeypatch):
    monkeypatch.setenv("GN_DATEN", str(tmp_path / "data"))
    monkeypatch.setenv("GN_VERTRAUTE_IPS", "testclient")
    monkeypatch.delenv("GN_DEV", raising=False)
    monkeypatch.delenv("GN_BEARBEITER", raising=False)
    monkeypatch.delenv("GN_QR_BASIS_URL", raising=False)
    for k in ("GN_EM_URL", "GN_EM_BENUTZER", "GN_EM_PASSWORT"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("GN_DWG2DXF", str(tmp_path / "gibt-es-nicht"))
    return tmp_path


@pytest.fixture
def client(daten):
    from app.main import app

    with TestClient(app, headers={
        "X-Remote-User-Id": "u1", "X-Remote-User-Name": "rico", "X-Remote-User-Display-Name": "Rico",
        "X-Ingress-Path": "/api/hassio_ingress/abc",
    }) as c:
        yield c


@pytest.fixture
def test_dxf(tmp_path):
    pfad = tmp_path / "eg.dxf"
    baue_test_dxf(pfad)
    return pfad


def warte_auf_plan(client, pid: int, sekunden: float = 60) -> dict:
    ende = time.time() + sekunden
    while time.time() < ende:
        plan = client.get(f"/api/plaene/{pid}").json()
        if plan["status"] in ("fertig", "fehler"):
            return plan
        time.sleep(0.2)
    raise AssertionError("Plan wurde nicht fertig")
