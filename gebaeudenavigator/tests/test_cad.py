"""Tests der CAD-Pipeline mit synthetischen DXF-Dateien."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import numpy as np
import pytest

from app.cad.dxf_lesen import (
    lese_dxf, raeume_zusammenfassen, raum_aus_attributen, robuste_ausdehnung, schaetze_einheit,
    tuer_aus_attributen,
)
from app.cad.geometrie_format import (
    Transformation, baue_ansicht, bereinige_segmente, lade_meta, lese_ansicht, speichere_roh, ursprung_vorschlag,
)
from app.cad.layer_vorschlag import schlage_vor
from app.cad.worker import verarbeite
from conftest import UTM_X, UTM_Y, baue_test_dxf


def _flaeche(tri: np.ndarray) -> float:
    return float(np.sum(0.5 * np.abs(
        (tri[:, 2] - tri[:, 0]) * (tri[:, 5] - tri[:, 1]) - (tri[:, 4] - tri[:, 0]) * (tri[:, 3] - tri[:, 1])
    )))


def test_schraffur_mit_loch_wird_trianguliert(test_dxf):
    erg = lese_dxf(str(test_dxf))
    wand = erg.layer["A_Wände_Schraffur"]
    assert _flaeche(wand.tri_array()) == pytest.approx(20 * 10 - 19 * 9, rel=1e-6)
    # Umrandung beider Ringe als Segmente
    assert len(wand.seg_array()) == 8


def test_block_inhalt_auf_layer_0_erbt_layer_und_lage(test_dxf):
    erg = lese_dxf(str(test_dxf))
    assert "0" not in erg.layer or not len(erg.layer["0"].seg_array())
    seg = erg.layer["A_Türen"].seg_array()
    assert seg.shape == (1, 4)
    x1, y1, x2, y2 = seg[0]
    # TUER (1 m in x) um 90° gedreht -> verläuft in y, Einfügepunkt (3, 2)
    assert (x1 - UTM_X, y1 - UTM_Y) == pytest.approx((3, 2), abs=1e-6)
    assert (x2 - UTM_X, y2 - UTM_Y) == pytest.approx((3, 3), abs=1e-6)


def test_raumstempel_warnungen_und_bemassung(test_dxf):
    erg = lese_dxf(str(test_dxf))
    r = erg.raeume[0]
    assert (r["nummer"], r["name"]) == ("EG-101", "Heizungsraum")
    assert (r["x"] - UTM_X, r["y"] - UTM_Y) == pytest.approx((4, 4))
    assert any("Vorababgabe_Test" in w for w in erg.warnungen)
    assert not len(erg.layer["Bemaßung"].seg_array())   # Bemaßung wird nicht gezeichnet
    assert erg.layer["Bemaßung"].anzahl["DIMENSION"] == 1


@pytest.mark.parametrize("mm", [False, True])
def test_raumstempel_und_tueren_aus_losen_texten(tmp_path, mm):
    pfad = tmp_path / "plan.dxf"
    baue_test_dxf(pfad, einheit_mm=mm)
    erg = lese_dxf(str(pfad))
    f = 1000.0 if mm else 1.0
    nach_nummer = {r["nummer"]: r for r in erg.raeume}
    assert set(nach_nummer) == {"EG-101", "EG-102"}
    r = nach_nummer["EG-102"]
    assert (r["name"], r["flaeche"]) == ("Technik Lüftung", 12.5)
    assert (r["x"] / f - UTM_X, r["y"] / f - UTM_Y) == pytest.approx((15, 6))
    assert [t["nummer"] for t in erg.tueren] == ["T-EG-102.1"]
    assert (erg.tueren[0]["x"] / f - UTM_X, erg.tueren[0]["y"] / f - UTM_Y) == pytest.approx((14, 0.5))


def test_fremde_raumstempel_nur_bei_klarer_mehrheit():
    from app.cad.dxf_lesen import raeume_aus_texten

    def t(text, x, y=0.0):
        return {"layer": "SWP-Raumstempel", "x": x, "y": y, "text": text, "h": 0.1}

    viele = [t(f"1.OG-{100 + i}", i * 5) for i in range(20)] + [t("UG-310", 200)]
    raeume, fremd = raeume_aus_texten(viele)
    assert fremd == ["UG-310"] and len(raeume) == 20
    # Wenige Stempel: nichts verwerfen (keine sichere Mehrheit)
    raeume, fremd = raeume_aus_texten([t("EG-1", 0), t("UG-2", 10)])
    assert fremd == [] and len(raeume) == 2
    # Muster: Punkt im Kürzel, Unterraum, Buchstabe; Türnummer ist kein Raum
    raeume, _ = raeume_aus_texten([t("3.OG-302", 0), t("EG-308.1", 5), t("UG-106A", 10), t("T-EG-321.1", 15)])
    assert [r["nummer"] for r in raeume] == ["3.OG-302", "EG-308.1", "UG-106A"]


def test_bogen_wird_abgeflacht(test_dxf):
    seg = lese_dxf(str(test_dxf)).layer["A_Treppen"].seg_array()
    assert len(seg) > 8   # Halbkreis -> viele Stücke
    # Bulge 1 = Halbkreis über 2 m -> Radius 1 m um (13, 2)
    pts = np.concatenate([seg[:, :2], seg[:, 2:]]) - [UTM_X + 13, UTM_Y + 2]
    assert np.allclose(np.hypot(pts[:, 0], pts[:, 1]), 1.0, atol=0.01)


@pytest.mark.parametrize("mm", [False, True])
def test_einheit_und_float32_genauigkeit(tmp_path, mm):
    pfad = tmp_path / "plan.dxf"
    baue_test_dxf(pfad, einheit_mm=mm)
    erg = lese_dxf(str(pfad))
    assert erg.einheit == ("mm" if mm else "m")
    ordner = tmp_path / "roh"
    meta = speichere_roh(erg, ordner)
    t = Transformation(faktor=meta["einheit_faktor"])
    ox, oy = ursprung_vorschlag(meta, t)
    assert (ox, oy) == pytest.approx((UTM_X + 10, UTM_Y + 5), abs=2)
    t = Transformation(faktor=meta["einheit_faktor"], origin_x=ox, origin_y=oy)
    daten, header = baue_ansicht(ordner, meta, {}, t)
    h2, seg, tri = lese_ansicht(daten)
    assert h2 == header
    # Wandlinie x=10 m: nach Ursprung-Abzug Float32-genau auf < 1 mm
    wand = next(g for g in header["gruppen"] if g["layer"] == "Waende")
    assert wand["sn"] == 1        # Dublette und 1-mm-Stück entfernt
    s = seg[wand["s0"]]
    assert abs(s[0] - (UTM_X + 10 - ox)) < 0.001
    assert header["raeume"][0]["nummer"] == "EG-101"
    assert _flaeche(tri.astype(np.float64)) == pytest.approx(29, rel=1e-4)


def test_einheit_kopf_falsch_wird_korrigiert():
    # Elbphilharmonie-Fall: Kopf sagt mm, Plan ist 108 Einheiten breit -> m
    name, faktor, hinweis = schaetze_einheit(4, 108)
    assert (name, faktor) == ("m", 1.0)
    assert "unplausibel" in hinweis
    assert schaetze_einheit(6, 101)[:2] == ("m", 1.0)
    assert schaetze_einheit(0, 15000)[:2] == ("cm", 0.01)
    assert schaetze_einheit(0, 120000)[:2] == ("mm", 0.001)


def test_bereinige_segmente_entfernt_umgedrehte_dubletten():
    seg = np.array([[0, 0, 1, 0], [1, 0, 0, 0], [0, 0, 0.0004, 0]], dtype=float)
    assert bereinige_segmente(seg).tolist() == [[0, 0, 1, 0]]


def test_raumstempel_attribute():
    def raum(att, block=""):
        r = raum_aus_attributen(att, block)
        return r and (r["nummer"], r["name"], r["flaeche"])

    assert raum({"RAUM:RAUMNUMMER": "A-02-50", "RAUM:RAUMBEZEICHNUNG1": "Treppe 10"}) == ("A-02-50", "Treppe 10", None)
    assert raum({"ROOM_NUMBER": "EG-312", "ROOM_NAME": "Büro"}) == ("EG-312", "Büro", None)
    assert raum({"TUERNR": "T-1"}) is None
    # Elbphilharmonie: Bezeichnung in zwei Zeilen, Nettofläche mit Einheit, Flächenart ist keine Fläche
    assert raum({"RAUM:RAUMBEZEICHNUNG2": "01B", "RAUM:RAUMBEZEICHNUNG1": "Treppe", "RAUM:RAUMNUMMER": "A-07-61b",
                 "RAUM:DIN-FLAECHENART": "9.2", "RAUM:NETTOFLMITM2": "11,08 m²", "RAUM:PERIMETERMITM": "18,32 m"},
                "Raumstempel-100-2") == ("A-07-61b", "Treppe 01B", 11.08)
    # nur Nummer: Raumstempel nur, wenn der Block so heißt
    assert raum({"RAUM:RAUMNUMMER": "A-07-49", "RAUM:MAT_BODEN": "290"}, "Raumstempel-Mat") == ("A-07-49", "", None)
    assert raum({"WANDQ:BAUTEIL": "W117", "WANDQ:RAUMNUMMER": "A-07-05c", "WANDQ:MANUELL": ""}, "wq_ab_1n") is None
    # Türstempel tragen auch die Raumnummer -> Tür, kein Raum
    tuer = {"TUER:BRANDSCHUTZ": "EI30 CS", "TUER:RAUMTUERNUMMER": "A-07-59a-01", "TUER:RAUMNUMMER": "A-07-59a"}
    assert raum(tuer, "Tuerstmp") is None
    assert tuer_aus_attributen(tuer) == "A-07-59a-01"
    assert tuer_aus_attributen({"TÜRNUMMER": "F-07-01"}) == "F-07-01"
    assert tuer_aus_attributen({"RAUM:RAUMNUMMER": "A-07-49"}) is None


def test_raeume_zusammenfassen_bevorzugt_stempel_mit_namen():
    raeume = raeume_zusammenfassen([
        {"nummer": "A-07-49", "name": "", "flaeche": None, "x": 1, "y": 1},
        {"nummer": "A-07-49", "name": "Büro", "flaeche": None, "x": 2, "y": 2},
        {"nummer": "A-07-50", "name": "Flur", "flaeche": None, "x": 3, "y": 3},
        {"nummer": "A-07-50", "name": "", "flaeche": 12.5, "x": 4, "y": 4},
    ])
    assert [(r["nummer"], r["name"], r["flaeche"], r["x"]) for r in raeume] == [
        ("A-07-49", "Büro", None, 2), ("A-07-50", "Flur", 12.5, 3)]


def test_ausdehnung_und_einheit_aus_waenden(tmp_path):
    """Kopf sagt mm, gezeichnet in m, Lageplan 500 m daneben: Wände bestimmen Ausdehnung und Einheit."""
    import ezdxf

    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for i in range(80):   # Wandzug 80 × 40 m aus vielen Stücken
        msp.add_line((i, 0), (i + 1, 0), dxfattribs={"layer": "A-WA-CONC"})
        msp.add_line((i, 40), (i + 1, 40), dxfattribs={"layer": "A-WA-CONC"})
    for i in range(400):  # viel Streuinhalt weit weg
        msp.add_line((500 + i, 300), (501 + i, 301), dxfattribs={"layer": "S-BUILDINGS"})
    for i in range(12):   # dichtes Wanddetail 150 m unter dem Grundriss (mehr als 0,5 % der Wandpunkte)
        msp.add_line((-60, -150 + i * 0.2), (-58, -150 + i * 0.2), dxfattribs={"layer": "A-WA-CONC"})
    stempel = doc.blocks.new("Raumstempel-100-1")
    for i, tag in enumerate(("RAUM:RAUMNUMMER", "RAUM:RAUMBEZEICHNUNG1", "RAUM:NETTOFLMITM2")):
        stempel.add_attdef(tag, (0, -i))
    ref = msp.add_blockref("Raumstempel-100-1", (10, 10), dxfattribs={"layer": "L-TEXT"})
    ref.add_auto_attribs({"RAUM:RAUMNUMMER": "A-07-11", "RAUM:RAUMBEZEICHNUNG1": "Büro", "RAUM:NETTOFLMITM2": "28,55 m²"})
    msp.add_blockref("Raumstempel-100-1", (12, 10)).add_auto_attribs({"RAUM:RAUMNUMMER": "A-07-11"})
    tuer = doc.blocks.new("Tuerstmp")
    tuer.add_attdef("TUER:RAUMTUERNUMMER", (0, 0))
    tuer.add_attdef("TUER:RAUMNUMMER", (0, -1))
    msp.add_blockref("Tuerstmp", (20, 1), dxfattribs={"layer": "l-text-door"}).add_auto_attribs(
        {"TUER:RAUMTUERNUMMER": "A-07-11-01", "TUER:RAUMNUMMER": "A-07-11"})
    pfad = tmp_path / "eph.dxf"
    doc.saveas(pfad)

    erg = lese_dxf(str(pfad))
    assert erg.einheit == "m"
    assert erg.bbox == pytest.approx((0, 0, 80, 40), abs=1)
    assert [(r["nummer"], r["name"], r["flaeche"], r["x"]) for r in erg.raeume] == [("A-07-11", "Büro", 28.55, 10)]
    assert [(t["nummer"], t["x"], t["y"]) for t in erg.tueren] == [("A-07-11-01", 20, 1)]
    meta = speichere_roh(erg, tmp_path / "roh")
    _, header = baue_ansicht(tmp_path / "roh", meta, {}, Transformation())
    assert header["bbox"] == pytest.approx([0, 0, 80, 40], abs=1)


def test_flaechenschraffur_auf_wandlayer_fuellt_keine_wand(tmp_path):
    import ezdxf

    doc = ezdxf.new("R2018")
    msp = doc.modelspace()
    wand = msp.add_hatch(dxfattribs={"layer": "l-hatch-wa-plast"})
    wand.paths.add_polyline_path([(0, 0), (20, 0), (20, 10), (0, 10)], is_closed=True)       # Wandzug 0,5 m
    wand.paths.add_polyline_path([(0.5, 0.5), (19.5, 0.5), (19.5, 9.5), (0.5, 9.5)], is_closed=True)
    flaeche = msp.add_hatch(dxfattribs={"layer": "l-hatch-wa-plast"})
    flaeche.paths.add_polyline_path([(30, 0), (60, 0), (60, 30), (30, 30)], is_closed=True)  # 900 m² voll
    pfad = tmp_path / "plan.dxf"
    doc.saveas(pfad)
    erg = lese_dxf(str(pfad))
    assert sorted(np.unique(erg.layer["l-hatch-wa-plast"].dicke_array()).round(2)) == [0.5, 15.0]
    meta = speichere_roh(erg, tmp_path / "roh")
    _, h_wand, tri_wand = lese_ansicht(baue_ansicht(tmp_path / "roh", meta, {}, Transformation())[0])
    _, h_linie, tri_linie = lese_ansicht(baue_ansicht(tmp_path / "roh", meta, {"l-hatch-wa-plast": "linie"}, Transformation())[0])
    assert _flaeche(tri_wand.astype(np.float64)) == pytest.approx(200 - 19 * 9, rel=1e-4)   # nur der Wandzug
    assert _flaeche(tri_linie.astype(np.float64)) == pytest.approx(29 + 900, rel=1e-4)      # als Linie alles


def test_robuste_ausdehnung_behaelt_abgesetzten_gebaeudeteil():
    def linien(x0, y0, x1, y1, n):
        xs = np.linspace(x0, x1, n)
        return np.column_stack([xs, np.full(n, y0), xs, np.full(n, y1)])

    haupt = linien(0, 0, 50, 45, 400)
    anbau = linien(66, 15, 71, 35, 20)       # 15 m daneben, wenige Wände (LH-Untergeschoss)
    weit = linien(-60, -150, -58, -148, 30)  # weit abgesetzt, dicht (> 0,5 % der Punkte)
    for seg in (np.concatenate([haupt, anbau]), np.concatenate([haupt, anbau, weit])):
        x0, y0, x1, y1 = robuste_ausdehnung(seg)
        assert (x0, y0, y1) == pytest.approx((0, 0, 45), abs=0.5)
        assert 69 < x1 <= 71                 # Anbau gehört dazu, Wanddetail nicht


@pytest.mark.parametrize("name, erwartet", [
    ("A_Wände_Schraffur", "wand"), ("Waende", "wand"), ("A_Türen", "linie"), ("SWP-Schächte", "linie"),
    ("SWP-Reviöffnungen", "linie"), ("A_Einbaumöbel", "detail"), ("SWP-Achsen", "detail"),
    ("SWP-Raumstempel", "aus"), ("SWP-Text", "aus"), ("Bemaßung", "aus"), ("SWP-Neu", "aus"),
    ("LAE20_201203_Dachaufsicht Plankopf_1_0", "aus"), ("H-HELP", "aus"), ("Technik", "linie"),
    # Elbphilharmonie
    ("A-WA-CONC", "wand"), ("l-hatch-wa-brick", "wand"), ("A-WA-TILE", "linie"), ("a-wa-insul", "detail"),
    ("l-wall-quality", "aus"), ("f-wall-lighting", "detail"), ("610_Moeblierung", "detail"),
    ("410_Saniobjekte", "detail"), ("A-VIEW-Seats", "detail"), ("A-VIEW", "linie"),
])
def test_layer_vorschlag(name, erwartet):
    assert schlage_vor(name, {"LINE": 5, "HATCH": 1}, hat_flaechen=False) == erwartet


def test_layer_vorschlag_schraffuren():
    assert schlage_vor("l-hatch-wa-conc", {"HATCH": 5}, hat_flaechen=True) == "wand"
    assert schlage_vor("l-hatch-wa-insul", {"HATCH": 5, "LINE": 1}, hat_flaechen=True) == "aus"
    assert schlage_vor("Bodenmarkierung", {"HATCH": 5}, hat_flaechen=True) == "aus"


def test_layer_vorschlag_ausgeschaltet_und_nur_text():
    assert schlage_vor("Waende", {"LINE": 3}, False, {"aus": True, "gefroren": False}) == "aus"
    assert schlage_vor("Beschriftung", {"MTEXT": 3}, False) == "aus"


def test_worker_dxf(tmp_path, test_dxf):
    ergebnis = verarbeite(test_dxf, tmp_path / "out", None)
    assert ergebnis["ok"]
    meta = lade_meta(tmp_path / "out")
    assert {l["name"] for l in meta["layer"]} >= {"A_Wände_Schraffur", "Waende", "A_Türen"}


DWG = os.environ.get("GN_TEST_DWG")
DWG2DXF = os.environ.get("GN_TEST_DWG2DXF") or shutil.which("dwg2dxf")


@pytest.mark.skipif(not (DWG and DWG2DXF), reason="GN_TEST_DWG und dwg2dxf nötig (echter Plan, nicht im Repo)")
def test_echte_dwg(tmp_path):
    ergebnis = verarbeite(Path(DWG), tmp_path / "out", DWG2DXF)
    assert ergebnis["ok"]
    meta = lade_meta(tmp_path / "out")
    assert meta["raeume"], "keine Raumstempel gefunden"
    assert any(l["vorschlag"] == "wand" for l in meta["layer"])


@pytest.mark.skipif(os.name == "nt", reason="Shell-Skript als Ersatz für dwg2dxf")
def test_dwg2dxf_meldungen_nicht_utf8(tmp_path):
    """dwg2dxf schreibt Namen im DWG-Zeichensatz auf stderr – darf die Umwandlung nicht abbrechen."""
    from app.cad.worker import dwg_zu_dxf

    ersatz = tmp_path / "dwg2dxf"
    # printf '\344' = Byte 0xE4 („ä“ in Latin-1); $3 = Zieldatei (-y -o <ziel> <eingabe>)
    ersatz.write_bytes(b"#!/bin/sh\nprintf 'Warnung: Layer Geb\\344ude\\n' >&2\necho 0 > \"$3\"\n")
    ersatz.chmod(0o755)
    ziel = tmp_path / "plan.dxf"
    dwg_zu_dxf(str(ersatz), tmp_path / "plan.dwg", ziel)
    assert ziel.exists()

