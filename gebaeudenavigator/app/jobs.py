"""Plan-Konvertierung im Hintergrund und Aufbau der Ansichtsdatei.

Ablauf: Upload -> ``starte_konvertierung`` setzt Status ``neu`` (wartet) und startet
einen Thread. Der stellt sich in die Warteschlange (``auslastung.schwer`` – immer nur
eine schwere Arbeit zur Zeit), setzt dann ``laeuft`` und wartet auf den Worker-Prozess
(der GIL bleibt frei). Danach schreibt er das Ergebnis in die DB und baut die Ansicht.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import threading
from pathlib import Path

from . import auslastung, db
from .cad.geometrie_format import (
    Transformation, baue_ansicht, lade_meta, schreibe_ansicht, ursprung_vorschlag,
)
from .cad.layer_vorschlag import schlage_vor_tga
from .config import get_settings

log = logging.getLogger("gebaeudenavigator.jobs")

APP_ORDNER = Path(__file__).resolve().parent.parent
_laufend: set[int] = set()
_sperre = threading.Lock()


def plan_ordner(plan_id: int) -> Path:
    return get_settings().plan_ordner / str(plan_id)


def quelldatei(plan_id: int) -> Path | None:
    ordner = plan_ordner(plan_id)
    for p in ordner.glob("quelle.*"):
        return p
    return None


def setze_haengende_zurueck() -> int:
    """Beim Start: Jobs, die beim letzten Lauf nicht fertig wurden, als Fehler markieren."""
    text = "Unterbrochen (Neustart des Add-ons). Bitte erneut umwandeln."
    with db.verbindung() as conn:
        n = conn.execute("UPDATE plaene SET status='fehler', fehlertext=? WHERE status IN ('laeuft', 'neu')", (text,)).rowcount
        n += conn.execute("UPDATE legenden SET status='fehler', fehlertext=? WHERE status IN ('laeuft', 'neu')", (text,)).rowcount
        return n


# ---------------------------------------------------------------------------
# Legenden (DWG/DXF -> SVG, eigener Prozess wie die Pläne)
# ---------------------------------------------------------------------------

_legenden_laufend: set[int] = set()


def legenden_ordner(legende_id: int) -> Path:
    return get_settings().legenden_ordner / str(legende_id)


def starte_legende(legende_id: int, synchron: bool = False) -> None:
    with _sperre:
        if legende_id in _legenden_laufend:
            return
        _legenden_laufend.add(legende_id)
    with db.verbindung() as conn:
        conn.execute("UPDATE legenden SET status='neu', fehlertext=NULL WHERE id=?", (legende_id,))
    if synchron:
        _legende(legende_id)
    else:
        threading.Thread(target=auslastung.im_hintergrund, args=(_legende, legende_id), daemon=True,
                         name=f"legende-{legende_id}").start()


def _legende(legende_id: int) -> None:
    with auslastung.schwer("legende", legende_id, f"Legende {legende_id} umwandeln"):
        _legende_jetzt(legende_id)


def _legende_jetzt(legende_id: int) -> None:
    s = get_settings()
    ordner = legenden_ordner(legende_id)
    status, fehler, meta = "fehler", None, None
    try:
        with db.verbindung() as conn:
            n = conn.execute("UPDATE legenden SET status='laeuft' WHERE id=?", (legende_id,)).rowcount
        if not n:                       # gelöscht, während sie wartete
            return
        quelle = next(iter(ordner.glob("quelle.*")), None)
        if quelle is None:
            raise RuntimeError("Quelldatei fehlt.")
        (ordner / "legende.svg.gz").unlink(missing_ok=True)
        lauf = subprocess.run(
            [sys.executable, "-m", "app.cad.legende", str(quelle), str(ordner), s.dwg2dxf or ""],
            cwd=str(APP_ORDNER), capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=s.konvertierung_timeout,
        )
        zeilen = [z for z in (lauf.stdout or "").strip().splitlines() if z.startswith("{")]
        erg = json.loads(zeilen[-1]) if zeilen else {"ok": False, "fehler": "Umwandlung lieferte kein Ergebnis."}
        if erg.get("ok"):
            status, meta = "fertig", {k: erg.get(k) for k in ("breite", "hoehe", "bytes", "dauer_s")}
        else:
            fehler = erg.get("fehler") or "Unbekannter Fehler"
            if lauf.stderr:
                log.warning("Legende %s: %s", legende_id, lauf.stderr.strip()[-2000:])
    except subprocess.TimeoutExpired:
        fehler = f"Umwandlung nach {s.konvertierung_timeout} s abgebrochen."
    except Exception as ex:  # nie hängen lassen
        log.exception("Legende %s", legende_id)
        fehler = f"{type(ex).__name__}: {ex}"
    finally:
        with db.verbindung() as conn:
            conn.execute("UPDATE legenden SET status=?, fehlertext=?, meta=? WHERE id=?",
                         (status, fehler, json.dumps(meta) if meta else None, legende_id))
        with _sperre:
            _legenden_laufend.discard(legende_id)


def starte_konvertierung(plan_id: int, synchron: bool = False) -> None:
    with _sperre:
        if plan_id in _laufend:
            return
        _laufend.add(plan_id)
    with db.verbindung() as conn:
        conn.execute("UPDATE plaene SET status='neu', fehlertext=NULL WHERE id=?", (plan_id,))
    if synchron:
        _konvertiere(plan_id)
    else:
        threading.Thread(target=auslastung.im_hintergrund, args=(_konvertiere, plan_id), daemon=True,
                         name=f"plan-{plan_id}").start()


def _konvertiere(plan_id: int) -> None:
    try:
        with auslastung.schwer("plan", plan_id, f"Plan {plan_id} umwandeln"):
            _konvertiere_jetzt(plan_id)
    finally:
        with _sperre:
            _laufend.discard(plan_id)


def _konvertiere_jetzt(plan_id: int) -> None:
    s = get_settings()
    with db.verbindung() as conn:
        if not conn.execute("UPDATE plaene SET status='laeuft' WHERE id=?", (plan_id,)).rowcount:
            return                      # gelöscht, während er wartete
    try:
        quelle = quelldatei(plan_id)
        if quelle is None:
            raise RuntimeError("Quelldatei fehlt.")
        ausgabe = plan_ordner(plan_id)
        for alt in ("roh.npz", "meta.json", "texte.json", "aks.json", "netz.npz", "koten.json", "geraete.json"):
            (ausgabe / alt).unlink(missing_ok=True)
        lauf = subprocess.run(
            [sys.executable, "-m", "app.cad.worker", str(quelle), str(ausgabe), s.dwg2dxf or ""],
            cwd=str(APP_ORDNER), capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=s.konvertierung_timeout,
        )
        if lauf.stderr:
            log.warning("Worker Plan %s: %s", plan_id, lauf.stderr.strip()[-2000:])
        zeilen = [z for z in (lauf.stdout or "").strip().splitlines() if z.startswith("{")]
        ergebnis = json.loads(zeilen[-1]) if zeilen else {"ok": False, "fehler": "Worker lieferte kein Ergebnis."}
        if not ergebnis.get("ok"):
            _fehler(plan_id, ergebnis.get("fehler", "Unbekannter Fehler"))
            return
        meta = lade_meta(ausgabe)
        with db.verbindung() as conn:
            art = (conn.execute("SELECT art FROM plaene WHERE id=?", (plan_id,)).fetchone() or {"art": ""})["art"]
        if art.startswith("tga-"):
            # TGA-Plan: Leitungen farbig, Architektur-Hintergrund und Beschriftung aus
            for l in meta["layer"]:
                l["vorschlag"] = schlage_vor_tga(l["name"], l["anzahl"], l["dreiecke"] > 0, l.get("status"), art)
            (ausgabe / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        config = {l["name"]: l["vorschlag"] for l in meta["layer"]}
        with db.verbindung() as conn:
            conn.execute(
                "UPDATE plaene SET meta=?, layer_config=?, einheit_faktor=? WHERE id=?",
                (json.dumps(meta, ensure_ascii=False), json.dumps(config, ensure_ascii=False), meta["einheit_faktor"], plan_id),
            )
        # "fertig" erst zusammen mit Ansicht + Aktivierung (sonst sieht die Oberfläche
        # kurz einen fertigen Plan ohne Ansichtsdatei)
        aktualisiere_ansicht(plan_id, abschluss=True)
        if art == "deckenspiegel":
            from . import hoehen
            with db.verbindung() as conn:
                gid = conn.execute("SELECT geschoss_id FROM plaene WHERE id=?", (plan_id,)).fetchone()["geschoss_id"]
            hoehen.ansichten_neu(gid)
        if art.startswith("tga-"):
            # Leitungsnetz des Gebäudes neu berechnen – verzögert, weil oft mehrere Pläne kommen
            from . import netz
            with db.verbindung() as conn:
                gid = conn.execute(
                    "SELECT g.gebaeude_id FROM plaene p JOIN geschosse g ON g.id = p.geschoss_id WHERE p.id=?",
                    (plan_id,),
                ).fetchone()["gebaeude_id"]
            netz.plane_aufbau(gid)
    except subprocess.TimeoutExpired:
        _fehler(plan_id, f"Umwandlung nach {s.konvertierung_timeout} s abgebrochen (Plan zu groß?).")
    except Exception as ex:  # nie einen Job hängen lassen
        log.exception("Konvertierung Plan %s fehlgeschlagen", plan_id)
        _fehler(plan_id, f"{type(ex).__name__}: {ex}")


def _fehler(plan_id: int, text: str) -> None:
    with db.verbindung() as conn:
        conn.execute("UPDATE plaene SET status='fehler', fehlertext=? WHERE id=?", (text, plan_id))


def aktualisiere_ansicht(plan_id: int, abschluss: bool = False) -> str:
    """Baut die Ansichtsdatei aus Rohdaten + aktueller Konfiguration neu.

    Legt beim ersten Plan eines Gebäudes dessen Ursprung fest und übernimmt
    Raumstempel und Türnummern in ``raeume``/``tueren`` (wenn der Plan aktiv ist).
    ``abschluss=True``: Aufruf am Ende der Umwandlung – setzt den Status auf "fertig".
    """
    erwartet = "laeuft" if abschluss else "fertig"
    with db.verbindung() as conn:
        plan = conn.execute(
            "SELECT p.*, g.gebaeude_id FROM plaene p JOIN geschosse g ON g.id = p.geschoss_id WHERE p.id=?",
            (plan_id,),
        ).fetchone()
        if plan is None or plan["status"] != erwartet:
            raise ValueError("Plan ist nicht umgewandelt.")
        geb = conn.execute("SELECT * FROM gebaeude WHERE id=?", (plan["gebaeude_id"],)).fetchone()
    ordner = plan_ordner(plan_id)
    meta = lade_meta(ordner)
    t = Transformation(
        faktor=plan["einheit_faktor"] or meta["einheit_faktor"],
        drehung_grad=plan["drehung_grad"], versatz_x=plan["versatz_x"], versatz_y=plan["versatz_y"],
    )
    ox, oy = geb["origin_x"], geb["origin_y"]
    if ox is None or oy is None:
        ox, oy = ursprung_vorschlag(meta, t)
        with db.verbindung() as conn:
            conn.execute(
                "UPDATE gebaeude SET origin_x=?, origin_y=? WHERE id=? AND origin_x IS NULL",
                (ox, oy, geb["id"]),
            )
            row = conn.execute("SELECT origin_x, origin_y FROM gebaeude WHERE id=?", (geb["id"],)).fetchone()
            ox, oy = row["origin_x"], row["origin_y"]
    t = Transformation(t.faktor, t.drehung_grad, t.versatz_x, t.versatz_y, ox, oy)
    config = json.loads(plan["layer_config"] or "{}")
    decke = None
    if plan["art"].startswith("tga-"):
        from . import hoehen        # Plan-Ebenen an der Decke: Höhe aus den Deckenspiegeln des Geschosses
        with db.verbindung() as conn:
            decke = hoehen.decken_feld(conn, plan["gebaeude_id"], plan["geschoss_id"])
    daten, header = baue_ansicht(ordner, meta, config, t, decke)
    h = schreibe_ansicht(ordner, daten)
    with db.verbindung() as conn:
        conn.execute("UPDATE plaene SET ansicht_hash=? WHERE id=?", (h, plan_id))
        if abschluss:
            conn.execute("UPDATE plaene SET status='fertig', fehlertext=NULL WHERE id=?", (plan_id,))
        hat_aktiven = conn.execute(
            "SELECT 1 FROM plaene WHERE geschoss_id=? AND art=? AND aktiv=1 AND id<>?",
            (plan["geschoss_id"], plan["art"], plan_id),
        ).fetchone()
        # Deckenspiegel: alle zählen (EPH-OG08 hat zwei), daher immer aktiv
        if not plan["aktiv"] and (not hat_aktiven or plan["art"] == "deckenspiegel"):
            conn.execute("UPDATE plaene SET aktiv=1 WHERE id=?", (plan_id,))
            aktiv = True
        else:
            aktiv = bool(plan["aktiv"])
        if plan["art"].startswith("tga-"):
            from . import geraete      # Elektrogeräte (Plan-Objekte) – nur der aktive Plan je Art
            rollen = {l["name"]: config.get(l["name"], l["vorschlag"]) for l in meta["layer"]}
            geraete.plan_uebernehmen(conn, plan_id, plan["geschoss_id"], ordner, t, decke, aktiv, rollen)
        if aktiv and plan["art"] == "architektur":
            conn.execute("DELETE FROM raeume WHERE geschoss_id=?", (plan["geschoss_id"],))
            conn.executemany(
                "INSERT INTO raeume (geschoss_id, nummer, name, flaeche, x, y) VALUES (?, ?, ?, ?, ?, ?)",
                [(plan["geschoss_id"], r["nummer"], r["name"], r.get("flaeche"), r["x"], r["y"]) for r in header["raeume"]],
            )
            conn.execute("DELETE FROM tueren WHERE geschoss_id=?", (plan["geschoss_id"],))
            conn.executemany(
                "INSERT INTO tueren (geschoss_id, nummer, x, y) VALUES (?, ?, ?, ?)",
                [(plan["geschoss_id"], d["nummer"], d["x"], d["y"]) for d in header["tueren"]],
            )
    return h
