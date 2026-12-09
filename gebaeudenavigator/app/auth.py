"""Anmeldung über HA-Ingress.

Das Add-on ist nur über das Ingress-Gateway des Supervisors erreichbar
(Absender 172.30.32.2). Der Supervisor hängt die HA-Benutzerdaten als Header an:
``X-Remote-User-Id`` (immer), ``X-Remote-User-Name`` und
``X-Remote-User-Display-Name`` (wenn bekannt). Eine eigene Anmeldung gibt es
nicht – wer HA öffnen darf, darf lesen. Schreiben dürfen alle oder (Option
``bearbeiter``) nur die genannten HA-Benutzernamen.

Wichtig: uvicorn läuft ohne Proxy-Header-Auswertung, damit ``client.host`` die
echte Gegenstelle ist und nicht aus ``X-Forwarded-For`` stammt.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from fastapi import HTTPException, Request

from .config import Settings, get_settings

SCHREIBEND = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass(frozen=True)
class Benutzer:
    id: str
    name: str            # HA-Benutzername (leer, wenn unbekannt)
    anzeige: str         # Anzeigename
    darf_bearbeiten: bool

    @property
    def kurz(self) -> str:
        """Für Historie/„geändert von“."""
        return self.anzeige or self.name or self.id or "unbekannt"


def ermittle_benutzer(request: Request, s: Optional[Settings] = None) -> Benutzer:
    s = s or get_settings()
    if s.dev_modus and not request.headers.get("X-Remote-User-Id"):
        name = s.dev_benutzer
        return Benutzer(id="dev", name=name, anzeige=name, darf_bearbeiten=_darf(name, s))
    uid = request.headers.get("X-Remote-User-Id", "")
    name = request.headers.get("X-Remote-User-Name", "")
    anzeige = request.headers.get("X-Remote-User-Display-Name", "") or name
    return Benutzer(id=uid, name=name, anzeige=anzeige, darf_bearbeiten=_darf(name, s))


def _darf(name: str, s: Settings) -> bool:
    if not s.bearbeiter:
        return True
    return bool(name) and name.lower() in s.bearbeiter


def absender_erlaubt(request: Request, s: Settings) -> bool:
    if s.dev_modus:
        return True
    host = request.client.host if request.client else ""
    return host.lower() in s.vertraute_ips


def benutzer(request: Request) -> Benutzer:
    """FastAPI-Abhängigkeit: aktueller Benutzer (von der Middleware gesetzt)."""
    b = getattr(request.state, "benutzer", None)
    if b is None:
        b = ermittle_benutzer(request)
    return b


def bearbeiter(request: Request) -> Benutzer:
    """FastAPI-Abhängigkeit für schreibende Endpunkte."""
    b = benutzer(request)
    if not b.darf_bearbeiten:
        raise HTTPException(403, "Keine Berechtigung zum Bearbeiten (Add-on-Option „bearbeiter“).")
    return b
