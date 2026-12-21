"""Warteschlange für schwere Arbeiten, Speicherwarten, Datengrößen (0.27.0)."""

from __future__ import annotations

import threading
import time

import pytest

from app import auslastung
from conftest import warte_auf_plan
from test_api import _geschoss


def _warte(bedingung, sekunden=5.0):
    ende = time.time() + sekunden
    while time.time() < ende:
        if bedingung():
            return True
        time.sleep(0.01)
    return False


def test_der_reihe_nach_und_einzeln():
    reihenfolge, gleichzeitig, hoechst = [], [0], [0]
    sperre = threading.Lock()
    tor = threading.Event()

    def arbeit(i):
        with auslastung.schwer("test", i, min_frei_mb=0):
            with sperre:
                gleichzeitig[0] += 1
                hoechst[0] = max(hoechst[0], gleichzeitig[0])
            if i == 0:
                tor.wait(5)                  # die erste hält den Platz, bis alle anderen warten
            reihenfolge.append(i)
            time.sleep(0.01)
            with sperre:
                gleichzeitig[0] -= 1

    threads = [threading.Thread(target=arbeit, args=(0,))]
    threads[0].start()
    assert _warte(lambda: auslastung.vor("test", 0) == 0)
    for i in range(1, 5):                       # nacheinander anstellen → feste Reihenfolge
        t = threading.Thread(target=arbeit, args=(i,))
        t.start()
        threads.append(t)
        assert _warte(lambda i=i: auslastung.vor("test", i) == i)
    w = auslastung.warteschlange()
    assert w["aktiv"]["art"] == "test" and len(w["wartend"]) == 4
    assert auslastung.wartet_schon("test", 3) and not auslastung.wartet_schon("test", 0)
    tor.set()
    for t in threads:
        t.join(5)
    assert reihenfolge == [0, 1, 2, 3, 4] and hoechst[0] == 1
    assert auslastung.warteschlange() == {"aktiv": None, "wartend": []}
    assert auslastung.vor("test", 2) is None


def test_geschachtelt_im_selben_thread_wartet_nicht():
    with auslastung.schwer("aussen", 1, min_frei_mb=0) as a:
        with auslastung.schwer("innen", 1, min_frei_mb=0) as b:
            assert b is a
    assert auslastung.warteschlange()["aktiv"] is None


def test_fehler_gibt_den_platz_frei():
    with pytest.raises(ValueError):
        with auslastung.schwer("test", "x", min_frei_mb=0):
            raise ValueError("kaputt")
    with auslastung.schwer("test", "y", min_frei_mb=0):
        pass
    assert auslastung.warteschlange() == {"aktiv": None, "wartend": []}


def test_wartet_auf_speicher(monkeypatch):
    frei = iter([100, 200, 5000])
    monkeypatch.setattr(auslastung, "speicher", lambda: {"gesamt_mb": 6000, "frei_mb": next(frei)})
    monkeypatch.setattr(auslastung, "SPEICHER_PRUEFEN_S", 0.01)
    gesehen = []
    with auslastung.schwer("test", 1, min_frei_mb=1000) as a:
        gesehen.append(a.wartet_auf_speicher)
    assert gesehen == [False]
    with pytest.raises(StopIteration):          # dreimal gefragt: 100, 200, 5000
        next(frei)
    # nie genug frei: nach MAX_SPEICHER_WARTEN_S trotzdem
    monkeypatch.setattr(auslastung, "speicher", lambda: {"gesamt_mb": 6000, "frei_mb": 10})
    monkeypatch.setattr(auslastung, "MAX_SPEICHER_WARTEN_S", 0.05)
    t0 = time.time()
    with auslastung.schwer("test", 2, min_frei_mb=1000):
        pass
    assert time.time() - t0 < 2


def test_datengroessen(tmp_path):
    k = 100_000                                   # Größen in 0,1 MB
    dateien = {"gebaeudenavigator.db": 20, "gebaeudenavigator.db-wal": 10, "plaene/7/quelle.dwg": 50,
               "plaene/7/roh.npz": 3, "plaene/7/netz.npz": 1, "plaene/7/ansicht-abc.bin.gz": 2, "plaene/7/meta.json": 1,
               "netz/1/twk.npz": 4, "backup/vor-migration-v3.db": 7, "anhaenge/1/foto.jpg": 6}
    for name, n in dateien.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(b"x" * (n * k))
    d = auslastung.datengroessen(tmp_path)
    assert {a["art"]: (a["mb"], a["dateien"]) for a in d["arten"]} == {
        "datenbank": (3.0, 2), "originale": (5.0, 1), "rohdaten": (0.4, 2), "ansichten": (0.2, 1), "plan_sonst": (0.1, 1),
        "netz": (0.4, 1), "anhaenge": (0.6, 1), "sicherungen": (0.7, 1)}
    assert [a["art"] for a in d["arten"]][:2] == ["datenbank", "originale"]      # feste Reihenfolge
    assert d["gesamt_mb"] == 10.4 and d["platte_frei_mb"] > 0 and d["platte_gesamt_mb"] >= d["platte_frei_mb"]


def test_maschine_ohne_linux_ohne_fehler():
    m = auslastung.maschine()
    assert m["kerne"] >= 1 and "warteschlange" in m


def test_api_auslastung_und_warteplatz(client):
    r = client.get("/api/diagnose/auslastung")
    assert r.status_code == 200
    a = r.json()
    assert {"kerne", "speicher", "prozess_mb", "warteschlange", "daten"} <= a.keys()
    assert any(x["art"] == "datenbank" for x in a["daten"]["arten"])
    assert "maschine" in client.get("/api/diagnose").json()


def test_plan_wartet_in_der_warteschlange(client, test_dxf):
    """Läuft schon eine schwere Arbeit, wartet die Umwandlung (Status „neu“, „1 davor“) und startet danach."""
    g = _geschoss(client)
    frei, belegt = threading.Event(), threading.Event()

    def halten():
        with auslastung.schwer("halten", 1, min_frei_mb=0):
            belegt.set()
            frei.wait(30)

    t = threading.Thread(target=halten)
    t.start()
    try:
        assert belegt.wait(5)
        with test_dxf.open("rb") as fh:
            r = client.post("/api/plaene", data={"geschoss_id": str(g["id"])}, files={"datei": ("EG.dxf", fh)})
        assert r.status_code == 202
        pid = r.json()["id"]
        assert _warte(lambda: auslastung.vor("plan", pid) == 1)
        p = client.get(f"/api/plaene/{pid}").json()
        assert (p["status"], p["vor"]) == ("neu", 1)
        assert client.post(f"/api/plaene/{pid}/konvertieren").status_code == 409     # wartet schon
    finally:
        frei.set()
        t.join(10)
    p = warte_auf_plan(client, pid)
    assert p["status"] == "fertig" and p["vor"] is None
