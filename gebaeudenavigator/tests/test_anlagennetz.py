"""Anlagen mit ihren Leitungen (0.26): welches Netzteil zu welcher Anlage gehört.

Die Stufen einzeln an kleinen künstlichen Netzen, dazu die API am synthetischen Netzhaus aus
``test_netz._anlegen`` (UG: Verteiler ─ A ─ Zähler ─ B ─ C, EG: D ─ E ─ J, F abseits mit Datenblock,
OG01: K ─ L über einen versetzten Schachtübergang).
"""

from __future__ import annotations

import base64
import time
from collections import deque
from types import SimpleNamespace

import numpy as np

from app import anlagennetz as an
from test_fluss import _schieber, ohne_timer  # noqa: F401  (Fixture)
from test_netz import _anlegen, _warte_netz


class Netz:
    """Kleines Netz: ein Teil je Strecke (x1, y1, x2, y2, z1, z2), Kanten als Paare."""

    def __init__(self, seg, kanten, geschoss=None):
        self.n = len(seg)
        self.seg = np.array(seg, dtype=np.float32)
        self.seg_knoten = np.arange(self.n)
        self.geschoss_id = np.array(geschoss or [1] * self.n)
        self.verteiler = np.zeros(self.n, dtype=bool)
        self._nb = [[] for _ in range(self.n)]
        for a, b in kanten:
            self._nb[a].append(b)
            self._nb[b].append(a)
        self.komp = np.full(self.n, -1)
        kp = 0
        for s in range(self.n):
            if self.komp[s] >= 0:
                continue
            self.komp[s] = kp
            warte = deque([s])
            while warte:
                k = warte.popleft()
                for j in self._nb[k]:
                    if self.komp[j] < 0:
                        self.komp[j] = kp
                        warte.append(j)
            kp += 1

    def nachbarn(self, k):
        return self._nb[k]


def kette(n, x0=0.0, y=0.0, z=1.0, start=0):
    """n Rohrstücke à 1 m in x-Richtung (Teile start … start+n−1) mit Kanten dazwischen."""
    seg = [(x0 + i, y, x0 + i + 1, y, z, z) for i in range(n)]
    kanten = [(start + i, start + i + 1) for i in range(n - 1)]
    return seg, kanten


def baum_der_kette(n, wurzel=0):
    """Fließbaum einer Kette ab ``wurzel`` (Eltern = Vorgänger)."""
    eltern = np.full(n, -1)
    for i in range(wurzel + 1, n):
        eltern[i] = i - 1
    for i in range(wurzel - 1, -1, -1):
        eltern[i] = i + 1
    ordnung = [wurzel] + [i for d in range(1, n) for i in (wurzel + d, wurzel - d) if 0 <= i < n]
    return SimpleNamespace(eltern=eltern, ordnung=ordnung)


def saat(n, **werte):
    s = np.full(n, -1, dtype=np.int64)
    for k, a in werte.items():
        s[int(k[1:])] = a
    return s


# ---------------------------------------------------------------------------
# Stufe 1
# ---------------------------------------------------------------------------

def test_stromauf_teilt_die_kette():
    seg, kanten = kette(6)
    n = Netz(seg, kanten)
    # Verteilung (10) am Teil 1, Kreis der Lüftung (20) ab ihrem Ventil am Teil 3
    a = an.stufe_sicher(n, baum_der_kette(6), saat(6, k1=10, k3=20), {10: 10, 20: 20})
    assert a.tolist() == [10, 10, 10, 20, 20, 20]          # Teil 0 ohne Saat stromauf: nächste Saat


def test_mehrheit_uebernimmt_das_teilnetz():
    seg, kanten = kette(10)
    n = Netz(seg, kanten)
    ob = {20: 20, 21: 20, 30: 30}
    # vier Saaten der Anlage 20 (eine davon Teilanlage 21), eine fremde Klappe (30) = 80 %
    a = an.stufe_sicher(n, baum_der_kette(10), saat(10, k2=20, k4=21, k5=30, k6=20, k8=20), ob)
    assert 30 not in a.tolist()
    assert a[5] in (21, 20) and a[4] == 21                  # feinste Anlage aus der nächsten eigenen Saat
    # drei zu eins = 75 %: keine Mehrheit, die fremde Klappe behält ihr Stück
    a = an.stufe_sicher(n, baum_der_kette(10), saat(10, k2=20, k5=30, k6=20, k8=20), ob)
    assert a[5] == 30


def test_ohne_saat_bleibt_frei():
    seg, kanten = kette(3)
    n = Netz(seg, kanten)
    assert (an.stufe_sicher(n, baum_der_kette(3), saat(3), {}) == -1).all()


# ---------------------------------------------------------------------------
# Stufe 2
# ---------------------------------------------------------------------------

def _zwei_teilnetze():
    """Teilnetz 0 (Teile 0–2, zugeordnet) und Teilnetz 1 (Teile 3–5, frei), 5 m daneben."""
    s1, k1 = kette(3)
    s2, k2 = kette(3, y=5.0, start=3)
    n = Netz(s1 + s2, k1 + k2)
    anlage = np.array([10, 10, 10, -1, -1, -1], dtype=np.int64)
    return n, anlage, np.zeros(6, dtype=bool)


def test_kennzeichnung_ordnet_teilnetz_zu():
    n, anlage, verm = _zwei_teilnetze()
    # zwei Etiketten der Anlage 20 neben dem freien Teilnetz, eines neben dem zugeordneten zählt nicht
    neu = an.stufe_kennzeichnung(n, anlage, verm, [(1, 0.5, 5.8, 20), (1, 2.5, 4.3, 21), (1, 1.0, 0.5, 30)],
                                 {20: 20, 21: 20, 30: 30})
    assert neu == 3 and anlage[3:].tolist() == [20, 20, 20] and verm.tolist() == [False] * 3 + [True] * 3


def test_kennzeichnung_ohne_mehrheit_und_zu_weit():
    n, anlage, verm = _zwei_teilnetze()
    assert an.stufe_kennzeichnung(n, anlage, verm, [(1, 0.5, 5.8, 20), (1, 2.5, 4.3, 30)], {}) == 0
    assert an.stufe_kennzeichnung(n, anlage, verm, [(1, 0.5, 7.0, 20)], {}) == 0          # 2 m weg
    assert an.stufe_kennzeichnung(n, anlage, verm, [(2, 0.5, 5.0, 20)], {}) == 0          # anderes Geschoss
    # Datenblock direkt am Teil
    kn = np.array([-1, -1, -1, -1, 40, -1])
    assert an.stufe_kennzeichnung(n, anlage, verm, [], {}, kn) == 3 and anlage[3] == 40


def test_nachbarstueck_runden_und_widerspruch():
    # 0–1: Anlage 10; 2–3 schließt 10 cm daneben an (Runde 1), 4 an 2–3 (Runde 2);
    # 5 liegt zwischen 10 und 20 (Teile 6–7) → widersprüchlich, bleibt frei
    seg = [(0, 0, 1, 0, 1, 1), (1, 0, 2, 0, 1, 1),
           (2.1, 0, 3, 0, 1, 1), (3, 0, 4, 0, 1, 1),
           (4.2, 0, 5, 0, 1, 1),
           (0, 0.1, 0, 2.9, 1, 1),
           (0, 3.1, 1, 3.1, 1, 1), (1, 3.1, 2, 3.1, 1, 1)]
    n = Netz(seg, [(0, 1), (2, 3), (6, 7)])
    anlage = np.array([10, 10, -1, -1, -1, -1, 20, 20], dtype=np.int64)
    verm = np.zeros(8, dtype=bool)
    # Teil 5 läuft von (0, 0,1) nach (0, 2,9): 0,1 m neben Teil 0 und 0,2 m neben Teil 6
    neu = an.stufe_nachbar(n, anlage, verm, {10: 10, 20: 20})
    assert neu == 3 and anlage.tolist() == [10, 10, 10, 10, 10, -1, 20, 20]
    assert verm.tolist() == [False, False, True, True, True, False, False, False]
    # 3D: dasselbe Stück 1 m höher schließt nicht an
    seg[2] = (2.1, 0, 3, 0, 2, 2)
    seg[3] = (3, 0, 4, 0, 2, 2)
    n = Netz(seg, [(0, 1), (2, 3), (6, 7)])
    anlage = np.array([10, 10, -1, -1, -1, -1, 20, 20], dtype=np.int64)
    assert an.stufe_nachbar(n, anlage, np.zeros(8, dtype=bool), {}) == 0


def test_raster_wie_brute_force():
    rng = np.random.default_rng(7)
    a = rng.uniform(-20, 20, (300, 2))
    b = a + rng.normal(0, 3, (300, 2))
    z = rng.uniform(0, 4, (300, 2))
    seg = np.column_stack([a, b, z])
    p = np.column_stack([rng.uniform(-20, 20, (200, 2)), rng.uniform(0, 4, 200)])
    nur = rng.random(300) < 0.6
    for r, dreid, maske in ((1.5, False, None), (0.3, True, None), (0.8, True, nur)):
        d, j = an.Raster(seg, r).naechste(p, dreid=dreid, nur=maske)
        for i in range(len(p)):
            q = p[i] if dreid else np.array([*p[i, :2], 0.0])
            p0 = np.column_stack([seg[:, 0], seg[:, 1], seg[:, 4] if dreid else np.zeros(300)])
            p1 = np.column_stack([seg[:, 2], seg[:, 3], seg[:, 5] if dreid else np.zeros(300)])
            v = p1 - p0
            t = np.clip(((q - p0) * v).sum(1) / (v * v).sum(1), 0, 1)
            dd = np.linalg.norm(q - (p0 + t[:, None] * v), axis=1)
            if maske is not None:
                dd[~maske] = np.inf
            best = dd.min()
            if best <= r:
                assert np.isclose(d[i], best) and j[i] >= 0
            else:
                assert j[i] == -1 and np.isinf(d[i])


# ---------------------------------------------------------------------------
# Hilfen
# ---------------------------------------------------------------------------

def test_oberste_nachkommen_luftart():
    anlagen = {1: {"id": 1, "eltern_id": None, "name": "RLT 1"},
               2: {"id": 2, "eltern_id": 1, "name": "Zuluftanlage"},
               3: {"id": 3, "eltern_id": 2, "name": "Kanal"},
               4: {"id": 4, "eltern_id": 5, "name": "A"}, 5: {"id": 5, "eltern_id": 4, "name": "B"}}
    ob = an.oberste_anlagen(anlagen)
    assert ob[3] == 1 and ob[2] == 1 and ob[1] == 1 and ob[4] == ob[5]          # Zyklus endet
    assert an.nachkommen(anlagen, 2) == {2, 3}
    assert an.luftart(anlagen, 3) == "zuluft" and an.luftart(anlagen, 1) is None
    assert an.ober(np.array([3, -1, 2, 4]), ob).tolist() == [1, -1, 1, ob[4]]
    assert an.anlage_zur_aks("ABC001DEF002GHI003", {"ABC001": 1, "ABC001DEF002": 2}) == 2
    assert an.anlage_zur_aks("XYZ001", {"ABC001": 1}) is None


def test_gewerk_passt():
    assert an.gewerk_passt("twk", "san") and an.gewerk_passt("twk", None) and an.gewerk_passt("twk", "sonst")
    assert not an.gewerk_passt("rw", "klt") and not an.gewerk_passt("twk", "rlt")
    assert an.gewerk_passt("hzg_vl", "rlt") and an.gewerk_passt("kaelte_rl", "rlt")      # Erhitzer, Kühler
    assert not an.gewerk_passt("zuluft", "hzg") and not an.gewerk_passt("hzg_vl", "klt")
    assert an.gewerk_passt("kondensat", "klt") and not an.gewerk_passt("kondensat", "hzg")
    assert not an.gewerk_passt("hzg_vl", "elt")


def test_stimmt_fuer():
    assert not an.stimmt_fuer("zuluft", "", "elt", None)                 # Elektro hat keine Leitungen
    assert an.stimmt_fuer("zuluft", "BSK", "rlt", "zuluft")
    assert not an.stimmt_fuer("zuluft", "BSK", "rlt", "abluft")         # andere Luftart
    assert an.stimmt_fuer("hzg_vl", "", "hzg", None)
    assert not an.stimmt_fuer("hzg_vl", "BSK", "rlt", "zuluft")         # Klappe der Zuluft nicht am Rohr
    assert an.stimmt_fuer("hzg_vl", "PUM", "rlt", "zuluft")             # Erhitzerpumpe schon


# ---------------------------------------------------------------------------
# API am Netzhaus
# ---------------------------------------------------------------------------

def _anlage(client, gid, name, eltern_id=None):
    r = client.post("/api/anlagen", json={"gebaeude_id": gid, "name": name, "eltern_id": eltern_id})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _in_anlage(client, bid, aid):
    v = client.get(f"/api/bauteile/{bid}").json()["version"]
    r = client.patch(f"/api/bauteile/{bid}", json={"anlage_id": aid, "version": v})
    assert r.status_code == 200, r.text


def _hole(client, pfad, params, max_s=60):
    """GET, solange 202 (Netz bzw. Zuordnung wird im Hintergrund gerechnet)."""
    ende = time.time() + max_s
    while True:
        r = client.get(pfad, params=params)
        if r.status_code != 202 or time.time() > ende:
            return r
        time.sleep(0.1)


def _geo(antwort, gid, feld, typ):
    return np.frombuffer(base64.b64decode(antwort["geometrie"][str(gid)][feld]), dtype=typ)


def test_api_anlage_und_uebersicht(client, ohne_timer):
    from app import db
    gid, gs, zaehler = _anlegen(client, None)
    vert = _anlage(client, gid, "Verteilung")
    kreis = _anlage(client, gid, "Kreis Nord")
    teil = _anlage(client, gid, "Kreis Nord oben", eltern_id=kreis)
    wsa = _anlage(client, gid, "Wasser")
    with db.verbindung() as conn:
        conn.execute("UPDATE anlagen SET aks='WSA001' WHERE id=?", (wsa,))
    _in_anlage(client, _schieber(client, gs[0], 1.0, 0.0, "Schieber A"), vert)        # Rohr A
    _in_anlage(client, _schieber(client, gs[1], 4.5, 0.0, "Schieber E"), kreis)       # Rohr E
    _in_anlage(client, _schieber(client, gs[2], 7.0, 0.0, "Schieber L"), teil)        # Rohr L (OG01)
    _in_anlage(client, zaehler, kreis)                                                 # Zähler säet nicht
    kuehl = _anlage(client, gid, "Kühlung")
    assert client.patch(f"/api/anlagen/{kuehl}", json={"gewerk": "klt"}).status_code == 200
    _in_anlage(client, _schieber(client, gs[0], 2.4, 0.0, "Schieber B Kälte"), kuehl)  # fremdes Gewerk am Trinkwasser

    r = client.get("/api/netz/anlage", params={"gebaeude_id": gid, "anlage_id": vert})
    assert r.status_code == 202 and r.json()["zustand"] == "laeuft"
    assert _warte_netz(client, gid)["zustand"] == "aktuell"
    # Zuordnung rechnet im Hintergrund (Lage noch nicht ermittelt)
    r = client.get("/api/netz/anlage", params={"gebaeude_id": gid, "anlage_id": vert})
    assert r.status_code == 202 and r.json()["zustand"] == "rechnet"

    d = _hole(client, "/api/netz/anlage", {"gebaeude_id": gid, "anlage_id": vert}).json()
    # Verteiler, A, Zähler, B, C (UG) und D (EG): bis zum ersten Ventil des Kreises
    assert [(m["medium"], m["teile"], m["vermutet"]) for m in d["medien"]] == [("twk", 6, 0)]
    assert [(g["kurz"], g["teile"]) for g in d["geschosse"]] == [("UG", 5), ("EG", 1)]
    assert d["anlage"]["name"] == "Verteilung" and d["box"] and not d["hinweise"]

    d = _hole(client, "/api/netz/anlage", {"gebaeude_id": gid, "anlage_id": kreis}).json()
    assert d["medien"][0]["teile"] == 4                         # E, J, K, L (mit Teilanlage)
    assert [g["kurz"] for g in d["geschosse"]] == ["EG", "OG01"]
    assert zaehler in d["bauteile"] and len(d["bauteile"]) == 3
    assert d["medien"][0]["laenge_m"] > 3
    farbe = _geo(d, gs[1], "farbe", "<u1")
    seg = _geo(d, gs[1], "seg", "<f4").reshape(-1, 6)
    assert len(seg) == len(farbe) and (farbe == 0).all()

    d = _hole(client, "/api/netz/anlage", {"gebaeude_id": gid, "anlage_id": kuehl}).json()
    assert d["medien"] == []                                    # Kälteanlage nimmt kein Trinkwasser
    d = _hole(client, "/api/netz/anlage", {"gebaeude_id": gid, "anlage_id": teil}).json()
    assert d["medien"][0]["teile"] == 1 and [g["kurz"] for g in d["geschosse"]] == ["OG01"]     # L

    # über ein Bauteil: oberste Anlage
    d = _hole(client, "/api/netz/anlage", {"gebaeude_id": gid, "bauteil_id": zaehler}).json()
    assert d["anlage"]["id"] == kreis

    # F trägt nur einen Datenblock der Anlage WSA001 → vermutet
    d = _hole(client, "/api/netz/anlage", {"gebaeude_id": gid, "anlage_id": wsa}).json()
    assert [(m["teile"], m["vermutet"]) for m in d["medien"]] == [(1, 1)]
    assert d["hinweise"] and _geo(d, gs[1], "vermutet", "<u1").tolist() == [1]

    u = _hole(client, "/api/netz/anlagen", {"gebaeude_id": gid}).json()
    assert u["gewerk"] == "san" and u["gewerke"][0]["gewerk"] == "san"
    assert [(a["id"], a["teile"], a["vermutet"]) for a in u["anlagen"]] == [(vert, 6, 0), (kreis, 4, 0), (wsa, 1, 1)]
    assert u["anlagen"][1]["geschosse"] == ["EG", "OG01"] and u["anlagen"][0]["farbe"] != u["anlagen"][1]["farbe"]
    idx = _geo(u, gs[1], "anlage", "<u2")
    assert sorted(idx.tolist()) == [0, 1, 1, 2]                 # D (Verteilung), E + J (Kreis), F (Wasser)
    assert _hole(client, "/api/netz/anlagen", {"gebaeude_id": gid, "gewerk": "rlt"}).json()["anlagen"] == []

    assert _hole(client, "/api/netz/anlage", {"gebaeude_id": gid, "anlage_id": 99999}).status_code == 404
    assert _hole(client, "/api/netz/anlage", {"gebaeude_id": gid}).status_code == 422
    ohne = _schieber(client, gs[0], 30.0, 30.0, "ohne Anlage")
    assert _hole(client, "/api/netz/anlage", {"gebaeude_id": gid, "bauteil_id": ohne}).status_code == 404
    # ohne Anlage am Netz: Hinweis statt Leitungen
    leer = _anlage(client, gid, "Leer")
    d = _hole(client, "/api/netz/anlage", {"gebaeude_id": gid, "anlage_id": leer}).json()
    assert d["medien"] == [] and d["geometrie"] == {} and "keine Leitung" in d["hinweise"][0]


def test_api_ohne_tga(client):
    lh = client.get("/api/gebaeude").json()[0]["id"]
    assert _hole(client, "/api/netz/anlagen", {"gebaeude_id": lh}).status_code == 404
    assert _hole(client, "/api/netz/anlagen", {"gebaeude_id": 999}).status_code == 404
