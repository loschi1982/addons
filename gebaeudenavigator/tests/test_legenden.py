"""Legenden: DWG/DXF → SVG-Bild je Gebäude und Gewerk (synthetische Zeichnung)."""

import gzip
import time

import ezdxf
import pytest


def _legende_dxf(pfad, papier: bool = False) -> None:
    doc = ezdxf.new("R2010")
    doc.layers.add("Symbole", color=2)
    ziel = doc.paperspace() if papier else doc.modelspace()
    ziel.add_line((0, 0), (10, 0), dxfattribs={"layer": "Symbole"})
    ziel.add_circle((5, 5), 2, dxfattribs={"layer": "Symbole", "lineweight": 50})
    ziel.add_text("Steckdose", height=1.5, dxfattribs={"insert": (14, 4)})
    ziel.add_mtext("Leuchte\\Pmit Notlicht", dxfattribs={"insert": (14, 12), "char_height": 1.2})
    doc.saveas(pfad)


def _warte(client, lid: int, sekunden: float = 60) -> dict:
    ende = time.time() + sekunden
    while time.time() < ende:
        d = client.get(f"/api/legenden/{lid}").json()
        if d["status"] in ("fertig", "fehler"):
            return d
        time.sleep(0.2)
    raise AssertionError("Legende wurde nicht fertig")


def _gebaeude(client) -> int:
    return client.get("/api/gebaeude").json()[0]["id"]


def _hochladen(client, pfad, gewerke="elt,fm", titel="Legende Starkstrom"):
    with open(pfad, "rb") as fh:
        return client.post("/api/legenden", data={"gebaeude_id": _gebaeude(client), "titel": titel, "gewerke": gewerke},
                           files={"datei": ("legende.dxf", fh, "application/octet-stream")})


def test_svg_mit_festen_strichen(tmp_path):
    from app.cad.legende import feste_striche, verarbeite
    pfad = tmp_path / "leg.dxf"
    _legende_dxf(pfad)
    erg = verarbeite(pfad, tmp_path / "aus", None)
    assert erg["ok"] and erg["breite"] > 0 and erg["hoehe"] > 0
    svg = gzip.decompress((tmp_path / "aus" / "legende.svg.gz").read_bytes()).decode()
    assert svg.lstrip().startswith("<?xml") and "<svg" in svg
    assert "<script" not in svg and "vector-effect: non-scaling-stroke" in svg
    assert 'fill="#000000"' in svg or "#000000" in svg          # schwarzer Hintergrund wie im CAD
    # Strichbreiten: dünnste = 1 px, dickere höchstens 4 px
    t = feste_striche('<style>.A {stroke-width: 20;}</style><style>.B {stroke-width: 200;}</style><style>.C {stroke-width: 50;}</style>')
    assert "stroke-width: 1.0px" in t and "stroke-width: 4.0px" in t and "stroke-width: 2.5px" in t


def test_selbsttest():
    from app.cad.legende import main
    assert main(["x", "--selbsttest"]) == 0


def test_legende_im_papierbereich(tmp_path):
    from app.cad.legende import verarbeite
    pfad = tmp_path / "leg.dxf"
    _legende_dxf(pfad, papier=True)
    assert verarbeite(pfad, tmp_path / "aus", None)["ok"]


def test_leere_zeichnung(tmp_path):
    from app.cad.legende import main
    pfad = tmp_path / "leer.dxf"
    ezdxf.new().saveas(pfad)
    assert main(["x", str(pfad), str(tmp_path / "aus")]) == 1


def test_legende_hochladen_anzeigen_loeschen(client, tmp_path):
    pfad = tmp_path / "leg.dxf"
    _legende_dxf(pfad)
    r = _hochladen(client, pfad)
    assert r.status_code == 202, r.text
    lid = r.json()["id"]
    d = _warte(client, lid)
    assert d["status"] == "fertig", d["fehlertext"]
    assert d["gewerke"] == ["elt", "fm"] and d["stand"] and d["meta"]["breite"] > 0
    # Bild: gepackt, als Download (nie als Dokument im HA-Ursprung)
    b = client.get(f"/api/legenden/{lid}/bild")
    assert b.status_code == 200 and b.headers["content-type"] == "application/octet-stream"
    assert b.headers["content-disposition"] == "attachment" and b.content[:2] == b"\x1f\x8b"
    # Szene: nur fertige Legenden des Gebäudes
    szene = client.get(f"/api/szene?gebaeude_id={_gebaeude(client)}").json()
    assert [(x["id"], x["gewerke"]) for x in szene["legenden"]] == [(lid, ["elt", "fm"])]
    # Ändern
    assert client.patch(f"/api/legenden/{lid}", json={"titel": "Elektro", "gewerke": ["elt"]}).json()["gewerke"] == ["elt"]
    assert client.patch(f"/api/legenden/{lid}", json={"gewerke": ["strom"]}).status_code == 422
    # Neu umwandeln, löschen
    assert client.post(f"/api/legenden/{lid}/konvertieren").status_code == 202
    assert _warte(client, lid)["status"] == "fertig"
    assert client.delete(f"/api/legenden/{lid}").status_code == 200
    assert client.get(f"/api/legenden/{lid}/bild").status_code == 404
    assert client.get(f"/api/legenden?gebaeude_id={_gebaeude(client)}").json() == []


@pytest.mark.parametrize("gewerke, name, inhalt, code", [
    ("elt,gibtsnicht", "leg.dxf", None, 422),
    ("elt", "leg.pdf", b"%PDF-1.4", 415),
    ("elt", "leg.dwg", b"keine dwg", 415),
])
def test_legende_abgewiesen(client, tmp_path, gewerke, name, inhalt, code):
    pfad = tmp_path / name
    if inhalt is None:
        _legende_dxf(pfad)
    else:
        pfad.write_bytes(inhalt)
    with open(pfad, "rb") as fh:
        r = client.post("/api/legenden", data={"gebaeude_id": _gebaeude(client), "titel": "x", "gewerke": gewerke},
                        files={"datei": (name, fh, "application/octet-stream")})
    assert r.status_code == code


def test_dwg_ohne_konverter(client, tmp_path):
    pfad = tmp_path / "leg.dwg"
    pfad.write_bytes(b"AC1032" + b"\0" * 100)
    with open(pfad, "rb") as fh:
        r = client.post("/api/legenden", data={"gebaeude_id": _gebaeude(client), "titel": "x", "gewerke": "elt"},
                        files={"datei": ("leg.dwg", fh, "application/octet-stream")})
    d = _warte(client, r.json()["id"])
    assert d["status"] == "fehler" and d["fehlertext"]
    assert client.get(f"/api/szene?gebaeude_id={_gebaeude(client)}").json()["legenden"] == []


def test_ohne_bearbeiterrecht(client, tmp_path, monkeypatch):
    monkeypatch.setenv("GN_BEARBEITER", "jemand-anderes")
    pfad = tmp_path / "leg.dxf"
    _legende_dxf(pfad)
    assert _hochladen(client, pfad).status_code == 403
