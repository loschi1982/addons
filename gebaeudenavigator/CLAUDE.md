# Gebäudenavigator – CLAUDE.md

## Projektübersicht
Home-Assistant-Add-on für die Haustechnik der Laeiszhalle: 2,5D-Modell des Hauses,
automatisch aus den Architektur-Grundrissen (DWG) erzeugt. Bauteile (Schieber,
Unterverteilungen, Pumpen, Zähler …) werden punktgenau gesetzt, mit Zugang, Fotos und
Feldern beschrieben und gerichtet verknüpft („versorgt“) → „Was sperrt das ab?“ /
„Was hängt dran?“. QR-Etiketten am Bauteil öffnen die Karte am Handy.
Kein BIM: Geschosse übereinander, Wände aus Wand-Layern/Schraffuren hochgezogen.

## Tech-Stack
- **Backend**: Python 3.12, FastAPI, uvicorn (ein Prozess, Port 8099, Ingress)
- **DB**: SQLite (stdlib, WAL, `busy_timeout`), `/data/gebaeudenavigator.db`,
  Migrationen über `PRAGMA user_version` (`app/db.py`, Kopie nach `/data/backup/` vorher)
- **CAD**: LibreDWG 0.15 `dwg2dxf` (im Dockerfile aus Quelltext, statisch) → `ezdxf` 1.4.5 + numpy
- **Frontend**: Vanilla-JS-Module, three.js r170 + jsQR **vendored** (`app/static/vendor/`, kein CDN)
- **QR**: `segno` serverseitig (SVG mit Ruhezone)
- **Container**: Alpine 3.20, nur `amd64` (HAOS-VM). Basis steht **fest** im Dockerfile
  (kein `build.yaml`/`BUILD_FROM`): sonst baut der Supervisor auf `ghcr.io/home-assistant/base:latest`
  (s6-Init) statt auf dem in der CI geprüften Image. Ohne s6 → `init` nicht abschalten
  (Docker-Init vor uvicorn). Build auf HA ≈ 8 min (LibreDWG).

## Projektstruktur
```
gebaeudenavigator/
├── config.yaml Dockerfile run.sh  (Optionen bearbeiter, qr_basis_url, em_url/em_benutzer/em_passwort;
│                                     Basis fest alpine:3.20)
├── app/
│   ├── main.py        # App, Middleware (Absender-IP, Benutzer, Schreibschutz, CSP-Nonce), index.html
│   ├── config.py      # Settings aus GN_*-Umgebung (bei jedem Aufruf frisch gelesen)
│   ├── auth.py        # Benutzer aus X-Remote-User-*; bearbeiter-Liste (leer = alle)
│   ├── db.py models.py kennung.py jobs.py aks_katalog.py aks_import.py netz.py
│   ├── fluss.py       # Fließrichtung, automatische „versorgt“-Verknüpfungen, Zählerbereiche
│   ├── anlagennetz.py # Anlagen mit ihren Leitungen: Netzteil → Anlage (sicher/vermutet), Übersicht je Gewerk
│   ├── auslastung.py  # Warteschlange für schwere Arbeiten, Priorität/OOM der Unterprozesse, Speicher, Datengrößen
│   ├── sicherung.py   # Kopien der Datenbank (nachts, von Hand, vor Migration/Zurücksetzen), Zurücksetzen im Betrieb
│   ├── zusammenhaenge.py # regelt/überwacht/misst … aus der Kennzeichnung (Etiketten-Stapel, Nummer, Zone, Register)
│   ├── em.py          # Energiemanager-Client (Login, Zählerbaum, Zeitreihen, Cache)
│   ├── lastgang.py    # Lastgang aus Stundenwerten: Ortszeit (eigene Sommerzeitregel), Tageswerte, Datenqualität, Sprünge
│   ├── anlagennamen.py # Klartextnamen der Lüftungsanlagen aus Plantexten („Anl. 95 - Archiv“) und EM-Standort
│   ├── em_zuordnung.py # Vorschläge EM-Zähler ↔ Zähler-Bauteil (Standort-Text, Bauteile dahinter, Raum, Nummer)
│   ├── gewerke.py     # Gewerke nach DIN 276: Liste, Medium/Planart/KG → Gewerk, Rangfolge je Bauteil
│   ├── hoehen.py      # Deckenspiegel: OKFF-Vorschläge je Geschoss, Deckenhöhe (Plan-Ebenen, Bauteile an der Decke)
│   ├── geraete.py     # Elektrogeräte als Plan-Objekte: Stromkreis → Verteiler-Bauteil, Suche, Karte
│   ├── stromanschluss.py # Stromkreis eines Durchlauferhitzers, Umluftkühlers … aus dem Anschluss-Symbol daneben
│   ├── huelle.py      # Außenhaut: Prüfung gn-huelle-1, Delaunay-Dachfläche, Höhenpunkte, Speicher je Gebäude
│   ├── cad/           # dxf_lesen (Rekursion, Einheiten, Räume), layer_vorschlag, aks, medien,
│   │                  # koten (Höhenkoten), geraete (Elektrogeräte), geometrie_format (roh.npz, netz.npz, GNV1-Ansicht), worker, rohrnetz, legende (Unterprozesse)
│   ├── routers/       # system stamm plaene legenden hoehen geraete huelle bauteile szene etiketten aks netz em anlagennamen sicherung
│   └── static/        # index.html style.css js/{main,api,dom,geometrie,viewer,overlay,
│                      #   panel,anlagen,anlagennetz,schema,verwaltung,scanner,foto,druck,em,zaehlerschema,lastgang,legende,huelle,
#                      #   begehung}.js vendor/
└── tests/             # conftest baut synthetische DXF (UTM-Versatz, Bulges, Blöcke, Raumstempel, XREF)
```

## Konventionen
- Code, Kommentare, Bezeichner, Oberfläche auf **Deutsch** (wie die anderen Add-ons).
- Version in `config.yaml` **und** `app/__init__.py` (Test prüft Gleichheit). Statische
  Dateien liegen unter `/static/<version>/` → Cache-Busting auch für ES-Module.
- Nutzerdaten im Browser **nie per innerHTML** (Add-on läuft im HA-Ursprung → XSS = HA-Token):
  immer `el()`/`setze()` aus `dom.js`. Inline-Skripte nur mit Nonce (CSP).
- Anhänge nur JPEG/PNG/PDF (Magic Bytes), nur über die API ausgeliefert.
- Commit: `feat(gebaeudenavigator): … (x.y.z)`.

## Design-Entscheidungen
1. **Koordinaten**: Bauteile in Gebäudekoordinaten (m) relativ zu `gebaeude.origin_x/y`
   (beim ersten Plan auf die bbox-Mitte gesetzt, danach fest). Planrevision tauschen
   verschiebt keine Bauteile. DWG-Koordinaten können UTM-groß sein (5,9e6) → Float32
   nur relativ zum Ursprung.
2. **Pipeline**: Upload → `jobs.starte_konvertierung` → Thread → **Unterprozess**
   `python -m app.cad.worker` (ezdxf hält die GIL) → `roh.npz` + `meta.json`.
   Ansicht (`ansicht-<hash>.bin.gz`, Format GNV1) wird aus Rohdaten + Layer-Rollen in < 1 s
   neu gebaut, ohne neu zu parsen. Status „fertig“ erst **zusammen** mit Ansicht/Aktivierung
   (`aktualisiere_ansicht(abschluss=True)`). Beim Start: hängende Jobs → „fehler“.
3. **Einheit**: `$INSUNITS` nur, wenn die Ausdehnung plausibel ist (5–2000 m), sonst
   die Einheit mit Ausdehnung am nächsten an ~100 m (Elbphilharmonie-DWG hatte falsches INSUNITS).
   Ausdehnung (Einheit, Ursprung, Bodenplatte, 2D-Einpassen) **aus den Wand-Layern**, sobald
   ≥ 50 Wand-Segmente da sind (`MIN_WANDSEGMENTE`) – EPH-Pläne haben Lageplan/Tabellen weit
   neben dem Gebäude, über alle Layer kam dort „dm“ heraus. `robuste_ausdehnung`: Raster
   20 × 20 über die 0,5–99,5-%-Ausdehnung, Zellen bis 5 Zellen Abstand = ein Bereich;
   abgesetzte Bereiche < 10 % der Punkte des größten fallen weg (EPH-EG: Wanddetail 140 m
   unter dem Grundriss), abgesetzte Gebäudeteile bleiben (LH-UG: Anbau 15 m daneben).
   Strengere Regeln (Reichweite 2, „halbe Größe des größten Bereichs“) schnitten bei LH-UG3
   und EPH-OG22…26 echte Teile ab – mit `bbox_pruefen`-artigem Vergleich über beide Plansätze prüfen.
4. **Wände**: in den LH-Plänen kommen sie aus **Schraffuren** (Umrandung + Earcut-Dreiecke
   = dunkle Kappe), Layer-Rollen `wand | linie | detail | aus` mit Namensvorschlag.
   EPH (englische Layernamen): `A-WA-CONC/BRICK/PLAST` + `l-hatch-wa-*` → Namensglied `wa`
   zählt als Wand; `_KEINE_WAND` schließt Dämmung, Fliesen, Bekleidung, Wandleuchten und
   `l-wall-quality` (Etiketten) aus. Dämmschraffuren → aus, Möbel/Sanitär/Sitze → detail.
   **Flächenfüllungen auf Wand-Layern**: je Schraffur-Polygon mittlere Dicke 2·Fläche/Umfang
   (`roh.npz` `dicke_<i>`, Planeinheiten); in der Ansicht füllt Rolle `wand` nur bis
   `MAX_WANDDICKE_M` = 3,5 m (EPH `l-hatch-wa-plast`: 4–7 m, z. B. 2300 m² Vollschraffur in
   OG07; LH-UG2 hat einen vollen 6,5 × 6,4-m-Block = 3,2 m, bleibt). Als `linie` bleibt alles.
   Alte `roh.npz` ohne `dicke_*` → kein Filter.
5. **Räume**: Raumstempel-Blöcke mit Attributen ROOMNUMBER/RAUMNUMMER + ROOMNAME/…
   (EG-Plan: 97 Räume) **und** lose TEXT/MTEXT-Stempel (SWP-Pläne der anderen Geschosse):
   Nummer `EG-208`/`1.OG-316`, Name = nächster Text 0,3–4 h darüber (|dx| ≤ 3 h),
   Fläche = Zahl 0,5–4 h darunter (`raeume.flaeche`). Stempel mit **fremdem
   Geschosskürzel** (Streukopien wie UG-115 im 2.OG) werden verworfen, wenn das Hauptkürzel
   ≥ 10 Räume hat und die Minderheit ≤ 10 % ist → Warnung am Plan.
   Raum eines neuen Bauteils = nächster Raumstempel ≤ 12 m (Näherung, keine Raumpolygone).
   **Attribut-Stempel** (`raum_aus_attributen`): viele Etiketten tragen auch eine Raumnummer
   (EPH: Türstempel `Tuerstmp`, Wand-/Bodenqualität `wq_ab_*`/`bdq_ab_*`) → Raumstempel nur
   ohne Türnummer-Attribut und mit Name, Fläche oder „Raum/Room“ im Blocknamen. Name =
   alle Bezeichnungs-Attribute (BEZEICHNUNG1 + 2), Fläche aus NETTOFL…/FLAECHE/AREA
   („28,55 m²“; nicht DIN-FLAECHENART). Je Nummer ein Stempel (`raeume_zusammenfassen`,
   der mit Namen gewinnt – EPH hat zusätzlich `Raumstempel-Mat` nur mit Nummer).
6. **QR-Link** = `<qr_basis>?b=LH-0042`. Im HA-Panel steht `?b=` in der **äußeren** URL;
   `main.js` liest `window.top.location` (gleicher Ursprung), entfernt den Parameter und
   merkt den Fund in `z.deepLink` (Diagnose zeigt ihn). Unbekannte Kennung aus dem
   **Vorrat** → „Stelle im Plan antippen“ mit vorgegebener Kennung.
7. **Kennungen** `LH-0001` über `gebaeude.zaehler`, nie wiederverwendet; Vorrat reserviert Nummern.
8. **Konflikte**: `bauteile.version` → 409 mit `aktuell`; Löschen = Status „entfernt“.
9. **Panel verdeckt Bühne**: `viewer.setzeVerdeckt()` setzt `setViewOffset` an beiden
   Kameras → Bildmitte/Hinfliegen landen im freien Bereich (Handy: über dem Sheet).
10. Während Setzen/Verschieben/Messen sind Pins durchlässig (`#overlay.durchlaessig`),
    damit man direkt neben ein vorhandenes Bauteil setzen kann.
11. **Türen** (Migration v2, Tabelle `tueren`): Texte `T-<Kürzel>-<Nr>` werden wie Räume
    als Plan-Ebene gespeichert (nur aktiver Architekturplan), nicht als Bauteile.
    2D-Beschriftung ab Zoom > 22 px/m, Filter-Schalter (localStorage `zeige_tueren`).
    Türkarte → „Als Bauteil übernehmen“ (Typ `tuer`, Kennung = Türnummer). Kürzel wie
    TS5/E/MoS werden bewusst nicht übernommen (Rico).
    Raum der Tür (`main.js raumFuerTuer`): zuerst aus der Nummer (T-EG-208.1 → EG-208.1 →
    EG-208; T-EG-106A → EG-106; Punkte im Kürzel egal: 1OG = 1.OG; EPH A-07-59a-01 →
    A-07-59a), sonst nächster Stempel ≤ 8 m. EPH-Türen kommen aus Block-Attributen
    (`tuer_aus_attributen`: TUERNUMMER/TUERNR/DOORNUMBER, z. B. TUER:RAUMTUERNUMMER);
    Brandschutz (TUER:BRANDSCHUTZ) wird noch nicht übernommen (bräuchte Migration). LH: ~90 % über die Nummer; Rest sind Treppenhaustüren mit Nachbarkürzel
    (T-1OG-… im EG), T-UK-/T-DA-Nummern oder Flure ohne Stempel.
12. **Geschosse in 3D** (`viewer.setzeEbenen`, seit 0.11 in der Geschossleiste, s. 23): `stapel`
    `einzeln | darunter | alle | eigene` (+ `ausgeblendet`), Standard **darunter** (alle 7
    Geschosse übereinander waren ein grauer Brei – Rico). `spreizung` 0–30 m je Geschoss
    (absoluter Index, Kamera wird um die Höhenänderung des gewählten Geschosses mitgeführt;
    beim Geschosswechsel in 3D fährt die Kamera senkrecht mit, `_hebe`). Andere Geschosse
    nur Wände/Kappen mit 22 % Deckkraft, **keine** Plan-Linien. Sichtbarkeit für Pins immer
    über `viewer.istSichtbar()`. localStorage `ebenen_stapel|ebenen_aus|ebenen_spreizung`.
13. **Anlagenstruktur** (Migration v3): `anlagen.eltern_id` + `sortierung` je Ebene, max.
    8 Ebenen (`stamm.MAX_EBENEN`), Zyklen per `WITH RECURSIVE` abgewiesen (422). Die
    Gliederungsnummer (1.2.3) wird **nicht** gespeichert, sondern in `anlagen.js anlagenBaum`
    aus der Reihenfolge berechnet; Bauteile bekommen keine Gliederungsnummer (Kennung bleibt
    das feste Merkmal fürs QR-Etikett). Umsortieren: `POST /api/anlagen/{id}/verschieben`.
    Umhängen: PATCH `eltern_id` bzw. `oberste_ebene` (hinten angestellt). Löschen: Teilanlagen
    und Bauteile rücken eine Ebene hoch. Suche: Bauteile über den ganzen Anlagenpfad, eigene
    Trefferliste `anlagen`. „Im Plan zeigen“ (`app.zeigeAnlageImPlan`): `z.hervorgehoben`
    (Pins `.in-anlage`, Rest blass); über mehrere Geschosse → 3D mit `stapel: 'eigene'` nur
    für die betroffenen Geschosse. Formular `anlageFormular` wird von Panel und Verwaltung geteilt.
14. **Schema / Fließrichtung** (0.4.0, keine Migration): Grundlage sind allein die
    `versorgt`-Verknüpfungen. Die Szene liefert `verknuepfungen` (ohne entfernte Bauteile,
    `bauteile.verknuepfungen_liste`), Client hält sie in `z.verknuepfungen`
    (`app.ladeVerknuepfungen()` nach jeder Änderung). **Kein gezeichnetes Schema**, sondern
    automatisches Layout (`schema.js lege`): Zyklen per Tiefensuche brechen (Rückkanten),
    Stufe = längster Weg, Quellen direkt vor ihr erstes Ziel, lange Kanten bekommen
    Hilfspunkte in den Zwischenspalten (sonst laufen Bypässe durch Kästen), 8 Runden
    Schwerpunkt-Sortierung. Rückkanten (Rücklauf → Übergabe) auf eigener Spur unter allen
    Kästen; `gehoert_zu`/`siehe_auch` gestrichelt als Bogen. Bauteile anderer Anlagen mit
    direkter Verbindung erscheinen gestrichelt („extern“). Zoom in localStorage `schema_zoom`.
    **Strang verbinden** (`app.starteStrang`, Aktion `strang`): Pins nacheinander antippen →
    je Paar `versorgt` (409 = gibt es schon, wird übergangen); Band `#hinweis` mit
    Rückgängig/Neuer Abzweig/Fertig. `#hinweis` rückt per `--verdeckt-rechts` (aus dem
    ResizeObserver des Panels) neben das Desktop-Panel. Im Plan: `overlay._linien` zeichnet
    Anlagen-Verbindungen als Pfeile (`fluss`) in `--anlage`-Farbe, nur sichtbare Geschosse.
15. **Mehrere Gebäude** (0.5.0, keine Migration – alle Tabellen hingen schon an
    `gebaeude_id`): Gebäude anlegen/umbenennen/löschen in Verwaltung → Gebäude. `kurz` ist
    Präfix der Kennungen und **fest**, sobald `zaehler > 0`, ein Bauteil (auch entfernt) oder
    Vorrat existiert (`kurz_fest`, 409). Löschen nur leer (keine Geschosse/Bauteile/Anlagen/
    Vorrat), das letzte nie. Kennungen bleiben **global eindeutig** → QR-Scan/Deep-Link/Suche
    nach genauer Kennung wechseln über `bauteil.gebaeude_id` bzw. `vorrat.gebaeude_id` ins
    richtige Gebäude (`app.wechsleGebaeude`: Auswahl/Aktion/Panel zurücksetzen, Szene neu,
    einpassen). Bauteiltypen gelten für alle Gebäude. Verknüpfungen, Anlagen und Geschosse
    quer über Gebäude → 422. Suche liefert `andere_gebaeude` (nur Anzahl je Gebäude).
    Browser merkt `gn.gebaeude` und das Geschoss je Gebäude (`gn.geschoss_<id>`).
    Kopf: `#btn-gebaeude` (Handy: nur Kürzel). Vorlage Laeiszhalle nur bei `kurz == 'LH'`.

16. **AKS-Import** (0.6.0, Migration v4): TGA-Pläne (Arten `tga-*`, nicht im Modell)
    liefern über den Worker `aks.json` = Rohattribute aller INSERTs der obersten Ebene mit
    Lage + Handle (`cad/aks.py lese_aks`). Erkannt **nur über Attributnamen**:
    Kennzeichnung = `ANL`/`AN` (+ `TEI`/`TN`, `KOM`/`KNR`, `BEREICH`/`ETAGE`/`RAUM`, `---` = leer),
    Datenblock = `STLBNUM` bzw. `BAUTEIL`+`PRODUKT` (Präfix `10-` wird abgeschnitten).
    `STLBNUM` = Ort + AKS ohne Trenner (`A00123WSA001KWL002KWZ003`, `K01205b…`, `PU123a…`).
    Zerlegt wird erst beim Import (`aks_import.py`) → Parser-Fixes brauchen keine neue Umwandlung.
    Katalog (`aks_katalog.py`, openpyxl + defusedxml): Spalten über die Kopfzeile
    („Kurzzeichen Anlage/Teilanlage/Komponente“, Bezeichnung rechts daneben, FM-Spalten bis
    „Bemerkung“); Teilanlagen und Komponenten stehen je Anlage **nebeneinander**; erster
    Eintrag je (Anlage, Kürzel) zählt; fehlt ein Kürzel in der Anlage → globaler Rückfall
    (EPH: ZAE fehlt ganz, KWZ steht unter WSA). Tabelle `aks_katalog` + `einstellungen`.
    Abbildung: `anlagen.aks` (eindeutig je Gebäude) für Anlage `WSA001` und Teilanlage
    `WSA001KWL002`; dreistufig → Bauteil mit **Kennung = AKS**; zweistufig mit Datenblock
    oder Komponenten-Kürzel auf Teilanlagen-Stufe (EPH-Planer: `WSA001DLE001`) → Bauteil.
    Lage aus dem Datenblock (sonst Kennzeichnung), Transformation wie die Ansicht.
    Plausibilität: < 50 % der Punkte im Architektur-Grundriss (+15 m) → Plan übersprungen.
    Steht eine AKS mehrfach (Kopien in fremden Geschossplänen, Detailausschnitte), gilt
    `_rang`: Etage des AKS-Orts passt zum Geschoss (`etage_von_geschoss`: UG02→U2, EG→00,
    OG07→07) > im Grundriss > nah an einer Kennzeichnung derselben AKS > Geschossreihenfolge.
    Nummern wie `DWE4.1` (EPH OG13/OG16, Planer-Platzhalter) werden übernommen + gemeldet.
    Zweistufig als Bauteil („Komponente auf Teilanlagen-Stufe“) nur, wenn die Anlage im
    Katalog steht und keine dreistufige AKS darunter hängt (sonst wurde `ZAE001LST026` mit
    globalem Rückfall „Leistungsschalter“ ein Bauteil, obwohl LST dort die Teilanlage ist).
    Raum: AKS-Ort gegen Raumnummern (`ort_schluessel`: führende Nullen egal), sonst Ort-Text.
    Armaturen ohne AKS nur für gewählte Produkte (Vorschlag `VORSCHLAG`-Regex), Kennung
    über `kennung.naechste`, `bauteile.quelle = plan:<geschoss>:<handle>`; Wiedererkennen
    über `quelle`, sonst gleiche Stelle (≤ 2 cm) + gleicher Name. **Erneuter Import ändert
    nur `PLAN_FELDER`** (nie Lage/Name/Typ/Anlage/Zugang), entfernte bleiben entfernt.
    Vorschau = derselbe Lauf in `db.probelauf()` (Rollback), `BEGIN IMMEDIATE`.
    `zugang` ist Pflicht → Platzhalter „noch nicht erfasst (aus TGA-Plan übernommen)“.
    Panel-Formular behält Felder, die kein Typ-Feld sind (vorher gingen sie beim Speichern
    verloren). Katalog und Plandaten **nie ins Repository** (öffentlich) – Tests synthetisch.
17. **Leitungen aus TGA-Plänen** (0.7.0, keine Migration): Rolle `leitung` (nur TGA-Pläne,
    Rollen dort `leitung | linie | detail | aus`, nie `wand`). Vorschlag `schlage_vor_tga`
    (in `jobs._konvertiere` nach der Umwandlung, überschreibt `vorschlag` in meta.json):
    TGA-Layer = Namensglied KG `41x…48x` oder Medium (`cad/medien.py`, Reihenfolge =
    Vorrang, `FETT` allein zählt nicht – „fette Linie“); `_ISO`, Text/Bemaßung,
    Strangbezeichnung, `…$0$…` (gebundene Fremd-XREFs) → aus (seit 0.16 außer Planer-Layern der
    eigenen KG, s. 29); Objekt/Gerät/NovaObj → linie.
    **EPH-Proxys**: Ersatzgrafik je Rohrstück ist ein **Polyface-Netz** (Zylindermantel,
    z = Höhe über FFB in mm), kein Linienzug. `netz_draufsicht` (nur innerhalb von Proxys,
    `_Leser.im_proxy`; andere Netze bleiben ignoriert): SVD-Hauptachse, Radien gleich →
    Rohr → Achse als Strecke, Achse fast senkrecht → Kreis mit Rohrradius (Fallleitung),
    sonst konvexe Hülle von oben (Formstück). GNV1-Gruppen mit `medium`, Header `medien`
    (Name/Farbe/Segmente = Legende). Szene liefert je Geschoss `tga` (aktive, fertige TGA-Pläne);
    der Client lädt deren Ansicht nur bei „Leitungen an“ (fürs aktive Geschoss, ab 0.10 s. 19)
    (`main.js ladeLeitungen`, localStorage `zeige_leitungen`/`leitungen_aus`).
    Viewer: Leitungen als `LineSegments2` (vendored `vendor/three/lines/`, 2,5 px – 1-px-Linien
    gingen in 176 000 EPH-Grundrisslinien unter), Grundriss-Linien solange blasser;
    Segmente > 10 m außerhalb der Architektur-bbox fallen weg (Planlegende).
    EPH-EG: 43 Leitungs-Layer, ~19 000 Segmente, Umwandlung ~60 s.
    **Echte Höhe** (0.8.0): Proxy-Netze haben z in Planeinheiten **über FFB des Geschosses**
    (EPH UG02/EG/OG07 geprüft: −1,6 … 4,8 m, Median ~3 m; Architektur-Block bei z = 0).
    `netz_draufsicht` liefert (k, 6) = x1, y1, x2, y2, z1, z2; Fallleitung = Kreis oben +
    senkrechte Achse (von oben ein Punkt), Formstück-Umriss auf mittlerer Höhe.
    `LayerDaten.hoehen` {Listenindex → (k, 2)}, `roh.npz` `hz_<i>` (NaN = keine Höhe,
    z. B. Polylinien auf Rohr-Layern), Layer-Meta `mit_hoehe`. GNV1 Header `version` 2,
    `hoehen` + je Leitungsgruppe `z0`; Höhenblock **hinter** den Dreiecken (alte Leser
    ignorieren ihn). `bereinige_segmente(seg, hz)` misst 3D-Länge, sonst fiele die
    Fallleitung (2D-Länge 0) weg. Viewer: Leitungsgruppe in 3D auf echter Höhe, in **2D
    gestaucht** (`scale.y = 1e-4`, `position.y = HOEHE_LEITUNG`) → 2D unverändert, und
    Rohre unter dem Boden verschwinden dort nicht unter der Bodenplatte.
    **Armaturen-Höhe** (0.8.1): `aks.json` trägt `z` des Einfügepunkts; Datenblöcke `CTS_CAFM2`
    haben echte z (EPH 0,05–3,5 m, Kennzeichnungen z = 0). `aks_import.plan_hoehe`: z · Faktor,
    0 = nicht gesetzt, außerhalb −3 … 10 m unplausibel. Neue Bauteile bekommen sie, sonst
    `STANDARD_Z` 1,0. **Ausnahme von „Re-Import ändert keine Lage“** (mit Rico 2026-12-11):
    vorhandene Bauteile mit z = 1,0, deren Historie keine Hand-Änderung von `z` hat
    (Bauteil-PATCH schreibt Schlüssel `"z"`, der Import `"Höhe (m)"`), bekommen die Plan-Höhe.
    Bericht `hoehen` = Anzahl. EPH-OG07 lokal: 74 von 82 Bauteilen mit Höhe.
18. **Leitungsnetz / Bereich hinter einem Bauteil** (0.9.0, keine Migration): der Worker
    speichert je **äußerstem Proxy** dessen Netzpunkte + CATS-Klasse (`dxf_lesen`
    `netz_teile`, Klasse = Gruppencode 91 − 500 → CLASSES) als `netz.npz` (float32 relativ
    zu `bezug` = Median der endlichen Punkte – EPH-OG07 hat Netze mit NaN, mit dem Mittelwert
    waren alle xy NaN). `cad/rohrnetz.py` (Unterprozess, ~55–75 s für EPH-Wasser) baut je
    Medium einen Graphen über alle Geschosse → `/data/netz/<gebaeude>/<medium>.npz` +
    `netz.json` (`stand` = Prüfsumme über Pläne/Dateien/Rollen/Lage). Teile: Layer-Rolle
    `leitung` (Medium aus dem Layernamen) + Geräte-Layer (OBJEKT/GERÄT/ARMATUR, Rolle ≠ aus)
    mit passender KG. **Regeln** (an KWZ066 geprüft): gemeinsame Punkte (20-mm-Raster),
    Ende ↔ Punkt ≤ 75 mm, kollineare Überlappung (nur parallel – Abzweig-auf-Mantel gab
    Kurzschlüsse), Rohrenden in Großgeräte-Kasten (> 0,8 m; flache Bodengeräte auf 2 m
    erhöht, nicht VERTEILER), Geschossübergang senkrecht oben (> 1,5 m) ↔ Punkt < 0,6 m im
    Geschoss darüber ≤ 6 cm (und umgekehrt), senkrecht ↔ senkrecht ≤ 5 cm, **unsicher**:
    offene senkrechte Enden gleichen Layer-Bereichs (K_/H_ …), gegenseitig nächstes Paar
    ≤ 1 m. `enden()`: Achse vt[0] oder vt[-1]; sind beide gut (Güte ≤ 0,05), gilt der
    **kleinere Radius** – Steigleitungen aus nur zwei Ringen (35 mm × 4 m) wurden sonst in
    float32 zu 4-cm-Stummeln mit 2 m Radius und das Netz riss an jedem Geschoss.
    Datenblöcke (AKS-Anlage) gegen die Achslinien ≤ 0,3 m. Abfrage `netz.bereich` im
    Hauptprozess (< 0,4 s): Startteil ≤ 0,5 m in der **Draufsicht**, Höhe mit Gewicht 0,3
    (Bauteile ohne Plan-Höhe stehen auf 1,0 m); Schnitt am Teil, sonst Umkreis 0,15/0,3/0,5 m;
    Zulauf = Seite mit VERTEILER > die ins tiefste Geschoss reicht > größer. „per AKS“ =
    Komponenten, deren Datenblöcke nur die im Bereich **überwiegende** Anlage tragen (≥ 3
    Blöcke, ≥ 60 %, ohne das Bauteil – nicht dessen AKS: Zähler gehören zu ZAE001).
    Aufbau: `jobs._konvertiere` → `netz.plane_aufbau` (90 s Ruhe, jede Umwandlung schiebt);
    veraltet → Abfrage antwortet aus dem alten Netz (`veraltet`) und startet den Neubau;
    fehlt → 202, Client fragt alle 3 s nach. Viewer: `setzeNetz` = LineSegments2 je
    Geschoss in der Geschossgruppe (`depthTest: false`, renderOrder 20, 2D gestaucht),
    übrige Leitungen 25 %, Pins außerhalb des Bereichs aus (`overlay`), 3D `stapel: eigene`.
    EPH-KWZ066 lokal: 2863 verbunden / 1256 unsicher / 992 per AKS, OG06–OG25, nur K_-Layer,
    Unterzähler WVA001… dahinter (Prototyp: 2925 / 21 / 1755 – der Prototyp verband die
    Schachtversätze OG10–OG13 nicht, dort kamen sie per AKS).
19. **Leitungen über alle Geschosse** (0.10.0): `viewer.leitungen.alle` (localStorage
    `leitungen_alle`, Standard an) → in 3D Leitungen aller **sichtbaren** Geschosse
    (`zeigtLeitungen(gid)`), in 2D nur das aktive. Grundriss-Linien bleiben nur fürs aktive
    Geschoss. `main.js ladeLeitungen`: ein Lauf zur Zeit; Aufrufe währenddessen setzen
    `leitungenNochmal` → der Lauf bricht ab und beginnt neu. **Falle**: ohne `await null`
    am Anfang des async-IIFE lief es synchron durch, bevor `leitungenLauf` gesetzt war →
    blieb für immer „läuft“ und nichts wurde mehr geladen.
20. **Fließrichtung + automatische Verknüpfungen** (0.10.0, Migration v5): `fluss.py` je
    Medium-Art: VERSORGUNG (twk, tww, …), RUECKLAUF (twz, hzg_rl: Richtung umgekehrt),
    ABLAUF (sw, rw, kondensat, entlueftung: zum tiefsten offenen Ende). Wurzel je
    Netzkomponente: **Einspeisung** (von Hand, `einstellungen einspeisungen:<gid>`) >
    VERTEILER > Erzeuger > tiefstes offenes Ende. Dijkstra über die Netzteile, Geräte
    kosten 4, unsichere Übergänge 1000 (nur wenn es nicht anders geht). Bauteile docken
    über die Anschlusspunkte an (wie `bereich`); Verknüpfung = nächstes angedocktes Bauteil
    stromauf. `verknuepfungen.quelle` = `netz` | `em` (NULL = von Hand),
    `verknuepfung_ausnahmen` = gelöschte automatische (werden nie wieder angelegt).
    `abgleichen` (BEGIN IMMEDIATE) ist idempotent: löscht automatische, die nicht mehr
    passen, und solche mit **händischer Gegenrichtung** (Hand hat Vorrang), ändert nur die
    Notiz, legt neue an. EM-Verknüpfungen nur, wenn das Netz das Kind nicht ohnehin vom
    Elternteil aus erreicht. Auslöser: Netzaufbau fertig (1 s), AKS-Import (5 s),
    Bauteil POST/DELETE/PATCH von Lage/Typ/Geschoss/Feldern (30 s, `plane_abgleich`
    schiebt), Einspeisung (1 s), „Jetzt ableiten“ (sofort). Ergebnis in `einstellungen
    verknuepfungen:<gid>` (Verwaltung). `netz.bereich` nimmt die Wurzelseite als Zulauf.
    EPH-Wasser lokal: 612 Verknüpfungen (twk 393, davon 151 unsicher; tww 135; sw 56 …),
    943 von 1079 Bauteilen angedockt, zweiter Lauf 0,07 s ohne Änderung.
21. **Zählerbereiche** (0.10.0): `fluss.zaehler_bereiche` = je Zähler (Typ-Schlüssel
    `zaehler` oder „zähler“ im Typnamen) die Netzteile stromab bis zum nächsten Zähler (`zrep`), nur VERSORGUNG.
    Geometrie je Geschoss base64 (`seg` <f4 ×6, `zaehler` <u2 Index), 16 Farben (wiederholen
    sich). Viewer `setzeZaehlerNetz` (LineSegments2 mit vertexColors im `netz`-Platz),
    `hebeZaehlerHervor` färbt die anderen grau. Overlay zeichnet dann keine Anlagen-Pfeile
    (gab einen Fächer). EPH: KWZ066 → Plan-Zähler …KWZ007 (3463 Teile) → KWZ076/077/078; viele Zähler
    haben nur **1 Teil** (im Plan am Leitungsende/neben dem Strang) – Plangeometrie, kein
    Fehler. KWZ066 = Plan-AKS WSA002KWL001KWZ001; der Plan-Zähler WSA011KWL001KWZ007 (ohne
    EM-Gegenstück) sitzt **in Reihe** im Hauptstrang dahinter. EM-Nummern (KWZ0xx im
    EM-Namen) und Plan-AKS-Nummern sind **verschiedene** Zählungen.
22. **Energiemanager** (0.10.0, `em.py`, `routers/em.py`): Optionen `em_url/em_benutzer/
    em_passwort` (password-Typ; run.sh gibt nur URL + Benutzer aus, Passwort nie in Log,
    Fehlermeldungen oder Browser). Login `POST /api/v1/auth/login` → Token bis
    `expires_in − 120 s`, bei 401 einmal neu. `GET /api/v1/meters/tree` (Zählerbaum),
    `GET /api/v1/analytics/timeseries` (monthly/hourly). **Falle**: die Zeitreihe liefert
    **kWh**, umgerechnet mit `CONVERSION_FACTORS` des EM (m³ × 10,3, l × 9,8, kg × 4,8,
    MWh × 1000) → `_wert` teilt zurück, wenn der Zähler eine andere Einheit hat.
    Zuordnung Bauteil ↔ EM über Feld „EM-Zähler“: `schluessel` (Teil vor „ - “, ohne
    Klammern/Leerzeichen, groß) gegen Name/Nummer, sonst eindeutige Zählernummer.
    Kennzahlen: 12 Monate vs. Vorjahr, Unterzähler laut EM-Baum, Rest, Grundlast =
    Tagesminimum der Stundenwerte (≥ 20 h) der letzten 28 Tage vs. 364 Tage früher
    (Median der letzten 7 bzw. des Vorjahres). Cache 1 h, nach Fehler 60 s Pause.
    **Laufzeit** (0.10.1): der echte EM rechnet jede Reihe einzeln aus den Ablesungen
    (+ Suche nach eingefrorenen Zählerständen), auf HA 0,4–4 s je Zähler und Anfrage – alle
    18 EPH-Zähler samt Unterzählern in **einer** Anfrage lief in den 30-s-Timeout. Jetzt:
    Anfragen zu höchstens `PAKET` = 4 Zählern, Timeout 60 s, Zwischenspeicher **je Zähler**
    (`_je_zaehler`, Schlüssel (art, id, Tag)), Übersicht `/api/em/werte` → `em.vorladen`
    (Hintergrund-Thread) antwortet 202 `{zustand: laedt, fertig, gesamt}`, Client
    (`app.ladeEmWerte`) fragt alle 3 s nach und zeigt den Fortschritt. Die Karte eines Zählers
    (`/api/em/zaehler/{id}`) bleibt synchron (ein Zähler + Unterzähler). Auf HA erstes Laden
    61 s für 49 Reihen (22 Zähler-Bauteile + EM-Unterzähler).
    **Dauerlauf** (Rico) nur bei Unterzählern. 0.10.2 („hat EM-Eltern oder Zähler davor im
    Netz“) machte bei EPH **alle** Zähler zu Unterzählern – auch die 7 Bereichszähler am
    Kaltwasserverteiler 7.OG hängen im EM unter einem (echten) Hauswasserzähler. Seit 0.10.3
    `routers/em.ist_unterzaehler`: ≥ 2 echte (nicht virtuelle) EM-Zähler darüber
    (`em_eltern`, zyklensicher); Netz zählt nicht. Karte zeigt „Im EM unter“ (`em_eltern`).
    Tests mit Fake-EM (`tests/test_em.py`), nie echte EM-Daten im Repo.
23. **Gewerke + Ebenen** (0.11.0, Migration v6): Rico – mit weiteren Gewerken war in 3D
    nichts mehr zu erkennen (Pin-Wald über allen Etagen, alle Leitungen, Geschoss-Chips).
    `gewerke.py` ist die einzige Quelle (Szene liefert `gewerke`, `medien_gewerk`,
    `art_gewerk` an den Browser): Schlüssel `san hzg rlt klt elt fm foer nutz msr bau sonst`
    (DIN-276-KG 41…48; `fm` Fernmelde/IT seit 0.16, s. 29). Freitexte wurden per `sql_normalisiere` (dieselben Regeln wie
    `normalisiere`, Test vergleicht beide) umgestellt, **HLS → san** (Bestand war Wasser);
    AKS-Anlagen bekommen das Gewerk aus `aks_katalog.kg`. Wirksames Gewerk je Bauteil
    (`fuer_bauteil`, `Zuordnung`): `bauteile.gewerk` (Hand) > Anlage (geerbt, zyklensicher) >
    `gewerk_netz` (Medium des angedockten Netzes, erstes nach `MEDIEN`-Reihenfolge) > Typ >
    `sonst` (Anlage vor Netz seit 0.15, s. 28). `gewerk_netz` schreibt `fluss.abgleichen` per direktem UPDATE **ohne**
    `version`/Historie (sonst 409 beim Bearbeiten nach jedem Abgleich); nach der Migration
    einmal `plane_gewerke` (30 s nach Start). Modelle nehmen nur Schlüssel oder leer (422).
    **Client**: `#geschoss-leiste` (Flex-Geschwister von `#buehne`, oberstes Geschoss oben,
    Auge = `stapel: eigene`, Fuß mit Stapel + Abstand; Handy: `#btn-geschoss` klappt sie als
    Overlay auf, Auswahl schließt). Fenster `#ebenen`: Gebäude (`geb:waende|grundriss|
    details|raeume|tueren` → `viewer.setzeGebaeudeEbenen`), Gewerke (dreistufiger Haken,
    aufklappbar zu `med:<medium>` und `typ:<gewerk>:<typ_id>` – Paar, weil derselbe Typ in
    mehreren Gewerken vorkommt), Anzeige. localStorage `ebenen_layer` = ausgeschaltete
    Schlüssel (ersetzt `leitungen_aus`, `zeige_raeume`, `zeige_tueren`, `zeige_leitungen`;
    `#btn-filter`/`#btn-leitungen` sind weg). Leitungen geladen wird nur, was ein Gewerk an
    hat. Pins anderer Geschosse nur mit `pins_andere` (Standard aus); Auswahl,
    hervorgehobene und Kette bleiben sichtbar (`overlay.aktualisiere`).
    **0.14.1** (Rico, nach dem EPH-Import Heizung/Kälte/Lüftung: „so ist das System nicht mehr
    bedienbar“ – Pin-Wald): Teilschalter je Gewerk `bt:<g>` (Pins) / `lt:<g>` (Leitungen) und für alle
    `bt:*` / `lt:*` (`main.js bauteileAn/leitungenAn`, `gewerkeAus` an den Viewer = alle Gewerke ohne
    Leitungen). Ausgeblendete Pins zeigt das Overlay trotzdem, wenn sie gewählt, hervorgehoben
    (Anlage, Netzbereich) oder in der Kette sind – vorher nur die Auswahl.
24. **Zählerschema** (0.11.0, ersetzt die Zählerliste im Panel): `GET /api/em/schema` – Knoten
    `b<bauteil>` aus `fluss.zaehler_bereiche(geometrie=False)` + EM-zugeordnete Zähler-Bauteile
    **desselben EM-Teilbaums** (Wurzel per `em_eltern`; Netz hat Zähler, aber keiner ist
    zugeordnet → keine) + `em:<id>` für echte EM-Vorfahren ohne Bauteil. Eltern: nächster
    EM-Vorfahr, der Knoten ist (EM-Baum maßgeblich), sonst Netz-Eltern. `still` = ohne EM,
    `teile ≤ 1` und nur stille Kinder. `/api/em/werte` liefert dazu `vorfahren` (Kennzahlen
    der EM-Vorfahren; `vorladen` nimmt deren Kinder mit, sonst stimmt „ungezählt“ nicht).
    `zaehlerschema.js`: eigenes Baum-Layout (nicht `schema.js lege`, das ist für Fließgraphen
    mit Zyklen): Tiefe = Spalte, Blätter untereinander, Eltern mittig, Zweig wird nach unten
    geschoben, wenn der Eltern-Kasten sonst über den vorigen ragt; Elemente in Vorordnung
    (Tab-Reihenfolge). Stille Geschwister ab 2 → „+ n weitere“; ab 0.11.1 außerdem Plan-Zähler
    ohne EM im ganzen Zweig ab `PLAN_GRUPPE_AB` = 6, wenn Eltern oder Geschwister im EM stehen
    → „+ n Plan-Zähler ohne EM-Werte“ (EPH: ~50 ZAE001LST010/026-Zähler unter KWZ065 = 4800-px-
    Spalte). Ohne EM ringsum (0.11.2, EPH-Warmwasser: 37 WWZ als Wurzeln, keine Netz-Eltern) bleiben
    die `PLAN_ZEIGEN` = 5 größten (nach `teile`) stehen, Rest ab 3 → „+ n weitere Plan-Zähler“.
    Vorauswahl klappt den Weg auf (`oeffnePfad`). Antippen →
    `viewer.hebeZaehlerHervor(Set)` mit den Indizes des ganzen Zweigs. Panel `.breit`
    (PC min(820 px, 60 vw), `panel.zeige` setzt es zurück). Aus der Karte
    (`app.zeigeZaehlerschema({bauteilId})`): Zähler ohne Netz → 404 von
    `/api/netz/zaehler` → erstes Medium (der 404 steht dann in der Browser-Konsole, harmlos).
25. **Heizung + Kälte** (0.12.0, keine Migration): EPH-Plansatz `420 Heizung - Wärme/DWG` (28 DWG
    UG02…OG25) enthält KG 422/423 **und** 435 (Kälte) sowie 471 (Kühlräume); Layer
    `<Bereich>_<KG>_<VL|RL>_<System>` (STATISCH, DYNAMISCH, FUSSBODENHZG, FERNWAERME; 6-12, 16-19_KUEHLDECKEN,
    KVS, ELBWASSER …), auch mit „-“ statt „_“. `medien.medium`: VL/RL + KG 43x oder Kälte-Glied →
    `kaelte_vl`/`kaelte_rl` (Einträge ohne eigene Namensglieder, nur über die Regel; vorher wurde alles
    435 zu Heizung VL/RL), `KAELTEMITTEL` oder `SL`/`FL`/`DL` neben einem …KUEHL…-Glied → `kaeltemittel`,
    `BEGLEIT*` (Heizband) → kein Medium. Dämmung auch ohne Trenner (`…TIEFKUEHLUNGISO`) → aus.
    `fluss.PAAR` (hzg_rl → hzg_vl, kaelte_rl → kaelte_vl): Zählerbereiche auch im **Rücklauf** (Teilbaum
    von der Wurzel aus = dieselben Verbraucher), `zaehler_bereiche`/`zaehler_von`/Schema führen beide
    unter dem Vorlauf-Schlüssel („Heizung“/„Kälte“, ein Index-Raum für die Farben); Netz-Eltern nur
    innerhalb desselben Netzes. EPH: WMZ/KMZ etwa je zur Hälfte an VL und RL.
    **Ein Plan, mehrere Gewerke**: Szene liefert je TGA-Plan `gewerke` (`gewerke.fuer_plan`: Gewerke der
    `leitung`-Layer, ohne Medium = Planart). Client lädt einen Plan, solange **eines** davon an ist
    (`main.js planAn`), und zählt ihn bei jedem dieser Gewerke (sonst stand „Lüftung / Kälte“ ohne
    Leitungen da und Heizung aus nahm die Kälte mit).
    **Zähler nur als Kennzeichnung** (EPH-Heizung: kein einziger WMZ/KMZ hat einen AKS-Datenblock, das
    Etikett liegt 0,7–4 m neben dem Rohr – außer Reichweite von `NAH`): `aks_import._zaehler_symbole`
    setzt sie auf das nächste Zählersymbol (Datenblock ohne AKS, Produkt „…zähler“, Mengenzähler ↔
    WMZ/KMZ) ≤ `ZAEHLER_SYMBOL_M` = 5 m, Paare global nach Abstand, je Symbol einmal; belegte Symbole
    werden keine Armaturen. Bericht `zaehler_am_symbol`. Viele Zähler haben gar kein Symbol (EPH UG01/EG:
    CATS-Proxy ohne Datenblock) → bleiben am Etikett, docken oft nicht an.
    **Lesezeit**: EPH-Heizung OG07 (18 000 Proxys, die Hälfte Dämmung) brauchte lokal 488 s – auf HA
    über dem alten Timeout 600 s. Profil: ~50 % `ezbbox.extents(msp)` (zerlegt jede Proxy-Ersatzgrafik
    ein zweites Mal, nur für die Abflach-Toleranz) → jetzt ohne Proxys; Rest fast nur ezdxf, das je
    SHELL ein POLYLINE-Polyface mit VERTEX-Objekten baut und `optimize()` → `_Ersatzgrafik.shell` liefert
    nur die Punkte (`shell_punkte`: je Fläche ≤ 4 Ecken, auf 6 Stellen zusammengefasst, Reihenfolge wie
    ezdxf; Test vergleicht mit ezdxf). Alt gegen neu an EPH-Heizung OG07/OG08, Wasser EG, Architektur OG07:
    Layer, Höhen, Netzteile identisch; OG07 788 → 59 s, Wasser EG 93 → 28 s. `GN_KONV_TIMEOUT` 1800 s.
26. **Lüftung** (0.13.0, keine Migration): EPH-Plansatz `430 Lüftung/DWG` (28 DWG UG02…OG25, 8–51 s
    je Plan lokal). Layer `<Bereich>_43[1-4]_<Luftart>` → Medien `zuluft`, `abluft` (auch FETTABLUFT,
    SPUELLUFT), `aussenluft`, `fortluft` (vor `abluft`: `ABLUFT-FORTLUFT`, auch Tippfehler `FOLUFT`),
    `umluft`, `entrauchung` (nicht `…ENTRAUCHUNGSZONEN`); alle Gewerk `rlt`. `luft` bleibt Rückfall.
    `…PROMAT` (Brandschutzbekleidung) → aus wie Dämmung. Fluss: Zu-/Fortluft Versorgung, Ab-/Außen-/
    Umluft/Entrauchung Rücklauf; Wurzel über `ERZEUGER` + „ventilator“ (Typname aus dem Katalog).
    **Kanäle als Umriss**: CATS-Rechteckkanäle haben Flanschrahmen und sind oft fast würfelig – die
    Rohr-Regel (Länge > 3 r) traf nur ~50 %, Achse und Umriss gemischt. Proxys der Klassen
    `CATS_LUFT_|CTS_AIR_|CTS_CLLUFT_` (`_UMRISS_KLASSE`, Klasse des äußersten Proxys) → immer konvexe
    Hülle (`netz_draufsicht(umriss=True)`); nur Anzeige, das Netz nimmt die Rohpunkte.
    Seit 0.14.0 als **Kasten** (Rico: „Kanäle nicht dreidimensional“): Umriss auf tiefstem und
    höchstem z, senkrechte Kanten nur an Ecken mit Knick ≥ 30° (`_ecken`; runde Kanäle: 4 Kanten),
    flache Teile bleiben ein Umriss. EPH-OG07 H_432_ZULUFT 19 000 → 46 000 Segmente (alle Kanten
    wären 56 000). In 2D gestaucht = Umriss wie vorher. Braucht „Neu umwandeln“ der Lüftungspläne.
    **Netz**: 93 % der Kanalstücke berühren ein Nachbarstück auf 2 cm (gemeinsame Punkte reichen);
    Zuluft 28 000 Kanalteile in ~1200 Teilnetzen, 82 % in Teilnetzen ≥ 20 Teile (viele getrennte
    Anlagen). Die vielen „Wurzeln“ sind Geräte anderer Luftarten (OBJEKT gehört zu jedem Medium der KG).
    `rohrnetz.GERAET` + `BRANDSCHUTZ` (Klappen auf `…_SUELA_BRANDSCHUTZ`).
    **Nur Kennzeichnungen**, kein einziger Datenblock (EPH-Lüftung), Etikett 0,5–2 m neben dem Bauteil:
    `aks_import._kennz_am_bauteil` setzt dreistufige AKS mit Kürzel aus `KENNZ_KLASSE` (BSK, ERK, JSK,
    VEN, VVS, FIL, ERH, KUH → Regex auf die CATS-Klasse) auf die Mitte des nächsten passenden Objekts
    aus `netz.npz` ≤ `KENNZ_BAUTEIL_M` = 2,5 m (global nach Abstand, je Objekt eine AKS), Höhe = mittleres
    z (`plan_hoehe`). Der Fund trägt `daten = {"KLASSE": …}`, damit er vor den Etiketten gewinnt.
    Bericht `am_bauteil`. EPH lokal: 3774 Bauteile (1775 BSK, 574 ERK), 2727 am Objekt.
    **AKS-Nummer** auch zwei Ziffern + Buchstabe (Form `RDA07C`, auch Heizungs-Regelventile): vorher fielen
    709 Lüftungs-Etiketten und ~100 Heizungs-Regelventile als „unlesbar“ weg.
27. **Kälte eigenes Gewerk** (0.14.0, Migration v7, Rico: Kälte und Lüftung einzeln einblenden):
    `klt` neben `rlt` (vorher „Lüftung / Kälte“). Medien `kaelte*` → klt, Luftarten → rlt, `tga-klt` → klt.
    KG 430 ist mehrdeutig: alte DIN 276 (EPH) 434 = Prozessluft, 435 = Kälte; neue DIN 434 = Kälte →
    `aus_kg(kg, name)`: 435 oder Anlagenname mit „Kälte/Kühl…“ (nur 43x) → klt, sonst nach KG.
    **Teilanlagen erben** im AKS-Import Gewerk und Farbe der Anlage (sonst wurde ein „Kühler“ im
    RLT-Gerät Kälte bzw. eine Teilanlage der Kälteanlage Lüftung). v7: oberste Anlagen `rlt` mit
    Name/Katalog-KG 435 → klt, Teilanlagen per `WITH RECURSIVE` nach; `gewerk_netz` frischt
    `plane_gewerke` nach dem Start auf (`main.py`: `vorher < 7`). Bauteiltypen bleiben (Typ ist nur
    Rückfall nach Netz und Anlage). Alias „Lüftung / Kälte“ → rlt.

28. **Netzprüfung Heizung/Kälte/Lüftung** (0.15.0, keine Migration, Rico: „Verbindungen prüfen wie beim
    Wassernetz“). Befund EPH (lokal = HA): Rohre Heizung/Kälte gut (96–97 % in Teilnetzen ≥ 20 Teile, Kälte-VL
    ein Netz UG02–OG25; Flansche Ø 39 cm in der Kältezentrale bleiben offen, eine Ende↔Ende-Regel brachte
    +0,1 % → weggelassen). Drei Änderungen:
    **A – Kanal über die Decke** (`rohrnetz.kanal_uebergaenge`): die Rohr-Regel misst von der Achse
    (≤ 6 cm), Kanalpunkte liegen an den Ecken (70 × 56 cm → 40–50 cm). Offenes senkrechtes Ende eines
    Kanalteils (`Teile.kanal` = Leitungsteil mit `medien.KANAL_KLASSE`, gemeinsam mit der Kasten-Anzeige)
    oben im Geschoss ↔ jedes Teil darüber mit Punkt < `UNTEN_BIS` in seiner **Endfläche** (Punkte ± 5 cm
    um die Endhöhe, + `SPALT`), und umgekehrt; Endflächen > 2 m sind kein Schacht. `ende_offen` prüft bei
    Kanälen die Endfläche statt 7,5 cm um die Achse – vorher galten an den Ecken angeschlossene Kanäle als
    offen (falsche Versatz-Kanten: Zuluft unsicher 84 → 28). Erste Fassung (ganze Grundfläche, Geräte als
    Start) verband Deckenauslässe darunter und 2,5-m-Formteile → verworfen. EPH: Zuluft mehrgeschossig
    35 → 40 %, Abluft 31 → 36 %, Entrauchung 19 → 31 %, Rohre unverändert; Aufbau lokal 164 → 185 s.
    `rohrnetz.REGELN` geht in die Netz-Prüfsumme (`netz.auftrag`) → nach dem Update „veraltet“.
    **B – Gewerk: Anlage vor Netz** (s. 23): 1607 von 6080 EPH-Bauteilen mit Anlage bekamen vom nächsten
    Netz ein fremdes Gewerk (Kälte-WMZ am Kanal → Lüftung, Filter am TW-Rohr → Sanitär).
    **C – Andocken Luft/Wasser getrennt** (`gewerke.luft_vorgabe`/`andock_vorgaben`, `fluss.andocken`,
    `netz.bereich`): Typ `(aks-)?bsk|erk|jsk|ven|vvs|kvs|fil|rlt` in einer Lüftungsanlage (oder ohne
    Anlage-Gewerk; Hand-Gewerk zählt wie die Anlage) dockt nur an Luftnetze, alle anderen nie. Luftart aus dem
    ersten Anlagennamen (innerste zuerst: „Zuluftanlage“, „Abluftkanal“, „Außenluft“ …) geht **vor dem
    Abstand** – Lüftungsgeräte (OBJEKT) sind Knoten in jedem Luftnetz, bei Gleichstand gewann alphabetisch
    „abluft“ (183 von 266 EPH-Ventilatoren, auch Zuluft). Vorher dockten Ventilatoren auch am Trinkwasser
    (ganzes TW-Netz als „Bereich dahinter“). Erhitzer-Pumpen/-Ventile (PUM/RGV in RLT-Anlagen) bleiben an der
    Heizung. Ausdrücklich gewähltes Medium in `bereich` gilt ohne Filter. Lage-Cache-Schlüssel enthält
    einen Fingerabdruck der Anlagen (Name/Gewerk/Eltern steuern das Andocken).
    Offen: Heizung hat keinen Hauptzähler-Bereich (72 WMZ alle Wurzeln, an RLT-Erhitzern); Kälte-Hauptzähler
    erreicht 8272 von 8633 Teilen nur über einen unsicheren Schachtübergang (Stelle nicht gesucht).

29. **Starkstrom: Ebenen je Kostengruppe, Verteiler, Zuleitungen** (0.16.0, Migration v8, Rico: „jede
    Kostengruppe sollte auf einem eigenen Layer liegen“). EPH-Plansatz `440 Starkstrom/DWG` (29 DWG, ~20–35 s
    je Plan lokal): Layer `<Bereich>_<KG>_<Thema>` (`H_445_BELEUCHTUNG`, `A_445_SICHERHEITSBEL`,
    `K_444_INSTALLATIONSGERAETE`, `…_EIB-INSTALLATION`), **keine Proxys** → kein Netz, keine Höhen.
    **Ebenen je KG** (`medien.KG_EBENEN`, Schlüssel `kg441`…`kg489`, `kg445s` = Sicherheitsbeleuchtung
    – Rico wollte sie getrennt): `medien.medium` prüft KG 44x/45x/48x **vor** den Medium-Gliedern (sonst
    machte „TW“ in einem Elektro-Layer Trinkwasser), unbekannte KG → „…9 sonstiges“. Rolle `leitung` auch
    für Geräte-Layer (Leuchten, Steckdosen sind dort die Ebene); `nur_ebene` → `rohrnetz` nimmt sie nicht.
    Gewerk aus der KG (`MEDIUM_GEWERK`), Client: `KG_GEWERKE` → „Plan-Ebenen“/„Kostengruppen“ statt
    „Leitungen“, Reihenfolge nach Name. **Fernmelde/IT** eigenes Gewerk `fm` (KG 45x, Rico), v8 stellt
    Anlagen mit Katalog-KG 45x (+ Teilanlagen) von `elt` um; Planarten `tga-fm`, `tga-msr` neu.
    **Eingebundener Verteilerplan**: jeder Geschossplan enthält den gebundenen XREF `HTS-…-Verteilerplan`
    (NSHV 443, Unterverteiler/Trassen 444, 45x-Verteiler). `schlage_vor_tga(…, art)`: `$0$`-Layer der Form
    `<Bereich>_<KG>_…` mit KG im Gewerk der Planart bleiben an (Architektur `A-WA-…`, `412_inv-…` und
    fremde KG aus). `medium()` nimmt bei `$0$` nur den Layer hinter dem Präfix.
    **AKS im XREF**: `lese_aks` liest eine Ebene tief in Blöcken mit `$0$`-Objekten (Kopie + `matrix44`,
    nur passende Objekte, EPH-OG07 0,14 s), Handle `<Einfügung>/<im Block>`; dazu `beschriftungen` = Texte
    auf `verteil|nshv|schaltanlage`-Layern (EPH: Konzert-HV stehen nur auf `K_443_SCHALTANLAGEN-KONZERT`;
    ohne sie bekam NSA001NHV003 die 8,5 m entfernte „06-A1D-GV“). `ort_text` streift „-A-“/„-07“ ab.
    **Verteiler als Bauteile** (`aks_import`): zweistufige AKS, deren Teilanlage im Katalog „…verteil…“
    heißt (Anlage KG 44x; ohne Katalog UNV/NHV), werden Bauteile (Typ `uv`/`hv`, Kennung = AKS) – auch mit
    Komponenten darunter (GA: Leckage im UV). Beschriftung ↔ AKS global nach Abstand ≤ 3 m, Rest ≤ 10 m mit
    Warnung; Name „07-A1S SV-Allg.“, Felder `Verteiler` = 07-A1S, `Einspeisung von` = 06-A1S-HV (aus
    „Zul. [E30] aus [UV-]…“; beide in `PLAN_FELDER`). Namensregeln (`_VNAME`): „06-A1S-HV-Allgemein“ → 06-A1S-HV,
    „13-K2S-SV-Konzert“ → 13-K2S, „06-W1A HV“ → 06-W1A-HV (sonst zwei Bauteile für einen HV). Die Abstands-
    paarung bleibt bei 10 m: EPH-OG07 UNV018…021 = 07-A1A…A4A fortlaufend, 018 steht 9,7 m neben „07-A1A“. Beschriftungen ohne AKS auf Strom-Verteiler-Layern
    (`(unter|haupt)verteil|nshv|schaltanlage|sicherheitsbel`, nicht ISN/Daten/Antenne/BSK) mit passender Etage → Bauteil
    je Name (`quelle plan:<geschoss>:<handle>`, Zähler `verteiler`). **Zuleitungen**: `fluss.zuleitungen`
    (eindeutige Namen, `verteiler_schluessel`: „UV 07-a1a“ = „07-A1A“) → `abgleichen` mit Quelle `plan`
    (nach Netz, vor EM; Ausnahmen/Hand-Vorrang wie beim Netz). Stromzähler stehen **nicht** in den Plänen
    (Katalog: ELZ nur bei NSHV/NEA/HMA; Grundrisse und GA-Stichprobe ohne Zähler) → EM-Zähler ans UV-Bauteil.
    GA-Pläne (480): nur KG 480 mit Themen-Layern (Feldgeräte, Schaltschrank, Einzelraumregelung) – je KG
    eine Ebene reicht dort nicht → Themen-Ebenen (s. 34).

30. **Legenden als Bild** (0.17.0, Migration v9, Rico: Legende „als Infofenster“, Wahl „DWG als Bild“): Tabelle
    `legenden` (je Gebäude, `gewerke` = JSON-Liste, Status wie Pläne), Dateien unter `/data/legenden/<id>/`.
    `cad/legende.py` (Unterprozess wie der Worker, `jobs.starte_legende`): DWG → DXF → ezdxf-Zeichnungs-Addon
    `SVGBackend`, Hintergrund **schwarz** (Planfarben sind dafür gewählt, ACI 7 = weiß; mit weißem Hintergrund
    gingen Texte verloren), Modellbereich, bei < 20 Objekten das größte Layout. Texte werden Pfade → Schrift
    nötig: im Container `font-dejavu` (ezdxf fällt von Arial auf DejaVu Sans Condensed zurück; Dockerfile prüft
    das). Striche: `vector-effect: non-scaling-stroke`, 1–4 px relativ zur dünnsten (sonst verschwinden sie
    beim Einpassen). Ausgeliefert als `legende.svg.gz` mit `application/octet-stream` + `attachment` (nie als
    SVG-Dokument im HA-Ursprung); der Browser entpackt per `DecompressionStream` und zeigt ein `blob:`-`<img>`
    (CSP `img-src blob:`; Skripte in SVG-Bildern laufen nicht). EPH-Starkstrom-Legende: 7 MB SVG / 0,7 MB gz,
    4 s, 155 m breit bei 1:1 → lesbar ab ~10 000 px Bildbreite; `legende.js` erlaubt bis 24 000 px (Browser
    zeichnen SVG-Bilder kachelweise als Vektor). Szene liefert `legenden` (nur fertige), Knopf „Legende“ im
    Gewerk-Kopf des Ebenen-Fensters; Fenster über allem (auch der Verwaltung), Zoom Knöpfe/Strg+Rad/zwei
    Finger (`touch-action: none`, Ziehen selbst), PC verschieb- und größenveränderbar, Handy Vollbild.

31. **Höhen aus Deckenspiegeln** (0.18.0, Migration v10, Rico: „sind da die Höhen drin? dann können auch Leuchten …
    in der Höhe positioniert werden“). Planart `deckenspiegel` (nicht im Modell, nicht im AKS-Import, **immer aktiv** –
    EPH-OG08 hat zwei). `cad/koten.py` (im Worker → `koten.json`, `meta.koten`): **Kotenblöcke** (EPH
    `l-text-mst-höhenkote`) = kleine Tabelle aus Attributen, Zeilen über die lokale y-Lage (Toleranz halbe
    Texthöhe, Drehung beachtet), Bezeichnung DS/UKRD/UKAD/LH/OKFF/OKRD + Wert in derselben Zeile – die
    Attribut-**Namen** passen nicht zum Inhalt, nur der Text zählt. OKRD im Block = Rohdecke **unter** dem
    Fußboden (OKFF − Aufbau). **Texte** („UKAD +21.512“, „VK STB-Decke 30cm / UKRD +24.125“, „STB … UK +x“): OKRD
    dort = Decke darüber → ignoriert. Werte absolut (m ü. NN), plausibel −50…300.
    `hoehen.py`: OKFF je Geschoss (`okff_wahl`) = Wert mit den meisten Stimmen ± 5 cm über Blöcke **und**
    Texte, Gleichstand → mehr Blöcke (Kopien aus dem Nachbargeschoss sind Einzelstücke; der reine Modus entschied bei
    Gleichstand nach der Reihenfolge); ohne OKFF: häufigste OKRD + Median-Aufbau (Blöcke mit beidem, sonst 0,15). Bezug = Geschoss
    mit `hoehe_m` 0 und OKFF; Vorschlag Höhe = OKFF − Bezug-OKFF, Geschosshöhe = Abstand zum **unmittelbar**
    nächsten Geschoss (1,5–12 m; sonst übersprang sie fehlende Geschosse). **Übernahme nur auf Knopfdruck**
    (`POST /api/hoehen/uebernehmen`). Deckenhöhe = UKAD, sonst UKRD der nächsten Kote ≤ 12 m, relativ zur OKFF,
    plausibel 1,8–40 m (Säle); **ohne eigene OKFF** (Bezug + `hoehe_m`-Differenz, also Platzhalter-Höhe!) nur bis
    Geschosshöhe + 0,5 m – sonst hingen Leuchten bei Platzhalter-Höhe rund 30 m über dem Boden. Geschoss-PATCH
    von `hoehe_m` baut dann die Decken-Ebenen neu. Ohne Kote in Reichweite: Median des Geschosses
    (`DeckenFeld`). **Plan-Ebenen an der Decke** (`medien.DECKEN_MEDIEN` = kg445, kg445s, kg454, kg456): in
    `baue_ansicht` bekommen Leitungs-Layer **ohne** eigene Höhe z = Decke − 5 cm (GNV1 `z0` wie Rohre); neuer
    oder gelöschter Deckenspiegel baut die TGA-Ansichten des Geschosses neu (`ansichten_neu`). **Bauteile**:
    `bauteiltypen.an_decke` (v10 vorbelegt per Name: Melder/Leuchte/Lautsprecher/Bewegung, nicht Hand-/
    Druckknopf; AKS-Import legt neue Typen mit `an_decke_vorschlag` an); `POST /api/hoehen/bauteile` setzt
    Bauteile solcher Typen auf z = Decke − 5 cm, nur wenn z = 1,0 und die Historie keine Hand-Änderung von `z`
    hat (wie 17), mit `version`+1 und Historie „Höhe aus Deckenspiegel“. Verwaltung: Abschnitt „Höhen aus
    Deckenspiegeln“ (Tabelle je Geschoss, Vorschläge farbig), Badge „Koten n“ am Plan, Haken „Decke“ bei Typen.
    EPH-Deckenspiegel: untere Geschosse mit Kotenblöcken samt OKFF, die oberen **ohne OKFF** (nur UKAD/UKRD-Texte)
    → Höhen dort von Hand (Schnitt). INSUNITS mm, aber in m gezeichnet (Einheit aus der Ausdehnung, s. 3); gleiches
    Koordinatensystem wie die TGA-Pläne. Lokal mit Starkstrom geprüft: Leuchten-Ebenen meist 2,4–3,7 m über dem
    Boden, hohe Hallen mehr; Umwandlung 23–37 s je Deckenspiegel.

32. **Elektrogeräte als Plan-Objekte** (0.19.0, Migration v11, Rico: „warum sind die Elektrobauteile wie Lampen
    nicht klickbar? Die Verbindungen kannst du über die Bezeichnungen herstellen“). Wahl: **Plan-Objekte** wie die
    Türen (ein großes Haus hat zehntausende Geräte – als Bauteile ein Pin-Wald und Kennungen ohne Nutzen), auch
    **ohne Stromkreis** anklickbar. `cad/geraete.py lese_geraete` (im Worker → `geraete.json`, `meta.geraete`):
    INSERTs der obersten Ebene auf Layern mit KG-Ebene (`medien.medium` → `kg44x/45x/48x`), ohne AKS-Kennzeichnungen/
    Datenblöcke, höchstens `MAX_GERAETE`; Attribute bleiben roh. Stromkreise aus den Attributen
    `SKN`, `SKN1`, `SKN2` …, Verteiler = Stromkreis ohne die letzte Gruppe (`_VERTEILER`: Etage + Code, „UV “-Präfix und
    -UV/-HV/… dazwischen erlaubt). Name aus dem Blocknamen (`anzeige_name`: Inst_SD_2fach → „Steckdose 2-fach“,
    Leuchtentyp + Ebene → „Leuchte L12“). Tabellen `geraete` + `geraet_kreise` (je Stromkreis eine Zeile, Index auf
    Stromkreis und Verteiler); geschrieben in `jobs.aktualisiere_ansicht` (`geraete.plan_uebernehmen`) bei jedem
    Ansichtsbau – also auch nach Layer-Rollen (Rolle „aus“ = keine Geräte) und Deckenspiegeln (z an der Decke wie die
    Ebene, sonst NULL = auf dem Boden); inaktive Pläne fallen weg, Plan löschen = CASCADE.
    **Verbindung**: `geraete.Verteiler` = UV-Bauteile nach Feld „Verteiler“ (`verteiler_schluessel`), Stromkreis-
    Verteiler genau, sonst eindeutig ohne Zusatz (01-X1A → 01-X1A-HV), mehrdeutig → keiner. API `GET /api/geraete?
    geschoss_id` (Kurzliste als Spalten), `/api/geraete/{id}` (Karte), `/api/geraete/stromkreis`, `/api/geraete/
    verteiler/{bauteil}` (Stromkreise der UV, Hervorhebung bis `MAX_HERVOR`); Suche liefert `stromkreise` (Präfix,
    ab 4 Zeichen mit Ziffer und „-“). Szene: je Geschoss `geraete` {n, stand} → Client lädt nur bei geändertem Stand.
    Als Bauteil übernommen (Formular vorbelegt, Feld „Stromkreis“) → `fluss.zuleitungen` legt UV → Bauteil an (Quelle
    `plan`, Notiz „Stromkreis … laut Plan“). Karte erkennt übernommene Geräte (≤ 0,5 m und gleicher Name/Stromkreis).
    **Client**: `overlay._geraete` – 14-px-Ringe (`.geraet`, Farbe der Ebene) erst ab `GERAET_PX` = 14 px/m, nur aktives
    Geschoss, höchstens 1500; Ebene aus → Geräte aus. Hervorhebung (`app.hebeGeraeteHervor`, Stromkreis oder ganze
    UV) zeigt die Geräte auf allen sichtbaren Geschossen (3D `stapel: eigene` über die betroffenen), Linien vom UV-Pin
    (`line.stromkreis`, nur beim einzelnen Stromkreis), übrige Geräte blass; „Hervorhebung aus“ im Ebenen-Fenster.

33. **Außenhaut** (0.20.0, Migration v12, Rico: „Fassadenabwicklungen dazu, dann können wir die Außenhaut korrekt
    darstellen“, „Fenster und Fassadenelemente können auch als Bauteile übernommen werden“). Tabelle `huelle` (je Gebäude
    ein JSON `gn-huelle-1`, `stand` = sha1[:12]). **Kein DWG-Import**: die Daten entstehen außerhalb (Abwicklung und
    Dachaufsicht ausgewertet, EPH-Datei bleibt außerhalb des Repos) und kommen als Datei über die Verwaltung
    (`PUT /api/huelle`); Höhenpunkte einzeln (`POST`/`DELETE /api/huelle/punkte`, Löschen mit Name gegen Verrutschen → 409).
    `huelle.pruefe`: Kante ≥ 3 Punkte (Duplikate ≤ 1 cm zusammengefasst, Schlusspunkt weg, Fläche ≥ 1 m²), Elemente z1 > z0
    und ≥ 5 cm breit, `unten` unter der Kante, Obergrenzen `MAX_*`. Dachfläche = **Delaunay** (Bowyer-Watson in numpy,
    Superdreieck 100× – bei 20× fehlten Randdreiecke) über Kante + Punkte, nur Dreiecke mit Schwerpunkt im Kantenring.
    **Keine Bruchkanten** → Grate als Punktreihe angeben (sonst sackt der First zwischen zwei Punkten durch).
    Szene liefert `gebaeude.huelle` (Zusammenfassung), der Client lädt `/api/huelle` nur bei neuem Stand (`main.js
    ladeHuelle`). `huelle.js`: Höhe per 4-m-Raster, `hoeheOderRand` (außerhalb: nächste Kantenhöhe ≤ 15 m – Plan-Linien
    knapp neben der Attika), `zMitte` (Median, Blickhöhe der Kamera). Viewer `setzeHuelle`: Dach (Deckkraft 0,6),
    Fassade von `unten` (sonst tiefstes Geschoss) bis zur Kante (0,22), Traufe, Element-Umrisse + unsichtbare Pick-Fläche
    (`colorWrite: false`). **Schnittebene** über dem höchsten sichtbaren Geschoss (sonst sieht man in 3D von oben nur die
    Hülle), ganz, sobald ein `auf_dach`-Geschoss sichtbar ist; bei Spreizung aus. **`geschosse.auf_dach`**: Plan-Ebenen ohne
    eigene Höhe (`linienObjekt`/`breiteLinien` mit `boden(x, y)`), Geräte und Pins (`viewer.bodenHoehe`,
    `overlay.weltHoehe`) liegen auf der Dachfläche, `bodenPunkt` trifft das Dach, Kamera blickt auf `zMitte`
    (`blickHoehe`). Die Leitungsdaten bleiben im Eintrag (`quelle`), damit eine neue Hülle sie neu legt.
    **Fassadenelement antippen** (`viewer.elementBei`; liegt das Dach davor → keins): Karte; Geschoss = höchstes
    Nicht-Dach-Geschoss mit `hoehe_m ≤ z + 0,5`, Pin 30 cm nach innen (`elementMitte`), Typ `fassade` (v12, Felder
    Fassade/Elementtyp/Nutzungsbereich); „schon übernommen“ = Bauteil im Geschoss ≤ 0,5 m mit „fassade“ im Namen.
    **Falle**: der Hinweis „noch kein Plan“ (`#leer`) lag über der ganzen Bühne und schluckte jedes Antippen – auch
    „Bauteil setzen“ in Geschossen ohne Grundriss (Dachaufsicht) → `pointer-events: none`.
    **Zuschnitt** (0.20.1, Rico: Detailschnitte neben dem Grundriss, z. B. EPH-OG12, standen in 3D als Wandfragmente
    herum, liegen auf denselben Wand-Layern; „können entfallen“, kein Schalter): `viewer.setzePlan` behält von
    Architektur-Strecken/-Dreiecken nur die mit einem Punkt in `huelle.innen` (Kantenring + 3 m, Maske 0,5 m,
    zeilenweise gerade-ungerade + Abstand zur Kante); `e.bbox` (Bodenplatte, Einpassen, TGA-Rahmen) wird auf den
    Maskenrahmen beschnitten. `hatPlan` vergleicht `e.schnitt` (Stand der Hülle) → neue/gelöschte Hülle baut die
    Grundrisse beim nächsten `ladePlaene` neu. Nur im Browser, die Plandaten bleiben vollständig.

34. **Gebäudeautomation** (0.21.0, keine Migration). EPH-Plansatz `480 Gebäudeautomation/DWG` (28 DWG UG02…OG25, mm,
    15–30 s je Plan lokal): nur Sammel-KG 480 mit **Thema** im Layer (`<Bereich>_480_<Thema>`), Architektur als gebundener
    XREF, MSR-Legende als Block. **Themen-Ebenen** (`medien.GA_THEMEN`, nur hinter Glied `480`, erster Treffer): `kg480feld`
    Feldgeräte, `kg480ezr` Einzelraumregelung, `kg480ss` Schaltschränke (E0 + E90 **eine** Ebene, Rico), `kg480bsk`,
    `kg480co`, `kg480hupe`, `kg480nach`, `kg480zone`, `kg480revi`; Rest `kg480` „sonstiges“, 481… bleiben KG-Ebenen. Gewerk
    über `kg[:2]` → msr. Client: Überschrift „Themen“ statt „Kostengruppen“. **Symbole** haben keine Attribute → Plan-Objekte
    wie die Elektrogeräte (s. 32); `anzeige_name(block, ebene, layer)`: GA-Kurzformen nur auf `kg48…` (Temp-F, LQ-F,
    SS 800x400 → „Schaltschrank 800 × 400“), Funktionserhalt `E30/60/90` aus den Layer-Gliedern als „(E90)“, anonyme Blöcke
    (`*U…`, `A$C…`) → Art der Ebene. Gerätekarte ohne Stromkreis-Abschnitt (Kürzel „GA“).
    **AKS** (nur Kennzeichnungen, keine Datenblöcke; ~20 je Plan mit Platzhalter statt Anlagennummer → unlesbar, gemeldet):
    ~2100 dreistufige, davon ~280 schon aus der Lüftung (Ventilatoren …). **Gewerk = Anlage** (Rico): Fühler/Wächter einer
    RLT-Anlage bleiben Lüftung, nur AMS/LST/ZEN… sind GA. **Schaltschränke** (`_ist_schaltschrank`: Teilanlage „…schaltschr…“
    einer Anlage KG 48x, ohne Katalog `SSS`) werden Bauteile wie die UV (s. 29; Teilanlage + Bauteil gleicher AKS, Typ
    `schaltschrank` msr), Feld `Funktionserhalt` (in `PLAN_FELDER`) und Name „… (E90)“ aus dem Layer des Symbols.
    **Etikett aufs Symbol** (`_kennz_am_symbol`, nach Zähler-Symbol und CATS-Objekt): Kürzel in `SYMBOL_ART` (RBG ↔
    Einzelraumregler, TPF ↔ Temperaturfühler, MEL ↔ CO-/Gasfühler, OSI ↔ Warntransparent …, Regex auf den Gerätenamen)
    → nächstes Plan-Objekt (`geraete`, Ebene `kg48%`, gleicher Plan) ≤ 1,5 m, Schrank ≤ 3 m; Paare global nach Abstand.
    Raumgeräte stehen 0,5 m neben dem Symbol (~90 % treffen), RLT-Komponenten 2–5 m ohne eigenes Symbol (bleiben am Etikett).
    Gerätekarte: Bauteil ≤ 5 mm neben dem Symbol gilt als übernommen, auch mit anderem Namen (`AUF_SYMBOL_M`).
    Lokal (6 Geschosse mit Starkstrom): 35 Schränke, 184 am Symbol, 876 neue Bauteile; in OG07 32 von 91 Symbolen belegt.
    **Zähler: keine** in den GA-Plänen (weder AKS noch Block noch Text) – Zähler kommen aus dem EM.

35. **EM-Zähler zuordnen** (0.21.1, keine Migration, Rico: „anhand der dahinterliegenden Bauteile oder versorgenden
    Anlagen zuordnen, im EM gibt es Beschreibungen“). Abgleich EPH: EM-Namen = Ort + AKS der **Zähleranlage**
    (ZAE…LST…WMZnnn, Nummer durchs Haus), Pläne meist AKS der **versorgten Anlage** (RLT…ZUA…WMZ001, KAE…KKS…WMZ001) –
    gleiche AKS nur bei wenigen; Raum allein ist mehrdeutig (Zentralen mit vielen Zählern je Raum). Die „Beschreibung“
    im EM ist das Feld `location` (zweite Zeile im EM-Zählerbaum, z. B. „Aufzugsräume 2.UG-04.OG“) – kommt
    schon über `/meters/tree` (`em.zaehler_liste` `ort`); `display_name`/`notes` liefert der Baum nicht (bräuchte
    `/api/v1/meters`). `em_zuordnung.vorschlaege`: Paare (EM-Zähler ohne Bauteil, nicht virtuell) × (Zähler-Bauteil ohne
    EM-Treffer) gleichen Mediums (EM-Art; Plan: letzte AKS-Stufe, WMZ in Kälteanlage = Kälte, sonst Gewerk; rlt/msr ohne
    Kürzel = Wärme oder Kälte mit −1). Punkte: Wörter aus Standort + Klartext des Namens (Stamm = 7 Buchstaben,
    Ort-Codes/Zahlen raus) gegen Raumnamen/Namen/Typen/Anlagen am Zähler und **dahinter** (`versorgt` bis zum nächsten
    Zähler, max. 3000), je Wort 3 × (1 − log df / log n) je Medium, höchstens 6; Wörter der EM-Eltern halb; Geschosse
    im Text (`2.UG-04.OG`, `EG bis 2.OG`, `OG03`) gegen Geschosse dahinter 3 × Jaccard, keine Überschneidung −1; Raum aus
    dem EM-Namen (`aus_stlb`) +3 (gleicher Bereich+Etage +0,5); gleiche Zählernummer bei Kennung `Z..nnn…` +4; EM-Elternzähler
    (zugeordnet) liegt im Netz davor +3. Ab 3 Punkten Vorschlag, global nach Punkten je Bauteil/EM einmal; „sicher“ ab
    6 Punkten und 2,5 Abstand. Verwaltung → **EM-Zähler** (nur mit EM): Tabelle mit Gründen, Alternativen, Übernehmen =
    Bauteil-PATCH des Felds (Historie, Abgleich), „Alle sicheren übernehmen“. `/api/em/liste` liefert jetzt auch
    `standort`, `eltern_id`, `virtuell`.
    **0.21.2** (Befund auf HA mit 0.21.1: 72 Vorschläge, 24 sicher – die sicheren stimmten, die „möglichen“ in den
    Technikzentralen waren Zufall: viele Kandidaten mit Raum + Geschoss = gleich viele Punkte): **Anlagennummer** im
    Standort-Text (`anlagen_im_text`: „RLT905“; zwei Ziffern = Kurzform → RLT095/RLT905/RLT950; „RLT904/908“ = zwei;
    keine Zähler-Kürzel/Zähleranlagen) gegen die eigene Anlage des Plan-Zählers (AKS der Anlagenkette + erste Stufe der
    Kennung, +5 bzw. kurz +3) oder Anlagen dahinter (halb); eigene Anlage derselben Art mit anderer Nummer −2. Der
    EM-Name zählt nur **ohne** Ort + AKS der Zähleranlage. Gleiche Zählernummer +6 (statt 4) – eine Anlage nur dahinter
    nahm sonst den Plan-Zähler mit gleicher Nummer weg. **Gleichstand** (gleich gute freie Alternative für denselben
    EM-Zähler oder freier anderer EM-Zähler mit gleichen Punkten für dasselbe Bauteil) → kein Vorschlag, `gleichstand`.
    Wörter von EM-Eltern mit > 8 Kindern (Sammelzähler „…erzeugung“) zählen nicht; Standort „NULL“ = leer.
    Lokal mit den HA-Daten (Szene + EM-Liste + Felder, Scratchpad) nachgerechnet: alt = HA (72/24), neu 54 Vorschläge,
    37 sicher, 29 Gleichstand; auf HA identisch (2026-12-16). 36 davon plausibel, einer zweifelhaft: der Raumname zählte
    als „Begriff“ zusätzlich zu „gleicher Raum“ und machte den falschen von zwei offenen Zählern im Raum „sicher“.
    **0.22.0**: Wörter des Raumnamens zählen nicht, wenn derselbe Raum schon zählt; „sicher“ nur mit sachlichem Hinweis
    (Anlage, Nummer, Begriff, Elternzähler – nicht Raum/Geschoss). Nennt der Text nur das Geschoss des gleichen Raums,
    gibt es feste +3 ohne eigenen Grund (sonst überholten Kandidaten anderer Geschosse die im Raum). Regelgruppe aus 36
    (`misst`/`gruppe`): deren Anlage/Texte zählen als eigene. Register des Zuluftgeräts (`register`): 2 = Kälte trotz
    WMZ, „KVS/WRG“ im Text ↔ 003 ±2 Punkte. Sondernummern im Text (RLTXY9, RLT 93a, RLT8+9). Lokal 48 sicher (37).

36. **Zusammenhänge** (0.22.0, keine Migration: `verknuepfungen.art` ist Freitext; Rico: „auch Bauteile, die miteinander
    Abhängigkeiten bilden“). Befund EPH: das Andocken hängte Fühler, Raumbediengeräte, Schalter, Schränke an das nächste
    Rohr (~1370 falsche „versorgt“) und Stromzähler an Wasser/Heizung → `gewerke.ohne_rohr` (Elektro/MSR/FM/Förder/Bau,
    Fühler/Wächter/Schalter/Antriebe nach Namen; Ventil/Klappe/Schieber/Pumpe/Zähler bleiben) → `andock_vorgaben` None.
    Wozu diese Teile gehören, leitet `zusammenhaenge.finde` ab – reine Rechnung auf Kennung + Raum + Etiketten:
    **Stapel** (Kennzeichnungen in gleicher Flucht ≤ 6 cm, Zeilen ≤ 20 cm; 98 % im selben Raum; nur gleichartige Teile im
    Stapel sagen nichts), **gleiche Nummer** in Teilanlage + Raum (7xx der GA-Pläne = 0xx; ohne Raum-Bedingung falsch:
    in Kanälen läuft die Nummer bloß durch), **Register** der Zuluft (ZUA: 001 ERH, 002 KUH, 003 WMT/Kreislaufverbund; dort gilt
    die Nummernregel für Ventile nicht), **Zone** (EZRnnn ↔ RULnnn, ab 100, gleicher Raum), zuletzt **Raum** als
    „vermutlich: …“ (1–3 Raumbediengeräte **einer** Teilanlage). Gegenprobe Nummer/Zone gegen Stapel: 688:11 bzw. 385:14.
    Arten `regelt ueberwacht schaltet_ab verstellt begrenzt misst gruppe`, `quelle='aks'`, **nie `versorgt`** – Kette,
    Schema, Zählerbereiche unberührt; `verknuepfungen_liste` (Szene/Schema/Plan) lässt sie weg (Tausende Striche), die
    Karte zeigt sie (`panel.zusammenhaenge`, Linien über `z.bezuege`). Hand geht vor (Paar, beide Richtungen), Gelöschtes
    in `verknuepfung_ausnahmen`, `gruppe` entfällt neben `versorgt`. Läuft im AKS-Import (gleiche Transaktion) und in
    `fluss.abgleich_jetzt`. **`fluss.REGELSTAND`** in der Zusammenfassung: nach einem Update mit anderen Regeln erhöhen →
    `plane_regelstand` leitet beim Start einmal neu ab. **Sondernummern** (`cad/aks._NR`): XY9, X01, 93a → 93A, 8+9, O → 0
    (beide Schreibweisen derselben Anlage kommen vor); `+` ist seitdem in Kennungen erlaubt (Etiketten, Scanner, `quote`).
    Lokal mit den HA-Daten: 4173 Zusammenhänge an 5342 Bauteilen, Bauteile ganz ohne Verknüpfung 8092 → 5620, +404 Bauteile
    aus 19 Anlagen mit Sondernummer; Abgleich ~12 s, Zusammenhänge < 1 s.
    **Nicht drin** (mit Rico vereinbart, später): Hotel Stromkreis → Zimmer. (Anlagennamen aus Plantexten: s. 38,
    Stromkreise für Durchlauferhitzer/Umluftkühler/Hygienespülung: s. 39.)

37. **Zähler nur am eigenen Medium** (0.22.1, keine Migration, `REGELSTAND` 3). Befund EPH: 27 Zähler hingen an der
    nächsten statt an der passenden Leitung (Kältezähler am Trinkwasser, Kalt-/Warmwasserzähler vertauscht).
    `gewerke.Vorgabe` (luft, luftart, zaehler) statt Tupel, `andock_rang(vorgabe, medium)` = None (verboten) oder Rang vor
    dem Abstand – dieselbe Funktion in `fluss.andocken` und `netz.bereich`. `zaehler_medium`: Feld „Medium“ (Freitext, von
    Hand änderbar) vor Kürzel; WMZ in Kälteanlage = Kälte, in Lüftungsanlage beides (Register 002 ist mal Kühler, mal auf
    Heizungs-Layer gezeichnet); unbekannt = keine Einschränkung. „Sonstige“ Leitungen nur ersatzweise. Gegenprobe: 17 der
    27 finden ihr Medium in Reichweite, 10 bleiben ohne Leitung (passende 0,8–3,1 m weg); Wärme-/Kältezähler mit passender
    Leitung unverändert. Zwei Kältezähler liegen genau auf einer Leitung mit Heizungs-Layer: Widerspruch im Plan.
    Dabei behoben: `netz.bereich` stürzte seit 0.22.0 bei Elektro-Bauteilen ab (Vorgabe None) → Meldung statt 500.

38. **Anlagennamen aus Plantexten** (0.23.0, keine Migration, keine neue Umwandlung: `texte.json` gibt es je Plan seit
    jeher). `anlagennamen.vorschlaege`: Pläne nennen Lüftungsanlagen nur mit **Kurznummer** („Anl. 95“), der EM-Standort mit
    voller. `schluessel`: 95 → 095, 9.5 → 950, 95.1/95(1) → 951, 95a → 95A, WC05 → WC5; „95z“ = Zuluft. Gilt nur für die
    häufigste Anlagenart im Gewerk Lüftung und nur in `PLANARTEN` (in Sanitärplänen ist „Anlage 5“ etwas anderes). Name hinter
    der Nummer > Zeile darunter > davor (`_GEWICHT`); `reinige` streift Luftweg-Kürzel ab, schneidet bei Werten/Maßen und
    verwirft Bauteile, Arbeiten, Hersteller (`_KEIN_NAME`). Varianten über `falte` zusammen, schönste Schreibweise gewinnt.
    **Vorausgewählt** (`deutlich`) nur ohne Widerspruch (gleicher Wortanfang = kein Widerspruch) oder mit doppelt so vielen
    Punkten, nie bei zwei Anlagen mit demselben Namen (`gleich`). Nur Anlagen mit noch automatischem Namen
    (`ist_automatisch`). `uebernimm` prüft `alt`, AKS bleibt vorn; danach `plane_abgleich` (Name kann Luftart nennen).
    EPH lokal: 65 von 124 Lüftungsanlagen mit Namen (56 aus Plänen, 9 nur aus dem EM), 51 vorausgewählt, erster Aufruf 7 s,
    danach 1,6 s. Erste Schätzung „86 von 105“ zählte bloße Nennungen („Anl. 95“ ohne Namen).
    **EM-Vorschläge** (s. 35): mit Klartextnamen trafen Wörter auch Anlagen mit anderer Nummer → nennt der EM-Text eine
    Anlage und der Plan-Zähler gehört zu einer **anderen derselben Art** (`eigene`, nicht „dahinter“), zählen Wörter nicht.
    **Anlagenliste**: `_ANLAGEN_SQL` zählte die Bauteile je Anlage einzeln (ohne Index: 3056 × 15 600 Zeilen, lokal 36 s) –
    jetzt ein `GROUP BY` für alle, 0,05 s. Betraf den Reiter Anlagen und jedes Neuladen dort.

39. **Stromkreis ↔ Gerät** (0.24.0, keine Migration, keine neue Umwandlung: die Attribute der Plan-Geräte liegen seit
    0.19 in der DB; `REGELSTAND` 4). `stromanschluss.finde`: Text am Anschluss-Symbol (Attribute, sonst Blockname) nennt eine
    Geräteart (`ARTEN`) + Bauteil dieser Art (letztes AKS-Kürzel, ohne AKS Typname) im selben Geschoss ≤ `ABSTAND_M` = 1,5 m,
    global nach Abstand, je Symbol/Bauteil einmal. Nachgezählt gegen verschobene Symbole: bis 1,5 m kaum Zufall, darüber
    fast nur; „gleicher Raum“ bringt nichts dazu, Nähe **ohne** Text auch nicht (Fön/FB-Heizung neben Bauteilen =
    Grundriss der Hotelzimmer). Gegenprobe Bereich im Stromkreis gegen Bereich im Raum: 202 von 228 gleich, die übrigen
    sind Technikräume. Feld „Stromkreis“ von Hand gilt vor dem Plan.
    `fluss.abgleichen` legt Verteiler → Gerät als `versorgt` mit **`quelle='strom'`** an (`Plan (Stromkreis)`), Gelöschtes
    in `verknuepfung_ausnahmen`, auch die Karte sagt dann nichts mehr. **Strom endet am Gerät**: `bauteile.kette` nimmt diese
    Kanten stromauf nur am Startbauteil (`tiefe = 0`), stromab ist danach Schluss (`ende`) – sonst hinge das Wassernetz
    hinter einem Durchlauferhitzer am Stromverteiler. Ebenso ohne `strom`: Szene/Schema, EM-Vorschläge, EM-Erreichbarkeit.
    Elektro-Bauteile mit Feld „Stromkreis“ (`gewerke.ohne_rohr`, z. B. kleine Unterverteilung) bleiben Quelle `plan`, dort
    geht die Kette weiter. Karten rechnen je Geschoss frisch (~20 ms): `stromanschluss` am Bauteil, `anschluss` am
    Plan-Gerät, `versorgt` am Stromkreis.
    EPH lokal: 228 Bauteile mit Stromkreis, 210 davon mit Verteiler-Bauteil (Durchlauferhitzer 81 von 98, Umluftkühlgeräte
    89 von 612, Hygienespülungen 24 von 78 – mehr beschriften die Pläne nicht).

40. **Lastgang** (0.25.0, keine Migration, Rico: Verbrauchsänderungen eingrenzen – „ab wann“). `GET /api/em/lastgang?em_id`
    (jeder EM-Zähler, auch ohne Bauteil; mit `gebaeude_id` samt Bauteil der Eltern/Kinder). `em.lastgang`: Stundenwerte über
    `LASTGANG_TAGE` = 735 Tage bis **gestern** in Stücken zu `LASTGANG_STUECK` = 92 Tagen (ein Zähler je Anfrage, ab dem Vortag,
    weil der Ortstag um 22/23 Uhr UTC beginnt), Hintergrund-Thread wie `vorladen` → 202 `{fertig, gesamt}` in Stücken;
    zwischengespeichert wird nur das Ergebnis (~140 KB je Zähler, abgelaufene fliegen beim nächsten Speichern raus).
    **Zeitzone**: der echte EM rechnet `date_trunc` und liefert ISO mit Versatz; im Alpine-Container gibt es **kein tzdata** →
    `lastgang.ortszeit` mit eigener Regel (MESZ letzter Sonntag März 01:00 UTC bis letzter Sonntag Oktober 01:00 UTC). Doppelte
    Stunde im Oktober: Matrix mittelt (Wert = mittlere Leistung), Tagessumme nimmt beide; März: Stunde 2 fehlt (NaN).
    `lastgang.auswerten`: Tageswerte n/min/mittel/max/summe (min/mittel/max nur ab `MIN_STUNDEN`, Zähler mit überwiegend
    Tageswerten → `aufloesung` `tag`, nur Summe), Matrix Tage × 24 als base64 `<f4`, Farbskala 2/98 %. **Qualität** je Tag
    (ein Kennzeichen): `luecke` > `spitze` (> 5 × 99-%-Wert oder deutlich negativ) > `ersatz` (Tag = Vortag oder alle Stunden
    gleich > 0 – so sehen die EM-Glättung eingefrorener Stände und nachgetragene Ersatzwerte aus) > `null` (≥ 3 Tage ganz 0, nur wenn die
    Grundlast sonst > 0 ist – Heizung im Sommer und Wasser nachts dürfen 0 sein) > `teil`. **Sprünge** je Größe auf sauberen
    Tagen: Median 14 Tage davor/danach (je ≥ 7 gültig), Rauschen 1,4826 × MAD (≥ 2 % des 90-%-Werts), ≥ 4 × Rauschen, ≥ 15 % des
    höheren Niveaus, ≥ 5 % des 90-%-Werts; je ±14 Tage der stärkste. **Falle**: bei klaren Stufen haben viele Nachbartage gleich
    viele Punkte (ein paar Tage des anderen Niveaus ändern den Median nicht) → die genaue Grenze kommt aus dem größten
    Unterschied der Mittelwerte über je 7 Tage in ±7 Tagen (vorher bis 3 Tage daneben). Prozent nur, wenn das Niveau davor nicht
    fast 0 ist. Der Sprungtag ist der erste **Ortstag** mit neuem Tagesminimum – beginnt eine Änderung um 0 Uhr UTC, ist das
    der Folgetag (die ersten 1–2 Ortsstunden gehören noch zum alten Niveau).
    **Client** `lastgang.js` (Panel `.breit`): Linie (Größe, Zeitraum, Vorjahr 364 Tage, Sprünge gestrichelt, Qualitätsstreifen,
    Fadenkreuz + Tipp), Teppich als Canvas (n × 24 Pixel per `ImageData`, ohne Glättung hochskaliert, an der Linie
    ausgerichtet), Sprungliste, Qualität, Tabelle (erst beim Aufklappen). Einstiege: EM-Abschnitt der Karte, Unterzähler dort,
    `∿` im Zählerschema (auch `em:`-Knoten), Eltern/Kinder-Chips im Lastgang (← zurück führt den Weg zurück).
    localStorage `lastgang` (Größe, Zeitraum, Vorjahr); Grundlast fast immer 0 → Mittel (nur für diesen Zähler).

41. **Anlagen mit ihren Leitungen** (0.26.0, keine Migration, Rico: „einzelne Anlagen im 3D-Modell darstellen, bei RLT-Anlagen
    nur die zugehörigen Kanäle“). `anlagennetz.zuordnung` rechnet aus `fluss.ermittle` (Lage) je Medium Anlage (feinste) und
    `vermutet` je Netzteil; **nichts gespeichert**, Zwischenspeicher hängt an der Lage (Identität) + Anlagenfeldern + mtime der
    `aks.json`. **Saat** = angedockte Bauteile mit Anlage (`am_knoten`, erstes passende), **ohne Zähler** und ohne
    **Zähleranlagen** (oberste Anlage mit ≥ `ZAEHLER_ANTEIL` = 50 % Zählern – am Namen nicht erkennbar, die Zähleranlage heißt
    wie ihre AKS). **Stufe 1 sicher**: stromauf entlang `baum.ordnung` (wie `rep` in `fluss.ableiten`), sonst Breitensuche zur
    nächsten Saat; **Mehrheit** je Teilnetz (`komp`): oberste Anlage mit ≥ `MEHRHEIT` = 80 % der Saat bekommt das ganze
    Teilnetz (feinste aus der nächsten eigenen Saat). **Stufe 2 vermutet** (Teilnetze ohne Saat): (a) Kennzeichnungen + Datenblöcke
    der aktiven TGA-Pläne (Lage wie `aks_import`), Anlage = längster vorhandener AKS-Präfix, stimmen für das Teilnetz des
    **nächsten** Teils ≤ `KENNZ_M` = 1,5 m (Draufsicht, alle Teile – liegt ein zugeordnetes näher, zählt die Stimme nicht),
    `stimmt_fuer`: keine Anlagen ohne Leitungen (Elektro/MSR …), am Luftnetz nur passende Luftart (`luftart` aus den Namen), am
    Rohr keine Luft-Komponenten (`LUFT_TYP`); dazu Datenblöcke direkt am Teil (`netz.anlage`); ab 80 %. (b) **Nachbarstück**:
    Enden freier Teile ≤ `NACHBAR_M` = 0,3 m (3D) an zugeordneten Teilen, alle Treffer eines Teilnetzes nennen dieselbe oberste
    Anlage, bis 3 Runden. Räumliche Suche `Raster` (numpy, Zelle ≥ 2 r, kein scipy).
    **Gewerk** (0.26.1, Befund auf HA mit 0.26.0: die Kälteanlage bekam 2084 Regenwasser-Teile, eine Lüftungsanlage 434 TW-Teile,
    die Wärmeversorgung vermutete Zu-/Fortluft – ein fremd angedocktes bzw. beschriftetes Bauteil nahm über Breitensuche und
    stromauf den ganzen Strang): `gewerk_passt(medium, anlagen_gewerk)` für Saat, Kennzeichnungen und Datenblöcke –
    `san` nur san, `hzg`/`klt` auch rlt (Erhitzer/Kühler), Luft nur rlt, Kondensat san/klt/rlt, ohne Gewerk überall.
    EPH lokal (HA-Kopie, mit Gewerk): Zu-/Abluft 77 % der Teile (63 % sicher), Heizung 95 %, Kälte 98–99 %, Kältemittel 82 %,
    Außen-/Fortluft/Entrauchung 21–27 %, Kondensat 68 % (nur vermutet); Lüftungs-Übersicht nur noch Lüftungsanlagen.
    Rechenzeit nach `ermittle` ~2,5 s, danach 0,1 s. **Erster Aufruf** (0.26.1): `ermittle` dauert auf HA nach einem Neustart
    ~65 s (alle Medien andocken) – der Browser wartete ohne Rückmeldung. Jetzt `anlagennetz.bereit`: ist die Lage aktuell
    (`fluss.lage_bereit`, ohne zu rechnen) und schon zugeordnet → sofort, sonst Hintergrund-Thread und 202 `{zustand: rechnet}`;
    Client `holeMitWarten` fragt alle 3 s nach (Hinweis einmal, neuere Anfrage bricht ältere ab).
    API `GET /api/netz/anlage?anlage_id|bauteil_id` (samt Teilanlagen: Medien mit Farbe/Teile/vermutet/Länge, Geschosse,
    Geometrie je Geschoss `seg` + `farbe` <u1 Index in `medien` + `vermutet`, Bauteile, Hinweise) und `/api/netz/anlagen?gewerk`
    (Übersicht: oberste Anlagen nach Teilen, `fluss.FARBEN` reihum, `anlage` <u2); ohne Netz 202 + Aufbau wie `/bereich`.
    Client: `viewer.setzeFarbNetz` (ersetzt `setzeZaehlerNetz`, je Geschoss durchgezogen + gestrichelt mit vertexColors,
    `hebeZaehlerHervor` für beide), `setzeNetzAllein` (übrige TGA-Leitungen aus, „blass“ = localStorage `anlage_rest`),
    `netzIndexBei` (nächste Netzlinie ≤ 8 px am Bildschirm). `app.zeigeAnlageImPlan` lädt die Leitungen (ohne Netz/ohne Leitung wie
    früher nur Pins; „Strang verbinden“ ohne), `z.netz.art` = `anlage` | `anlagen`; Übersicht `anlagennetz.js` (Panel `.breit`, Suche,
    Leitung antippen wählt die Anlage), Knopf **Anlagen** im Gewerk-Kopf (Gewerke mit TGA-Plänen außer `KG_GEWERKE`), Bauteilkarte
    **Anlage im Plan** (oberste Anlage).

42. **Auslastung** (0.27.0, keine Migration, Rico: „bitte das HA-Addon absichern“). HA-VM gemessen (2026-12-21): 2 Kerne,
    5,9 GB (2,9 frei), Platte 58 GB (13,4 frei); Add-on im Leerlauf 60 MB, nach Lage + Zuordnung 250 MB. Vorher startete jeder
    Upload sofort einen eigenen Worker (bis ~1,1 GB). `auslastung.schwer(art, schluessel, name, min_frei_mb)`: **eine**
    Warteschlange (FIFO, `threading.Condition`) für Plan- und Legenden-Umwandlung, Netzaufbau, Abgleich im Hintergrund,
    Gewerke nach Migration und Vorrechnen; geschachtelt im selben Thread läuft die innere sofort. Vor dem Start warten, bis
    `MemAvailable` ≥ `MIN_FREI_MB` 1500 (Unterprozesse) bzw. `MIN_FREI_KLEIN_MB` 500 (Hauptprozess), höchstens 20 min, dann mit
    Warnung trotzdem. Anfragen aus dem Browser (Karte, Bereich, „Jetzt ableiten“, Zuordnung nach 202) stehen **nicht** an.
    Status: Pläne/Legenden `neu` = wartet (`vor` = Arbeiten davor, Verwaltung „wartet (n davor)“), `laeuft` erst mit dem Platz;
    gelöscht, während er wartete → nichts tun. Netz: `status.vor`. `wartet_schon`: Abgleich/Vorrechnen nicht doppelt anstellen.
    **Priorität**: Unterprozesse (`worker`, `rohrnetz`, `legende`) rufen als Erstes `als_hintergrund()` – nice 10 und
    `oom_score_adj` 800 (bei Speichernot zuerst beendet, nicht HA; vererbt sich auf dwg2dxf). Eigene Hintergrund-Threads
    `niedriger_thread()` (Linux: nice je Thread) – **nie** in Threads aus dem Pool von uvicorn, die werden wiederverwendet und
    ohne Rechte lässt sich nice nicht zurücksetzen. **Vorrechnen**: `anlagennetz.plane_vorrechnen` 120 s nach dem Start (nur
    Gebäude mit Netz) und `vorrechnen_jetzt` nach jedem Abgleich im Hintergrund; trägt sich als `_Lauf` in `_hintergrund` ein,
    damit `bereit` nicht doppelt rechnet; Fehler nur ins Log. **Diagnose**: `/api/diagnose/auslastung` (Kerne, Last,
    Speicher, Prozess, Warteschlange, Datengrößen je Art: Datenbank, Original-Pläne, Rohdaten, Ansichten, Netz, Anhänge …).
    Migrationskopien: nur die letzten 3 (aufgeräumt erst seit 0.28.0 bei jedem Start). **Backup**: `backup: cold` (SQLite
    mit WAL nicht im Lauf kopieren; danach Neustart + Vorrechnen); `backup_exclude` nicht gesetzt.

43. **Kopien der Datenbank** (0.28.0, keine Migration, Rico: Bedienfehler ohne Wiederherstellung der ganzen VM rückgängig
    machen). `sicherung.py`: Kopie mit der Backup-API von SQLite in eine `.tmp`, `journal_mode = DELETE` (eine Datei),
    `quick_check`, erst dann `os.replace` auf den Namen. Arten und Anzahl (`BEHALTEN`, neueste nach mtime): `nacht-JJJJ-MM-TT`
    7, `hand-…` 3, `vor-migration-…` 3, `vor-ruecksetzen-…` 3 (zweite Kopie derselben Sekunde `…-2`, seit 0.29.0 –
    vorher überschrieb das Zurücksetzen auf eine eben entstandene `vor-ruecksetzen`-Kopie genau diese); `aufraeumen` bei jedem Start (`db.init_db`) und nach jeder
    Kopie, halbe Kopien > 1 h weg, fremde Dateien bleiben. **Nachts**: Thread prüft alle 10 min (erste Prüfung 5 min nach dem
    Start), fällig ab 3 Uhr **Ortszeit** (`lastgang.utc_versatz`, kein tzdata), wenn die Kopie des Tages fehlt – war das
    Add-on nachts aus, kommt sie beim nächsten Prüfen. Thread endet, wenn der Datenordner wechselt (Tests).
    **Zurücksetzen** (`POST /api/sicherung/{name}/zuruecksetzen`, nur Bearbeiter): nur gleiches Schema (`user_version`,
    Migrationskopien also nicht) und leere Warteschlange (sonst 409), hält währenddessen den Platz der Warteschlange;
    erst `vor-ruecksetzen`-Kopie, dann Backup-API **in die laufende Datenbank** (Probe: andere Verbindungen sehen sofort den
    alten Stand, WAL bleibt) – kein Neustart. Danach Zwischenspeicher weg (`fluss.vergiss`, `anlagennetz.vergiss`; die
    Schlüssel ändern sich ohnehin), Pläne/Legenden mit `laeuft`/`neu` → Fehler, ohne Ordner → Fehler „Dateien fehlen“ (nicht
    nach `quelle*` fragen: umgewandelt ohne Original ist ein Plan nutzbar – lokale HA-Kopie hatte 86 solche), Ordner ohne Eintrag und Anhänge ohne Datei nur gezählt; `einstellungen sicherung:zurueckgesetzt`;
    `plane_regelstand` + Vorrechnen. **Falle**: Plan-/Legenden-Ids sind `INTEGER PRIMARY KEY` ohne AUTOINCREMENT → nach dem
    Zurücksetzen bekommt ein neuer Plan die Nummer eines verwaisten Ordners → Upload leert den Ordner zuerst.
    Liste liest Kopien mit `mode=ro&immutable=1` (Schema, Bauteile, letzte Bauteil-Änderung). Download als
    `application/octet-stream` + `attachment`. Verwaltung → Diagnose → „Kopien der Datenbank“ (nur Bearbeiter).

44. **Begehung** (0.29.0, keine Migration, Rico: Gebäude virtuell begehen, Start in jedem Raum über die Nummer, Ebenen
    schaltbar, Zähler in Sichtweite mit Kurve, alle Türen offen, Ich-Ansicht ↔ Figur 1,75 m; Wahl: ▲▼-Knöpfe, 13 Monate +
    Vorjahr, Minikarte/Raumschilder/Start per Link+QR). **Befund** (EPH OG07, LH EG, je 12 Türen): Türen sind schon
    **Lücken in den Wand-Segmenten**, Türblätter/Aufschläge nur Planlinien → Hindernis = nur Rolle `wand`, an den Daten
    ändert sich nichts. Räume haben nur Stempelpunkte (keine Umrisse).
    `begehung.js`: **Raster** je Geschoss aus `viewer.wandSegmente` (die schon gebauten Wand-Strecken, `e.wandSeg`):
    1-m-Zellen → Segment-Ids (CSR, Zeilenstreifen genau gerastert), gebaut beim ersten Gebrauch, Stand = Plan-Hash +
    Zuschnitt. Kollision Radius 0,25 m, Teilschritte ≤ 0,1 m, dreimal Herausschieben entlang der Normalen (gleitet an
    der Wand). Sicht = keine Wand zwischen Standort und Ziel in der Draufsicht (`sieht`, `KULANZ_M` 0,3 m am Ziel – Pins
    an der Wand). `freierPunkt` Spirale bis 3 m, Startblick = längster freier Strahl aus 16. Kamera Ich 1,63 m, fov 70,
    near 0,05; Figur 2,8 m dahinter/0,6 m höher, Wand dahinter → näher (min 0,3 m), Figur unter 1,2 m halb durchsichtig.
    `viewer.setzeBegehung` merkt fov/near/far/OrbitControls, nur aktives Geschoss, Spreizung 0, Einpassen/Hinfliegen aus,
    `pixelJeMeter` fest 60. Eigene rAF-Schleife fordert Bilder nur bei Bewegung an.
    **Sicht-Abfrage** alle 200 ms (nicht je Bild): Pins ≤ 25 m ohne Wand dazwischen, nur Filter-sichtbare, höchstens
    `MAX_PINS` 150 nach Abstand, Etikett an 30 ≤ 8 m, > 12 m kleiner (`scale(.72)`) – in einer Technikzentrale waren es
    sonst 270 Pins und 70 Etiketten; Räume ≤ 15 m (12), Geräte ≤ 6 m (80, nur eingeschaltete Ebenen), Zähler im Bild ≤ 12 m
    (3, Handy 2). **Overlay**: in der Begehung nur Kandidaten anfassen (`gezeigt` ∪ Sicht ∪ Auswahl) und `hidden` nur bei
    Änderung schreiben – vorher liefen je Bild alle ~15 800 Marker durch (240–380 ms je Bild, jetzt 0,1–2 ms). Zählerkarten:
    bauen und messen **vor** dem Schreiben der Pins (`bereiteKartenVor`), sonst erzwingt `offsetHeight` ein Layout über alle
    Pins; Platz rechts/links über/unter dem Pin, an Kopfleiste/Minikarte (`_hudFlaechen`, gemessen mit der Sicht-Abfrage
    und im Stand alle 0,5 s – die Minikarte rückt, wenn das Panel zugeht) und anderen Karten vorbei. Im Testbrowser
    (Software-Grafik) bleiben Ausreißer bis ~200 ms in `UpdateLayoutTree` – ohne 3D-Zeichnen max. 46 ms, also Grafik.
    **Server**: `GET /api/em/kurz/{bauteil}` (13 Monate wert/vorjahr/laufend + Kennzahlen, aus `em.monatswerte`
    zwischengespeichert, ohne Grundlast/Netz/Unterzähler); Bauteil ohne EM-Feld oder ohne Treffer → 200 mit `em: null` +
    `grund` (kein 404, sonst rote Konsole bei jedem Zähler ohne EM); EM-Fehler 502. `GET /api/raeume/finde?nummer=`
    (alle Gebäude, wie die Suche normalisiert, ohne Leerzeichen, genaue Schreibweise zuerst). `GET /api/etiketten/raeume`
    (Druckseite wie Bauteil-Etiketten, gemeinsam `_druckseite`; QR auf `qr_raum_ziel` = `<basis>?raum=<nummer>`).
    **Raum-Link** `?raum=` liest `main.js` wie `?b=` aus `window.top.location` (entfernt ihn, `z.deepLink`), Start nach
    der Szene: Raum im eigenen Gebäude, sonst `/api/raeume/finde` + `wechsleGebaeude`.

## Entwicklung (lokal, Windows)
```bash
PY=/c/Users/rico.loschwitz/tools/gn-venv/Scripts/python.exe
cd gebaeudenavigator && $PY -m pytest -q
# echte DWG (nicht im Repo):
GN_TEST_DWG=<pfad.dwg> GN_TEST_DWG2DXF=C:/Users/rico.loschwitz/tools/libredwg-0.15/dist/dwg2dxf.exe $PY -m pytest -q -k echte
# Dev-Server (Benutzer "entwickler", ohne Ingress):
GN_DEV=1 GN_DATEN=<tmp> GN_VERTRAUTE_IPS=127.0.0.1 GN_DWG2DXF=C:/Users/rico.loschwitz/tools/libredwg-0.15/dist/dwg2dxf.exe \
  $PY -m uvicorn app.main:app --host 127.0.0.1 --port 8099 --no-proxy-headers
```
UI-Prüfung headless: Playwright ist in der venv; **Edge lässt sich nicht fernsteuern**
(startet nicht), daher `playwright install chromium-headless-shell` + `pw.chromium.launch()`
mit `--use-angle=swiftshader` (WebGL). Kein Node lokal → JS-Syntax nur im Browser prüfbar.
GitHub-Action `.github/workflows/gebaeudenavigator.yml`: pytest + Docker-Build (LibreDWG/musl).

## Status
- [x] P0 Machbarkeit: DWG AC1027/AC1032 → DXF < 1 s, EG-Plan 101 × 54 m, 41 Layer, 97 Räume
- [x] Backend: Geschosse, Pläne/Umwandlung/Layer-Rollen, Bauteile, Verknüpfungen, Ketten,
      Anhänge, Suche, Vorrat, Etiketten, Diagnose (67 Tests)
- [x] 0.3.0 Anlagenstruktur (Anlage → Teilanlage → …), Anlagen-Übersicht/-Karte, Baum-Editor
- [x] 0.4.0 Fließschema je Anlage (automatisch), Strang verbinden im Plan, Pfeile im Plan
- [x] 0.4.1 Basisimage fest Alpine 3.20; 0.5.0 mehrere Gebäude
- [x] 0.5.1 Elbphilharmonie-Plansatz (29 DWG UG02…OG26, OneDrive `01_Elbphilharmonie/
      Dokumentation/Planunterlagen/731 Allgemein/DWG`) lokal geprüft: alle lesbar,
      Umwandlung 5–140 s, Worker bis ~1,1 GB RAM; Einheit/Wände/Raum- und Türstempel angepasst.
      Ergebnis: überall „m“, 4139 Räume (alle mit Name + Fläche), 1874 Türen, Ansicht
      0,1–3,8 MB je Geschoss (OG13–17 groß wegen Hotel-/Wohnungsmöblierung → „detail“).
      LH-Plansatz unverändert (340 Räume, 523 Türen); nur `SWP-Möblierung` jetzt „detail“
- [x] EPH auf HA eingepflegt (2026-12-09, Gebäude „Elbphilharmonie“ Kürzel EPH): Geschosse
      UG02…OG26 mit **Platzhalter**-Höhen i × 4 m (EG = 0), Umwandlung auf HA 13–150 s je Plan,
      streng nacheinander (das Add-on startet jeden Upload sofort parallel – keine Warteschlange).
      OG13 erst nach 0.5.2 (413, s. o.)
- [x] EPH-OKFF-Höhen auf HA (2026-12-15): UG01–OG09 aus den Deckenspiegeln, UG02 + OG10–OG26 aus den
      Fassadenansichten (Randspalte Geschoss + OKFF); Dach DA weiter Platzhalter
- [x] Frontend: 2D/3D/aufgeklappt, Pins, Räume, Suche + Hinfliegen, Karte/Sheet, Formular,
      Setzen/Verschieben/Messen, Kette, Verknüpfen, Fotos, Scanner, Verwaltung, Diagnose
- [x] Lokal mit echter EG-DWG im Browser geprüft (PC + Handy-Viewport, Deep-Links)
- [x] Erster Build auf HA (2026-12-09, 0.4.0, ≈ 8 min), Add-on läuft, Panel in der Seitenleiste
- [ ] Auf HA prüfen: `?b=` übersteht HA-Login-Umweg? Kamera in HA-App (Android/iOS)? → Diagnose-Reiter
- [x] Upload-Größe durch Ingress: der Supervisor puffert Ingress-Requests komplett und lehnt
      > 16 MB mit **413** ab (kommt gar nicht im Add-on an) → `ingress_stream: true` in
      `config.yaml` (0.5.2). Gefunden beim EPH-Import (OG13-DWG 17 MB)
- [x] Kompletter LH-Plansatz (OneDrive `Laeiszhalle/`, 7 DWG UG3…DG): alle Geschosse
      **deckungsgleich** (Raster-Korrelation: Versatz 0,0 m, DG ≤ 0,1 m) → kein Versatz nötig.
      Wände automatisch erkannt (A_Wände_Schraffur, A_Mauer, _SWP_Büroausbau-Wände).
      340 Räume, ~520 Türen, Umwandlung 1–3 s je Plan (0.2.0)
- [ ] OKFF-Höhen: nicht in den Grundrissen (kein Schnitt) → Vorlage hat Schätzwerte
      (UG3 −12 … DG 13,5 m); Rico liefert echte Höhen oder einen Schnitt
- [x] 0.6.0 AKS-Import aus TGA-Plänen (Katalog, Vorschau, Armaturen ohne AKS, EM-Zähler-Feld).
      0.6.1: Mehrfach-AKS nach Etage/Grundriss, Platzhalter-Nummern, ZAE/LST als Teilanlage.
      EPH-Wasser lokal: 31 Anlagen, 103 Teilanlagen, 409 Bauteile mit AKS, 670 Armaturen.
      EPH-Wasserpläne (`410 Wasser - Gas/DWG`, 29 DWG, mm, Architektur als Block ×1000 bei 0/0):
      Rohre sind Proxy-Objekte (Linien fehlen noch), Umwandlung lokal 30–130 s je Plan
- [x] 0.7.0 TGA-Rohre als Plan-Ebene „Leitungen“ (Proxy-Netze → Achsen, Farbe je Medium,
      Legende/Filter); lokal mit EPH-EG Architektur + TGA geprüft (2D/3D/Handy)
- [x] EPH-TGA-Pläne auf HA neu umgewandelt (2026-12-10, 0.7.0): 29/29 fertig, 15–41 Leitungs-Layer
      je Geschoss, 9–452 s je Plan; AKS-Anlagen/-Bauteile unverändert. 0.7.1: entartete Netze
      (`LinAlgError`, EPH-OG07 2×) → Umriss statt übersprungen
- [x] 0.8.0 Leitungen in echter Höhe (z aus den Proxy-Netzen); lokal mit EPH-OG07 geprüft
      (Architektur + TGA, 2D unverändert, 3D unter der Decke, Steigleitungen senkrecht)
- [x] 0.8.1 Armaturen-Pins in Höhe aus `CTS_CAFM2` (z), auch nachträglich für vorhandene
- [x] EPH auf HA nach 0.8.1 (2026-12-11): 29/29 TGA neu umgewandelt, AKS-Import trug 1003 Höhen nach
- [x] 0.9.0 Leitungsnetz über alle Geschosse, „Bereich dahinter“ (Ebene + Tabelle je Geschoss);
      lokal mit EPH-Wasser geprüft (KWZ066, alle KWZ-Zähler, PC + Handy)
- [x] EPH auf HA nach 0.9.0 (2026-12-11): 29/29 TGA neu umgewandelt (9–446 s), Netz von selbst
      gebaut (117 s, 7 Medien, OG03 ohne Proxys); KWZ066 auf HA = lokal (2863 / 1256 / 992)
- [x] 0.10.0 Leitungen aller sichtbaren Geschosse in 3D, Fließrichtung → automatische
      Verknüpfungen (+ Einspeisung, Ausnahmen), Zählerbereiche, Energiemanager-Anbindung;
      lokal mit EPH-Wasser + Fake-EM geprüft (Schema, Karte, Bereich, Verwaltung, Handy)
- [x] Auf HA nach 0.10.0 (2026-12-11): Ableitung 611 Verknüpfungen (lokal 612) + 7 aus dem EM-Zählerbaum,
      EM angebunden (295 Zähler, 18 Zähler-Bauteile mit EM-Feld); Übersicht lief in den Timeout → 0.10.1
- [x] 0.10.1 auf HA (2026-12-11, cdaebea): Zählerübersicht mit EM-Werten ok, 22 Zähler-Bauteile zugeordnet,
      Folgeaufruf 0,02 s. EM-Daten mit Ausreißern (KWZ065 Apr–Jun 2026, KWZ009 Vorjahr) – liegt im EM, nicht hier
- [x] 0.10.2/0.10.3 auf HA (2026-12-14, 596f867): Dauerlauf nur bei Unterzählern (≥ 2 echte EM-Zähler darüber)
- [x] 0.11.0 Geschossleiste, Ebenen je Gewerk (DIN 276, Migration v6), Zählerschema als Baum;
      lokal mit synthetischem Netzhaus + Fake-EM im Browser geprüft (PC + Handy)
- [x] 0.11.0 auf HA (2026-12-14, 44ede10): Migration ok, 943 Bauteile Gewerk aus dem Netz, Schema twk 1,3 s,
      76 Knoten unter der EVU-Einspeisung (EM liefert für sie keine Monatswerte)
- [x] 0.11.1 viele Plan-Zähler ohne EM im Zählerschema eingeklappt (auf HA: unter KWZ065 Gruppe mit 41)
- [x] 0.11.2 ohne EM ringsum: die 5 größten Bereiche zeigen, Rest eingeklappt (Warmwasser)
- [x] 0.12.0 Heizung + Kälte (Medien nach KG, Zählerbereiche im Rücklauf, Zähler am Symbol), gepusht a4d4367
- [x] 0.13.0 Lüftung (Luftarten, Kanäle als Umriss, Etiketten aufs CATS-Objekt, Nummern mit Buchstabe), gepusht 9868a6f
- [x] EPH-Heizungs- und -Lüftungspläne auf HA hochgeladen (2026-12-14, 0.13.0; Heizung 28 Pläne in 27 min)
- [x] 0.14.0 Kälte eigenes Gewerk (Migration v7), Lüftungskanäle als Kasten in 3D; lokal mit EPH-Heizung/-Lüftung geprüft
- [x] EPH-AKS-Import Heizung + Kälte + Lüftung auf HA (2026-12-14, 0.13.0): 139 Anlagen, 1696 Teilanlagen, 9168 Bauteile,
      2250 Armaturen; Szene ~12 000 Bauteile, 2 s / 3,9 MB
- [x] 0.14.1 Bauteile/Leitungen je Gewerk und für alle getrennt ausblendbar
- [x] Auf HA nach 0.14.1 (2026-12-14): 28 Lüftungspläne neu umgewandelt (21 min), Netz 522 s, Gewerke Kälte 4294 /
      Lüftung 3966 / Heizung 2465 Bauteile; Netzprüfung HLK (s. 28)
- [x] 0.15.0 Kanal über die Decke, Gewerk Anlage vor Netz, Andocken Luft/Wasser getrennt; lokal mit EPH-Netz geprüft
- [x] Auf HA nach 0.15.0 (2026-12-14, 8af7317): Netz 527 s (= lokal: Zuluft unsicher 30, Abluft 22), Ableitung 63 s
      (8504 von 12 497 Bauteilen am Netz, 5617 Verknüpfungen), Gewerk-Quelle Anlage 8979 / Netz 3130 / Typ 386;
      266 Ventilatoren: Abluft 148, Zuluft 44, Entrauchung 12, kein Netz 51, keiner mehr am Trinkwasser
- [x] 0.16.0 Starkstrom: Ebenen je Kostengruppe (+ Sicherheitsbeleuchtung), Fernmelde eigenes Gewerk (v8),
      Verteilerplan im XREF, Stromverteiler als Bauteile mit Zuleitung → „versorgt“; lokal mit EPH-Starkstrom geprüft
      (UG01, EG, OG06–08, OG13, je 30–60 s: 124 Verteiler, 102 mit Name, 17 ohne AKS; 44 von 63 Einspeisungen
      aufgelöst – offen 06-A1D-HV/06-K1S-HV (im OG06-Plan nicht beschriftet) und HV in nicht geladenen Geschossen).
      Ohne Rohrnetz läuft der Abgleich nach dem (leeren) Netzaufbau
- [x] Auf HA nach 0.16.0 (2026-12-14, e383fba): 29 Starkstrompläne hochgeladen (22 min), dazu Geschoss **DA Dach**
      (Platzhalter 108 m) für die Dachaufsicht. Das Dach fällt von OG26 bis OG20 ab, im Plan stehen keine Höhenkoten
      → Höhe der Dach-Bauteile in 3D nur Platzhalter (Fassadenansichten/Schnitte von Rico möglich)
- [x] EPH-Starkstrom auf HA (2026-12-15): AKS-Import, Legende, 103 EM-Stromzähler als Bauteile (80 an der UV mit
      „versorgt“, 23 im Raum aus der AKS; Zähler ohne AKS bzw. ohne Raum im Plan nicht angelegt)
- [x] 0.17.0 Legenden als Bild je Gewerk (Migration v9); lokal mit der EPH-Starkstrom-Legende geprüft (PC + Handy)
- [x] 0.18.0 Höhen aus Deckenspiegeln (Planart, OKFF-Vorschläge, Plan-Ebenen und Bauteile an der Decke, Migration v10)
- [x] 0.19.0 Elektrogeräte als Plan-Objekte mit Stromkreis → Verteiler (Migration v11), Karten Gerät/Stromkreis/UV
- [x] 0.20.0 Außenhaut: Fassade, Dachfläche (Delaunay), Fassadenelemente als Bauteile, Geschosse „auf dem Dach“
      (Migration v12); lokal mit der EPH-Hülle geprüft (PC + Handy); auf HA installiert (2026-12-15, 9bb3de2)
- [x] 0.20.1 Grundrisse auf die Außenhaut zugeschnitten (Detailschnitte neben dem Plan fallen weg), auf HA (d26ad30)
- [x] 0.21.0 Gebäudeautomation: Themen-Ebenen KG 480, lesbare GA-Symbole, Schaltschränke als Bauteile, GA-Etiketten aufs
      Symbol; lokal mit 6 EPH-GA-Plänen geprüft (PC + Handy). Zähler: keine in den GA-Plänen
- [x] EPH-GA-Pläne auf HA (2026-12-15, 0.21.0): 28 Pläne als tga-msr (14 min, = lokal), AKS-Import 55 Anlagen,
      372 Teilanlagen, 1924 Bauteile (115 Schaltschränke, 14 E90; 731 Etiketten am Symbol), 38 Typen neu
- [x] EM-Zähler auf HA (2026-12-15): 144 von 295 zugeordnet (Strom 104, Wasser 22, Wärme 12, Kälte 6 – die 18 Wärme/Kälte
      über gleiche AKS); 0.21.1 Zuordnungsvorschläge für den Rest (Verwaltung → EM-Zähler), 0.21.2 Anlagennummern + Gleichstand
- [x] 0.22.0 Zusammenhänge aus der Kennzeichnung (regelt, überwacht, schaltet ab …), MSR/Elektro hängt an keinem Rohr mehr,
      Anlagen mit Sondernummern; lokal mit den HA-Daten geprüft (PC + Handy)
- [x] 0.22.0 auf HA (2026-12-16, 351cee7): Abgleich lief nach dem Start von selbst (53 s), AKS-Import der Sondernummern
      25 Anlagen, 88 Teilanlagen, 546 Bauteile (jetzt 15.757); 4.212 Zusammenhänge an 5.417 Bauteilen;
      50 EM-Vorschläge übernommen (46 sichere) → 194 von 286 EM-Zählern mit Bauteil, 92 offen
- [x] 0.22.1 Zähler nur am eigenen Medium, „Bereich dahinter“ bei Elektro-Bauteilen ohne Absturz; lokal mit HA-Daten geprüft
- [x] 0.22.1 auf HA (2026-12-17, 0bd2731): Abgleich lief von selbst (64 s), lesend geprüft: 0 von 406 Zählern am falschen
      Medium, 17 an der richtigen Leitung, 10 ohne; „Bereich dahinter“ bei Elektro-Bauteilen meldet statt abzustürzen
- [x] 0.23.0 Anlagennamen aus Plantexten und EM-Standort als Vorschlag, Reiter Anlagen schnell; lokal mit HA-Daten geprüft
- [x] 0.23.0 auf HA (2026-12-17, 6349c95): Vorschläge = lokal (65 von 124), Anlagenliste 0,15 s; mit Ricos OK 51 Namen
      übernommen, Abgleich danach ohne Änderung (57 s), EM-Vorschläge unverändert; 14 widersprüchliche entscheidet Rico
- [x] 0.24.0 Stromkreise zu Durchlauferhitzern, Umluftkühlern, Hygienespülungen …; lokal mit HA-Daten geprüft (PC + Handy)
- [x] 0.24.0 auf HA (2026-12-18, cca70ee): Abgleich lief von selbst (65 s), 237 Bauteile mit Stromkreis, 219 mit Verteiler
      (lokal 228/210 – alle gleich, HA hat 9 mehr: Symbole, die in der lokalen Kopie fehlen); Szene, Absperrkette, EM-Vorschläge unverändert
- [x] 0.25.0 Lastgang je EM-Zähler (Stundenwerte zwei Jahre, Tageswerte, Teppich, Sprünge, Datenqualität); lokal mit Fake-EM geprüft (PC + Handy)
- [x] 0.25.0 auf HA (101f79b), Lastgang mit echten EM-Daten genutzt (Mehrverbrauch eingegrenzt)
- [x] 0.26.0 Anlagen mit ihren Leitungen (Netzteil → Anlage sicher/vermutet, Anlage allein in 3D, Übersicht je Gewerk);
      lokal mit HA-Daten geprüft (PC + Handy); auf HA (41fbc09): erster Aufruf 69 s, danach 0,2–0,5 s; fremde Gewerke nahmen Stränge
- [x] 0.26.1 nur Leitungen des eigenen Gewerks, erster Aufruf rechnet im Hintergrund (202 + Nachfragen); auf HA (4204fc3):
      erster Aufruf 65 s mit Hinweis, Gewerk-Regel greift (Kondensat bleibt bei Kälte-/Lüftungsanlagen – gewollt)
- [x] 0.27.0 Absichern: Warteschlange für schwere Arbeiten, niedrige Priorität, Vorrechnen nach dem Start, Auslastung in der
      Diagnose, Backup bei angehaltenem Add-on; auf HA (33d7bfe): Vorrechnen 2 min nach dem Start (~75 s, 60 → 250 MB),
      Anlagen-Übersicht danach 0,6 s; Daten 3,6 GB (Original-DWG 2,3 GB, Rohdaten 0,95 GB, Beiwerk 0,1 GB, DB 42 MB)
- [x] 0.28.0 Kopien der Datenbank jede Nacht (7 Tage), von Hand, Herunterladen, Zurücksetzen im Betrieb (mit Kopie davor);
      alte Migrationskopien bei jedem Start aufgeräumt
- [x] 0.29.0 Begehung (Ich/Figur, Kollision nur an Wänden, Start im Raum per Suche/Karte/Link/QR, Zähler mit Kurve,
      Minikarte, Raumschilder); lokal mit von HA geholten Grundrissen + Fake-EM geprüft (PC + Handy)
- [ ] Danach: HA-Live-Werte, Offline
