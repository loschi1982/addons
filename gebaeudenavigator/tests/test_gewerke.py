"""Gewerke nach DIN 276: Schlüssel, alte Freitexte, Rangfolge je Bauteil, Szene."""

from __future__ import annotations

import json
import sqlite3

import pytest


def test_normalisiere_kg_medien():
    from app import gewerke
    assert [gewerke.normalisiere(x) for x in ("HLS", "Sanitär", " elt ", "MSR", "RLT", "BAU", "FÖR", "hzg", "", None, "xyz")] == [
        "san", "san", "elt", "msr", "rlt", "bau", "foer", "hzg", "", "", ""]
    assert (gewerke.aus_kg("412"), gewerke.aus_kg("42x"), gewerke.aus_kg("444"), gewerke.aus_kg("481"), gewerke.aus_kg("")) == (
        "san", "hzg", "elt", "msr", "")
    # erstes Medium nach der Reihenfolge in MEDIEN; „sonstige“ verrät nichts
    assert gewerke.aus_medien(["heizung", "tww"]) == "san"
    assert gewerke.aus_medien(["hzg_vl"]) == "hzg" and gewerke.aus_medien(["luft"]) == "rlt"
    assert gewerke.aus_medien(["kaelte_rl"]) == "klt" and gewerke.aus_medien(["kaeltemittel"]) == "klt"
    assert {gewerke.aus_medien([m]) for m in ("zuluft", "abluft", "aussenluft", "fortluft", "umluft", "entrauchung")} == {"rlt"}
    assert gewerke.aus_medien(["sonstige"]) is None and gewerke.aus_medien([]) is None
    assert set(gewerke.MEDIUM_GEWERK.values()) <= gewerke.SCHLUESSEL
    assert set(gewerke.ART_GEWERK.values()) <= gewerke.SCHLUESSEL
    # Kälte eigenes Gewerk: alte Texte, KG 435, Anlagenname in KG 43x
    assert [gewerke.normalisiere(x) for x in ("Kälte", "KLT", "Lüftung / Kälte", "Klima")] == ["klt", "klt", "rlt", "rlt"]
    assert (gewerke.aus_kg("435"), gewerke.aus_kg("434"), gewerke.aus_kg("431", "Kälteversorgung Nord"),
            gewerke.aus_kg("430", "Rückkühlwerk"), gewerke.aus_kg("431", "Zuluftanlage"), gewerke.aus_kg("412", "Kühlwasser")) == (
        "klt", "rlt", "klt", "klt", "rlt", "san")


def test_sql_normalisiere_wie_python():
    from app import gewerke
    conn = sqlite3.connect(":memory:")
    for text in ("HLS", "hls", "Sanitär", "SANITÄR", "Lüftung", "LÜFTUNG", "Heizung", "ga", "GLT", "Kälte", "KLT", "x", ""):
        sql = conn.execute(f"SELECT {gewerke.sql_normalisiere('?')}".replace("lower(trim(?))", "lower(trim(:t))"),
                           {"t": text}).fetchone()[0]
        assert sql == gewerke.normalisiere(text), text


def _gid(client):
    return client.get("/api/gebaeude").json()[0]["id"]


def _typ(client, schluessel):
    return next(t for t in client.get("/api/typen").json() if t["schluessel"] == schluessel)


def _bauteil(client, geschoss, typ_id, anlage_id=None, **extra):
    r = client.post("/api/bauteile", json={"name": "B", "typ_id": typ_id, "geschoss_id": geschoss, "x": 0, "y": 0,
                                           "zugang": "frei", "anlage_id": anlage_id, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _szene_bauteil(client, bid):
    return next(b for b in client.get("/api/szene").json()["bauteile"] if b["id"] == bid)


def test_rangfolge_und_eingaben(client):
    from app import db
    gid = _gid(client)
    g = client.post("/api/geschosse", json={"gebaeude_id": gid, "name": "EG", "kurz": "EG"}).json()["id"]
    # Anlage „Heizung“ (alter Freitext → Schlüssel), Teilanlage ohne Gewerk erbt
    heiz = client.post("/api/anlagen", json={"gebaeude_id": gid, "name": "Heizung", "gewerk": "Heizung"}).json()
    assert heiz["gewerk"] == "hzg"
    teil = client.post("/api/anlagen", json={"gebaeude_id": gid, "name": "Strang", "eltern_id": heiz["id"]}).json()
    assert client.post("/api/anlagen", json={"gebaeude_id": gid, "name": "X", "gewerk": "Quatsch"}).status_code == 422

    schieber, sonst = _typ(client, "schieber"), _typ(client, "sonstiges")
    assert schieber["gewerk"] == "san" and sonst["gewerk"] == ""
    in_anlage = _bauteil(client, g, schieber["id"], teil["id"])
    nur_typ = _bauteil(client, g, schieber["id"])
    nichts = _bauteil(client, g, sonst["id"])
    assert (in_anlage["gewerk_wirksam"], in_anlage["gewerk_quelle"], in_anlage["gewerk"]) == ("hzg", "anlage", None)
    s = {b["id"]: b for b in client.get("/api/szene").json()["bauteile"]}
    assert (s[in_anlage["id"]]["gewerk"], s[in_anlage["id"]]["gewerk_quelle"]) == ("hzg", "anlage")
    assert (s[nur_typ["id"]]["gewerk"], s[nur_typ["id"]]["gewerk_quelle"]) == ("san", "typ")
    assert (s[nichts["id"]]["gewerk"], s[nichts["id"]]["gewerk_quelle"]) == ("sonst", "sonst")

    # Anlage schlägt Netz (0.15), Netz schlägt Typ, Hand schlägt alles; "" = wieder automatisch
    with db.verbindung() as conn:
        conn.execute("UPDATE bauteile SET gewerk_netz='san' WHERE id=?", (in_anlage["id"],))
        conn.execute("UPDATE bauteile SET gewerk_netz='klt' WHERE id=?", (nur_typ["id"],))
    assert (_szene_bauteil(client, in_anlage["id"])["gewerk"], _szene_bauteil(client, in_anlage["id"])["gewerk_quelle"]) == (
        "hzg", "anlage")
    assert (_szene_bauteil(client, nur_typ["id"])["gewerk"], _szene_bauteil(client, nur_typ["id"])["gewerk_quelle"]) == (
        "klt", "netz")
    r = client.patch(f"/api/bauteile/{in_anlage['id']}", json={"version": in_anlage["version"], "gewerk": "elt"})
    assert r.status_code == 200 and (r.json()["gewerk"], r.json()["gewerk_wirksam"], r.json()["gewerk_quelle"]) == (
        "elt", "elt", "hand")
    r = client.patch(f"/api/bauteile/{in_anlage['id']}", json={"version": r.json()["version"], "gewerk": ""})
    assert (r.json()["gewerk"], r.json()["gewerk_wirksam"]) == (None, "hzg")
    assert client.patch(f"/api/bauteile/{nur_typ['id']}", json={"version": 1, "gewerk": "xyz"}).status_code == 422
    assert client.get("/api/bauteile", params={"gebaeude_id": gid}).json()[0]["gewerk"] in {"san", "hzg", "sonst"}

    # Typ-Gewerk: altes Kürzel wird umgeschrieben, Unbekanntes abgelehnt
    r = client.patch(f"/api/typen/{sonst['id']}", json={"gewerk": "ELT"})
    assert r.status_code == 200 and _typ(client, "sonstiges")["gewerk"] == "elt"
    assert _szene_bauteil(client, nichts["id"])["gewerk"] == "elt"
    assert client.patch(f"/api/typen/{sonst['id']}", json={"gewerk": "irgendwas"}).status_code == 422
    assert client.post("/api/typen", json={"name": "Neu", "gewerk": "Kälte"}).json()["gewerk"] == "klt"


def test_szene_liefert_gewerke_und_tga_gewerk(client):
    from app import db
    gid = _gid(client)
    g = client.post("/api/geschosse", json={"gebaeude_id": gid, "name": "EG", "kurz": "EG"}).json()["id"]
    # Heizungsplan mit Kälte-Leitungen (KG 435) und einem Leitungs-Layer ohne Medium
    rollen = {"H_422_VL_STATISCH": "leitung", "K_435_RL_6-12": "leitung", "X_ROHR": "leitung",
              "A_435_OBJEKT": "linie", "TEXT": "aus"}
    with db.verbindung() as conn:
        conn.execute("INSERT INTO plaene (geschoss_id, art, dateiname, sha256, aktiv, status, ansicht_hash, layer_config, "
                     "hochgeladen_am) VALUES (?, 'tga-hzg', 'h.dwg', 'x', 1, 'fertig', 'abc', ?, ?)",
                     (g, json.dumps(rollen), db.jetzt()))
    s = client.get("/api/szene").json()
    assert [x["schluessel"] for x in s["gewerke"]][:2] == ["san", "hzg"] and s["gewerke"][-1]["schluessel"] == "sonst"
    assert s["medien_gewerk"]["twk"] == "san" and s["art_gewerk"]["tga-elt"] == "elt"
    (geschoss,) = [x for x in s["geschosse"] if x["id"] == g]
    assert geschoss["tga"][0]["gewerk"] == "hzg" and geschoss["tga"][0]["gewerke"] == ["hzg", "klt"]
    assert "layer_config" not in geschoss["tga"][0]


def test_gewerke_eines_plans():
    from app import gewerke
    assert gewerke.fuer_plan("tga-san", {"K_412_TWK": "leitung", "A_435_VL_KVS": "leitung"}) == ["san", "klt"]
    assert gewerke.fuer_plan("tga-hzg", {"K_435_SL_PLUSKUEHLUNG": "leitung"}) == ["klt"]
    assert gewerke.fuer_plan("tga-rlt", {"K_432_ZULUFT": "leitung", "A_435_RL_KVS": "leitung"}) == ["rlt", "klt"]
    # ohne Leitungs-Layer oder ohne erkanntes Medium: Planart
    assert gewerke.fuer_plan("tga-hzg", {"K_435_VL_6-12": "aus"}) == ["hzg"]
    assert gewerke.fuer_plan("tga-hzg", None) == ["hzg"]
    assert gewerke.fuer_plan("tga-elt", {"X_ROHR": "leitung"}) == ["elt"]
    assert gewerke.fuer_plan("tga-xyz", {}) == ["sonst"]


@pytest.mark.parametrize("kg, erwartet", [("412", "san"), ("421", "hzg"), ("434", "rlt"), ("435", "klt"), ("", "")])
def test_aks_kg(kg, erwartet):
    from app.aks_import import _kg_info
    assert _kg_info(kg)[0] == erwartet


def test_migration_v7_kaelte_eigenes_gewerk(daten):
    """Bestehende Anlagen „Lüftung / Kälte“: Kälte-Anlagen samt Teilanlagen -> klt, RLT bleibt."""
    from app import db
    from app.config import get_settings
    s = get_settings()
    s.daten_ordner.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(s.db_pfad)
    for i, skript in enumerate(db.migrationen()[:6]):
        conn.executescript(f"BEGIN;\n{skript}\nPRAGMA user_version = {i + 1};\nCOMMIT;")
    if not conn.execute("SELECT 1 FROM gebaeude").fetchone():
        conn.execute("INSERT INTO gebaeude (name, kurz, erstellt_am) VALUES ('Test', 'T', '2026-01-01')")
    conn.execute("INSERT INTO aks_katalog (art, anlage, kuerzel, name, kg) VALUES ('anlage', 'KVA', 'KVA', 'Kühlwasser', '435')")
    conn.execute("INSERT INTO aks_katalog (art, anlage, kuerzel, name, kg) VALUES ('anlage', 'NET', 'NET', 'Datennetz', '457')")
    conn.execute("INSERT INTO aks_katalog (art, anlage, kuerzel, name, kg) VALUES ('anlage', 'STR', 'STR', 'Strom', '444')")
    gid = conn.execute("SELECT id FROM gebaeude ORDER BY id").fetchone()[0]
    def anlage(name, gewerk, eltern=None, aks=None):
        return conn.execute("INSERT INTO anlagen (gebaeude_id, name, gewerk, eltern_id, aks) VALUES (?,?,?,?,?)",
                            (gid, name, gewerk, eltern, aks)).lastrowid
    k = anlage("Kälteanlage 1", "rlt")
    kreis = anlage("Kreis 6-12", "rlt", k)
    pumpe = anlage("Pumpengruppe", "rlt", kreis)
    kva = anlage("KVA001", "rlt", aks="KVA001")
    r = anlage("Zuluftanlage", "rlt")
    kuehler = anlage("Kühler", "rlt", r)
    w = anlage("Trinkwasser", "san")
    net = anlage("NET001 Datennetz", "elt", aks="NET001")        # v8: KG 457 -> Fernmelde, Teilanlage zieht nach
    net_t = anlage("Etagenverteiler", "elt", net)
    strom = anlage("STR001 Strom", "elt", aks="STR001")
    conn.commit()
    conn.close()
    assert db.init_db() == 12
    with db.verbindung() as c:
        g = dict(c.execute("SELECT id, gewerk FROM anlagen").fetchall())
    assert [g[i] for i in (k, kreis, pumpe, kva, r, kuehler, w)] == ["klt", "klt", "klt", "klt", "rlt", "rlt", "san"]
    assert [g[i] for i in (net, net_t, strom)] == ["fm", "fm", "elt"]


def test_aks_import_teilanlage_erbt_gewerk():
    from app.aks_import import _kg_info
    # Anlage per Name Kälte, ein „Kühler“ als Komponente/Typ ohne Name bleibt nach KG
    assert _kg_info("431", "Kältezentrale")[0] == "klt" and _kg_info("431")[0] == "rlt"


def test_luft_vorgabe_beim_andocken():
    from app import gewerke
    assert gewerke.ist_luftnetz("zuluft") and gewerke.ist_luftnetz("luft")
    assert not gewerke.ist_luftnetz("twk") and not gewerke.ist_luftnetz(None)
    assert gewerke.luft_vorgabe("aks-ven", "rlt", ["Zuluftanlage", "Lüftungsanlage"]) == (True, "zuluft")
    assert gewerke.luft_vorgabe("bsk", None) == (True, None)
    assert gewerke.luft_vorgabe("aks-vvs", "rlt", ["Abluft-Fortluftkanal"]) == (True, "fortluft")
    assert gewerke.luft_vorgabe("aks-fil", "rlt", ["Außenluft"]) == (True, "aussenluft")
    assert gewerke.luft_vorgabe("aks-fil", "san", ["Trinkwasser"]) == (False, None)     # Wasserfilter
    assert gewerke.luft_vorgabe("zaehler", "klt", ["Kälteanlage"]) == (False, None)
    assert gewerke.luft_vorgabe("aks-pum", "rlt", ["Zuluftanlage"]) == (False, None)    # Erhitzer-Pumpe
    anlagen = {1: {"id": 1, "eltern_id": None, "name": "Zuluftanlage", "gewerk": "rlt"},
               2: {"id": 2, "eltern_id": 1, "name": "Abluftkanal", "gewerk": ""},
               3: {"id": 3, "eltern_id": 4, "name": "Kreis", "gewerk": ""},
               4: {"id": 4, "eltern_id": 3, "name": "Kreis", "gewerk": ""}}
    typen = {1: {"schluessel": "aks-ven"}, 2: {"schluessel": "bsk"}}
    v = gewerke.andock_vorgaben([
        {"id": 10, "typ_id": 1, "anlage_id": 2},                   # innerste Anlage nennt die Luftart
        {"id": 11, "typ_id": 2, "anlage_id": None, "gewerk": "san"},  # von Hand Sanitär → kein Luft-Bauteil
        {"id": 12, "typ_id": 2, "anlage_id": 3},                   # Anlagen im Kreis: endet trotzdem
    ], typen, anlagen)
    assert v == {10: gewerke.Vorgabe(True, "abluft"), 11: gewerke.Vorgabe(), 12: gewerke.Vorgabe(True)}


@pytest.mark.parametrize("typ,gewerk,kennung,felder,erwartet", [
    ({"schluessel": "aks-tpf", "name": "Temperaturfühler"}, "klt", "", None, True),
    ({"schluessel": "aks-dws", "name": "Druckwächter /-schalter"}, "rlt", "", None, True),
    ({"schluessel": "aks-rbg", "name": "Raumbediengerät", "gewerk": "msr"}, None, "", None, True),
    ({"schluessel": "aks-stm", "name": "Stellantrieb (-motor)"}, "hzg", "", None, True),
    ({"schluessel": "aks-unv", "name": "UNV", "gewerk": "rlt"}, None, "", None, True),
    ({"schluessel": "uv", "name": "Unterverteilung", "gewerk": "elt"}, None, "", None, True),
    ({"schluessel": "aks-xyz", "name": "XYZ", "gewerk": "fm"}, None, "", None, True),
    # Rohr und Kanal – auch mit Antrieb im Namen
    ({"schluessel": "aks-rgv", "name": "Regelventil (mit mot. Stellantrieb)"}, "klt", "", None, False),
    ({"schluessel": "aks-jsk", "name": "Jalousieklappe inkl. Endschalter"}, "rlt", "", None, False),
    ({"schluessel": "aks-ven", "name": "Ventilator inkl Antrieb"}, "rlt", "", None, False),
    ({"schluessel": "aks-vet", "name": "Verteilung"}, "hzg", "", None, False),
    ({"schluessel": "schieber", "name": "Schieber / Absperrarmatur", "gewerk": "san"}, None, "", None, False),
    # Zähler: nur Stromzähler hängen nicht am Rohr
    ({"schluessel": "zaehler", "name": "Zähler", "gewerk": "msr"}, None, "WSA901KWL001KWZ001", {"Medium": "Kaltwasser"}, False),
    ({"schluessel": "zaehler", "name": "Zähler", "gewerk": "msr"}, None, "NSI901UNV001ELZ001", None, True),
    ({"schluessel": "zaehler", "name": "Zähler", "gewerk": "msr"}, None, "X-0001", {"Medium": "Strom"}, True),
    ({"schluessel": "zaehler", "name": "Zähler", "gewerk": "msr"}, None, "X-0002", {"Medium": "Volumenstrom"}, False),
    ({"schluessel": "zaehler", "name": "Zähler", "gewerk": "msr"}, "elt", "X-0003", None, True),
])
def test_ohne_rohr(typ, gewerk, kennung, felder, erwartet):
    from app import gewerke
    assert gewerke.ohne_rohr(typ, gewerk, kennung, felder) is erwartet


def test_andock_vorgabe_none_fuer_msr():
    from app import gewerke
    typen = {1: {"schluessel": "aks-tpf", "name": "Temperaturfühler", "gewerk": "msr"},
             2: {"schluessel": "zaehler", "name": "Zähler", "gewerk": "msr"}}
    v = gewerke.andock_vorgaben([{"id": 1, "typ_id": 1, "kennung": "A"},
                                 {"id": 2, "typ_id": 2, "kennung": "B", "felder": '{"Medium": "Strom"}'},
                                 {"id": 3, "typ_id": 2, "kennung": "C", "felder": "{}"}], typen, {})
    assert v == {1: None, 2: None, 3: gewerke.Vorgabe()}


@pytest.mark.parametrize("kennung,felder,gewerk,erwartet", [
    ("ZAE901LST001KWZ901", None, None, "kaltwasser"),
    ("ZAE901LST001WWZ901", {"Medium": ""}, None, "warmwasser"),
    ("ZAE901LST001KMZ901", {"Medium": "Kälte"}, None, "kaelte"),
    ("WVA901HZK001WMZ001", {"Medium": "Wärme"}, "hzg", "waerme"),
    ("KAE901KKS001WMZ001", {"Medium": "Wärme"}, "klt", "kaelte"),            # Wärmemengenzähler der Kälteanlage
    ("RLT905ZUA001WMZ002", {"Medium": "Wärme"}, "rlt", "waerme_kaelte"),     # Erhitzer oder Kühler
    ("RLT905ZUA001KMZ002", {"Medium": "Kälte"}, "rlt", "kaelte"),
    ("KAE901KKS001WMZ002", {"Medium": "Trinkwasser kalt"}, "klt", "kaltwasser"),   # von Hand geändert zählt
    ("X-0001", {"Medium": "Fernwärme"}, "klt", "waerme"),
    ("X-0002", {"Medium": "Heizungswasser"}, None, "waerme"),
    ("X-0003", {"Medium": "Regenwasser"}, None, "regenwasser"),
    ("X-0004", {"Medium": "Abwasser"}, None, "abwasser"),
    ("X-0005", {"Medium": "Löschwasser"}, None, "loeschwasser"),
    ("X-0006", {"Medium": "Trinkwasser"}, None, "wasser"),
    ("X-0007", {"Medium": "Erdgas"}, None, "gas"),
    ("X-0008", {"Medium": "Druckluft"}, None, None),
    ("ZAE901LST001DFZ001", {"Medium": "Durchfluss"}, None, None),
    ("X-0009", None, None, None),
])
def test_zaehler_medium(kennung, felder, gewerk, erwartet):
    from app import gewerke
    from app.cad.medien import MEDIEN
    art = gewerke.zaehler_medium(kennung, felder, gewerk)
    assert art == erwartet
    v = gewerke.andock_vorgaben([{"id": 1, "typ_id": 1, "kennung": kennung, "felder": felder, "gewerk": gewerk}],
                                {1: {"schluessel": "zaehler", "name": "Zähler"}}, {})[1]
    assert v == gewerke.Vorgabe(zaehler=erwartet)
    erlaubt = {m for m in MEDIEN if gewerke.andock_rang(v, m) is not None}
    assert erlaubt and not any(gewerke.ist_luftnetz(m) for m in erlaubt)
    if art:
        assert art in gewerke.ZAEHLER_MEDIUM_NAME and gewerke.andock_rang(v, "sonstige") > 0
        assert "entlueftung" not in erlaubt and "kaeltemittel" not in erlaubt


def test_fernmelde_und_kostengruppen_ebenen():
    from app import gewerke
    assert gewerke.aus_kg("451") == "fm" and gewerke.aus_kg("444") == "elt" and gewerke.aus_kg("482") == "msr"
    assert gewerke.normalisiere("Fernmelde") == "fm" and gewerke.normalisiere("450") == "fm"
    assert gewerke.normalisiere("440") == "elt"
    assert gewerke.MEDIUM_GEWERK["kg445s"] == "elt" and gewerke.MEDIUM_GEWERK["kg457"] == "fm"
    assert gewerke.MEDIUM_GEWERK["kg480"] == "msr"
    assert gewerke.ART_GEWERK["tga-fm"] == "fm" and gewerke.ART_GEWERK["tga-msr"] == "msr"
    # Starkstromplan mit Fernmelde-Layer trägt beide Gewerke
    assert gewerke.fuer_plan("tga-elt", {"H_445_BELEUCHTUNG": "leitung", "W_452_KLINGEL": "leitung",
                                          "A-WA-CONC": "aus"}) == ["elt", "fm"]
