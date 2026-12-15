"""Außenhaut eines Gebäudes: Dachkante (Ring entlang der Fassade, je Punkt die Höhe der Oberkante), Höhenpunkte der
Dachfläche (Hoch-/Tiefpunkte, Grate) und Fassadenelemente.

Daraus entstehen in 3D die Fassade (senkrecht von ``unten`` bis zur Dachkante) und die Dachfläche als
Dreiecksnetz (Delaunay über Kante + Höhenpunkte, nur innerhalb der Kante). Geschosse mit ``auf_dach``
legen ihre Plan-Ebenen, Geräte und Bauteile auf diese Fläche (Höhe je Stelle statt einer Geschosshöhe).

Alle Lagen in Gebäudekoordinaten (m relativ zum Ursprung), Höhen relativ wie ``geschosse.hoehe_m``.
Die Daten kommen als JSON (Import in der Verwaltung) – woher sie stammen (Schnitt, Abwicklung, Aufmaß),
ist hier egal.
"""

from __future__ import annotations

import hashlib
import json
import math

import numpy as np

from . import db

FORMAT = "gn-huelle-1"
MAX_KANTE = 20000
MAX_PUNKTE = 5000
MAX_ELEMENTE = 20000
#: Lage innerhalb ±BEREICH m um den Ursprung, Höhen innerhalb ±HOEHE m
BEREICH = 5000.0
HOEHE = 1000.0
MAX_TEXT = 80


class HuellenFehler(ValueError):
    """Daten passen nicht (Meldung für die Oberfläche)."""


# --- Prüfen -----------------------------------------------------------------------------------------

def _zahl(v, name: str, grenze: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or abs(v) > grenze:
        raise HuellenFehler(f"{name}: keine gültige Zahl ({v!r}).")
    return float(v)


def _text(v, name: str) -> str:
    if v is None:
        return ""
    if not isinstance(v, str):
        raise HuellenFehler(f"{name}: Text erwartet.")
    return v.strip()[:MAX_TEXT]


def pruefe(daten: dict) -> dict:
    """Eingang prüfen und vereinheitlichen. Wirft ``HuellenFehler``."""
    if not isinstance(daten, dict):
        raise HuellenFehler("JSON-Objekt erwartet.")
    if daten.get("format", FORMAT) != FORMAT:
        raise HuellenFehler(f"Unbekanntes Format „{daten.get('format')}“ (erwartet {FORMAT}).")
    roh = daten.get("kante") or []
    if not isinstance(roh, list) or not 3 <= len(roh) <= MAX_KANTE:
        raise HuellenFehler(f"„kante“: 3 bis {MAX_KANTE} Punkte [x, y, z] erwartet.")
    kante: list[tuple[float, float, float]] = []
    for i, p in enumerate(roh):
        if not isinstance(p, (list, tuple)) or len(p) != 3:
            raise HuellenFehler(f"kante[{i}]: [x, y, z] erwartet.")
        q = (_zahl(p[0], f"kante[{i}].x", BEREICH), _zahl(p[1], f"kante[{i}].y", BEREICH),
             _zahl(p[2], f"kante[{i}].z", HOEHE))
        if kante and math.dist(q[:2], kante[-1][:2]) < 0.01:
            continue                                    # doppelte Punkte (≤ 1 cm) zusammenfassen
        kante.append(q)
    if len(kante) > 3 and math.dist(kante[0][:2], kante[-1][:2]) < 0.01:
        kante.pop()                                     # geschlossener Ring: Endpunkt = Anfang
    if len(kante) < 3 or abs(_flaeche(kante)) < 1.0:
        raise HuellenFehler("„kante“ umschließt keine Fläche.")
    punkte = []
    for i, p in enumerate(daten.get("punkte") or []):
        if not isinstance(p, dict):
            raise HuellenFehler(f"punkte[{i}]: Objekt {{name, x, y, z}} erwartet.")
        punkte.append({"name": _text(p.get("name"), f"punkte[{i}].name"),
                       "x": _zahl(p.get("x"), f"punkte[{i}].x", BEREICH),
                       "y": _zahl(p.get("y"), f"punkte[{i}].y", BEREICH),
                       "z": _zahl(p.get("z"), f"punkte[{i}].z", HOEHE)})
    if len(punkte) > MAX_PUNKTE:
        raise HuellenFehler(f"Höchstens {MAX_PUNKTE} Höhenpunkte.")
    elemente = []
    for i, e in enumerate(daten.get("elemente") or []):
        if not isinstance(e, dict):
            raise HuellenFehler(f"elemente[{i}]: Objekt erwartet.")
        el = {k: _zahl(e.get(k), f"elemente[{i}].{k}", BEREICH) for k in ("x0", "y0", "x1", "y1")}
        el["z0"] = _zahl(e.get("z0"), f"elemente[{i}].z0", HOEHE)
        el["z1"] = _zahl(e.get("z1"), f"elemente[{i}].z1", HOEHE)
        if el["z1"] <= el["z0"] or math.dist((el["x0"], el["y0"]), (el["x1"], el["y1"])) < 0.05:
            raise HuellenFehler(f"elemente[{i}]: Breite oder Höhe fehlt.")
        for k in ("name", "typ", "bereich"):
            el[k] = _text(e.get(k), f"elemente[{i}].{k}")
        elemente.append(el)
    if len(elemente) > MAX_ELEMENTE:
        raise HuellenFehler(f"Höchstens {MAX_ELEMENTE} Fassadenelemente.")
    unten = daten.get("unten")
    unten = None if unten is None else _zahl(unten, "unten", HOEHE)
    if unten is not None and unten >= min(p[2] for p in kante):
        raise HuellenFehler("„unten“ liegt nicht unter der Dachkante.")
    return {"format": FORMAT, "kante": kante, "punkte": punkte, "elemente": elemente, "unten": unten,
            "quelle": _text(daten.get("quelle"), "quelle")}


def _flaeche(ring) -> float:
    a = 0.0
    for i in range(len(ring)):
        x1, y1 = ring[i][0], ring[i][1]
        x2, y2 = ring[(i + 1) % len(ring)][0], ring[(i + 1) % len(ring)][1]
        a += x1 * y2 - x2 * y1
    return a / 2


# --- Dreiecksnetz -------------------------------------------------------------------------------------

def delaunay(xy: np.ndarray) -> np.ndarray:
    """Delaunay-Dreiecke (Bowyer-Watson, Kreistest vektorisiert) → (m, 3) Indizes in ``xy``.

    Für einige tausend Punkte genug (ein großes Dach mit ~450 Punkten: < 0,1 s)."""
    n = len(xy)
    if n < 3:
        return np.zeros((0, 3), int)
    mitte = xy.mean(0)
    gr = float(np.ptp(xy, axis=0).max()) or 1.0
    p = np.vstack([xy - mitte, [[-100 * gr, -100 * gr], [100 * gr, -100 * gr], [0, 100 * gr]]])
    platz = 8 * n + 16
    tri = np.zeros((platz, 3), int)
    cc = np.zeros((platz, 3))
    lebt = np.zeros(platz, bool)
    tri[0] = (n, n + 1, n + 2)
    cc[0] = _umkreis(p, tri[0])
    lebt[0] = True
    m = 1
    for i in range(n):
        q = p[i]
        # alle lebenden Dreiecke, deren Umkreis den Punkt enthält
        d2 = (cc[:m, 0] - q[0]) ** 2 + (cc[:m, 1] - q[1]) ** 2
        schlecht = np.where(lebt[:m] & (d2 < cc[:m, 2] * (1 - 1e-12)))[0]
        if not len(schlecht):
            continue
        lebt[schlecht] = False
        kanten: dict[tuple[int, int], int] = {}
        for a, b, c in tri[schlecht].tolist():
            for k in ((a, b), (b, c), (c, a)):
                s = (min(k), max(k))
                kanten[s] = kanten.get(s, 0) + 1
        rand = [k for k, anz in kanten.items() if anz == 1]
        if m + len(rand) > platz:                       # Platz verdoppeln
            platz = 2 * (m + len(rand))
            tri = np.resize(tri, (platz, 3))
            cc = np.resize(cc, (platz, 3))
            lebt = np.concatenate([lebt[:m], np.zeros(platz - m, bool)])
        for a, b in rand:
            tri[m] = (a, b, i)
            cc[m] = _umkreis(p, tri[m])
            lebt[m] = True
            m += 1
    ok = tri[:m][lebt[:m] & (tri[:m].max(1) < n)]
    return ok.reshape(-1, 3)


def _umkreis(p: np.ndarray, t) -> tuple[float, float, float]:
    (ax, ay), (bx, by), (cx, cy) = p[t[0]], p[t[1]], p[t[2]]
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return (0.0, 0.0, math.inf)                     # entartet: nimmt alles auf, fällt beim nächsten Punkt weg
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    return (ux, uy, (ax - ux) ** 2 + (ay - uy) ** 2)


def im_ring(x: np.ndarray, y: np.ndarray, ring) -> np.ndarray:
    """Punkt-in-Polygon (gerade/ungerade) für viele Punkte."""
    r = np.asarray(ring, float)[:, :2]
    drin = np.zeros(len(x), bool)
    j = len(r) - 1
    for i in range(len(r)):
        xi, yi = r[i]
        xj, yj = r[j]
        kreuzt = ((yi > y) != (yj > y)) & (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi)
        drin ^= kreuzt
        j = i
    return drin


def dreiecke(kante, punkte) -> list[list[int]]:
    """Dachfläche: Dreiecke über Kante + Höhenpunkte (Indizes: erst die Kante, dann die Punkte),
    nur die mit Schwerpunkt innerhalb der Kante. Höhenpunkte außerhalb der Kante zählen nicht mit."""
    xy = np.array([p[:2] for p in kante] + [(p["x"], p["y"]) for p in punkte], float)
    if not len(xy):
        return []
    # doppelte Lagen (< 1 cm) würden den Kreistest stören → nur der erste zählt
    schluessel = np.round(xy / 0.01).astype(np.int64)
    _, erste = np.unique(schluessel, axis=0, return_index=True)
    nutzen = np.sort(erste)
    t = delaunay(xy[nutzen])
    if not len(t):
        return []
    t = nutzen[t]
    s = xy[t].mean(1)
    t = t[im_ring(s[:, 0], s[:, 1], kante)]
    return t.tolist()


def hoehe_bei(daten: dict, x: float, y: float) -> float | None:
    """Höhe der Dachfläche an (x, y) (lineare Interpolation im Dreieck), außerhalb ``None``."""
    v = [p for p in daten["kante"]] + [(p["x"], p["y"], p["z"]) for p in daten["punkte"]]
    for a, b, c in daten.get("dreiecke") or []:
        (x1, y1, z1), (x2, y2, z2), (x3, y3, z3) = v[a], v[b], v[c]
        d = (y2 - y3) * (x1 - x3) + (x3 - x2) * (y1 - y3)
        if abs(d) < 1e-12:
            continue
        l1 = ((y2 - y3) * (x - x3) + (x3 - x2) * (y - y3)) / d
        l2 = ((y3 - y1) * (x - x3) + (x1 - x3) * (y - y3)) / d
        l3 = 1 - l1 - l2
        if min(l1, l2, l3) >= -1e-9:
            return l1 * z1 + l2 * z2 + l3 * z3
    return None


# --- Speichern / Laden ----------------------------------------------------------------------------------

def speichere(conn, gebaeude_id: int, daten: dict, benutzer: str) -> dict:
    """Geprüfte Daten (``pruefe``) mit Dreiecksnetz speichern; ersetzt die bisherige Außenhaut."""
    d = dict(daten)
    d["dreiecke"] = dreiecke(d["kante"], d["punkte"])
    text = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    stand = hashlib.sha1(text.encode()).hexdigest()[:12]
    conn.execute(
        "INSERT INTO huelle (gebaeude_id, daten, stand, geaendert_von, geaendert_am) VALUES (?,?,?,?,?) "
        "ON CONFLICT(gebaeude_id) DO UPDATE SET daten=excluded.daten, stand=excluded.stand, "
        "geaendert_von=excluded.geaendert_von, geaendert_am=excluded.geaendert_am",
        (gebaeude_id, text, stand, benutzer, db.jetzt()))
    return zusammenfassung(d, stand)


def lade(conn, gebaeude_id: int) -> dict | None:
    row = conn.execute("SELECT daten, stand, geaendert_von, geaendert_am FROM huelle WHERE gebaeude_id=?",
                       (gebaeude_id,)).fetchone()
    if row is None:
        return None
    d = json.loads(row["daten"])
    d["kante"] = [tuple(p) for p in d["kante"]]
    d.update(stand=row["stand"], geaendert_von=row["geaendert_von"], geaendert_am=row["geaendert_am"])
    return d


def zusammenfassung(d: dict, stand: str | None = None) -> dict:
    """Kurzform für Szene und Verwaltung (ohne die Geometrie)."""
    zk = [p[2] for p in d["kante"]] + [p["z"] for p in d["punkte"]]
    return {"stand": stand or d.get("stand"), "kante": len(d["kante"]), "punkte": len(d["punkte"]),
            "elemente": len(d["elemente"]), "dreiecke": len(d.get("dreiecke") or []),
            "z_min": round(min(zk), 2), "z_max": round(max(zk), 2), "unten": d.get("unten"),
            "quelle": d.get("quelle", ""), "geaendert_von": d.get("geaendert_von"),
            "geaendert_am": d.get("geaendert_am")}


def punkt_aendern(conn, gebaeude_id: int, benutzer: str, neu: dict | None = None, loeschen: int | None = None) -> dict:
    """Einen Höhenpunkt hinzufügen oder (per Index) löschen; Dreiecksnetz neu."""
    d = lade(conn, gebaeude_id)
    if d is None:
        raise HuellenFehler("Noch keine Außenhaut – zuerst die Daten importieren.")
    if loeschen is not None:
        if not 0 <= loeschen < len(d["punkte"]):
            raise HuellenFehler("Höhenpunkt nicht gefunden.")
        del d["punkte"][loeschen]
    if neu is not None:
        d["punkte"].append(neu)
    g = pruefe({k: d.get(k) for k in ("format", "kante", "punkte", "elemente", "unten", "quelle")})
    return speichere(conn, gebaeude_id, g, benutzer)
