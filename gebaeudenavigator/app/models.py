"""Pydantic-Schemas der Eingaben (Ausgaben sind schlichte dicts)."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from . import gewerke

BauteilStatus = Literal["in_betrieb", "ausser_betrieb"]
VerknuepfungsArt = Literal["versorgt", "gehoert_zu", "siehe_auch",
                           # Zusammenhänge (``zusammenhaenge.ARTEN``)
                           "regelt", "ueberwacht", "schaltet_ab", "verstellt", "begrenzt", "misst", "gruppe"]
Rolle = Literal["wand", "linie", "detail", "aus", "leitung"]

_KENNUNG_ZEICHEN = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_./+")


def _gewerk_pruefen(v: Optional[str]) -> Optional[str]:
    """Gewerk-Schlüssel (``gewerke.py``); alte Kürzel wie „HLS“ werden umgeschrieben, leer = keins."""
    if v is None or not v.strip():
        return v if v is None else ""
    g = gewerke.normalisiere(v)
    if not g:
        raise ValueError(f"Unbekanntes Gewerk „{v.strip()[:20]}“.")
    return g


class _MitGewerk(BaseModel):
    @field_validator("gewerk", check_fields=False)
    @classmethod
    def _gewerk(cls, v):
        return _gewerk_pruefen(v)


def _kennung_pruefen(v: Optional[str]) -> Optional[str]:
    if v is None:
        return None
    v = v.strip().upper()
    if not v:
        return None
    if len(v) > 40 or not set(v) <= _KENNUNG_ZEICHEN:
        raise ValueError("Kennung: nur Buchstaben, Ziffern und - _ . / + (max. 40 Zeichen)")
    return v


class GebaeudeNeu(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kurz: str = Field(min_length=1, max_length=6, pattern=r"^[A-Za-z0-9]+$")


class GebaeudeAenderung(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    kurz: Optional[str] = Field(default=None, min_length=1, max_length=6, pattern=r"^[A-Za-z0-9]+$")


class GeschossNeu(BaseModel):
    gebaeude_id: int
    name: str = Field(min_length=1, max_length=60)
    kurz: str = Field(min_length=1, max_length=10)
    sortierung: int = 0
    hoehe_m: float = Field(default=0.0, ge=-50, le=200)
    geschosshoehe_m: float = Field(default=3.5, gt=0.5, le=40)
    auf_dach: bool = False


class GeschossAenderung(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=60)
    kurz: Optional[str] = Field(default=None, min_length=1, max_length=10)
    sortierung: Optional[int] = None
    hoehe_m: Optional[float] = Field(default=None, ge=-50, le=200)
    geschosshoehe_m: Optional[float] = Field(default=None, gt=0.5, le=40)
    #: Plan-Ebenen, Geräte und Bauteile liegen auf der Dachfläche der Außenhaut (``huelle.py``)
    auf_dach: Optional[bool] = None


class PlanAenderung(BaseModel):
    layer_config: Optional[dict[str, Rolle]] = None
    einheit_faktor: Optional[float] = Field(default=None, gt=0, le=1000)
    versatz_x: Optional[float] = Field(default=None, ge=-1e7, le=1e7)
    versatz_y: Optional[float] = Field(default=None, ge=-1e7, le=1e7)
    drehung_grad: Optional[float] = Field(default=None, ge=-360, le=360)
    aktiv: Optional[bool] = None


class TypNeu(_MitGewerk):
    name: str = Field(min_length=1, max_length=60)
    gewerk: str = Field(default="", max_length=20)
    symbol: str = Field(default="?", min_length=1, max_length=4)
    farbe: str = Field(default="#5f6368", pattern=r"^#[0-9a-fA-F]{6}$")
    felder: list[str] = Field(default_factory=list, max_length=20)
    #: Leuchten, Melder …: bekommen die Deckenhöhe aus den Deckenspiegeln
    an_decke: bool = False

    @field_validator("felder")
    @classmethod
    def _felder(cls, v: list[str]) -> list[str]:
        return [f.strip()[:40] for f in v if f.strip()]


class TypAenderung(_MitGewerk):
    name: Optional[str] = Field(default=None, min_length=1, max_length=60)
    gewerk: Optional[str] = Field(default=None, max_length=20)
    symbol: Optional[str] = Field(default=None, min_length=1, max_length=4)
    farbe: Optional[str] = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    felder: Optional[list[str]] = Field(default=None, max_length=20)
    an_decke: Optional[bool] = None

    @field_validator("felder")
    @classmethod
    def _felder(cls, v):
        return None if v is None else [f.strip()[:40] for f in v if f.strip()]


class AnlageNeu(_MitGewerk):
    gebaeude_id: int
    name: str = Field(min_length=1, max_length=80)
    gewerk: str = Field(default="", max_length=20)
    farbe: str = Field(default="#1f6fb4", pattern=r"^#[0-9a-fA-F]{6}$")
    beschreibung: str = Field(default="", max_length=2000)
    eltern_id: Optional[int] = None          # Teilanlage von …; leer = oberste Ebene


class AnlageAenderung(_MitGewerk):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    gewerk: Optional[str] = Field(default=None, max_length=20)
    farbe: Optional[str] = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    beschreibung: Optional[str] = Field(default=None, max_length=2000)
    eltern_id: Optional[int] = None          # unter diese Anlage hängen
    oberste_ebene: bool = False              # aus der übergeordneten Anlage lösen


class AnlagenName(BaseModel):
    anlage_id: int
    name: str = Field(min_length=1, max_length=80)
    alt: str = Field(max_length=80)          # bisheriger Name; inzwischen geändert → übersprungen


class AnlagenNamen(BaseModel):
    gebaeude_id: int
    namen: list[AnlagenName] = Field(min_length=1, max_length=2000)


class AnlageVerschieben(BaseModel):
    richtung: Literal[-1, 1]                 # -1 = nach oben, 1 = nach unten (innerhalb der Ebene)


class _BauteilFelder(BaseModel):
    @field_validator("felder", check_fields=False)
    @classmethod
    def _felder(cls, v):
        if v is None:
            return None
        if len(v) > 30:
            raise ValueError("zu viele Felder")
        return {str(k)[:40]: str(w)[:200] for k, w in v.items()}


class BauteilNeu(_BauteilFelder, _MitGewerk):
    kennung: Optional[str] = None
    name: str = Field(min_length=1, max_length=120)
    typ_id: int
    anlage_id: Optional[int] = None
    geschoss_id: int
    x: float = Field(ge=-10000, le=10000)
    y: float = Field(ge=-10000, le=10000)
    z: float = Field(default=1.0, ge=-10, le=100)
    raum: str = Field(default="", max_length=80)
    zugang: str = Field(min_length=1, max_length=1000)
    beschreibung: str = Field(default="", max_length=5000)
    status: BauteilStatus = "in_betrieb"
    felder: dict[str, str] = Field(default_factory=dict)
    gewerk: str = Field(default="", max_length=20)   # leer = automatisch

    @field_validator("kennung")
    @classmethod
    def _kennung(cls, v: Optional[str]) -> Optional[str]:
        return _kennung_pruefen(v)


class BauteilAenderung(_BauteilFelder, _MitGewerk):
    version: int
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    typ_id: Optional[int] = None
    anlage_id: Optional[int] = None
    anlage_entfernen: bool = False
    geschoss_id: Optional[int] = None
    x: Optional[float] = Field(default=None, ge=-10000, le=10000)
    y: Optional[float] = Field(default=None, ge=-10000, le=10000)
    z: Optional[float] = Field(default=None, ge=-10, le=100)
    raum: Optional[str] = Field(default=None, max_length=80)
    zugang: Optional[str] = Field(default=None, min_length=1, max_length=1000)
    beschreibung: Optional[str] = Field(default=None, max_length=5000)
    status: Optional[BauteilStatus] = None
    felder: Optional[dict[str, str]] = None
    gewerk: Optional[str] = Field(default=None, max_length=20)   # "" = wieder automatisch


class VerknuepfungNeu(BaseModel):
    von_id: int
    zu_id: int
    art: VerknuepfungsArt = "versorgt"
    notiz: str = Field(default="", max_length=500)


class VorratAnfrage(BaseModel):
    gebaeude_id: int
    anzahl: int = Field(ge=1, le=500)


class HoehenUebernahme(BaseModel):
    gebaeude_id: int
    #: None = alle Geschosse mit Vorschlag
    geschoss_ids: Optional[list[int]] = Field(default=None, max_length=500)


class GebaeudeAuswahl(BaseModel):
    gebaeude_id: int


class AksImport(BaseModel):
    gebaeude_id: int
    #: Produkte der Armaturen ohne AKS, die übernommen werden; None = Vorschlag
    produkte: Optional[list[str]] = Field(default=None, max_length=500)
