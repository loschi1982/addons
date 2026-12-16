"""AKS-Import: Zerlegen, Katalog, Auslesen aus DXF, Vorschau/Import über die API.

Nur synthetische Daten – echte Pläne und der echte Katalog gehören nicht ins Repository.
"""

from __future__ import annotations

import io

import ezdxf
import openpyxl
import pytest

from app.aks_katalog import lese_katalog
from app.cad.aks import aus_kennzeichnung, aus_stlb, etage_von_geschoss, lese_aks, ort_schluessel, stufen
from conftest import UTM_X, UTM_Y, baue_test_dxf, warte_auf_plan

_KENNZ = ["BEREICH", "ETAGE", "RAUM", "ANL", "AN", "TEI", "TN", "KOM", "KNR"]
_DATEN = ["1-BAUTEIL", "3-PRODUKT", "DN", "2-FABRIKAT", "4-TYP", "10-STLBNUM"]


def baue_tga_dxf(pfad) -> None:
    """TGA-Plan in mm (wie die Elbphilharmonie-Wasserpläne) mit Kennzeichnungen und Datenblöcken."""
    baue_test_dxf(pfad, einheit_mm=True, mit_xref=False)
    doc = ezdxf.readfile(pfad)
    msp = doc.modelspace()
    kb = doc.blocks.new("OBJEKTBLOCK")
    for i, t in enumerate(_KENNZ):
        kb.add_attdef(t, (0, -i * 100))
    db_ = doc.blocks.new("CTS_CAFM2")
    for i, t in enumerate(_DATEN):
        db_.add_attdef(t, (0, -i * 100))

    def p(x, y):
        return (UTM_X * 1000 + x * 1000, UTM_Y * 1000 + y * 1000)

    def kennz(x, y, raum, anl, an, tei="---", tn="---", kom="---", knr="---"):
        ref = msp.add_blockref("OBJEKTBLOCK", p(x, y), dxfattribs={"layer": "000_BLO_AKS_KN_S"})
        ref.add_auto_attribs(dict(zip(_KENNZ, ["A", "00", raum, anl, an, tei, tn, kom, knr])))

    def daten(x, y, bauteil, produkt, dn="*", stlb="*", fabrikat="*", typ="*", z=0):   # z in mm über FFB
        ref = msp.add_blockref("CTS_CAFM2", (*p(x, y), z), dxfattribs={"layer": "000_CAFM"})
        ref.add_auto_attribs(dict(zip(_DATEN, [bauteil, produkt, dn, fabrikat, typ, stlb])))

    kennz(4, 4.8, "011", "WSA", "005", "KWL", "002", "KWZ", "003")
    daten(4.5, 4, "GZW", "Wasserzähler", "40", "A00011WSA005KWL002KWZ003", "Sensus", z=2300)
    daten(15, 8, "GZW", "Wasserzähler", "40", "A00099WSA005KWL002KWZ003")     # Dublette weit weg
    kennz(2, 2, "010", "WSA", "005")                                           # nur Anlage
    kennz(6, 6, "012", "WSA", "005", "DLE", "001")                             # Komponente auf Teilanlagen-Stufe
    kennz(7, 7, "013", "WSA", "005", "ZIL", "001", "PUM", "001")               # ohne Datenblock
    daten(8, 3, "GSV", "Absperrventil", "20", z=1500)
    daten(8.1, 3, "GSV", "Absperrventil", "20")                                # ohne Höhe im Plan
    daten(9, 3, "SSV", "Durchgangsventil", "15", z=400)
    daten(10, 3, "DMG", "Druckminderer", "25", z=99000)                       # unplausibel
    kennz(5, 5, "015", "WSA", "005", "DWE", "4.1", "DLE", "017")              # Platzhalter-Nummer des Planers
    kennz(3, 3, "014", "ZAE", "001", "LST", "026")                             # Teilanlage, nicht Bauteil:
    kennz(3.5, 3, "014", "ZAE", "001", "LST", "026", "KWZ", "047")             #   darunter hängt ein Zähler
    doc.saveas(pfad)


_KATALOG_ZEILEN = [
    [412, "WSA", "Wasseranlage", "KWL", "Kaltwasserleitung", "KWZ", "Kaltwasserzähler", "X", None, "egal", "ok"],
    [None, None, None, "ZIL", "Zirkulationsleitung", "PUM", "Pumpe", None, "X"],
    [None, None, None, None, None, "DLE", "Durchlauferhitzer"],
    [None, None, None, None, None, "KWZ", "doppelt – zählt nicht"],
    [420, "HZA", "Heizungsanlage", "VTL", "Verteilung", "PUM", "Heizungspumpe", "X"],
    [None, None, None, None, None, "LST", "Leistungsschalter"],
]


def baue_katalog(zeilen=_KATALOG_ZEILEN) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Stammdaten"
    ws.append(["AKS Stammdaten"])
    ws.append([])
    ws.append(["Kostengruppe nach DIN 276", "Kurzzeichen\n Anlage", " Bezeichnung Anlage", "Kurzzeichen\n Teilanlage",
               "Bezeichnung Teilanlage", "Kurzzeichen\n Komponente", "Klartext Komponente",
               "FM-relevante Komponenten", "Abstimmung 2010", "Bemerkung", "Status"])
    for z in zeilen:
        ws.append(z)
    puffer = io.BytesIO()
    wb.save(puffer)
    return puffer.getvalue()


# --- Zerlegen ------------------------------------------------------------------

def test_aks_zerlegen():
    assert aus_kennzeichnung({"ANL": "WSA", "AN": "005", "TEI": "KWL", "TN": "002", "KOM": "KWZ", "KNR": "003",
                              "BEREICH": "a", "ETAGE": "001", "RAUM": "011"}) == ("WSA005KWL002KWZ003", "A-01-011")
    assert aus_kennzeichnung({"ANL": "WSA", "AN": "5", "TEI": "---", "TN": "---", "KOM": "KWZ", "KNR": "001"})[0] == "WSA005"
    assert aus_kennzeichnung({"ANL": "WSA", "AN": "x"})[0] == ""
    assert aus_stlb("A00123WSA001KWL002KWZ003") == ("WSA001KWL002KWZ003", "A-00-123")
    assert aus_stlb("K01205bWSA009KWL001------") == ("WSA009KWL001", "K-01-205b")
    assert aus_stlb("PU123aWSA099HYS001") == ("WSA099HYS001", "P-U1-23a")
    assert aus_stlb("*") == ("", "")
    assert aus_stlb("K1307gWSA002DWE4.1DLE002") == ("WSA002DWE4.1DLE002", "K-13-07g")
    assert stufen("WSA002DWE4.1DLE002") == ["WSA002", "DWE4.1", "DLE002"]
    # zwei Ziffern + Buchstabe (Rauchdruckanlage je Treppenhaus)
    assert stufen("RLT012RDA07CERK004") == ["RLT012", "RDA07C", "ERK004"] and stufen("RLT31DABA002") == ["RLT31D", "ABA002"]
    assert aus_kennzeichnung(dict(zip(_KENNZ, ["B", "03", "017", "RLT", "012", "RDA", "07C", "ERK", "004"]))) == ("RLT012RDA07CERK004", "B-03-017")
    assert [etage_von_geschoss(k) for k in ("UG02", "EG", "EG00", "OG07", "1OG", "DG")] == ["U2", "00", "00", "07", None, None]
    assert stufen("WSA005KWL002KWZ003") == ["WSA005", "KWL002", "KWZ003"]
    assert stufen("WSA02") == []
    # Sondernummern: zwei Buchstaben + Ziffer, Buchstabe + zwei Ziffern, Kleinbuchstabe, zwei Geräte, O statt 0
    assert aus_kennzeichnung(dict(zip(_KENNZ, ["X", "01", "010", "RLT", "XY9", "ZUA", "001", "VEN", "1"])))[0] == "RLTXY9ZUA001VEN001"
    assert aus_kennzeichnung({"ANL": "RLT", "AN": "93a", "TEI": "ABK", "TN": "001"})[0] == "RLT93AABK001"
    assert aus_kennzeichnung({"ANL": "RLT", "AN": "8+9"})[0] == "RLT8+9"
    assert aus_kennzeichnung({"ANL": "RLT", "AN": "XO1", "TEI": "UMK", "TN": "001"})[0] == "RLTX01UMK001"
    assert aus_kennzeichnung({"ANL": "WVA", "AN": "901", "TEI": "VOL", "TN": "H01"})[0] == "WVA901VOLH01"
    assert aus_stlb("X0112bRLTXY9ZUA001PUM001") == ("RLTXY9ZUA001PUM001", "X-01-12b")
    assert aus_stlb("X01123RLT93aZUA001PUM001") == ("RLT93AZUA001PUM001", "X-01-123")
    assert stufen("RLTXY9ZUA001PUM001") == ["RLTXY9", "ZUA001", "PUM001"] and stufen("RLT8+9ZUA001") == ["RLT8+9", "ZUA001"]
    assert aus_kennzeichnung({"ANL": "RLT", "AN": "..."})[0] == "" == aus_kennzeichnung({"ANL": "RLT", "AN": "XYZ"})[0]
    assert ort_schluessel("A-03-021") == ort_schluessel("a-3-21") == ("A", "03", "21")
    assert ort_schluessel("EG-101") is None


def test_lese_aks_aus_dxf(tmp_path):
    pfad = tmp_path / "tga.dxf"
    baue_tga_dxf(pfad)
    erg = lese_aks(ezdxf.readfile(pfad).modelspace())
    assert len(erg["kennzeichnungen"]) == 7
    assert len(erg["datenbloecke"]) == 6
    d = erg["datenbloecke"][0]
    assert d["a"]["STLBNUM"] == "A00011WSA005KWL002KWZ003" and d["a"]["BAUTEIL"] == "GZW"   # Präfix 10- entfernt
    assert d["x"] == pytest.approx(UTM_X * 1000 + 4500) and d["h"]
    assert d["z"] == 2300 and erg["kennzeichnungen"][0]["z"] == 0


def test_lese_aks_aus_eingebundenem_plan(tmp_path):
    """Gebundene XREFs (Layer „<datei>$0$<layer>“): Kennzeichnungen und Verteiler-Beschriftungen eine
    Ebene tief, mit der Lage der Einfügung (verschoben + gedreht); Architektur darin nicht."""
    doc = ezdxf.new()
    msp = doc.modelspace()
    kb = doc.blocks.new("OBJEKTBLOCK")
    for i, tag in enumerate(_KENNZ):
        kb.add_attdef(tag, (0, -i))
    xref = doc.blocks.new("Verteilerplan")
    ref = xref.add_blockref("OBJEKTBLOCK", (10, 0), dxfattribs={"layer": "Verteilerplan$0$000_BLO_AKS"})
    ref.add_auto_attribs(dict(zip(_KENNZ, ["-A-", "-00", "010", "NSI", "001", "UNV", "001", "---", "---"])))
    fremd = xref.add_blockref("OBJEKTBLOCK", (20, 0), dxfattribs={"layer": "eigener_layer"})   # nicht eingebunden
    fremd.add_auto_attribs(dict(zip(_KENNZ, ["A", "00", "011", "NSI", "001", "UNV", "002", "---", "---"])))
    xref.add_mtext("00-A1A AV-Allg.\\PZul. aus 00-A1A-HV", dxfattribs={"layer": "Verteilerplan$0$K_444_UNTERVERTEILER-AV",
                                                                  "insert": (10, 1)})
    xref.add_text("Wand", dxfattribs={"layer": "Verteilerplan$0$A-WA-CONC", "insert": (0, 0)})
    msp.add_blockref("Verteilerplan", (100, 200), dxfattribs={"rotation": 90})
    msp.add_text("00-H1A AV-Hotel", dxfattribs={"layer": "H_444_UNTERVERTEILER-AV", "insert": (5, 5)})
    erg = lese_aks(doc.modelspace())
    assert len(erg["kennzeichnungen"]) == 1
    k = erg["kennzeichnungen"][0]
    assert (k["x"], k["y"]) == pytest.approx((100, 210)) and "/" in k["h"]
    assert aus_kennzeichnung(k["a"]) == ("NSI001UNV001", "A-00-010")        # Striche aus dem Blockfeld weg
    texte = sorted(b["t"] for b in erg["beschriftungen"])
    assert texte == ["00-A1A AV-Allg. Zul. aus 00-A1A-HV", "00-H1A AV-Hotel"]
    b = next(b for b in erg["beschriftungen"] if b["t"].startswith("00-A1A"))
    assert (b["x"], b["y"]) == pytest.approx((99, 210))


def test_verteiler_name_und_zuleitung():
    from app.aks_import import anzeige, verteiler_name, verteiler_schluessel, zuleitung
    assert verteiler_name("03-B1S SV-Allg. Zul. aus 02-B1S-HV versorgt auch 4.OG.") == "03-B1S"
    assert verteiler_name("U1-B1A-HV") == "U1-B1A-HV" and verteiler_name("UV-03-B1A") == "03-B1A"
    assert verteiler_name("U1-C1A-MSR Zul. aus U1-C1A HxBxT:1000x500x200") == "U1-C1A-MSR"
    assert verteiler_name("Hinweis 03-B1A") is None and verteiler_name("03-B1A-402") is None   # Stromkreis
    assert zuleitung("03-B3A AV-Allg. Zul. aus UV-03-B1A HxBxT:1000x500x200mm") == "03-B1A"
    assert zuleitung("U1-B2S SiBe-Allg. Zul. E30 aus 02-B1S-HV HxBxT: 800x600x200") == "02-B1S-HV"
    assert zuleitung("U1-B1D DV-Allg. Zul.aus 02-B1D-HV") == "02-B1D-HV" and zuleitung("03-C1A AV Saal") is None
    assert anzeige("03-B1S SV-Allg. Zul. aus 02-B1S-HV") == "03-B1S SV-Allg."
    assert anzeige("03-C1A AV Saal HxBxT:1000x500x200") == "03-C1A AV Saal"
    assert verteiler_schluessel("UV 03-b1a") == verteiler_schluessel("03-B1A") == "03-B1A"
    # Zusatz mit Bindestrich-Beschreibung, „HV“ mit Leerzeichen, Doppelpunkt am Ende
    assert verteiler_name("02-B1S-HV-Allgemein HxBxT: 1000x500x200mm") == "02-B1S-HV"
    assert verteiler_name("05-C2S-SV-Saal in FE-E30") == "05-C2S"
    assert verteiler_name("02-X1A HV AV-Büro Zul. aus Zaehleranlage") == "02-X1A-HV"
    assert verteiler_name("02-C1S-ZB") == "02-C1S-ZB" and verteiler_name("02-B1A AV-Allg.") == "02-B1A"
    assert zuleitung("05-C2A AV Zul. aus 02-C1A-HV über 05-AK-1") == "02-C1A-HV"
    assert verteiler_schluessel("02-X1A HV") == verteiler_schluessel("02-x1a-hv") == "02-X1A-HV"
    assert anzeige("03-C3A AV-Saal: HxBxT:1000x500x200") == "03-C3A AV-Saal"


def test_katalog_lesen():
    zeilen = lese_katalog(baue_katalog())
    assert ("anlage", "WSA", "WSA", "Wasseranlage", "412", 0) in zeilen
    assert ("teilanlage", "WSA", "ZIL", "Zirkulationsleitung", "412", 0) in zeilen
    assert ("komponente", "WSA", "KWZ", "Kaltwasserzähler", "412", 1) in zeilen     # erster Eintrag zählt
    assert ("komponente", "WSA", "PUM", "Pumpe", "412", 1) in zeilen                # FM aus zweiter FM-Spalte
    assert ("komponente", "WSA", "DLE", "Durchlauferhitzer", "412", 0) in zeilen
    assert ("komponente", "HZA", "PUM", "Heizungspumpe", "420", 1) in zeilen
    with pytest.raises(ValueError):
        lese_katalog(b"PK\x03\x04kaputt")


# --- API -----------------------------------------------------------------------

def _plan(client, gid, pfad, art):
    with open(pfad, "rb") as f:
        r = client.post("/api/plaene", data={"geschoss_id": gid, "art": art}, files={"datei": (pfad.name, f)})
    assert r.status_code == 202, r.text
    plan = warte_auf_plan(client, r.json()["id"])
    assert plan["status"] == "fertig", plan
    return plan


@pytest.fixture
def eg_mit_tga(client, test_dxf, tmp_path):
    gid = client.post("/api/geschosse", json={"gebaeude_id": 1, "name": "Erdgeschoss", "kurz": "EG"}).json()["id"]
    _plan(client, gid, test_dxf, "architektur")
    tga = tmp_path / "tga.dxf"
    baue_tga_dxf(tga)
    plan = _plan(client, gid, tga, "tga-san")
    from app import db
    with db.verbindung() as conn:   # Raum im AKS-Format (ohne führende Null)
        conn.execute("INSERT INTO raeume (geschoss_id, nummer, name, x, y) VALUES (?, 'A-00-11', 'Technik', 0, 0)", (gid,))
    return gid, plan


def _bauteil(client, k):
    return client.get(f"/api/bauteile/kennung/{k}").json()


def test_aks_import(client, eg_mit_tga):
    gid, plan = eg_mit_tga
    assert plan["aks"] == {"kennzeichnungen": 7, "datenbloecke": 6}
    assert plan["aktiv"]

    # ohne Katalog: Kürzel als Namen, Warnung
    v = client.post("/api/aks/vorschau", json={"gebaeude_id": 1}).json()
    assert v["katalog"] is False and any("Kein AKS-Katalog" in w for w in v["warnungen"])

    assert client.post("/api/aks/katalog", files={"datei": ("x.txt", b"hallo")}).status_code == 415
    k = client.post("/api/aks/katalog", files={"datei": ("aks.xlsx", baue_katalog())}).json()
    assert (k["vorhanden"], k["anlagen"], k["teilanlagen"], k["komponenten"]) == (True, 2, 3, 5)
    assert client.get("/api/aks/katalog").json()["dateiname"] == "aks.xlsx"

    v = client.post("/api/aks/vorschau", json={"gebaeude_id": 1}).json()
    assert v["zahlen"]["anlagen"] == {"neu": 2}
    assert v["zahlen"]["teilanlagen"] == {"neu": 4}   # KWL002, ZIL001, DWE4.1, LST026
    assert v["zahlen"]["bauteile"] == {"neu": 5}
    assert v["zahlen"]["armaturen"] == {"neu": 3}            # 2 Absperrventile + Druckminderer
    produkte = {p["produkt"]: p for p in v["produkte"]}
    assert produkte["Absperrventil"]["anzahl"] == 2 and produkte["Absperrventil"]["gewaehlt"]
    assert not produkte["Durchgangsventil"]["gewaehlt"]
    assert any("WSA005KWL002KWZ003 steht mehrfach" in w for w in v["warnungen"])
    assert any("DLE steht im Plan auf Teilanlagen-Stufe" in w for w in v["warnungen"])
    assert v["hoehen"] == 2                                  # Zähler + ein Absperrventil
    assert v["anlagen"] == [{"aks": "WSA005", "name": "WSA005 Wasseranlage", "teilanlagen": 3, "bauteile": 4},
                            {"aks": "ZAE001", "name": "ZAE001", "teilanlagen": 1, "bauteile": 1}]
    assert any("WSA005DWE4.1: Nummer „4.1“" in w for w in v["warnungen"])
    assert not any("LST steht im Plan" in w for w in v["warnungen"])   # Anlage ZAE unbekannt -> keine Abweichung
    # Vorschau ändert nichts
    assert client.get("/api/anlagen", params={"gebaeude_id": 1}).json() == []
    assert client.get("/api/bauteile", params={"gebaeude_id": 1}).json() == []

    erg = client.post("/api/aks/import", json={"gebaeude_id": 1}).json()
    assert erg["zahlen"] == v["zahlen"]
    anlagen = {a["name"]: a for a in client.get("/api/anlagen", params={"gebaeude_id": 1}).json()}
    wsa = anlagen["WSA005 Wasseranlage"]
    assert wsa["aks"] == "WSA005" and wsa["gewerk"] == "san" and "EG A-00-010" in wsa["beschreibung"]
    assert anlagen["KWL002 Kaltwasserleitung"]["eltern_id"] == wsa["id"]

    szene = client.get("/api/szene").json()
    typen = {t["id"]: t for t in szene["typen"]}
    ox, oy = szene["gebaeude"]["origin_x"], szene["gebaeude"]["origin_y"]
    z = _bauteil(client, "WSA005KWL002KWZ003")
    assert typen[z["typ_id"]]["schluessel"] == "zaehler"
    assert z["anlage_id"] == anlagen["KWL002 Kaltwasserleitung"]["id"]
    assert (z["x"], z["y"]) == pytest.approx((UTM_X + 4.5 - ox, UTM_Y + 4 - oy), abs=1e-3)   # Lage aus dem Datenblock
    assert z["z"] == pytest.approx(2.3)                                                      # Höhe auch
    assert z["raum"] == "A-00-11"
    assert z["zugang"] and z["quelle"] == "aks"
    assert z["felder"] == {"Ort (AKS)": "A-00-011", "Produkt": "Wasserzähler", "DN": "40", "Fabrikat": "Sensus",
                           "FM-relevant": "ja", "Medium": "Kaltwasser"}
    dle = _bauteil(client, "WSA005DLE001")
    assert dle["anlage_id"] == wsa["id"] and dle["name"] == "Durchlauferhitzer"
    assert typen[dle["typ_id"]]["symbol"] == "DLE" and typen[dle["typ_id"]]["schluessel"] == "aks-dle"
    assert client.get("/api/bauteile/kennung/ZAE001LST026").status_code == 404
    assert anlagen["LST026"]["aks"] == "ZAE001LST026" and "EG A-00-014" in anlagen["LST026"]["beschreibung"]
    assert _bauteil(client, "ZAE001LST026KWZ047")["anlage_id"] == anlagen["LST026"]["id"]
    assert _bauteil(client, "WSA005DWE4.1DLE017")["anlage_id"] == anlagen["DWE4.1"]["id"]   # DWE fehlt im Test-Katalog
    pum = _bauteil(client, "WSA005ZIL001PUM001")
    assert typen[pum["typ_id"]]["schluessel"] == "pumpe" and pum["raum"] == "A-00-013"
    armaturen = sorted((b for b in client.get("/api/bauteile", params={"gebaeude_id": 1}).json()
                        if b["kennung"].startswith("LH-")), key=lambda b: b["kennung"])
    assert [b["name"] for b in armaturen] == ["Absperrventil DN 20", "Absperrventil DN 20", "Druckminderer DN 25"]
    assert [typen[b["typ_id"]]["schluessel"] for b in armaturen] == ["schieber", "schieber", "druckminderer"]
    assert [b["z"] for b in armaturen] == [1.5, 1.0, 1.0]   # ohne / unplausible Höhe: Vorgabe 1,0 m
    assert _bauteil(client, armaturen[0]["kennung"])["quelle"].startswith(f"plan:{gid}:")

    # von Hand gepflegt: EM-Zähler, Lage – bleibt beim erneuten Import
    r = client.patch(f"/api/bauteile/{z['id']}", json={
        "version": z["version"], "x": 1.0, "felder": {**z["felder"], "EM-Zähler": "KWZ999", "DN": "50"}})
    assert r.status_code == 200, r.text
    erg = client.post("/api/aks/import", json={"gebaeude_id": 1}).json()
    assert erg["zahlen"]["anlagen"] == {"vorhanden": 2}
    assert erg["zahlen"]["bauteile"] == {"geaendert": 1, "unveraendert": 4}    # DN kommt aus dem Plan zurück
    assert erg["zahlen"]["armaturen"] == {"unveraendert": 3}
    z2 = _bauteil(client, "WSA005KWL002KWZ003")
    assert z2["x"] == 1.0 and z2["felder"]["EM-Zähler"] == "KWZ999" and z2["felder"]["DN"] == "40"
    assert z2["historie"][0]["aktion"] == "aus Plan aktualisiert"
    assert client.get("/api/suche", params={"q": "KWZ999"}).json()["bauteile"][0]["kennung"] == "WSA005KWL002KWZ003"

    # weitere Produkte gezielt dazunehmen
    erg = client.post("/api/aks/import", json={"gebaeude_id": 1, "produkte": ["Durchgangsventil"]}).json()
    assert erg["zahlen"]["armaturen"] == {"neu": 1}
    assert len(client.get("/api/bauteile", params={"gebaeude_id": 1}).json()) == 9


def test_aks_import_traegt_hoehe_nach(client, eg_mit_tga):
    client.post("/api/aks/katalog", files={"datei": ("aks.xlsx", baue_katalog())})
    client.post("/api/aks/import", json={"gebaeude_id": 1})
    from app import db
    with db.verbindung() as conn:   # Stand vor 0.8.1: alles auf der Vorgabe 1,0 m
        conn.execute("UPDATE bauteile SET z=1.0")
    # Zähler von Hand gehoben und wieder auf 1,0 m gesetzt -> bleibt, auch wenn er wie die Vorgabe aussieht
    z = _bauteil(client, "WSA005KWL002KWZ003")
    for hoehe in (1.8, 1.0):
        z = client.patch(f"/api/bauteile/{z['id']}", json={"version": z["version"], "z": hoehe}).json()
    erg = client.post("/api/aks/import", json={"gebaeude_id": 1}).json()
    assert erg["hoehen"] == 1
    assert erg["zahlen"]["bauteile"] == {"unveraendert": 5}
    assert erg["zahlen"]["armaturen"] == {"geaendert": 1, "unveraendert": 2}
    assert _bauteil(client, "WSA005KWL002KWZ003")["z"] == 1.0
    ventil = next(b for b in client.get("/api/bauteile", params={"gebaeude_id": 1}).json() if b["z"] == 1.5)
    h = _bauteil(client, ventil["kennung"])["historie"][0]
    assert h["aktion"] == "aus Plan aktualisiert" and h["details"]["Höhe (m)"] == [1.0, 1.5]
    # einmal gesetzt, ändert ein weiterer Import nichts mehr
    erg = client.post("/api/aks/import", json={"gebaeude_id": 1}).json()
    assert erg["hoehen"] == 0 and erg["zahlen"]["armaturen"] == {"unveraendert": 3}


def test_aks_import_ueberspringt_plan_mit_falschem_massstab(client, eg_mit_tga):
    _, plan = eg_mit_tga
    assert client.patch(f"/api/plaene/{plan['id']}", json={"einheit_faktor": 1.0}).status_code == 200
    v = client.post("/api/aks/vorschau", json={"gebaeude_id": 1}).json()
    assert "liegen im Grundriss" in v["plaene"][0]["uebersprungen"]
    assert v["zahlen"]["bauteile"] == {}


def test_aks_nur_fuer_bearbeiter(client, daten, monkeypatch):
    monkeypatch.setenv("GN_BEARBEITER", "jemand_anders")
    assert client.post("/api/aks/vorschau", json={"gebaeude_id": 1}).status_code == 403
    assert client.get("/api/aks/katalog").status_code == 200


def test_aks_mehrfach_etage_entscheidet(client, eg_mit_tga, tmp_path):
    """Steht dieselbe AKS in zwei Geschossplänen, gilt die Stelle, deren Etage zum Geschoss passt –
    auch wenn das andere Geschoss in der Reihenfolge vorne liegt (Kopien in fremden Plänen)."""
    eg, _ = eg_mit_tga
    ug = client.post("/api/geschosse", json={"gebaeude_id": 1, "name": "UG", "kurz": "UG01", "sortierung": -1}).json()["id"]
    tga = tmp_path / "tga-ug.dxf"
    baue_tga_dxf(tga)                       # gleicher Inhalt, Etage überall „00“
    _plan(client, ug, tga, "tga-san")
    client.post("/api/aks/katalog", files={"datei": ("aks.xlsx", baue_katalog())})
    erg = client.post("/api/aks/import", json={"gebaeude_id": 1}).json()
    assert erg["zahlen"]["bauteile"] == {"neu": 5}
    assert _bauteil(client, "WSA005KWL002KWZ003")["geschoss_id"] == eg
    assert _bauteil(client, "WSA005ZIL001PUM001")["geschoss_id"] == eg


def test_zaehler_nur_als_kennzeichnung_auf_das_symbol(client, eg_mit_tga):
    """Heizungspläne: der Wärmemengenzähler hat nur ein Etikett (AKS) neben dem Symbol, das Symbol
    (Datenblock ohne AKS) liegt 1,5 m daneben → der Zähler sitzt auf dem Symbol, mit dessen Höhe."""
    import json

    from app.jobs import plan_ordner
    _, plan = eg_mit_tga
    pfad = plan_ordner(plan["id"]) / "aks.json"
    d = json.loads(pfad.read_text(encoding="utf-8"))

    def p(x, y):
        return {"x": UTM_X * 1000 + x * 1000, "y": UTM_Y * 1000 + y * 1000}

    def etikett(x, y, an, kom, knr):
        return {**p(x, y), "z": 0, "h": f"E{x}", "layer": "000_BLO_AKS_KN_H",
                "a": dict(zip(_KENNZ, ["A", "00", "016", "WVA", an, "HZF", "001", kom, knr]))}

    def symbol(x, y, bauteil, produkt, z=0):
        return {**p(x, y), "z": z, "h": f"S{x}", "layer": "000_CAFM",
                "a": {"BAUTEIL": bauteil, "PRODUKT": produkt, "DN": "25", "STLBNUM": "*"}}

    d["kennzeichnungen"] += [etikett(12, 6, "011", "WMZ", "001"), etikett(40, 30, "011", "WMZ", "002")]
    d["datenbloecke"] += [symbol(13.5, 6, "FZW", "Kompakt-Wärmemengenzähler", z=1200),
                          symbol(12.2, 6, "GZW", "Wohnungswasserzähler")]      # näher, aber falsche Art
    pfad.write_text(json.dumps(d), encoding="utf-8")
    erg = client.post("/api/aks/import", json={"gebaeude_id": 1}).json()
    assert erg["zaehler_am_symbol"] == 1
    kwz = _bauteil(client, "WSA005KWL002KWZ003")               # Datenblock bei (4,5 | 4)
    wmz = _bauteil(client, "WVA011HZF001WMZ001")
    assert abs(wmz["x"] - kwz["x"] - 9.0) < 0.01 and abs(wmz["y"] - kwz["y"] - 2.0) < 0.01
    assert wmz["z"] == 1.2 and wmz["felder"]["Produkt"] == "Kompakt-Wärmemengenzähler"
    assert wmz["felder"]["Medium"] == "Wärme"
    weit = _bauteil(client, "WVA011HZF001WMZ002")               # kein Symbol in 5 m → am Etikett
    assert abs(weit["x"] - kwz["x"] - 35.5) < 0.01
    produkte = {x["produkt"] for x in erg["produkte"]}
    assert "Wohnungswasserzähler" in produkte and "Kompakt-Wärmemengenzähler" not in produkte


def test_lueftungsbauteil_nur_als_kennzeichnung_auf_das_objekt(client, eg_mit_tga):
    """Lüftungspläne: Brandschutzklappen haben nur ein Etikett ~1 m neben dem Bauteil, das Bauteil
    selbst ist ein CATS-Objekt (netz.npz) → Lage und Höhe des Objekts passender Klasse."""
    import json

    import numpy as np

    from app.cad.geometrie_format import schreibe_netz
    from app.jobs import plan_ordner
    _, plan = eg_mit_tga
    ordner = plan_ordner(plan["id"])
    d = json.loads((ordner / "aks.json").read_text(encoding="utf-8"))

    def etikett(x, y, knr):
        return {"x": UTM_X * 1000 + x * 1000, "y": UTM_Y * 1000 + y * 1000, "z": 0, "h": f"E{x}",
                "layer": "000_BLO_AKS_BA_L", "a": dict(zip(_KENNZ, ["A", "00", "016", "RLT", "001", "ZUA", "001", "BSK", knr]))}

    def kasten(x, y, z0=2800.0, z1=3200.0, b=400.0):
        cx, cy = UTM_X * 1000 + x * 1000, UTM_Y * 1000 + y * 1000
        return np.array([[cx + dx, cy + dy, z] for dx in (-b / 2, b / 2) for dy in (-b / 2, b / 2) for z in (z0, z1)])

    d["kennzeichnungen"] += [etikett(20, 10, "001"), etikett(20.5, 11.5, "002"), etikett(60, 40, "003")]
    (ordner / "aks.json").write_text(json.dumps(d), encoding="utf-8")
    schreibe_netz(ordner, [
        ("K_432_OBJEKT", "CATS_LUFT_BRANDSCHUTZKLAPPE", kasten(20.8, 10.5)),
        ("K_432_ZULUFT", "CATS_LUFT_KT", kasten(20.2, 10.0)),                 # näher, aber Kanal
        ("K_432_OBJEKT", "CATS_LUFT_RUNDBSK", kasten(63, 40)),               # 3 m weg → zu weit
    ])
    erg = client.post("/api/aks/import", json={"gebaeude_id": 1}).json()
    assert erg["am_bauteil"] == 1
    kwz = _bauteil(client, "WSA005KWL002KWZ003")               # Datenblock bei (4,5 | 4)
    bsk = _bauteil(client, "RLT001ZUA001BSK001")
    assert abs(bsk["x"] - kwz["x"] - 16.3) < 0.01 and abs(bsk["y"] - kwz["y"] - 6.5) < 0.01
    assert bsk["z"] == 3.0
    # dasselbe Objekt nur für die nächste Kennzeichnung; die anderen bleiben am Etikett
    zwei, drei = _bauteil(client, "RLT001ZUA001BSK002"), _bauteil(client, "RLT001ZUA001BSK003")
    assert abs(zwei["x"] - kwz["x"] - 16.0) < 0.01 and abs(drei["x"] - kwz["x"] - 55.5) < 0.01
    assert zwei["z"] == drei["z"] == 1.0


def test_stromverteiler_aus_dem_verteilerplan(client, eg_mit_tga):
    """Starkstrom: Unterverteiler stehen nur zweistufig (NSI…UNV…) im Plan → Bauteil mit Name und
    Zuleitung aus der Beschriftung daneben; beschriftete Verteiler ohne AKS werden ebenfalls Bauteile."""
    import json

    from app import db, fluss
    from app.jobs import plan_ordner
    _, plan = eg_mit_tga
    pfad = plan_ordner(plan["id"]) / "aks.json"
    d = json.loads(pfad.read_text(encoding="utf-8"))

    def p(x, y):
        return {"x": UTM_X * 1000 + x * 1000, "y": UTM_Y * 1000 + y * 1000, "z": 0}

    def kennz(x, y, anl, an, tei, tn):
        return {**p(x, y), "h": f"X/{x}", "layer": "Plan$0$000_BLO_AKS",
                "a": dict(zip(_KENNZ, ["A", "00", "020", anl, an, tei, tn, "---", "---"]))}

    def text(x, y, s, layer="Plan$0$K_444_UNTERVERTEILER-AV"):
        return {**p(x, y), "h": f"T/{x}/{y}", "layer": layer, "t": s}

    d["kennzeichnungen"] += [kennz(20, 20, "NSI", "001", "UNV", "001"), kennz(30, 20, "NSA", "001", "NHV", "001"),
                             kennz(40, 20, "NSI", "001", "UNV", "002")]           # ohne Beschriftung
    d["beschriftungen"] = [
        text(20.7, 20, "00-A1A AV-Allg. Zul. aus 00-A1A-HV HxBxT:1400x800x215mm"),
        text(30.5, 20, "00-A1A-HV"),
        text(21, 25, "00-A1A"),                                      # Name schon vergeben
        text(10, 10, "00-H1A AV-Hotel Zul. aus 00-A1A-HV", "H_444_UNTERVERTEILER-AV"),   # ohne AKS
        text(12, 10, "U2-A1D DV-Allg."),                             # anderes Geschoss
        text(14, 10, "00-ISN1 Datenverteiler", "K_444_VERTEILER-ISN"),   # kein Stromverteiler
    ]
    pfad.write_text(json.dumps(d), encoding="utf-8")
    v = client.post("/api/aks/vorschau", json={"gebaeude_id": 1}).json()
    assert v["zahlen"]["verteiler"] == {"neu": 1} and v["verteiler_beschriftet"] == 2
    client.post("/api/aks/import", json={"gebaeude_id": 1})
    uv = _bauteil(client, "NSI001UNV001")
    assert uv["name"] == "00-A1A AV-Allg." and uv["felder"]["Verteiler"] == "00-A1A"
    assert uv["felder"]["Einspeisung von"] == "00-A1A-HV" and uv["felder"]["Ort (AKS)"] == "A-00-020"
    hv = _bauteil(client, "NSA001NHV001")
    assert hv["felder"]["Verteiler"] == "00-A1A-HV" and "Einspeisung von" not in hv["felder"]
    typen = {t["id"]: t["schluessel"] for t in client.get("/api/typen").json()}
    assert typen[uv["typ_id"]] == "uv" and typen[hv["typ_id"]] == "hv"
    ohne = _bauteil(client, "NSI001UNV002")
    assert ohne["name"] == "Unterverteiler" or ohne["name"].startswith("UNV")
    with db.verbindung() as conn:
        hotel = conn.execute("SELECT * FROM bauteile WHERE name LIKE '00-H1A%'").fetchone()
        assert hotel is not None and hotel["quelle"].startswith("plan:")
        assert json.loads(hotel["felder"])["Einspeisung von"] == "00-A1A-HV"
        assert conn.execute("SELECT COUNT(*) FROM bauteile WHERE name LIKE 'U2-%' OR name LIKE '00-ISN%'").fetchone()[0] == 0
        paare = fluss.zuleitungen(conn, 1)
    assert set(paare) == {(hv["id"], uv["id"]), (hv["id"], hotel["id"])}
    # erneuter Import: nichts doppelt
    v = client.post("/api/aks/vorschau", json={"gebaeude_id": 1}).json()
    assert v["zahlen"]["verteiler"] == {"unveraendert": 1} and v["zahlen"]["bauteile"].get("neu", 0) == 0


# --- Gebäudeautomation -----------------------------------------------------------

def baue_ga_dxf(pfad) -> None:
    """GA-Plan (m): Symbole ohne Attribute auf Themen-Layern, AKS-Etiketten daneben."""
    baue_test_dxf(pfad, mit_xref=False)
    doc = ezdxf.readfile(pfad)
    msp = doc.modelspace()
    kb = doc.blocks.new("OBJEKTBLOCK")
    for i, t in enumerate(_KENNZ):
        kb.add_attdef(t, (0, -i * 0.1))
    for name in ("EZR 2", "Temp-F", "SS 800x400"):
        doc.blocks.new(name).add_circle((0, 0), 0.1)

    def symbol(x, y, layer, block):
        msp.add_blockref(block, (UTM_X + x, UTM_Y + y), dxfattribs={"layer": layer})

    def kennz(x, y, anl, an, tei, tn, kom="---", knr="---"):
        ref = msp.add_blockref("OBJEKTBLOCK", (UTM_X + x, UTM_Y + y), dxfattribs={"layer": "000_BLO_AKS_GA"})
        ref.add_auto_attribs(dict(zip(_KENNZ, ["A", "00", "020", anl, an, tei, tn, kom, knr])))

    symbol(10, 10, "H_480_Einzelraumregelung", "EZR 2")
    kennz(10.4, 10.2, "AMS", "901", "EZR", "001", "RBG", "001")     # 0,45 m daneben → aufs Symbol
    symbol(12, 10, "H_480_Feldgeraete", "Temp-F")
    kennz(12.3, 10, "AMS", "901", "EZR", "001", "RBG", "002")       # daneben nur ein Fühler → bleibt am Etikett
    symbol(20, 10, "K_480_Schaltschrank_E90", "SS 800x400")
    kennz(21.5, 10, "LST", "901", "SSS", "001")                      # Schrank 1,5 m daneben
    kennz(21.5, 10.5, "LST", "901", "SSS", "001", "LEK", "001")      # Leckagewächter im Schrank
    kennz(30, 10, "LST", "901", "SSS", "002")                         # ohne Symbol → am Etikett
    doc.saveas(pfad)


_GA_KATALOG = [
    [482, "LST", "Leistungsteile", "SSS", "Schaltschrank", "LEK", "Leckagewächter"],
    [481, "AMS", "Automationssysteme", "EZR", "Einzelraumregler", "RBG", "Raumbediengerät"],
]


def test_ga_schaltschraenke_und_symbole(client, test_dxf, tmp_path):
    """GA: Themen-Ebenen und lesbare Symbole; Schaltschränke (zweistufig …SSS…) werden Bauteile, Komponenten
    und Schränke nur als Kennzeichnung sitzen auf dem passenden Symbol daneben (Funktionserhalt aus dessen Layer)."""
    gid = client.post("/api/geschosse", json={"gebaeude_id": 1, "name": "Erdgeschoss", "kurz": "EG"}).json()["id"]
    _plan(client, gid, test_dxf, "architektur")
    pfad = tmp_path / "ga.dxf"
    baue_ga_dxf(pfad)
    _plan(client, gid, pfad, "tga-msr")
    d = client.get("/api/geraete", params={"geschoss_id": gid}).json()
    geraete = {g["name"]: g for g in (dict(zip(d["spalten"], z)) for z in d["geraete"])}
    assert {n: g["ebene"] for n, g in geraete.items()} == {
        "Einzelraumregler 2": "kg480ezr", "Temperaturfühler": "kg480feld", "Schaltschrank 800 × 400 (E90)": "kg480ss"}

    client.post("/api/aks/katalog", files={"datei": ("aks.xlsx", baue_katalog(_GA_KATALOG))})
    v = client.post("/api/aks/vorschau", json={"gebaeude_id": 1}).json()
    assert v["schaltschraenke"] == 2 and v["am_symbol"] == 2
    assert v["zahlen"]["bauteile"] == {"neu": 5}
    client.post("/api/aks/import", json={"gebaeude_id": 1})

    ezr, schrank = geraete["Einzelraumregler 2"], geraete["Schaltschrank 800 × 400 (E90)"]
    rbg = _bauteil(client, "AMS901EZR001RBG001")
    assert (rbg["x"], rbg["y"]) == (ezr["x"], ezr["y"]) and rbg["name"] == "Raumbediengerät"
    weit = _bauteil(client, "AMS901EZR001RBG002")
    assert weit["x"] == pytest.approx(geraete["Temperaturfühler"]["x"] + 0.3)
    ss = _bauteil(client, "LST901SSS001")
    assert (ss["x"], ss["y"]) == (schrank["x"], schrank["y"])
    assert ss["name"] == "Schaltschrank (E90)" and ss["felder"]["Funktionserhalt"] == "E90"
    typen = {t["id"]: t for t in client.get("/api/typen").json()}
    assert typen[ss["typ_id"]]["schluessel"] == "schaltschrank" and typen[ss["typ_id"]]["gewerk"] == "msr"
    ohne = _bauteil(client, "LST901SSS002")
    assert ohne["name"] == "Schaltschrank" and "Funktionserhalt" not in ohne["felder"]
    assert ohne["x"] == pytest.approx(schrank["x"] + 10)
    lek = _bauteil(client, "LST901SSS001LEK001")
    assert lek["anlage_id"] == ss["anlage_id"]              # beide in der Teilanlage „SSS001 Schaltschrank“

    # Gerätekarte: das Raumbediengerät sitzt genau auf dem Symbol → „übernommen“ trotz anderem Namen
    assert client.get(f"/api/geraete/{ezr['id']}").json()["bauteil"]["kennung"] == "AMS901EZR001RBG001"
    assert client.get(f"/api/geraete/{geraete['Temperaturfühler']['id']}").json()["bauteil"] is None
    # erneuter Import: nichts doppelt
    v = client.post("/api/aks/vorschau", json={"gebaeude_id": 1}).json()
    assert v["zahlen"]["bauteile"] == {"unveraendert": 5}


def test_import_sondernummern_und_zusammenhaenge(client, test_dxf, tmp_path):
    """Anlagen mit Sondernummer kommen mit und werden gemeldet; ein Etiketten-Stapel wird zur Verknüpfung, die nur
    in der Bauteilkarte steht."""
    gid = client.post("/api/geschosse", json={"gebaeude_id": 1, "name": "Erdgeschoss", "kurz": "EG"}).json()["id"]
    _plan(client, gid, test_dxf, "architektur")
    pfad = tmp_path / "rlt.dxf"
    baue_test_dxf(pfad, einheit_mm=True, mit_xref=False)
    doc = ezdxf.readfile(pfad)
    msp = doc.modelspace()
    kb = doc.blocks.new("OBJEKTBLOCK")
    for i, t in enumerate(_KENNZ):
        kb.add_attdef(t, (0, -i * 100))
    for x, y, werte in [
        (4.0, 4.00, ["011", "RLT", "XY9", "UMK", "001", "UKG", "001"]),          # Stapel: Umluftkühler …
        (4.0, 3.85, ["011", "KAE", "901", "UKA", "001", "RGV", "007"]),          # … und sein Kühlventil
        (4.0, 3.70, ["011", "AMS", "9O1", "SPS", "001", "RBG", "001"]),          # Raumbediengerät; „9O1“ ist keine Nummer
        (8.0, 4.00, ["012", "RLT", "XO1", "ABA", "001", "VEN", "001"]),          # Buchstabe O statt Ziffer 0
        (8.0, 1.00, ["012", "RLT", "X01", "ABA", "001", "RPS", "001"]),          # dieselbe Anlage, gleiche Nummer, gleicher Raum
        (9.0, 8.00, ["013", "RLT", "93a", "ABA", "001", "VEN", "001"]),
    ]:
        ref = msp.add_blockref("OBJEKTBLOCK", (UTM_X * 1000 + x * 1000, UTM_Y * 1000 + y * 1000))
        ref.add_auto_attribs(dict(zip(_KENNZ, ["A", "00", *werte])))
    doc.saveas(pfad)
    _plan(client, gid, pfad, "tga-rlt")

    v = client.post("/api/aks/vorschau", json={"gebaeude_id": 1}).json()
    assert "zusammenhaenge" not in v
    assert {a["aks"] for a in v["anlagen"]} == {"RLTXY9", "KAE901", "RLTX01", "RLT93A"}
    assert any(w.startswith("RLTXY9: Nummer „XY9“ entspricht nicht") for w in v["warnungen"])
    erg = client.post("/api/aks/import", json={"gebaeude_id": 1}).json()
    assert erg["zahlen"]["bauteile"] == {"neu": 5}
    assert (erg["zusammenhaenge"]["neu"], erg["zusammenhaenge"]["arten"]) == (2, {"regelt": 1, "schaltet_ab": 1})

    k = _bauteil(client, "RLTXY9UMK001UKG001")["verknuepfungen"]
    assert [(x["art"], x["richtung"], x["kennung"]) for x in k] == [("regelt", "ein", "KAE901UKA001RGV007")]
    assert [x["kennung"] for x in _bauteil(client, "RLTX01ABA001RPS001")["verknuepfungen"]] == ["RLTX01ABA001VEN001"]
    assert client.get("/api/verknuepfungen", params={"gebaeude_id": 1}).json() == []
    # zweiter Import: gleicher Stand
    erg = client.post("/api/aks/import", json={"gebaeude_id": 1}).json()
    assert erg["zahlen"]["bauteile"] == {"unveraendert": 5}
    assert (erg["zusammenhaenge"]["neu"], erg["zusammenhaenge"]["entfernt"]) == (0, 0)
