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
├── config.yaml Dockerfile run.sh  (Optionen bearbeiter, qr_basis_url; Basis fest alpine:3.20)
├── app/
│   ├── main.py        # App, Middleware (Absender-IP, Benutzer, Schreibschutz, CSP-Nonce), index.html
│   ├── config.py      # Settings aus GN_*-Umgebung (bei jedem Aufruf frisch gelesen)
│   ├── auth.py        # Benutzer aus X-Remote-User-*; bearbeiter-Liste (leer = alle)
│   ├── db.py models.py kennung.py jobs.py
│   ├── cad/           # dxf_lesen (Rekursion, Einheiten, Räume), layer_vorschlag,
│   │                  # geometrie_format (roh.npz, GNV1-Ansicht), worker (Unterprozess)
│   ├── routers/       # system stamm plaene bauteile szene etiketten
│   └── static/        # index.html style.css js/{main,api,dom,geometrie,viewer,overlay,
│                      #   panel,anlagen,schema,verwaltung,scanner,foto,druck}.js vendor/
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
4. **Wände**: in den LH-Plänen kommen sie aus **Schraffuren** (Umrandung + Earcut-Dreiecke
   = dunkle Kappe), Layer-Rollen `wand | linie | detail | aus` mit Namensvorschlag.
5. **Räume**: Raumstempel-Blöcke mit Attributen ROOMNUMBER/RAUMNUMMER + ROOMNAME/…
   (EG-Plan: 97 Räume) **und** lose TEXT/MTEXT-Stempel (SWP-Pläne der anderen Geschosse):
   Nummer `EG-208`/`1.OG-316`, Name = nächster Text 0,3–4 h darüber (|dx| ≤ 3 h),
   Fläche = Zahl 0,5–4 h darunter (`raeume.flaeche`). Stempel mit **fremdem
   Geschosskürzel** (Streukopien wie UG-115 im 2.OG) werden verworfen, wenn das Hauptkürzel
   ≥ 10 Räume hat und die Minderheit ≤ 10 % ist → Warnung am Plan.
   Raum eines neuen Bauteils = nächster Raumstempel ≤ 12 m (Näherung, keine Raumpolygone).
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
    EG-208; T-EG-106A → EG-106; Punkte im Kürzel egal: 1OG = 1.OG), sonst nächster Stempel
    ≤ 8 m. LH: ~90 % über die Nummer; Rest sind Treppenhaustüren mit Nachbarkürzel
    (T-1OG-… im EG), T-UK-/T-DA-Nummern oder Flure ohne Stempel.
12. **Ebenen in 3D** (`viewer.setzeEbenen`, Fenster `#ebenen` in `main.js`): `stapel`
    `einzeln | darunter | alle | eigene` (+ `ausgeblendet`), Standard **darunter** (alle 7
    Geschosse übereinander waren ein grauer Brei – Rico). `spreizung` 0–30 m je Geschoss
    (absoluter Index, Kamera wird um die Höhenänderung des gewählten Geschosses mitgeführt;
    beim Geschosswechsel in 3D fährt die Kamera senkrecht mit, `_hebe`). Andere Geschosse
    nur Wände/Kappen mit 22 % Deckkraft, **keine** Plan-Linien. Sichtbarkeit für Pins immer
    über `viewer.istSichtbar()`. localStorage `ebenen_stapel|ebenen_aus|ebenen_spreizung`.
    Leiste: `.ansicht-wahl` ist `sticky` rechts (am Handy scrollen die Chips darunter durch).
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
      Anhänge, Suche, Vorrat, Etiketten, Diagnose (52 Tests)
- [x] 0.3.0 Anlagenstruktur (Anlage → Teilanlage → …), Anlagen-Übersicht/-Karte, Baum-Editor
- [x] 0.4.0 Fließschema je Anlage (automatisch), Strang verbinden im Plan, Pfeile im Plan
- [x] 0.4.1 Basisimage fest Alpine 3.20; 0.5.0 mehrere Gebäude
- [x] Frontend: 2D/3D/aufgeklappt, Pins, Räume, Suche + Hinfliegen, Karte/Sheet, Formular,
      Setzen/Verschieben/Messen, Kette, Verknüpfen, Fotos, Scanner, Verwaltung, Diagnose
- [x] Lokal mit echter EG-DWG im Browser geprüft (PC + Handy-Viewport, Deep-Links)
- [x] Erster Build auf HA (2026-12-09, 0.4.0, ≈ 8 min), Add-on läuft, Panel in der Seitenleiste
- [ ] Auf HA prüfen: `?b=` übersteht HA-Login-Umweg? Kamera in HA-App (Android/iOS)?
      Upload-Größe durch Ingress? → Diagnose-Reiter
- [x] Kompletter LH-Plansatz (OneDrive `Laeiszhalle/`, 7 DWG UG3…DG): alle Geschosse
      **deckungsgleich** (Raster-Korrelation: Versatz 0,0 m, DG ≤ 0,1 m) → kein Versatz nötig.
      Wände automatisch erkannt (A_Wände_Schraffur, A_Mauer, _SWP_Büroausbau-Wände).
      340 Räume, ~520 Türen, Umwandlung 1–3 s je Plan (0.2.0)
- [ ] OKFF-Höhen: nicht in den Grundrissen (kein Schnitt) → Vorlage hat Schätzwerte
      (UG3 −12 … DG 13,5 m); Rico liefert echte Höhen oder einen Schnitt
- [ ] Danach: TGA-Pläne als Ebenen (Zwei-Punkt-Ausrichtung), EM-Zähler, HA-Live-Werte, Offline
