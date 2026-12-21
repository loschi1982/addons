"""Info und Diagnose (Ingress-Header, Versionen, Upload-Test)."""

from __future__ import annotations

import platform
import shutil
import subprocess

from fastapi import APIRouter, Depends, Request, UploadFile, File

from .. import __version__, auslastung, db
from ..auth import Benutzer, bearbeiter, benutzer
from ..config import get_settings

router = APIRouter(prefix="/api")


def _dwg2dxf_version(pfad: str | None) -> str | None:
    if not pfad:
        return None
    try:
        lauf = subprocess.run([pfad, "--version"], capture_output=True, text=True, timeout=10)
        return (lauf.stdout or lauf.stderr).strip().splitlines()[0][:80]
    except Exception:
        return "vorhanden (Version unbekannt)"


@router.get("/info")
def info(b: Benutzer = Depends(benutzer)):
    s = get_settings()
    return {
        "version": __version__,
        "benutzer": {"id": b.id, "name": b.name, "anzeige": b.anzeige},
        "darf_bearbeiten": b.darf_bearbeiten,
        "dwg_verfuegbar": bool(s.dwg2dxf),
        "qr_basis_url": s.qr_basis_url,
        "dev_modus": s.dev_modus,
        "em_konfiguriert": bool(s.em_url and s.em_benutzer and s.em_passwort),
    }


@router.get("/diagnose")
def diagnose(request: Request, b: Benutzer = Depends(benutzer)):
    s = get_settings()
    import ezdxf
    import numpy

    with db.verbindung() as conn:
        schema = conn.execute("PRAGMA user_version").fetchone()[0]
        zahlen = {
            t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("gebaeude", "geschosse", "plaene", "bauteile", "verknuepfungen", "anhaenge", "raeume", "vorrat")
        }
    frei = shutil.disk_usage(s.daten_ordner).free
    kopf = {k: v for k, v in request.headers.items() if k.lower().startswith(("x-ingress", "x-remote-user", "user-agent"))}
    return {
        "version": __version__,
        "benutzer": {"id": b.id, "name": b.name, "anzeige": b.anzeige, "darf_bearbeiten": b.darf_bearbeiten},
        "bearbeiter_option": sorted(s.bearbeiter),
        "anfrage": {"absender": request.client.host if request.client else None, "header": kopf},
        "software": {
            "python": platform.python_version(),
            "ezdxf": ezdxf.__version__,
            "numpy": numpy.__version__,
            "dwg2dxf": _dwg2dxf_version(s.dwg2dxf),
        },
        "datenbank": {"schema": schema, **zahlen},
        "speicher_frei_mb": round(frei / 1e6),
        "maschine": auslastung.maschine(),
    }


@router.get("/diagnose/auslastung")
def diagnose_auslastung(_: Benutzer = Depends(benutzer)):
    """Kerne, Arbeitsspeicher, Warteschlange und belegter Platz je Datenart (für die Verwaltung)."""
    return {**auslastung.maschine(), "daten": auslastung.datengroessen(get_settings().daten_ordner)}


@router.post("/diagnose/upload")
async def diagnose_upload(datei: UploadFile = File(...), _: Benutzer = Depends(bearbeiter)):
    """Misst, wie groß ein Upload durch den Ingress-Proxy durchkommt (Datei wird verworfen)."""
    groesse = 0
    while chunk := await datei.read(1024 * 1024):
        groesse += len(chunk)
    return {"empfangen_bytes": groesse}
