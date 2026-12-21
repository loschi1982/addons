"""SQLite-Zugriff, Schema und Migrationen.

Eine Datei im persistenten Add-on-Verzeichnis (``/data``). Das Schema wird
über ``PRAGMA user_version`` versioniert: ``MIGRATIONEN[i]`` hebt die DB von
Version ``i`` auf ``i + 1``. Vor jeder Migration einer bestehenden DB wird eine
Kopie nach ``/data/backup/`` gelegt.

Nebenläufigkeit: WAL-Modus + ``busy_timeout``. Nur der Hauptprozess schreibt
(der CAD-Worker schreibt ausschließlich Dateien).
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from . import gewerke
from .config import get_settings

# Start-Bauteiltypen: (schluessel, name, gewerk, symbol, farbe, felder, sortierung)
_TYPEN = [
    ("schieber", "Schieber / Absperrarmatur", "HLS", "S", "#1f6fb4", '["Medium", "DN", "Normalstellung"]', 10),
    ("pumpe", "Pumpe", "HLS", "P", "#2a8a2a", '["Medium", "Hersteller/Typ"]', 20),
    ("uv", "Unterverteilung", "ELT", "UV", "#c62828", '["Einspeisung von", "Absicherung"]', 30),
    ("hv", "Hauptverteilung", "ELT", "HV", "#7f1d1d", '["Einspeisung von"]', 40),
    ("sicherung", "Sicherung / Schalter", "ELT", "F", "#b03a8c", '["Stromkreis", "Nennstrom"]', 50),
    ("zaehler", "Zähler", "MSR", "Z", "#6a3fa0", '["Medium", "Zählernummer"]', 60),
    ("bsk", "Brandschutzklappe", "RLT", "BSK", "#c25a00", '["Auslösung"]', 70),
    ("rlt", "RLT-Gerät", "RLT", "RLT", "#0f7c8c", '["Anlagennummer"]', 80),
    ("revision", "Revisionsöffnung", "BAU", "R", "#7a5232", "[]", 90),
    ("sonstiges", "Sonstiges", "", "?", "#5f6368", "[]", 100),
]

_V1 = """
CREATE TABLE gebaeude (
    id           INTEGER PRIMARY KEY,
    name         TEXT NOT NULL,
    kurz         TEXT NOT NULL UNIQUE,          -- Präfix der Kennungen, z. B. LH
    origin_x     REAL,                          -- Gebäude-Ursprung in m (Planeinheit * Faktor),
    origin_y     REAL,                          --   beim ersten Plan fixiert, danach nie ändern
    zaehler      INTEGER NOT NULL DEFAULT 0,    -- zuletzt vergebene Kennungsnummer
    erstellt_am  TEXT NOT NULL
);

CREATE TABLE geschosse (
    id               INTEGER PRIMARY KEY,
    gebaeude_id      INTEGER NOT NULL REFERENCES gebaeude(id),
    name             TEXT NOT NULL,
    kurz             TEXT NOT NULL,
    sortierung       INTEGER NOT NULL DEFAULT 0,   -- aufsteigend von unten nach oben
    hoehe_m          REAL NOT NULL DEFAULT 0,      -- Fußbodenhöhe (OKFF) über Bezug
    geschosshoehe_m  REAL NOT NULL DEFAULT 3.5,
    UNIQUE (gebaeude_id, kurz)
);

CREATE TABLE plaene (
    id               INTEGER PRIMARY KEY,
    geschoss_id      INTEGER NOT NULL REFERENCES geschosse(id),
    art              TEXT NOT NULL DEFAULT 'architektur',
    dateiname        TEXT NOT NULL,
    sha256           TEXT NOT NULL,
    aktiv            INTEGER NOT NULL DEFAULT 0,
    status           TEXT NOT NULL DEFAULT 'neu',  -- neu | laeuft | fertig | fehler
    fehlertext       TEXT,
    meta             TEXT,                         -- JSON vom Worker (Layer, Warnungen, Einheit, BBox)
    layer_config     TEXT,                         -- JSON {layer: rolle}
    einheit_faktor   REAL,                         -- Planeinheit -> Meter
    versatz_x        REAL NOT NULL DEFAULT 0,
    versatz_y        REAL NOT NULL DEFAULT 0,
    drehung_grad     REAL NOT NULL DEFAULT 0,
    ansicht_hash     TEXT,
    hochgeladen_von  TEXT,
    hochgeladen_am   TEXT NOT NULL
);

CREATE TABLE bauteiltypen (
    id          INTEGER PRIMARY KEY,
    schluessel  TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    gewerk      TEXT NOT NULL DEFAULT '',
    symbol      TEXT NOT NULL DEFAULT '?',
    farbe       TEXT NOT NULL DEFAULT '#5f6368',
    felder      TEXT NOT NULL DEFAULT '[]',        -- JSON-Liste typabhängiger Feldnamen
    sortierung  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE anlagen (
    id            INTEGER PRIMARY KEY,
    gebaeude_id   INTEGER NOT NULL REFERENCES gebaeude(id),
    name          TEXT NOT NULL,
    gewerk        TEXT NOT NULL DEFAULT '',
    farbe         TEXT NOT NULL DEFAULT '#1f6fb4',
    beschreibung  TEXT NOT NULL DEFAULT ''
);

CREATE TABLE bauteile (
    id             INTEGER PRIMARY KEY,
    gebaeude_id    INTEGER NOT NULL REFERENCES gebaeude(id),
    kennung        TEXT NOT NULL UNIQUE,
    name           TEXT NOT NULL,
    typ_id         INTEGER NOT NULL REFERENCES bauteiltypen(id),
    anlage_id      INTEGER REFERENCES anlagen(id),
    geschoss_id    INTEGER NOT NULL REFERENCES geschosse(id),
    x              REAL NOT NULL,                  -- Gebäudekoordinaten in m (relativ zum Ursprung)
    y              REAL NOT NULL,
    z              REAL NOT NULL DEFAULT 1.0,      -- Höhe über Fußboden in m
    raum           TEXT NOT NULL DEFAULT '',
    zugang         TEXT NOT NULL DEFAULT '',
    beschreibung   TEXT NOT NULL DEFAULT '',
    status         TEXT NOT NULL DEFAULT 'in_betrieb',  -- in_betrieb | ausser_betrieb | entfernt
    felder         TEXT NOT NULL DEFAULT '{}',
    version        INTEGER NOT NULL DEFAULT 1,
    erstellt_von   TEXT,
    erstellt_am    TEXT NOT NULL,
    geaendert_von  TEXT,
    geaendert_am   TEXT NOT NULL
);
CREATE INDEX ix_bauteile_geschoss ON bauteile(geschoss_id);

CREATE TABLE verknuepfungen (
    id           INTEGER PRIMARY KEY,
    von_id       INTEGER NOT NULL REFERENCES bauteile(id),
    zu_id        INTEGER NOT NULL REFERENCES bauteile(id),
    art          TEXT NOT NULL,                    -- versorgt | gehoert_zu | siehe_auch
    notiz        TEXT NOT NULL DEFAULT '',
    erstellt_von TEXT,
    erstellt_am  TEXT NOT NULL,
    UNIQUE (von_id, zu_id, art),
    CHECK (von_id <> zu_id)
);
CREATE INDEX ix_verkn_zu ON verknuepfungen(zu_id);

CREATE TABLE anhaenge (
    id           INTEGER PRIMARY KEY,
    bauteil_id   INTEGER NOT NULL REFERENCES bauteile(id),
    datei        TEXT NOT NULL,                    -- relativ zu /data/anhaenge
    mime         TEXT NOT NULL,
    groesse      INTEGER NOT NULL,
    titel        TEXT NOT NULL DEFAULT '',
    erstellt_von TEXT,
    erstellt_am  TEXT NOT NULL
);

CREATE TABLE raeume (
    id           INTEGER PRIMARY KEY,
    geschoss_id  INTEGER NOT NULL REFERENCES geschosse(id),
    nummer       TEXT NOT NULL,
    name         TEXT NOT NULL DEFAULT '',
    x            REAL NOT NULL,
    y            REAL NOT NULL
);
CREATE INDEX ix_raeume_geschoss ON raeume(geschoss_id);

CREATE TABLE historie (
    id          INTEGER PRIMARY KEY,
    bauteil_id  INTEGER NOT NULL,
    benutzer    TEXT,
    zeit        TEXT NOT NULL,
    aktion      TEXT NOT NULL,
    details     TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX ix_historie_bauteil ON historie(bauteil_id);

-- Vorgedruckte, noch nicht vergebene Etiketten
CREATE TABLE vorrat (
    kennung      TEXT PRIMARY KEY,
    gebaeude_id  INTEGER NOT NULL REFERENCES gebaeude(id),
    erstellt_von TEXT,
    erstellt_am  TEXT NOT NULL
);
"""


def _seed_v1() -> str:
    zeilen = [
        "INSERT OR IGNORE INTO gebaeude (name, kurz, erstellt_am) "
        f"VALUES ('Laeiszhalle', 'LH', '{jetzt()}');"
    ]
    for schluessel, name, gewerk, symbol, farbe, felder, sort in _TYPEN:
        zeilen.append(
            "INSERT OR IGNORE INTO bauteiltypen (schluessel, name, gewerk, symbol, farbe, felder, sortierung) "
            f"VALUES ('{schluessel}', '{name}', '{gewerk}', '{symbol}', '{farbe}', '{felder}', {sort});"
        )
    return "\n".join(zeilen)


#: v2: Türnummern aus dem Plan (wie Räume), Raumfläche, Bauteiltyp „Tür“
_V2 = """
CREATE TABLE tueren (
    id           INTEGER PRIMARY KEY,
    geschoss_id  INTEGER NOT NULL REFERENCES geschosse(id),
    nummer       TEXT NOT NULL,
    x            REAL NOT NULL,
    y            REAL NOT NULL
);
CREATE INDEX ix_tueren_geschoss ON tueren(geschoss_id);
ALTER TABLE raeume ADD COLUMN flaeche REAL;
INSERT OR IGNORE INTO bauteiltypen (schluessel, name, gewerk, symbol, farbe, felder, sortierung)
VALUES ('tuer', 'Tür', 'BAU', 'T', '#6d4c41', '["Schließung", "Brandschutz"]', 95);
"""


#: v3: Anlagen als Baum (Anlage → Teilanlage → …); Reihenfolge je Ebene,
#: bestehende Anlagen behalten ihre alphabetische Reihenfolge
_V3 = """
ALTER TABLE anlagen ADD COLUMN eltern_id INTEGER REFERENCES anlagen(id);
ALTER TABLE anlagen ADD COLUMN sortierung INTEGER NOT NULL DEFAULT 0;
CREATE INDEX ix_anlagen_eltern ON anlagen(eltern_id);
UPDATE anlagen SET sortierung = (
    SELECT COUNT(*) FROM anlagen a2
    WHERE a2.gebaeude_id = anlagen.gebaeude_id
      AND (a2.name < anlagen.name OR (a2.name = anlagen.name AND a2.id < anlagen.id))
);
"""


#: v4: AKS-Import aus TGA-Plänen – Katalog (Kürzel -> Klartext), AKS an Anlagen,
#: Herkunft importierter Bauteile, Feld „EM-Zähler“ am Zähler, Typ „Druckminderer“
_V4 = """
CREATE TABLE aks_katalog (
    id       INTEGER PRIMARY KEY,
    art      TEXT NOT NULL,                 -- anlage | teilanlage | komponente
    anlage   TEXT NOT NULL,                 -- Kürzel der Anlage (bei art = anlage = kuerzel)
    kuerzel  TEXT NOT NULL,
    name     TEXT NOT NULL DEFAULT '',
    kg       TEXT NOT NULL DEFAULT '',      -- Kostengruppe DIN 276
    fm       INTEGER NOT NULL DEFAULT 0,    -- FM-relevant (Kreuz in einer FM-Spalte)
    UNIQUE (art, anlage, kuerzel)
);
CREATE TABLE einstellungen (
    schluessel  TEXT PRIMARY KEY,
    wert        TEXT NOT NULL                -- JSON
);
ALTER TABLE anlagen ADD COLUMN aks TEXT;
CREATE UNIQUE INDEX ux_anlagen_aks ON anlagen(gebaeude_id, aks) WHERE aks IS NOT NULL;
ALTER TABLE bauteile ADD COLUMN quelle TEXT;    -- Import: aks|plan:<geschoss_id>:<handle>
CREATE INDEX ix_bauteile_quelle ON bauteile(quelle);
UPDATE bauteiltypen SET felder = json_insert(felder, '$[#]', 'EM-Zähler')
 WHERE schluessel = 'zaehler' AND felder NOT LIKE '%EM-Zähler%';
INSERT OR IGNORE INTO bauteiltypen (schluessel, name, gewerk, symbol, farbe, felder, sortierung)
VALUES ('druckminderer', 'Druckminderer', 'HLS', 'DM', '#00838f', '["Medium", "DN", "Hinterdruck"]', 15);
"""


#: v5: Verknüpfungen aus dem Leitungsnetz bzw. dem Zählerbaum des Energiemanagers
#: (``quelle``; NULL = von Hand). Löscht jemand eine automatische Verknüpfung, merkt sich
#: ``verknuepfung_ausnahmen`` das – der nächste Abgleich legt sie nicht wieder an.
_V5 = """
ALTER TABLE verknuepfungen ADD COLUMN quelle TEXT;
CREATE INDEX ix_verkn_quelle ON verknuepfungen(quelle);
CREATE TABLE verknuepfung_ausnahmen (
    von_id    INTEGER NOT NULL,
    zu_id     INTEGER NOT NULL,
    art       TEXT NOT NULL DEFAULT 'versorgt',
    benutzer  TEXT,
    zeit      TEXT NOT NULL,
    PRIMARY KEY (von_id, zu_id, art)
);
"""


def _v6() -> str:
    """v6: Gewerke als feste Schlüssel nach DIN 276 (``gewerke.py``) statt Freitext.

    Alte Texte (HLS, ELT, MSR …) werden umgeschrieben, Anlagen mit AKS bekommen das Gewerk
    aus der Kostengruppe des Katalogs. Bauteile: ``gewerk`` = von Hand (NULL = automatisch),
    ``gewerk_netz`` = aus dem angedockten Leitungsnetz (schreibt ``fluss.gewerke_aus_netz``).
    """
    kg = " ".join(f"WHEN '{k}' THEN '{g}'" for k, g in gewerke._KG.items())
    return f"""
UPDATE bauteiltypen SET gewerk = {gewerke.sql_normalisiere('gewerk')};
UPDATE anlagen SET gewerk = {gewerke.sql_normalisiere('gewerk')};
UPDATE anlagen SET gewerk = COALESCE((
    SELECT CASE substr(k.kg, 1, 2) {kg} END
      FROM aks_katalog k WHERE k.art = 'anlage' AND k.kuerzel = substr(anlagen.aks, 1, 3) AND k.kg <> ''
     ORDER BY k.id LIMIT 1), gewerk)
 WHERE aks IS NOT NULL;
ALTER TABLE bauteile ADD COLUMN gewerk TEXT;
ALTER TABLE bauteile ADD COLUMN gewerk_netz TEXT;
"""


def _v7() -> str:
    """v7: Kälte ist ein eigenes Gewerk (``klt``), vorher Teil von „Lüftung / Kälte“ (``rlt``).

    Oberste Anlagen mit Katalog-KG 435 oder „Kälte“/„Kühl…“ im Namen werden ``klt``, ihre
    Teilanlagen mit ``rlt`` ziehen nach (Teilanlagen erben, ein „Kühler“ im RLT-Gerät bleibt
    Lüftung). ``bauteile.gewerk_netz`` schreibt der Abgleich nach dem Start neu.
    """
    namen = " OR ".join(f"name LIKE '%{w}%'" for w in ("kälte", "KÄLTE", "kaelte", "kühl", "KÜHL", "kuehl"))
    return f"""
UPDATE anlagen SET gewerk = 'klt'
 WHERE gewerk = 'rlt' AND eltern_id IS NULL AND (({namen}) OR EXISTS (
    SELECT 1 FROM aks_katalog k WHERE k.art = 'anlage' AND k.kuerzel = substr(anlagen.aks, 1, 3)
       AND k.kg LIKE '435%'));
UPDATE anlagen SET gewerk = 'klt'
 WHERE gewerk = 'rlt' AND id IN (
    WITH RECURSIVE kaelte(id) AS (
        SELECT id FROM anlagen WHERE gewerk = 'klt'
        UNION SELECT a.id FROM anlagen a JOIN kaelte ON a.eltern_id = kaelte.id)
    SELECT id FROM kaelte);
"""


def _v8() -> str:
    """v8: Fernmelde/IT ist ein eigenes Gewerk (``fm``, KG 450), vorher Teil von „Elektro“.

    Oberste Anlagen mit Katalog-KG 45x werden ``fm``, ihre Teilanlagen mit ``elt`` ziehen nach.
    Bauteiltypen bleiben (der Typ ist nur Rückfall nach Anlage und Netz).
    """
    return """
UPDATE anlagen SET gewerk = 'fm'
 WHERE gewerk = 'elt' AND eltern_id IS NULL AND EXISTS (
    SELECT 1 FROM aks_katalog k WHERE k.art = 'anlage' AND k.kuerzel = substr(anlagen.aks, 1, 3)
       AND k.kg LIKE '45%');
UPDATE anlagen SET gewerk = 'fm'
 WHERE gewerk = 'elt' AND id IN (
    WITH RECURSIVE fm(id) AS (
        SELECT id FROM anlagen WHERE gewerk = 'fm'
        UNION SELECT a.id FROM anlagen a JOIN fm ON a.eltern_id = fm.id)
    SELECT id FROM fm);
"""


#: v9: Legenden (Symbolerklärung eines Plansatzes) je Gebäude und Gewerk – die DWG wird als Bild
#: (SVG) gezeigt, nicht als Plan-Ebene. ``gewerke`` = JSON-Liste von Gewerk-Schlüsseln.
_V9 = """
CREATE TABLE legenden (
    id              INTEGER PRIMARY KEY,
    gebaeude_id     INTEGER NOT NULL REFERENCES gebaeude(id) ON DELETE CASCADE,
    titel           TEXT NOT NULL,
    gewerke         TEXT NOT NULL DEFAULT '[]',
    dateiname       TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'neu',
    fehlertext      TEXT,
    meta            TEXT,
    hochgeladen_von TEXT,
    hochgeladen_am  TEXT NOT NULL
);
CREATE INDEX ix_legenden_gebaeude ON legenden(gebaeude_id);
"""


#: v10: Bauteiltypen „an der Decke“ (Leuchten, Melder, Lautsprecher) – sie bekommen die Deckenhöhe aus den
#: Deckenspiegeln (``hoehen.py``). Vorschlag nach dem Namen; Hand- und Druckknopfmelder hängen an der Wand.
_V10 = """
ALTER TABLE bauteiltypen ADD COLUMN an_decke INTEGER NOT NULL DEFAULT 0;
UPDATE bauteiltypen SET an_decke = 1
 WHERE (name LIKE '%melder%' OR name LIKE '%leuchte%' OR name LIKE '%lautsprecher%' OR name LIKE '%bewegungs%')
   AND name NOT LIKE '%hand%' AND name NOT LIKE '%druckknopf%';
"""


#: v11: Elektrogeräte aus TGA-Plänen (Leuchten, Steckdosen, Melder …) als Plan-Objekte wie die Türen –
#: je aktivem TGA-Plan neu geschrieben (``geraete.plan_uebernehmen``); Stromkreise (SKN1…) eigene Tabelle,
#: damit „alle Geräte eines Stromkreises / Verteilers“ schnell geht.
_V11 = """
CREATE TABLE geraete (
    id          INTEGER PRIMARY KEY,
    geschoss_id INTEGER NOT NULL REFERENCES geschosse(id) ON DELETE CASCADE,
    plan_id     INTEGER NOT NULL REFERENCES plaene(id) ON DELETE CASCADE,
    handle      TEXT NOT NULL DEFAULT '',
    ebene       TEXT NOT NULL,                 -- KG-Ebene (kg445 …)
    layer       TEXT NOT NULL,
    block       TEXT NOT NULL,
    name        TEXT NOT NULL,
    x           REAL NOT NULL,
    y           REAL NOT NULL,
    z           REAL,                          -- über OKFF (an der Decke) oder NULL
    stromkreis  TEXT NOT NULL DEFAULT '',      -- erster Stromkreis (Vergleichsform)
    attribute   TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX ix_geraete_geschoss ON geraete(geschoss_id);
CREATE INDEX ix_geraete_plan ON geraete(plan_id);
CREATE TABLE geraet_kreise (
    geraet_id   INTEGER NOT NULL REFERENCES geraete(id) ON DELETE CASCADE,
    nr          INTEGER NOT NULL,
    stromkreis  TEXT NOT NULL,
    verteiler   TEXT NOT NULL DEFAULT ''
);
CREATE INDEX ix_geraet_kreise_geraet ON geraet_kreise(geraet_id);
CREATE INDEX ix_geraet_kreise_kreis ON geraet_kreise(stromkreis);
CREATE INDEX ix_geraet_kreise_verteiler ON geraet_kreise(verteiler);
"""


#: v12: Außenhaut je Gebäude (Dachkante, Höhenpunkte der Dachfläche, Fassadenelemente – JSON aus dem Import,
#: ``huelle.py``) und Geschosse „auf der Dachfläche“ (Plan-Ebenen, Geräte und Bauteile folgen dem Dach).
_V12 = """
CREATE TABLE huelle (
    gebaeude_id   INTEGER PRIMARY KEY REFERENCES gebaeude(id) ON DELETE CASCADE,
    daten         TEXT NOT NULL,
    stand         TEXT NOT NULL,
    geaendert_von TEXT,
    geaendert_am  TEXT NOT NULL
);
ALTER TABLE geschosse ADD COLUMN auf_dach INTEGER NOT NULL DEFAULT 0;
INSERT OR IGNORE INTO bauteiltypen (schluessel, name, gewerk, symbol, farbe, felder, sortierung)
VALUES ('fassade', 'Fassadenelement / Fenster', 'bau', 'F', '#6f8aa1', '["Fassade", "Elementtyp", "Nutzungsbereich"]', 96);
"""


def migrationen() -> list[str]:
    """Liste der Migrationsskripte; Index i hebt von Version i auf i+1."""
    return [_V1 + _seed_v1(), _V2, _V3, _V4, _V5, _v6(), _v7(), _v8(), _V9, _V10, _V11, _V12]


def jetzt() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _verbinde() -> sqlite3.Connection:
    conn = sqlite3.connect(get_settings().db_pfad, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


@contextmanager
def verbindung() -> Iterator[sqlite3.Connection]:
    """Verbindung mit FK-Prüfung; committet bei Erfolg, rollt bei Fehler zurück."""
    conn = _verbinde()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def probelauf() -> Iterator[sqlite3.Connection]:
    """Wie ``verbindung``, rollt aber immer zurück (Vorschau eines Imports)."""
    conn = _verbinde()
    try:
        yield conn
    finally:
        conn.rollback()
        conn.close()


#: Schema-Version vor dem letzten ``init_db`` (0 = neue DB) – für einmalige Nacharbeiten
vorher: int | None = None

MIGRATIONS_KOPIEN = 3   # Datenbank-Kopien vor Migrationen, die behalten werden


def init_db() -> int:
    """Legt Ordner an, setzt WAL und spielt fehlende Migrationen ein.

    Gibt die erreichte Schema-Version zurück.
    """
    s = get_settings()
    for ordner in (s.daten_ordner, s.plan_ordner, s.anhang_ordner, s.backup_ordner, s.legenden_ordner):
        ordner.mkdir(parents=True, exist_ok=True)

    conn = _verbinde()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        aktuell = conn.execute("PRAGMA user_version").fetchone()[0]
        global vorher
        vorher = aktuell
        skripte = migrationen()
        if aktuell < len(skripte) and aktuell > 0:
            ziel = s.backup_ordner / f"vor-migration-v{aktuell}-{datetime.now():%Y%m%d-%H%M%S}.db"
            sicherung = sqlite3.connect(ziel)
            conn.backup(sicherung)
            sicherung.close()
            # nur die letzten Kopien behalten (je eine ganze Datenbank, landen sonst alle im HA-Backup)
            for alt in sorted(s.backup_ordner.glob("vor-migration-v*.db"), key=lambda f: f.stat().st_mtime)[:-MIGRATIONS_KOPIEN]:
                alt.unlink(missing_ok=True)
        for version in range(aktuell, len(skripte)):
            try:
                conn.executescript(
                    "BEGIN IMMEDIATE;\n" + skripte[version]
                    + f"\nPRAGMA user_version = {version + 1};\nCOMMIT;"
                )
            except Exception:
                if conn.in_transaction:
                    conn.rollback()
                raise
        return conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()


def zeile(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None
