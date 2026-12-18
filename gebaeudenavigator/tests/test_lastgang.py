"""Lastgang: Ortszeit (eigene Sommerzeitregel), Tageswerte, Datenqualität, Sprünge – nur synthetische Reihen."""

from __future__ import annotations

import base64
from datetime import date, datetime, timedelta

import numpy as np
import pytest

from app import lastgang as lg


def _iso(t: datetime) -> str:
    return t.isoformat() + "+00:00"


def stunden(von: date, bis: date, wert, ohne=()):
    """UTC-Stundenwerte, die die Ortstage von…bis ganz abdecken; ``wert(ortszeit, tag_index)``."""
    out = []
    t = datetime.combine(von - timedelta(days=1), datetime.min.time())
    ende = datetime.combine(bis + timedelta(days=1), datetime.min.time())
    while t < ende:
        lokal = lg.ortszeit(_iso(t))
        i = (lokal.date() - von).days
        if 0 <= i <= (bis - von).days and lokal.date() not in ohne:
            v = wert(lokal, i)
            if v is not None:
                out.append((_iso(t), v))
        t += timedelta(hours=1)
    return out


# ---------------------------------------------------------------------------
# Ortszeit
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("ts, erwartet", [
    ("2026-01-15T10:00:00+00:00", datetime(2026, 1, 15, 11)),
    ("2026-07-01T10:00:00+00:00", datetime(2026, 7, 1, 12)),
    ("2026-07-01T12:00:00+02:00", datetime(2026, 7, 1, 12)),     # EM mit Ortszeit-Versatz
    ("2026-01-15T10:00:00Z", datetime(2026, 1, 15, 11)),
    ("2026-01-15T10:00:00", datetime(2026, 1, 15, 11)),          # ohne Versatz = UTC
    # Sommerzeit 2026: 29.03. 01:00 UTC bis 25.10. 01:00 UTC
    ("2026-03-29T00:59:00+00:00", datetime(2026, 3, 29, 1, 59)),
    ("2026-03-29T01:00:00+00:00", datetime(2026, 3, 29, 3, 0)),
    ("2026-10-25T00:30:00+00:00", datetime(2026, 10, 25, 2, 30)),
    ("2026-10-25T01:30:00+00:00", datetime(2026, 10, 25, 2, 30)),
    ("2025-03-30T01:00:00+00:00", datetime(2025, 3, 30, 3, 0)),   # 2025: letzter Sonntag = 30.03.
    ("2024-10-27T00:59:00+00:00", datetime(2024, 10, 27, 2, 59)),
])
def test_ortszeit(ts, erwartet):
    assert lg.ortszeit(ts) == erwartet


def test_ortszeit_unlesbar():
    assert lg.ortszeit("gestern") is None


def test_leistung_einheit():
    assert lg.leistung_einheit("kWh") == "kW"
    assert lg.leistung_einheit("MWh") == "MW"
    assert lg.leistung_einheit("m³") == "m³/h"
    assert lg.leistung_einheit("Stk") == "Stk/h"
    assert lg.leistung_einheit("") == "je Stunde"


# ---------------------------------------------------------------------------
# Tageswerte, Matrix
# ---------------------------------------------------------------------------

def _matrix(d):
    return np.frombuffer(base64.b64decode(d["stunden"]), dtype="<f4").reshape(len(d["tage"]["datum"]), 24)


def test_tageswerte_und_matrix():
    von, bis = date(2026, 1, 5), date(2026, 1, 18)
    # Ortsstunde h → 1 + h/10, dazu je Tag eine kleine Verschiebung (sonst wäre jeder Tag „gleich dem Vortag“)
    d = lg.auswerten(stunden(von, bis, lambda t, i: 1 + t.hour / 10 + i / 1000), von, bis)
    assert d["aufloesung"] == "stunde"
    t = d["tage"]
    assert t["datum"][0] == "2026-01-05" and t["datum"][-1] == "2026-01-18" and len(t["datum"]) == 14
    assert set(t["n"]) == {24} and set(t["flag"]) == {""}
    assert t["min"][0] == pytest.approx(1.0) and t["max"][0] == pytest.approx(3.3)
    assert t["mittel"][0] == pytest.approx(2.15) and t["summe"][0] == pytest.approx(51.6)
    assert t["min"][3] == pytest.approx(1.003)
    m = _matrix(d)
    assert m[0, 0] == pytest.approx(1.0) and m[0, 23] == pytest.approx(3.3)
    assert d["skala"][0] < d["skala"][1]
    assert d["qualitaet"] == {"tage": 14, "luecke": 0, "teil": 0, "ersatz": 0, "spitze": 0, "null": 0,
                              "daten_von": "2026-01-05", "daten_bis": "2026-01-18"}
    assert all(d["spruenge"][g] == [] for g in lg.GROESSEN)


def test_sommerzeit_tage():
    von, bis = date(2026, 3, 27), date(2026, 10, 27)
    d = lg.auswerten(stunden(von, bis, lambda t, i: 1.0 + t.hour + i / 1000), von, bis)
    t = d["tage"]
    i_maerz = t["datum"].index("2026-03-29")
    i_okt = t["datum"].index("2026-10-25")
    assert t["n"][i_maerz] == 23 and t["n"][i_okt] == 25 and t["n"][0] == 24
    m = _matrix(d)
    assert np.isnan(m[i_maerz, 2]) and m[i_maerz, 3] == pytest.approx(4.0 + i_maerz / 1000, abs=1e-5)
    # doppelte Stunde 02:00 im Oktober: Mittel der beiden (gleichen) Werte, die Tagessumme nimmt beide
    assert m[i_okt, 2] == pytest.approx(3.0 + i_okt / 1000, abs=1e-5)
    assert t["summe"][i_okt] == pytest.approx(sum(1.0 + h for h in range(24)) + 3.0 + 25 * i_okt / 1000, abs=1e-6)
    assert set(t["flag"]) == {""}


def test_luecke_teil_ersatz_spitze_null():
    von, bis = date(2026, 2, 1), date(2026, 3, 31)
    luecke, teil, gleich, konstant, spitze, negativ = date(2026, 2, 10), date(2026, 2, 11), date(2026, 2, 16), date(2026, 2, 20), date(2026, 3, 2), date(2026, 3, 5)
    null = [date(2026, 3, 10) + timedelta(days=k) for k in range(4)]
    kurz_null = [date(2026, 3, 20), date(2026, 3, 21)]

    def wert(t, i):
        tag = t.date()
        if tag == teil and t.hour >= 10:
            return None
        if tag == gleich:
            i -= 1                                  # Kopie des Vortags
        if tag == konstant:
            return 2.0
        if tag in null or tag in kurz_null:
            return 0.0
        if tag == spitze and t.hour == 5:
            return 1000.0
        if tag == negativ and t.hour == 5:
            return -5.0
        return 1 + 0.1 * ((t.hour * 7 + i * 3) % 11)

    d = lg.auswerten(stunden(von, bis, wert, ohne={luecke}), von, bis)
    t = d["tage"]
    f = dict(zip(t["datum"], t["flag"]))
    assert f[luecke.isoformat()] == "luecke" and t["n"][t["datum"].index(luecke.isoformat())] == 0
    assert f[teil.isoformat()] == "teil"
    assert f[gleich.isoformat()] == "ersatz" and f[konstant.isoformat()] == "ersatz"
    assert f[spitze.isoformat()] == "spitze" and f[negativ.isoformat()] == "spitze"
    assert all(f[x.isoformat()] == "null" for x in null)
    assert all(f[x.isoformat()] == "" for x in kurz_null)
    i = t["datum"].index(luecke.isoformat())
    assert t["min"][i] is None and t["summe"][i] is None
    i = t["datum"].index(teil.isoformat())
    assert t["min"][i] is None and t["summe"][i] is None and t["n"][i] == 10
    q = d["qualitaet"]
    assert (q["luecke"], q["teil"], q["ersatz"], q["spitze"], q["null"]) == (1, 1, 2, 2, 4)
    # Ausreißer verschieben die Farbskala nicht
    assert d["skala"][1] < 10


def test_nullwerte_nur_bei_stetigen_zaehlern():
    """Heizung im Sommer / Wasser nachts: 0 ist normal; nur ein Zähler mit Grundlast > 0 meldet „null“."""
    von, bis = date(2026, 5, 1), date(2026, 6, 30)
    sommer = date(2026, 6, 1)
    heizung = lg.auswerten(stunden(von, bis, lambda t, i: 0.0 if t.date() >= sommer or t.hour < 6 else 1 + i / 100), von, bis)
    assert "null" not in heizung["tage"]["flag"]
    strom = lg.auswerten(stunden(von, bis, lambda t, i: 0.0 if sommer <= t.date() < sommer + timedelta(days=5) else 5 + t.hour + i / 100), von, bis)
    assert strom["tage"]["flag"].count("null") == 5


def test_nur_tageswerte():
    von, bis = date(2026, 1, 1), date(2026, 2, 28)
    werte = [(_iso(datetime.combine(von + timedelta(days=k), datetime.min.time()) + timedelta(hours=6)), 10.0 + k % 3)
             for k in range((bis - von).days + 1)]
    d = lg.auswerten(werte, von, bis)
    assert d["aufloesung"] == "tag" and d["stunden"] is None and d["skala"] == [None, None]
    t = d["tage"]
    assert t["min"][0] is None and t["summe"][0] == 10.0 and t["summe"][1] == 11.0
    assert set(t["flag"]) == {""}


def test_leer():
    d = lg.auswerten([], date(2026, 1, 1), date(2026, 1, 10))
    assert d["aufloesung"] == "keine" and set(d["tage"]["flag"]) == {"luecke"}
    assert d["qualitaet"]["daten_von"] is None and d["stunden"] is None


def test_unbrauchbare_werte_und_zeitraum():
    von, bis = date(2026, 1, 1), date(2026, 1, 1)
    d = lg.auswerten([("kaputt", 1.0), ("2026-01-01T05:00:00+00:00", None), ("2026-01-01T06:00:00+00:00", float("nan")),
                      ("2025-12-30T05:00:00+00:00", 3.0), ("2026-01-01T07:00:00+00:00", "x"),
                      ("2026-01-01T08:00:00+00:00", 2.5)], von, bis)
    assert d["tage"]["n"] == [1]


def test_sprung_in_echten_tageswerten():
    """Wasser-Dauerlauf: Grundlast nachts 0 → 0,3 m³/h ab einem Tag, später wieder 0."""
    von, bis = date(2025, 1, 1), date(2025, 6, 30)
    an, aus = date(2025, 3, 10), date(2025, 5, 20)
    rng = np.random.default_rng(7)
    zufall = rng.uniform(0, 0.02, size=(200, 24))

    def wert(t, i):
        nacht = 0.3 if an <= t.date() < aus else 0.0
        tag = 2.0 if 7 <= t.hour < 20 else 0.0
        return nacht + tag + zufall[i, t.hour] * (t.hour != 3)

    d = lg.auswerten(stunden(von, bis, wert), von, bis)
    s = d["spruenge"]["min"]
    assert [x["datum"] for x in s] == [an.isoformat(), aus.isoformat()]
    assert s[0]["vorher"] == pytest.approx(0.0, abs=0.01) and s[0]["nachher"] == pytest.approx(0.3, abs=0.02)
    assert s[1]["aenderung"] < 0


# ---------------------------------------------------------------------------
# Sprünge in Tagesreihen
# ---------------------------------------------------------------------------

def _daten(n):
    return [(date(2026, 1, 1) + timedelta(days=k)).isoformat() for k in range(n)]


def test_sprung_mit_rauschen():
    rng = np.random.default_rng(1)
    x = np.r_[np.full(50, 1.0), np.full(60, 2.0)] + rng.normal(0, 0.05, 110)
    s = lg.spruenge(x, _daten(110))
    assert len(s) == 1 and s[0]["index"] == 50 and s[0]["datum"] == "2026-02-20"
    assert s[0]["vorher"] == pytest.approx(1.0, abs=0.05) and s[0]["nachher"] == pytest.approx(2.0, abs=0.05)
    assert s[0]["prozent"] == pytest.approx(100, abs=10)


def test_sprung_genau_auf_der_grenze():
    x = np.r_[np.zeros(40), np.full(40, 0.3), np.zeros(40)]
    s = lg.spruenge(x, _daten(120))
    assert [k["index"] for k in s] == [40, 80]
    assert s[0]["prozent"] is None and s[1]["prozent"] == pytest.approx(-100)
    # Niveau davor fast 0 → kein Prozentwert
    s = lg.spruenge(np.r_[np.full(40, 0.0002), np.full(40, 0.3)], _daten(80))
    assert len(s) == 1 and s[0]["prozent"] is None and s[0]["aenderung"] == pytest.approx(0.2998)


def test_sprung_bei_gleichmaessigen_niveaus_genau():
    """Klare Stufe mit wenig Rauschen: viele Nachbartage haben gleich viele Punkte – trotzdem der richtige Tag."""
    for seed in range(20):
        rng = np.random.default_rng(seed)
        x = np.r_[rng.uniform(0, 0.001, 60), 0.3 + rng.uniform(0, 0.01, 60)]
        assert [k["index"] for k in lg.spruenge(x, _daten(120))] == [60], seed


def test_sprung_mit_verlauf():
    """Heizkurve steigt, Verbrauch verdoppelt sich an einem Tag – der Sprungtag bleibt genau."""
    t = np.arange(150)
    x = (0.5 + t / 150) * np.where(t >= 80, 2.0, 1.0)
    s = lg.spruenge(x, _daten(150))
    assert [k["index"] for k in s] == [80]


def test_kein_sprung():
    rng = np.random.default_rng(2)
    assert lg.spruenge(1.0 + rng.normal(0, 0.05, 200), _daten(200)) == []
    assert lg.spruenge(np.r_[np.full(50, 1.0), np.full(50, 1.05)], _daten(100)) == []      # 5 %
    assert lg.spruenge(np.linspace(1.0, 1.1, 200) + rng.normal(0, 0.01, 200), _daten(200)) == []  # langsam
    assert lg.spruenge(np.full(10, 1.0), _daten(10)) == []


def test_sprung_ueber_luecke():
    x = np.r_[np.full(40, 1.0), np.full(40, 3.0)]
    x[35:45] = np.nan
    s = lg.spruenge(x, _daten(80))
    assert len(s) == 1 and 35 <= s[0]["index"] <= 45
    assert s[0]["vorher"] == 1.0 and s[0]["nachher"] == 3.0


def test_hoechstens_max_spruenge():
    x = np.concatenate([np.full(20, 1.0 if k % 2 else 3.0) for k in range(30)])
    s = lg.spruenge(x, _daten(len(x)))
    assert 0 < len(s) <= lg.MAX_SPRUENGE
    assert [k["index"] for k in s] == sorted(k["index"] for k in s)
