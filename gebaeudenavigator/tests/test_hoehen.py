"""Höhen aus Deckenspiegeln: Koten lesen, OKFF-Vorschläge, Plan-Ebenen und Bauteile an der Decke.

Nur synthetische Pläne (absolute Höhen frei erfunden)."""

import time

import ezdxf
import numpy as np
import pytest

from app.cad.geometrie_format import lese_ansicht
from app.cad.koten import aus_block, aus_text, lese_koten
from app.hoehen import an_decke_vorschlag, okff_wahl

from conftest import UTM_X, UTM_Y, baue_test_dxf, warte_auf_plan


# --- Koten lesen ---------------------------------------------------------------

def test_aus_text():
    assert aus_text("UKAD +21.512") == {"ukad": 21.512}
    assert aus_text("+18.73 UKRD.") == {"ukrd": 18.73}
    assert aus_text("VK STB-Decke 30cm / UKRD +24.125") == {"ukrd": 24.125}
    assert aus_text("STB-Decke d=25cm UK +41,20") == {"ukrd": 41.2}
    assert aus_text("OK FF +13.25") == {"okff": 13.25}
    assert aus_text("OKRD +40.00") == {}                       # Rohdecke darüber: nicht übernehmen
    assert aus_text("UKAD 1250.00") == {}                      # kein plausibler Wert
    assert aus_text("Raum mit UK Tisch") == {}


def test_aus_block_zeilen_und_drehung():
    # Zeilen: Bezeichnung links, Wert rechts; Attributnamen sind egal
    zeilen = [("DS", "F90"), ("UKRD", "+13.90"), ("UKAD", "~13.40"), ("LH", "2,95"), ("OKFF", "+10.40"),
              ("OKRD", "+10.23")]
    att = []
    for i, (bez, wert) in enumerate(zeilen):
        att += [(0.0, -i * 0.35, 0.15, bez), (0.6, -i * 0.35, 0.15, wert)]
    assert aus_block((0, 0, 0), att) == {"ukrd": 13.9, "ukad": 13.4, "okff": 10.4, "okrd": 10.23}

    # um 90° gedreht eingefügt: Zeilen liegen dann nebeneinander (x), nicht untereinander
    gedreht = [(100 + (-y), 50 + x, h, t) for x, y, h, t in att]
    assert aus_block((100, 50, 90), gedreht) == {"ukrd": 13.9, "ukad": 13.4, "okff": 10.4, "okrd": 10.23}
    # Wert vor der Bezeichnung in einer Zeile
    assert aus_block((0, 0), [(0, 0, 0.15, "+9.10"), (0.6, 0, 0.15, "UKAD")]) == {"ukad": 9.1}
    assert aus_block((0, 0), [(0, 0, 0.15, "DS"), (0.6, 0, 0.15, "F30")]) is None


def test_okff_wahl():
    # Einzelstücke aus dem Nachbargeschoss: Stimmen ± 5 cm über Blöcke und Texte, Gleichstand → Block
    assert okff_wahl([12.4, 16.5], [16.52, 14.2]) == (16.5, "OKFF-Koten", 2)
    assert okff_wahl([10.4] * 5 + [10.21, 10.25], []) == (10.4, "OKFF-Koten", 5)
    assert okff_wahl([], [13.25, 13.25, 9.1]) == (13.25, "OKFF-Texte", 2)
    assert okff_wahl([], []) == (None, "", 0)


def test_an_decke_vorschlag():
    assert an_decke_vorschlag("Rauchmelder") and an_decke_vorschlag("Leuchte") and an_decke_vorschlag("Bewegungsmelder")
    assert not an_decke_vorschlag("Handfeuermelder") and not an_decke_vorschlag("Druckknopfmelder")
    assert not an_decke_vorschlag("Schieber") and not an_decke_vorschlag("")


# --- synthetischer Deckenspiegel ----------------------------------------------------

_ZEILEN = ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Z7", "Z8")


def baue_deckenspiegel(pfad, bloecke=(), texte=()) -> None:
    """Grundriss wie ``baue_test_dxf`` (m) plus Kotenblöcke ``(x, y, {bez: wert})`` und Texte ``(x, y, text)``."""
    baue_test_dxf(pfad, mit_xref=False)
    doc = ezdxf.readfile(pfad)
    msp = doc.modelspace()
    blk = doc.blocks.new("l-text-mst-hoehenkote")
    for i in range(4):                       # vier Zeilen: Bezeichnung + Wert
        blk.add_attdef(_ZEILEN[2 * i], (0, -i * 0.35), dxfattribs={"height": 0.15})
        blk.add_attdef(_ZEILEN[2 * i + 1], (0.6, -i * 0.35), dxfattribs={"height": 0.15})

    def p(x, y):
        return (UTM_X + x, UTM_Y + y)

    for x, y, werte in bloecke:
        ref = msp.add_blockref("l-text-mst-hoehenkote", p(x, y), dxfattribs={"layer": "l-text-mst"})
        attribute = {}
        for i, (bez, wert) in enumerate(werte.items()):
            attribute[_ZEILEN[2 * i]] = bez
            attribute[_ZEILEN[2 * i + 1]] = f"+{wert:.3f}"
        ref.add_auto_attribs(attribute)
    for x, y, text in texte:
        msp.add_text(text, dxfattribs={"layer": "l-text-mst", "height": 0.2}).set_placement(p(x, y))
    doc.saveas(pfad)


def test_lese_koten(tmp_path):
    pfad = tmp_path / "ds.dxf"
    baue_deckenspiegel(pfad, bloecke=[(3, 3, {"UKAD": 13.40, "UKRD": 13.90, "OKFF": 10.40, "OKRD": 10.23})],
                       texte=[(15, 5, "UKAD +13.20"), (1, 1, "Nur Text")])
    koten = lese_koten(ezdxf.readfile(pfad).modelspace())
    assert len(koten) == 2
    block = next(k for k in koten if k["q"] == "block")
    assert block == {"x": round(UTM_X + 3, 4), "y": round(UTM_Y + 3, 4), "q": "block",
                     "ukad": 13.4, "ukrd": 13.9, "okff": 10.4, "okrd": 10.23}
    assert next(k for k in koten if k["q"] == "text")["ukad"] == 13.2


# --- API ------------------------------------------------------------------------

def _plan(client, gid, pfad, art):
    with open(pfad, "rb") as f:
        r = client.post("/api/plaene", data={"geschoss_id": gid, "art": art}, files={"datei": (pfad.name, f)})
    assert r.status_code == 202, r.text
    plan = warte_auf_plan(client, r.json()["id"])
    assert plan["status"] == "fertig", plan
    return plan


def _geschosse() -> dict:
    from app import db
    with db.verbindung() as conn:
        return {r["kurz"]: dict(r) for r in conn.execute("SELECT * FROM geschosse WHERE gebaeude_id=1")}


def _geschoss(client, kurz, hoehe):
    return client.post("/api/geschosse", json={"gebaeude_id": 1, "name": kurz, "kurz": kurz,
                                               "hoehe_m": hoehe, "geschosshoehe_m": 4.0}).json()["id"]


@pytest.fixture
def haus(client, test_dxf, tmp_path):
    """EG (Kotenblöcke), OG1 (nur Texte), OG2 (nur OKRD), OG3 (ohne Deckenspiegel)."""
    eg, og1, og2, og3 = (_geschoss(client, k, h) for k, h in (("EG", 0), ("OG1", 4), ("OG2", 8), ("OG3", 12)))
    _plan(client, eg, test_dxf, "architektur")         # setzt den Ursprung des Gebäudes
    plaene = {}
    for gid, name, bloecke, texte in (
        (eg, "eg", [(3, 3, {"UKAD": 13.40, "UKRD": 13.90, "OKFF": 10.40, "OKRD": 10.23}),
                    (17, 3, {"UKAD": 14.00, "OKFF": 10.40})], [(30, 5, "UKAD +12.65")]),
        (og1, "og1", [], [(3, 3, "OKFF +14.90"), (3, 4, "UKAD +17.90"), (17, 3, "VK STB / UKRD +19.05")]),
        (og2, "og2", [(3, 3, {"UKRD": 23.45, "OKRD": 19.23})], []),
    ):
        pfad = tmp_path / f"ds_{name}.dxf"
        baue_deckenspiegel(pfad, bloecke, texte)
        plaene[name] = _plan(client, gid, pfad, "deckenspiegel")
    return {"eg": eg, "og1": og1, "og2": og2, "og3": og3, "plaene": plaene}


def test_vorschlaege_und_uebernehmen(client, haus):
    assert all(p["aktiv"] for p in haus["plaene"].values())
    r = client.get("/api/hoehen", params={"gebaeude_id": 1}).json()
    assert r["deckenspiegel"] == 3
    g = {x["kurz"]: x for x in r["geschosse"]}
    assert g["EG"]["okff"] == 10.4 and g["EG"]["quelle"] == "OKFF-Koten" and g["EG"]["anzahl"] == 2
    assert g["EG"]["vorschlag_hoehe_m"] == 0 and g["EG"]["vorschlag_geschosshoehe_m"] == 4.5
    assert g["EG"]["koten"] == 3 and g["EG"]["decken_koten"] == 3 and g["EG"]["decke_median"] == 3.0
    assert g["OG1"]["okff"] == 14.9 and g["OG1"]["quelle"] == "OKFF-Texte"
    assert g["OG1"]["vorschlag_hoehe_m"] == 4.5 and g["OG1"]["vorschlag_geschosshoehe_m"] == 4.5
    # OKRD + Fußbodenaufbau aus dem EG-Block (10,40 − 10,23 = 0,17)
    assert g["OG2"]["okff"] == 19.4 and g["OG2"]["quelle"] == "OKRD + Fußbodenaufbau"
    assert g["OG2"]["vorschlag_hoehe_m"] == 9.0 and g["OG2"]["vorschlag_geschosshoehe_m"] is None
    assert g["OG3"]["okff"] is None and g["OG3"]["vorschlag_hoehe_m"] is None and g["OG3"]["plaene"] == 0

    # erst auf Knopfdruck – vorher unverändert
    geschosse = _geschosse()
    assert geschosse["OG1"]["hoehe_m"] == 4 and geschosse["EG"]["geschosshoehe_m"] == 4
    assert client.post("/api/hoehen/uebernehmen", json={"gebaeude_id": 1, "geschoss_ids": [haus["og1"]]}).json() == {"geschosse": 1}
    geschosse = _geschosse()
    assert geschosse["OG1"]["hoehe_m"] == 4.5 and geschosse["OG1"]["geschosshoehe_m"] == 4.5
    assert geschosse["OG2"]["hoehe_m"] == 8
    assert client.post("/api/hoehen/uebernehmen", json={"gebaeude_id": 1}).json() == {"geschosse": 3}
    geschosse = _geschosse()
    assert geschosse["OG2"]["hoehe_m"] == 9.0 and geschosse["OG2"]["geschosshoehe_m"] == 4.0   # ohne Vorschlag bleibt
    assert geschosse["EG"]["geschosshoehe_m"] == 4.5 and geschosse["OG3"]["hoehe_m"] == 12
    assert client.get("/api/hoehen", params={"gebaeude_id": 99}).status_code == 404


def test_bauteile_an_die_decke(client, haus):
    typ = client.post("/api/typen", json={"name": "Rauchmelder", "an_decke": True}).json()
    assert typ["an_decke"] is True
    andere = client.post("/api/typen", json={"name": "Handtaster"}).json()
    assert andere["an_decke"] is False

    def neu(name, gid, x, y, typ_id=typ["id"], **mehr):
        r = client.post("/api/bauteile", json={"name": name, "typ_id": typ_id, "geschoss_id": gid, "x": x, "y": y,
                                               "zugang": "frei", **mehr})
        assert r.status_code == 201, r.text
        return r.json()

    from app import db
    with db.verbindung() as conn:
        g = conn.execute("SELECT origin_x, origin_y FROM gebaeude WHERE id=1").fetchone()
    # Gebäudekoordinaten der Koten: Plan-Koordinate − Ursprung
    ox, oy = UTM_X - g["origin_x"], UTM_Y - g["origin_y"]
    nah = neu("RM nah", haus["eg"], ox + 3.5, oy + 3)              # an der Kote 13,40 → 3,0 m
    zweite = neu("RM zweite", haus["eg"], ox + 16, oy + 3)         # an der Kote 14,00 → 3,6 m
    weit = neu("RM weit", haus["eg"], ox + 300, oy + 3)            # keine Kote ≤ 12 m → Median
    hoch = neu("RM gesetzt", haus["eg"], ox + 3, oy + 3, z=2.2)    # nicht auf der Vorgabehöhe
    hand = neu("RM Hand", haus["eg"], ox + 4, oy + 3)           # von Hand gehoben und zurück auf 1,0
    for i, hz in enumerate((1.5, 1.0)):
        r = client.patch(f"/api/bauteile/{hand['id']}", json={"z": hz, "version": hand["version"] + i})
        assert r.status_code == 200, r.text
    ohne = neu("RM OG3", haus["og3"], ox + 3, oy + 3)             # Geschoss ohne Deckenspiegel
    taster = neu("Taster", haus["eg"], ox + 3, oy + 3, typ_id=andere["id"])

    stand = client.get("/api/hoehen", params={"gebaeude_id": 1}).json()["bauteile"]
    assert stand == {"kandidaten": 5, "gesetzt": 3, "ohne_koten": 1, "von_hand": 1}
    assert client.post("/api/hoehen/bauteile", json={"gebaeude_id": 1}).json() == stand

    def z(b):
        return client.get(f"/api/bauteile/{b['id']}").json()

    assert z(nah)["z"] == pytest.approx(2.95) and z(nah)["version"] == nah["version"] + 1
    assert z(zweite)["z"] == pytest.approx(3.55)
    median = float(np.median([3.0, 3.6, 2.25]))                   # EG: 13,40 / 14,00 / 12,65 über 10,40
    assert z(weit)["z"] == pytest.approx(round(median - 0.05, 3))
    assert z(hoch)["z"] == 2.2 and z(hand)["z"] == 1.0 and z(ohne)["z"] == 1.0 and z(taster)["z"] == 1.0
    assert z(nah)["historie"][0]["aktion"] == "Höhe aus Deckenspiegel"
    # zweiter Lauf: nichts mehr auf der Vorgabehöhe
    assert client.post("/api/hoehen/bauteile", json={"gebaeude_id": 1}).json()["gesetzt"] == 0


def test_plan_ebenen_an_der_decke(client, haus, tmp_path):
    """Leuchten-Layer (KG 445) ohne eigene Höhe hängen unter der Decke aus dem Deckenspiegel."""
    pfad = tmp_path / "elt.dxf"
    baue_test_dxf(pfad, mit_xref=False)
    doc = ezdxf.readfile(pfad)
    msp = doc.modelspace()
    msp.add_line((UTM_X + 2, UTM_Y + 3), (UTM_X + 5, UTM_Y + 3), dxfattribs={"layer": "H_445_BELEUCHTUNG"})
    msp.add_line((UTM_X + 2, UTM_Y + 6), (UTM_X + 5, UTM_Y + 6), dxfattribs={"layer": "K_444_STECKDOSEN"})
    doc.saveas(pfad)
    plan = _plan(client, haus["eg"], pfad, "tga-elt")
    header, _, _, hz = _ansicht(client, plan)
    licht = _gruppe(header, "H_445_BELEUCHTUNG")
    assert "z0" not in _gruppe(header, "K_444_STECKDOSEN")             # Steckdosen bleiben unten
    assert licht["sn"] == 1 and np.allclose(hz[licht["z0"]], 2.95)      # Kote 13,40 über OKFF 10,40 − 5 cm
    # OG3 hat keinen Deckenspiegel → keine Höhe
    header = _ansicht(client, _plan(client, haus["og3"], pfad, "tga-elt"))[0]
    assert "z0" not in _gruppe(header, "H_445_BELEUCHTUNG")

    # Deckenspiegel löschen → Ansicht im Hintergrund neu gebaut, wieder ohne Höhe
    alt = client.get(f"/api/plaene/{plan['id']}").json()["ansicht_hash"]
    assert client.delete(f"/api/plaene/{haus['plaene']['eg']['id']}").status_code == 200
    for _ in range(100):
        plan = client.get(f"/api/plaene/{plan['id']}").json()
        if plan["ansicht_hash"] != alt:
            break
        time.sleep(0.1)
    assert "z0" not in _gruppe(_ansicht(client, plan)[0], "H_445_BELEUCHTUNG")


def test_hoehe_ohne_okff_kote(client, haus, tmp_path):
    """Geschoss mit Deckenspiegel, aber ohne Fußbodenkote: Decke relativ zur eingetragenen Höhe –
    ändert man die Höhe, werden die Decken-Ebenen neu gebaut."""
    pfad = tmp_path / "ds_og3.dxf"
    baue_deckenspiegel(pfad, [], [(3, 3, "UKAD +25.90")])
    _plan(client, haus["og3"], pfad, "deckenspiegel")
    g = {x["kurz"]: x for x in client.get("/api/hoehen", params={"gebaeude_id": 1}).json()["geschosse"]}
    assert g["OG3"]["okff"] is None and g["OG3"]["vorschlag_hoehe_m"] is None
    assert g["OG3"]["decke_median"] == 3.5                               # 25,90 − (10,40 + 12)

    elt = tmp_path / "elt.dxf"
    baue_test_dxf(elt, mit_xref=False)
    doc = ezdxf.readfile(elt)
    doc.modelspace().add_line((UTM_X + 2, UTM_Y + 3), (UTM_X + 5, UTM_Y + 3), dxfattribs={"layer": "H_445_BELEUCHTUNG"})
    doc.saveas(elt)
    plan = _plan(client, haus["og3"], elt, "tga-elt")
    header, _, _, hz = _ansicht(client, plan)
    licht = _gruppe(header, "H_445_BELEUCHTUNG")
    assert np.allclose(hz[licht["z0"]], 3.45)

    alt = client.get(f"/api/plaene/{plan['id']}").json()["ansicht_hash"]
    assert client.patch(f"/api/geschosse/{haus['og3']}", json={"hoehe_m": 13}).status_code == 200
    for _ in range(100):
        plan = client.get(f"/api/plaene/{plan['id']}").json()
        if plan["ansicht_hash"] != alt:
            break
        time.sleep(0.1)
    header, _, _, hz = _ansicht(client, plan)
    licht = _gruppe(header, "H_445_BELEUCHTUNG")
    assert np.allclose(hz[licht["z0"]], 2.45)


def _gruppe(header, layer):
    return next(g for g in header["gruppen"] if g["layer"] == layer)


def _ansicht(client, plan):
    plan = client.get(f"/api/plaene/{plan['id']}").json()
    r = client.get(f"/api/plaene/{plan['id']}/ansicht/{plan['ansicht_hash']}")
    assert r.status_code == 200
    return lese_ansicht(r.content, mit_hoehen=True)

