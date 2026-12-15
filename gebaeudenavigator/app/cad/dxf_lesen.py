"""DXF einlesen und je Layer in Rohgeometrie zerlegen.

Ergebnis je Layer:
- ``segmente``: Linienstücke (x1, y1, x2, y2) in Planeinheiten (float64)
- ``hoehen``: dazu (z1, z2), nur für Rohre aus Proxy-Netzen (TGA-Pläne, Höhe über FFB)
- ``dreiecke``: Füllflächen aus Schraffuren (x1, y1, x2, y2, x3, y3) – für Wände
  ergeben die Schraffuren genau den Wandquerschnitt (inkl. Öffnungen)

Dazu Raum- und Türstempel (Blöcke mit Attributen oder lose Texte), Texte,
Warnungen und ein Vorschlag für die Einheit.

Fallen, die hier bewusst behandelt werden (siehe P0-Analyse):
- Objekte auf Layer „0“ in Blöcken erben den Layer der Blockreferenz.
- ``$INSUNITS`` ist nicht verlässlich (Elbphilharmonie: „mm“, gezeichnet in m)
  -> Plausibilisierung über die Ausdehnung.
- Externe Referenzen (XREF) sind in der DWG leer -> Warnung.
- Bei Schraffuren zählt nur die Umrandung, nie das Muster.
"""

from __future__ import annotations

import math
import re
import struct
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Iterator

import numpy as np
from ezdxf import recover
from ezdxf import bbox as ezbbox
from ezdxf import path as ezpath
from ezdxf.math import Vec2
from ezdxf.math.triangulation import mapbox_earcut_2d
from ezdxf.path import nesting
from ezdxf.proxygraphic import ProxyGraphic

from .aks import lese_aks
from .geraete import lese_geraete
from .koten import lese_koten
from .layer_vorschlag import schlage_vor
from .medien import KANAL_KLASSE

#: $INSUNITS -> (Name, Faktor auf Meter)
EINHEITEN = {
    1: ("Zoll", 0.0254),
    2: ("Fuß", 0.3048),
    4: ("mm", 0.001),
    5: ("cm", 0.01),
    6: ("m", 1.0),
    14: ("dm", 0.1),
}
#: Kandidaten für die Plausibilisierung (metrisch)
KANDIDATEN = [("m", 1.0), ("cm", 0.01), ("mm", 0.001), ("dm", 0.1)]
#: Plausible Kantenlänge eines Gebäudeplans in Metern
PLAUSIBEL_M = (5.0, 2000.0)

MAX_TIEFE = 12          # Verschachtelungstiefe von Blöcken
MAX_TEXTE = 20000
#: Rohrnetz-Teile (Proxys mit 3D-Netz) je Plan – EPH-Wassergeschosse haben bis ~15 000
MAX_NETZTEILE = 200000
#: CATS-Klassen der Lüftung (Kanäle, Formstücke, Klappen): von oben als Umriss wie im Plan.
#: Rechteckkanäle mit Flanschrahmen sind oft fast würfelig – aus den Punkten allein ist die
#: Strömungsrichtung nicht sicher, die Rohr-Regel traf nur die Hälfte (Achse und Umriss gemischt).
_UMRISS_KLASSE = KANAL_KLASSE

_NUMMER_SCHLUESSEL = ("ROOMNUMBER", "RAUMNUMMER", "RAUMNR")
_NAME_SCHLUESSEL = ("ROOMNAME", "RAUMNAME", "RAUMBEZEICHNUNG", "BEZEICHNUNG")
_FLAECHE_SCHLUESSEL = ("NETTOFL", "FLAECHE", "AREA", "NGF", "NRF", "NUF")
#: z. B. RAUM:DIN-FLAECHENART = „9.2“ ist keine Fläche
_KEINE_FLAECHE = ("ART", "PERIMETER", "TYP", "NAME", "BEZ")
_TUER_SCHLUESSEL = ("TUERNUMMER", "TUERNR", "DOORNUMBER", "DOORNO")
#: Ab so vielen Wand-Segmenten bestimmen die Wände die Ausdehnung (sonst alle Layer)
MIN_WANDSEGMENTE = 50

_IGNORIERT = {
    "DIMENSION", "ARC_DIMENSION", "LARGE_RADIAL_DIMENSION", "LEADER", "MULTILEADER",
    "MLEADER", "VIEWPORT", "IMAGE", "WIPEOUT", "POINT", "ATTDEF", "ATTRIB", "XLINE",
    "RAY", "OLE2FRAME", "TOLERANCE", "UNDERLAY", "PDFUNDERLAY", "DWFUNDERLAY",
    "DGNUNDERLAY", "3DSOLID", "REGION", "BODY", "SURFACE", "MESH",
}


@dataclass
class LayerDaten:
    segmente: list = field(default_factory=list)   # Liste von np.ndarray (k, 4)
    dreiecke: list = field(default_factory=list)   # Liste von np.ndarray (k, 6)
    #: je Dreieck die mittlere Dicke seines Schraffur-Polygons (2·Fläche/Umfang, Planeinheiten);
    #: trennt Wandquerschnitte von Flächenfüllungen auf Wand-Layern
    dicken: list = field(default_factory=list)     # Liste von np.ndarray (k,)
    #: Höhen (z1, z2) der Linienstücke, nur wo bekannt (Rohre aus Proxy-Netzen):
    #: Index in ``segmente`` -> np.ndarray (k, 2); alle übrigen Stücke haben keine Höhe
    hoehen: dict = field(default_factory=dict)
    anzahl: Counter = field(default_factory=Counter)

    def neu_mit_hoehe(self, seg: np.ndarray) -> None:
        """Linienstücke (k, 6) = x1, y1, x2, y2, z1, z2 anhängen."""
        self.hoehen[len(self.segmente)] = seg[:, 4:6]
        self.segmente.append(seg[:, :4])

    def seg_array(self) -> np.ndarray:
        if not self.segmente:
            return np.zeros((0, 4), dtype=np.float64)
        return np.concatenate(self.segmente).astype(np.float64)

    def hoehen_array(self) -> np.ndarray | None:
        """(n, 2) passend zu ``seg_array`` (NaN = keine Höhe) – None, wenn keine bekannt ist."""
        if not self.hoehen:
            return None
        teile = [self.hoehen.get(i, np.full((len(s), 2), np.nan)) for i, s in enumerate(self.segmente)]
        return np.concatenate(teile).astype(np.float64)

    def tri_array(self) -> np.ndarray:
        if not self.dreiecke:
            return np.zeros((0, 6), dtype=np.float64)
        return np.concatenate(self.dreiecke).astype(np.float64)

    def dicke_array(self) -> np.ndarray:
        if not self.dicken:
            return np.zeros((0,), dtype=np.float64)
        return np.concatenate(self.dicken).astype(np.float64)


@dataclass
class Ergebnis:
    layer: dict[str, LayerDaten]
    raeume: list[dict]
    tueren: list[dict]
    texte: list[dict]
    warnungen: list[str]
    layer_status: dict[str, dict]
    insunits: int
    bbox: tuple[float, float, float, float] | None   # robuste Ausdehnung in Planeinheiten
    einheit: str
    einheit_faktor: float
    einheit_hinweis: str
    dxf_version: str
    fehler_gelesen: int
    #: AKS-Kennzeichnungen und Datenblöcke (TGA-Pläne), siehe ``aks.lese_aks``
    aks: dict = field(default_factory=dict)
    #: Rohrnetz-Teile: je Proxy mit 3D-Netz (Layer, Klasse, Punkte (k, 3) in Planeinheiten),
    #: Grundlage für das Leitungsnetz über alle Geschosse (``rohrnetz.py``)
    netz: list = field(default_factory=list)
    #: Höhenkoten (Deckenspiegel), siehe ``koten.lese_koten``
    koten: list = field(default_factory=list)
    #: Elektrogeräte auf den Ebenen je Kostengruppe (Leuchten, Steckdosen …), siehe ``geraete.lese_geraete``
    geraete: list = field(default_factory=list)


# ---------------------------------------------------------------------------
# Einheiten
# ---------------------------------------------------------------------------

def schaetze_einheit(insunits: int, kante: float) -> tuple[str, float, str]:
    """Liefert (Name, Faktor, Hinweis) für eine Plan-Kantenlänge in Planeinheiten.

    ``$INSUNITS`` wird genommen, wenn das Ergebnis plausibel ist; sonst die
    Einheit, deren Gebäudegröße am nächsten an ~100 m liegt.
    """
    lo, hi = PLAUSIBEL_M
    if kante <= 0:
        name, faktor = EINHEITEN.get(insunits, ("m", 1.0))
        return name, faktor, "Keine Geometrie – Einheit aus dem Dateikopf übernommen."
    if insunits in EINHEITEN:
        name, faktor = EINHEITEN[insunits]
        if lo <= kante * faktor <= hi:
            return name, faktor, f"Einheit {name} laut Dateikopf, Größe {kante * faktor:.0f} m plausibel."
    beste = min(KANDIDATEN, key=lambda k: abs(math.log10(max(kante * k[1], 1e-9) / 100.0)))
    name, faktor = beste
    if insunits in EINHEITEN:
        kopf = EINHEITEN[insunits][0]
        hinweis = (f"Dateikopf sagt „{kopf}“, das ergäbe {kante * EINHEITEN[insunits][1]:.1f} m – "
                   f"unplausibel. Angenommen: {name} ({kante * faktor:.0f} m). Bitte mit Messwerkzeug prüfen.")
    else:
        hinweis = f"Keine Einheit im Dateikopf. Angenommen: {name} ({kante * faktor:.0f} m). Bitte prüfen."
    return name, faktor, hinweis


# ---------------------------------------------------------------------------
# Hilfsfunktionen Geometrie
# ---------------------------------------------------------------------------

def _polylinie_zu_segmenten(punkte: list) -> np.ndarray | None:
    if len(punkte) < 2:
        return None
    a = np.array([(p[0], p[1]) for p in punkte], dtype=np.float64)
    return np.hstack([a[:-1], a[1:]])


def _kreis_segmente(x: float, y: float, r: float, teile: int = 12) -> np.ndarray:
    w = np.linspace(0, 2 * np.pi, teile + 1)
    px, py = x + r * np.cos(w), y + r * np.sin(w)
    return np.column_stack([px[:-1], py[:-1], px[1:], py[1:]])


def _huelle(p: np.ndarray) -> np.ndarray:
    """Konvexe Hülle (Andrew) einer 2D-Punktmenge, gegen den Uhrzeigersinn."""
    p = np.unique(p, axis=0)
    if len(p) < 3:
        return p

    def kreuz(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    unten, oben = [], []
    for q in p:
        while len(unten) >= 2 and kreuz(unten[-2], unten[-1], q) <= 0:
            unten.pop()
        unten.append(q)
    for q in p[::-1]:
        while len(oben) >= 2 and kreuz(oben[-2], oben[-1], q) <= 0:
            oben.pop()
        oben.append(q)
    return np.array(unten[:-1] + oben[:-1])


def _mit_hoehe(seg: np.ndarray, z1: float, z2: float | None = None) -> np.ndarray:
    """(k, 4) -> (k, 6) mit festen Höhen z1, z2."""
    z = np.empty((len(seg), 2))
    z[:, 0], z[:, 1] = z1, z1 if z2 is None else z2
    return np.hstack([seg, z])


def _ecken(h: np.ndarray, min_grad: float = 30.0) -> np.ndarray:
    """Ecken eines Umrisses (Knick ≥ ``min_grad``) für die senkrechten Kanten eines Kastens;
    runde Kanäle (lauter kleine Knicke) bekommen vier gleich verteilte Kanten."""
    a, b = h - np.roll(h, 1, axis=0), np.roll(h, -1, axis=0) - h
    knick = np.degrees(np.arctan2(np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]), (a * b).sum(axis=1)))
    idx = np.flatnonzero(knick >= min_grad)
    if len(idx) < 3:
        idx = np.linspace(0, len(h), 4, endpoint=False).astype(int)
    return h[idx]


def netz_draufsicht(punkte: np.ndarray, umriss: bool = False) -> np.ndarray | None:
    """Linienstücke (k, 6) = x1, y1, x2, y2, z1, z2 für ein 3D-Netz aus der
    Proxy-Ersatzgrafik (EPH-Wasserpläne: jedes Rohrstück ist ein Zylindermantel als
    Polyface-Netz, z = Höhe über Fertigfußboden). Spalten 0–3 sind die Draufsicht.

    - gerades Rohr → Achse als Strecke (wie im Strangschema, unabhängig vom Durchmesser),
      mit der Höhe beider Enden (Gefälle bleibt erhalten)
    - senkrechtes Rohr (Fallleitung, Steigleitung) → senkrechte Achse + Kreis mit dem
      Rohrradius am oberen Ende (von oben bleibt der Kreis)
    - sonst (Bogen, T-Stück, Armatur) → Umriss von oben (konvexe Hülle) auf mittlerer Höhe
    - ``umriss`` (Lüftungskanäle) → immer der Umriss, und zwar als **Kasten**: Umriss unten und
      oben (tiefster/höchster Punkt), senkrechte Kanten an den Ecken (``_ecken``) – in 3D sieht man
      den Kanal als Körper, in 2D (gestaucht) bleibt es der Umriss
    """
    p = np.asarray(punkte, dtype=np.float64).reshape(-1, 3)
    p = p[np.isfinite(p).all(axis=1)]
    if len(p) < 3:
        return None
    c = p.mean(axis=0)
    q = p - c
    try:
        _, _, vt = (None, None, None) if umriss else np.linalg.svd(q, full_matrices=False)
    except np.linalg.LinAlgError:      # entartetes Netz (EPH OG07: 2×) → nur Umriss
        vt = None
    if vt is not None:
        achse = vt[0]
        t = q @ achse
        r = np.linalg.norm(q - np.outer(t, achse), axis=1)
        laenge, rm = float(t.max() - t.min()), float(r.mean())
    else:
        laenge = rm = 0.0
    if rm > 0 and laenge > 3 * rm and r.std() < 0.2 * rm:
        a, b = c + t.min() * achse, c + t.max() * achse
        stueck = np.array([[a[0], a[1], b[0], b[1], a[2], b[2]]], dtype=np.float64)
        if math.hypot(b[0] - a[0], b[1] - a[1]) < 2 * rm:
            kreis = _kreis_segmente((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, rm)
            return np.vstack([_mit_hoehe(kreis, max(a[2], b[2])), stueck])
        return stueck
    h = _huelle(p[:, :2])
    if len(h) < 2:
        return None
    zm = float(c[2])
    if len(h) == 2:
        return _mit_hoehe(np.array([[h[0][0], h[0][1], h[1][0], h[1][1]]], dtype=np.float64), zm)
    ring = np.column_stack([h, np.roll(h, -1, axis=0)])
    z0, z1 = float(p[:, 2].min()), float(p[:, 2].max())
    if umriss and z1 - z0 > 1e-9:
        e = _ecken(h)
        return np.vstack([_mit_hoehe(ring, z0), _mit_hoehe(ring, z1), _mit_hoehe(np.column_stack([e, e]), z0, z1)])
    return _mit_hoehe(ring, zm)


class _NetzPunkte:
    """Leichter Ersatz für das Polyface-Netz (SHELL) einer Proxy-Ersatzgrafik: nur die Punkte.

    ezdxf baut für jede SHELL ein vollständiges POLYLINE-Objekt mit VERTEX-Einträgen und
    verschmilzt danach doppelte Punkte – bei EPH-Heizung OG07 (18 000 Rohrstücke samt Dämmung)
    waren das ~70 % der Lesezeit. Gebraucht werden nur die Punkte, in derselben Reihenfolge wie
    ezdxf sie liefert (je Fläche die ersten vier Ecken, gleiche Lage auf 6 Stellen = ein Punkt).
    """

    def __init__(self, punkte: np.ndarray, attribute: dict):
        self.punkte = punkte
        self.dxf = attribute

    def dxftype(self) -> str:
        return "GN_NETZ"

    def transform(self, m) -> "_NetzPunkte":
        a = np.array(list(m), dtype=np.float64).reshape(4, 4)   # Zeilenvektor · M (wie ezdxf)
        self.punkte = self.punkte @ a[:3, :3] + a[3, :3]
        return self


def shell_punkte(data: bytes) -> np.ndarray:
    """Punkte einer SHELL aus der Proxy-Ersatzgrafik (Aufbau wie ``ezdxf.ProxyGraphic.shell``)."""
    n = struct.unpack_from("<L", data, 0)[0]
    ecken = np.frombuffer(data, dtype="<f8", count=3 * n, offset=4).reshape(n, 3)
    pos = 4 + 24 * n
    eintraege = struct.unpack_from("<L", data, pos)[0]
    werte = np.frombuffer(data, dtype="<i4", count=eintraege, offset=pos + 4)
    idx: list[int] = []
    i = 0
    while i < eintraege:
        k = abs(int(werte[i]))
        idx.extend(werte[i + 1:i + 1 + min(k, 4)].tolist())
        i += 1 + k
    if not idx:
        return np.zeros((0, 3))
    p = ecken[np.asarray(idx, dtype=np.int64)]
    _, erste = np.unique(np.round(p, 6), axis=0, return_index=True)
    return p[np.sort(erste)]


class _Ersatzgrafik(ProxyGraphic):
    """Proxy-Ersatzgrafik wie ezdxf, aber SHELLs nur als Punkte (``_NetzPunkte``)."""

    def shell(self, data: bytes):
        return _NetzPunkte(shell_punkte(data), self._build_dxf_attribs())


def ersatzgrafik(e) -> list:
    """Ersatzgrafik eines ACAD_PROXY_ENTITY (Linien, Kreise … wie ezdxf, Netze als Punkte)."""
    daten = getattr(e, "proxy_graphic", None)
    if daten is None and not hasattr(e, "proxy_graphic"):
        return list(e.virtual_entities())      # Ersatzobjekt ohne Rohdaten (Tests)
    if not daten:
        return []
    return list(_Ersatzgrafik(daten, doc=e.doc).virtual_entities())


def _netz_punkte(e) -> np.ndarray:
    if e.is_poly_face_mesh:
        pts = [v.dxf.location for v in e.vertices if v.is_poly_face_mesh_vertex]
    else:
        pts = [v.dxf.location for v in e.vertices]
    return np.array([(v.x, v.y, v.z) for v in pts], dtype=np.float64).reshape(-1, 3)


def _pfad_segmente(p, toleranz: float) -> Iterator[np.ndarray]:
    for teil in p.sub_paths():
        punkte = list(teil.flattening(toleranz))
        seg = _polylinie_zu_segmenten(punkte)
        if seg is not None:
            yield seg


def _polygone(struktur) -> Iterator[tuple]:
    """Zerlegt ``nesting.make_polygon_structure`` in (Außenpfad, [Lochpfade]).

    Struktur: [außen, [loch, insel-polygon, ...], [loch], ...]; Inseln sind
    wieder Polygone gleicher Form.
    """
    for poly in struktur:
        if not poly:
            continue
        aussen, loecher = poly[0], []
        for kind in poly[1:]:
            if isinstance(kind, list):
                if kind:
                    loecher.append(kind[0])
                    yield from _polygone([k for k in kind[1:] if isinstance(k, list)])
            else:
                loecher.append(kind)
        yield aussen, loecher


def _ring(p, toleranz: float) -> list[Vec2]:
    punkte = [Vec2(v) for v in p.flattening(toleranz)]
    if len(punkte) > 1 and punkte[0].isclose(punkte[-1]):
        punkte.pop()
    return punkte


def _schraffur(e, toleranz: float, daten: LayerDaten) -> None:
    pfade = list(ezpath.from_hatch(e))
    for p in pfade:
        for seg in _pfad_segmente(p, toleranz):
            daten.segmente.append(seg)
    try:
        struktur = nesting.make_polygon_structure(pfade)
    except Exception:
        return
    for aussen, loecher in _polygone(struktur):
        ring = _ring(aussen, toleranz)
        if len(ring) < 3:
            continue
        ringe_loch = [r for r in (_ring(l, toleranz) for l in loecher) if len(r) >= 3]
        try:
            tri = np.array([(d[0].x, d[0].y, d[1].x, d[1].y, d[2].x, d[2].y)
                            for d in mapbox_earcut_2d(ring, ringe_loch)], dtype=np.float64)
        except Exception:
            continue
        if not len(tri):
            continue
        daten.dreiecke.append(tri)
        daten.dicken.append(np.full(len(tri), _mittlere_dicke(tri, [ring, *ringe_loch])))


def _mittlere_dicke(tri: np.ndarray, ringe: list[list[Vec2]]) -> float:
    """2·Fläche/Umfang – bei einem Wandzug ≈ Wanddicke, bei einer Flächenfüllung viel größer."""
    flaeche = float(np.sum(0.5 * np.abs(
        (tri[:, 2] - tri[:, 0]) * (tri[:, 5] - tri[:, 1]) - (tri[:, 4] - tri[:, 0]) * (tri[:, 3] - tri[:, 1]))))
    umfang = sum(a.distance(b) for r in ringe for a, b in zip(r, r[1:] + r[:1]))
    return 2 * flaeche / umfang if umfang > 0 else 0.0


_UMLAUTE = str.maketrans({"Ä": "AE", "Ö": "OE", "Ü": "UE"})


def _schluessel(tag: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (tag or "").upper().translate(_UMLAUTE))


def _flaeche_wert(text: str) -> float | None:
    """„28,55 m²“ / „12.5“ / „1.234,5 m2“ -> Zahl, sonst None."""
    m = re.search(r"\d[\d.,]*", text or "")
    if not m:
        return None
    s = m.group(0).rstrip(".,")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        wert = float(s)
    except ValueError:
        return None
    return wert if 0 < wert < 100000 else None


def tuer_aus_attributen(attribute: dict[str, str]) -> str | None:
    """Türnummer aus Block-Attributen (z. B. TUER:RAUMTUERNUMMER = A-07-59a-01)."""
    for k, v in attribute.items():
        v = (v or "").strip()
        if v and any(s in _schluessel(k) for s in _TUER_SCHLUESSEL):
            return v[:60]
    return None


def raum_aus_attributen(attribute: dict[str, str], block: str = "") -> dict | None:
    """Nummer, Name und Fläche aus Block-Attributen, wenn es ein Raumstempel ist.

    Viele Etiketten tragen ebenfalls eine Raumnummer (Türstempel, Wand- und
    Bodenqualitäten der Elbphilharmonie). Als Raumstempel zählt ein Block nur,
    wenn er keine Türnummer hat und zusätzlich einen Namen, eine Fläche oder
    „Raum“/„Room“ im Blocknamen.
    """
    norm = sorted((_schluessel(k), (v or "").strip()) for k, v in attribute.items())
    if any(s in k for k, _ in norm for s in _TUER_SCHLUESSEL):
        return None
    nummer = next((v for k, v in norm if v and any(s in k for s in _NUMMER_SCHLUESSEL)), "")
    if not nummer:
        return None
    namen = [v for k, v in norm if v and v != nummer and any(s in k for s in _NAME_SCHLUESSEL)]
    name = " ".join(" ".join(dict.fromkeys(namen)).split())
    flaeche = None
    for k, v in norm:
        if any(s in k for s in _FLAECHE_SCHLUESSEL) and not any(s in k for s in _KEINE_FLAECHE):
            flaeche = _flaeche_wert(v)
            if flaeche is not None:
                break
    blk = _schluessel(block)
    if not (name or flaeche is not None or "RAUM" in blk or "ROOM" in blk):
        return None
    return {"nummer": nummer, "name": name[:120], "flaeche": flaeche}


def raeume_zusammenfassen(raeume: list[dict]) -> list[dict]:
    """Je Raumnummer ein Stempel (z. B. Raumstempel + Materialstempel desselben Raums).

    Bevorzugt wird der Stempel mit Namen; eine fehlende Fläche kommt aus der Dublette.
    """
    nach_nummer: dict[str, dict] = {}
    for r in raeume:
        alt = nach_nummer.get(r["nummer"])
        if alt is None:
            nach_nummer[r["nummer"]] = dict(r)
        elif not alt["name"] and r["name"]:
            neu = dict(r)
            if neu.get("flaeche") is None:
                neu["flaeche"] = alt.get("flaeche")
            nach_nummer[r["nummer"]] = neu
        elif alt.get("flaeche") is None and r.get("flaeche") is not None:
            alt["flaeche"] = r["flaeche"]
    return list(nach_nummer.values())


#: Raumnummern wie EG-312, 1.OG-100, UK-321, EG-308.1, UG-106A
_RAUMNUMMER = re.compile(r"^[A-Z0-9][A-Z0-9.]{0,5}-\d{1,4}(?:\.[0-9A-Z]{1,3}|[A-Z])?$")
#: Türnummern wie T-EG-321.1, T-1OG-309.3, T-UK-216.2.1, T-EG-106A
_TUERNUMMER = re.compile(r"^T-[A-Z0-9][A-Z0-9.]{0,5}-\d[0-9A-Z.]*$")
_FLAECHE = re.compile(r"^\d{1,5}(?:[.,]\d{1,2})?$")
_BUCHSTABE = re.compile(r"[A-Za-zÄÖÜäöüß]")


def _kuerzel(nummer: str) -> str:
    return nummer.rsplit("-", 1)[0]


def raeume_aus_texten(texte: list[dict], bekannt: Iterable[str] = ()) -> tuple[list[dict], list[str]]:
    """Raumstempel aus losen Texten (aufgelöste Stempel-Blöcke) auf Layern mit „raum“ im Namen.

    Nummer = Text im Muster ``EG-312``; Name = nächster Text knapp darüber,
    Fläche = Zahl knapp darunter (Abstände relativ zur Texthöhe). Stempel mit
    fremdem Geschosskürzel (vereinzelte Reste anderer Geschosse) werden verworfen
    und als zweites Ergebnis zurückgegeben.
    """
    nach_layer: dict[str, list[dict]] = {}
    for t in texte:
        if "raum" in t["layer"].casefold():
            nach_layer.setdefault(t["layer"], []).append(t)
    gesehen = set(bekannt)
    raeume: list[dict] = []
    for ts in nach_layer.values():
        hoehen = sorted(t["h"] for t in ts if t["h"] > 0)
        h_typisch = hoehen[len(hoehen) // 2] if hoehen else 1.0
        for n in ts:
            nummer = n["text"].strip()
            if not _RAUMNUMMER.match(nummer) or nummer in gesehen:
                continue
            h = n["h"] if n["h"] > 0 else h_typisch
            name, flaeche, best_n, best_f = "", None, None, None
            for t in ts:
                if t is n:
                    continue
                dx, dy = t["x"] - n["x"], t["y"] - n["y"]
                text = t["text"].strip()
                if (0.3 * h < dy < 4 * h and abs(dx) <= 3 * h and _BUCHSTABE.search(text)
                        and not _RAUMNUMMER.match(text) and not text.startswith("F:")):
                    abstand = dy + abs(dx)
                    if best_n is None or abstand < best_n:
                        best_n, name = abstand, " ".join(text.split())
                elif -4 * h < dy < -0.5 * h and -h <= dx <= 10 * h and _FLAECHE.match(text):
                    abstand = -dy + abs(dx)
                    if best_f is None or abstand < best_f:
                        best_f, flaeche = abstand, float(text.replace(",", "."))
            gesehen.add(nummer)
            raeume.append({"nummer": nummer, "name": name[:120], "flaeche": flaeche,
                           "x": n["x"], "y": n["y"], "layer": n["layer"]})
    # Vereinzelte Stempel mit fremdem Kürzel (z. B. „UG-310“ im 1.OG-Plan) verwerfen
    zaehler = Counter(_kuerzel(r["nummer"]) for r in raeume)
    fremd: list[str] = []
    if zaehler:
        haupt, n_haupt = zaehler.most_common(1)[0]
        if n_haupt >= 10:
            weg = {k for k, n in zaehler.items() if k != haupt and n <= 0.1 * len(raeume)}
            fremd = sorted(r["nummer"] for r in raeume if _kuerzel(r["nummer"]) in weg)
            raeume = [r for r in raeume if _kuerzel(r["nummer"]) not in weg]
    return raeume, fremd


def tueren_aus_texten(texte: list[dict], bekannt: Iterable[str] = ()) -> list[dict]:
    """Türnummern (``T-EG-321.1``) aus Texten, je Nummer einmal."""
    gesehen: set[str] = set(bekannt)
    tueren = []
    for t in texte:
        nummer = t["text"].strip()
        if _TUERNUMMER.match(nummer) and nummer not in gesehen:
            gesehen.add(nummer)
            tueren.append({"nummer": nummer, "x": t["x"], "y": t["y"], "layer": t["layer"]})
    return tueren


# ---------------------------------------------------------------------------
# Durchlauf
# ---------------------------------------------------------------------------

class _Leser:
    def __init__(self, doc):
        self.doc = doc
        self.layer: dict[str, LayerDaten] = {}
        self.raeume: list[dict] = []
        self.tueren: list[dict] = []
        self.texte: list[dict] = []
        self.xrefs: set[str] = set()
        self.proxies = 0
        self.im_proxy = 0      # > 0: gerade in der Ersatzgrafik eines Proxys
        self.netz_teile: list[tuple[str, str, np.ndarray]] = []
        self._netz_punkte: list | None = None   # sammelt die Netzpunkte des äußersten Proxys
        self._umriss = False                    # äußerster Proxy ist ein Lüftungsteil → Umriss
        try:
            self._klassen = [c.dxf.name for c in doc.classes.classes.values()]
        except Exception:
            self._klassen = []
        self.zu_tief = 0
        self.fehler = Counter()
        self.toleranz = 0.01

    def daten(self, layer: str) -> LayerDaten:
        d = self.layer.get(layer)
        if d is None:
            d = self.layer[layer] = LayerDaten()
        return d

    def entities(self, ents: Iterable, eltern_layer: str | None, tiefe: int) -> None:
        for e in ents:
            try:
                self.entity(e, eltern_layer, tiefe)
            except Exception as ex:  # einzelne kaputte Objekte überspringen
                self.fehler[f"{e.dxftype()}: {type(ex).__name__}"] += 1

    def entity(self, e, eltern_layer: str | None, tiefe: int) -> None:
        typ = e.dxftype()
        layer = e.dxf.get("layer", "0") or "0"
        if layer == "0" and eltern_layer:
            layer = eltern_layer
        if typ in _IGNORIERT:
            if typ.endswith("DIMENSION") or typ in ("LEADER", "MULTILEADER", "MLEADER"):
                self.daten(layer).anzahl[typ] += 1
            return
        if typ == "ACAD_PROXY_ENTITY":
            # TGA-Rohre (EPH-Wasserpläne: 1 Proxy = 1 Rohrstück als 3D-Netz) und
            # AutoCAD-Architecture-Wände bringen eine Ersatzgrafik mit – die zählt wie Linien
            # auf dem Layer des Proxys (die Ersatzgrafik selbst liegt auf „0“).
            try:
                ersatz = ersatzgrafik(e)
            except Exception:
                ersatz = []
            if not ersatz:
                self.proxies += 1
                return
            self.daten(layer).anzahl["PROXY"] += 1
            self.im_proxy += 1
            aussen = self._netz_punkte is None
            if aussen:
                self._netz_punkte = []
                klasse = self.proxy_klasse(e)
                self._umriss = bool(_UMRISS_KLASSE.match(klasse))
            try:
                self.entities(ersatz, layer, tiefe + 1)
            finally:
                self.im_proxy -= 1
                if aussen:
                    punkte, self._netz_punkte = self._netz_punkte, None
                    self._umriss = False
                    if punkte and len(self.netz_teile) < MAX_NETZTEILE:
                        self.netz_teile.append((layer, klasse, np.vstack(punkte)))
            return
        if typ == "INSERT":
            self.einfuegung(e, layer, tiefe)
            return
        d = self.daten(layer)
        if typ == "GN_NETZ":                     # Netz aus der Ersatzgrafik (nur im Proxy)
            d.anzahl["POLYLINE"] += 1
            if self._netz_punkte is not None and len(e.punkte):
                self._netz_punkte.append(e.punkte)
            seg = netz_draufsicht(e.punkte, self._umriss)
            if seg is not None and len(seg):
                d.neu_mit_hoehe(seg)
            return
        d.anzahl[typ] += 1
        if typ == "LINE":
            s, t = e.dxf.start, e.dxf.end
            d.segmente.append(np.array([[s.x, s.y, t.x, t.y]], dtype=np.float64))
        elif typ in ("LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE", "HELIX"):
            if typ == "POLYLINE" and (e.is_polygon_mesh or e.is_poly_face_mesh):
                # 3D-Netze nur aus Proxy-Ersatzgrafik (Rohre) – sonst Möbel/Modelle, die
                # im Grundriss nur stören würden
                if self.im_proxy:
                    punkte = _netz_punkte(e)
                    if self._netz_punkte is not None and len(punkte):
                        self._netz_punkte.append(punkte)
                    seg = netz_draufsicht(punkte, self._umriss)
                    if seg is not None and len(seg):
                        d.neu_mit_hoehe(seg)
                return
            for seg in _pfad_segmente(ezpath.make_path(e), self.toleranz):
                d.segmente.append(seg)
        elif typ in ("HATCH", "MPOLYGON"):
            _schraffur(e, self.toleranz, d)
        elif typ in ("SOLID", "TRACE"):
            v = [e.dxf.vtx0, e.dxf.vtx1, e.dxf.vtx3, e.dxf.vtx2]  # DXF-Reihenfolge 0,1,3,2
            d.dreiecke.append(np.array([
                (v[0].x, v[0].y, v[1].x, v[1].y, v[2].x, v[2].y),
                (v[0].x, v[0].y, v[2].x, v[2].y, v[3].x, v[3].y),
            ], dtype=np.float64))
            d.dicken.append(np.zeros(2))
        elif typ == "TEXT":
            self.text(layer, e.dxf.insert, e.dxf.text, e.dxf.get("height", 0.0))
        elif typ == "MTEXT":
            self.text(layer, e.dxf.insert, e.plain_text(), e.dxf.get("char_height", 0.0))

    def proxy_klasse(self, e) -> str:
        """Klassenname eines Proxys (CATS: ``CATSSANROHR1``, ``CATSSANRLBFRZ`` …): Gruppencode 91
        = Klassennummer, ab 500 gezählt in der CLASSES-Sektion."""
        try:
            for t in getattr(e, "acdb_proxy_entity", None) or []:
                if t.code == 91:
                    i = int(t.value) - 500
                    return self._klassen[i] if 0 <= i < len(self._klassen) else ""
        except Exception:
            pass
        return ""

    def text(self, layer: str, pos, inhalt: str, hoehe: float) -> None:
        inhalt = (inhalt or "").strip()
        if inhalt and len(self.texte) < MAX_TEXTE:
            self.texte.append({"layer": layer, "x": pos[0], "y": pos[1], "text": inhalt[:200], "h": hoehe})

    def einfuegung(self, e, layer: str, tiefe: int) -> None:
        blk = self.doc.blocks.get(e.dxf.name)
        if blk is None:
            return
        if blk.block is not None and (blk.block.is_xref or blk.block.is_xref_overlay):
            self.xrefs.add(e.dxf.name)
            return
        if e.attribs:
            attribute = {a.dxf.tag: a.dxf.text for a in e.attribs}
            tuer = tuer_aus_attributen(attribute)
            raum = None if tuer else raum_aus_attributen(attribute, e.dxf.name)
            if tuer or raum:
                p = e.ocs().to_wcs(e.dxf.insert)
                if tuer:
                    self.tueren.append({"nummer": tuer, "x": p.x, "y": p.y, "layer": layer})
                else:
                    self.raeume.append({**raum, "x": p.x, "y": p.y, "layer": layer})
        if tiefe >= MAX_TIEFE:
            self.zu_tief += 1
            return
        einzelne = e.multi_insert() if e.mcount > 1 else [e]
        for ins in einzelne:
            self.entities(ins.virtual_entities(), layer, tiefe + 1)


def _robuste_bbox(layer: dict[str, LayerDaten],
                  status: dict[str, dict] | None = None) -> tuple[float, float, float, float] | None:
    """Ausdehnung (0,5–99,5 %-Perzentil) – aus den Wand-Layern, wenn es genug davon gibt.

    Pläne enthalten oft Inhalte weit neben dem Gebäude (Lageplan, Legenden, Tabellen);
    über alle Layer wäre die Ausdehnung dann zu groß und die Einheit falsch geschätzt.
    """
    status = status or {}
    wand = [d for name, d in layer.items()
            if schlage_vor(name, dict(d.anzahl), bool(d.dreiecke), status.get(name)) == "wand"]
    quelle = wand if sum(len(s) for d in wand for s in d.segmente) >= MIN_WANDSEGMENTE else layer.values()
    teile = [d.seg_array() for d in quelle]
    teile = [t for t in teile if len(t)]
    if not teile:
        return None
    return robuste_ausdehnung(np.concatenate(teile))


def robuste_ausdehnung(seg: np.ndarray, raster: int = 20,
                       reichweite: int = 5) -> tuple[float, float, float, float] | None:
    """Ausdehnung von Segmenten ohne weit abgesetzte Streuinhalte (einheitenunabhängig).

    Raster (5 % der 0,5–99,5-%-Ausdehnung je Zelle); belegte Zellen bis 5 Zellen Abstand
    bilden einen Bereich – Lücken bis gut ein Fünftel der Ausdehnung werden überbrückt
    (LH-Anbau 15 m neben dem 70-m-Untergeschoss). Abgesetzte Bereiche mit weniger als
    10 % der Punkte des größten fallen weg (EPH-EG: dichtes Wanddetail 140 m unter dem
    Grundriss). Vom Rest wieder das 0,5–99,5-%-Perzentil.
    """
    if not len(seg):
        return None
    xs = np.concatenate([seg[:, 0], seg[:, 2]])
    ys = np.concatenate([seg[:, 1], seg[:, 3]])
    x0, x1 = np.percentile(xs, [0.5, 99.5])
    y0, y1 = np.percentile(ys, [0.5, 99.5])
    kante = max(x1 - x0, y1 - y0)
    if kante <= 0:
        return float(x0), float(y0), float(x1), float(y1)
    innen = (xs >= x0) & (xs <= x1) & (ys >= y0) & (ys <= y1)
    xs, ys = xs[innen], ys[innen]
    zelle = kante / raster
    ix = np.minimum(((xs - x0) / zelle).astype(np.int64), raster)
    iy = np.minimum(((ys - y0) / zelle).astype(np.int64), raster)
    code = ix * (raster + 1) + iy
    zellen, anzahl = np.unique(code, return_counts=True)
    masse = dict(zip(zellen.tolist(), anzahl.tolist()))
    bereich: dict[int, int] = {}
    massen: list[int] = []
    for start in masse:
        if start in bereich:
            continue
        nr = len(massen)
        bereich[start] = nr
        offen, summe = [start], 0
        while offen:
            c = offen.pop()
            summe += masse[c]
            cx, cy = divmod(c, raster + 1)
            for dx in range(-reichweite, reichweite + 1):
                for dy in range(-reichweite, reichweite + 1):
                    nx, ny = cx + dx, cy + dy
                    n = nx * (raster + 1) + ny
                    if 0 <= nx <= raster and 0 <= ny <= raster and n in masse and n not in bereich:
                        bereich[n] = nr
                        offen.append(n)
        massen.append(summe)
    behalten = {nr for nr, m in enumerate(massen) if m >= 0.1 * max(massen)}
    if len(behalten) < len(massen):
        auswahl = np.isin(code, [c for c, nr in bereich.items() if nr in behalten])
        xs, ys = xs[auswahl], ys[auswahl]
        x0, x1 = np.percentile(xs, [0.5, 99.5])
        y0, y1 = np.percentile(ys, [0.5, 99.5])
    return float(x0), float(y0), float(x1), float(y1)


def lese_dxf(pfad: str) -> Ergebnis:
    """Liest eine DXF-Datei tolerant (``ezdxf.recover``) und zerlegt den Modellbereich."""
    doc, auditor = recover.readfile(pfad)
    msp = doc.modelspace()
    leser = _Leser(doc)

    # Abflach-Toleranz relativ zur Plangröße (einheitenunabhängig): ~1/20000 der Kante.
    # Ohne Proxys: deren Ersatzgrafik zu zerlegen kostete bei EPH-Heizung OG07 die Hälfte der
    # Lesezeit, und die Rohre liegen ohnehin im Grundriss.
    try:
        ext = ezbbox.extents((e for e in msp if e.dxftype() != "ACAD_PROXY_ENTITY"), fast=True)
        kante = max(ext.size.x, ext.size.y) if ext.has_data else 0.0
    except Exception:
        kante = 0.0
    leser.toleranz = max(kante * 5e-5, 1e-6) if kante > 0 else 0.01

    leser.entities(msp, None, 0)

    warnungen: list[str] = []
    leser.raeume = raeume_zusammenfassen(leser.raeume)
    raeume_text, fremd = raeume_aus_texten(leser.texte, {r["nummer"] for r in leser.raeume})
    leser.raeume.extend(raeume_text)
    if fremd:
        warnungen.append(
            f"{len(fremd)} Raumstempel mit fremdem Geschosskürzel ignoriert: {', '.join(fremd[:8])}"
            + (" …" if len(fremd) > 8 else "") + "."
        )
    # Türstempel-Blöcke (Elbphilharmonie), dann Texte T-… (Laeiszhalle) – je Nummer einmal
    tueren: list[dict] = []
    nummern: set[str] = set()
    for d in leser.tueren:
        if d["nummer"] not in nummern:
            nummern.add(d["nummer"])
            tueren.append(d)
    tueren += tueren_aus_texten(leser.texte, nummern)
    if leser.xrefs:
        warnungen.append(
            "Externe Referenzen sind nicht eingebunden (Inhalt fehlt im Plan): "
            + ", ".join(sorted(leser.xrefs))
            + ". Falls Wände fehlen: beim Planer eine gebundene Datei anfordern."
        )
    if leser.proxies:
        warnungen.append(f"{leser.proxies} Proxy-Objekte ohne Ersatzgrafik (z. B. AutoCAD-Architecture-Wände) "
                         "konnten nicht gelesen werden.")
    if leser.zu_tief:
        warnungen.append(f"{leser.zu_tief} Blockreferenzen zu tief verschachtelt – übersprungen.")
    if leser.fehler:
        teile = ", ".join(f"{k} ({n}×)" for k, n in leser.fehler.most_common(5))
        warnungen.append(f"Nicht lesbare Objekte übersprungen: {teile}.")

    layer_status = {}
    for lay in doc.layers:
        layer_status[lay.dxf.name] = {"aus": bool(lay.is_off()), "gefroren": bool(lay.is_frozen())}

    bbox = _robuste_bbox(leser.layer, layer_status)
    plankante = max(bbox[2] - bbox[0], bbox[3] - bbox[1]) if bbox else 0.0
    insunits = int(doc.header.get("$INSUNITS", 0) or 0)
    einheit, faktor, hinweis = schaetze_einheit(insunits, plankante)

    if not any(len(d.segmente) or len(d.dreiecke) for d in leser.layer.values()):
        warnungen.append("Im Modellbereich wurde keine Geometrie gefunden.")
    try:
        aks = lese_aks(msp)
    except Exception as ex:  # AKS ist Zugabe – der Plan selbst soll trotzdem durchgehen
        aks = {}
        warnungen.append(f"AKS-Kennzeichnungen konnten nicht gelesen werden ({type(ex).__name__}).")
    try:
        koten = lese_koten(msp)
    except Exception as ex:  # Zugabe wie AKS
        koten = []
        warnungen.append(f"Höhenkoten konnten nicht gelesen werden ({type(ex).__name__}).")
    try:
        geraete = lese_geraete(msp)
    except Exception as ex:  # Zugabe wie AKS
        geraete = []
        warnungen.append(f"Geräte konnten nicht gelesen werden ({type(ex).__name__}).")

    return Ergebnis(
        layer=leser.layer,
        raeume=leser.raeume,
        tueren=tueren,
        texte=leser.texte,
        warnungen=warnungen,
        layer_status=layer_status,
        insunits=insunits,
        bbox=bbox,
        einheit=einheit,
        einheit_faktor=faktor,
        einheit_hinweis=hinweis,
        dxf_version=doc.dxfversion,
        fehler_gelesen=len(auditor.errors),
        aks=aks,
        netz=leser.netz_teile,
        koten=koten,
        geraete=geraete,
    )
