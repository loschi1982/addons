"""Kopien der Datenbank: jede Nacht, von Hand, vor Migrationen und vor dem Zurücksetzen.

Sie liegen in ``/data/backup/``. Kopiert wird mit der Backup-API von SQLite (geht im laufenden Betrieb, auch
mit WAL), geprüft mit ``quick_check`` und erst danach unter dem richtigen Namen abgelegt – eine halbe Kopie
gibt es nie. Zurücksetzen spielt eine Kopie mit derselben API in die laufende Datenbank zurück: andere
Verbindungen sehen danach den alten Stand, ein Neustart ist nicht nötig. Pläne, Fotos und Legenden sind
Dateien und bleiben, wie sie sind (``zuruecksetzen`` meldet, was danach nicht mehr zusammenpasst).

Uhrzeit: der Container hat keine Zeitzonen-Daten → Ortszeit über die Sommerzeitregel aus ``lastgang``.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import auslastung, db, lastgang
from .config import get_settings

log = logging.getLogger(__name__)

#: behaltene Kopien je Art (die neuesten nach Änderungszeit)
BEHALTEN = {"nacht": 7, "hand": 3, "vor-migration": 3, "vor-ruecksetzen": 3}
NAME = re.compile(r"^(nacht|hand|vor-migration|vor-ruecksetzen)-[0-9A-Za-z._-]+\.db$")
NACHT_STUNDE = 3            # ab dieser Stunde (Ortszeit) ist die Kopie des Tages fällig
ERSTE_PRUEFUNG_S = 300.0    # nach dem Start (Vorrechnen und Abgleich zuerst)
PRUEFEN_S = 600.0
TMP_ALT_S = 3600.0          # liegengebliebene halbe Kopien (Absturz) nach so langer Zeit löschen
EINSTELLUNG = "sicherung:zurueckgesetzt"


class Konflikt(Exception):
    """Zurücksetzen gerade nicht möglich (andere Version, Arbeiten laufen)."""


def ordner() -> Path:
    return get_settings().backup_ordner


def ortszeit(utc: datetime | None = None) -> datetime:
    """Naive Ortszeit Europe/Berlin."""
    t = (utc or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(tzinfo=None)
    return t + timedelta(hours=lastgang.utc_versatz(t))


def kopiere(quelle: sqlite3.Connection, ziel: Path) -> None:
    """Ganze Datenbank nach ``ziel`` (eine Datei ohne -wal daneben), geprüft, erst dann unter dem Namen."""
    ziel.parent.mkdir(parents=True, exist_ok=True)
    tmp = ziel.with_name(ziel.name + ".tmp")
    tmp.unlink(missing_ok=True)
    try:
        dst = sqlite3.connect(tmp)
        try:
            quelle.backup(dst)
            dst.execute("PRAGMA journal_mode = DELETE")
            ergebnis = dst.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            dst.close()
        if ergebnis != "ok":
            raise RuntimeError(f"Kopie der Datenbank fehlerhaft: {ergebnis}")
        os.replace(tmp, ziel)
    finally:
        tmp.unlink(missing_ok=True)


def kopie(art: str, jetzt: datetime | None = None) -> Path:
    """Kopie der laufenden Datenbank anlegen (``hand``, ``vor-ruecksetzen``), danach aufräumen."""
    ort = ortszeit(jetzt)
    ziel = ordner() / (f"nacht-{ort:%Y-%m-%d}.db" if art == "nacht" else f"{art}-{ort:%Y%m%d-%H%M%S}.db")
    # zwei Kopien in derselben Sekunde: nie überschreiben – sonst schrieb „Zurücksetzen auf vor-ruecksetzen-X“ erst
    # den jetzigen Stand nach X und spielte dann genau diesen zurück (die Kopie davor war verloren)
    n = 2
    while art != "nacht" and ziel.exists():
        ziel = ziel.with_name(f"{art}-{ort:%Y%m%d-%H%M%S}-{n}.db")
        n += 1
    conn = db._verbinde()
    try:
        kopiere(conn, ziel)
    finally:
        conn.close()
    aufraeumen()
    return ziel


def aufraeumen() -> None:
    """Je Art nur die neuesten ``BEHALTEN`` Kopien, alte halbe Kopien weg."""
    o = ordner()
    if not o.is_dir():
        return
    je_art: dict[str, list[Path]] = {}
    for p in o.glob("*.db"):
        m = NAME.match(p.name)
        if m:
            je_art.setdefault(m.group(1), []).append(p)
    for art, dateien in je_art.items():
        dateien.sort(key=lambda f: f.stat().st_mtime)
        for alt in dateien[:-BEHALTEN[art]]:
            alt.unlink(missing_ok=True)
    grenze = time.time() - TMP_ALT_S
    for p in o.glob("*.db.tmp"):
        try:
            if p.stat().st_mtime < grenze:
                p.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Jede Nacht
# ---------------------------------------------------------------------------

def nacht_faellig(jetzt: datetime | None = None) -> Path | None:
    """Pfad der Kopie des Tages, wenn sie fällig ist (ab ``NACHT_STUNDE``, noch nicht da). War das Add-on
    nachts aus, kommt sie beim ersten Prüfen danach."""
    ort = ortszeit(jetzt)
    if ort.hour < NACHT_STUNDE:
        return None
    ziel = ordner() / f"nacht-{ort:%Y-%m-%d}.db"
    return None if ziel.exists() else ziel


def nachts(jetzt: datetime | None = None) -> Path | None:
    """Einmal prüfen und, wenn fällig, die Kopie des Tages anlegen."""
    if nacht_faellig(jetzt) is None:
        return None
    ziel = kopie("nacht", jetzt)
    log.info("Nächtliche Kopie der Datenbank: %s", ziel.name)
    return ziel


def plane_nachts() -> None:
    """Hintergrund-Thread: alle ``PRUEFEN_S`` prüfen (niedrige Priorität). Endet, wenn der Datenordner
    wechselt (Tests starten die App mit immer neuen Ordnern)."""
    daten = get_settings().daten_ordner

    def lauf():
        auslastung.niedriger_thread()
        time.sleep(ERSTE_PRUEFUNG_S)
        while get_settings().daten_ordner == daten:
            try:
                nachts()
            except Exception:
                log.exception("Nächtliche Kopie der Datenbank fehlgeschlagen")
            time.sleep(PRUEFEN_S)

    threading.Thread(target=lauf, name="nachtkopie", daemon=True).start()


# ---------------------------------------------------------------------------
# Liste und Zurücksetzen
# ---------------------------------------------------------------------------

def schema() -> int:
    conn = db._verbinde()
    try:
        return conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()


def _lese(pfad: Path) -> dict:
    """Schema, Bauteile und letzte Bauteil-Änderung einer Kopie (nur lesend, ändert die Datei nicht)."""
    try:
        conn = sqlite3.connect(f"{pfad.resolve().as_uri()}?mode=ro&immutable=1", uri=True)
    except sqlite3.Error:
        return {"schema": None, "bauteile": None, "stand": None}
    try:
        aus = {"schema": conn.execute("PRAGMA user_version").fetchone()[0], "bauteile": None, "stand": None}
        try:
            n, stand = conn.execute(
                "SELECT COUNT(*), MAX(geaendert_am) FROM bauteile WHERE status != 'entfernt'").fetchone()
            aus.update(bauteile=n, stand=stand)
        except sqlite3.Error:
            pass
        return aus
    except sqlite3.Error:
        return {"schema": None, "bauteile": None, "stand": None}
    finally:
        conn.close()


def pfad(name: str) -> Path:
    """Kopie nach Namen; ``FileNotFoundError`` bei unbekanntem oder unzulässigem Namen."""
    if Path(name).name != name or not NAME.match(name):
        raise FileNotFoundError(name)
    p = ordner() / name
    if not p.is_file():
        raise FileNotFoundError(name)
    return p


def liste() -> dict:
    jetzt = schema()
    kopien = []
    o = ordner()
    dateien = [p for p in o.glob("*.db") if NAME.match(p.name)] if o.is_dir() else []
    for p in sorted(dateien, key=lambda f: f.stat().st_mtime, reverse=True):
        st = p.stat()
        info = _lese(p)
        kopien.append({
            "name": p.name, "art": NAME.match(p.name).group(1),
            "zeit": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds"),
            "mb": round(st.st_size / 1e6, 1), **info,
            "zuruecksetzbar": info["schema"] == jetzt,
        })
    with db.verbindung() as conn:
        r = conn.execute("SELECT wert FROM einstellungen WHERE schluessel=?", (EINSTELLUNG,)).fetchone()
    return {"kopien": kopien, "schema": jetzt, "nacht_stunde": NACHT_STUNDE, "behalten": BEHALTEN,
            "zurueckgesetzt": json.loads(r["wert"]) if r else None}


def zuruecksetzen(name: str, benutzer: str) -> dict:
    """Datenbank auf den Stand der Kopie ``name`` zurücksetzen. Vorher wird der jetzige Stand kopiert
    (``vor-ruecksetzen-…``), damit sich das Zurücksetzen selbst rückgängig machen lässt."""
    from . import anlagennetz, fluss, jobs

    quelle = pfad(name)
    info = _lese(quelle)
    jetzt = schema()
    if info["schema"] != jetzt:
        raise Konflikt(f"Die Kopie stammt von einer anderen Version der Datenbank (Schema v{info['schema']}, "
                       f"jetzt v{jetzt}) und lässt sich nicht zurückspielen.")
    w = auslastung.warteschlange()
    if w["aktiv"] or w["wartend"]:
        raise Konflikt("Es laufen noch Arbeiten (Umwandeln, Leitungsnetz, Ableiten). Bitte warten, bis die "
                       "Warteschlange in der Diagnose leer ist.")
    with auslastung.schwer("ruecksetzen", 0, "Datenbank zurücksetzen", 0):
        vorher = kopie("vor-ruecksetzen")
        src = sqlite3.connect(f"{quelle.resolve().as_uri()}?mode=ro", uri=True)
        dst = db._verbinde()
        try:
            src.backup(dst)
        finally:
            src.close()
            dst.close()
        fluss.vergiss()
        anlagennetz.vergiss()
        erg = _nacharbeiten(jobs)
        erg.update(kopie=name, sicherung=vorher.name)
        with db.verbindung() as conn:
            conn.execute("INSERT OR REPLACE INTO einstellungen (schluessel, wert) VALUES (?, ?)", (EINSTELLUNG, json.dumps({
                "zeit": db.jetzt(), "benutzer": benutzer, "kopie": name, "stand": info["stand"], "sicherung": vorher.name,
            }, ensure_ascii=False)))
    log.info("Datenbank von %s auf %s zurückgesetzt (vorher: %s)", benutzer, name, vorher.name)
    fluss.plane_regelstand()                 # Kopie vor einem Update mit neuen Regeln → einmal neu ableiten
    anlagennetz.plane_vorrechnen(5.0)
    return erg


def _nacharbeiten(jobs) -> dict:
    """Was nach dem Zurücksetzen nicht mehr zu den Dateien passt: Umwandlungen, die in der Kopie liefen,
    und Pläne/Legenden, deren Ordner seitdem gelöscht wurde → Fehler mit Hinweis. Ordner ohne Eintrag (seitdem
    hochgeladen) bleiben liegen; ein neuer Plan mit derselben Nummer räumt seinen Ordner zuerst leer."""
    s = get_settings()
    unterbrochen = "Beim Zurücksetzen der Datenbank unterbrochen. Bitte erneut umwandeln."
    fehlt = "Dateien fehlen (nach der Kopie gelöscht). Bitte neu hochladen."
    erg = {"unterbrochen": 0, "plaene_ohne_dateien": 0, "legenden_ohne_dateien": 0,
           "ordner_ohne_eintrag": 0, "anhaenge_ohne_datei": 0}
    with db.verbindung() as conn:
        for tabelle, ordner_von, schluessel in (("plaene", jobs.plan_ordner, "plaene_ohne_dateien"),
                                                 ("legenden", jobs.legenden_ordner, "legenden_ohne_dateien")):
            erg["unterbrochen"] += conn.execute(
                f"UPDATE {tabelle} SET status='fehler', fehlertext=? WHERE status IN ('laeuft', 'neu')",
                (unterbrochen,)).rowcount
            ids = [r["id"] for r in conn.execute(f"SELECT id FROM {tabelle}")]
            # nur der ganze Ordner zählt (Löschen entfernt ihn): ohne Original, aber umgewandelt ist ein Plan noch nutzbar
            weg = [i for i in ids if not ordner_von(i).is_dir()]
            for i in weg:
                conn.execute(f"UPDATE {tabelle} SET status='fehler', fehlertext=? WHERE id=?", (fehlt, i))
            erg[schluessel] = len(weg)
            bekannt = {str(i) for i in ids}
            basis = s.plan_ordner if tabelle == "plaene" else s.legenden_ordner
            if basis.is_dir():
                erg["ordner_ohne_eintrag"] += sum(1 for p in basis.iterdir() if p.is_dir() and p.name.isdigit()
                                                  and p.name not in bekannt)
        erg["anhaenge_ohne_datei"] = sum(1 for r in conn.execute("SELECT datei FROM anhaenge")
                                         if not (s.anhang_ordner / r["datei"]).is_file())
    return erg
