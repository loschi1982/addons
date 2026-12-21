"""Energiemanager-Anbindung gegen einen kleinen Fake-EM (nur lesend, Token, Einheiten, Grundlast)."""

from __future__ import annotations

import json
import threading
import time
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

PASSWORT = "geheim-123456"
M1, M2, M3 = "11111111-0000-0000-0000-000000000001", "11111111-0000-0000-0000-000000000002", "11111111-0000-0000-0000-000000000003"
M0, MV = "11111111-0000-0000-0000-000000000000", "11111111-0000-0000-0000-00000000000f"
# Baum wie EPH: (virtuelle Summe) → Hauswasserzähler M0 → Bereichszähler M1 → Unterzähler M2
ZAEHLER = [
    {"id": MV, "name": "Summe Wasser", "meter_number": "", "energy_type": "water",
     "unit": "m³", "parent_meter_id": None, "location": "", "is_virtual": True},
    {"id": M0, "name": "Hauswasserzähler", "meter_number": "", "energy_type": "water",
     "unit": "m³", "parent_meter_id": MV, "location": "", "is_virtual": False},
    {"id": M1, "name": "X01001-ANL001TEI001ZZZ101 - Trinkwasser Hauptzähler", "meter_number": "4711", "energy_type": "water",
     "unit": "m³", "parent_meter_id": M0, "location": "", "is_virtual": False},
    {"id": M2, "name": "X01001-ANL001TEI001ZZZ102 - Unterzähler", "meter_number": "", "energy_type": "water",
     "unit": "m³", "parent_meter_id": M1, "location": "", "is_virtual": False},
    {"id": M3, "name": "Strom Haus", "meter_number": "S1", "energy_type": "electricity",
     "unit": "kWh", "parent_meter_id": None, "location": "", "is_virtual": False},
]


class FakeEm(BaseHTTPRequestHandler):
    zaehler = ZAEHLER           # Zählerbaum (Tests können ihn ersetzen)
    logins = 0
    abgelaufen = False          # nächste Anfrage mit Token → 401 (Token abgelaufen)
    kaputt = False              # Zeitreihen → 500
    anfragen: list = []
    pakete: list = []           # Anzahl Zähler je Zeitreihen-Anfrage
    stundenwert = None          # (Zähler-ID, UTC-Stunde) → m³; None = feste Werte (unten)

    def log_message(self, *a):  # still
        pass

    def _json(self, code, daten):
        roh = json.dumps(daten).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(roh)))
        self.end_headers()
        self.wfile.write(roh)

    def do_POST(self):
        laenge = int(self.headers.get("Content-Length") or 0)
        daten = json.loads(self.rfile.read(laenge) or b"{}")
        if self.path == "/api/v1/auth/login":
            FakeEm.logins += 1
            if daten.get("password") != PASSWORT:
                return self._json(401, {"detail": "falsch"})
            return self._json(200, {"access_token": f"t{FakeEm.logins}", "expires_in": 1800})
        self._json(404, {})

    def do_GET(self):
        u = urlparse(self.path)
        FakeEm.anfragen.append(u.path)
        if not (self.headers.get("Authorization") or "").startswith("Bearer t"):
            return self._json(401, {})
        if FakeEm.abgelaufen:
            FakeEm.abgelaufen = False
            return self._json(401, {})
        if u.path == "/api/v1/meters/tree":
            return self._json(200, {"items": FakeEm.zaehler, "total": len(FakeEm.zaehler)})
        if u.path == "/api/v1/analytics/timeseries":
            if FakeEm.kaputt:
                return self._json(500, {})
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            FakeEm.pakete.append(len(q["meter_ids"].split(",")))
            von, bis = date.fromisoformat(q["start_date"]), date.fromisoformat(q["end_date"])
            reihen = []
            for mid in q["meter_ids"].split(","):
                punkte = []
                if q["granularity"] == "monthly":
                    d = date(von.year, von.month, 1)
                    while d <= bis:
                        m3 = {M1: 10.0, M2: 4.0}.get(mid, 0.0) * (2 if d.year == bis.year and d < date(bis.year, bis.month, 1) else 1)
                        punkte.append({"timestamp": f"{d.isoformat()}T00:00:00+00:00", "value": m3 * 10.3})
                        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
                else:
                    vorjahr = bis < date.today() - timedelta(days=200)
                    t = datetime(von.year, von.month, von.day)
                    while t.date() <= bis:
                        m3 = 0.5 if t.hour != 3 else (0.1 if vorjahr else 0.3)
                        if FakeEm.stundenwert is not None:
                            m3 = FakeEm.stundenwert(mid, t)
                        punkte.append({"timestamp": t.isoformat() + "+00:00", "value": m3 * 10.3 if mid != M3 else 1.0})
                        t += timedelta(hours=1)
                reihen.append({"meter_id": mid, "unit": "kWh", "data": punkte})
            return self._json(200, reihen)
        self._json(404, {})


@pytest.fixture
def em_server(monkeypatch):
    from app import em
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeEm)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("GN_EM_URL", f"http://127.0.0.1:{srv.server_address[1]}/")
    monkeypatch.setenv("GN_EM_BENUTZER", "gn-lesen")
    monkeypatch.setenv("GN_EM_PASSWORT", PASSWORT)
    FakeEm.logins, FakeEm.abgelaufen, FakeEm.kaputt, FakeEm.anfragen, FakeEm.pakete = 0, False, False, [], []
    FakeEm.zaehler = ZAEHLER
    FakeEm.stundenwert = None
    em.leere_zwischenspeicher()
    em._token.clear()
    yield srv
    srv.shutdown()
    em.leere_zwischenspeicher()
    em._token.clear()


def _werte(client, gid, zeit=15.0):
    """/api/em/werte bis zur fertigen Antwort (erst 202 + Fortschritt, Hintergrund-Thread)."""
    ende = time.time() + zeit
    while True:
        r = client.get("/api/em/werte", params={"gebaeude_id": gid})
        if r.status_code != 202:
            return r
        d = r.json()
        assert d["zustand"] == "laedt" and 0 <= d["fertig"] <= d["gesamt"]
        assert time.time() < ende, "EM-Werte kommen nicht"
        time.sleep(0.05)


def _zaehler_anlegen(client, felder):
    gid = client.get("/api/gebaeude").json()[0]["id"]
    g = client.post("/api/geschosse", json={"gebaeude_id": gid, "name": "EG", "kurz": "EG"}).json()["id"]
    typ = next(t["id"] for t in client.get("/api/typen").json() if t["schluessel"] == "zaehler")
    ids = [client.post("/api/bauteile", json={"name": name, "typ_id": typ, "geschoss_id": g, "x": 0, "y": 0,
                                              "zugang": "frei", "felder": {"EM-Zähler": feld}}).json()["id"]
           for name, feld in felder]
    return gid, ids


def test_schluessel_und_zuordnung():
    from app import em
    liste = [{"id": z["id"], "name": z["name"], "nummer": z["meter_number"], "schluessel": em.schluessel(z["name"])} for z in ZAEHLER]
    assert em.schluessel("X01001-ANL001TEI001ZZZ101 (vermutlich) - Text") == "X01001-ANL001TEI001ZZZ101"
    assert em.zuordnen("x01001-anl001tei001zzz101 (vermutlich)", liste)["id"] == M1
    assert em.zuordnen(M2, liste)["id"] == M2
    assert em.zuordnen("S1", liste)["id"] == M3                 # Zählernummer
    assert em.zuordnen("ZZZ101", liste) is None                 # nur Teil des Namens: kein Treffer
    assert em.zuordnen("", liste) is None


def test_nicht_eingerichtet(client):
    assert client.get("/api/info").json()["em_konfiguriert"] is False
    assert client.get("/api/em/status").json() == {"konfiguriert": False}
    assert client.get("/api/em/liste").status_code == 409


def test_werte_einheit_rest_grundlast(client, em_server):
    from app import em
    assert client.get("/api/info").json()["em_konfiguriert"] is True
    assert client.get("/api/em/status").json() == {"konfiguriert": True, "erreichbar": True, "zaehler": 5}
    liste = client.get("/api/em/liste").json()
    namen = [m["name"] for m in liste]
    assert namen == sorted(namen) and namen[0] == "Hauswasserzähler" and "schluessel" not in liste[0]

    gid, (haupt, unter, fehlt) = _zaehler_anlegen(client, [
        ("Hauptzähler", "X01001-ANL001TEI001ZZZ101 (vermutlich)"), ("Unterzähler", "X01001-ANL001TEI001ZZZ102"),
        ("Unbekannt", "GIBT-ES-NICHT")])

    w = _werte(client, gid).json()
    h = w["zaehler"][str(haupt)]
    assert h["em"]["id"] == M1 and h["em"]["einheit"] == "m³" and h["unterzaehler_em"] == 1
    # „kWh“ aus dem EM wird mit 10,3 in m³ zurückgerechnet; 12 volle Monate
    assert h["j12"] is not None and h["vj12"] is not None and h["j12"] > h["vj12"]
    assert h["unterzaehler12"] == pytest.approx(h["j12"] * 0.4) and h["rest_anteil"] == pytest.approx(60.0)
    gl = h["grundlast"]
    assert gl["aktuell"] == pytest.approx(0.3) and gl["vorjahr"] == pytest.approx(0.1)
    # Dauerlauf nur bei Unterzählern (im EM-Baum unter M1); Hauptzähler laufen nachts oft durch
    assert gl["gestiegen"] and not gl["dauerlauf"] and gl["unterzaehler"] is False
    u = w["zaehler"][str(unter)]["grundlast"]
    assert u["unterzaehler"] is True and u["dauerlauf"]
    assert w["ohne_treffer"] == {str(fehlt): "GIBT-ES-NICHT"}
    # Vorfahr ohne Bauteil (Hauswasserzähler) mit eigenen Kennzahlen; virtuelle Summe nicht
    assert set(w["vorfahren"]) == {M0} and w["vorfahren"][M0]["unterzaehler_em"] == 1

    d = client.get(f"/api/em/zaehler/{haupt}").json()
    assert len(d["monate"]) == 13 and d["monate"][-1]["laufend"]
    m0 = d["monate"][0]
    assert m0["wert"] in (pytest.approx(10.0), pytest.approx(20.0)) and m0["unterzaehler"] == pytest.approx(m0["wert"] * 0.4)
    assert d["unterzaehler"][0]["bauteil_id"] == unter and len(d["grundlast"]["tage"]) >= 20
    assert d["grundlast"]["unterzaehler"] is False and not d["grundlast"]["dauerlauf"]
    assert [x["id"] for x in d["em_eltern"]] == [M0]                    # virtuelle Summe zählt nicht
    du = client.get(f"/api/em/zaehler/{unter}").json()
    assert du["grundlast"]["dauerlauf"] is True and [x["id"] for x in du["em_eltern"]] == [M1, M0]
    assert client.get(f"/api/em/zaehler/{fehlt}").status_code == 404

    # Zwischenspeicher je Zähler: Karte und zweiter Abruf fragen den EM nicht erneut
    n = len(FakeEm.anfragen)
    assert client.get("/api/em/werte", params={"gebaeude_id": gid}).status_code == 200
    assert len(FakeEm.anfragen) == n

    # Zählerbaum → (Eltern-, Kind-Bauteil)
    from app import fluss
    assert fluss.em_paare(gid) == [(haupt, unter)]
    assert FakeEm.logins == 1
    em.leere_zwischenspeicher()


def test_werte_in_paketen_und_fehler_im_hintergrund(client, em_server, monkeypatch):
    from app import em
    monkeypatch.setattr(em, "PAKET", 1)
    gid, (haupt, unter) = _zaehler_anlegen(client, [("Haupt", "X01001-ANL001TEI001ZZZ101"), ("Unter", "X01001-ANL001TEI001ZZZ102")])
    r = client.get("/api/em/werte", params={"gebaeude_id": gid})
    # Monate: M1, M2 + Vorfahr M0 (Hauswasserzähler ohne Bauteil); Grundlast: M1, M2
    assert r.status_code == 202 and r.json()["gesamt"] == 5
    assert _werte(client, gid).status_code == 200
    # Monate je Zähler eine Anfrage, Grundlast je Zähler zwei (jetzt + Vorjahr)
    assert FakeEm.pakete == [1] * 7

    # Fehler im Hintergrund → nächste Abfrage 502 (ohne Geheimnisse), danach Pause statt neuer Anfragen
    em.leere_zwischenspeicher()
    FakeEm.kaputt = True
    assert client.get("/api/em/werte", params={"gebaeude_id": gid}).status_code == 202
    ende = time.time() + 10
    while (r := client.get("/api/em/werte", params={"gebaeude_id": gid})).status_code == 202:
        assert time.time() < ende
        time.sleep(0.05)
    assert r.status_code == 502 and "500" in r.json()["detail"] and PASSWORT not in r.text
    n = len(FakeEm.anfragen)
    assert client.get("/api/em/werte", params={"gebaeude_id": gid}).status_code == 502
    assert len(FakeEm.anfragen) == n
    em.leere_zwischenspeicher()


def test_token_abgelaufen_und_falsches_passwort(client, em_server, monkeypatch):
    from app import em
    em.zaehler_liste()
    em.leere_zwischenspeicher()
    FakeEm.abgelaufen = True
    assert len(em.zaehler_liste()) == 5 and FakeEm.logins == 2      # einmal neu angemeldet
    em.leere_zwischenspeicher()
    em._token.clear()
    monkeypatch.setenv("GN_EM_PASSWORT", "falsch-falsch")
    st = client.get("/api/em/status").json()
    assert st["erreichbar"] is False and "abgelehnt" in st["fehler"]
    assert "falsch-falsch" not in json.dumps(st) and PASSWORT not in json.dumps(st)
    r = client.get("/api/em/liste")
    assert r.status_code == 502 and "falsch" not in r.text


def test_nicht_erreichbar(client, monkeypatch):
    from app import em
    em.leere_zwischenspeicher()
    em._token.clear()
    monkeypatch.setenv("GN_EM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("GN_EM_BENUTZER", "x")
    monkeypatch.setenv("GN_EM_PASSWORT", PASSWORT)
    st = client.get("/api/em/status").json()
    assert st == {"konfiguriert": True, "erreichbar": False, "fehler": st["fehler"]} and "nicht erreichbar" in st["fehler"]
    em.leere_zwischenspeicher()


def _knoten(client, gid, **params):
    d = client.get("/api/em/schema", params={"gebaeude_id": gid, **params}).json()
    return d, {n["id"]: n for n in d["knoten"]}


def test_zaehlerschema_ohne_netz(client, em_server):
    gid, (haupt, unter, fehlt) = _zaehler_anlegen(client, [
        ("Hauptzähler", "X01001-ANL001TEI001ZZZ101"), ("Unterzähler", "X01001-ANL001TEI001ZZZ102"), ("Unbekannt", "NIX")])
    d, k = _knoten(client, gid)
    # kein Netz → alle zugeordneten Zähler; Hauswasserzähler M0 als eigener Kasten, Summe (virtuell) nicht
    assert d["medium"] is None and d["em"] == {"konfiguriert": True, "fehler": None}
    assert set(k) == {f"b{haupt}", f"b{unter}", f"em:{M0}"}
    assert k[f"em:{M0}"]["eltern"] is None and k[f"em:{M0}"]["bauteil_id"] is None
    assert k[f"b{haupt}"]["eltern"] == f"em:{M0}" and k[f"b{unter}"]["eltern"] == f"b{haupt}"
    assert k[f"b{unter}"]["em"]["id"] == M2 and not any(n["still"] for n in k.values())
    assert all(n["index"] is None for n in k.values())               # kein Bereich im Plan


def test_zaehlerschema_mit_netz(client, em_server, monkeypatch):
    from app import fluss
    from test_netz import _anlegen, _warte_netz
    monkeypatch.setattr(fluss, "plane_abgleich", lambda gid, verzoegerung=0: None)
    gid, gs, zaehler = _anlegen(client, None)
    client.get("/api/netz/bereich", params={"gebaeude_id": gid, "bauteil_id": zaehler})
    _warte_netz(client, gid)
    # Zähler im Netz ohne EM-Feld → nur das Netz
    d, k = _knoten(client, gid)
    assert d["medium"] == "twk" and list(k) == [f"b{zaehler}"]
    assert k[f"b{zaehler}"]["eltern"] is None and k[f"b{zaehler}"]["index"] == 0 and not k[f"b{zaehler}"]["still"]
    # Netz-Zähler = Unterzähler M2; Hauptzähler M1 hängt nicht im Netz → kommt aus dem EM-Teilbaum dazu
    b = client.get(f"/api/bauteile/{zaehler}").json()
    r = client.patch(f"/api/bauteile/{zaehler}", json={"version": b["version"], "felder": {"EM-Zähler": "X01001-ANL001TEI001ZZZ102"}})
    assert r.status_code == 200, r.text
    typ = next(t["id"] for t in client.get("/api/typen").json() if t["schluessel"] == "zaehler")
    haupt = client.post("/api/bauteile", json={"name": "Haupt", "typ_id": typ, "geschoss_id": gs[0], "x": 50, "y": 50,
                                               "zugang": "frei", "felder": {"EM-Zähler": "X01001-ANL001TEI001ZZZ101"}}).json()["id"]
    strom = client.post("/api/bauteile", json={"name": "Strom", "typ_id": typ, "geschoss_id": gs[0], "x": 60, "y": 50,
                                               "zugang": "frei", "felder": {"EM-Zähler": "S1"}}).json()["id"]
    d, k = _knoten(client, gid)
    assert set(k) == {f"b{zaehler}", f"b{haupt}", f"em:{M0}"} and f"b{strom}" not in k   # anderer EM-Teilbaum
    assert k[f"b{zaehler}"]["eltern"] == f"b{haupt}" and k[f"b{haupt}"]["eltern"] == f"em:{M0}"
    assert k[f"b{haupt}"]["teile"] == 0 and k[f"b{haupt}"]["index"] is None


# --- Zuordnungsvorschläge EM ↔ Bauteil (0.21.1) ------------------------------------------------

K0, K1, K2, K3, K4, KV = (f"22222222-0000-0000-0000-00000000000{i}" for i in "01234f")
KAELTE = [
    {"id": KV, "name": "Summe Kälte", "meter_number": "", "energy_type": "district_cooling", "unit": "kWh",
     "parent_meter_id": None, "location": "", "is_virtual": True},
    {"id": K0, "name": "Kälte Einspeisung", "meter_number": "", "energy_type": "district_cooling", "unit": "kWh",
     "parent_meter_id": KV, "location": "", "is_virtual": False},
    {"id": K1, "name": "X01005-ZAE901LST001KMZ011", "meter_number": "", "energy_type": "district_cooling", "unit": "kWh",
     "parent_meter_id": K0, "location": "Trafostationen 1.OG", "is_virtual": False},
    {"id": K2, "name": "X01005-ZAE901LST001KMZ012", "meter_number": "", "energy_type": "district_cooling", "unit": "kWh",
     "parent_meter_id": K0, "location": "Aufzugsmaschinenräume EG-1.OG", "is_virtual": False},
    {"id": K3, "name": "X02001-ZAE901LST007KMZ013", "meter_number": "", "energy_type": "district_cooling", "unit": "kWh",
     "parent_meter_id": None, "location": "", "is_virtual": False},
    {"id": K4, "name": "X05009-ZAE901LST001KMZ099", "meter_number": "", "energy_type": "district_cooling", "unit": "kWh",
     "parent_meter_id": None, "location": "Büros 5.OG", "is_virtual": False},
]


def test_woerter_und_geschosse():
    from app import em_zuordnung as ez
    w = ez.woerter("Aufzugsmaschinenräume 1.UG-02.OG, NSHV-Raum X01005-ZAE901LST001KMZ011")
    assert set(w) == {"aufzugs", "nshv", "raum"} and w["aufzugs"] == "aufzugsmaschinenraume"
    assert ez.woerter("Aufzugsmaschinenraum")["aufzugs"]                         # Singular ≈ Plural
    etagen = {"U1": (1, 0), "00": (2, 1), "01": (3, 2), "02": (4, 3), "05": (5, 4)}
    assert ez.geschosse_im_text("Aufzugsmaschinenräume 1.UG-02.OG", etagen) == {1, 2, 3, 4}
    assert ez.geschosse_im_text("NSHV 5.OG", etagen) == {5}
    assert ez.geschosse_im_text("EG bis 1.OG und OG05", etagen) == {2, 3, 5}
    assert ez.geschosse_im_text("Trafostationen", etagen) == set()
    assert ez.medium_bauteil("KAE901UKA001WMZ001", "klt") == "kaelte"
    assert ez.medium_bauteil("RLT901ZUA001WMZ001", "rlt") == "waerme"
    assert ez.medium_bauteil("LH-0001", "rlt") is None


def test_zuordnung_vorschlaege(client, em_server, monkeypatch):
    from app import db, fluss
    monkeypatch.setattr(fluss, "plane_abgleich", lambda gid, verzoegerung=0: None)
    FakeEm.zaehler = ZAEHLER + KAELTE
    gid = client.get("/api/gebaeude").json()[0]["id"]
    gs = {k: client.post("/api/geschosse", json={"gebaeude_id": gid, "name": k, "kurz": k, "sortierung": i}).json()["id"]
          for i, k in enumerate(["EG", "OG01", "OG02"])}
    with db.verbindung() as conn:
        for g, nr, name in [("OG01", "X-01-005", "Kältezentrale"), ("OG01", "X-01-010", "Trafostation"),
                            ("EG", "X-00-020", "Aufzugsmaschinenraum"), ("OG01", "X-01-021", "Aufzugsmaschinenraum"),
                            ("OG02", "X-02-001", "Technik")]:
            conn.execute("INSERT INTO raeume (geschoss_id, nummer, name, x, y) VALUES (?, ?, ?, 0, 0)", (gs[g], nr, name))
    typen = client.get("/api/typen").json()
    zt = next(t["id"] for t in typen if t["schluessel"] == "zaehler")
    andere = next(t["id"] for t in typen if t["schluessel"] != "zaehler")
    anl = client.post("/api/anlagen", json={"gebaeude_id": gid, "name": "Kälteanlage", "gewerk": "klt"}).json()["id"]

    def bt(kennung, g, raum, typ=zt, anlage=anl, felder=None):
        r = client.post("/api/bauteile", json={"kennung": kennung, "name": kennung, "typ_id": typ, "geschoss_id": gs[g],
                                               "x": 0, "y": 0, "raum": raum, "zugang": "frei", "anlage_id": anlage,
                                               "felder": felder or {}})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    h = bt("KAE901KKS001WMZ001", "OG01", "X-01-005", felder={"EM-Zähler": "Kälte Einspeisung"})
    a = bt("KAE901UKA001WMZ001", "OG01", "X-01-005")
    b = bt("KAE901UKA002WMZ001", "OG01", "X-01-005")
    c = bt("ZAE901LST002KMZ013", "OG02", "X-2-1", anlage=None)
    w = bt("WSA901KWL001KWZ001", "OG01", "X-01-005", anlage=None)
    u1 = bt("U1", "OG01", "X-01-010", typ=andere)
    u2 = bt("U2", "EG", "X-00-020", typ=andere)
    u3 = bt("U3", "OG01", "X-01-021", typ=andere)
    for von, zu in [(h, a), (h, b), (a, u1), (b, u2), (b, u3)]:
        assert client.post("/api/verknuepfungen", json={"von_id": von, "zu_id": zu}).status_code == 201

    d = client.get("/api/em/zuordnung", params={"gebaeude_id": gid}).json()
    e = {x["em"]["id"]: x for x in d["offen"]}
    assert KV not in e and K0 not in e                                # virtuell bzw. schon zugeordnet
    assert d["em_mit_bauteil"] == 1 and d["kandidaten"] == 4          # a, b, c, w (h hat EM)
    assert e[K1]["vorschlag"] == a and e[K1]["sicher"] and e[K1]["medium"] == "kaelte"
    g1 = " | ".join(e[K1]["kandidaten"][0]["gruende"])
    assert "trafostation" in g1 and "OG01" not in g1 and "gleicher Raum" in g1 and "KAE901KKS001WMZ001" in g1
    assert e[K2]["vorschlag"] == b and e[K2]["sicher"] and e[K2]["kandidaten"][1]["bauteil_id"] == a
    assert e[K3]["vorschlag"] == c and any("Zählernummer KMZ013" in g for g in e[K3]["kandidaten"][0]["gruende"])
    assert e[K4]["vorschlag"] is None and e[K4]["kandidaten"] == []
    assert all(k["bauteil_id"] != w for x in d["offen"] if x["medium"] == "kaelte" for k in x["kandidaten"])
    assert d["sicher"] == 3 and {x["em"]["id"] for x in d["offen"][:3]} == {K1, K2, K3}   # sichere zuerst

    # übernommen (Feld am Bauteil) → fällt aus den offenen heraus, b ist kein Kandidat mehr
    v = client.get(f"/api/bauteile/{b}").json()
    assert client.patch(f"/api/bauteile/{b}", json={"version": v["version"], "felder": {"EM-Zähler": KAELTE[3]["name"]}}).status_code == 200
    d2 = client.get("/api/em/zuordnung", params={"gebaeude_id": gid}).json()
    e2 = {x["em"]["id"]: x for x in d2["offen"]}
    assert K2 not in e2 and d2["em_mit_bauteil"] == 2 and e2[K1]["vorschlag"] == a
    assert client.get("/api/em/zuordnung", params={"gebaeude_id": 999}).status_code == 404


R1, R2, R3, R4, R5 = (f"33333333-0000-0000-0000-00000000000{i}" for i in "12345")
LUEFTUNG = [
    {"id": R5, "name": "Wärme Einspeisung", "meter_number": "", "energy_type": "heating", "unit": "kWh",
     "parent_meter_id": None, "location": "", "is_virtual": False},
    {"id": R1, "name": "X01005-ZAE901LST001WMZ021", "meter_number": "", "energy_type": "heating", "unit": "kWh",
     "parent_meter_id": R5, "location": "RLT905 Foyer 1.OG", "is_virtual": False},
    {"id": R2, "name": "X01005-ZAE901LST001WMZ022", "meter_number": "", "energy_type": "heating", "unit": "kWh",
     "parent_meter_id": R5, "location": "RLT96 Küche 1.OG", "is_virtual": False},
    {"id": R3, "name": "X01009-ZAE901LST001WMZ030", "meter_number": "", "energy_type": "heating", "unit": "kWh",
     "parent_meter_id": R5, "location": "1.OG", "is_virtual": False},
    {"id": R4, "name": "Wärme Rest", "meter_number": "", "energy_type": "heating", "unit": "kWh",
     "parent_meter_id": R5, "location": "NULL", "is_virtual": False},
]


def test_anlagen_im_text():
    from app import em_zuordnung as ez
    assert ez.anlagen_im_text("RLT905 Foyer") == [("RLT905", {"RLT905"})]
    assert ez.anlagen_im_text("RLT95 Foyer, RLT97") == [("RLT95", {"RLT095", "RLT905", "RLT950"}),
                                                         ("RLT97", {"RLT097", "RLT907", "RLT970"})]
    # Sondernummern sind genau eine Anlage
    assert ez.anlagen_im_text("Kühler RLT 93a, RLTXY9 Zul./Abl., RLT8+9") == [
        ("RLT93a", {"RLT93A"}), ("RLTXY9", {"RLTXY9"}), ("RLT8+9", {"RLT8+9"})]
    assert [g for g, _ in ez.anlagen_im_text("RLT904/908 Technik")] == ["RLT904", "RLT908"]
    assert ez.anlagen_im_text("EVU WMZ901, ZAE901LST001, DN15, X01005") == []
    assert ez.anlage_code("RLTXY9ZUA001WMZ001") == "RLTXY9" and "rltxy9" not in ez.woerter("RLTXY9 Foyer")
    assert ez.anlage_code("RLT905ZUA001") == "RLT905" and ez.anlage_code("ZAE901LST001") is None
    assert ez.standort({"ort": "NULL"}) == "" and ez.standort({"ort": " Foyer "}) == "Foyer"


def test_zuordnung_anlage_und_gleichstand(client, em_server, monkeypatch):
    from app import db, fluss
    monkeypatch.setattr(fluss, "plane_abgleich", lambda gid, verzoegerung=0: None)
    FakeEm.zaehler = ZAEHLER + LUEFTUNG
    gid = client.get("/api/gebaeude").json()[0]["id"]
    og1 = client.post("/api/geschosse", json={"gebaeude_id": gid, "name": "OG01", "kurz": "OG01", "sortierung": 0}).json()["id"]
    zt = next(t["id"] for t in client.get("/api/typen").json() if t["schluessel"] == "zaehler")
    anl = client.post("/api/anlagen", json={"gebaeude_id": gid, "name": "Lüftung", "gewerk": "rlt"}).json()["id"]

    def bt(kennung, raum):
        r = client.post("/api/bauteile", json={"kennung": kennung, "name": kennung, "typ_id": zt, "geschoss_id": og1,
                                               "x": 0, "y": 0, "raum": raum, "zugang": "frei", "anlage_id": anl})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    p5, p6, p7 = (bt(f"RLT90{i}ZUA001WMZ001", "X-01-005") for i in "567")
    q1, q2 = bt("WVA901HZK001WMZ001", "X-01-009"), bt("WVA901HZK002WMZ001", "X-01-009")

    d = client.get("/api/em/zuordnung", params={"gebaeude_id": gid}).json()
    e = {x["em"]["id"]: x for x in d["offen"]}
    assert e[R1]["vorschlag"] == p5 and e[R1]["sicher"]
    g = e[R1]["kandidaten"][0]["gruende"]
    assert "Anlage RLT905" in g and "gleicher Raum X-01-005" in g
    k6 = next(k for k in e[R1]["kandidaten"] if k["bauteil_id"] == p6)
    assert any(x.startswith("andere Anlage RLT906") for x in k6["gruende"])          # eigene Anlage passt nicht
    assert e[R2]["vorschlag"] == p6 and "Anlage RLT96 ≈ RLT906" in e[R2]["kandidaten"][0]["gruende"]
    # R3: q1 und q2 gleich gut (Raum + Geschoss) → kein Vorschlag, beide als Kandidaten
    assert e[R3]["vorschlag"] is None and e[R3]["gleichstand"] and not e[R3]["sicher"]
    assert {k["bauteil_id"] for k in e[R3]["kandidaten"][:2]} == {q1, q2}
    assert e[R3]["kandidaten"][0]["punkte"] == e[R3]["kandidaten"][1]["punkte"]
    assert e[R4]["em"]["standort"] == "" and e[R4]["vorschlag"] is None and not e[R4]["gleichstand"]
    assert d["gleichstand"] == 1 and p7 not in {x["vorschlag"] for x in d["offen"]}
    liste = {m["id"]: m for m in client.get("/api/em/liste").json()}
    assert liste[R4]["standort"] == ""


def test_zuordnung_gleiche_begriffe_anderer_anlagen(client, em_server, monkeypatch):
    """Seit 0.23.0 heißen Anlagen nach ihrem Zweck: „Küche“ in zwei Namen spricht nicht für die mit der falschen Nummer."""
    from app import fluss
    monkeypatch.setattr(fluss, "plane_abgleich", lambda gid, verzoegerung=0: None)
    FakeEm.zaehler = ZAEHLER + [_em(R1, "WMZ041", "heating", "RLT905 Küche Nordflügel 1.OG")]
    gid = client.get("/api/gebaeude").json()[0]["id"]
    g = client.post("/api/geschosse", json={"gebaeude_id": gid, "name": "OG01", "kurz": "OG01", "sortierung": 0}).json()["id"]
    zt = next(t["id"] for t in client.get("/api/typen").json() if t["schluessel"] == "zaehler")
    ids = {}
    for nr, name in ((905, "RLT905 Küche"), (906, "RLT906 Küche Nordflügel"), (907, "RLT907 Archiv")):
        a = client.post("/api/anlagen", json={"gebaeude_id": gid, "name": name, "gewerk": "rlt"}).json()["id"]
        ids[nr] = client.post("/api/bauteile", json={"kennung": f"RLT{nr}ZUA001WMZ001", "name": "Zähler", "typ_id": zt, "geschoss_id": g,
                                                     "x": 0, "y": 0, "raum": "X-01-005", "zugang": "frei", "anlage_id": a}).json()["id"]
    e = next(x for x in client.get("/api/em/zuordnung", params={"gebaeude_id": gid}).json()["offen"] if x["em"]["id"] == R1)
    assert e["vorschlag"] == ids[905] and e["sicher"]
    k = {x["bauteil_id"]: x for x in e["kandidaten"]}
    assert any(x.startswith("Begriffe: ") for x in k[ids[905]]["gruende"])
    assert 906 not in {n for n, i in ids.items() if i in k and any(x.startswith("Begriffe") for x in k[i]["gruende"])}


S1, S2, S3, S4, S5 = (f"44444444-0000-0000-0000-00000000000{i}" for i in "12345")


def _em(mid, nr, art, ort, name=None):
    return {"id": mid, "name": name or f"X01005-ZAE901LST001{nr}", "meter_number": "", "energy_type": art, "unit": "kWh",
            "parent_meter_id": None, "location": ort, "is_virtual": False}


def test_zuordnung_register_und_regelgruppe(client, em_server, monkeypatch):
    """Erhitzer, Kühler, Kreislaufverbund derselben Anlage; Zähler ohne eigene Anlage erben sie aus der Regelgruppe;
    Raum und Geschoss allein sind nie „sicher“."""
    from app import db, fluss, zusammenhaenge
    monkeypatch.setattr(fluss, "plane_abgleich", lambda gid, verzoegerung=0: None)
    FakeEm.zaehler = ZAEHLER + [
        _em(S1, "WMZ041", "heating", "RLT905 Saal 1.OG"),
        _em(S2, "WMZ042", "heating", "RLT905 KVS Saal 1.OG"),
        _em(S3, "KMZ043", "cooling", "RLT905 Saal 1.OG"),
        _em(S4, "KMZ044", "cooling", "RLTXY9 Küche 2.OG", "X02001-ZAE901LST002KMZ044"),
        _em(S5, "WMZ045", "heating", "OG03", "X03001-ZAE901LST003WMZ045"),
    ]
    gid = client.get("/api/gebaeude").json()[0]["id"]
    gs = {k: client.post("/api/geschosse", json={"gebaeude_id": gid, "name": k, "kurz": k, "sortierung": i}).json()["id"]
          for i, k in enumerate(["OG01", "OG02", "OG03"])}
    typen = {t["schluessel"]: t["id"] for t in client.get("/api/typen").json()}

    def bt(kennung, g, raum, typ="zaehler"):
        r = client.post("/api/bauteile", json={"kennung": kennung, "name": kennung, "typ_id": typen[typ], "geschoss_id": gs[g],
                                               "x": 0, "y": 0, "raum": raum, "zugang": "frei"})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    erh, kuehl, kvs = (bt(f"RLT905ZUA001WMZ00{i}", "OG01", "X-01-005") for i in "123")
    bt("RLT905ZUA001KUH001", "OG01", "X-01-005", "sonstiges")
    fremd = bt("ZAE901LST002KMZ001", "OG02", "X-02-001")             # Zähler der Zähleranlage …
    ukg = bt("RLTXY9UMK001UKG001", "OG02", "X-02-001", "sonstiges")  # … misst laut Plan diesen Umluftkühler
    nur_ort = bt("WVA901HZK001WMZ001", "OG03", "X-03-001")
    with db.verbindung() as conn:
        zusammenhaenge.abgleichen(conn, gid)
    client.post("/api/verknuepfungen", json={"von_id": fremd, "zu_id": ukg, "art": "misst"})

    e = {x["em"]["id"]: x for x in client.get("/api/em/zuordnung", params={"gebaeude_id": gid}).json()["offen"]}
    assert (e[S1]["vorschlag"], e[S2]["vorschlag"], e[S3]["vorschlag"]) == (erh, kvs, kuehl)
    assert e[S1]["sicher"] and e[S2]["sicher"] and e[S3]["sicher"]
    assert "Register 003 Kreislaufverbund" in e[S2]["kandidaten"][0]["gruende"]
    k3 = next(k for k in e[S1]["kandidaten"] if k["bauteil_id"] == kvs)
    assert "anderes Register 003 Kreislaufverbund" in k3["gruende"]
    assert kuehl not in {k["bauteil_id"] for k in e[S1]["kandidaten"]}                  # Kühler misst Kälte
    assert e[S4]["vorschlag"] == fremd and e[S4]["sicher"] and "Anlage RLTXY9" in e[S4]["kandidaten"][0]["gruende"]
    assert e[S5]["kandidaten"][0]["bauteil_id"] == nur_ort and not e[S5]["sicher"]      # nur Raum + Geschoss


def _lastgang(client, params, zeit=30.0):
    """/api/em/lastgang bis zur fertigen Antwort (erst 202 + Fortschritt in Stücken)."""
    ende = time.time() + zeit
    erste = None
    while True:
        r = client.get("/api/em/lastgang", params=params)
        if erste is None:
            erste = r.status_code
        if r.status_code != 202:
            return r, erste
        d = r.json()
        assert d["zustand"] == "laedt" and 0 <= d["fertig"] <= d["gesamt"]
        assert time.time() < ende, "Lastgang kommt nicht"
        time.sleep(0.05)


def test_lastgang(client, em_server):
    import base64

    import numpy as np

    from app import em, lastgang
    gid, (b1,) = _zaehler_anlegen(client, [("Hauptzähler", "X01001-ANL001TEI001ZZZ101")])
    heute = date.today()
    sprung = heute - timedelta(days=100)

    def wert(mid, t):
        # nachts (UTC 1–3 Uhr) 0 bzw. ab dem Sprungtag 0,3 m³/h, tags 2 m³/h, kleine Schwankung je Tag
        nacht = 0.3 if lastgang.ortszeit(t.isoformat()).date() >= sprung else 0.0     # ab dem Ortstag
        return nacht + (2.0 + 0.01 * (t.toordinal() % 7) if 6 <= t.hour < 20 else 0.0) + (0.0 if t.hour in (1, 2, 3) else 0.05)
    FakeEm.stundenwert = staticmethod(wert).__func__
    r, erste = _lastgang(client, {"em_id": M1, "gebaeude_id": gid})
    assert erste == 202 and r.status_code == 200, r.text
    d = r.json()
    von, bis = em.lastgang_zeitraum(heute)
    assert d["em"]["id"] == M1 and d["einheit"] == "m³" and d["leistung_einheit"] == "m³/h"
    assert d["bauteil_id"] == b1 and d["von"] == von.isoformat() and d["bis"] == bis.isoformat()
    assert [e["id"] for e in d["eltern"]] == [M0]                 # virtuelle Summe zählt nicht
    assert [k["id"] for k in d["kinder"]] == [M2] and d["kinder"][0]["bauteil_id"] is None
    assert d["aufloesung"] == "stunde" and len(d["tage"]["datum"]) == em.LASTGANG_TAGE
    m = np.frombuffer(base64.b64decode(d["stunden"]), dtype="<f4").reshape(em.LASTGANG_TAGE, 24)
    # nur die Stunde 2 am Tag der Umstellung auf Sommerzeit fehlt (die gibt es nicht)
    maerz = [i for i, t in enumerate(d["tage"]["datum"]) if t == lastgang._letzter_sonntag(int(t[:4]), 3).isoformat()]
    assert maerz and np.isnan(m).sum() == len(maerz) and all(np.isnan(m[i, 2]) for i in maerz)
    # Einheit zurückgerechnet (EM liefert „kWh“ = m³ × 10,3), Grundlast springt am Sprungtag
    assert max(v for v in d["tage"]["max"] if v is not None) == pytest.approx(0.3 + 2.06 + 0.05, abs=0.001)
    assert [s["datum"] for s in d["spruenge"]["min"]] == [sprung.isoformat()]
    assert d["spruenge"]["min"][0]["nachher"] == pytest.approx(0.3, abs=0.001)
    # Stücke zu höchstens LASTGANG_STUECK Tagen, ein Zähler je Anfrage, ab dem Vortag (Ortszeit)
    stuecke = em._stuecke(von, bis)
    assert FakeEm.pakete == [1] * len(stuecke) and len(stuecke) == -(-(em.LASTGANG_TAGE + 1) // em.LASTGANG_STUECK)
    assert stuecke[0][0] == von - timedelta(days=1) and stuecke[-1][1] == bis
    # zweiter Aufruf aus dem Zwischenspeicher, auch ohne Gebäude
    r2 = client.get("/api/em/lastgang", params={"em_id": M1})
    assert r2.status_code == 200 and r2.json()["bauteil_id"] is None and len(FakeEm.pakete) == len(stuecke)
    assert lastgang.leistung_einheit(r2.json()["einheit"]) == "m³/h"
    # unbekannter Zähler, Strom in kWh
    assert client.get("/api/em/lastgang", params={"em_id": "gibt-es-nicht"}).status_code == 404
    r3, _ = _lastgang(client, {"em_id": M3})
    assert r3.json()["leistung_einheit"] == "kW" and r3.json()["eltern"] == []


def test_lastgang_fehler_und_nicht_eingerichtet(client, em_server, monkeypatch):
    FakeEm.kaputt = True
    r, erste = _lastgang(client, {"em_id": M2})
    assert erste == 202 and r.status_code == 502 and "500" in r.json()["detail"]
    assert PASSWORT not in r.text
    # Fehlerpause: kein neuer Versuch, bis sie abgelaufen ist
    n = len(FakeEm.anfragen)
    assert client.get("/api/em/lastgang", params={"em_id": M2}).status_code == 502 and len(FakeEm.anfragen) == n
    monkeypatch.delenv("GN_EM_URL")
    assert client.get("/api/em/lastgang", params={"em_id": M2}).status_code == 409


def test_kurz_fuer_begehung(client, em_server):
    """Zähler in Sichtweite: 13 Monate mit Vorjahr und 12-Monats-Verbrauch, nur Monatswerte (keine Stundenwerte)."""
    gid, (haupt, ohne_em) = _zaehler_anlegen(client, [("Hauptzähler", "X01001-ANL001TEI001ZZZ101"), ("Fremd", "GIBT-ES-NICHT")])
    zeitreihen = lambda: sum(1 for a in FakeEm.anfragen if a == "/api/v1/analytics/timeseries")
    r = client.get(f"/api/em/kurz/{haupt}")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["bauteil_id"] == haupt and d["em"]["id"] == M1 and d["em"]["einheit"] == "m³"
    assert len(d["monate"]) == 13 and d["monate"][-1]["laufend"] and not any(m["laufend"] for m in d["monate"][:-1])
    monate = [m["monat"] for m in d["monate"]]
    assert monate == sorted(monate) and len(set(monate)) == 13
    assert all(m["wert"] is not None and m["vorjahr"] is not None for m in d["monate"])
    assert d["j12"] > d["vj12"] and d["aenderung"] == pytest.approx((d["j12"] - d["vj12"]) / d["vj12"] * 100, abs=0.1)
    assert zeitreihen() == 1                                  # eine Monatsanfrage, kein Lastgang/keine Grundlast
    assert client.get(f"/api/em/kurz/{haupt}").json() == d and zeitreihen() == 1   # Zwischenspeicher
    fremd = client.get(f"/api/em/kurz/{ohne_em}").json()                 # kein 404: Begehung fragt jeden Zähler
    assert fremd["em"] is None and "GIBT-ES-NICHT" in fremd["grund"]
    assert client.get("/api/em/kurz/999999").status_code == 404
    g = client.get(f"/api/bauteile/{haupt}").json()["geschoss_id"]
    leer = client.post("/api/bauteile", json={"name": "Ohne Feld", "typ_id": 1, "geschoss_id": g, "x": 0, "y": 0,
                                              "zugang": "frei"}).json()["id"]
    assert client.get(f"/api/em/kurz/{leer}").json()["em"] is None
    FakeEm.kaputt = True
    from app import em
    em.leere_zwischenspeicher()
    assert client.get(f"/api/em/kurz/{haupt}").status_code == 502
