"""Elektrogeräte aus den TGA-Plänen (``cad/geraete.py``) in der Datenbank.

Geräte sind **Plan-Objekte** wie die Türen (rund 40 000 in einem großen Haus – als Bauteile wären es
dreimal so viele Pins wie heute): je aktivem TGA-Plan in ``geraete`` geschrieben, sobald seine Ansicht
gebaut wird (Umwandlung, Layer-Rollen, Deckenspiegel). Verbindungen über die Bezeichnungen: der
Stromkreis „01-X1A-12“ gehört zum Verteiler „01-X1A“ – das ist das Feld „Verteiler“ eines
UV-Bauteils (aus der Beschriftung im Plan, ``aks_import``). Einzelne Geräte lassen sich als Bauteil
übernehmen (Feld „Stromkreis“); die bekommen dann eine „versorgt“-Verknüpfung von ihrer UV. Anschlüsse
von Bauteilen, die es schon gibt (Durchlauferhitzer, Umluftkühler …), findet ``stromanschluss``.
"""

from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from . import stromanschluss
from .cad import geraete as cad
from .cad.medien import DECKEN_MEDIEN, UNTER_DECKE, beschreibung

log = logging.getLogger(__name__)

FELD_STROMKREIS = stromanschluss.FELD_STROMKREIS
#: höchstens so viele Geräte in einer Hervorhebung („alle Geräte dieser UV“)
MAX_HERVOR = 5000
#: Zusatz hinter dem Verteiler-Namen („01-X1S-HV“): Stromkreise schreiben ihn nicht („01-X1S-12“)
_ZUSATZ = re.compile(r"-(?:UV|HV|SV|GV|AV|NV|SIBE)$")
#: Bauteil „aus diesem Gerät übernommen“: so nah an der Stelle des Geräts
UEBERNOMMEN_M = 0.5
#: … genau auf dem Symbol (Bauteil-Lage auf mm gerundet), dann auch mit anderem Namen
AUF_SYMBOL_M = 0.005


def plan_uebernehmen(conn, plan_id: int, geschoss_id: int, ordner: Path, t, decke, aktiv: bool,
                     rollen: dict[str, str]) -> int:
    """Geräte eines TGA-Plans neu in die DB (Gebäudekoordinaten; an der Decke mit Deckenhöhe).

    Geräte nicht mehr aktiver Pläne des Geschosses fallen weg; Layer mit Rolle „aus“ zählen nicht."""
    conn.execute("DELETE FROM geraete WHERE plan_id=?", (plan_id,))
    conn.execute(
        "DELETE FROM geraete WHERE geschoss_id=? AND plan_id IN (SELECT id FROM plaene WHERE geschoss_id=? AND aktiv=0)",
        (geschoss_id, geschoss_id),
    )
    pfad = ordner / "geraete.json"
    if not aktiv or not pfad.exists():
        return 0
    try:
        roh = json.loads(pfad.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning("geraete.json von Plan %s unlesbar", plan_id)
        return 0
    roh = [g for g in roh if rollen.get(g["layer"]) != "aus" and cad.ebene(g["layer"])]
    if not roh:
        return 0
    xy = t.punkte(np.array([[g["x"], g["y"]] for g in roh], dtype=float).reshape(-1, 2))
    ebenen = [cad.ebene(g["layer"]) for g in roh]
    z = np.full(len(roh), np.nan)
    an_decke = np.array([e in DECKEN_MEDIEN for e in ebenen])
    if decke and an_decke.any():
        z[an_decke] = decke(xy[an_decke]) - UNTER_DECKE
    for g, (x, y), eb, zz in zip(roh, xy, ebenen, z):
        a = g.get("a") or {}
        kreise = cad.stromkreise(a)
        cur = conn.execute(
            "INSERT INTO geraete (geschoss_id, plan_id, handle, ebene, layer, block, name, x, y, z, stromkreis, attribute) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (geschoss_id, plan_id, g.get("h", ""), eb, g["layer"], g["block"], cad.anzeige_name(g["block"], eb, g["layer"]),
             round(float(x), 3), round(float(y), 3), round(float(zz), 3) if np.isfinite(zz) else None,
             kreise[0] if kreise else "", json.dumps(a, ensure_ascii=False)),
        )
        if kreise:
            conn.executemany(
                "INSERT INTO geraet_kreise (geraet_id, nr, stromkreis, verteiler) VALUES (?, ?, ?, ?)",
                [(cur.lastrowid, i + 1, k, cad.verteiler_von(k)) for i, k in enumerate(kreise)],
            )
    return len(roh)


class Verteiler:
    """Stromverteiler-Bauteile eines Gebäudes nach ihrem Feld „Verteiler“ („01-X1A“, „01-X1S-HV“)."""

    def __init__(self, conn, gebaeude_id: int):
        from .aks_import import verteiler_schluessel
        from .fluss import FELD_VERTEILER
        self.genau: dict[str, list[int]] = defaultdict(list)
        self.basis: dict[str, list[int]] = defaultdict(list)
        self.bauteile: dict[int, dict] = {}
        for r in conn.execute(
            "SELECT id, kennung, name, geschoss_id, felder FROM bauteile WHERE gebaeude_id=? AND status<>'entfernt'",
            (gebaeude_id,),
        ):
            f = json.loads(r["felder"] or "{}") or {}
            k = verteiler_schluessel(f.get(FELD_VERTEILER))
            if not k:
                continue
            self.bauteile[r["id"]] = {"id": r["id"], "kennung": r["kennung"], "name": r["name"],
                                      "geschoss_id": r["geschoss_id"], "verteiler": f.get(FELD_VERTEILER)}
            self.genau[k].append(r["id"])
            self.basis[_ZUSATZ.sub("", k)].append(r["id"])

    def finde(self, verteiler: str) -> dict | None:
        """UV-Bauteil zum Verteiler eines Stromkreises: gleicher Name, sonst eindeutig ohne Zusatz
        („01-X1S“ → „01-X1S-HV“). Mehrdeutig oder unbekannt → None."""
        k = (verteiler or "").upper()
        if not k:
            return None
        ids = self.genau.get(k) or self.basis.get(k) or []
        return self.bauteile[ids[0]] if len(ids) == 1 else None


def _natuerlich(s: str) -> list:
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def fuer_geschoss(conn, geschoss_id: int) -> dict:
    """Kurzliste für den Plan: [id, x, y, z, ebene, name, stromkreis]."""
    zeilen = [[r["id"], r["x"], r["y"], r["z"], r["ebene"], r["name"], r["stromkreis"]] for r in conn.execute(
        "SELECT id, x, y, z, ebene, name, stromkreis FROM geraete WHERE geschoss_id=? ORDER BY id", (geschoss_id,))]
    farben = {e: beschreibung(e)["farbe"] for e in {z[4] for z in zeilen}}
    return {"spalten": ["id", "x", "y", "z", "ebene", "name", "stromkreis"], "geraete": zeilen, "farben": farben}


def _kurz(r) -> dict:
    return {"id": r["id"], "geschoss_id": r["geschoss_id"], "x": r["x"], "y": r["y"], "z": r["z"],
            "ebene": r["ebene"], "name": r["name"]}


def detail(conn, geraet_id: int) -> dict | None:
    r = conn.execute(
        "SELECT g.*, s.gebaeude_id, s.kurz AS geschoss_kurz, s.name AS geschoss_name, p.art, p.dateiname "
        "FROM geraete g JOIN geschosse s ON s.id = g.geschoss_id JOIN plaene p ON p.id = g.plan_id WHERE g.id=?",
        (geraet_id,),
    ).fetchone()
    if r is None:
        return None
    vt = Verteiler(conn, r["gebaeude_id"])
    kreise = []
    for k in conn.execute("SELECT stromkreis, verteiler FROM geraet_kreise WHERE geraet_id=? ORDER BY nr", (geraet_id,)):
        anzahl = conn.execute(
            "SELECT COUNT(DISTINCT k.geraet_id) FROM geraet_kreise k JOIN geraete g ON g.id = k.geraet_id "
            "JOIN geschosse s ON s.id = g.geschoss_id WHERE s.gebaeude_id=? AND k.stromkreis=?",
            (r["gebaeude_id"], k["stromkreis"]),
        ).fetchone()[0]
        kreise.append({"stromkreis": k["stromkreis"], "verteiler": k["verteiler"],
                       "bauteil": vt.finde(k["verteiler"]), "geraete": anzahl})
    # schon als Bauteil übernommen? (gleiche Stelle, gleicher Name oder Stromkreis – oder genau auf dem
    # Symbol: der AKS-Import setzt GA-Komponenten dorthin, Name aus dem Katalog)
    bauteil = None
    for b in conn.execute(
        "SELECT id, kennung, name, felder, x, y FROM bauteile WHERE geschoss_id=? AND status<>'entfernt' "
        "AND abs(x - ?) <= ? AND abs(y - ?) <= ? ORDER BY abs(x - ?) + abs(y - ?)",
        (r["geschoss_id"], r["x"], UEBERNOMMEN_M, r["y"], UEBERNOMMEN_M, r["x"], r["y"]),
    ):
        sk = cad.normal((json.loads(b["felder"] or "{}") or {}).get(FELD_STROMKREIS, ""))
        auf_symbol = math.hypot(b["x"] - r["x"], b["y"] - r["y"]) <= AUF_SYMBOL_M
        if b["name"] == r["name"] or (sk and sk == r["stromkreis"]) or auf_symbol:
            bauteil = {"id": b["id"], "kennung": b["kennung"], "name": b["name"]}
            break
    e = beschreibung(r["ebene"])
    return {
        **_kurz(r), "gebaeude_id": r["gebaeude_id"], "geschoss_kurz": r["geschoss_kurz"],
        "geschoss_name": r["geschoss_name"], "block": r["block"], "layer": r["layer"], "plan_id": r["plan_id"],
        "plan_art": r["art"], "plan_datei": r["dateiname"], "ebene_name": e["name"], "farbe": e["farbe"],
        "attribute": json.loads(r["attribute"] or "{}"), "stromkreise": kreise, "bauteil": bauteil,
        "anschluss": None if bauteil or not kreise else
        stromanschluss.bauteil_am_symbol(conn, r["gebaeude_id"], r["geschoss_id"], r["id"]),
    }


def stromkreis(conn, gebaeude_id: int, sk: str) -> dict:
    """Alle Geräte eines Stromkreises (alle Geschosse) + sein Verteiler."""
    sk = cad.normal(sk)
    geraete = [_kurz(r) for r in conn.execute(
        "SELECT g.* FROM geraet_kreise k JOIN geraete g ON g.id = k.geraet_id JOIN geschosse s ON s.id = g.geschoss_id "
        "WHERE s.gebaeude_id=? AND k.stromkreis=? ORDER BY s.sortierung, s.hoehe_m, g.id LIMIT ?",
        (gebaeude_id, sk, MAX_HERVOR),
    )]
    verteiler = cad.verteiler_von(sk)
    bauteile = []
    for b in conn.execute(
        "SELECT id, felder FROM bauteile WHERE gebaeude_id=? AND status<>'entfernt' AND felder LIKE ?",
        (gebaeude_id, f'%"{FELD_STROMKREIS}"%'),
    ):
        if cad.normal((json.loads(b["felder"] or "{}") or {}).get(FELD_STROMKREIS, "")) == sk:
            bauteile.append(b["id"])
    return {"stromkreis": sk, "verteiler": verteiler, "bauteil": Verteiler(conn, gebaeude_id).finde(verteiler),
            "geraete": geraete, "bauteile": bauteile,
            "versorgt": [b for b in stromanschluss.bauteile_am_kreis(conn, gebaeude_id, sk) if b not in bauteile]}


def am_verteiler(conn, bauteil_id: int) -> dict | None:
    """Stromkreise und Geräte, deren Verteiler dieses UV-Bauteil ist."""
    b = conn.execute("SELECT gebaeude_id FROM bauteile WHERE id=?", (bauteil_id,)).fetchone()
    if b is None:
        return None
    gid = b["gebaeude_id"]
    vt = Verteiler(conn, gid)
    leer = {"bauteil": vt.bauteile.get(bauteil_id), "verteiler": [], "stromkreise": [], "geraete": [], "anzahl": 0,
            "abgeschnitten": False}
    if bauteil_id not in vt.bauteile:
        return leer
    namen = [r[0] for r in conn.execute(
        "SELECT DISTINCT k.verteiler FROM geraet_kreise k JOIN geraete g ON g.id = k.geraet_id "
        "JOIN geschosse s ON s.id = g.geschoss_id WHERE s.gebaeude_id=? AND k.verteiler<>''", (gid,))
        if (x := vt.finde(r[0])) and x["id"] == bauteil_id]
    if not namen:
        return leer
    kreise: dict[str, dict] = {}
    geraete: dict[int, dict] = {}
    alle: set[int] = set()     # Geräte mit zwei Stromkreisen derselben UV nur einmal
    for r in conn.execute(
        "SELECT k.stromkreis AS kreis, g.*, s.kurz AS geschoss_kurz FROM geraet_kreise k JOIN geraete g ON g.id = k.geraet_id "
        f"JOIN geschosse s ON s.id = g.geschoss_id WHERE s.gebaeude_id=? AND k.verteiler IN ({','.join('?' * len(namen))}) "
        "ORDER BY s.sortierung, s.hoehe_m, g.id",
        (gid, *namen),
    ):
        k = kreise.setdefault(r["kreis"], {"stromkreis": r["kreis"], "geraete": 0, "geschosse": [], "arten": Counter()})
        k["geraete"] += 1
        if r["geschoss_kurz"] not in k["geschosse"]:
            k["geschosse"].append(r["geschoss_kurz"])
        k["arten"][r["name"]] += 1
        alle.add(r["id"])
        if len(geraete) < MAX_HERVOR:
            geraete.setdefault(r["id"], _kurz(r))
    liste = sorted(kreise.values(), key=lambda k: _natuerlich(k["stromkreis"]))
    for k in liste:
        k["arten"] = [[n, c] for n, c in k["arten"].most_common(3)]
    return {"bauteil": vt.bauteile[bauteil_id], "verteiler": sorted(namen), "stromkreise": liste,
            "geraete": list(geraete.values()), "anzahl": len(alle), "abgeschnitten": len(alle) > len(geraete)}


def suche(conn, gebaeude_id: int, q: str, limit: int = 20) -> list[dict]:
    """Stromkreise, die mit dem Suchbegriff beginnen („01-X1A-1“), mit Anzahl Geräte."""
    n = cad.normal(q)
    if len(n) < 4 or not re.search(r"\d", n) or "-" not in n:
        return []
    muster = n.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    zeilen = [{"stromkreis": r[0], "geraete": r[1]} for r in conn.execute(
        "SELECT k.stromkreis, COUNT(DISTINCT k.geraet_id) FROM geraet_kreise k JOIN geraete g ON g.id = k.geraet_id "
        "JOIN geschosse s ON s.id = g.geschoss_id WHERE s.gebaeude_id=? AND k.stromkreis LIKE ? ESCAPE '\\' "
        "GROUP BY k.stromkreis LIMIT 500",
        (gebaeude_id, muster),
    )]
    zeilen.sort(key=lambda z: (z["stromkreis"] != n, _natuerlich(z["stromkreis"])))
    return zeilen[:limit]


def stand_je_geschoss(conn, gebaeude_id: int) -> dict[int, dict]:
    """{geschoss_id: {n, stand}} – ``stand`` ändert sich mit jedem Neuschreiben (für den Browser-Cache)."""
    return {r["geschoss_id"]: {"n": r["n"], "stand": r["m"]} for r in conn.execute(
        "SELECT g.geschoss_id, COUNT(*) AS n, MAX(g.id) AS m FROM geraete g JOIN geschosse s ON s.id = g.geschoss_id "
        "WHERE s.gebaeude_id=? GROUP BY g.geschoss_id", (gebaeude_id,))}


def kreise_der_bauteile(conn, gebaeude_id: int) -> list[tuple[int, str]]:
    """(Bauteil, Stromkreis) aus dem Feld „Stromkreis“ – für ``stromanschluss.verknuepfungen``."""
    out = []
    for r in conn.execute(
        "SELECT id, felder FROM bauteile WHERE gebaeude_id=? AND status<>'entfernt' AND felder LIKE ?",
        (gebaeude_id, f'%"{FELD_STROMKREIS}"%'),
    ):
        if sk := cad.normal((json.loads(r["felder"] or "{}") or {}).get(FELD_STROMKREIS, "")):
            out.append((r["id"], sk))
    return out
