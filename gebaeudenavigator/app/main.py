"""FastAPI-App des Gebäudenavigators.

- Nur Anfragen vom Ingress-Gateway (siehe ``auth.py``).
- Frontend unter ``/``: ``<base href>`` + Konfiguration werden passend zum
  Ingress-Pfad eingesetzt; statische Dateien liegen versioniert unter
  ``/static/<version>/`` (Cache-Busting auch für nachgeladene ES-Module).
- Sicherheits-Header: Das Add-on läuft im selben Ursprung wie HA. Eine
  Skript-Lücke könnte das HA-Token lesen – daher CSP mit Nonce, ``nosniff`` und
  im Frontend nie Nutzerdaten per ``innerHTML``.
"""

from __future__ import annotations

import html
import json
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, anlagennetz, db, fluss, jobs, sicherung
from .auth import SCHREIBEND, absender_erlaubt, ermittle_benutzer
from .config import get_settings
from .routers import aks, anlagennamen, bauteile, em, etiketten, geraete, hoehen, huelle, legenden, netz, plaene, sicherung as sicherung_api, stamm, system, szene

STATIC_DIR = Path(__file__).parent / "static"
log = logging.getLogger("gebaeudenavigator")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    version = db.init_db()
    zurueck = jobs.setze_haengende_zurueck()
    s = get_settings()
    log.info("Gebäudenavigator %s, Schema v%s, DWG-Konverter: %s, unterbrochene Jobs: %s",
             __version__, version, s.dwg2dxf or "nicht vorhanden", zurueck)
    if db.vorher and db.vorher < 7 <= version:
        fluss.plane_gewerke()       # bestehende DB: Gewerke aus dem Netz einmal nachtragen (v6, Kälte v7)
    fluss.plane_regelstand()        # Update mit neuen Ableitungsregeln: Verknüpfungen einmal neu ableiten
    anlagennetz.plane_vorrechnen()  # Fließrichtung + Anlagen im Voraus (sonst wartet der erste Aufruf ~1 min)
    sicherung.plane_nachts()        # Kopie der Datenbank jede Nacht (die letzten 7 bleiben)
    yield


app = FastAPI(title="Gebäudenavigator", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)


def _csp(nonce: str) -> str:
    return (
        "default-src 'self'; "
        f"script-src 'self' 'nonce-{nonce}'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; "
        "media-src 'self' blob:; "
        "connect-src 'self'; "
        "worker-src 'self' blob:; "
        "object-src 'none'; base-uri 'self'; form-action 'self'"
    )


@app.middleware("http")
async def schutz(request: Request, call_next):
    s = get_settings()
    if not absender_erlaubt(request, s):
        return JSONResponse(status_code=403, content={"detail": "Nur über Home Assistant erreichbar."})
    b = ermittle_benutzer(request, s)
    request.state.benutzer = b
    request.state.nonce = secrets.token_urlsafe(16)
    if request.method in SCHREIBEND and request.url.path.startswith("/api/") and not b.darf_bearbeiten:
        return JSONResponse(status_code=403, content={"detail": "Keine Berechtigung zum Bearbeiten."})
    antwort = await call_next(request)
    antwort.headers["X-Content-Type-Options"] = "nosniff"
    antwort.headers["Referrer-Policy"] = "same-origin"
    if antwort.headers.get("content-type", "").startswith("text/html"):
        antwort.headers["Content-Security-Policy"] = _csp(request.state.nonce)
    return antwort


for r in (system.router, stamm.router, plaene.router, legenden.router, bauteile.router, szene.router,
          etiketten.router, aks.router, netz.router, em.router, hoehen.router, geraete.router, huelle.router, anlagennamen.router,
          sicherung_api.router):
    app.include_router(r)


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    """Frontend, ingress-tauglich aufbereitet."""
    ingress = request.headers.get("X-Ingress-Path", "").rstrip("/")
    nonce = request.state.nonce
    statisch = f"static/{__version__}"
    konfig = json.dumps({"apiBase": ingress, "version": __version__, "statisch": statisch})
    seite = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    seite = (
        seite.replace("{{BASE}}", html.escape(ingress) + "/")
        .replace("{{NONCE}}", nonce)
        .replace("{{STATIC}}", statisch)
        .replace("{{KONFIG}}", konfig.replace("<", "\\u003c"))
    )
    return HTMLResponse(seite, headers={"Cache-Control": "no-store"})


app.mount(f"/static/{__version__}", StaticFiles(directory=str(STATIC_DIR)), name="static")
