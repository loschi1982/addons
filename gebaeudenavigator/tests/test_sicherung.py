"""Kopien der Datenbank: nachts, von Hand, Aufräumen, Herunterladen, Zurücksetzen."""

from __future__ import annotations

import os
import sqlite3
import threading
import time
from datetime import datetime, timezone

from app import anlagennetz, auslastung, db, sicherung
from app.config import get_settings

from conftest import warte_auf_plan
from test_api import _bauteil, _geschoss


def _utc(*a) -> datetime:
    return datetime(*a, tzinfo=timezone.utc)


def _leer(sekunden=10.0) -> bool:
    ende = time.time() + sekunden
    while time.time() < ende:
        w = auslastung.warteschlange()
        if not w["aktiv"] and not w["wartend"]:
            return True
        time.sleep(0.02)
    return False


def _namen(art: str) -> list[str]:
    return sorted(p.name for p in get_settings().backup_ordner.glob(f"{art}-*.db"))


def test_kopie_ist_eine_gepruefte_datei_und_alte_werden_aufgeraeumt(client):
    _bauteil(client, _geschoss(client)["id"])
    for tag in range(1, 10):
        sicherung.kopie("nacht", _utc(2026, 12, tag, 4))
    assert _namen("nacht") == [f"nacht-2026-12-{t:02d}.db" for t in range(3, 10)]   # die letzten 7
    for i in range(4):
        sicherung.kopie("hand", _utc(2026, 12, 21, 10, i))
    assert len(_namen("hand")) == 3
    o = get_settings().backup_ordner
    assert not list(o.glob("*-wal")) and not list(o.glob("*-shm")) and not list(o.glob("*.tmp"))
    conn = sqlite3.connect(o / "nacht-2026-12-09.db")
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        assert conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT COUNT(*) FROM bauteile").fetchone()[0] == 1
    finally:
        conn.close()



def test_zwei_kopien_in_derselben_sekunde(client):
    a = sicherung.kopie("vor-ruecksetzen", _utc(2026, 12, 21, 10, 0, 0))
    b = sicherung.kopie("vor-ruecksetzen", _utc(2026, 12, 21, 10, 0, 0))
    assert a != b and a.exists() and b.exists() and b.name.endswith("-2.db")
    assert sicherung.NAME.match(b.name)
    assert sicherung.kopie("nacht", _utc(2026, 12, 21, 4)) == sicherung.kopie("nacht", _utc(2026, 12, 21, 4))

def test_nacht_ab_drei_uhr_ortszeit(client):
    assert sicherung.nacht_faellig(_utc(2026, 12, 21, 1, 30)) is None          # 02:30 Winterzeit
    assert sicherung.nacht_faellig(_utc(2026, 12, 21, 2, 0)).name == "nacht-2026-12-21.db"
    assert sicherung.nacht_faellig(_utc(2026, 7, 1, 0, 30)) is None            # 02:30 Sommerzeit
    assert sicherung.nacht_faellig(_utc(2026, 7, 1, 1, 0)).name == "nacht-2026-07-01.db"
    assert sicherung.nacht_faellig(_utc(2026, 12, 21, 23, 30)) is None         # schon 00:30 am 22.
    assert sicherung.nachts(_utc(2026, 12, 21, 9)).name == "nacht-2026-12-21.db"   # Add-on war nachts aus
    assert sicherung.nachts(_utc(2026, 12, 21, 15)) is None                    # heute schon
    assert sicherung.nacht_faellig(_utc(2026, 12, 22, 2, 5)).name == "nacht-2026-12-22.db"


def test_start_raeumt_auch_ohne_migration_auf(client):
    o = get_settings().backup_ordner
    jetzt = time.time()
    for i in range(6):
        p = o / f"vor-migration-v{i + 1}-20261201-00000{i}.db"
        p.write_bytes(b"x")
        os.utime(p, (jetzt - 1000 + i, jetzt - 1000 + i))
    alt_tmp, neu_tmp, fremd = o / "hand-1.db.tmp", o / "hand-2.db.tmp", o / "eigene.db"
    for p in (alt_tmp, neu_tmp, fremd):
        p.write_bytes(b"x")
    os.utime(alt_tmp, (jetzt - 7200, jetzt - 7200))
    db.init_db()
    assert _namen("vor-migration") == [f"vor-migration-v{i}-20261201-00000{i - 1}.db" for i in (4, 5, 6)]
    assert not alt_tmp.exists() and neu_tmp.exists() and fremd.exists()


def test_liste_kopie_von_hand_und_herunterladen(client):
    _bauteil(client, _geschoss(client)["id"])
    r = client.post("/api/sicherung")
    assert r.status_code == 201
    name = r.json()["name"]
    assert name.startswith("hand-")
    s = client.get("/api/sicherung").json()
    k = next(k for k in s["kopien"] if k["name"] == name)
    assert (k["art"], k["bauteile"], k["schema"], k["zuruecksetzbar"]) == ("hand", 1, s["schema"], True)
    assert k["stand"] and s["zurueckgesetzt"] is None and s["behalten"]["nacht"] == 7
    d = client.get(f"/api/sicherung/{name}")
    assert d.status_code == 200 and d.content.startswith(b"SQLite format 3\x00")
    assert d.headers["content-type"] == "application/octet-stream" and "attachment" in d.headers["content-disposition"]
    for falsch in ("gebaeudenavigator.db", "nacht-2020-01-01.db", "..%2Fgebaeudenavigator.db"):
        assert client.get(f"/api/sicherung/{falsch}").status_code == 404
        assert client.post(f"/api/sicherung/{falsch}/zuruecksetzen").status_code == 404


def test_zuruecksetzen_und_rueckgaengig(client, monkeypatch):
    # Vorrechnen nur zählen: der 5-s-Zeitgeber belegte bei langsamem Lauf die Warteschlange vor dem zweiten Zurücksetzen (409)
    vorrechnen = []
    monkeypatch.setattr(anlagennetz, "plane_vorrechnen", lambda verzoegerung=None: vorrechnen.append(verzoegerung))
    g = _geschoss(client)
    a = _bauteil(client, g["id"], name="Schieber alt")
    kopie = client.post("/api/sicherung").json()["name"]
    assert client.patch(f"/api/bauteile/{a['id']}", json={"version": a["version"], "name": "Schieber neu"}).status_code == 200
    b = _bauteil(client, g["id"], name="danach gesetzt")
    assert _leer()

    r = client.post(f"/api/sicherung/{kopie}/zuruecksetzen")
    assert r.status_code == 200, r.text
    erg = r.json()
    assert erg["kopie"] == kopie and erg["sicherung"].startswith("vor-ruecksetzen-")
    assert client.get(f"/api/bauteile/{a['id']}").json()["name"] == "Schieber alt"
    assert client.get(f"/api/bauteile/{b['id']}").status_code == 404
    s = client.get("/api/sicherung").json()
    assert s["zurueckgesetzt"]["kopie"] == kopie and s["zurueckgesetzt"]["benutzer"]
    assert any(k["name"] == erg["sicherung"] and k["art"] == "vor-ruecksetzen" for k in s["kopien"])
    conn = sqlite3.connect(get_settings().db_pfad)
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        conn.close()

    # rückgängig: den Stand vor dem Zurücksetzen zurückspielen
    assert _leer()
    assert client.post(f"/api/sicherung/{erg['sicherung']}/zuruecksetzen").status_code == 200
    assert client.get(f"/api/bauteile/{a['id']}").json()["name"] == "Schieber neu"
    assert client.get(f"/api/bauteile/{b['id']}").json()["name"] == "danach gesetzt"
    assert vorrechnen == [5.0, 5.0]


def test_zuruecksetzen_abgelehnt(client):
    kopie = client.post("/api/sicherung").json()["name"]
    andere = client.post("/api/sicherung").json()["name"]
    if andere == kopie:                                     # gleiche Sekunde
        time.sleep(1.1)
        andere = client.post("/api/sicherung").json()["name"]
    conn = sqlite3.connect(get_settings().backup_ordner / andere)
    conn.execute("PRAGMA user_version = 3")
    conn.close()
    k = next(k for k in client.get("/api/sicherung").json()["kopien"] if k["name"] == andere)
    assert (k["schema"], k["zuruecksetzbar"]) == (3, False)
    r = client.post(f"/api/sicherung/{andere}/zuruecksetzen")
    assert r.status_code == 409 and "anderen Version" in r.json()["detail"]

    frei, belegt = threading.Event(), threading.Event()

    def halten():
        with auslastung.schwer("halten", 1, min_frei_mb=0):
            belegt.set()
            frei.wait(30)

    t = threading.Thread(target=halten)
    t.start()
    try:
        assert belegt.wait(5)
        r = client.post(f"/api/sicherung/{kopie}/zuruecksetzen")
        assert r.status_code == 409 and "Warteschlange" in r.json()["detail"]
    finally:
        frei.set()
        t.join(10)


def test_nur_bearbeiter(client, monkeypatch):
    monkeypatch.setenv("GN_BEARBEITER", "kunze")
    assert client.get("/api/sicherung").status_code == 403
    assert client.post("/api/sicherung").status_code == 403
    assert client.get("/api/sicherung", headers={"X-Remote-User-Name": "Kunze"}).status_code == 200


def test_plaene_nach_dem_zuruecksetzen(client, test_dxf):
    g = _geschoss(client)

    def hochladen() -> int:
        with test_dxf.open("rb") as fh:
            r = client.post("/api/plaene", data={"geschoss_id": str(g["id"])}, files={"datei": ("EG.dxf", fh)})
        assert r.status_code == 202, r.text
        pid = r.json()["id"]
        assert warte_auf_plan(client, pid)["status"] == "fertig"
        assert _leer()
        return pid

    p1 = hochladen()
    p0 = hochladen()
    for q in (get_settings().plan_ordner / str(p0)).glob("quelle*"):
        q.unlink()                                          # umgewandelt, Original weg: bleibt nutzbar
    mit_plan = client.post("/api/sicherung").json()["name"]
    assert client.delete(f"/api/plaene/{p1}").status_code in (200, 204)
    erg = client.post(f"/api/sicherung/{mit_plan}/zuruecksetzen").json()
    assert erg["plaene_ohne_dateien"] == 1                   # Plan wieder da, Dateien gelöscht
    p = client.get(f"/api/plaene/{p1}").json()
    assert p["status"] == "fehler" and "neu hochladen" in p["fehlertext"]
    assert client.get(f"/api/plaene/{p0}").json()["status"] == "fertig"

    time.sleep(1.1)                                         # Namen der Kopien auf die Sekunde
    ohne_p2 = client.post("/api/sicherung").json()["name"]
    p2 = hochladen()
    assert _leer()
    erg = client.post(f"/api/sicherung/{ohne_p2}/zuruecksetzen").json()
    assert erg["ordner_ohne_eintrag"] == 1                   # seitdem hochgeladen: Ordner bleibt liegen
    ordner = get_settings().plan_ordner / str(p2)
    (ordner / "alt.txt").write_text("vom verwaisten Plan")
    p3 = hochladen()
    assert p3 == p2 and not (ordner / "alt.txt").exists()    # gleiche Nummer, Ordner frisch
