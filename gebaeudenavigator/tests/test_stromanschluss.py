"""Stromkreis ↔ Gerät: Anschluss-Symbole aus dem Starkstromplan (nur erfundene Anlagen, Verteiler und Kreise)."""

from __future__ import annotations

import json
import uuid

import pytest

from app import db, em_zuordnung, fluss, netz, stromanschluss as sa
from app.cad.geraete import normal, stromkreise, verteiler_von


def _namen(arten):
    return [a.name for a in arten]


@pytest.mark.parametrize("text, erwartet", [
    ("DLE", ["Durchlauferhitzer"]), ("Anschluss Durchlauferhitzer 21 kW", ["Durchlauferhitzer"]),
    ("E2_Anschluss_DLE", ["Durchlauferhitzer"]), ("Anschl. Hygienespuelung", ["Hygienespülung"]),
    ("Hygienespülung", ["Hygienespülung"]), ("WC-Spülkasten", ["Hygienespülung"]),
    ("ULK 2,1kW", ["Umluftkühler"]), ("Kühlung", ["Umluftkühler"]), ("Split-Gerät", ["Splitgerät"]),
    ("Pumpe", ["Pumpe"]), ("Wärmepumpe", []), ("Rohrventilator", ["Ventilator"]), ("Ventilatorkonvektor", []),
    ("Rohrbegleitheizung 200 W", ["Rohrbegleitheizung"]), ("RS-Vorhang", ["Rauchschutzvorhang"]),
    ("Steckdose 2-fach", []), ("Handlauf", []), ("Kühlungsraum", []), ("", []),
])
def test_text_nennt_geraeteart(text, erwartet):
    assert _namen(sa.arten_text(text)) == erwartet


def test_art_des_bauteils():
    assert _namen(sa.arten_bauteil("WSA095DWE001DLE001", "egal")) == ["Durchlauferhitzer"]
    assert _namen(sa.arten_bauteil("KAE901UKS001UKG001", "egal")) == ["Umluftkühler", "Splitgerät"]
    assert sa.arten_bauteil("WSA095KWL001SRV001", "Durchlauferhitzer") == ()        # die AKS gilt, nicht der Typname
    assert _namen(sa.arten_bauteil("LH-0007", "Umwälzpumpe")) == ["Pumpe"]
    assert _namen(sa.arten_bauteil("LH-0008", "Durchlauferhitzer 21 kW")) == ["Durchlauferhitzer"]
    assert sa.arten_bauteil("LH-0009", "Schieber") == ()


class Haus:
    """Ein Gebäude mit zwei Geschossen, einem Verteiler 00-X1A und frei setzbaren Bauteilen und Symbolen."""

    def __init__(self, client):
        self.client = client
        self.gid = client.get("/api/gebaeude").json()[0]["id"]
        with db.verbindung() as c:
            self.eg, self.og = (c.execute(
                "INSERT INTO geschosse (gebaeude_id, name, kurz, sortierung, hoehe_m, geschosshoehe_m) VALUES (?,?,?,?,?,4)",
                (self.gid, k, k, i, 4 * i)).lastrowid for i, k in enumerate(("E0", "O1")))
            self.plan = {g: c.execute("INSERT INTO plaene (geschoss_id, art, dateiname, sha256, status, aktiv, hochgeladen_am) "
                                      "VALUES (?, 'tga-elt', 'p.dxf', '', 'fertig', 1, 'x')", (g,)).lastrowid
                         for g in (self.eg, self.og)}
            self.typen = {r["schluessel"]: r["id"] for r in c.execute("SELECT id, schluessel FROM bauteiltypen")}
        # leeres Leitungsnetz (Haus nur mit Starkstromplan); „stand“ je Test eigen, sonst greift der Zwischenspeicher
        netz.ordner(self.gid).mkdir(parents=True, exist_ok=True)
        (netz.ordner(self.gid) / "netz.json").write_text(json.dumps({"stand": uuid.uuid4().hex, "medien": {}}), encoding="utf-8")
        self.uv = self.bauteil("NSA901UNV001", 50, 50, typ="uv", felder={"Verteiler": "00-X1A"})

    def bauteil(self, kennung, x, y, geschoss=None, typ="schieber", felder=None):
        with db.verbindung() as c:
            return c.execute("INSERT INTO bauteile (gebaeude_id, kennung, name, typ_id, geschoss_id, x, y, z, zugang, felder, "
                             "erstellt_am, geaendert_am) VALUES (?,?,?,?,?,?,?,1,'frei',?,'x','x')",
                             (self.gid, kennung, f"Teil {kennung}", self.typen[typ], geschoss or self.eg, x, y,
                              json.dumps(felder or {}))).lastrowid

    def symbol(self, x, y, geschoss=None, block="Inst_230V_Anschluss", ebene="kg444", **attribute):
        g = geschoss or self.eg
        kreise = stromkreise(attribute)
        with db.verbindung() as c:
            sid = c.execute("INSERT INTO geraete (geschoss_id, plan_id, ebene, layer, block, name, x, y, stromkreis, attribute) "
                            "VALUES (?,?,?,'L',?,'230 V Anschluss',?,?,?,?)",
                            (g, self.plan[g], ebene, block, x, y, kreise[0] if kreise else "", json.dumps(attribute))).lastrowid
            c.executemany("INSERT INTO geraet_kreise (geraet_id, nr, stromkreis, verteiler) VALUES (?,?,?,?)",
                          [(sid, i, normal(k), verteiler_von(k)) for i, k in enumerate(kreise)])
            return sid

    def versorgt(self, von, zu, quelle=None):
        with db.verbindung() as c:
            return c.execute("INSERT INTO verknuepfungen (von_id, zu_id, art, erstellt_am, quelle) VALUES (?,?,'versorgt','x',?)",
                             (von, zu, quelle)).lastrowid

    def finde(self, geschoss=None):
        with db.verbindung() as c:
            return {b: (a.geraet_id, a.kreise) for b, a in sa.finde(c, self.gid, geschoss).items()}

    def paare(self):
        with db.verbindung() as c:
            return sa.verknuepfungen(c, self.gid)

    def strom(self):
        with db.verbindung() as c:
            return {(r["von_id"], r["zu_id"]): r["id"] for r in c.execute("SELECT * FROM verknuepfungen WHERE quelle='strom'")}

    def karte(self, bid):
        return self.client.get(f"/api/bauteile/{bid}").json()

    def kette(self, bid, richtung):
        return {k["id"] for k in self.client.get(f"/api/bauteile/{bid}/kette", params={"richtung": richtung}).json()["knoten"]} - {bid}


@pytest.fixture
def h(client):
    return Haus(client)


def test_symbol_und_bauteil_finden_zusammen(h):
    dle = h.bauteil("WSA095DWE001DLE001", 0, 0)
    hys = h.bauteil("WSA095KWL001HYS001", 10, 0)
    fern = h.bauteil("WSA095DWE001DLE002", 20, 0)
    anderes = h.bauteil("WSA095KWL001SRV001", 0, 0.1)
    oben = h.bauteil("WSA095DWE001DLE003", 30, 0, geschoss=h.og)
    s1 = h.symbol(1, 0, SKN1="00-X1A-1", INFO="DLE 21 kW")
    s2 = h.symbol(10.5, 0, block="Inst_Anschluss Hygienespuelung", SKN1="00-X1A-2")       # Art steht nur im Blocknamen
    h.symbol(21.6, 0, SKN1="00-X1A-3", INFO="DLE")                                           # 1,6 m: zu weit
    h.symbol(30, 0, SKN1="00-X1A-4", INFO="DLE")                                             # anderes Geschoss
    h.symbol(0, 0.2, SKN1="00-X1A-5", INFO="Steckdose")                                      # näher, sagt aber nichts
    h.symbol(0, 0.3, INFO="DLE")                                                             # ohne Stromkreis
    h.symbol(0, 0.3, SKN1="00-X1A-6", RAUM="DLE")                                            # nur Angabe zur Lage
    h.symbol(0, 0.3, ebene="kg445", SKN1="00-X1A-7", INFO="DLE")                             # Leuchte
    assert h.finde() == {dle: (s1, ("00-X1A-1",)), hys: (s2, ("00-X1A-2",))}
    assert h.finde(h.og) == {} and set(h.finde(h.eg)) == {dle, hys}
    assert not {fern, anderes, oben} & set(h.finde())


def test_vergabe_nach_abstand_je_symbol_einmal(h):
    a, b = h.bauteil("WSA095DWE001DLE001", 0, 0), h.bauteil("WSA095DWE001DLE002", 1.2, 0)
    nah = h.symbol(1.0, 0, SKN1="00-X1A-1", INFO="DLE")                # liegt näher an b
    assert h.finde() == {b: (nah, ("00-X1A-1",))}
    naeher = h.symbol(1.3, 0, SKN1="00-X1A-2", SKN2="00-X1A-3", INFO="DLE")                  # nimmt b, das erste bleibt für a
    assert h.finde() == {b: (naeher, ("00-X1A-2", "00-X1A-3")), a: (nah, ("00-X1A-1",))}


def test_stromkreis_von_hand_gilt(h):
    dle = h.bauteil("WSA095DWE001DLE001", 0, 0, felder={"Stromkreis": "00-x1a-9"})
    h.symbol(0.5, 0, SKN1="00-X1A-1", INFO="DLE")
    assert h.finde() == {}
    assert h.paare() == {(h.uv, dle): "Stromkreis 00-X1A-9 laut Plan"}
    assert h.karte(dle)["stromanschluss"] is None                      # steht schon als Feld in der Karte


def test_kleine_unterverteilung_gibt_strom_weiter(h):
    """Feld „Stromkreis“ an einem Elektro-Bauteil: gewöhnliche Zuleitung, die Kette geht weiter."""
    klein = h.bauteil("NSA901UNV002", 40, 50, typ="uv", felder={"Verteiler": "00-X2A", "Stromkreis": "00-X1A-9"})
    dle = h.bauteil("WSA095DWE001DLE001", 0, 0, felder={"Stromkreis": "00-X2A-1"})
    hinter = h.bauteil("WSA095KWL001SRV001", 0, -5)
    h.versorgt(dle, hinter)
    erg = fluss.abgleichen(h.gid)
    assert (erg["plan"], erg["strom"]) == (1, 1) and set(h.strom()) == {(klein, dle)}
    assert h.kette(dle, "auf") == {klein, h.uv} and h.kette(h.uv, "ab") == {klein, dle}
    assert h.kette(hinter, "auf") == {dle}


def test_abgleich_karte_und_geloeste_verknuepfung(h):
    dle = h.bauteil("WSA095DWE001DLE001", 0, 0)
    ohne_uv = h.bauteil("WSA095DWE001DLE002", 10, 0)
    s = h.symbol(0.6, 0.8, SKN1="00-X1A-1", INFO="DLE 21 kW")
    h.symbol(10, 1, SKN1="00-Y9A-1", INFO="DLE")                       # Verteiler ist kein Bauteil
    erg = fluss.abgleichen(h.gid)
    assert (erg["strom"], erg["strom_neu"], erg["plan"]) == (1, 1, 0)
    assert set(h.strom()) == {(h.uv, dle)}
    k = h.karte(dle)
    assert k["verknuepfungen"][0]["quelle"] == "strom" and "00-X1A-1" in k["verknuepfungen"][0]["notiz"]
    sk = k["stromanschluss"]
    assert (sk["geraet_id"], sk["text"], sk["abstand"]) == (s, "DLE 21 kW", 1.0)
    assert [(x["stromkreis"], x["verteiler"], x["bauteil"]["id"]) for x in sk["kreise"]] == [("00-X1A-1", "00-X1A", h.uv)]
    sk = h.karte(ohne_uv)["stromanschluss"]
    assert [(x["stromkreis"], x["bauteil"]) for x in sk["kreise"]] == [("00-Y9A-1", None)]
    assert h.karte(h.uv)["stromanschluss"] is None

    erg = fluss.abgleichen(h.gid)
    assert (erg["strom"], erg["strom_neu"], erg["strom_entfernt"]) == (1, 0, 0)

    # gelöst: kommt nicht wieder, auch die Karte behauptet den Stromkreis nicht mehr
    assert h.client.delete(f"/api/verknuepfungen/{h.strom()[(h.uv, dle)]}").status_code == 200
    assert fluss.abgleichen(h.gid)["strom"] == 0 and h.strom() == {}
    assert h.karte(dle)["stromanschluss"] is None


def test_symbol_weg_verknuepfung_weg_hand_bleibt(h):
    a, b = h.bauteil("WSA095DWE001DLE001", 0, 0), h.bauteil("WSA095DWE001DLE002", 10, 0)
    h.symbol(0, 1, SKN1="00-X1A-1", INFO="DLE")
    h.symbol(10, 1, SKN1="00-X1A-2", INFO="DLE")
    von_hand = h.versorgt(h.uv, b)
    assert fluss.abgleichen(h.gid)["strom"] == 1 and set(h.strom()) == {(h.uv, a)}
    with db.verbindung() as c:
        c.execute("DELETE FROM geraete")
    erg = fluss.abgleichen(h.gid)
    assert (erg["strom"], erg["strom_entfernt"]) == (0, 1)
    with db.verbindung() as c:
        assert [r["id"] for r in c.execute("SELECT id FROM verknuepfungen")] == [von_hand]


def test_strom_endet_am_geraet(h):
    """Der Verteiler schaltet den Durchlauferhitzer ab, sperrt aber keinen Schieber vor oder hinter ihm."""
    vor, hinter = h.bauteil("WSA095KWL001SRV001", 0, 5), h.bauteil("WSA095KWL001SRV002", 0, -5)
    dle = h.bauteil("WSA095DWE001DLE001", 0, 0)
    haupt = h.bauteil("NSA901NHV001", 60, 50, typ="hv")
    h.symbol(0, 1, SKN1="00-X1A-1", INFO="DLE")
    h.versorgt(vor, dle)
    h.versorgt(dle, hinter)
    h.versorgt(haupt, h.uv)
    fluss.abgleichen(h.gid)
    assert h.kette(dle, "auf") == {vor, h.uv, haupt}                   # am Gerät: Wasser und Strom, samt Hauptverteiler
    assert h.kette(hinter, "auf") == {dle, vor}                        # dahinter: kein Verteiler
    assert h.kette(h.uv, "ab") == {dle} and h.kette(haupt, "ab") == {h.uv, dle}
    assert h.kette(vor, "ab") == {dle, hinter}

    # Schema und Plan zeichnen nur die Absperrkette
    szene = h.client.get("/api/szene", params={"gebaeude_id": h.gid}).json()
    assert {(v["von_id"], v["zu_id"]) for v in szene["verknuepfungen"]} == {(vor, dle), (dle, hinter), (haupt, h.uv)}


def test_zweiter_weg_ueber_die_leitung_bleibt(h):
    """Hängt das Gerät auch über eine andere Verknüpfung am Verteiler, geht die Kette dort weiter."""
    dle, hinter = h.bauteil("WSA095DWE001DLE001", 0, 0), h.bauteil("WSA095KWL001SRV002", 0, -5)
    zwischen = h.bauteil("WSA095KWL001SRV003", 5, 5)
    h.versorgt(h.uv, dle, "strom")
    h.versorgt(h.uv, zwischen)
    h.versorgt(zwischen, dle)
    h.versorgt(dle, hinter)
    assert h.kette(h.uv, "ab") == {dle, zwischen, hinter}
    assert h.kette(hinter, "auf") == {dle, zwischen, h.uv}


def test_geraete_und_stromkreis_karte(h):
    dle = h.bauteil("WSA095DWE001DLE001", 0, 0)
    s = h.symbol(0, 1, SKN1="00-X1A-1", INFO="DLE")
    steckdose = h.symbol(3, 0, SKN1="00-X1A-1")
    assert h.client.get(f"/api/geraete/{s}").json()["anschluss"] == {
        "id": dle, "kennung": "WSA095DWE001DLE001", "name": "Teil WSA095DWE001DLE001", "abstand": 1.0}
    assert h.client.get(f"/api/geraete/{steckdose}").json()["anschluss"] is None
    d = h.client.get("/api/geraete/stromkreis", params={"gebaeude_id": h.gid, "stromkreis": "00-x1a-1"}).json()
    assert d["versorgt"] == [dle] and d["bauteile"] == [] and len(d["geraete"]) == 2


def test_em_vorschlaege_ohne_stromkreise(h):
    """Ein Stromzähler vor dem Verteiler bekommt nicht die Wörter des Wassernetzes hinter dem Durchlauferhitzer."""
    z = h.bauteil("NSA901ELZ001", 55, 50, typ="zaehler")
    dle = h.bauteil("WSA095DWE001DLE001", 0, 0)
    h.versorgt(z, h.uv)
    liste = [{"id": 1, "name": "Z 1", "nummer": "", "art": "electricity", "einheit": "kWh", "ort": "Wäscherei", "eltern_id": None,
              "virtuell": False}]

    def rechne():
        with db.verbindung() as c:
            return em_zuordnung.vorschlaege(c, h.gid, liste, {})

    with db.verbindung() as c:
        c.execute("UPDATE bauteile SET name='Durchlauferhitzer Wäscherei' WHERE id=?", (dle,))
    vorher = rechne()
    v = h.versorgt(h.uv, dle, "strom")
    assert rechne() == vorher and vorher["vorschlaege"] == 0
    with db.verbindung() as c:                                         # Gegenprobe: eine andere Verknüpfung zählt
        c.execute("UPDATE verknuepfungen SET quelle=NULL WHERE id=?", (v,))
    assert [e["vorschlag"] for e in rechne()["offen"]] == [z]
