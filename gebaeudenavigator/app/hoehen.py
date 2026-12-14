"""Höhen aus Deckenspiegeln: Fußbodenhöhe (OKFF) je Geschoss und Deckenhöhe je Stelle.

Deckenspiegel (Planart ``deckenspiegel``) tragen Höhenkoten in absoluten Höhen (``cad/koten.py``).
Daraus:

- **OKFF je Geschoss** – Vorschlag für ``geschosse.hoehe_m`` (relativ zum Bezugsgeschoss, das schon
  ``hoehe_m`` hat, meist EG = 0) und ``geschosshoehe_m`` (bis zur OKFF des nächsten Geschosses).
  Reihenfolge: häufigste OKFF der Kotenblöcke > OKFF aus Texten > häufigste OKRD + Fußbodenaufbau.
  Übernommen wird nur auf Knopfdruck (``uebernehmen``).
- **Deckenhöhe** an einer Stelle = UKAD (abgehängte Decke), sonst UKRD der nächsten Kote ≤
  ``REICHWEITE_M``, relativ zur OKFF des Geschosses; ohne Kote in Reichweite der Median des Geschosses.
  Genutzt für die Plan-Ebenen an der Decke (Beleuchtung, Melder … – ``medien.DECKEN_MEDIEN``) und
  für Bauteile, deren Typ „an der Decke“ ist.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone

import numpy as np

from . import db
from .cad.geometrie_format import Transformation
from .cad.medien import UNTER_DECKE

log = logging.getLogger("gebaeudenavigator.hoehen")

DECKENSPIEGEL = "deckenspiegel"
#: Kote höchstens so weit entfernt (m), sonst Median des Geschosses
REICHWEITE_M = 12.0
#: plausible Deckenhöhe über OKFF (m); Säle (EPH: großer Saal) dürfen hoch sein
MIN_DECKE, MAX_DECKE = 1.8, 40.0
#: Vorschlag Geschosshöhe nur bis hier (m); mehr heißt meist: Geschosse dazwischen fehlen
MAX_GESCHOSSHOEHE = 12.0
#: Fußbodenaufbau, wenn ihn keine Kote mit OKFF und OKRD verrät (m)
AUFBAU_STANDARD = 0.15
#: Bauteile auf dieser Höhe gelten als „noch nicht gesetzt“ (wie ``aks_import.STANDARD_Z``)
STANDARD_Z = 1.0


#: Typen „an der Decke“ nach dem Namen (wie Migration v10): Leuchten, Melder, Lautsprecher –
#: Hand- und Druckknopfmelder hängen an der Wand
_AN_DECKE = re.compile(r"melder|leuchte|lautsprecher|bewegungs", re.I)
_NICHT_DECKE = re.compile(r"hand|druckknopf", re.I)


def an_decke_vorschlag(name: str) -> bool:
    return bool(_AN_DECKE.search(name or "")) and not _NICHT_DECKE.search(name or "")


#: Werte so nah beieinander gelten als dieselbe Kote (Geschosse liegen Meter auseinander)
GLEICH_M = 0.05


def _modus(werte: list[float]) -> tuple[float | None, int]:
    if not werte:
        return None, 0
    w, n = Counter(round(v, 2) for v in werte).most_common(1)[0]
    return w, n


def okff_wahl(block: list[float], text: list[float]) -> tuple[float | None, str, int]:
    """OKFF eines Geschosses aus den Koten: der Wert mit den meisten Stimmen (Blöcke und Texte, je
    ± ``GLEICH_M``), bei Gleichstand der aus mehr Blöcken. Kopien aus Nachbargeschossen sind meist
    Einzelstücke (je ein Block 12,40 und 16,50, dazu Text 16,52 → 16,50)."""
    alle = [round(v, 3) for v in block + text]
    if not alle:
        return None, "", 0
    exakt_block = Counter(round(v, 3) for v in block)
    bester = max(set(alle), key=lambda w: (sum(abs(v - w) <= GLEICH_M + 1e-9 for v in alle), exakt_block[w],
                                           sum(v == w for v in alle), -w))
    stimmen = sum(abs(v - bester) <= GLEICH_M + 1e-9 for v in alle)
    return bester, "OKFF-Koten" if exakt_block[bester] else "OKFF-Texte", stimmen


@dataclass
class Geschoss:
    id: int
    kurz: str
    name: str
    sortierung: int
    hoehe_m: float
    geschosshoehe_m: float
    plaene: int = 0
    koten: list = field(default_factory=list)          # [(x, y, {ukad, ukrd, okff, okrd, q})]
    okff: float | None = None                          # absolut, aus den Koten
    quelle: str = ""
    anzahl: int = 0
    vorschlag_hoehe_m: float | None = None
    vorschlag_geschosshoehe_m: float | None = None
    bezug_okff: float | None = None                    # OKFF absolut fürs Rechnen (aus Koten oder hoehe_m)

    def decken(self) -> tuple[np.ndarray, np.ndarray]:
        """Kotenlage (n, 2) und Deckenhöhe über OKFF (n,) – nur plausible."""
        if self.bezug_okff is None:
            return np.zeros((0, 2)), np.zeros(0)
        # ohne eigene OKFF-Kote hängt alles an der eingetragenen Höhe (Platzhalter?) → nur Decken
        # innerhalb der Geschosshöhe (bei falscher Höhe sonst „Decke“ 30 m über dem Boden)
        hoechstens = MAX_DECKE if self.okff is not None else max(self.geschosshoehe_m, MIN_DECKE) + 0.5
        xy, h = [], []
        for x, y, k in self.koten:
            uk = k.get("ukad", k.get("ukrd"))
            if uk is None:
                continue
            rel = uk - self.bezug_okff
            if MIN_DECKE <= rel <= hoechstens:
                xy.append((x, y))
                h.append(rel)
        return np.array(xy, dtype=float).reshape(-1, 2), np.array(h, dtype=float)


def _lade(conn, gebaeude_id: int) -> list[Geschoss]:
    from .jobs import plan_ordner

    geb = conn.execute("SELECT * FROM gebaeude WHERE id=?", (gebaeude_id,)).fetchone()
    geschosse = [Geschoss(r["id"], r["kurz"], r["name"], r["sortierung"], r["hoehe_m"], r["geschosshoehe_m"])
                 for r in conn.execute("SELECT * FROM geschosse WHERE gebaeude_id=? ORDER BY sortierung, hoehe_m, id",
                                       (gebaeude_id,))]
    if geb is None or geb["origin_x"] is None:
        return geschosse
    nach_id = {g.id: g for g in geschosse}
    for p in conn.execute(
        "SELECT p.* FROM plaene p JOIN geschosse g ON g.id = p.geschoss_id "
        "WHERE g.gebaeude_id=? AND p.art=? AND p.status='fertig' ORDER BY p.id", (gebaeude_id, DECKENSPIEGEL),
    ):
        pfad = plan_ordner(p["id"]) / "koten.json"
        g = nach_id.get(p["geschoss_id"])
        if g is None:
            continue
        g.plaene += 1
        if not pfad.exists():
            continue
        try:
            koten = json.loads(pfad.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("koten.json von Plan %s unlesbar", p["id"])
            continue
        if not koten:
            continue
        t = Transformation(p["einheit_faktor"] or 1.0, p["drehung_grad"], p["versatz_x"], p["versatz_y"],
                           geb["origin_x"], geb["origin_y"])
        xy = t.punkte(np.array([[k["x"], k["y"]] for k in koten], dtype=float))
        g.koten.extend((float(a), float(b), k) for (a, b), k in zip(xy, koten))
    return geschosse


def auswerten(conn, gebaeude_id: int) -> list[Geschoss]:
    """Geschosse mit OKFF aus den Koten und Vorschlägen für Höhe und Geschosshöhe."""
    geschosse = _lade(conn, gebaeude_id)
    # Fußbodenaufbau aus Kotenblöcken mit OKFF und OKRD (Median über das Gebäude)
    aufbau = [k["okff"] - k["okrd"] for g in geschosse for _, _, k in g.koten
              if k.get("q") == "block" and "okff" in k and "okrd" in k and 0 < k["okff"] - k["okrd"] < 0.5]
    aufbau_m = float(np.median(aufbau)) if aufbau else AUFBAU_STANDARD
    for g in geschosse:
        block = [k["okff"] for _, _, k in g.koten if k.get("q") == "block" and "okff" in k]
        text = [k["okff"] for _, _, k in g.koten if k.get("q") == "text" and "okff" in k]
        okrd = [k["okrd"] for _, _, k in g.koten if k.get("q") == "block" and "okrd" in k]
        w, quelle, n = okff_wahl(block, text)
        if w is not None:
            g.okff, g.quelle, g.anzahl = w, quelle, n
        elif okrd:
            w, n = _modus(okrd)
            g.okff, g.quelle, g.anzahl = round(w + aufbau_m, 3), "OKRD + Fußbodenaufbau", n
    # Bezug: Geschoss mit hoehe_m = 0 und OKFF (meist EG), sonst das erste mit OKFF
    mit = [g for g in geschosse if g.okff is not None]
    bezug = next((g for g in mit if abs(g.hoehe_m) < 1e-6), mit[0] if mit else None)
    for i, g in enumerate(geschosse):
        if bezug is not None and g.okff is not None:
            g.vorschlag_hoehe_m = round(bezug.hoehe_m + g.okff - bezug.okff, 3)
        g.bezug_okff = g.okff if g.okff is not None else (
            bezug.okff + g.hoehe_m - bezug.hoehe_m if bezug is not None else None)
    # Geschosshöhe nur bis zum unmittelbar nächsten Geschoss (fehlt dort die Kote, kein Vorschlag –
    # sonst überspränge sie fehlende Geschosse)
    for g, darueber in zip(geschosse, geschosse[1:]):
        if g.okff is not None and darueber.okff is not None and 1.5 <= darueber.okff - g.okff <= MAX_GESCHOSSHOEHE:
            g.vorschlag_geschosshoehe_m = round(darueber.okff - g.okff, 3)
    return geschosse


def als_json(geschosse: list[Geschoss]) -> list[dict]:
    erg = []
    for g in geschosse:
        _, h = g.decken()
        erg.append({
            "id": g.id, "kurz": g.kurz, "name": g.name, "hoehe_m": g.hoehe_m, "geschosshoehe_m": g.geschosshoehe_m,
            "plaene": g.plaene, "koten": len(g.koten), "okff": g.okff, "quelle": g.quelle, "anzahl": g.anzahl,
            "vorschlag_hoehe_m": g.vorschlag_hoehe_m, "vorschlag_geschosshoehe_m": g.vorschlag_geschosshoehe_m,
            "decke_median": round(float(np.median(h)), 2) if len(h) else None, "decken_koten": int(len(h)),
        })
    return erg


class DeckenFeld:
    """Deckenhöhe über OKFF an beliebigen Stellen eines Geschosses (Gebäudekoordinaten, m)."""

    def __init__(self, xy: np.ndarray, h: np.ndarray):
        self.xy, self.h = xy, h
        self.median = float(np.median(h)) if len(h) else None

    def __bool__(self) -> bool:
        return bool(len(self.h))

    def __call__(self, punkte: np.ndarray) -> np.ndarray:
        p = np.asarray(punkte, dtype=float).reshape(-1, 2)
        erg = np.full(len(p), np.nan)
        if not len(self.h):
            return erg
        for a in range(0, len(p), 4096):
            d2 = ((p[a:a + 4096, None, :] - self.xy[None, :, :]) ** 2).sum(axis=2)
            j = d2.argmin(axis=1)
            nah = d2[np.arange(len(j)), j] <= REICHWEITE_M ** 2
            erg[a:a + 4096] = np.where(nah, self.h[j], self.median)
        return erg


def decken_feld(conn, gebaeude_id: int, geschoss_id: int) -> DeckenFeld | None:
    for g in auswerten(conn, gebaeude_id):
        if g.id == geschoss_id:
            xy, h = g.decken()
            return DeckenFeld(xy, h) if len(h) else None
    return None


def uebernehmen(conn, gebaeude_id: int, geschoss_ids: list[int] | None = None) -> int:
    """Setzt Höhe und Geschosshöhe der gewählten Geschosse (None = alle mit Vorschlag)."""
    n = 0
    for g in auswerten(conn, gebaeude_id):
        if g.vorschlag_hoehe_m is None or (geschoss_ids is not None and g.id not in geschoss_ids):
            continue
        conn.execute("UPDATE geschosse SET hoehe_m=?, geschosshoehe_m=? WHERE id=?",
                     (g.vorschlag_hoehe_m, g.vorschlag_geschosshoehe_m or g.geschosshoehe_m, g.id))
        n += 1
    return n


def _hoehe_von_hand(conn, bid: int) -> bool:
    return conn.execute(
        "SELECT 1 FROM historie WHERE bauteil_id=? AND aktion IN ('verschoben', 'geändert') "
        "AND details LIKE '%\"z\":%' LIMIT 1", (bid,),
    ).fetchone() is not None


def bauteile_an_die_decke(conn, gebaeude_id: int, benutzer: str, nur_zaehlen: bool = False) -> dict:
    """Bauteile, deren Typ „an der Decke“ ist und die noch auf der Vorgabehöhe stehen (nie von Hand
    gehoben), bekommen die Deckenhöhe ihres Standorts. Rückgabe: Zahlen je Ergebnis."""
    felder: dict[int, DeckenFeld] = {}
    for g in auswerten(conn, gebaeude_id):
        xy, h = g.decken()
        if len(h):
            felder[g.id] = DeckenFeld(xy, h)
    zahlen = {"kandidaten": 0, "gesetzt": 0, "ohne_koten": 0, "von_hand": 0}
    jetzt = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for b in conn.execute(
        "SELECT b.* FROM bauteile b JOIN bauteiltypen t ON t.id = b.typ_id "
        "WHERE b.gebaeude_id=? AND t.an_decke=1 AND b.status<>'entfernt' AND abs(b.z - ?) < 0.005",
        (gebaeude_id, STANDARD_Z),
    ).fetchall():
        zahlen["kandidaten"] += 1
        feld = felder.get(b["geschoss_id"])
        if feld is None:
            zahlen["ohne_koten"] += 1
            continue
        if _hoehe_von_hand(conn, b["id"]):
            zahlen["von_hand"] += 1
            continue
        z = float(feld(np.array([[b["x"], b["y"]]]))[0])
        if not np.isfinite(z):
            zahlen["ohne_koten"] += 1
            continue
        z = round(z - UNTER_DECKE, 3)
        zahlen["gesetzt"] += 1
        if nur_zaehlen:
            continue
        conn.execute("UPDATE bauteile SET z=?, version=version+1, geaendert_von=?, geaendert_am=? WHERE id=?",
                     (z, benutzer, jetzt, b["id"]))
        conn.execute("INSERT INTO historie (bauteil_id, benutzer, zeit, aktion, details) VALUES (?,?,?,?,?)",
                     (b["id"], benutzer, jetzt, "Höhe aus Deckenspiegel",
                      json.dumps({"Höhe (m)": [b["z"], z]}, ensure_ascii=False)))
    return zahlen


def ansichten_neu(geschoss_id: int) -> None:
    """Nach neuem/gelöschtem Deckenspiegel: Ansichten der TGA-Pläne des Geschosses neu bauen
    (Plan-Ebenen an der Decke bekommen ihre Höhe beim Bauen der Ansicht)."""
    from .jobs import aktualisiere_ansicht

    with db.verbindung() as conn:
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM plaene WHERE geschoss_id=? AND art LIKE 'tga-%' AND status='fertig'", (geschoss_id,))]
    for pid in ids:
        try:
            aktualisiere_ansicht(pid)
        except Exception:  # eine kaputte Ansicht soll die anderen nicht aufhalten
            log.exception("Ansicht von Plan %s nicht neu gebaut", pid)
