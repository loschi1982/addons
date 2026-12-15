"""Leitungen aus TGA-Plänen: Medium aus dem Layernamen, Rollen-Vorschlag, Proxy-Ersatzgrafik, Ansicht, API.

Nur synthetische Daten – echte TGA-Pläne gehören nicht ins Repository.
"""

from __future__ import annotations

from types import SimpleNamespace

import ezdxf
import numpy as np
import pytest
from ezdxf.render import forms

from app.cad.dxf_lesen import _Leser, _netz_punkte, lese_dxf, netz_draufsicht
from app.cad.geometrie_format import Transformation, baue_ansicht, bereinige_segmente, lese_ansicht, speichere_roh
from app.cad.layer_vorschlag import schlage_vor_tga
from app.cad.medien import beschreibung, ist_tga_layer, medium
from conftest import warte_auf_plan


@pytest.mark.parametrize("layer, erwartet", [
    ("K_412_TWK", "twk"),
    ("K_412_TWW_ISO", "tww"),
    ("A_412_TWZ", "twz"),
    ("A_411_SW_HOCH_DRUCKLTG", "sw"),
    ("G_411_SW_FETT", "sw"),
    ("A_411_RW_HOCH_HDE", "rw"),
    ("K_411_KONDENSAT", "kondensat"),
    ("H_411_ENTLUEFTUNG", "entlueftung"),
    ("A_412_TWK_UFH", "twk"),
    ("HZG-VL", "hzg_vl"),
    ("KLT_RL", "kaelte_rl"),
    ("KLT", "kaelte"),
    # Heizung und Kälte in denselben Plänen: Kostengruppe entscheidet
    ("K_422_VL_STATISCH", "hzg_vl"),
    ("A_422_RL-STATISCH", "hzg_rl"),
    ("H_423_FUSSBODENHEIZKREIS_VL", "hzg_vl"),
    ("K_435_VL_6-12", "kaelte_vl"),
    ("K_435_VL-6-12", "kaelte_vl"),
    ("A_435_RL_16-19_KUEHLDECKEN", "kaelte_rl"),
    ("A_435_ELBWASSER_VL_FBR", "kaelte_vl"),
    ("AL_435_VL-KAELTEMITTEL", "kaeltemittel"),
    ("H_435_SL_PLUSKUEHLUNG", "kaeltemittel"),
    ("G_471_FL_TIEFKUEHLUNG", "kaeltemittel"),
    ("A_435_BEGLEIT-HZG", None),          # Heizband, keine Leitung
    ("H_422_BEGLEITHEIZUNG", None),
    ("A_435_KONDENSAT", "kondensat"),
    # Lüftung nach Luftart
    ("K_432_ZULUFT", "zuluft"),
    ("H_432_ABLUFT_FETT", "abluft"),
    ("G_431_SPUELLUFT", "abluft"),
    ("A_431_ABLUFT-FORTLUFT", "fortluft"),     # Abluft direkt ins Freie
    ("A_431_FOLUFT", "fortluft"),
    ("K_434_AUL", "aussenluft"),
    ("X_431_UMLUFT", "umluft"),
    ("K_431_ENTRAUCHUNG_5mm", "entrauchung"),
    ("K_431_ENTRAUCHUNGSZONEN", None),         # Zonen-Umrisse, kein Kanal
    # Starkstrom/Fernmelde/GA: Ebene je Kostengruppe, KG vor allen Namensgliedern
    ("H_445_BELEUCHTUNG", "kg445"),
    ("A_445_SICHERHEITSBEL", "kg445s"),
    ("G_445_SICHERHEITSBEL-VERTEILER", "kg445s"),
    ("K_444_INSTALLATIONSGERAETE", "kg444"),
    ("K_444_FUSSBODENTANK-TW", "kg444"),      # „TW“ wäre sonst Trinkwasser
    ("A_443_NSHV-STARKSTROM-allgemein", "kg443"),
    ("X_447_IRGENDWAS", "kg449"),             # unbekannte KG -> sonstiges der Gruppe
    ("A_456_BRANDMELDE", "kg456"),
    # Gebäudeautomation: hinter der Sammel-KG 480 entscheidet das Thema
    ("H_480_Feldgeraete", "kg480feld"),
    ("K_480_Einzelraumregelung", "kg480ezr"),
    ("K_480_Schaltschrank_E0", "kg480ss"),
    ("W_480_Schaltschrank_E90", "kg480ss"),          # mit Funktionserhalt: dieselbe Ebene
    ("H_480_BSK-Verteiler", "kg480bsk"),
    ("P_480_CO-Warnanlage", "kg480co"),
    ("A_480_Hupe", "kg480hupe"),
    ("K_480_Nachstroemung", "kg480nach"),
    ("K_480_MSR_Schraffur Regelzonen", "kg480zone"),
    ("K_480_Revi-Oeffnungen", "kg480revi"),
    ("K_480_Sonstwas", "kg480"),                     # unbekanntes Thema → sonstiges
    ("K_482_SCHALTSCHRAENKE", "kg482"),              # eigene KG bleibt
    ("Verteilerplan$0$K_444_UNTERVERTEILER-AV", "kg444"),   # eingebundener Plan: nur der Layer zählt
    ("439_LUD_Beleuchtung", None),
    ("SWP-Raumstempel", None),        # „SW“ nur als eigenes Namensglied
    ("A-WA-CONC", None),
    ("000_CAFM", None),
])
def test_medium_aus_layername(layer, erwartet):
    assert medium(layer) == erwartet


def test_tga_layer_und_beschreibung():
    from app.cad.medien import nur_ebene
    assert ist_tga_layer("A_411_OBJEKT") and ist_tga_layer("K_412_TWK")
    assert beschreibung("kg445s") == {"name": "445 Sicherheitsbeleuchtung", "farbe": "#2e7d32"}
    assert nur_ebene("kg444") and not nur_ebene("twk") and not nur_ebene(None)
    assert beschreibung("kg480feld")["name"] == "480 Feldgeräte" and nur_ebene("kg480ss")
    from app.gewerke import MEDIUM_GEWERK
    assert MEDIUM_GEWERK["kg480feld"] == MEDIUM_GEWERK["kg480ss"] == "msr"
    assert not ist_tga_layer("000_BLO_AKS_KN_S") and not ist_tga_layer("A-WA-CONC")
    assert beschreibung("twk") == {"name": "Trinkwasser kalt", "farbe": "#2e7d32"}
    assert beschreibung("gibtsnicht")["name"] == "Sonstige Leitung"


@pytest.mark.parametrize("layer, anzahl, erwartet", [
    ("K_412_TWK", {"PROXY": 5, "POLYLINE": 5}, "leitung"),
    ("A_411_SW_HOCH", {"LINE": 3, "INSERT": 2}, "leitung"),
    ("K_412_TWK_ISO", {"PROXY": 5, "POLYLINE": 5}, "aus"),     # Dämmung doppelt das Rohr
    ("A_411_TEXT", {"LINE": 10, "MTEXT": 4}, "aus"),
    ("A_411_BEMASSUNG", {"DIMENSION": 9}, "aus"),
    ("A_411_OBJEKT", {"LWPOLYLINE": 4}, "linie"),
    ("A_411_ARMATUREN", {"LINE": 4}, "linie"),                  # TGA-Layer ohne Medium
    ("A-WA-CONC", {"LINE": 200}, "aus"),                        # Architektur-Hintergrund im TGA-Plan
    ("000_CAFM", {"INSERT": 30}, "aus"),
    ("A_411_SW_STRANGBEZ", {"LINE": 12}, "aus"),                # Beschriftungslinien
    ("Hotel$0$411_Abwasser", {"LINE": 50}, "aus"),              # gebundene Fremdzeichnung
    ("Hotel$0$000_Linien fett", {"LINE": 50}, "aus"),
    ("2D-NovaObj-W_412_TWK", {"LINE": 14, "ELLIPSE": 2}, "linie"),   # Objekt, kein Rohr
    ("A_412_TWK_UFH_OJEKT", {"LINE": 3}, "linie"),
    ("H_435_FL_TIEFKUEHLUNGISO", {"PROXY": 5}, "aus"),             # Dämmung ohne Trenner
    ("A_435_BEGLEIT-HZG", {"LINE": 4}, "linie"),                # Heizband: TGA, aber kein Rohr
    ("K_432_ZULUFT", {"PROXY": 5, "POLYLINE": 5}, "leitung"),
    ("K_432_PROMAT", {"PROXY": 5}, "aus"),                       # Brandschutzbekleidung doppelt den Kanal
    ("A_431_SUELA_BRANDSCHUTZ", {"PROXY": 5}, "linie"),          # Klappen
])
def test_layer_vorschlag_tga(layer, anzahl, erwartet):
    assert schlage_vor_tga(layer, anzahl, False) == erwartet


@pytest.mark.parametrize("layer, art, erwartet", [
    ("H_445_BELEUCHTUNG", "tga-elt", "leitung"),
    ("K_444_INSTALLATIONSGERAETE", "tga-elt", "leitung"),       # Geräte sind hier die Ebene, nicht grau
    ("A_444_INSTALLATIONSGERAETE-TEXT", "tga-elt", "aus"),
    ("G_440_Kommentare und Fragen", "tga-elt", "aus"),
    ("W_444_INSTALLATION-BEM", "tga-elt", "aus"),
    ("A_431_RWA-INSTALLATION", "tga-elt", "linie"),             # fremde KG ohne Medium bleibt grau
    ("H_480_Feldgeraete", "tga-msr", "leitung"),                # GA-Themen: Symbole sind die Ebene
    ("K_480_MSR_Schraffur Regelzonen", "tga-msr", "leitung"),
    ("K_480_Text", "tga-msr", "aus"),
    ("000_BLO_AKS_GA", "tga-msr", "aus"),                       # AKS-Etiketten: über den AKS-Import
    # eingebundener Verteilerplan: eigene KG an, fremde KG und Architektur aus
    ("XY-07-Verteilerplan$0$K_444_UNTERVERTEILER-AV", "tga-elt", "leitung"),
    ("XY-07-Verteilerplan$0$A_443_NSHV-STARKSTROM-allgemein", "tga-elt", "leitung"),
    ("XY-07-Verteilerplan$0$A_444_VERLEGESYSTEME-TEXT", "tga-elt", "aus"),
    ("XY-07-Verteilerplan$0$A_451_TELEKOMMUNIKATION", "tga-elt", "aus"),
    ("XY-07-Verteilerplan$0$A_451_TELEKOMMUNIKATION", "tga-fm", "leitung"),
    ("XY-07-Verteilerplan$0$A-WA-CONC", "tga-elt", "aus"),
    ("XY-07-Verteilerplan$0$412_inv-h-mrlv-Wasser Saniobjekte", "tga-san", "aus"),   # Architekt, kein Planer-Layer
    ("XY-07-Verteilerplan$0$K_444_UNTERVERTEILER-AV", "tga-san", "aus"),
    ("XY-07-Verteilerplan$0$K_444_UNTERVERTEILER-AV", None, "aus"),
])
def test_layer_vorschlag_kostengruppen(layer, art, erwartet):
    assert schlage_vor_tga(layer, {"LINE": 10, "INSERT": 3}, False, None, art) == erwartet


def test_layer_vorschlag_tga_ausgeschaltet():
    assert schlage_vor_tga("K_412_TWK", {"LINE": 3}, False, {"aus": True, "gefroren": False}) == "aus"


def _proxy(layer, ersatz):
    """Stellvertreter für ACAD_PROXY_ENTITY (ezdxf kann keine Proxy-Grafik schreiben)."""
    return SimpleNamespace(dxftype=lambda: "ACAD_PROXY_ENTITY",
                           dxf=SimpleNamespace(get=lambda k, d=None: {"layer": layer}.get(k, d)),
                           virtual_entities=lambda: iter(ersatz))


def test_proxy_ersatzgrafik_zaehlt_als_linie():
    doc = ezdxf.new()
    rohr = doc.modelspace().add_polyline3d([(0, 0, 2800), (5000, 0, 2800), (5000, 3000, 2800)])   # Layer „0“
    leser = _Leser(doc)
    leser.entity(_proxy("K_412_TWK", [rohr]), None, 0)
    leser.entity(_proxy("K_412_TWK", []), None, 0)           # ohne Ersatzgrafik
    d = leser.layer["K_412_TWK"]
    assert len(d.seg_array()) == 2 and d.anzahl["PROXY"] == 1
    assert leser.proxies == 1


def _rohr_netz(msp, von, bis, radius=50):
    """Rohrstück als Polyface-Netz (Zylindermantel) – so liefern die EPH-Proxys ihre Grafik."""
    return forms.cylinder_2p(count=16, radius=radius, base_center=von, top_center=bis).render_polyface(msp)


def test_netz_draufsicht_rohr_fallleitung_formstueck():
    doc = ezdxf.new()
    msp = doc.modelspace()
    # waagerechtes Rohr (leicht geneigt wie eine Abwasserleitung) → Achse mit Höhe beider Enden
    seg = netz_draufsicht(_netz_punkte(_rohr_netz(msp, (0, 0, 3000), (5000, 2000, 2950))))
    assert seg.shape == (1, 6)
    enden = sorted([(seg[0, 0], seg[0, 1], seg[0, 4]), (seg[0, 2], seg[0, 3], seg[0, 5])])
    assert np.allclose(enden, [(0, 0, 3000), (5000, 2000, 2950)], atol=1)
    # senkrechtes Rohr (Fallleitung) → Kreis mit Rohrradius oben + senkrechte Achse
    seg = netz_draufsicht(_netz_punkte(_rohr_netz(msp, (800, 900, 0), (800, 900, 3350), radius=60)))
    kreis, achse = seg[:12], seg[12:]
    assert len(achse) == 1 and np.allclose(np.hypot(kreis[:, 0] - 800, kreis[:, 1] - 900), 60, atol=0.5)
    assert np.allclose(kreis[:, 4:], 3350, atol=1)
    assert np.allclose(achse[0, :4], [800, 900, 800, 900], atol=1) and np.allclose(sorted(achse[0, 4:]), [0, 3350], atol=1)
    # kurzes, dickes Formstück → Umriss von oben (geschlossen) auf mittlerer Höhe
    seg = netz_draufsicht(_netz_punkte(_rohr_netz(msp, (0, 0, 1000), (40, 0, 1000), radius=50)))
    assert len(seg) >= 4 and np.allclose(seg[0, :2], seg[-1, 2:4])
    assert np.allclose(seg[:, 4:], 1000, atol=1)


def test_lueftungs_proxy_als_umriss():
    """Lüftungsteile (CATS_LUFT_…) immer als Umriss von oben – auch ein langes gerades Stück,
    das sonst als Achse käme –, in 3D als Kasten; Rohre anderer Klassen bleiben Achse."""
    doc = ezdxf.new()
    msp = doc.modelspace()
    seg = netz_draufsicht(_netz_punkte(_rohr_netz(msp, (0, 0, 3000), (5000, 0, 3000), radius=200)), umriss=True)
    kanten = seg[np.isclose(seg[:, 0], seg[:, 2]) & np.isclose(seg[:, 1], seg[:, 3])]
    n = (len(seg) - len(kanten)) // 2
    unten, oben = seg[:n], seg[n:2 * n]
    assert n >= 4 and len(kanten) >= 3 and np.allclose(unten[0, :2], unten[-1, 2:4])
    assert np.allclose(unten[:, :4], oben[:, :4]) and np.allclose(kanten[:, :2], kanten[:, 2:4])
    z0, z1 = unten[0, 4], oben[0, 4]
    assert z0 < 2850 and z1 > 3150 and np.allclose(unten[:, 4:], z0) and np.allclose(oben[:, 4:], z1)
    assert np.allclose(kanten[:, 4], z0) and np.allclose(kanten[:, 5], z1)
    # flaches Teil (alle Punkte auf einer Höhe) bleibt ein Umriss
    flach = np.array([(0, 0, 500), (1000, 0, 500), (1000, 400, 500), (0, 400, 500)], dtype=float)
    assert netz_draufsicht(flach, umriss=True).shape == (4, 6)
    # Rechteckkanal: senkrechte Kanten genau an den vier Ecken
    kasten = np.array([(x, y, z) for x in (0, 2000) for y in (0, 400) for z in (2600, 3000)], dtype=float)
    seg = netz_draufsicht(kasten, umriss=True)
    senk = seg[np.isclose(seg[:, 0], seg[:, 2]) & np.isclose(seg[:, 1], seg[:, 3])]
    assert len(seg) == 12 and sorted(map(tuple, senk[:, :2].round())) == [(0, 0), (0, 400), (2000, 0), (2000, 400)]
    for klasse, erwartet in (("CATS_LUFT_KT", 4), ("CATSSANROHR1", 1)):
        leser = _Leser(doc)
        leser.proxy_klasse = lambda e, k=klasse: k
        leser.entity(_proxy("K_432_ZULUFT", [_rohr_netz(msp, (0, 0, 3000), (5000, 0, 3000), radius=200)]), None, 0)
        assert (len(leser.layer["K_432_ZULUFT"].seg_array()) >= 4) == (erwartet == 4)
        assert leser.netz_teile[0][1] == klasse and not leser._umriss


def test_netz_draufsicht_entartet(monkeypatch):
    # nicht konvergierende SVD → Umriss statt Abbruch; ungültige Koordinaten fallen weg
    def kaputt(*a, **k):
        raise np.linalg.LinAlgError("SVD did not converge")
    monkeypatch.setattr(np.linalg, "svd", kaputt)
    punkte = [(0, 0, 0), (1000, 0, 0), (1000, 50, 0), (0, 50, 0), (np.nan, 1, 1)]
    seg = netz_draufsicht(np.array(punkte, dtype=float))
    assert seg is not None and seg.shape == (4, 6) and np.isfinite(seg).all()


def test_proxy_netz_wird_achse_netz_sonst_ignoriert():
    doc = ezdxf.new()
    msp = doc.modelspace()
    leser = _Leser(doc)
    leser.entity(_proxy("A_411_SW_HOCH", [_rohr_netz(msp, (0, 0, 300), (4000, 0, 300))]), None, 0)
    d = leser.layer["A_411_SW_HOCH"]
    assert len(d.seg_array()) == 1 and np.allclose(d.hoehen_array(), [[300, 300]], atol=1)
    # dasselbe Netz ohne Proxy (3D-Möbel o. Ä.) bleibt draußen
    leser.entity(_rohr_netz(msp, (0, 0, 0), (4000, 0, 0)), None, 0)
    assert len(leser.layer["0"].seg_array()) == 0


def test_hoehen_nur_wo_bekannt():
    doc = ezdxf.new()
    leser = _Leser(doc)
    leser.entity(doc.modelspace().add_line((0, 0), (1, 0), dxfattribs={"layer": "K_412_TWK"}), None, 0)
    d = leser.layer["K_412_TWK"]
    assert d.hoehen_array() is None                                  # ohne Netze keine Höhen
    d.neu_mit_hoehe(np.array([[0, 0, 2, 0, 2.5, 2.4]]))
    hz = d.hoehen_array()
    assert hz.shape == (2, 2) and np.isnan(hz[0]).all() and hz[1].tolist() == [2.5, 2.4]


def test_bereinige_segmente_mit_hoehen():
    seg = np.array([[0, 0, 1, 0], [1, 0, 0, 0], [5, 5, 5, 5], [5, 5, 5, 5], [2, 2, 3, 2], [2, 2, 3, 2]], dtype=float)
    hz = np.array([[1, 2], [2, 1], [0, 3], [0, 0], [np.nan, np.nan], [np.nan, np.nan]])
    s, z = bereinige_segmente(seg, hz)
    zeilen = sorted(zip(map(tuple, s.tolist()), map(tuple, z.tolist())), key=str)
    # umgedrehte Dublette mit getauschten Höhen = eins; senkrechte Fallleitung bleibt (von oben ein Punkt),
    # ein Punkt ohne Höhenunterschied fällt weg; Dubletten ohne Höhe = eins, Höhe bleibt NaN
    assert len(zeilen) == 3
    assert ((0, 0, 1, 0), (1, 2)) in zeilen and ((5, 5, 5, 5), (0, 3)) in zeilen
    ohne = [zz for ss, zz in zeilen if ss == (2, 2, 3, 2)]
    assert len(ohne) == 1 and np.isnan(ohne[0]).all()


def _baue_tga_plan(pfad) -> None:
    """Kleiner TGA-Plan in m: Architektur-Hintergrund, zwei Leitungen, Beschriftung."""
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = 6
    msp = doc.modelspace()
    for i in range(60):                                          # genug Wandsegmente für die Ausdehnung
        msp.add_line((i * 0.5, 0), (i * 0.5 + 0.5, 0), dxfattribs={"layer": "A-WA-CONC"})
    msp.add_line((0, 0), (0, 20), dxfattribs={"layer": "A-WA-CONC"})
    msp.add_lwpolyline([(2, 2), (12, 2), (12, 8)], dxfattribs={"layer": "K_412_TWK"})
    msp.add_line((3, 3), (13, 3), dxfattribs={"layer": "A_411_SW_HOCH"})
    msp.add_line((3, 4), (13, 4), dxfattribs={"layer": "K_412_TWK_ISO"})
    msp.add_text("TW DN 50", dxfattribs={"layer": "K_412_TEXT", "height": 0.25}).set_placement((4, 2.2))
    doc.saveas(pfad)


def test_ansicht_mit_leitungen(tmp_path):
    pfad = tmp_path / "tga.dxf"
    _baue_tga_plan(pfad)
    meta = speichere_roh(lese_dxf(str(pfad)), tmp_path / "roh")
    config = {"K_412_TWK": "leitung", "A_411_SW_HOCH": "leitung", "A-WA-CONC": "aus", "K_412_TWK_ISO": "aus"}
    _, header = baue_ansicht(tmp_path / "roh", meta, config, Transformation())
    leitungen = {g["layer"]: g for g in header["gruppen"] if g["rolle"] == "leitung"}
    assert leitungen["K_412_TWK"]["medium"] == "twk" and leitungen["K_412_TWK"]["sn"] == 2
    assert leitungen["A_411_SW_HOCH"]["medium"] == "sw"
    assert header["medien"]["twk"] == {"name": "Trinkwasser kalt", "farbe": "#2e7d32", "segmente": 2}
    assert set(header["medien"]) == {"twk", "sw"}
    assert not any(g["layer"] == "A-WA-CONC" for g in header["gruppen"])
    assert header["hoehen"] == 0 and not any("z0" in g for g in header["gruppen"])   # keine Rohrnetze


def test_ansicht_mit_leitungshoehen(tmp_path):
    pfad = tmp_path / "tga.dxf"
    _baue_tga_plan(pfad)
    erg = lese_dxf(str(pfad))
    # wie aus Proxy-Netzen: Rohr unter der Decke mit Gefälle, Fallleitung (von oben ein Punkt)
    erg.layer["K_412_TWK"].neu_mit_hoehe(np.array([[2, 5, 10, 5, 2.8, 2.7], [6, 6, 6, 6, -0.5, 3.0]]))
    meta = speichere_roh(erg, tmp_path / "roh")
    assert next(l for l in meta["layer"] if l["name"] == "K_412_TWK")["mit_hoehe"] == 2
    config = {"K_412_TWK": "leitung", "A_411_SW_HOCH": "leitung", "A-WA-CONC": "aus", "K_412_TWK_ISO": "aus"}
    daten, header = baue_ansicht(tmp_path / "roh", meta, config, Transformation(faktor=2.0))
    twk = next(g for g in header["gruppen"] if g["layer"] == "K_412_TWK")
    sw = next(g for g in header["gruppen"] if g["layer"] == "A_411_SW_HOCH")
    assert twk["sn"] == 4 and "z0" not in sw and header["hoehen"] == 4
    h2, seg, tri, hz = lese_ansicht(daten, mit_hoehen=True)
    assert h2 == header
    stuecke = {tuple(np.round(seg[twk["s0"] + i], 3)): hz[twk["z0"] + i] for i in range(twk["sn"])}
    assert np.allclose(stuecke[(4, 10, 20, 10)], [5.6, 5.4])          # Höhe mit Einheitenfaktor
    assert np.allclose(sorted(stuecke[(12, 12, 12, 12)]), [-1.0, 6.0])
    ohne = [z for s, z in stuecke.items() if s not in {(4, 10, 20, 10), (12, 12, 12, 12)}]
    assert len(ohne) == 2 and np.isnan(ohne).all()                      # Polylinie ohne Höhe
    # Rolle „linie“: Höhen fallen weg
    _, header = baue_ansicht(tmp_path / "roh", meta, {**config, "K_412_TWK": "linie"}, Transformation())
    assert header["hoehen"] == 0


def test_tga_plan_ueber_api(client, tmp_path):
    gid = client.post("/api/geschosse", json={"gebaeude_id": 1, "name": "Erdgeschoss", "kurz": "EG"}).json()["id"]
    pfad = tmp_path / "tga.dxf"
    _baue_tga_plan(pfad)
    with open(pfad, "rb") as f:
        r = client.post("/api/plaene", data={"geschoss_id": gid, "art": "tga-san"}, files={"datei": ("tga.dxf", f)})
    assert r.status_code == 202, r.text
    plan = warte_auf_plan(client, r.json()["id"])
    assert plan["status"] == "fertig", plan
    rollen = {l["name"]: l["rolle"] for l in plan["meta"]["layer"]}
    assert rollen["K_412_TWK"] == "leitung" and rollen["A_411_SW_HOCH"] == "leitung"
    assert rollen["A-WA-CONC"] == "aus" and rollen["K_412_TWK_ISO"] == "aus" and rollen["K_412_TEXT"] == "aus"
    assert all(l["vorschlag"] == rollen[l["name"]] for l in plan["meta"]["layer"])

    eg = next(g for g in client.get("/api/szene").json()["geschosse"] if g["id"] == gid)
    assert eg["plan"] is None                                    # kein Architekturplan
    assert [(p["id"], p["art"]) for p in eg["tga"]] == [(plan["id"], "tga-san")]
    assert eg["tga"][0]["ansicht_hash"] == plan["ansicht_hash"]

    # Rolle „leitung“ lässt sich setzen und landet in der Ansicht
    r = client.patch(f"/api/plaene/{plan['id']}", json={"layer_config": {"A_411_SW_HOCH": "aus", "K_412_TWK_ISO": "leitung"}})
    assert r.status_code == 200, r.text
    r = client.patch(f"/api/plaene/{plan['id']}", json={"layer_config": {"A_411_SW_HOCH": "rohr"}})
    assert r.status_code == 422


def test_shell_punkte_wie_ezdxf():
    """Schnelles Lesen der Proxy-Netze (SHELL) liefert dieselben Punkte in derselben Reihenfolge
    wie ezdxf (Polyface + optimize): je Fläche höchstens vier Ecken, doppelte Lagen zusammen."""
    import struct

    from ezdxf.proxygraphic import ProxyGraphic

    from app.cad.dxf_lesen import _netz_punkte, shell_punkte
    ecken = [(0, 0, 0), (1000, 0, 0), (1000, 50, 0), (0, 50, 0), (0, 0, 30), (1000, 0, 30),
             (1000, 0, 30.0000001), (500, 25, 60), (7, 7, 7)]        # doppelt (6 = 5), 8 nur als 5. Ecke
    flaechen = [[0, 1, 2, 3], [4, 5, 6, 1], [2, 7, 3], [-5, 0, 1, 2, 3, 8]]
    werte = []
    for f in flaechen:
        k, *idx = f if f[0] < 0 else [len(f), *f]
        werte += [k, *idx]
    daten = (struct.pack("<L", len(ecken)) + b"".join(struct.pack("<3d", *e) for e in ecken)
             + struct.pack("<L", len(werte)) + struct.pack(f"<{len(werte)}l", *werte)
             + struct.pack("<3L", 0, 0, 0))                                 # keine Kanten-/Flächen-/Punkt-Merkmale
    erwartet = _netz_punkte(ProxyGraphic(b"", dxfversion="AC1027").shell(daten))
    neu = shell_punkte(daten)
    assert neu.shape == erwartet.shape == (7, 3) and np.allclose(neu, erwartet)
