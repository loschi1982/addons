"""Leitungsnetz über alle Geschosse aus den Rohrnetz-Teilen der TGA-Pläne (``netz.npz``).

Jeder Proxy mit 3D-Netz (EPH/CATS: ein Rohrstück, Bogen, Ventil, Zähler, Verteiler …)
ist ein **Knoten**. Kanten entstehen nur aus der Geometrie, je Medium getrennt
(Trinkwasser kalt, warm, Schmutzwasser …); Geräte-Layer (``…_OBJEKT``: Armaturen, Zähler,
Verteiler) gehören zu jedem Medium ihrer Kostengruppe.

Regeln (am EPH-Wasserplansatz für KWZ066 erarbeitet, Maße in m):

- gemeinsame Netzpunkte (Raster ``TOL``, zwei versetzte Raster)
- **Spalt**: ein Ende (Ring-Mittelpunkt) liegt ≤ ``SPALT`` vor einem anderen Teil
  (Verschraubungen an Zählern/Armaturen sind nicht gezeichnet)
- **Mantel**: lange Rohre haben nur an den Enden Netzpunkte – ein Ende, das in der Achse
  eines anderen Rohrs liegt (überlappende Stücke), ist verbunden. Abzweige auf den Mantel
  zählen bewusst nicht (das waren Kreuzungen)
- **Großgeräte** (> ``GROSSGERAET``, z. B. Verteiler, Druckerhöhung): Rohrenden im Kasten.
  Flach gezeichnete Bodengeräte (nur Grundplatte) reichen ``FLACH_HOCH`` hoch – nicht der
  Verteiler (auf ihm stehen die Zähler, das wäre ein Kurzschluss)
- **Geschossübergang**: senkrechtes Rohrende oben im Geschoss n trifft im Geschoss n+1 ein
  Teil nahe dessen Fußboden an derselben Stelle (und umgekehrt)
- **Schacht mit Versatz** („unsicher“): offenes senkrechtes Ende oben in n ↔ offenes
  senkrechtes Ende unten in n+1, gleicher Layer-Bereich (``K_``, ``H_`` …), gegenseitig
  nächstes Paar ≤ ``VERSATZ_MAX`` (EPH-Konzert: Steigleitungen je Geschoss bis 0,8 m versetzt)

Ausgabe je Medium ``<medium>.npz`` + ``netz.json`` im Zielordner. Aufgerufen als
Unterprozess (CPU-lastig, hält den GIL): ``python -m app.cad.rohrnetz <auftrag.json> <ziel>``.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .aks import aus_stlb, stufen
from .geometrie_format import Transformation, lade_netz
from .medien import KANAL_KLASSE, beschreibung, medium as medium_von, nur_ebene

#: Stand der Verbindungsregeln – geht in die Prüfsumme des Netzes ein, damit ein Update mit neuen
#: Regeln das berechnete Netz als veraltet meldet (2: Luftkanäle über die Decke, 0.15)
REGELN = 2
TOL = 0.02             # gemeinsame Netzpunkte
SPALT = 0.075          # Enden-Spalt (Verschraubung)
MANTEL_TOL = 0.015     # Ende in der Achse eines anderen Rohrs
ZELLE = 1.0            # Raster für die Mantel-Suche
GROSSGERAET = 0.8      # Geräte-Kasten nur ab dieser Ausdehnung
FLACH_HOCH = 2.0       # flaches Bodengerät reicht so hoch
STEIG_XY = 0.05        # senkrecht ↔ senkrecht über die Decke
UEBER_XY = 0.06        # senkrecht ↔ Bogen/liegendes Rohr im Nachbargeschoss
OBEN_AB = 1.5          # „oben im Geschoss“ (über FFB)
UNTEN_BIS = 0.6        # „unten im Geschoss“
VERSATZ_MAX = 1.0      # unsichere Schacht-Verbindung
NAH_BLOCK = 0.3        # Datenblock (AKS) gehört zum Teil
ENDE_TOL = 0.005       # Ring-Punkte am Ende
FLAECHE_TOL = 0.05     # Punkte der Endfläche eines senkrechten Kanals (Höhe um das Ende)
KANAL_QUER_MAX = 2.0   # größere Endflächen sind kein Steigschacht (Formteile, Geräte-Stutzen)
GUETE_GUT = 0.05       # Achse gilt als Rohrachse, wenn der Abstand der Punkte so wenig streut

GERAET = re.compile(r"OBJEKT|GER(?:AE|Ä)T|ARMATUR|BRANDSCHUTZ", re.I)   # BRANDSCHUTZ: Klappen in Lüftungsplänen
_KG = re.compile(r"(?:^|[^0-9])(4[1-8]\d)(?=[^0-9]|$)")

ART_SICHER, ART_UNSICHER = 0, 1


def kg_von(layer: str) -> str | None:
    m = _KG.search(layer or "")
    return m.group(1) if m else None


def bereich_von(layer: str) -> str:
    """Layer-Bereich vor dem ersten Trenner (EPH: ``K`` aus ``K_412_TWK``)."""
    return re.split(r"[_\- ]", (layer or "").upper(), maxsplit=1)[0]


# ---------------------------------------------------------------------------
# Teile
# ---------------------------------------------------------------------------

class Teile:
    """Alle Netzteile eines Gebäudes (alle Medien). Punkte in Gebäude-m, z über FFB."""

    def __init__(self) -> None:
        self.punkte: list[np.ndarray] = []
        self.geschoss: list[int] = []        # Index in der Geschossreihe (unten → oben)
        self.plan: list[int] = []
        self.layer: list[str] = []
        self.klasse: list[str] = []
        self.medium: list[str | None] = []   # nur Leitungs-Layer
        self.geraet: list[bool] = []
        self.kg: list[str | None] = []

    def __len__(self) -> int:
        return len(self.punkte)

    def merkmale(self) -> None:
        """Enden, Achse, Radius, Kasten, Mitte je Teil (einmal, SVD je Teil)."""
        n = len(self)
        self.ende0 = np.full((n, 3), np.nan)
        self.ende1 = np.full((n, 3), np.nan)
        self.radius = np.zeros(n)
        self.rohr = np.zeros(n, dtype=bool)
        # Luftkanal (Leitungsteil einer CATS-Luftklasse): Geschossübergang über den Querschnitt
        self.kanal = np.array([self.medium[i] is not None and bool(KANAL_KLASSE.match(self.klasse[i] or ""))
                               for i in range(n)], dtype=bool)
        self.lo = np.zeros((n, 3))
        self.hi = np.zeros((n, 3))
        self.mitte = np.zeros((n, 3))
        for i, p in enumerate(self.punkte):
            p = p.astype(np.float64)
            self.lo[i], self.hi[i], self.mitte[i] = p.min(axis=0), p.max(axis=0), p.mean(axis=0)
            e = enden(p)
            if e is None:
                continue
            self.ende0[i], self.ende1[i], guete, r, laenge = e
            kl = self.klasse[i].upper()
            self.rohr[i] = ("ROHR" in kl) or (not kl and guete < 0.2 and laenge > 3 * r)
            if self.rohr[i]:
                v = self.ende1[i] - self.ende0[i]
                lang = np.linalg.norm(v)
                if lang > 1e-9:
                    self.radius[i] = float(np.median(np.linalg.norm(np.cross(p - self.ende0[i], v / lang), axis=1)))

    def hat_enden(self, i: int) -> bool:
        return bool(np.isfinite(self.ende0[i, 0]))

    def senkrecht(self, i: int) -> bool:
        if not self.hat_enden(i):
            return False
        v = self.ende1[i] - self.ende0[i]
        lang = np.linalg.norm(v)
        return lang >= 0.02 and abs(v[2]) / lang >= 0.9

    def anzeige(self, i: int) -> np.ndarray:
        """Linienstücke (k, 6) für die Darstellung: Rohr = Achse, Formstück/Gerät = Ende–Mitte–Ende."""
        if not self.hat_enden(i):
            return np.zeros((0, 6))
        a, b, c = self.ende0[i], self.ende1[i], self.mitte[i]
        if self.rohr[i]:
            return np.array([[a[0], a[1], b[0], b[1], a[2], b[2]]])
        return np.array([[a[0], a[1], c[0], c[1], a[2], c[2]], [c[0], c[1], b[0], b[1], c[2], b[2]]])


def punkt_strecke(p: np.ndarray, s: np.ndarray) -> np.ndarray:
    """Abstand Punkt (3,) zu Strecken (k, 6) = x1, y1, x2, y2, z1, z2 (Anzeige-Format)."""
    a = s[:, [0, 1, 4]]
    ab = s[:, [2, 3, 5]] - a
    ll = (ab ** 2).sum(axis=1)
    t = np.clip(np.where(ll > 0, ((p - a) * ab).sum(axis=1) / np.where(ll > 0, ll, 1), 0.0), 0, 1)
    return np.linalg.norm(a + t[:, None] * ab - p, axis=1)


def enden(p: np.ndarray):
    """(Ende0, Ende1, Güte, mittlerer Radius, Länge) – Ring-Mittelpunkte an beiden Enden.
    Achse = die Richtung, um die die Punkte im gleichen Abstand liegen (Hauptachse oder
    kleinste Achse: kurze, dicke Stummel sind kürzer als ihr Durchmesser)."""
    if len(p) < 3:
        return None
    c = p.mean(axis=0)
    q = p - c
    try:
        _, _, vt = np.linalg.svd(q, full_matrices=False)
    except np.linalg.LinAlgError:
        return None
    kand = []
    for achse in (vt[0], vt[-1]):
        t = q @ achse
        r = np.linalg.norm(q - np.outer(t, achse), axis=1)
        kand.append((float(r.std() / max(r.mean(), 1e-9)), t, float(r.mean())))
    # Rohr aus nur zwei Ringen (EPH-Steigleitung 35 mm × 4 m): auch quer zur Achse liegen alle
    # Punkte fast gleich weit weg (± Rohrradius auf 2 m) – sind beide Achsen gut, gilt der
    # kleinere Radius, sonst die bessere Güte (Bogen, Formstück)
    gut = [k for k in kand if k[0] <= GUETE_GUT]
    guete, t, r = min(gut, key=lambda k: k[2]) if gut else min(kand, key=lambda k: k[0])
    return (p[t <= t.min() + ENDE_TOL].mean(axis=0), p[t >= t.max() - ENDE_TOL].mean(axis=0),
            guete, r, float(t.max() - t.min()))


def lade_teile(auftrag: dict) -> tuple[Teile, list[dict], list[int]]:
    """Liest ``netz.npz`` aller Pläne. Rückgabe (Teile, Datenblöcke, Pläne ohne Netzdaten)."""
    T = Teile()
    bloecke: list[dict] = []
    ohne: list[int] = []
    for gi, g in enumerate(auftrag["geschosse"]):
        for plan in g["plaene"]:
            ordner = Path(plan["ordner"])
            netz = lade_netz(ordner)
            if netz is None:
                ohne.append(plan["id"])
                continue
            t = Transformation(**plan["t"])
            rollen = plan.get("rollen") or {}
            for k in range(len(netz["layer_idx"])):
                layer = netz["layer"][netz["layer_idx"][k]]
                rolle = rollen.get(layer)
                geraet = bool(GERAET.search(layer)) and rolle != "aus"
                med = (medium_von(layer) or "sonstige") if rolle == "leitung" else None
                if nur_ebene(med):          # Ebene je Kostengruppe (Starkstrom …): kein Leitungsnetz
                    med = None
                if med is None and not geraet:
                    continue
                p = netz["punkte"][netz["start"][k]:netz["start"][k + 1]]
                p = p[np.isfinite(p).all(axis=1)]
                if len(p) < 3:
                    continue
                q = np.empty((len(p), 3), dtype=np.float32)
                q[:, :2] = t.punkte(p[:, :2])
                q[:, 2] = p[:, 2] * t.faktor
                T.punkte.append(q)
                T.geschoss.append(gi)
                T.plan.append(plan["id"])
                T.layer.append(layer)
                T.klasse.append(netz["klassen"][netz["klasse_idx"][k]])
                T.medium.append(med)
                T.geraet.append(geraet and med is None)
                T.kg.append(kg_von(layer))
            pfad = ordner / "aks.json"
            if pfad.exists():
                for b in json.loads(pfad.read_text(encoding="utf-8")).get("datenbloecke", []):
                    aks, _ = aus_stlb(b.get("a", {}).get("STLBNUM", ""))
                    st = stufen(aks)
                    if not st:
                        continue
                    xy = t.punkte(np.array([[b["x"], b["y"]]]))[0]
                    bloecke.append({"geschoss": gi, "p": np.array([xy[0], xy[1], b.get("z", 0.0) * t.faktor]),
                                    "anlage": st[0]})
    return T, bloecke, ohne


# ---------------------------------------------------------------------------
# Graph je Medium
# ---------------------------------------------------------------------------

class Graph:
    def __init__(self, T: Teile, knoten: np.ndarray, anzahl_geschosse: int):
        self.T = T
        self.knoten = knoten                       # lokaler Index -> Teil-Index
        self.nachbarn: list[set[int]] = [set() for _ in range(len(knoten))]
        self.art: dict[tuple[int, int], int] = {}
        self.je_geschoss: list[list[int]] = [[] for _ in range(anzahl_geschosse)]
        for k, i in enumerate(knoten):
            self.je_geschoss[T.geschoss[i]].append(k)

    def p(self, k: int) -> np.ndarray:
        return self.T.punkte[self.knoten[k]]

    def kante(self, a: int, b: int, art: int = ART_SICHER) -> bool:
        if a == b:
            return False
        s = (a, b) if a < b else (b, a)
        alt = self.art.get(s)
        if alt is not None and alt <= art:
            return False
        self.art[s] = art
        self.nachbarn[a].add(b)
        self.nachbarn[b].add(a)
        return True

    def enden_von(self, k: int) -> list[np.ndarray]:
        i = self.knoten[k]
        return [self.T.ende0[i], self.T.ende1[i]] if self.T.hat_enden(i) else []

    def ende_offen(self, k: int, e: np.ndarray) -> bool:
        g = self.T.geschoss[self.knoten[k]]
        if self.T.kanal[self.knoten[k]]:
            # Kanal: Nachbarn hängen an den Ecken des Querschnitts, nicht an der Achse
            lo, hi = self.endflaeche(k, e)
            return not any(self._in_flaeche(self.p(n), lo, hi, np.abs(self.p(n)[:, 2] - e[2]) <= SPALT).any()
                           for n in self.nachbarn[k] if self.T.geschoss[self.knoten[n]] == g)
        return not any(np.linalg.norm(self.p(n) - e, axis=1).min() <= SPALT
                       for n in self.nachbarn[k] if self.T.geschoss[self.knoten[n]] == g)

    def endflaeche(self, k: int, e: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Draufsicht-Rechteck (lo, hi) der Punkte in Höhe des Endes ``e``, um ``SPALT`` erweitert."""
        p = self.p(k)
        f = p[np.abs(p[:, 2] - e[2]) <= FLAECHE_TOL, :2]
        if not len(f):
            f = e[None, :2]
        return f.min(axis=0) - SPALT, f.max(axis=0) + SPALT

    @staticmethod
    def _in_flaeche(P: np.ndarray, lo: np.ndarray, hi: np.ndarray, maske: np.ndarray) -> np.ndarray:
        return maske & (P[:, 0] >= lo[0]) & (P[:, 0] <= hi[0]) & (P[:, 1] >= lo[1]) & (P[:, 1] <= hi[1])

    # --- Regeln --------------------------------------------------------------

    def gemeinsame_punkte(self, ks: list[int]) -> None:
        for versatz in (0.0, TOL / 2):
            schl, wer = [], []
            for k in ks:
                z = np.unique(np.floor((self.p(k) + versatz) / TOL).astype(np.int64), axis=0)
                schl.append(z)
                wer.append(np.full(len(z), k))
            schl, wer = np.concatenate(schl), np.concatenate(wer)
            _, inv = np.unique(schl, axis=0, return_inverse=True)
            inv = inv.ravel()
            folge = np.argsort(inv, kind="stable")
            inv, wer = inv[folge], wer[folge]
            for gruppe in np.split(wer, np.flatnonzero(np.diff(inv)) + 1):
                if len(gruppe) > 1:
                    u = sorted(set(gruppe.tolist()))
                    for a in range(len(u)):
                        for b in range(a + 1, len(u)):
                            self.kante(u[a], u[b])

    def spalte(self, ks: list[int]) -> None:
        zelle = defaultdict(set)
        for k in ks:
            for c in set(map(tuple, np.floor(self.p(k) / SPALT).astype(np.int64))):
                zelle[c].add(k)
        for k in ks:
            for e in self.enden_von(k):
                c = np.floor(e / SPALT).astype(np.int64)
                kand = {b for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
                        for b in zelle.get((c[0] + dx, c[1] + dy, c[2] + dz), ())} - {k} - self.nachbarn[k]
                for b in kand:
                    if np.linalg.norm(self.p(b) - e, axis=1).min() <= SPALT:
                        self.kante(k, b)

    def mantel(self, ks: list[int]) -> None:
        T = self.T
        achsen, raster = [], defaultdict(list)
        for k in ks:
            i = self.knoten[k]
            if not T.rohr[i] or not T.hat_enden(i):
                continue
            a, b, r = T.ende0[i], T.ende1[i], T.radius[i]
            if np.linalg.norm(b - a) < 2 * SPALT:
                continue
            n = len(achsen)
            achsen.append((k, a, b))
            lo = np.floor((np.minimum(a, b) - r - SPALT) / ZELLE).astype(int)
            hi = np.floor((np.maximum(a, b) + r + SPALT) / ZELLE).astype(int)
            for x in range(lo[0], hi[0] + 1):
                for y in range(lo[1], hi[1] + 1):
                    for z in range(lo[2], hi[2] + 1):
                        raster[(x, y, z)].append(n)
        for k in ks:
            ee = self.enden_von(k)
            if not ee:
                continue
            eigen = ee[1] - ee[0]
            lang = np.linalg.norm(eigen)
            if lang < 1e-9:
                continue
            eigen = eigen / lang
            for e in ee:
                for n in raster.get(tuple(np.floor(e / ZELLE).astype(int)), ()):
                    kb, a, b = achsen[n]
                    if kb == k or kb in self.nachbarn[k]:
                        continue
                    ab = b - a
                    t = np.clip(np.dot(e - a, ab) / np.dot(ab, ab), 0, 1)
                    if (np.linalg.norm(e - (a + t * ab)) <= MANTEL_TOL
                            and abs(np.dot(eigen, ab / np.linalg.norm(ab))) >= 0.99):
                        self.kante(k, kb)

    def kaesten(self, ks: list[int]) -> None:
        T = self.T
        kaesten = []
        for k in ks:
            i = self.knoten[k]
            kl = T.klasse[i].upper()
            if not T.geraet[i] or T.rohr[i] or "BOGEN" in kl:
                continue
            ausd = T.hi[i] - T.lo[i]
            if ausd.max() <= GROSSGERAET:
                continue
            lo, hi = T.lo[i] - SPALT, T.hi[i] + SPALT
            if T.lo[i, 2] < 0.15 and ausd[2] < 0.3 and "VERTEILER" not in kl:
                hi[2] = max(hi[2], lo[2] + FLACH_HOCH)
            kaesten.append((k, lo, hi))
        if not kaesten:
            return
        kid = np.array([k for k, _, _ in kaesten])
        lo = np.array([a for _, a, _ in kaesten])
        hi = np.array([b for _, _, b in kaesten])
        for k in ks:
            for e in self.enden_von(k):
                for b in kid[((e >= lo) & (e <= hi)).all(axis=1)]:
                    if b != k and b not in self.nachbarn[k]:
                        self.kante(k, int(b))

    def _senk_enden(self, ks: list[int], oben: bool, nur_offen: bool):
        for k in ks:
            i = self.knoten[k]
            if not self.T.senkrecht(i):
                continue
            a, b = self.T.ende0[i], self.T.ende1[i]
            e = (a if a[2] > b[2] else b) if oben else (a if a[2] < b[2] else b)
            if (oben and e[2] < OBEN_AB) or (not oben and e[2] > UNTEN_BIS):
                continue
            if nur_offen and not self.ende_offen(k, e):
                continue
            yield k, e

    def _punkte(self, ks: list[int], bedingung) -> tuple[np.ndarray, np.ndarray]:
        if not ks:
            return np.zeros((0, 3)), np.zeros(0, dtype=np.int64)
        P = np.vstack([self.p(k) for k in ks])
        W = np.concatenate([np.full(len(self.p(k)), k) for k in ks])
        m = bedingung(P[:, 2])
        return P[m], W[m]

    def uebergaenge(self, unten: list[int], oben: list[int]) -> None:
        """Geschoss ``unten`` (n) → ``oben`` (n+1)."""
        # senkrecht ↔ senkrecht über die Decke
        ob = list(self._senk_enden(unten, True, False))
        ub = list(self._senk_enden(oben, False, False))
        if ob and ub:
            po = np.array([e[:2] for _, e in ob])
            for k, e in ub:
                d = np.linalg.norm(po - e[:2], axis=1)
                j = int(d.argmin())
                if d[j] <= STEIG_XY:
                    self.kante(k, ob[j][0])
        # senkrecht ↔ Bogen/liegendes Rohr am Fußboden darüber bzw. an der Decke darunter
        for von, nach, zahl_oben in ((unten, oben, True), (oben, unten, False)):
            P, W = self._punkte(nach, (lambda z: z < UNTEN_BIS) if zahl_oben else (lambda z: z > OBEN_AB))
            if not len(P):
                continue
            for k, e in self._senk_enden(von, zahl_oben, False):
                d = np.linalg.norm(P[:, :2] - e[:2], axis=1)
                j = int(d.argmin())
                if d[j] <= UEBER_XY:
                    self.kante(k, int(W[j]))
        self.kanal_uebergaenge(unten, oben)
        # Schacht mit Versatz: offene Enden, gleicher Layer-Bereich, gegenseitig nächstes Paar
        oa = list(self._senk_enden(unten, True, True))
        ub = list(self._senk_enden(oben, False, True))
        if not oa or not ub:
            return
        A = np.array([e[:2] for _, e in oa])
        B = np.array([e[:2] for _, e in ub])
        D = np.linalg.norm(A[:, None, :] - B[None, :, :], axis=2)
        for x in range(len(oa)):
            y = int(D[x].argmin())
            ka, kb = oa[x][0], ub[y][0]
            if (D[x, y] <= VERSATZ_MAX and int(D[:, y].argmin()) == x
                    and bereich_von(self.T.layer[self.knoten[ka]]) == bereich_von(self.T.layer[self.knoten[kb]])):
                self.kante(ka, kb, ART_UNSICHER)

    def kanal_uebergaenge(self, unten: list[int], oben: list[int]) -> None:
        """Luftkanal über die Decke: die Rohr-Regel misst von der Achse (≤ ``UEBER_XY``), die Punkte
        eines Kanals liegen aber an seinen Ecken (EPH: 70 × 56 cm → 40–50 cm von der Achse). Ein offenes
        senkrechtes Kanalende oben im Geschoss trifft jedes Teil darüber, das unten (< ``UNTEN_BIS``)
        in seiner Endfläche liegt – und umgekehrt. Nur Kanalteile starten (Geräte wie Deckenauslässe
        stehen sonst zufällig darunter), Endflächen über ``KANAL_QUER_MAX`` sind kein Schacht."""
        T = self.T
        for von, nach, nach_oben in ((unten, oben, True), (oben, unten, False)):
            starts = [(k, e) for k, e in self._senk_enden([k for k in von if T.kanal[self.knoten[k]]], nach_oben, True)]
            if not starts or not nach:
                continue
            P, W = self._punkte(nach, (lambda z: z < UNTEN_BIS) if nach_oben else (lambda z: z > OBEN_AB))
            if not len(P):
                continue
            for k, e in starts:
                lo, hi = self.endflaeche(k, e)
                if (hi - lo).max() - 2 * SPALT > KANAL_QUER_MAX:
                    continue
                for b in np.unique(W[self._in_flaeche(P, lo, hi, np.ones(len(P), dtype=bool))]).tolist():
                    self.kante(k, int(b))

    def baue(self) -> None:
        mit = [g for g, ks in enumerate(self.je_geschoss) if ks]
        for g in mit:
            ks = self.je_geschoss[g]
            self.gemeinsame_punkte(ks)
            self.spalte(ks)
            self.mantel(ks)
            self.kaesten(ks)
        for a, b in zip(mit, mit[1:]):
            self.uebergaenge(self.je_geschoss[a], self.je_geschoss[b])

    def komponenten(self) -> np.ndarray:
        n = len(self.knoten)
        eltern = np.arange(n)

        def wurzel(x: int) -> int:
            while eltern[x] != x:
                eltern[x] = eltern[eltern[x]]
                x = eltern[x]
            return x

        for a, b in self.art:
            ra, rb = wurzel(a), wurzel(b)
            if ra != rb:
                eltern[max(ra, rb)] = min(ra, rb)
        return np.array([wurzel(x) for x in range(n)], dtype=np.int32)

    def anlagen(self, bloecke: list[dict]) -> tuple[np.ndarray, list[str]]:
        """Anlage (erste AKS-Stufe aus dem Datenblock ≤ ``NAH_BLOCK``) je Knoten, -1 = keine."""
        namen: dict[str, int] = {}
        anlage = np.full(len(self.knoten), -1, dtype=np.int32)
        for g, ks in enumerate(self.je_geschoss):
            hier = [b for b in bloecke if b["geschoss"] == g]
            if not ks or not hier:
                continue
            # gegen die Achs-/Umrisslinien, nicht die Netzpunkte: lange Rohre haben nur Ringe an den Enden
            stuecke = [self.T.anzeige(self.knoten[k]) for k in ks]
            S = np.vstack(stuecke).astype(np.float64)
            wem = np.repeat(np.array(ks), [len(s) for s in stuecke])
            for b in hier:
                d = punkt_strecke(b["p"], S)
                j = int(d.argmin())
                if d[j] <= NAH_BLOCK and anlage[wem[j]] < 0:
                    anlage[wem[j]] = namen.setdefault(b["anlage"], len(namen))
        return anlage, list(namen)


def medien_knoten(T: Teile) -> dict[str, np.ndarray]:
    """Knoten je Medium: dessen Leitungsteile + Geräte derselben Kostengruppe."""
    kgs: dict[str, set] = defaultdict(set)
    for m, kg in zip(T.medium, T.kg):
        if m:
            kgs[m].add(kg)
    out = {}
    for m, ks in kgs.items():
        out[m] = np.array([i for i in range(len(T))
                           if T.medium[i] == m or (T.geraet[i] and (T.kg[i] in ks or T.kg[i] is None))], dtype=np.int64)
    return out


def baue_netz(auftrag: dict, ziel: Path) -> dict:
    """Alle Medien bauen und nach ``ziel`` schreiben; Rückgabe = Inhalt von ``netz.json``."""
    t0 = time.time()
    T, bloecke, ohne = lade_teile(auftrag)
    T.merkmale()
    geschosse = auftrag["geschosse"]
    ziel.mkdir(parents=True, exist_ok=True)
    medien = {}
    for m, knoten in sorted(medien_knoten(T).items()):
        G = Graph(T, knoten, len(geschosse))
        G.baue()
        komp = G.komponenten()
        anlage, anlagen = G.anlagen(bloecke)
        layer: dict[str, int] = {}
        klassen: dict[str, int] = {}
        seg, start = [], [0]
        for i in knoten:
            s = T.anzeige(i)
            seg.append(s)
            start.append(start[-1] + len(s))
        kanten = np.array(sorted(G.art), dtype=np.int32).reshape(-1, 2)
        art = np.array([G.art[(int(a), int(b))] for a, b in kanten], dtype=np.int8)
        np.savez_compressed(
            ziel / f"{m}.npz",
            geschoss_id=np.array([geschosse[T.geschoss[i]]["id"] for i in knoten], dtype=np.int32),
            plan_id=np.array([T.plan[i] for i in knoten], dtype=np.int32),
            layer_idx=np.array([layer.setdefault(T.layer[i], len(layer)) for i in knoten], dtype=np.int32),
            klasse_idx=np.array([klassen.setdefault(T.klasse[i], len(klassen)) for i in knoten], dtype=np.int32),
            verteiler=np.array(["VERTEILER" in T.klasse[i].upper() for i in knoten], dtype=bool),
            rohr=T.rohr[knoten],
            mitte=T.mitte[knoten].astype(np.float32),
            kanten=kanten, kanten_art=art,
            seg=np.concatenate(seg).astype(np.float32) if seg else np.zeros((0, 6), np.float32),
            seg_start=np.array(start, dtype=np.int64),
            anlage=anlage, komp=komp,
            namen=np.array(json.dumps({"layer": list(layer), "klassen": list(klassen), "anlagen": anlagen},
                                      ensure_ascii=False)),
        )
        medien[m] = {**beschreibung(m), "teile": int(len(knoten)), "kanten": int(len(kanten)),
                     "unsicher": int((art == ART_UNSICHER).sum()),
                     "geschosse": sorted({geschosse[T.geschoss[i]]["id"] for i in knoten})}
    info = {"stand": auftrag.get("stand", ""), "erstellt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "dauer_s": round(time.time() - t0, 1), "medien": medien, "ohne_netzdaten": ohne,
            "teile": len(T)}
    (ziel / "netz.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    return info


def main(argv: list[str]) -> int:
    from ..auslastung import als_hintergrund
    als_hintergrund()           # niedrige Priorität, bei Speichernot zuerst beendet (nicht HA)
    auftrag = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    ziel = Path(argv[2])
    neu = ziel.with_name(ziel.name + ".neu")
    try:
        shutil.rmtree(neu, ignore_errors=True)
        info = baue_netz(auftrag, neu)
        alt = ziel.with_name(ziel.name + ".alt")
        shutil.rmtree(alt, ignore_errors=True)
        if ziel.exists():
            ziel.rename(alt)
        neu.rename(ziel)
        shutil.rmtree(alt, ignore_errors=True)
        ergebnis = {"ok": True, "dauer_s": info["dauer_s"]}
    except Exception as ex:
        import traceback

        traceback.print_exc(file=sys.stderr)
        shutil.rmtree(neu, ignore_errors=True)
        ergebnis = {"ok": False, "fehler": f"{type(ex).__name__}: {ex}"}
    print(json.dumps(ergebnis, ensure_ascii=False))
    return 0 if ergebnis["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
