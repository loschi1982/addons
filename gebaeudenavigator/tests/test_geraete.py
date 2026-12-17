"""Elektrogeräte aus TGA-Plänen: lesen, als Plan-Objekte speichern, Stromkreis ↔ Verteiler.

Nur synthetische Pläne und Bezeichnungen."""

import time

import ezdxf
import pytest

from app.cad.geraete import anzeige_name, lese_geraete, stromkreise, verteiler_von

from conftest import UTM_X, UTM_Y, baue_test_dxf, warte_auf_plan


def test_namen_und_stromkreise():
    assert anzeige_name("Inst_SD_2fach", "kg444") == "Steckdose 2-fach"
    assert anzeige_name("Inst_CEE-SD", "kg444") == "CEE-Steckdose"
    assert anzeige_name("Inst_230V_Anschluss", "kg444") == "230 V Anschluss"
    assert anzeige_name("Inst_BM_Automatik", "kg444") == "Bewegungsmelder Automatik"
    assert anzeige_name("SiBel_separat", "kg445s") == "Sicherheitsleuchte separat"
    assert anzeige_name("L42", "kg445") == "Leuchte L42"
    assert anzeige_name("Bel_Einbaudownlight X1", "kg445") == "Einbaudownlight X1"
    # Gebäudeautomation: Kurzformen, Maße, Funktionserhalt aus dem Layer, anonyme Blöcke
    assert anzeige_name("Temp-F", "kg480feld", "H_480_Feldgeraete") == "Temperaturfühler"
    assert anzeige_name("T-Feuchte-F", "kg480feld") == "Temperatur-/Feuchtefühler"
    assert anzeige_name("T-LQ-Fühler", "kg480feld") == "Temperatur-/Luftqualitätsfühler"
    assert anzeige_name("Rep-Schalter", "kg480feld") == "Reparaturschalter"
    assert anzeige_name("EZR 2", "kg480ezr") == "Einzelraumregler 2"
    assert anzeige_name("SS-ERR_125x375", "kg480ezr") == "Schaltschrank ERR 125 × 375"
    assert anzeige_name("SS 800x400", "kg480ss", "K_480_Schaltschrank_E90") == "Schaltschrank 800 × 400 (E90)"
    assert anzeige_name("SS 800x400 1tür_re", "kg480ss", "K_480_Schaltschrank_E0") == "Schaltschrank 800 × 400 1-türig rechts"
    assert anzeige_name("A$C42EF401B", "kg480ss", "K_480_Schaltschrank_E0") == "Schaltschrank"
    assert anzeige_name("*U12", "kg445") == "Leuchte" and anzeige_name("*U7", "kg444") == "Gerät"
    assert anzeige_name("SS 2", "kg444") == "SS 2"                 # GA-Kurzformen nur auf GA-Ebenen
    assert stromkreise({"SKN2": "00-x1a-8", "SKN1": " 00-X1A-7 ", "SKN3": "---", "SKN4": "00-X1A-7"}) == ["00-X1A-7", "00-X1A-8"]
    assert verteiler_von("00-X1A-7") == "00-X1A"
    assert verteiler_von("U1-X2A-21+2") == "U1-X2A"
    assert verteiler_von("EG-X1B-3.1") == "EG-X1B"
    assert verteiler_von("UG-X3A-7") == "UG-X3A"
    assert verteiler_von("00-X1A-UV-3") == "00-X1A"
    assert verteiler_von("Reserve[00-X1A") == "" and verteiler_von("230V") == ""


def baue_elt(pfad, geraete=(), mit_aks=True) -> None:
    """Grundriss wie ``baue_test_dxf`` (m) plus Geräteblöcke ``(x, y, layer, block, {tag: text})``."""
    baue_test_dxf(pfad, mit_xref=False)
    doc = ezdxf.readfile(pfad)
    msp = doc.modelspace()
    for x, y, layer, block, attribute in geraete:
        if block not in doc.blocks:
            blk = doc.blocks.new(block)
            blk.add_circle((0, 0), 0.2)
            for i, tag in enumerate(("SKN1", "SKN2", "BEREICH", "LEUCHTE-NR")):
                blk.add_attdef(tag, (0, -0.3 * (i + 1)), dxfattribs={"height": 0.1})
        ref = msp.add_blockref(block, (UTM_X + x, UTM_Y + y), dxfattribs={"layer": layer})
        if attribute:
            ref.add_auto_attribs(attribute)
    if mit_aks:   # AKS-Kennzeichnung auf einer KG-Ebene ist kein Gerät (wird über den AKS-Import Bauteil)
        blk = doc.blocks.new("AKS")
        blk.add_attdef("ANL", (0, 0)); blk.add_attdef("AN", (0, -0.2))
        msp.add_blockref("AKS", (UTM_X + 9, UTM_Y + 9), dxfattribs={"layer": "H_444_INSTALLATIONSGERAETE"}).add_auto_attribs(
            {"ANL": "NSA", "AN": "001"})
    doc.saveas(pfad)


_GERAETE = [
    (2, 3, "H_445_BELEUCHTUNG", "Bel_Downlight", {"SKN1": "00-X1A-7", "BEREICH": "Allgemein", "LEUCHTE-NR": "L1"}),
    (4, 3, "H_445_BELEUCHTUNG", "Bel_Downlight", {"SKN1": "00-X1A-7"}),
    (6, 3, "H_444_INSTALLATIONSGERAETE", "Inst_SD_1fach", {"SKN1": "00-X1A-12", "SKN2": "00-Y1A-1"}),
    (8, 3, "H_445_BELEUCHTUNG", "L42", {}),                         # ohne Attribute, ohne Stromkreis
    (5, 5, "A_Wände_Schraffur", "Inst_SD_1fach", {"SKN1": "00-X1A-13"}),   # keine KG-Ebene → kein Gerät
]


def test_lese_geraete(tmp_path):
    pfad = tmp_path / "elt.dxf"
    baue_elt(pfad, _GERAETE)
    g = lese_geraete(ezdxf.readfile(pfad).modelspace())
    assert len(g) == 4
    assert [x["block"] for x in g] == ["Bel_Downlight", "Bel_Downlight", "Inst_SD_1fach", "L42"]
    assert g[0]["a"] == {"SKN1": "00-X1A-7", "BEREICH": "Allgemein", "LEUCHTE-NR": "L1"}
    assert g[3]["a"] == {} and g[0]["x"] == round(UTM_X + 2, 4)


# --- API ------------------------------------------------------------------------

def _plan(client, gid, pfad, art):
    with open(pfad, "rb") as f:
        r = client.post("/api/plaene", data={"geschoss_id": gid, "art": art}, files={"datei": (pfad.name, f)})
    assert r.status_code == 202, r.text
    plan = warte_auf_plan(client, r.json()["id"])
    assert plan["status"] == "fertig", plan
    return plan


@pytest.fixture
def haus(client, test_dxf, tmp_path):
    eg = client.post("/api/geschosse", json={"gebaeude_id": 1, "name": "EG", "kurz": "EG", "hoehe_m": 0,
                                             "geschosshoehe_m": 4.0}).json()["id"]
    _plan(client, eg, test_dxf, "architektur")
    pfad = tmp_path / "elt.dxf"
    baue_elt(pfad, _GERAETE)
    plan = _plan(client, eg, pfad, "tga-elt")
    typ = next(t["id"] for t in client.get("/api/typen").json() if t["schluessel"] == "uv")
    r = client.post("/api/bauteile", json={"name": "UV X1A", "typ_id": typ, "geschoss_id": eg, "x": 0, "y": 0,
                                           "z": 1.0, "zugang": "frei", "felder": {"Verteiler": "00-X1A-UV"}})
    assert r.status_code == 201, r.text
    geb = next(g for g in client.get("/api/gebaeude").json() if g["id"] == 1)
    return {"eg": eg, "plan": plan, "uv": r.json()["id"], "ox": geb["origin_x"], "oy": geb["origin_y"], "pfad": pfad}


def _liste(client, gid):
    d = client.get("/api/geraete", params={"geschoss_id": gid}).json()
    return [dict(zip(d["spalten"], z)) for z in d["geraete"]]


def test_geraete_im_plan_und_karte(client, haus):
    assert client.get(f"/api/plaene/{haus['plan']['id']}").json()["meta"]["geraete"] == 4
    g = _liste(client, haus["eg"])
    assert len(g) == 4 and {x["ebene"] for x in g} == {"kg444", "kg445"}
    licht = next(x for x in g if x["stromkreis"] == "00-X1A-7")
    assert licht["x"] == pytest.approx(UTM_X + 2 - haus["ox"]) and licht["y"] == pytest.approx(UTM_Y + 3 - haus["oy"])
    assert licht["z"] is None and licht["name"] == "Downlight"
    geschoss = next(x for x in client.get("/api/szene", params={"gebaeude_id": 1}).json()["geschosse"] if x["id"] == haus["eg"])
    assert geschoss["geraete"]["n"] == 4

    d = client.get(f"/api/geraete/{licht['id']}").json()
    assert d["attribute"]["LEUCHTE-NR"] == "L1" and d["ebene_name"].startswith("445")
    assert d["stromkreise"] == [{"stromkreis": "00-X1A-7", "verteiler": "00-X1A", "geraete": 2,
                                 "bauteil": {"id": haus["uv"], "kennung": d["stromkreise"][0]["bauteil"]["kennung"],
                                             "name": "UV X1A", "geschoss_id": haus["eg"], "verteiler": "00-X1A-UV"}}]
    sd = next(x for x in g if x["name"] == "Steckdose 1-fach")
    kreise = client.get(f"/api/geraete/{sd['id']}").json()["stromkreise"]
    assert [(k["stromkreis"], k["bauteil"] is not None) for k in kreise] == [("00-X1A-12", True), ("00-Y1A-1", False)]
    assert client.get("/api/geraete/999999").status_code == 404


def test_stromkreis_verteiler_suche(client, haus):
    k = client.get("/api/geraete/stromkreis", params={"gebaeude_id": 1, "stromkreis": "00-x1a-7"}).json()
    assert k["verteiler"] == "00-X1A" and k["bauteil"]["id"] == haus["uv"] and len(k["geraete"]) == 2

    v = client.get(f"/api/geraete/verteiler/{haus['uv']}").json()
    assert v["verteiler"] == ["00-X1A"]
    assert [(s["stromkreis"], s["geraete"]) for s in v["stromkreise"]] == [("00-X1A-7", 2), ("00-X1A-12", 1)]
    assert v["stromkreise"][0]["arten"] == [["Downlight", 2]] and len(v["geraete"]) == 3
    assert v["anzahl"] == 3 and v["abgeschnitten"] is False

    erg = client.get("/api/suche", params={"q": "00-X1A", "gebaeude_id": 1}).json()
    assert [s["stromkreis"] for s in erg["stromkreise"]] == ["00-X1A-7", "00-X1A-12"]
    assert client.get("/api/suche", params={"q": "Downlight", "gebaeude_id": 1}).json()["stromkreise"] == []


def test_layer_aus_aktivierung_loeschen(client, haus, tmp_path):
    pid = haus["plan"]["id"]
    r = client.patch(f"/api/plaene/{pid}", json={"layer_config": {"H_444_INSTALLATIONSGERAETE": "aus"}})
    assert r.status_code == 200, r.text
    assert {x["ebene"] for x in _liste(client, haus["eg"])} == {"kg445"}

    # zweiter Starkstromplan desselben Geschosses wird aktiv → nur noch seine Geräte
    pfad = tmp_path / "elt2.dxf"
    baue_elt(pfad, _GERAETE[:1], mit_aks=False)
    zweiter = _plan(client, haus["eg"], pfad, "tga-elt")
    assert len(_liste(client, haus["eg"])) == 3                  # der erste bleibt aktiv
    assert client.patch(f"/api/plaene/{zweiter['id']}", json={"aktiv": True}).status_code == 200
    assert len(_liste(client, haus["eg"])) == 1
    assert client.delete(f"/api/plaene/{zweiter['id']}").status_code == 200
    assert _liste(client, haus["eg"]) == []


def test_geraet_als_bauteil_mit_zuleitung(client, haus):
    from app import stromanschluss
    from app.db import verbindung
    typ = next(t["id"] for t in client.get("/api/typen").json() if t["schluessel"] != "uv")
    licht = next(x for x in _liste(client, haus["eg"]) if x["stromkreis"] == "00-X1A-7")
    r = client.post("/api/bauteile", json={"name": "Downlight", "typ_id": typ, "geschoss_id": haus["eg"],
                                           "x": licht["x"], "y": licht["y"], "z": 1.0, "zugang": "frei",
                                           "felder": {"Stromkreis": "00-X1A-7"}})
    assert r.status_code == 201, r.text
    bt = r.json()["id"]
    d = client.get(f"/api/geraete/{licht['id']}").json()
    assert d["bauteil"]["id"] == bt
    assert client.get("/api/geraete/stromkreis", params={"gebaeude_id": 1, "stromkreis": "00-X1A-7"}).json()["bauteile"] == [bt]
    with verbindung() as conn:
        paare = stromanschluss.verknuepfungen(conn, 1)
    assert paare[(haus["uv"], bt)] == "Stromkreis 00-X1A-7 laut Plan"


def test_geraete_an_der_decke(client, haus, tmp_path):
    """Leuchten (KG 445) bekommen die Deckenhöhe aus dem Deckenspiegel, Steckdosen nicht."""
    from test_hoehen import baue_deckenspiegel
    pfad = tmp_path / "ds.dxf"
    baue_deckenspiegel(pfad, [(3, 3, {"UKAD": 13.40, "OKFF": 10.40})], [])
    _plan(client, haus["eg"], pfad, "deckenspiegel")
    for _ in range(100):                                     # Ansichten werden im Hintergrund neu gebaut
        g = {x["name"]: x for x in _liste(client, haus["eg"])}
        if g["Downlight"]["z"] is not None:
            break
        time.sleep(0.1)
    assert g["Downlight"]["z"] == pytest.approx(2.95) and g["Leuchte L42"]["z"] == pytest.approx(2.95)
    assert g["Steckdose 1-fach"]["z"] is None
