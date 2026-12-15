"""Rohdaten speichern und die Ansichtsdatei (GNV1) bauen.

Rohdaten (``/data/plaene/<id>/roh.npz`` + ``meta.json``) enthalten die Geometrie
je Layer in Planeinheiten (float64). Daraus entsteht in < 1 s die
Ansichtsdatei für den Browser – ohne die DXF erneut zu lesen. So kann der
Layer-Dialog Rollen umstellen, ohne neu zu konvertieren.

Ansichtsdatei ``ansicht-<hash>.bin.gz`` (gzip, vom Browser per
``DecompressionStream`` entpackt – der Supervisor entfernt Content-Encoding):

    "GNV1" | u32 LE Header-Länge | Header-JSON (auf 4 Byte aufgefüllt)
    | float32 LE Segmente [x1, y1, x2, y2] * S
    | float32 LE Dreiecke [x1, y1, x2, y2, x3, y3] * T
    | float32 LE Höhen [z1, z2] * H   (nur Leitungsgruppen mit ``z0``, NaN = keine Höhe)

Koordinaten in Metern **relativ zum Gebäude-Ursprung** (DWG-Koordinaten können
z. B. 5,9e6 groß sein – Float32 hätte dort nur ~0,5 m Auflösung). Höhen in Metern
über dem Fertigfußboden des Geschosses (so stehen sie in den TGA-Plänen).
Ältere Leser ignorieren den Höhenblock am Ende.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import math
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .dxf_lesen import MIN_WANDSEGMENTE, Ergebnis, robuste_ausdehnung
from .layer_vorschlag import schlage_vor
from .medien import DECKEN_MEDIEN, SONSTIGE, UNTER_DECKE, beschreibung, medium

MAGIC = b"GNV1"
ROLLEN_REIHENFOLGE = {"wand": 0, "linie": 1, "detail": 2, "leitung": 3}
MIN_LAENGE_M = 0.005     # kürzere Segmente fallen weg
RASTER_M = 0.001         # auf 1 mm runden
_OHNE_HOEHE = -1e9       # Platzhalter für NaN beim Dubletten-Vergleich
#: Schraffur-Polygone mit größerer mittlerer Dicke (2·Fläche/Umfang) füllen keine Wand.
#: EPH: Wände < 2,5 m, Flächenfüllungen (l-hatch-wa-plast) 4–7 m; LH-UG2 hat einen
#: 6,5 × 6,4 m vollen Block (3,2 m), der als Block sichtbar bleiben soll.
MAX_WANDDICKE_M = 3.5


# ---------------------------------------------------------------------------
# Rohdaten
# ---------------------------------------------------------------------------

def speichere_roh(erg: Ergebnis, ordner: Path) -> dict:
    """Schreibt ``roh.npz`` + ``meta.json`` und gibt die Metadaten zurück."""
    ordner.mkdir(parents=True, exist_ok=True)
    arrays: dict[str, np.ndarray] = {}
    layer_liste = []
    for i, (name, d) in enumerate(sorted(erg.layer.items())):
        seg, tri = d.seg_array(), d.tri_array()
        arrays[f"seg_{i}"] = seg
        arrays[f"tri_{i}"] = tri
        arrays[f"dicke_{i}"] = d.dicke_array()
        hz = d.hoehen_array()
        if hz is not None:
            arrays[f"hz_{i}"] = hz
        status = erg.layer_status.get(name, {})
        layer_liste.append({
            "name": name,
            "index": i,
            "anzahl": dict(d.anzahl),
            "segmente": int(len(seg)),
            "dreiecke": int(len(tri)),
            "mit_hoehe": int(np.isfinite(hz[:, 0]).sum()) if hz is not None else 0,
            "status": status,
            "vorschlag": schlage_vor(name, dict(d.anzahl), len(tri) > 0, status),
        })
    np.savez_compressed(ordner / "roh.npz", **arrays)
    meta = {
        "layer": layer_liste,
        "raeume": erg.raeume,
        "tueren": erg.tueren,
        "texte_anzahl": len(erg.texte),
        "warnungen": erg.warnungen,
        "insunits": erg.insunits,
        "bbox": erg.bbox,
        "einheit": erg.einheit,
        "einheit_faktor": erg.einheit_faktor,
        "einheit_hinweis": erg.einheit_hinweis,
        "dxf_version": erg.dxf_version,
        "fehler_gelesen": erg.fehler_gelesen,
    }
    aks = erg.aks or {}
    meta["aks"] = {"kennzeichnungen": len(aks.get("kennzeichnungen", [])),
                   "datenbloecke": len(aks.get("datenbloecke", []))}
    if meta["aks"]["kennzeichnungen"] or meta["aks"]["datenbloecke"]:
        (ordner / "aks.json").write_text(json.dumps(aks, ensure_ascii=False), encoding="utf-8")
    meta["koten"] = len(erg.koten)
    if erg.koten:
        (ordner / "koten.json").write_text(json.dumps(erg.koten, ensure_ascii=False), encoding="utf-8")
    meta["geraete"] = len(erg.geraete)
    if erg.geraete:
        (ordner / "geraete.json").write_text(json.dumps(erg.geraete, ensure_ascii=False), encoding="utf-8")
    meta["netz"] = {"teile": len(erg.netz)}
    if erg.netz:
        schreibe_netz(ordner, erg.netz)
    (ordner / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    (ordner / "texte.json").write_text(json.dumps(erg.texte, ensure_ascii=False), encoding="utf-8")
    return meta


def lade_meta(ordner: Path) -> dict:
    return json.loads((ordner / "meta.json").read_text(encoding="utf-8"))


def schreibe_netz(ordner: Path, teile: list[tuple[str, str, np.ndarray]]) -> None:
    """``netz.npz``: Rohrnetz-Teile eines Plans (je Proxy Layer, Klasse, 3D-Netzpunkte).

    Punkte als float32 **relativ zu** ``bezug`` (float64) – Planeinheiten können groß sein
    (EPH: mm bis 1e5, UTM-Pläne 5,9e6 m).
    """
    layer: dict[str, int] = {}
    klassen: dict[str, int] = {}
    alle = np.concatenate([np.asarray(p, dtype=np.float64).reshape(-1, 3) for _, _, p in teile])
    bezug = np.zeros(3)
    # nur endliche Punkte (EPH-OG07: einzelne Netze mit NaN machten sonst alle xy zu NaN),
    # Median statt Mittel – Ausreißer weit neben dem Plan verschieben den Bezug nicht
    ok = np.isfinite(alle).all(axis=1)
    if ok.any():
        bezug[:2] = np.round(np.median(alle[ok, :2], axis=0))
    start = np.zeros(len(teile) + 1, dtype=np.int64)
    start[1:] = np.cumsum([len(np.asarray(p).reshape(-1, 3)) for _, _, p in teile])
    np.savez_compressed(
        ordner / "netz.npz",
        punkte=(alle - bezug).astype(np.float32),
        start=start,
        layer_idx=np.array([layer.setdefault(l, len(layer)) for l, _, _ in teile], dtype=np.int32),
        klasse_idx=np.array([klassen.setdefault(k or "", len(klassen)) for _, k, _ in teile], dtype=np.int32),
        bezug=bezug,
        namen=np.array(json.dumps({"layer": list(layer), "klassen": list(klassen)}, ensure_ascii=False)),
    )


def lade_netz(ordner: Path) -> dict | None:
    """Gegenstück zu ``schreibe_netz``: {punkte (float64, Planeinheiten), start, layer_idx,
    klasse_idx, layer, klassen} oder None, wenn der Plan (noch) keine Netzdaten hat."""
    pfad = ordner / "netz.npz"
    if not pfad.exists():
        return None
    with np.load(pfad) as z:
        namen = json.loads(str(z["namen"]))
        return {
            "punkte": z["punkte"].astype(np.float64) + z["bezug"],
            "start": z["start"], "layer_idx": z["layer_idx"], "klasse_idx": z["klasse_idx"],
            "layer": namen["layer"], "klassen": namen["klassen"],
        }


# ---------------------------------------------------------------------------
# Transformation
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Transformation:
    """Planeinheit -> Gebäudekoordinaten (m, relativ zum Ursprung)."""

    faktor: float = 1.0
    drehung_grad: float = 0.0
    versatz_x: float = 0.0
    versatz_y: float = 0.0
    origin_x: float = 0.0
    origin_y: float = 0.0

    def punkte(self, xy: np.ndarray) -> np.ndarray:
        """Transformiert ein Array (..., 2)."""
        p = np.asarray(xy, dtype=np.float64) * self.faktor
        if self.drehung_grad:
            w = math.radians(self.drehung_grad)
            c, s = math.cos(w), math.sin(w)
            x, y = p[..., 0].copy(), p[..., 1].copy()
            p = np.stack([c * x - s * y, s * x + c * y], axis=-1)
        p[..., 0] += self.versatz_x - self.origin_x
        p[..., 1] += self.versatz_y - self.origin_y
        return p

    def ohne_ursprung(self) -> "Transformation":
        return Transformation(self.faktor, self.drehung_grad, self.versatz_x, self.versatz_y, 0.0, 0.0)


def ursprung_vorschlag(meta: dict, t: Transformation) -> tuple[float, float]:
    """Mitte der Planausdehnung in Metern, auf ganze Meter gerundet."""
    bbox = meta.get("bbox")
    if not bbox:
        return 0.0, 0.0
    ecken = t.ohne_ursprung().punkte(np.array([[bbox[0], bbox[1]], [bbox[2], bbox[3]]]))
    mitte = ecken.mean(axis=0)
    return float(round(mitte[0])), float(round(mitte[1]))


# ---------------------------------------------------------------------------
# Aufbereitung
# ---------------------------------------------------------------------------

def bereinige_segmente(seg: np.ndarray, hz: np.ndarray | None = None):
    """Auf 1 mm runden, zu kurze Stücke und Dubletten (auch umgedrehte) entfernen.

    Mit ``hz`` (n × 2 Höhen, NaN = keine) zählt die Höhe mit – eine senkrechte
    Fallleitung ist von oben ein Punkt, bleibt aber erhalten. Rückgabe dann (seg, hz).
    """
    mit_hoehe = hz is not None
    spalten = 6 if mit_hoehe else 4

    def leer():
        return (np.zeros((0, 4)), np.zeros((0, 2))) if mit_hoehe else np.zeros((0, 4))

    if len(seg) == 0:
        return leer()
    a = np.hstack([seg, hz]) if mit_hoehe else seg
    a = np.round(a / RASTER_M) * RASTER_M
    laenge = np.hypot(a[:, 2] - a[:, 0], a[:, 3] - a[:, 1])
    if mit_hoehe:
        laenge = np.hypot(laenge, np.nan_to_num(a[:, 5] - a[:, 4]))
    a = a[laenge >= MIN_LAENGE_M]
    if len(a) == 0:
        return leer()
    tauschen = (a[:, 0] > a[:, 2]) | ((a[:, 0] == a[:, 2]) & (a[:, 1] > a[:, 3]))
    a[tauschen] = a[tauschen][:, [2, 3, 0, 1, 5, 4][:spalten]]
    if not mit_hoehe:
        return np.unique(a, axis=0)
    z = a[:, 4:]
    z[np.isnan(z)] = _OHNE_HOEHE
    a = np.unique(a, axis=0)
    z = a[:, 4:].copy()
    z[z == _OHNE_HOEHE] = np.nan
    return a[:, :4], z


def bereinige_dreiecke(tri: np.ndarray) -> np.ndarray:
    if len(tri) == 0:
        return tri.reshape(0, 6)
    flaeche = 0.5 * np.abs(
        (tri[:, 2] - tri[:, 0]) * (tri[:, 5] - tri[:, 1]) - (tri[:, 4] - tri[:, 0]) * (tri[:, 3] - tri[:, 1])
    )
    return tri[flaeche > 1e-6]


def baue_ansicht(ordner: Path, meta: dict, layer_config: dict, t: Transformation,
                 decke=None) -> tuple[bytes, dict]:
    """Baut die (unkomprimierte) Ansichtsdatei. Gibt (Bytes, Header) zurück.

    ``decke``: Deckenhöhe über OKFF je Punkt (Gebäudekoordinaten → m, NaN = unbekannt), aus den
    Deckenspiegeln – Plan-Ebenen an der Decke (``DECKEN_MEDIEN``) ohne eigene Höhe hängen dann darunter."""
    roh = np.load(ordner / "roh.npz")
    gruppen = []
    seg_teile, tri_teile, hz_teile = [], [], []
    s0 = t0 = z0 = 0
    eintraege = [l for l in meta["layer"] if layer_config.get(l["name"], l["vorschlag"]) in ROLLEN_REIHENFOLGE]
    eintraege.sort(key=lambda l: (ROLLEN_REIHENFOLGE[layer_config.get(l["name"], l["vorschlag"])], l["name"]))
    for l in eintraege:
        rolle = layer_config.get(l["name"], l["vorschlag"])
        seg = roh[f"seg_{l['index']}"]
        tri = roh[f"tri_{l['index']}"]
        dicke = roh[f"dicke_{l['index']}"] if f"dicke_{l['index']}" in roh.files else None
        # Höhen nur für Leitungen (Rohre aus Proxy-Netzen); ältere roh.npz haben keine
        hz = roh[f"hz_{l['index']}"] if rolle == "leitung" and f"hz_{l['index']}" in roh.files else None
        if hz is not None and (len(hz) != len(seg) or not np.isfinite(hz).any()):
            hz = None
        if rolle == "wand" and dicke is not None and len(dicke) == len(tri):
            # Flächenfüllungen auf Wand-Layern (EPH: 2300 m² Vollschraffur) sind keine Wandquerschnitte
            tri = tri[dicke * t.faktor <= MAX_WANDDICKE_M]
        if len(seg):
            seg = t.punkte(seg.reshape(-1, 2)).reshape(-1, 4)
        if len(tri):
            tri = t.punkte(tri.reshape(-1, 2)).reshape(-1, 6)
        if hz is not None:
            seg, hz = bereinige_segmente(seg, hz * t.faktor)
        elif decke is not None and rolle == "leitung" and len(seg) and medium(l["name"]) in DECKEN_MEDIEN:
            hz = decke(seg.reshape(-1, 2)).reshape(-1, 2) - UNTER_DECKE
            if np.isfinite(hz).any():
                seg, hz = bereinige_segmente(seg, hz)
            else:
                hz, seg = None, bereinige_segmente(seg)
        else:
            seg = bereinige_segmente(seg)
        tri = bereinige_dreiecke(tri)
        if not len(seg) and not len(tri):
            continue
        gruppe = {"layer": l["name"], "rolle": rolle, "s0": s0, "sn": int(len(seg)), "t0": t0, "tn": int(len(tri))}
        if rolle == "leitung":
            gruppe["medium"] = medium(l["name"]) or SONSTIGE[0]
        if hz is not None and len(seg):
            gruppe["z0"] = z0
            hz_teile.append(hz)
            z0 += len(hz)
        gruppen.append(gruppe)
        seg_teile.append(seg)
        tri_teile.append(tri)
        s0 += len(seg)
        t0 += len(tri)

    seg_alle = np.concatenate(seg_teile) if seg_teile else np.zeros((0, 4))
    tri_alle = np.concatenate(tri_teile) if tri_teile else np.zeros((0, 6))
    hz_alle = np.concatenate(hz_teile) if hz_teile else np.zeros((0, 2))

    # Ausdehnung aus den Wänden (Streuinhalte neben dem Gebäude zählen nicht),
    # ohne genug Wände aus Wänden + Linien (ohne Details)
    haupt = [s for s, g in zip(seg_teile, gruppen) if g["rolle"] == "wand" and len(s)]
    if sum(len(s) for s in haupt) < MIN_WANDSEGMENTE:
        haupt = [s for s, g in zip(seg_teile, gruppen) if g["rolle"] != "detail" and len(s)]
    if haupt:
        bbox = list(robuste_ausdehnung(np.concatenate(haupt)))
    else:
        bbox = [0.0, 0.0, 0.0, 0.0]

    raeume = []
    for r in meta.get("raeume", []):
        p = t.punkte(np.array([r["x"], r["y"]]))
        raeume.append({"nummer": r["nummer"], "name": r["name"], "flaeche": r.get("flaeche"),
                       "x": round(float(p[0]), 3), "y": round(float(p[1]), 3)})
    tueren = []
    for d in meta.get("tueren", []):
        p = t.punkte(np.array([d["x"], d["y"]]))
        tueren.append({"nummer": d["nummer"], "x": round(float(p[0]), 3), "y": round(float(p[1]), 3)})

    # Legende der Leitungen (TGA-Pläne): Medium -> Name, Farbe, Anzahl Linienstücke
    medien: dict[str, dict] = {}
    for g in gruppen:
        if "medium" in g:
            m = medien.setdefault(g["medium"], {**beschreibung(g["medium"]), "segmente": 0})
            m["segmente"] += g["sn"]
    header = {"version": 2, "bbox": bbox, "gruppen": gruppen, "raeume": raeume, "tueren": tueren,
              "medien": medien, "segmente": int(s0), "dreiecke": int(t0), "hoehen": int(z0)}
    kopf = json.dumps(header, ensure_ascii=False).encode("utf-8")
    kopf += b" " * ((4 - len(kopf) % 4) % 4)
    daten = (
        MAGIC
        + struct.pack("<I", len(kopf))
        + kopf
        + seg_alle.astype("<f4").tobytes()
        + tri_alle.astype("<f4").tobytes()
        + hz_alle.astype("<f4").tobytes()
    )
    return daten, header


def schreibe_ansicht(ordner: Path, daten: bytes) -> str:
    """Speichert gzip-komprimiert, gibt den Hash (Dateiname) zurück; alte Ansichten weg."""
    h = hashlib.sha1(daten).hexdigest()[:16]
    ziel = ordner / f"ansicht-{h}.bin.gz"
    if not ziel.exists():
        ziel.write_bytes(gzip.compress(daten, compresslevel=6))
    for alt in ordner.glob("ansicht-*.bin.gz"):
        if alt != ziel:
            alt.unlink(missing_ok=True)
    return h


def lese_ansicht(daten: bytes, mit_hoehen: bool = False) -> tuple:
    """Gegenstück zum Schreiben (für Tests und Diagnose): (header, seg, tri[, hz])."""
    if daten[:2] == b"\x1f\x8b":
        daten = gzip.decompress(daten)
    if daten[:4] != MAGIC:
        raise ValueError("keine GNV1-Datei")
    (n,) = struct.unpack("<I", daten[4:8])
    header = json.loads(daten[8 : 8 + n].decode("utf-8"))
    rest = daten[8 + n :]
    s, t = header["segmente"], header["dreiecke"]
    seg = np.frombuffer(rest[: s * 16], dtype="<f4").reshape(s, 4)
    tri = np.frombuffer(rest[s * 16 : s * 16 + t * 24], dtype="<f4").reshape(t, 6)
    if not mit_hoehen:
        return header, seg, tri
    h, ab = header.get("hoehen", 0), s * 16 + t * 24
    hz = np.frombuffer(rest[ab : ab + h * 8], dtype="<f4").reshape(h, 2)
    return header, seg, tri, hz
