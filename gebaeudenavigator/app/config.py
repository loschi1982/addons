"""Konfiguration des Add-ons.

Im HA-Betrieb liest ``run.sh`` die Add-on-Optionen aus ``/data/options.json``
und reicht sie als Umgebungsvariablen weiter. Für die lokale Entwicklung können
die Variablen direkt gesetzt werden (siehe CLAUDE.md, „Lokaler Dev-Run“).
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import FrozenSet, Optional


@dataclass(frozen=True)
class Settings:
    """Laufzeit-Einstellungen."""

    daten_ordner: Path              # persistentes Verzeichnis (/data)
    bearbeiter: FrozenSet[str]      # HA-Benutzernamen mit Schreibrecht; leer = alle
    vertraute_ips: FrozenSet[str]   # Absender, die Anfragen stellen dürfen (Ingress-Gateway)
    dev_modus: bool                 # lokale Entwicklung: keine IP-Prüfung, Dev-Benutzer
    dev_benutzer: str
    qr_basis_url: str               # Ziel-URL der QR-Codes (leer = aus dem Browser ermitteln)
    dwg2dxf: Optional[str]          # Pfad zum LibreDWG-Konverter, None = nicht verfügbar
    konvertierung_timeout: int      # Sekunden je Plan
    em_url: str = ""                # Energiemanager (leer = keine Anbindung)
    em_benutzer: str = ""
    em_passwort: str = field(default="", repr=False)   # nie ausgeben

    @property
    def db_pfad(self) -> Path:
        return self.daten_ordner / "gebaeudenavigator.db"

    @property
    def plan_ordner(self) -> Path:
        return self.daten_ordner / "plaene"

    @property
    def anhang_ordner(self) -> Path:
        return self.daten_ordner / "anhaenge"

    @property
    def backup_ordner(self) -> Path:
        return self.daten_ordner / "backup"

    @property
    def legenden_ordner(self) -> Path:
        return self.daten_ordner / "legenden"


def _liste(wert: str) -> FrozenSet[str]:
    return frozenset(t.strip().lower() for t in wert.split(",") if t.strip())


def _wahr(wert: str) -> bool:
    return wert.strip().lower() in ("1", "true", "yes", "on", "ja")


def _finde_dwg2dxf() -> Optional[str]:
    pfad = os.environ.get("GN_DWG2DXF", "").strip()
    if pfad:
        return pfad if Path(pfad).exists() else None
    return shutil.which("dwg2dxf")


def get_settings() -> Settings:
    """Liest die Einstellungen frisch aus der Umgebung (Tests ändern sie per monkeypatch)."""
    return Settings(
        daten_ordner=Path(os.environ.get("GN_DATEN", "/data")),
        bearbeiter=_liste(os.environ.get("GN_BEARBEITER", "")),
        vertraute_ips=_liste(os.environ.get("GN_VERTRAUTE_IPS", "172.30.32.2")),
        dev_modus=_wahr(os.environ.get("GN_DEV", "")),
        dev_benutzer=os.environ.get("GN_DEV_BENUTZER", "entwickler"),
        qr_basis_url=os.environ.get("GN_QR_BASIS_URL", "").strip().rstrip("/"),
        dwg2dxf=_finde_dwg2dxf(),
        # EPH-Heizung OG07: 18 000 Rohrstücke, lokal ~3 min, auf HA ein Mehrfaches
        konvertierung_timeout=int(os.environ.get("GN_KONV_TIMEOUT", "1800")),
        em_url=os.environ.get("GN_EM_URL", "").strip().rstrip("/"),
        em_benutzer=os.environ.get("GN_EM_BENUTZER", "").strip(),
        em_passwort=os.environ.get("GN_EM_PASSWORT", ""),
    )
