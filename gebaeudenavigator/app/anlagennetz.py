"""Anlagen mit ihren Leitungen: welches Netzteil (Kanal-, Rohrstück) zu welcher Anlage gehört.

Kanäle und Rohre tragen in den TGA-Plänen keine AKS – die Bauteile daran schon. Die Zuordnung
kommt deshalb aus dem Leitungsnetz (``netz``) und den angedockten Bauteilen (``fluss.Lage``):

**Stufe 1 – sicher** (Teilnetze, an denen Bauteile mit Anlage hängen – die „Saat“):

1. Jedes Teil gehört der Anlage des nächsten Saat-Bauteils **stromauf** (Fließbaum von der Wurzel):
   der Erhitzerkreis ab dem ersten eigenen Ventil zur Lüftungsanlage, der Strang davor zur Verteilung.
2. Teile ohne Saat stromauf (zwischen Wurzel und erstem Bauteil) bekommen die nächste Saat im Teilnetz.
3. Hat eine oberste Anlage ≥ ``MEHRHEIT`` der Saat eines Teilnetzes, gehört ihr das ganze Teilnetz –
   eine fremde, zufällig angedockte Klappe schneidet dann nichts heraus.

Zähler säen nicht (sie gehören zur Zähleranlage und schnitten den Kreis sonst ab), ebenso keine
Anlage, deren Bauteile überwiegend Zähler sind. **Gewerk**: eine Anlage säet und stimmt nur an Medien ihres
Gewerks (``gewerk_passt``) – Lüftungsanlagen auch an Heizung/Kälte (Erhitzer, Kühler) und Kondensat. Sonst nahm
ein einzelnes fremd angedocktes Bauteil (Kälteanlage am Regenwasser) einen ganzen Strang.

**Stufe 2 – vermutet** (Teilnetze ganz ohne Saat):

a. **Kennzeichnungen** der TGA-Pläne (Etiketten, Datenblöcke) ≤ ``KENNZ_M`` neben einem Teil
   stimmen für ihre Anlage – nur, wenn das nächste Teil überhaupt in diesem Teilnetz liegt und die
   Luftart der (Teil-)Anlage zum Medium passt. Zugeordnet ab ``MEHRHEIT`` der Stimmen.
b. **Nachbarstück**: ein Teil liegt ≤ ``NACHBAR_M`` neben einem zugeordneten Teil desselben Mediums
   und Geschosses, und alle solchen Nachbarn gehören derselben obersten Anlage (bis zu
   ``NACHBAR_RUNDEN`` Runden – Kanäle sind oft an Formteilen unterbrochen).

Gespeichert wird nichts: die Zuordnung hängt am Stand der ``Lage`` und wird zwischengespeichert.
"""

from __future__ import annotations

import base64
import json
import logging
import threading
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import auslastung, db, fluss, gewerke
from .cad.aks import aus_kennzeichnung, aus_stlb, stufen
from .cad.geometrie_format import Transformation
from .cad.medien import MEDIEN
from .config import get_settings

log = logging.getLogger("gebaeudenavigator.anlagennetz")

MEHRHEIT = 0.8            # so viel Anteil an Saat bzw. Stimmen braucht eine Anlage im Teilnetz
KENNZ_M = 1.5             # m (Draufsicht): Kennzeichnung so nah an einem Teil
NACHBAR_M = 0.3           # m (3D): Teil so nah an einem zugeordneten Teil
NACHBAR_RUNDEN = 3
ZAEHLER_ANTEIL = 0.5      # oberste Anlage mit so viel Zählern unter ihren Bauteilen = Zähleranlage
ZELLE_M = 1.0             # Raster der räumlichen Suche (mindestens; sonst 2 × Suchradius)
VORRECHNEN_NACH_START_S = 120.0   # nach dem Start erst HA hochfahren lassen, dann im Voraus zuordnen
_OHNE_LEITUNG = gewerke._OHNE_ROHR_GEWERK | {"msr"}   # Anlagen dieser Gewerke stimmen nicht ab
_MEDIEN_RANG = {m: i for i, m in enumerate(MEDIEN)}

#: Gewerk des Mediums -> Gewerke, deren Anlagen dort Leitungen haben (Lüftungsanlage: Erhitzer-/Kühlerkreis)
_GEWERK_PASST = {"san": {"san"}, "hzg": {"hzg", "rlt"}, "klt": {"klt", "rlt"}, "rlt": {"rlt"}}
_KONDENSAT_GEWERKE = {"san", "klt", "rlt"}

_sperre = threading.Lock()
_cache: dict[int, tuple[object, tuple, "Zuordnung"]] = {}
_stimmen_cache: dict[int, tuple[float, list]] = {}
_hintergrund: dict[int, "threading.Thread | _Lauf"] = {}
_fehler: dict[int, str] = {}


@dataclass
class Zuordnung:
    anlagen: dict[int, dict]                         # id -> {id, eltern_id, name, aks, gewerk, farbe}
    oberste: dict[int, int]                          # Anlage -> oberste Anlage
    je_medium: dict[str, tuple[np.ndarray, np.ndarray]]   # Medium -> (Anlage je Teil, -1 = keine; vermutet)
    zaehleranlagen: set[int]
    lage: object = None                              # die Lage, aus der gerechnet wurde (Netze passen dazu)


# ---------------------------------------------------------------------------
# Anlagen
# ---------------------------------------------------------------------------

def oberste_anlagen(anlagen: dict[int, dict]) -> dict[int, int]:
    """Anlage -> oberste Anlage ihres Pfads (zyklensicher)."""
    out: dict[int, int] = {}
    for a in anlagen:
        pfad, x = [], a
        while x in anlagen and x not in pfad and x not in out:
            pfad.append(x)
            x = anlagen[x].get("eltern_id")
        wurzel = out.get(x, pfad[-1] if pfad else a)
        if x in pfad:                    # Zyklus: die erste Anlage im Kreis gilt als oberste
            wurzel = x
        for p in pfad:
            out[p] = wurzel
    return out


def nachkommen(anlagen: dict[int, dict], aid: int) -> set[int]:
    kinder: dict[int, list[int]] = defaultdict(list)
    for a in anlagen.values():
        if a.get("eltern_id") is not None:
            kinder[a["eltern_id"]].append(a["id"])
    out, warte = {aid}, [aid]
    while warte:
        for k in kinder.get(warte.pop(), []):
            if k not in out:
                out.add(k)
                warte.append(k)
    return out


def luftart(anlagen: dict[int, dict], aid: int | None) -> str | None:
    """Luftart aus dem ersten Anlagennamen (innerste zuerst), der eine nennt."""
    gesehen = set()
    while aid in anlagen and aid not in gesehen:
        gesehen.add(aid)
        for m, muster in gewerke._LUFTART:
            if muster.search(anlagen[aid].get("name") or ""):
                return m
        aid = anlagen[aid].get("eltern_id")
    return None


def ober(werte: np.ndarray, oberste: dict[int, int]) -> np.ndarray:
    """Anlagen-ids (−1 = keine) → oberste Anlage, für ganze Arrays."""
    werte = np.asarray(werte, dtype=np.int64)
    if not len(werte):
        return werte.copy()
    u, inv = np.unique(werte, return_inverse=True)
    abb = np.array([oberste.get(int(a), int(a)) if a >= 0 else -1 for a in u.tolist()], dtype=np.int64)
    return abb[inv.reshape(-1)]


def anlage_zur_aks(aks: str, index: dict[str, int]) -> int | None:
    """Feinste vorhandene Anlage zu einer AKS (``ABC001DEF002GHI003`` -> Teilanlage ``ABC001DEF002``)."""
    s = stufen(aks)
    for i in range(len(s), 0, -1):
        a = index.get("".join(s[:i]))
        if a is not None:
            return a
    return None


# ---------------------------------------------------------------------------
# Stufe 1: sicher
# ---------------------------------------------------------------------------

def _ausbreiten(n, label: np.ndarray, nur: np.ndarray | None = None) -> np.ndarray:
    """Breitensuche von allen beschrifteten Teilen aus: unbeschriftete bekommen das nächste Label."""
    out = label.copy()
    warte = deque(int(k) for k in np.flatnonzero(out >= 0))
    while warte:
        k = warte.popleft()
        for j in n.nachbarn(k):
            if out[j] < 0 and (nur is None or nur[j]):
                out[j] = out[k]
                warte.append(int(j))
    return out


def stufe_sicher(n, baum, saat: np.ndarray, oberste: dict[int, int]) -> np.ndarray:
    """Anlage je Teil (feinste) aus der Saat: stromauf, sonst nächste im Teilnetz, dann Mehrheit."""
    anlage = np.full(n.n, -1, dtype=np.int64)
    if not (saat >= 0).any():
        return anlage
    eltern = np.asarray(baum.eltern).tolist()
    sl = saat.tolist()
    al = [-1] * n.n
    for k in np.asarray(baum.ordnung).tolist():
        s = sl[k]
        if s >= 0:
            al[k] = s
        else:
            p = eltern[k]
            if p >= 0:
                al[k] = al[p]
    anlage = _ausbreiten(n, np.array(al, dtype=np.int64))
    # Mehrheit je Teilnetz (oberste Anlage)
    ob_saat = ober(saat, oberste)
    je: dict[int, Counter] = defaultdict(Counter)
    mit = np.flatnonzero(saat >= 0)
    for kp, o in zip(n.komp[mit].tolist(), ob_saat[mit].tolist()):
        je[kp][o] += 1
    for kp, c in je.items():
        if len(c) < 2:
            continue
        sieger, anz = c.most_common(1)[0]
        if anz < MEHRHEIT * sum(c.values()):
            continue
        im = n.komp == kp
        eigen = np.where(im & (ob_saat == sieger), saat, -1)
        neu = _ausbreiten(n, eigen, nur=im)
        fremd = np.flatnonzero(im)[ober(anlage[im], oberste) != sieger]
        anlage[fremd] = neu[fremd]
    return anlage


# ---------------------------------------------------------------------------
# räumliche Suche (Raster statt KD-Baum – ohne scipy)
# ---------------------------------------------------------------------------

class Raster:
    """Strecken (x1, y1, x2, y2, z1, z2) im Raster mit ``ZELLE_M``-Zellen für Abfragen bis ``r`` –
    einmal aufbauen, oft abfragen."""

    def __init__(self, seg: np.ndarray, r: float):
        self.seg = np.asarray(seg, dtype=np.float64)
        self.r = r
        # Zelle mindestens 2 r: sonst liegt jede Strecke in vielen Zellen (Aufbau teurer als die Abfrage)
        self.zelle = c = max(ZELLE_M, 2.0 * r)
        s = self.seg
        if not len(s):
            self.schl = self.s_idx = np.zeros(0, dtype=np.int64)
            return
        lo = np.floor((np.minimum(s[:, 0:2], s[:, 2:4]) - r) / c).astype(np.int64)
        hi = np.floor((np.maximum(s[:, 0:2], s[:, 2:4]) + r) / c).astype(np.int64)
        nx, ny = hi[:, 0] - lo[:, 0] + 1, hi[:, 1] - lo[:, 1] + 1
        anz = nx * ny
        s_idx = np.repeat(np.arange(len(s)), anz)
        lokal = np.arange(int(anz.sum())) - np.repeat(np.cumsum(anz) - anz, anz)
        schl = (lo[s_idx, 0] + lokal % nx[s_idx]) * 1_000_003 + (lo[s_idx, 1] + lokal // nx[s_idx])
        folge = np.argsort(schl, kind="stable")
        self.schl, self.s_idx = schl[folge], s_idx[folge]

    def naechste(self, punkte: np.ndarray, dreid: bool = False,
                 nur: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
        """Je Punkt (x, y[, z]) die nächste Strecke höchstens ``r`` entfernt (nur Strecken mit
        ``nur[j]``): (Abstand, Index) – inf/-1, wenn keine. ``dreid``: mit Höhe, sonst Draufsicht."""
        punkte = np.asarray(punkte, dtype=np.float64)
        p_n = len(punkte)
        d_out = np.full(p_n, np.inf)
        j_out = np.full(p_n, -1, dtype=np.int64)
        if not p_n or not len(self.schl):
            return d_out, j_out
        pz = np.floor(punkte[:, 0:2] / self.zelle).astype(np.int64)
        p_schl = pz[:, 0] * 1_000_003 + pz[:, 1]
        a = np.searchsorted(self.schl, p_schl, side="left")
        m = np.searchsorted(self.schl, p_schl, side="right") - a
        if not m.sum():
            return d_out, j_out
        pi = np.repeat(np.arange(p_n), m)
        si = self.s_idx[np.repeat(a, m) + (np.arange(int(m.sum())) - np.repeat(np.cumsum(m) - m, m))]
        if nur is not None:
            ok = nur[si]
            pi, si = pi[ok], si[ok]
        s = self.seg[si]
        null = np.zeros(len(s))
        p0 = np.column_stack([s[:, 0], s[:, 1], s[:, 4] if dreid else null])
        p1 = np.column_stack([s[:, 2], s[:, 3], s[:, 5] if dreid else null])
        q = punkte[pi]
        q = np.column_stack([q[:, 0], q[:, 1], q[:, 2] if dreid and punkte.shape[1] > 2 else null])
        v = p1 - p0
        ll = (v * v).sum(axis=1)
        t = np.where(ll > 0, ((q - p0) * v).sum(axis=1) / np.where(ll > 0, ll, 1.0), 0.0).clip(0.0, 1.0)
        d = np.linalg.norm(q - (p0 + t[:, None] * v), axis=1)
        ok = d <= self.r
        pi, si, d = pi[ok], si[ok], d[ok]
        folge = np.lexsort((d, pi))
        pi, si, d = pi[folge], si[folge], d[folge]
        erst = np.ones(len(pi), dtype=bool)
        erst[1:] = pi[1:] != pi[:-1]
        d_out[pi[erst]] = d[erst]
        j_out[pi[erst]] = si[erst]
        return d_out, j_out


def naechste(punkte: np.ndarray, seg: np.ndarray, r: float, dreid: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """Je Punkt die nächste Strecke höchstens ``r`` entfernt: (Abstand, Index), inf/-1 = keine."""
    return Raster(seg, r).naechste(punkte, dreid)


# ---------------------------------------------------------------------------
# Stufe 2: vermutet
# ---------------------------------------------------------------------------

def stufe_kennzeichnung(n, anlage: np.ndarray, vermutet: np.ndarray, stimmen: list[tuple[int, float, float, int]],
                        oberste: dict[int, int], knoten_stimmen: np.ndarray | None = None) -> int:
    """Teilnetze ohne Anlage über Kennzeichnungen in der Nähe (``stimmen``: (geschoss_id, x, y, anlage));
    ``knoten_stimmen``: Anlage je Teil aus Datenblöcken direkt am Teil (-1 = keine). Gibt die Zahl
    neu zugeordneter Teile zurück."""
    frei = anlage < 0
    if not frei.any():
        return 0
    je: dict[int, list[int]] = defaultdict(list)
    seg_k = n.seg_knoten
    nach_g: dict[int, list[tuple[float, float, int]]] = defaultdict(list)
    for g, x, y, a in stimmen:
        nach_g[int(g)].append((x, y, a))
    for g, liste in nach_g.items():
        sel = np.flatnonzero(n.geschoss_id[seg_k] == g)
        if not len(sel):
            continue
        p = np.array([(x, y) for x, y, _ in liste])
        _, j = naechste(p, n.seg[sel], KENNZ_M)
        for (_, _, a), jj in zip(liste, j.tolist()):
            if jj < 0:
                continue
            k = int(seg_k[sel[jj]])
            if frei[k]:
                je[int(n.komp[k])].append(a)
    if knoten_stimmen is not None:
        for k in np.flatnonzero(frei & (knoten_stimmen >= 0)).tolist():
            je[int(n.komp[k])].append(int(knoten_stimmen[k]))
    ziel = {}
    for kp, liste in je.items():
        c = Counter(oberste.get(a, a) for a in liste)
        sieger, anz = c.most_common(1)[0]
        if anz >= MEHRHEIT * len(liste):
            ziel[kp] = Counter(a for a in liste if oberste.get(a, a) == sieger).most_common(1)[0][0]
    return _setze_teilnetze(n, anlage, vermutet, frei, ziel)


def _setze_teilnetze(n, anlage: np.ndarray, vermutet: np.ndarray, frei: np.ndarray, ziel: dict[int, int]) -> int:
    """Freie Teile der Teilnetze in ``ziel`` (Teilnetz -> Anlage) zuordnen, als vermutet."""
    if not ziel:
        return 0
    je_komp = np.full(int(n.komp.max()) + 1, -1, dtype=np.int64)
    je_komp[np.fromiter(ziel.keys(), dtype=np.int64)] = np.fromiter(ziel.values(), dtype=np.int64)
    im = frei & (je_komp[n.komp] >= 0)
    anlage[im] = je_komp[n.komp[im]]
    vermutet[im] = True
    return int(im.sum())


def stufe_nachbar(n, anlage: np.ndarray, vermutet: np.ndarray, oberste: dict[int, int]) -> int:
    """Teilnetze ohne Anlage, die dicht an genau einer (obersten) Anlage anschließen."""
    gesamt = 0
    seg_k = n.seg_knoten
    seg_g = n.geschoss_id[seg_k]
    raster: dict[int, tuple[np.ndarray, Raster]] = {}
    for _ in range(NACHBAR_RUNDEN):
        frei = anlage < 0
        if not frei.any() or frei.all():
            break
        treffer: dict[int, list[int]] = defaultdict(list)
        for g in np.unique(seg_g[frei[seg_k]]).tolist():
            if g not in raster:
                sel = np.flatnonzero(seg_g == g)
                raster[g] = (sel, Raster(n.seg[sel], NACHBAR_M))
            sel, r = raster[g]
            frei_s = frei[seg_k[sel]]
            if frei_s.all():
                continue
            f_sel = sel[frei_s]
            s = n.seg[f_sel].astype(np.float64)
            punkte = np.concatenate([s[:, [0, 1, 4]], s[:, [2, 3, 5]]])
            herkunft = np.concatenate([f_sel, f_sel])
            _, j = r.naechste(punkte, dreid=True, nur=~frei_s)
            ok = j >= 0
            for f, jj in zip(herkunft[ok].tolist(), j[ok].tolist()):
                treffer[int(n.komp[seg_k[f]])].append(int(anlage[seg_k[sel[jj]]]))
        ziel = {kp: Counter(liste).most_common(1)[0][0] for kp, liste in treffer.items()
                if len({oberste.get(a, a) for a in liste}) == 1}
        neu = _setze_teilnetze(n, anlage, vermutet, anlage < 0, ziel)
        gesamt += neu
        if not neu:
            break
    return gesamt


# ---------------------------------------------------------------------------
# Gebäude: Zuordnung aus Lage + Datenbank + Kennzeichnungen
# ---------------------------------------------------------------------------

def _plan_stimmen(plan: dict, ox: float, oy: float, basis: Path) -> list[tuple[int, float, float, str]]:
    """(geschoss_id, x, y, AKS) aller Kennzeichnungen und Datenblöcke eines Plans (zwischengespeichert)."""
    pfad = basis / str(plan["id"]) / "aks.json"
    try:
        mt = pfad.stat().st_mtime
    except OSError:
        return []
    alt = _stimmen_cache.get(plan["id"])
    if alt and alt[0] == mt:
        return alt[1]
    try:
        daten = json.loads(pfad.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    eintraege = []
    for e in daten.get("kennzeichnungen", []):
        aks, _ = aus_kennzeichnung(e.get("a") or {})
        if aks:
            eintraege.append((e, aks))
    for e in daten.get("datenbloecke", []):
        aks, _ = aus_stlb((e.get("a") or {}).get("STLBNUM", ""))
        if aks:
            eintraege.append((e, aks))
    out = []
    if eintraege:
        t = Transformation(plan["einheit_faktor"] or 1.0, plan["drehung_grad"] or 0.0, plan["versatz_x"] or 0.0,
                           plan["versatz_y"] or 0.0, ox, oy)
        xy = t.punkte(np.array([[float(e["x"]), float(e["y"])] for e, _ in eintraege]))
        out = [(plan["geschoss_id"], float(p[0]), float(p[1]), aks) for p, (_, aks) in zip(xy, eintraege)]
    _stimmen_cache[plan["id"]] = (mt, out)
    return out


def _komponente(aks: str) -> str:
    st = stufen(aks)
    return st[2][:3] if len(st) >= 3 else ""


def gewerk_passt(medium: str, gewerk: str | None) -> bool:
    """Darf eine Anlage dieses Gewerks Leitungen des Mediums haben? Ohne Gewerk: ja."""
    if not gewerk or gewerk == "sonst":
        return True
    if gewerk in _OHNE_LEITUNG:
        return False
    if medium == "kondensat":
        return gewerk in _KONDENSAT_GEWERKE
    g = gewerke.MEDIUM_GEWERK.get(medium)
    return g is None or gewerk in _GEWERK_PASST.get(g, {g})


def stimmt_fuer(medium: str, komponente: str, gewerk: str | None, la: str | None) -> bool:
    """Passt eine Kennzeichnung zum Medium? Nur Anlagen, deren Gewerk dort Leitungen hat (``gewerk_passt``); an
    Luftnetzen nur die passende Luftart; an Rohren keine reinen Luft-Kennzeichnungen (Kanal, Klappe einer Luftart).
    ``komponente`` = Kürzel der dritten AKS-Stufe (leer = Kennzeichnung einer (Teil-)Anlage),
    ``la`` = Luftart der Anlage (``luftart``)."""
    if not gewerk_passt(medium, gewerk):
        return False
    if gewerke.ist_luftnetz(medium):
        return la in (None, medium)
    if la is None:
        return True
    return bool(komponente) and not gewerke.LUFT_TYP.match(komponente.lower())


def zuordnung(gebaeude_id: int) -> Zuordnung:
    """Zuordnung Netzteil -> Anlage für alle Medien (``netz.NetzFehlt`` ohne Netz)."""
    lage = fluss.ermittle(gebaeude_id)
    with db.verbindung() as conn:
        anlagen = {r["id"]: dict(r) for r in conn.execute(
            "SELECT id, eltern_id, name, aks, gewerk, farbe FROM anlagen WHERE gebaeude_id=?", (gebaeude_id,))}
        geb = conn.execute("SELECT origin_x, origin_y FROM gebaeude WHERE id=?", (gebaeude_id,)).fetchone()
        plaene = [dict(r) for r in conn.execute(
            "SELECT p.id, p.geschoss_id, p.einheit_faktor, p.drehung_grad, p.versatz_x, p.versatz_y FROM plaene p "
            "JOIN geschosse g ON g.id = p.geschoss_id WHERE g.gebaeude_id=? AND p.aktiv=1 AND p.status='fertig' "
            "AND p.art LIKE 'tga-%' ORDER BY p.id", (gebaeude_id,))]
    ox, oy = (geb["origin_x"] or 0.0, geb["origin_y"] or 0.0) if geb else (0.0, 0.0)
    basis = get_settings().plan_ordner
    stimmen_roh = [s for p in plaene for s in _plan_stimmen(p, ox, oy, basis)]
    stand = (tuple((a["id"], a["eltern_id"], a["name"], a["aks"], a["gewerk"]) for a in anlagen.values()),
             tuple((p["id"], (_stimmen_cache.get(p["id"]) or (None,))[0]) for p in plaene))
    with _sperre:
        alt = _cache.get(gebaeude_id)
    if alt and alt[0] is lage and alt[1] == stand:
        return alt[2]

    oberste = oberste_anlagen(anlagen)
    ag = gewerke.anlagen_gewerke(anlagen)
    index = {a["aks"]: a["id"] for a in anlagen.values() if a.get("aks")}
    # Zähleranlagen: oberste Anlagen, deren Bauteile überwiegend Zähler sind
    alle, zaehler = Counter(), Counter()
    for b in lage.bauteile.values():
        if b.get("anlage_id") in oberste:
            o = oberste[b["anlage_id"]]
            alle[o] += 1
            if gewerke.ist_zaehler(lage.typen.get(b["typ_id"])):
                zaehler[o] += 1
    zaehleranlagen = {o for o, n_ in alle.items() if zaehler[o] >= ZAEHLER_ANTEIL * n_}

    def saat_von(b: int) -> int:
        x = lage.bauteile[b]
        a = x.get("anlage_id")
        if a not in oberste or oberste[a] in zaehleranlagen or gewerke.ist_zaehler(lage.typen.get(x["typ_id"])):
            return -1
        return int(a)

    stimmen_aid = [(g, x, y, anlage_zur_aks(aks, index), _komponente(aks)) for g, x, y, aks in stimmen_roh]
    stimmen_aid = [s for s in stimmen_aid if s[3] is not None and oberste.get(s[3]) not in zaehleranlagen]
    la = {a: luftart(anlagen, a) for a in {s[3] for s in stimmen_aid}}
    je_medium = {}
    for m, n in lage.netze.items():
        e = lage.ergebnisse[m]
        saat = np.full(n.n, -1, dtype=np.int64)
        for k, bids in e.am_knoten.items():
            for b in bids:
                s = saat_von(b)
                if s >= 0 and gewerk_passt(m, ag.get(s)):
                    saat[k] = s
                    break
        anlage = stufe_sicher(n, e.baum, saat, oberste)
        vermutet = np.zeros(n.n, dtype=bool)
        passt: dict[tuple[int, str], bool] = {}
        st = []
        for g, x, y, a, komp in stimmen_aid:
            ok = passt.get((a, komp))
            if ok is None:
                ok = passt[(a, komp)] = stimmt_fuer(m, komp, ag.get(a), la[a])
            if ok:
                st.append((g, x, y, a))
        kn = np.full(n.n, -1, dtype=np.int64)
        namen = n.namen.get("anlagen", [])
        if len(namen) and (n.anlage >= 0).any():
            def am_teil(x: str) -> int:
                a = index.get(x, -1)
                return a if a >= 0 and oberste.get(a) not in zaehleranlagen and gewerk_passt(m, ag.get(a)) else -1
            abb = np.array([am_teil(x) for x in namen], dtype=np.int64)
            mit = n.anlage >= 0
            kn[mit] = abb[n.anlage[mit]]
        stufe_kennzeichnung(n, anlage, vermutet, st, oberste, kn)
        stufe_nachbar(n, anlage, vermutet, oberste)
        je_medium[m] = (anlage, vermutet)
    zu = Zuordnung(anlagen, oberste, je_medium, zaehleranlagen, lage)
    with _sperre:
        _cache[gebaeude_id] = (lage, stand, zu)
    return zu


def _im_hintergrund(gebaeude_id: int) -> None:
    try:
        zuordnung(gebaeude_id)
    except Exception as ex:                      # noqa: BLE001 – wird beim nächsten Abruf gemeldet
        log.exception("Zuordnung Leitungen → Anlagen für Gebäude %s fehlgeschlagen", gebaeude_id)
        with _sperre:
            _fehler[gebaeude_id] = str(ex) or type(ex).__name__


class _Lauf:
    """Eintrag in ``_hintergrund`` für eine Zuordnung in einem fremden Thread (Vorrechnen): ``bereit`` sieht
    sie als laufend, solange sie rechnet – nicht, solange der Thread danach noch anderes tut."""

    def __init__(self):
        self._fertig = threading.Event()

    def is_alive(self) -> bool:
        return not self._fertig.is_set()

    def ende(self) -> None:
        self._fertig.set()


def vorrechnen_jetzt(gebaeude_id: int) -> None:
    """Fließrichtung und Zuordnung im laufenden (Hintergrund-)Thread rechnen, damit der nächste Aufruf nicht
    wartet. Rechnet gerade schon ein Lauf für den Browser, reicht der."""
    lauf = _Lauf()
    with _sperre:
        t = _hintergrund.get(gebaeude_id)
        if t is not None and t.is_alive():
            return
        _hintergrund[gebaeude_id] = lauf
    try:
        zuordnung(gebaeude_id)
    except Exception:                        # nur melden – der nächste Aufruf aus dem Browser versucht es selbst
        log.exception("Vorrechnen der Zuordnung für Gebäude %s fehlgeschlagen", gebaeude_id)
    finally:
        lauf.ende()


def vergiss() -> None:
    """Zwischengespeicherte Zuordnungen verwerfen (nach dem Zurücksetzen der Datenbank)."""
    with _sperre:
        _cache.clear()
        _fehler.clear()


def plane_vorrechnen(verzoegerung: float = VORRECHNEN_NACH_START_S) -> None:
    """Nach dem Start: für jedes Gebäude mit Leitungsnetz im Voraus zuordnen (Warteschlange, niedrige
    Priorität). Sonst rechnet der erste Aufruf nach einem Neustart auf HA rund eine Minute; danach belegt das
    Add-on rund 200 MB mehr (EPH 2026-12: 60 → 250 MB)."""
    from . import netz
    daten = get_settings().daten_ordner
    with db.verbindung() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM gebaeude ORDER BY id")]
    ids = [g for g in ids if netz.info(g) is not None]
    if not ids:
        return

    def lauf():
        auslastung.niedriger_thread()
        for gid in ids:
            if get_settings().daten_ordner != daten:      # anderer Datenordner (Tests)
                return
            if auslastung.wartet_schon("vorrechnen", gid) or auslastung.wartet_schon("abgleich", gid):
                continue                                   # der Abgleich ordnet danach ohnehin zu
            try:
                with auslastung.schwer("vorrechnen", gid, "Anlagen zuordnen (im Voraus)", auslastung.MIN_FREI_KLEIN_MB):
                    if netz.info(gid) is not None:
                        vorrechnen_jetzt(gid)
            except Exception:                              # Hintergrund: nie abstürzen
                log.exception("Vorrechnen für Gebäude %s fehlgeschlagen", gid)

    t = threading.Timer(verzoegerung, lauf)
    t.daemon = True
    t.start()


def bereit(gebaeude_id: int) -> Zuordnung | None:
    """Zuordnung, wenn sie ohne langes Rechnen zu haben ist (Lage aktuell und schon einmal zugeordnet – dann
    höchstens die Anlagen neu, wenige Sekunden). Sonst im Hintergrund anstoßen und None: der erste Aufruf nach
    einem Neustart rechnet auf HA rund eine Minute (Andocken aller Medien), so lange antwortet die API 202.
    Ist der letzte Lauf im Hintergrund gescheitert: ``RuntimeError``."""
    lage = fluss.lage_bereit(gebaeude_id)
    with _sperre:
        alt = _cache.get(gebaeude_id)
        t = _hintergrund.get(gebaeude_id)
        laeuft = t is not None and t.is_alive()
        fehler = None if laeuft else _fehler.pop(gebaeude_id, None)
        fertig = lage is not None and alt is not None and alt[0] is lage and not laeuft
        if not (fehler or fertig or laeuft):
            t = threading.Thread(target=auslastung.im_hintergrund, args=(_im_hintergrund, gebaeude_id), daemon=True,
                                 name=f"anlagennetz-{gebaeude_id}")
            _hintergrund[gebaeude_id] = t
            t.start()
    if fehler:
        raise RuntimeError(fehler)
    return zuordnung(gebaeude_id) if fertig else None


# ---------------------------------------------------------------------------
# Antworten für die API
# ---------------------------------------------------------------------------

def _b64(a: np.ndarray, typ: str) -> str:
    return base64.b64encode(np.ascontiguousarray(a, dtype=typ).tobytes()).decode("ascii")


def _laenge(n) -> np.ndarray:
    """Länge je Teil entlang der Anzeige-Linien (Rohr = Achse, Kanal/Formteil = Ende–Mitte–Ende; ohne Verteiler)."""
    s = n.seg.astype(np.float64)
    l_seg = np.sqrt((s[:, 2] - s[:, 0]) ** 2 + (s[:, 3] - s[:, 1]) ** 2 + (s[:, 5] - s[:, 4]) ** 2)
    out = np.zeros(n.n)
    np.add.at(out, n.seg_knoten, np.where(n.verteiler[n.seg_knoten], 0.0, l_seg))
    return out


def _box(box, seg: np.ndarray):
    if not len(seg):
        return box
    s = seg.astype(np.float64)
    xy = np.concatenate([s[:, 0:2], s[:, 2:4]])
    lo, hi = xy.min(axis=0), xy.max(axis=0)
    return [min(box[0], lo[0]), min(box[1], lo[1]), max(box[2], hi[0]), max(box[3], hi[1])] if box else [*lo, *hi]


def _medien_folge(medien) -> list[str]:
    return sorted(medien, key=lambda m: (_MEDIEN_RANG.get(m, 999), m))


def fuer_anlage(gebaeude_id: int, anlage_id: int) -> dict:
    """Leitungen einer Anlage samt Teilanlagen: je Medium, je Geschoss, Geometrie (sicher/vermutet)."""
    zu = zuordnung(gebaeude_id)
    if anlage_id not in zu.anlagen:
        raise LookupError("Anlage nicht gefunden.")
    lage = zu.lage
    ids = np.array(sorted(nachkommen(zu.anlagen, anlage_id)), dtype=np.int64)
    a = zu.anlagen[anlage_id]
    medien, geo, box = [], defaultdict(lambda: {"seg": [], "farbe": [], "vermutet": []}), None
    teile_g: Counter = Counter()
    for m in _medien_folge(zu.je_medium):
        anlage, verm = zu.je_medium[m]
        im = np.isin(anlage, ids)
        if not im.any():
            continue
        n = lage.netze[m]
        info = lage.info["medien"].get(m, {})
        j = len(medien)
        medien.append({"medium": m, "name": info.get("name", m), "farbe": info.get("farbe", "#888888"),
                       "teile": int(im.sum()), "vermutet": int((im & verm).sum()),
                       "laenge_m": round(float(_laenge(n)[im].sum()), 1)})
        for g, c in Counter(n.geschoss_id[im].tolist()).items():
            teile_g[int(g)] += c
        sk = n.seg_knoten
        sel = im[sk]
        for g in np.unique(n.geschoss_id[sk[sel]]).tolist():
            s_g = sel & (n.geschoss_id[sk] == g)
            x = geo[int(g)]
            x["seg"].append(n.seg[s_g])
            x["farbe"].append(np.full(int(s_g.sum()), j, dtype=np.uint8))
            x["vermutet"].append(verm[sk[s_g]].astype(np.uint8))
            box = _box(box, n.seg[s_g])
    geschosse = [{"geschoss_id": g["id"], "kurz": g["kurz"], "teile": teile_g[g["id"]]}
                 for g in lage.geschosse if teile_g.get(g["id"])]
    id_menge = set(ids.tolist())
    bauteile = sorted(b for b, x in lage.bauteile.items() if x.get("anlage_id") in id_menge)
    hinweise = []
    if not medien:
        hinweise.append("Dieser Anlage ist keine Leitung zugeordnet: an den Leitungen der TGA-Pläne hängt kein "
                        "Bauteil der Anlage, und keine Kennzeichnung steht daneben.")
    elif any(x["vermutet"] for x in medien):
        hinweise.append("Gestrichelt: vermutet – an diesen Stücken hängt kein Bauteil der Anlage, sie schließen an "
                        "ein zugeordnetes Stück an oder eine Kennzeichnung steht daneben.")
    return {
        "anlage": {"id": a["id"], "name": a["name"], "aks": a.get("aks"), "farbe": a.get("farbe")},
        "medien": medien, "geschosse": geschosse,
        "geometrie": {str(g): {"seg": _b64(np.concatenate(x["seg"]), "<f4"),
                               "farbe": _b64(np.concatenate(x["farbe"]), "<u1"),
                               "vermutet": _b64(np.concatenate(x["vermutet"]), "<u1")} for g, x in geo.items()},
        "box": [round(float(v), 2) for v in box] if box else None,
        "bauteile": bauteile, "hinweise": hinweise, "netz_erstellt": lage.info.get("erstellt"),
    }


def uebersicht(gebaeude_id: int, gewerk: str | None = None) -> dict:
    """Alle Anlagen eines Gewerks mit ihren Leitungen, je Anlage eine Farbe (wie die Zählerbereiche)."""
    zu = zuordnung(gebaeude_id)
    lage = zu.lage
    je_gewerk: Counter = Counter()
    for m, (anlage, _) in zu.je_medium.items():
        g = gewerke.MEDIUM_GEWERK.get(m)
        if g:
            je_gewerk[g] += int((anlage >= 0).sum())
    gewerke_liste = [{"gewerk": g, "name": gewerke.NAME[g], "teile": je_gewerk[g]}
                     for g, *_ in gewerke.GEWERKE if je_gewerk.get(g)]
    if gewerk is None:
        gewerk = gewerke_liste[0]["gewerk"] if gewerke_liste else None
    antwort = {"gewerk": gewerk, "gewerke": gewerke_liste, "anlagen": [], "geometrie": {}, "box": None,
               "netz_erstellt": lage.info.get("erstellt")}
    medien = [m for m in _medien_folge(zu.je_medium) if gewerke.MEDIUM_GEWERK.get(m) == gewerk]
    if not medien:
        return antwort
    gkurz = {g["id"]: g["kurz"] for g in lage.geschosse}
    grang = {g["id"]: j for j, g in enumerate(lage.geschosse)}
    teile, verm_n, gesch, med = Counter(), Counter(), defaultdict(set), defaultdict(set)
    ober_je_medium = {}
    for m in medien:
        anlage, verm = zu.je_medium[m]
        n = lage.netze[m]
        ob = ober(anlage, zu.oberste)
        ober_je_medium[m] = ob
        mit = ob >= 0
        for o, c in Counter(ob[mit].tolist()).items():
            teile[o] += c
            med[o].add(m)
        for o, c in Counter(ob[mit & verm].tolist()).items():
            verm_n[o] += c
        for o, g in set(zip(ob[mit].tolist(), n.geschoss_id[mit].tolist())):
            gesch[o].add(int(g))
    folge = sorted(teile, key=lambda o: (-teile[o], zu.anlagen.get(o, {}).get("aks") or "", o))
    pos_arr = np.zeros(max(folge, default=0) + 1, dtype=np.uint16)   # oberste Anlage -> Index in der Liste
    pos_arr[np.array(folge, dtype=np.int64)] = np.arange(len(folge), dtype=np.uint16)
    for j, o in enumerate(folge):
        a = zu.anlagen.get(o, {"id": o, "name": "?", "aks": None})
        antwort["anlagen"].append({
            "id": o, "name": a["name"], "aks": a.get("aks"), "index": j, "farbe": fluss.FARBEN[j % len(fluss.FARBEN)],
            "teile": teile[o], "vermutet": verm_n[o], "medien": _medien_folge(med[o]),
            "geschosse": [gkurz.get(g, "?") for g in sorted(gesch[o], key=lambda g: grang.get(g, 0))],
        })
    geo: dict[int, dict[str, list]] = defaultdict(lambda: {"seg": [], "anlage": [], "vermutet": []})
    box = None
    for m in medien:
        n = lage.netze[m]
        ob = ober_je_medium[m]
        _, verm = zu.je_medium[m]
        sk = n.seg_knoten
        sel = ob[sk] >= 0
        for g in np.unique(n.geschoss_id[sk[sel]]).tolist():
            s_g = sel & (n.geschoss_id[sk] == g)
            x = geo[int(g)]
            x["seg"].append(n.seg[s_g])
            x["anlage"].append(pos_arr[ob[sk[s_g]]])
            x["vermutet"].append(verm[sk[s_g]].astype(np.uint8))
            box = _box(box, n.seg[s_g])
    antwort["geometrie"] = {str(g): {"seg": _b64(np.concatenate(x["seg"]), "<f4"),
                                     "anlage": _b64(np.concatenate(x["anlage"]), "<u2"),
                                     "vermutet": _b64(np.concatenate(x["vermutet"]), "<u1")} for g, x in geo.items()}
    antwort["box"] = [round(float(v), 2) for v in box] if box else None
    return antwort


def anlage_von_bauteil(gebaeude_id: int, bauteil_id: int) -> int | None:
    """Oberste Anlage eines Bauteils (für „Anlage im Plan“ in der Bauteilkarte)."""
    with db.verbindung() as conn:
        r = conn.execute("SELECT anlage_id FROM bauteile WHERE id=? AND gebaeude_id=?", (bauteil_id, gebaeude_id)).fetchone()
        if r is None or r["anlage_id"] is None:
            return None
        anlagen = {x["id"]: dict(x) for x in conn.execute("SELECT id, eltern_id FROM anlagen WHERE gebaeude_id=?",
                                                           (gebaeude_id,))}
    return oberste_anlagen(anlagen).get(r["anlage_id"])


__all__ = ["Zuordnung", "zuordnung", "bereit", "vorrechnen_jetzt", "plane_vorrechnen", "vergiss", "gewerk_passt", "fuer_anlage", "uebersicht", "Raster", "naechste", "stufe_sicher", "stufe_kennzeichnung",
           "stufe_nachbar", "stimmt_fuer", "oberste_anlagen", "nachkommen", "luftart", "anlage_zur_aks"]
