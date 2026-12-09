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
- **Container**: Alpine 3.20, nur `amd64` (HAOS-VM)

## Projektstruktur
```
gebaeudenavigator/
├── config.yaml build.yaml Dockerfile run.sh  (Optionen bearbeiter, qr_basis_url)
├── app/
│   ├── main.py        # App, Middleware (Absender-IP, Benutzer, Schreibschutz, CSP-Nonce), index.html
│   ├── config.py      # Settings aus GN_*-Umgebung (bei jedem Aufruf frisch gelesen)
│   ├── auth.py        # Benutzer aus X-Remote-User-*; bearbeiter-Liste (leer = alle)
│   ├── db.py models.py kennung.py jobs.py
│   ├── cad/           # dxf_lesen (Rekursion, Einheiten, Räume), layer_vorschlag,
│   │                  # geometrie_format (roh.npz, GNV1-Ansicht), worker (Unterprozess)
│   ├── routers/       # system stamm plaene bauteile szene etiketten
│   └── static/        # index.html style.css js/{main,api,dom,geometrie,viewer,overlay,
│                      #   panel,verwaltung,scanner,foto,druck}.js vendor/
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
   (EG-Plan: 97 Räume). Raum eines neuen Bauteils = nächster Raumstempel ≤ 12 m
   (Näherung, keine Raumpolygone).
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
      Anhänge, Suche, Vorrat, Etiketten, Diagnose (42 Tests)
- [x] Frontend: 2D/3D/aufgeklappt, Pins, Räume, Suche + Hinfliegen, Karte/Sheet, Formular,
      Setzen/Verschieben/Messen, Kette, Verknüpfen, Fotos, Scanner, Verwaltung, Diagnose
- [x] Lokal mit echter EG-DWG im Browser geprüft (PC + Handy-Viewport, Deep-Links)
- [ ] Erster Build auf HA (Build-Dauer LibreDWG!), Ingress-Header, `panel_admin: false`
- [ ] Auf HA prüfen: `?b=` übersteht HA-Login-Umweg? Kamera in HA-App (Android/iOS)?
      Upload-Größe durch Ingress? → Diagnose-Reiter
- [ ] Kompletter Plansatz von Rico: liegen die Geschosse deckungsgleich? OKFF-Höhen
- [ ] Danach: TGA-Pläne als Ebenen (Zwei-Punkt-Ausrichtung), EM-Zähler, HA-Live-Werte, Offline
