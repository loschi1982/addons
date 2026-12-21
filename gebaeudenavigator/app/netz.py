"""Leitungsnetz je Gebäude: Aufbau im Hintergrund und Abfrage „Bereich hinter einem Bauteil“.

Aufbau (``cad/rohrnetz.py``) läuft als Unterprozess über alle aktiven, fertigen TGA-Pläne
eines Gebäudes und schreibt ``/data/netz/<gebaeude>/``. Er startet automatisch kurz nach der
letzten TGA-Umwandlung (``plane_aufbau``) und sonst bei der ersten Abfrage. Der **Stand**
(Prüfsumme über Pläne, Netzdaten, Layer-Rollen, Lage) zeigt, ob das Netz noch passt.

Abfrage (``bereich``) im Hauptprozess, < 1 s: nächstes Netzteil am Bauteil suchen, dort
auftrennen, die Seite ohne Verteiler (bzw. die nicht zum tiefsten Geschoss reicht) ist der
Bereich. Dazu je Geschoss Teile, Rohrlänge, Räume, Bauteile und die Linien in drei Stufen:
**verbunden**, **unsicher** (nur über versetzte Schachtübergänge) und **nur per AKS**
(im Plan nicht verbunden, aber nur Bauteile derselben Anlage).
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import subprocess
import sys
import threading
import time
from collections import Counter, deque
from pathlib import Path

import numpy as np

from . import auslastung, db, gewerke
from .cad.aks import stufen
from .cad.rohrnetz import ART_UNSICHER, REGELN, punkt_strecke as _punkt_strecke
from .config import get_settings

log = logging.getLogger("gebaeudenavigator.netz")

APP_ORDNER = Path(__file__).resolve().parent.parent
#: Sekunden nach der letzten TGA-Umwandlung, bevor das Netz neu gebaut wird
#: (Pläne werden oft nacheinander umgewandelt – nicht nach jedem einzelnen bauen)
WARTEZEIT_S = 90.0
NAH_BAUTEIL = 0.5        # m: so nah (Draufsicht) muss ein Netzteil am Bauteil liegen
GEWICHT_Z = 0.3          # Höhenunterschied zählt bei der Wahl des Startteils nur so stark
SCHNITT_RADIEN = (0.0, 0.15, 0.3, 0.5)
NAH_BAUTEIL_BEREICH = 0.4  # m: Bauteile so nah an den Linien gehören zum Bereich
NAH_RAUM = 5.0           # m: Raumstempel (Näherung, keine Raumpolygone)
ANTEIL_ANLAGE = 0.6      # „per AKS“: so viel Anteil muss die Anlage im Bereich haben …
MIN_BLOECKE = 3          # … bei mindestens so vielen Datenblöcken im Bereich

_sperre = threading.Lock()
_jobs: dict[int, dict] = {}
_cache: dict[tuple[int, str], tuple[float, "Netz"]] = {}


class NetzFehlt(Exception):
    """Für das Gebäude gibt es (noch) kein Netz."""


def ordner(gebaeude_id: int) -> Path:
    return get_settings().daten_ordner / "netz" / str(gebaeude_id)


# ---------------------------------------------------------------------------
# Auftrag, Stand, Status
# ---------------------------------------------------------------------------

def auftrag(gebaeude_id: int) -> dict:
    """Geschosse (unten → oben) mit ihren aktiven, fertigen TGA-Plänen + Prüfsumme ``stand``."""
    from .jobs import plan_ordner

    with db.verbindung() as conn:
        geb = conn.execute("SELECT * FROM gebaeude WHERE id=?", (gebaeude_id,)).fetchone()
        if geb is None:
            raise NetzFehlt("Gebäude nicht gefunden.")
        geschosse = []
        for g in conn.execute("SELECT id, kurz FROM geschosse WHERE gebaeude_id=? ORDER BY sortierung, hoehe_m, id",
                              (gebaeude_id,)):
            plaene = []
            for p in conn.execute(
                "SELECT * FROM plaene WHERE geschoss_id=? AND art LIKE 'tga-%' AND aktiv=1 AND status='fertig' ORDER BY id",
                (g["id"],),
            ):
                plaene.append({
                    "id": p["id"], "ordner": str(plan_ordner(p["id"])),
                    "rollen": json.loads(p["layer_config"] or "{}"),
                    "t": {"faktor": p["einheit_faktor"] or 1.0, "drehung_grad": p["drehung_grad"] or 0.0,
                          "versatz_x": p["versatz_x"] or 0.0, "versatz_y": p["versatz_y"] or 0.0,
                          "origin_x": geb["origin_x"] or 0.0, "origin_y": geb["origin_y"] or 0.0},
                })
            geschosse.append({"id": g["id"], "kurz": g["kurz"], "plaene": plaene})
    pruef = []
    for g in geschosse:
        for p in g["plaene"]:
            dateien = []
            for name in ("netz.npz", "aks.json"):
                f = Path(p["ordner"]) / name
                st = f.stat() if f.exists() else None
                dateien.append([st.st_mtime_ns, st.st_size] if st else None)
            pruef.append([g["id"], p["id"], p["rollen"], p["t"], dateien])
    a = {"geschosse": geschosse}
    a["stand"] = hashlib.sha1(json.dumps([REGELN, pruef], sort_keys=True).encode()).hexdigest()[:16]
    return a


def info(gebaeude_id: int) -> dict | None:
    f = ordner(gebaeude_id) / "netz.json"
    if not f.exists():
        return None
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def status(gebaeude_id: int) -> dict:
    a = auftrag(gebaeude_id)
    plaene = [p for g in a["geschosse"] for p in g["plaene"]]
    i = info(gebaeude_id)
    with _sperre:
        job = dict(_jobs.get(gebaeude_id, {}))
    if job.get("laeuft"):
        zustand = "laeuft"
    elif not plaene:
        zustand = "keine_plaene"
    elif i is None:
        zustand = "fehler" if job.get("fehler") else "fehlt"
    else:
        zustand = "aktuell" if i.get("stand") == a["stand"] else "veraltet"
    ohne = [p["id"] for p in plaene if not (Path(p["ordner"]) / "netz.npz").exists()]
    return {
        "zustand": zustand, "fehler": job.get("fehler"), "geplant": bool(job.get("timer")),
        "vor": auslastung.vor("netz", gebaeude_id) if job.get("laeuft") else None,
        "plaene": len(plaene), "ohne_netzdaten": ohne,
        "erstellt": i.get("erstellt") if i else None, "dauer_s": i.get("dauer_s") if i else None,
        "medien": {k: {kk: v[kk] for kk in ("name", "farbe", "teile", "unsicher")} for k, v in (i or {}).get("medien", {}).items()},
    }


# ---------------------------------------------------------------------------
# Aufbau im Hintergrund
# ---------------------------------------------------------------------------

def starte_aufbau(gebaeude_id: int, synchron: bool = False) -> bool:
    """Startet den Aufbau (False, wenn er schon läuft – dann wird danach nochmal gebaut)."""
    with _sperre:
        job = _jobs.setdefault(gebaeude_id, {})
        if job.get("timer"):
            job["timer"].cancel()
            job["timer"] = None
        if job.get("laeuft"):
            job["nochmal"] = True
            return False
        job.update(laeuft=True, fehler=None, nochmal=False, seit=time.time())
    if synchron:
        _baue(gebaeude_id)
    else:
        threading.Thread(target=auslastung.im_hintergrund, args=(_baue, gebaeude_id), daemon=True,
                         name=f"netz-{gebaeude_id}").start()
    return True


def plane_aufbau(gebaeude_id: int, verzoegerung: float | None = None) -> None:
    """Nach einer TGA-Umwandlung: Aufbau in ``WARTEZEIT_S`` (jede weitere Umwandlung schiebt ihn)."""
    with _sperre:
        job = _jobs.setdefault(gebaeude_id, {})
        if job.get("laeuft"):
            job["nochmal"] = True
            return
        if job.get("timer"):
            job["timer"].cancel()
        t = threading.Timer(WARTEZEIT_S if verzoegerung is None else verzoegerung, _faellig, args=(gebaeude_id,))
        t.daemon = True
        job["timer"] = t
        t.start()


def _faellig(gebaeude_id: int) -> None:
    with _sperre:
        job = _jobs.setdefault(gebaeude_id, {})
        job["timer"] = None
    with db.verbindung() as conn:
        laeuft = conn.execute(
            "SELECT 1 FROM plaene p JOIN geschosse g ON g.id = p.geschoss_id WHERE g.gebaeude_id=? AND p.status IN ('laeuft','neu')",
            (gebaeude_id,),
        ).fetchone()
    if laeuft:                       # es wird noch umgewandelt → später
        plane_aufbau(gebaeude_id)
        return
    starte_aufbau(gebaeude_id)


def _baue(gebaeude_id: int) -> None:
    fehler = None
    try:
        with auslastung.schwer("netz", gebaeude_id, "Leitungsnetz berechnen"):
            a = auftrag(gebaeude_id)        # erst jetzt: der Stand, wenn es losgeht
            ziel = ordner(gebaeude_id)
            ziel.parent.mkdir(parents=True, exist_ok=True)
            datei = ziel.parent / f"auftrag-{gebaeude_id}.json"
            datei.write_text(json.dumps(a, ensure_ascii=False), encoding="utf-8")
            lauf = subprocess.run(
                [sys.executable, "-m", "app.cad.rohrnetz", str(datei), str(ziel)],
                cwd=str(APP_ORDNER), capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=max(600, get_settings().konvertierung_timeout * 3),
            )
        datei.unlink(missing_ok=True)
        if lauf.stderr:
            log.warning("Netz Gebäude %s: %s", gebaeude_id, lauf.stderr.strip()[-2000:])
        zeilen = [z for z in (lauf.stdout or "").strip().splitlines() if z.startswith("{")]
        erg = json.loads(zeilen[-1]) if zeilen else {"ok": False, "fehler": "Netzaufbau lieferte kein Ergebnis."}
        if not erg.get("ok"):
            fehler = erg.get("fehler") or "Unbekannter Fehler"
    except subprocess.TimeoutExpired:
        fehler = "Netzaufbau abgebrochen (Zeitlimit)."
    except Exception as ex:  # nie hängen lassen
        log.exception("Netzaufbau Gebäude %s", gebaeude_id)
        fehler = f"{type(ex).__name__}: {ex}"
    with _sperre:
        job = _jobs.setdefault(gebaeude_id, {})
        nochmal = job.get("nochmal")
        job.update(laeuft=False, fehler=fehler, nochmal=False)
    if nochmal:
        plane_aufbau(gebaeude_id)
    elif fehler is None:
        # Verknüpfungen aus dem neuen Netz ableiten (Fließrichtung, Zählerbaum)
        from . import fluss
        fluss.plane_abgleich(gebaeude_id, 1.0)


# ---------------------------------------------------------------------------
# Netz laden
# ---------------------------------------------------------------------------

class Netz:
    """Ein Medium eines Gebäudes: Knoten, Kanten (CSR), Anzeige-Linien."""

    def __init__(self, pfad: Path):
        with np.load(pfad) as z:
            for k in ("geschoss_id", "verteiler", "rohr", "mitte", "kanten", "kanten_art", "seg", "seg_start",
                      "anlage", "komp", "layer_idx", "klasse_idx"):
                setattr(self, k, z[k])
            self.namen = json.loads(str(z["namen"]))
        self.n = len(self.geschoss_id)
        a, b = self.kanten[:, 0].astype(np.int64), self.kanten[:, 1].astype(np.int64)
        von = np.concatenate([a, b])
        nach = np.concatenate([b, a])
        art = np.concatenate([self.kanten_art, self.kanten_art])
        folge = np.argsort(von, kind="stable")
        self.nach, self.art = nach[folge], art[folge]
        self.zeiger = np.zeros(self.n + 1, dtype=np.int64)
        np.cumsum(np.bincount(von, minlength=self.n), out=self.zeiger[1:])
        self.grad = np.diff(self.zeiger)
        # je Linienstück der Knoten
        self.seg_knoten = np.repeat(np.arange(self.n), np.diff(self.seg_start))

    def nachbarn(self, k: int, ohne_unsicher: bool = False) -> np.ndarray:
        s, e = self.zeiger[k], self.zeiger[k + 1]
        if ohne_unsicher:
            return self.nach[s:e][self.art[s:e] != ART_UNSICHER]
        return self.nach[s:e]

    def ausbreiten(self, start, gesperrt: np.ndarray, ohne_unsicher: bool = False,
                   nur: np.ndarray | None = None) -> np.ndarray:
        """Alle von ``start`` erreichbaren Knoten (bool-Maske), ohne ``gesperrt``."""
        drin = np.zeros(self.n, dtype=bool)
        warte = deque()
        for s in np.atleast_1d(start):
            if not gesperrt[s] and (nur is None or nur[s]) and not drin[s]:
                drin[s] = True
                warte.append(int(s))
        while warte:
            k = warte.popleft()
            for m in self.nachbarn(k, ohne_unsicher):
                if not drin[m] and not gesperrt[m] and (nur is None or nur[m]):
                    drin[m] = True
                    warte.append(int(m))
        return drin

    def abstand(self, knoten: np.ndarray, p: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Je Knoten kleinster Abstand von p zu seinen Linien: (Draufsicht, Höhe gedämpft).

        Die Höhe zählt nur mit ``GEWICHT_Z`` – Bauteile ohne Plan-Höhe stehen auf 1,0 m,
        die Leitung oft unter der Decke; bei übereinanderliegenden Rohren entscheidet sie trotzdem.
        """
        plan = np.full(len(knoten), np.inf)
        gew = np.full(len(knoten), np.inf)
        if not len(knoten):
            return plan, gew
        maske = np.isin(self.seg_knoten, knoten)
        s = self.seg[maske].astype(np.float64)
        if not len(s):
            return plan, gew
        flach = s.copy()
        flach[:, 4:6] = 0.0
        d_plan = _punkt_strecke(np.array([p[0], p[1], 0.0]), flach)
        flach[:, 4:6] = s[:, 4:6] * GEWICHT_Z
        d_gew = _punkt_strecke(np.array([p[0], p[1], p[2] * GEWICHT_Z]), flach)
        pos = np.searchsorted(knoten, self.seg_knoten[maske])
        np.minimum.at(plan, pos, d_plan)
        np.minimum.at(gew, pos, d_gew)
        return plan, gew


def lade(gebaeude_id: int, medium: str) -> Netz:
    pfad = ordner(gebaeude_id) / f"{medium}.npz"
    if not pfad.exists():
        raise NetzFehlt(f"Kein Netz für Medium „{medium}“.")
    mt = pfad.stat().st_mtime
    schl = (gebaeude_id, medium)
    alt = _cache.get(schl)
    if alt and alt[0] == mt:
        return alt[1]
    n = Netz(pfad)
    _cache[schl] = (mt, n)
    return n


# ---------------------------------------------------------------------------
# Bereich hinter einem Bauteil
# ---------------------------------------------------------------------------

def _b64(a: np.ndarray) -> str:
    return base64.b64encode(np.ascontiguousarray(a, dtype="<f4").tobytes()).decode("ascii")


def bereich(gebaeude_id: int, bauteil_id: int, medium: str | None = None, richtung: str = "auto") -> dict:
    """Bereich hinter (``auto``), vor (``umgekehrt``) bzw. das ganze Netz (``ganz``) am Bauteil."""
    i = info(gebaeude_id)
    if i is None:
        raise NetzFehlt("Für dieses Gebäude ist noch kein Leitungsnetz berechnet.")
    with db.verbindung() as conn:
        b = conn.execute("SELECT * FROM bauteile WHERE id=? AND gebaeude_id=?", (bauteil_id, gebaeude_id)).fetchone()
        if b is None:
            raise LookupError("Bauteil nicht gefunden.")
        b = dict(b)
        geschosse = [dict(r) for r in conn.execute(
            "SELECT id, kurz, name FROM geschosse WHERE gebaeude_id=? ORDER BY sortierung, hoehe_m, id", (gebaeude_id,))]
        raeume = [dict(r) for r in conn.execute(
            "SELECT r.geschoss_id, r.nummer, r.name, r.x, r.y FROM raeume r JOIN geschosse g ON g.id = r.geschoss_id "
            "WHERE g.gebaeude_id=?", (gebaeude_id,))]
        bauteile = [dict(r) for r in conn.execute(
            "SELECT id, kennung, name, typ_id, geschoss_id, x, y, z FROM bauteile WHERE gebaeude_id=? AND status<>'entfernt'",
            (gebaeude_id,))]
        typen = {r["id"]: dict(r) for r in conn.execute("SELECT id, schluessel, name FROM bauteiltypen WHERE id=?", (b["typ_id"],))}
        for t in typen.values():             # nur Zähler mit Namen: ein Fühler darf hier nach seiner Leitung fragen
            if not gewerke.ist_zaehler(t):
                t["name"] = ""
        anlagen = {r["id"]: dict(r) for r in conn.execute(
            "SELECT id, eltern_id, name, gewerk FROM anlagen WHERE gebaeude_id=?", (gebaeude_id,))}
    index = {g["id"]: n for n, g in enumerate(geschosse)}
    # wie beim Andocken: Luft-Bauteile nur an Luftnetze, andere nie; die Luftart der Anlage zuerst;
    # Zähler nur an Leitungen mit dem Medium, das sie messen
    vorgabe = gewerke.andock_vorgaben([b], typen, anlagen)[b["id"]]
    if vorgabe is None and not medium:
        raise LookupError("Elektro-Bauteile hängen an keiner Leitung der TGA-Pläne.")
    p = np.array([b["x"], b["y"], b["z"] or 0.0])

    # nächstes Netzteil je Medium (Geräte stehen in mehreren Medien – dann zählt, wo sie angeschlossen sind)
    kandidaten = []
    for m in i["medien"]:
        rang = (0 if m == medium else None) if medium else gewerke.andock_rang(vorgabe, m)
        if rang is None:
            continue
        n = lade(gebaeude_id, m)
        hier = np.flatnonzero(n.geschoss_id == b["geschoss_id"])
        if not len(hier):
            continue
        d_plan, d = n.abstand(hier, p)
        d = np.where(d_plan <= NAH_BAUTEIL, d, np.inf)
        j = int(d.argmin())
        if np.isfinite(d[j]):
            kandidaten.append((rang, round(float(d[j]), 3), -int(n.grad[hier[j]]), m, int(hier[j]), n, hier, d))
    if not kandidaten:
        if not medium and vorgabe.zaehler:
            raise LookupError(f"Der Zähler misst {gewerke.ZAEHLER_MEDIUM_NAME[vorgabe.zaehler]} (Feld „Medium“ bzw. Kennung) – "
                              "am Bauteil liegt keine passende Leitung aus den TGA-Plänen.")
        art = "Luftleitung" if not medium and vorgabe.luft else "Leitung"
        raise LookupError(f"Am Bauteil liegt keine {art} aus den TGA-Plänen (nichts näher als {NAH_BAUTEIL:.1f} m).")
    kandidaten.sort(key=lambda k: k[:4])
    _, _, _, med, start, n, hier, dist = kandidaten[0]
    medien_moeglich = sorted({k[3] for k in kandidaten})

    # auftrennen: erst nur das Teil, sonst ein Umkreis (Umgehungen dicht am Bauteil)
    gesperrt = np.zeros(n.n, dtype=bool)
    seiten: list[np.ndarray] = []
    if richtung != "ganz":
        for r in SCHNITT_RADIEN:
            gesperrt[:] = False
            if r == 0:
                gesperrt[start] = True
            else:
                gesperrt[hier[dist <= dist.min() + r]] = True
            rand = np.unique(np.concatenate([n.nachbarn(int(k)) for k in np.flatnonzero(gesperrt)]))
            rand = rand[~gesperrt[rand]]
            seiten, erfasst = [], np.zeros(n.n, dtype=bool)
            for k in rand:
                if not erfasst[k]:
                    s = n.ausbreiten(int(k), gesperrt)
                    erfasst |= s
                    seiten.append(s)
            if len(seiten) >= 2:
                break
    hinweise = []
    if len(seiten) < 2:
        if richtung != "ganz":
            hinweise.append("Das Bauteil trennt das Netz nicht (Umgehung oder Ende einer Leitung) – "
                            "gezeigt wird das ganze zusammenhängende Netz.")
        gesperrt[:] = False
        flaeche = n.ausbreiten(start, gesperrt)
        zulauf = np.zeros(n.n, dtype=bool)
        richtung_ist = "ganz"
    else:
        def schluessel(s: np.ndarray):
            ids = np.unique(n.geschoss_id[s])
            return (bool(n.verteiler[s].any()), -min(index.get(int(g), 0) for g in ids), int(s.sum()))
        seiten.sort(key=schluessel, reverse=True)
        from . import fluss
        w = fluss.wurzel_seite(gebaeude_id, med, seiten)
        if w:                                  # Wurzel (Einspeisung/Verteiler) liegt auf einer anderen Seite
            seiten.insert(0, seiten.pop(w))
        if richtung == "umgekehrt":
            flaeche, zulauf = seiten[0], np.logical_or.reduce(seiten[1:])
        else:
            zulauf, flaeche = seiten[0], np.logical_or.reduce(seiten[1:])
        richtung_ist = richtung if richtung == "umgekehrt" else "auto"

    # sicher = ohne die unsicheren Schachtübergänge erreichbar
    if richtung_ist == "ganz":
        sicher = n.ausbreiten(start, gesperrt, ohne_unsicher=True, nur=flaeche)
    else:
        rand = np.unique(np.concatenate([n.nachbarn(int(k)) for k in np.flatnonzero(gesperrt)]))
        sicher = n.ausbreiten(rand[flaeche[rand]], gesperrt, ohne_unsicher=True, nur=flaeche)

    # nur per AKS: im Plan getrennte Netzteile, die ausschließlich Bauteile der Anlage tragen.
    # Maßgeblich ist die Anlage, die im Bereich überwiegt (ohne das Bauteil selbst) – nicht die
    # AKS des Bauteils: Zähler gehören z. B. zur Zähleranlage ZAE001, nicht zum Netz dahinter
    a = n.anlage[flaeche & ~gesperrt]
    a = a[a >= 0]
    ueberwiegt = None
    if len(a) >= MIN_BLOECKE:
        wert, anzahl = Counter(a.tolist()).most_common(1)[0]
        if anzahl >= ANTEIL_ANLAGE * len(a):
            ueberwiegt = n.namen["anlagen"][wert]
    st = stufen(b["kennung"])
    anlage = ueberwiegt or (st[0] if st else None)
    per_aks = np.zeros(n.n, dtype=bool)
    if ueberwiegt:
        ai = n.namen["anlagen"].index(ueberwiegt)
        eigene = n.komp[start]
        mit = n.anlage >= 0
        paare = np.unique(np.stack([n.komp[mit], n.anlage[mit]], axis=1), axis=0)
        komps, anz = np.unique(paare[:, 0], return_counts=True)
        nur_eine = set(komps[anz == 1].tolist())
        passend = {int(k) for k, a in paare if int(a) == ai and int(k) in nur_eine and int(k) != eigene}
        if passend:
            per_aks = np.isin(n.komp, list(passend))

    gesamt = flaeche | per_aks
    return _antwort(n, med, i, b, geschosse, raeume, bauteile, flaeche, sicher, per_aks, gesamt, zulauf,
                    richtung_ist, anlage, medien_moeglich, hinweise)


def _antwort(n: Netz, med, i, b, geschosse, raeume, bauteile, flaeche, sicher, per_aks, gesamt, zulauf,
             richtung, anlage, medien_moeglich, hinweise) -> dict:
    unsicher = flaeche & ~sicher
    klasse = np.repeat(0, n.n)
    klasse[unsicher] = 1
    klasse[per_aks & ~flaeche] = 2
    seg_k = n.seg_knoten
    seg_im = gesamt[seg_k]
    laenge = np.zeros(n.n)
    s = n.seg.astype(np.float64)
    l_seg = np.sqrt((s[:, 2] - s[:, 0]) ** 2 + (s[:, 3] - s[:, 1]) ** 2 + (s[:, 5] - s[:, 4]) ** 2)
    np.add.at(laenge, seg_k, np.where(n.rohr[seg_k], l_seg, 0.0))

    zeilen, geometrie = [], {}
    box = None
    for g in geschosse:
        im = gesamt & (n.geschoss_id == g["id"])
        if not im.any():
            continue
        knoten = np.flatnonzero(im)
        seg_g = seg_im & (n.geschoss_id[seg_k] == g["id"])
        geo = {}
        for name, kl in (("verbunden", 0), ("unsicher", 1), ("aks", 2)):
            m = seg_g & (klasse[seg_k] == kl)
            if m.any():
                geo[name] = _b64(n.seg[m])
        geometrie[str(g["id"])] = geo
        sg = s[seg_g]
        if len(sg):
            xy = np.concatenate([sg[:, 0:2], sg[:, 2:4]])
            lo, hi = xy.min(axis=0), xy.max(axis=0)
            box = [min(box[0], lo[0]), min(box[1], lo[1]), max(box[2], hi[0]), max(box[3], hi[1])] if box else [*lo, *hi]
        # Räume: nächster Raumstempel an den Teilen
        rr = [r for r in raeume if r["geschoss_id"] == g["id"]]
        raum_zahl = Counter()
        if rr:
            rp = np.array([[r["x"], r["y"]] for r in rr])
            mi = n.mitte[knoten, :2].astype(np.float64)
            d = np.linalg.norm(mi[:, None, :] - rp[None, :, :], axis=2)
            j = d.argmin(axis=1)
            for jj, dd in zip(j, d[np.arange(len(j)), j]):
                if dd <= NAH_RAUM:
                    raum_zahl[int(jj)] += 1
        # Bauteile an den Linien
        im_bereich = []
        for bt in bauteile:
            if bt["geschoss_id"] != g["id"] or not len(sg):
                continue
            d = _punkt_strecke(np.array([bt["x"], bt["y"], bt["z"] or 0.0]), sg).min()
            if d <= NAH_BAUTEIL_BEREICH or bt["id"] == b["id"]:
                im_bereich.append(bt["id"])
        zeilen.append({
            "geschoss_id": g["id"], "kurz": g["kurz"], "name": g["name"],
            "teile": int((im & flaeche).sum()), "unsicher": int((im & unsicher).sum()),
            "aks": int((im & per_aks & ~flaeche).sum()), "laenge_m": round(float(laenge[knoten].sum()), 1),
            "raeume": [{"nummer": rr[j]["nummer"], "name": rr[j]["name"]} for j, _ in raum_zahl.most_common()],
            "bauteile": im_bereich,
        })
    return {
        "bauteil": {"id": b["id"], "kennung": b["kennung"], "geschoss_id": b["geschoss_id"]},
        "medium": med, "medium_name": i["medien"][med]["name"], "farbe": i["medien"][med]["farbe"],
        "medien": [{"medium": m, "name": i["medien"][m]["name"]} for m in medien_moeglich],
        "richtung": richtung, "anlage": anlage,
        "summe": {"teile": int(flaeche.sum()), "verbunden": int(sicher.sum()), "unsicher": int(unsicher.sum()),
                  "aks": int((per_aks & ~flaeche).sum()), "zulauf": int(zulauf.sum()),
                  "laenge_m": round(float(laenge[gesamt].sum()), 1)},
        "geschosse": zeilen, "geometrie": geometrie, "box": box, "hinweise": hinweise,
        "netz_erstellt": i.get("erstellt"),
    }
