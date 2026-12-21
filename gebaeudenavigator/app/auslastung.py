"""Auslastung: schwere Arbeiten nacheinander und mit niedriger Priorität, Kennzahlen für die Diagnose.

Das Add-on teilt sich die VM mit Home Assistant (EPH 2026-12: 2 Kerne, 6 GB). Teuer sind seltene Schritte:
DWG umwandeln (Unterprozess, bis ~1,1 GB, Minuten je Plan), Leitungsnetz bauen (Unterprozess, Minuten),
Verknüpfungen ableiten und Anlagen zuordnen (im Hauptprozess, nach einem Neustart rund eine Minute). Vorher
startete jeder Upload sofort seinen eigenen Worker – ein ganzer Plansatz auf einmal hätte den Arbeitsspeicher
von HA aufgebraucht.

- ``schwer(art, schluessel, name)``: **eine** Warteschlange (der Reihe nach) für die Arbeiten im Hintergrund,
  immer nur eine zur Zeit. Vor dem Start wird gewartet, bis genug Arbeitsspeicher frei ist (höchstens
  ``MAX_SPEICHER_WARTEN_S``, danach mit Warnung trotzdem). Anfragen aus dem Browser (Karte, Bereich dahinter,
  „Jetzt ableiten“ …) rechnen weiter sofort – dort wartet jemand.
- ``als_hintergrund()``: im Unterprozess als Erstes – niedrigere Priorität und bei Speichernot das erste Opfer
  des Kernels statt HA. Vererbt sich auf dwg2dxf.
- ``niedriger_thread()``: nur in **eigenen** Hintergrund-Threads, nie in einem Thread aus dem Pool von uvicorn
  (der wird wiederverwendet, und ohne Rechte lässt sich die Priorität nicht wieder anheben).
"""

from __future__ import annotations

import logging
import os
import shutil
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("gebaeudenavigator.auslastung")

NICE = 10                     # Priorität der Hintergrundarbeit (0 = normal, 19 = niedrigste)
OOM_ADJ = 800                 # Unterprozesse: bei Speichernot zuerst beenden (−1000 … 1000)
MIN_FREI_MB = 1500            # Unterprozesse (Worker bis ~1,1 GB) erst ab so viel freiem Arbeitsspeicher
MIN_FREI_KLEIN_MB = 500       # Arbeit im Hauptprozess (Ableiten, Zuordnen: einige 100 MB)
MAX_SPEICHER_WARTEN_S = 1200  # danach mit Warnung trotzdem (sonst stünde die Warteschlange für immer)
SPEICHER_PRUEFEN_S = 10.0
_LINUX = sys.platform.startswith("linux")


@dataclass
class Auftrag:
    art: str
    schluessel: object
    name: str
    seit: float
    start: float | None = None
    thread: int = field(default_factory=threading.get_ident)
    wartet_auf_speicher: bool = False


_bed = threading.Condition()
_wartend: list[Auftrag] = []
_aktiv: Auftrag | None = None


@contextmanager
def schwer(art: str, schluessel: object, name: str = "", min_frei_mb: int = MIN_FREI_MB):
    """Eine Arbeit der Warteschlange: wartet, bis sie dran ist (und genug Speicher frei ist), und gibt den Platz
    danach frei. Im selben Thread geschachtelt läuft die innere sofort (sonst wartete sie auf sich selbst)."""
    global _aktiv
    ich = threading.get_ident()
    with _bed:
        if _aktiv is not None and _aktiv.thread == ich:
            innen = _aktiv
        else:
            innen = None
            a = Auftrag(art, schluessel, name or f"{art} {schluessel}", time.time())
            _wartend.append(a)
    if innen is not None:
        yield innen
        return
    try:
        with _bed:
            while _aktiv is not None or _wartend[0] is not a:
                _bed.wait()
            _wartend.pop(0)
            _aktiv = a
            a.start = time.time()
    except BaseException:
        with _bed:
            if a in _wartend:
                _wartend.remove(a)
            _bed.notify_all()
        raise
    try:
        _warte_auf_speicher(a, min_frei_mb)
        yield a
    finally:
        with _bed:
            _aktiv = None
            _bed.notify_all()


def wartet_schon(art: str, schluessel: object) -> bool:
    """Steht dieselbe Arbeit schon (noch nicht begonnen) in der Warteschlange? Dann reicht die – sie liest beim
    Start den dann aktuellen Stand."""
    with _bed:
        return any(a.art == art and a.schluessel == schluessel for a in _wartend)


def vor(art: str, schluessel: object) -> int | None:
    """Wie viele Arbeiten vor dieser dran sind (die laufende mitgezählt); 0 = läuft; None = nicht in der
    Warteschlange."""
    with _bed:
        if _aktiv is not None and (_aktiv.art, _aktiv.schluessel) == (art, schluessel):
            return 0
        for i, a in enumerate(_wartend):
            if (a.art, a.schluessel) == (art, schluessel):
                return i + (1 if _aktiv is not None else 0)
    return None


def warteschlange() -> dict:
    jetzt = time.time()
    with _bed:
        aktiv, wartend = _aktiv, list(_wartend)

    def kurz(a: Auftrag) -> dict:
        return {"art": a.art, "name": a.name, "wartet_s": round((a.start or jetzt) - a.seit),
                "laeuft_s": round(jetzt - a.start) if a.start else None,
                "wartet_auf_speicher": a.wartet_auf_speicher}
    return {"aktiv": kurz(aktiv) if aktiv else None, "wartend": [kurz(a) for a in wartend]}


def _warte_auf_speicher(a: Auftrag, min_frei_mb: int) -> None:
    ende = time.monotonic() + MAX_SPEICHER_WARTEN_S
    try:
        while True:
            s = speicher()
            if s is None or s["frei_mb"] >= min_frei_mb:
                return
            if time.monotonic() >= ende:
                log.warning("%s startet trotz knappem Arbeitsspeicher (%s MB frei)", a.name, s["frei_mb"])
                return
            if not a.wartet_auf_speicher:
                log.info("%s wartet auf Arbeitsspeicher (%s MB frei, %s MB nötig)", a.name, s["frei_mb"], min_frei_mb)
                a.wartet_auf_speicher = True
            time.sleep(SPEICHER_PRUEFEN_S)
    finally:
        a.wartet_auf_speicher = False


# ---------------------------------------------------------------------------
# Priorität
# ---------------------------------------------------------------------------

def als_hintergrund() -> None:
    """Im Unterprozess als Erstes aufrufen (Worker, Netzaufbau, Legende)."""
    if not _LINUX:
        return
    try:
        os.setpriority(os.PRIO_PROCESS, 0, NICE)
    except OSError:
        pass
    try:
        Path("/proc/self/oom_score_adj").write_text(str(OOM_ADJ))
    except OSError:
        pass


def niedriger_thread() -> None:
    """Priorität des laufenden (eigenen!) Hintergrund-Threads senken – unter Linux gilt nice je Thread."""
    if not _LINUX:
        return
    try:
        os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), NICE)
    except OSError:
        pass


def im_hintergrund(ziel, *args) -> None:
    """Ziel eines eigenen Threads: erst die Priorität senken, dann arbeiten."""
    niedriger_thread()
    ziel(*args)


# ---------------------------------------------------------------------------
# Kennzahlen (Diagnose)
# ---------------------------------------------------------------------------

def speicher() -> dict | None:
    """Arbeitsspeicher der Maschine in MB aus /proc/meminfo (im Container: die der VM); None außerhalb Linux."""
    try:
        werte = {}
        for zeile in Path("/proc/meminfo").read_text().splitlines():
            k, _, v = zeile.partition(":")
            if k in ("MemTotal", "MemAvailable"):
                werte[k] = int(v.split()[0]) // 1024
        return {"gesamt_mb": werte["MemTotal"], "frei_mb": werte["MemAvailable"]}
    except (OSError, KeyError, ValueError, IndexError):
        return None


def prozess_mb() -> int | None:
    """Belegter Arbeitsspeicher des Add-on-Prozesses (ohne Unterprozesse)."""
    try:
        for zeile in Path("/proc/self/status").read_text().splitlines():
            if zeile.startswith("VmRSS:"):
                return int(zeile.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def maschine() -> dict:
    last = None
    if hasattr(os, "getloadavg"):
        try:
            last = [round(x, 2) for x in os.getloadavg()]
        except OSError:
            pass
    return {"kerne": os.cpu_count(), "last": last, "speicher": speicher(), "prozess_mb": prozess_mb(),
            "warteschlange": warteschlange()}


#: Art einer Datei unter /data – Reihenfolge der Anzeige. „neu erzeugbar“: kommt ohne Zutun wieder
#: (Ansichten beim Umwandeln, Netz per Neuberechnung), die Originale und die Datenbank nicht.
DATEI_ARTEN = (
    ("datenbank", "Datenbank"),
    ("originale", "Original-Pläne (DWG/DXF)"),
    ("rohdaten", "umgewandelte Pläne (Rohdaten, Netzteile)"),
    ("ansichten", "Plan-Ansichten"),
    ("plan_sonst", "Plan-Beiwerk (Texte, Kennzeichnungen …)"),
    ("netz", "Leitungsnetz (neu berechenbar)"),
    ("anhaenge", "Fotos und Anhänge"),
    ("legenden", "Legenden"),
    ("sicherungen", "Datenbank-Kopien (nachts, vor Updates)"),
    ("sonst", "Sonstiges"),
)


def _art(rel: Path) -> str:
    teile = rel.parts
    if not teile:
        return "sonst"
    kopf, name = teile[0], rel.name
    if len(teile) == 1 and name.startswith("gebaeudenavigator.db"):
        return "datenbank"
    if kopf == "plaene":
        if name.startswith("quelle."):
            return "originale"
        if name in ("roh.npz", "netz.npz"):
            return "rohdaten"
        if name.startswith("ansicht-"):
            return "ansichten"
        return "plan_sonst"
    return {"netz": "netz", "anhaenge": "anhaenge", "legenden": "legenden", "backup": "sicherungen"}.get(kopf, "sonst")


def datengroessen(ordner: Path) -> dict:
    """Belegter Platz unter dem Datenordner nach Art (MB, Dateien) und freier Platz der Platte."""
    summen = {k: [0, 0] for k, _ in DATEI_ARTEN}
    for wurzel, _, dateien in os.walk(ordner):
        for d in dateien:
            p = Path(wurzel) / d
            try:
                groesse = p.stat().st_size
            except OSError:
                continue
            s = summen[_art(p.relative_to(ordner))]
            s[0] += groesse
            s[1] += 1
    platte = shutil.disk_usage(ordner)
    gesamt = sum(v[0] for v in summen.values())
    return {
        "arten": [{"art": k, "name": n, "mb": round(summen[k][0] / 1e6, 1), "dateien": summen[k][1]}
                  for k, n in DATEI_ARTEN if summen[k][1]],
        "gesamt_mb": round(gesamt / 1e6, 1),
        "platte_gesamt_mb": round(platte.total / 1e6),
        "platte_frei_mb": round(platte.free / 1e6),
    }


__all__ = [
    "Auftrag", "DATEI_ARTEN", "als_hintergrund", "datengroessen", "im_hintergrund", "maschine", "niedriger_thread",
    "prozess_mb", "schwer", "speicher", "vor", "warteschlange", "wartet_schon",
]
