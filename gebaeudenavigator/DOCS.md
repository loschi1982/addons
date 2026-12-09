# Gebäudenavigator

Findet Schieber, Unterverteilungen und andere Bauteile im Haus wieder: ein 2,5D-Modell
aus den DWG-Grundrissen, in dem Bauteile punktgenau gesetzt, beschrieben und
miteinander verknüpft werden.

## Konfiguration
| Option          | Beschreibung |
|-----------------|--------------|
| `bearbeiter`    | Liste von HA-Benutzernamen, die Bauteile und Pläne ändern dürfen. **Leer = alle** angemeldeten Benutzer. Alle anderen können nur lesen. |
| `qr_basis_url`  | Adresse, die in die QR-Etiketten gedruckt wird: die Adresse aus der Browserzeile, wenn der Gebäudenavigator in der Seitenleiste geöffnet ist (z. B. `https://homeassistant.elphi.musik/xxxxxxxx_gebaeudenavigator`). Leer = wird beim Drucken aus der aktuellen Adresse übernommen. |

Das Add-on erscheint in der Seitenleiste für **alle** Benutzer (nicht nur Admins).

## Erste Schritte (am PC)
1. **⚙ Verwaltung → Geschosse & Pläne**: Geschosse anlegen (Vorlage oder einzeln).
   **Höhe OKFF** und **Geschosshöhe** aus Schnitt/Plankopf eintragen.
2. Je Geschoss den **Architektur-Grundriss** hochladen (DWG bis 150 MB oder DXF).
   Die Umwandlung dauert wenige Sekunden.
3. **Layer & Einstellungen**: prüfen, welche Layer als *Wand* (3D), *Linie*, *Detail*
   oder *aus* dargestellt werden. Die Vorschläge kommen aus den Layernamen.
   Warnungen beachten: Fehlen Wände, sind sie oft als externe Referenz (XREF) nicht
   eingebunden → beim Planer eine gebundene Datei anfordern.
4. Maßstab mit dem **Lineal** (Abstand messen) an einem bekannten Maß prüfen.

## Bauteile erfassen (Handy oder PC)
- **+ Bauteil** → Stelle im Plan antippen → Name, Typ und **Zugang** (Pflicht:
  „Wie kommt man ran?“) eintragen. Der Raum wird aus dem nächsten Raumstempel vorgeschlagen.
- Karte des Bauteils: **Foto**, **Bearbeiten**, **Verschieben**, **Verknüpfen**, **Etikett**.
- **Verknüpfen** mit Richtung: „versorgt“ (z. B. Schieber → Strang → Pumpe,
  HV → UV), „gehört zu“, „siehe auch“.
- **Was sperrt das ab?** zeigt die Kette stromaufwärts, **Was hängt dran?** stromabwärts –
  im Plan als orange Linie.

## QR-Etiketten
- **Verwaltung → Etiketten**: Adresse und Größe wählen (mit geschätzter Lesedistanz),
  Bauteile auswählen, drucken.
- **Etiketten-Vorrat**: Leere Etiketten vorab drucken und beim Rundgang aufkleben. Wird ein
  solches Etikett gescannt, legt man das Bauteil direkt vor Ort an.
- Scannen mit der normalen Handykamera öffnet das Bauteil in Home Assistant; in der App
  geht es auch über das **QR-Symbol** oben.
- Vor dem großen Druck einmal testen: Etikett drucken, mit dem Handy scannen und in
  **Verwaltung → Diagnose** nachsehen, ob die Kennung angekommen ist.

## Ansicht
- **2D** (Standard am Handy): Grundriss von oben, Raumnummern beim Hineinzoomen.
- **3D**: *Eins* = nur das gewählte Geschoss, *Alle* = übereinander, *Auf* = auseinandergezogen.
- **Suche** nach Kennung, Name, Raum oder Typ – die Ansicht fliegt hin.
- **Filter** blendet Bauteiltypen aus.

## Daten
Alles liegt im Add-on-Ordner `/data` (Datenbank, Pläne, Fotos) und ist damit im
Home-Assistant-Backup enthalten.
