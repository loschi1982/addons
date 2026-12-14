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
    logins = 0
    abgelaufen = False          # nächste Anfrage mit Token → 401 (Token abgelaufen)
    kaputt = False              # Zeitreihen → 500
    anfragen: list = []
    pakete: list = []           # Anzahl Zähler je Zeitreihen-Anfrage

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
            return self._json(200, {"items": ZAEHLER, "total": len(ZAEHLER)})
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
