# Gebäudenavigator

Findet Schieber, Unterverteilungen und andere Bauteile im Haus wieder: ein 2,5D-Modell
aus den DWG-Grundrissen, in dem Bauteile punktgenau gesetzt, beschrieben und
miteinander verknüpft werden.

## Konfiguration
| Option          | Beschreibung |
|-----------------|--------------|
| `bearbeiter`    | Liste von HA-Benutzernamen, die Bauteile und Pläne ändern dürfen. **Leer = alle** angemeldeten Benutzer. Alle anderen können nur lesen. |
| `qr_basis_url`  | Adresse, die in die QR-Etiketten gedruckt wird: die Adresse aus der Browserzeile, wenn der Gebäudenavigator in der Seitenleiste geöffnet ist (z. B. `https://homeassistant.elphi.musik/xxxxxxxx_gebaeudenavigator`). Leer = wird beim Drucken aus der aktuellen Adresse übernommen. |

| `em_url`        | Adresse des Energiemanagers (z. B. `http://10.0.0.5:8099`), leer = ohne Energiemanager. |
| `em_benutzer`   | Benutzer im Energiemanager – am besten ein eigener Benutzer **nur mit Leserechten**. |
| `em_passwort`   | Passwort dieses Benutzers (wird nicht angezeigt und nicht protokolliert). |

Das Add-on erscheint in der Seitenleiste für **alle** Benutzer (nicht nur Admins).

## Mehrere Gebäude
- **Gebäudename oben links** (am Handy das Kürzel, z. B. „LH ▾“) antippen → Liste aller
  Gebäude, eines antippen wechselt. Das zuletzt geöffnete Gebäude merkt sich der Browser.
- Jedes Gebäude hat eigene Geschosse, Pläne, Anlagen, Bauteile und Etiketten-Vorrat.
  Die **Bauteiltypen** gelten für alle Gebäude.
- **⚙ Verwaltung → Gebäude**: neues Gebäude mit Name und **Kürzel** anlegen (danach geht es
  direkt zu „Geschosse & Pläne“). Das Kürzel steht vor jeder Kennung (EP-0001) und damit
  auf den Etiketten – es lässt sich nur ändern, solange noch keine Kennung vergeben ist.
  Löschen geht nur bei leeren Gebäuden.
- **QR-Etikett oder Kennung** eines anderen Gebäudes (Scan, Link oder Suche nach
  „EP-0001“) wechselt automatisch dorthin.
- Die **Suche** zeigt zusätzlich, wie viele Bauteile in anderen Gebäuden passen –
  antippen wechselt und sucht dort.

## Erste Schritte (am PC)
1. **⚙ Verwaltung → Geschosse & Pläne**: Geschosse anlegen – in der Laeiszhalle legt **„Vorlage Laeiszhalle
   anlegen“** UG3 … DG auf einmal an, sonst einzeln.
   **Höhe OKFF** und **Geschosshöhe** aus Schnitt/Plankopf eintragen (die Vorlage
   enthält nur Schätzwerte).
2. Je Geschoss den **Architektur-Grundriss** hochladen (DWG bis 150 MB oder DXF).
   Die Umwandlung dauert wenige Sekunden, große Pläne (Elbphilharmonie) bis etwa zwei Minuten.
   Raumstempel (Nummer, Name, Fläche) und Türnummern (`T-EG-208.1` als Text oder
   Türstempel-Blöcke wie `A-07-59a-01`) werden dabei automatisch erkannt.
3. **Layer & Einstellungen**: prüfen, welche Layer als *Wand* (3D), *Linie*, *Detail*
   oder *aus* dargestellt werden. Die Vorschläge kommen aus den Layernamen.
   Warnungen beachten: Fehlen Wände, sind sie oft als externe Referenz (XREF) nicht
   eingebunden → beim Planer eine gebundene Datei anfordern.
4. Maßstab mit dem **Lineal** (Abstand messen) an einem bekannten Maß prüfen.

## Bauteile erfassen (Handy oder PC)
- **+ Bauteil** → Stelle im Plan antippen → Name, Typ und **Zugang** (Pflicht:
  „Wie kommt man ran?“) eintragen. Der Raum wird aus dem nächsten Raumstempel vorgeschlagen.
- Karte des Bauteils: **Foto**, **Bearbeiten**, **Verschieben**, **Verknüpfen**, **Etikett**.
- **Türen** aus dem Plan: Türnummer im Plan antippen (oder suchen) → Karte mit Raum und
  Bauteilen in der Nähe. **Als Bauteil übernehmen** macht daraus ein Bauteil vom Typ *Tür*
  (Kennung = Türnummer, Raum vorbelegt) – dann mit Fotos, Schließung, Etikett usw.
- **Verknüpfen** mit Richtung: „versorgt“ (z. B. Schieber → Strang → Pumpe,
  HV → UV), „gehört zu“, „siehe auch“.
- **Was sperrt das ab?** zeigt die Kette stromaufwärts, **Was hängt dran?** stromabwärts –
  im Plan als orange Linie.

## Anlagen und Teilanlagen
Anlagen sind gegliedert – Anlage → Teilanlage → … (bis 8 Ebenen), z. B.:

```
1     Heizungsanlage
1.1   Heizungsstrang 1
1.1.1 Verteiler Nord
1.2   Heizungsstrang 2
2     Trinkwasser
```

- Die Nummern ergeben sich aus der Reihenfolge und passen sich beim Umsortieren an.
  Fest bleibt die **Kennung** der Bauteile (LH-0042) – sie steht auf dem QR-Etikett.
- **Anlagen-Symbol** oben: Übersicht aller Anlagen. Eine Anlage antippen → Karte mit
  Pfad, Beschreibung und **Aufbau** (Bauteile und Teilanlagen darunter).
- **Im Plan zeigen** hebt alle Bauteile der Anlage samt Teilanlagen hervor; liegen sie auf
  mehreren Geschossen, zeigt die 3D-Ansicht genau diese Geschosse.
- **+ Bauteil** setzt ein neues Bauteil direkt in diese (Teil-)Anlage, **+ Teilanlage**
  legt eine Ebene darunter an, **Bearbeiten** ändert Name, Gewerk, Farbe oder „Gehört zu“
  (umhängen).
- **Verwaltung → Anlagen**: der ganze Baum mit ↑ ↓ zum Sortieren.
- Löschen einer Anlage: ihre Teilanlagen und Bauteile rücken eine Ebene nach oben.
- Die Suche findet Bauteile auch über den Anlagenpfad („Heizungsanlage“ findet alle
  Bauteile beider Stränge).

## AKS-Import aus TGA-Plänen
Haben die TGA-Pläne eine Anlagenkennzeichnung (AKS, z. B. `WSA001KWL002KWZ003` =
Wasseranlage 1 › Kaltwasserleitung 2 › Kaltwasserzähler 3), übernimmt der Gebäudenavigator
daraus Anlagenstruktur und Bauteile:

1. **Verwaltung → AKS-Import → Katalog hochladen**: die Excel-Tabelle mit den Kürzeln
   (Spalten „Kurzzeichen Anlage / Teilanlage / Komponente“ mit Bezeichnung daneben).
   Sie liefert die Klartexte (WSA → Wasseranlage). Gilt für alle Gebäude.
2. **Verwaltung → Geschosse & Pläne**: je Geschoss den TGA-Plan hochladen, Art z. B.
   **TGA Sanitär** (bei einem ganzen Plansatz bleibt die zuletzt gewählte Art stehen).
   TGA-Pläne müssen im selben Koordinatensystem wie die Architektur liegen; ihre Rohre
   erscheinen als **Leitungen** (siehe unten). Pläne bitte **nacheinander** hochladen.
3. **Vorschau berechnen**: zeigt, was neu angelegt bzw. aktualisiert würde – je Plan die
   Anzahl Kennzeichnungen und Datenblöcke, die Anlagen und Hinweise (z. B. AKS doppelt im
   Plan, Kürzel nicht im Katalog). Die Vorschau ändert nichts.
4. **Armaturen ohne AKS**: Datenblöcke ohne AKS-Nummer werden nur für die angehakten
   Produkte übernommen (vorgeschlagen: Absperrventile, Kugelhähne, Absperrklappen,
   Schieber, Druckminderer). Kennung fortlaufend wie sonst (z. B. EPH-0042).
5. **Jetzt importieren**.

Was dabei entsteht:
- Anlage „WSA001 Wasseranlage“ mit Teilanlage „KWL002 Kaltwasserleitung“.
- Bauteil mit **Kennung = AKS**, Typ nach Komponente (Zähler, Pumpe, sonst ein eigener
  Typ je Kürzel, z. B. „DLE Durchlauferhitzer“), Raum aus der AKS, Felder Ort, Produkt,
  DN, Fabrikat, Typ, FM-relevant. Lage aus dem Datenblock, sonst aus der Kennzeichnung.
  **Höhe** über dem Fußboden ebenfalls aus dem Datenblock (so sitzt der Pin in 3D an
  seinem Rohr); ohne Höhe im Plan 1,0 m.
- **Zugang** steht zunächst auf „noch nicht erfasst“ – beim Rundgang nachtragen.
- Zähler haben das Feld **EM-Zähler** für die Nummer im Energiemanager (z. B. KWZ999);
  die Suche findet das Bauteil auch darüber.

Erneut importieren (z. B. nach einer neuen Planrevision) legt nur Neues an und frischt die
Plan-Felder auf. Lage, Name, Typ, Anlage, Zugang und eigene Felder bleiben, entfernte
Bauteile bleiben entfernt. Einzige Ausnahme: Bauteile, die noch auf der Vorgabe-Höhe 1,0 m
stehen und deren Höhe nie von Hand geändert wurde, bekommen die Höhe aus dem Plan
(z. B. alles, was vor Version 0.8.1 importiert wurde). Dafür die TGA-Pläne vorher einmal
**neu umwandeln**.

## Leitungen aus TGA-Plänen
Die Rohre der TGA-Pläne liegen als eigene Ebene über dem Grundriss – farbig nach Medium
(Trinkwasser kalt grün, warm rot, Zirkulation violett, Schmutzwasser braun, Regenwasser
blau …). Das Medium kommt aus dem Layernamen (z. B. `K_412_TWK`, `A_411_SW_HOCH`).

- **Leitungen** (Knopf oben, erscheint, sobald ein Geschoss einen TGA-Plan hat):
  Leitungen ein-/ausblenden und einzelne Medien abwählen; die Liste ist zugleich die
  Legende. In 2D sieht man die Leitungen des gewählten Geschosses, in 3D (Schalter
  **In 3D alle sichtbaren Geschosse**) das ganze Leitungsnetz aller eingeblendeten
  Geschosse – welche Geschosse das sind, bestimmt **Ebenen**. Solange Leitungen
  sichtbar sind, tritt der Grundriss etwas zurück.
- **In 3D** liegen die Rohre in ihrer echten Höhe über dem Fußboden, so wie sie im
  TGA-Plan stehen (z. B. unter der Decke, Abwasser mit Gefälle, Leitungen unter dem
  Boden darunter). Steig- und Fallleitungen stehen senkrecht. In 2D liegen alle flach
  auf dem Grundriss.
- Fallleitungen erscheinen von oben als kleiner Kreis, Formstücke als Umriss.
- Welche Layer Leitung, graue Linie (z. B. Sanitärobjekte) oder ausgeblendet sind
  (Beschriftung, Dämmung, eingebundene Fremdpläne), schlägt der Gebäudenavigator vor;
  ändern unter **Verwaltung → Geschosse & Pläne → Layer**.
- TGA-Pläne, die **vor Version 0.7** hochgeladen wurden, einmal **neu umwandeln** –
  vorher wurden die Rohre nicht gelesen. Ab **Version 0.8** kommt die Höhe dazu: Pläne
  von vorher zeigen die Rohre in 3D flach am Boden, bis sie neu umgewandelt sind.

## Bereich hinter einem Bauteil (Zählerbereich, Strang)
Aus den Rohren aller TGA-Pläne setzt der Gebäudenavigator ein zusammenhängendes
**Leitungsnetz über alle Geschosse** zusammen (je Medium). Damit lässt sich zu einem
Bauteil – z. B. einem Wasserzähler oder Absperrschieber – zeigen, welcher Teil des
Netzes dahinter liegt.

- In der Bauteil-Karte **Bereich dahinter** antippen. Das Netz wird am Bauteil aufgetrennt;
  die Seite ohne den Verteiler (bzw. die nicht ins tiefste Geschoss reicht) ist der Bereich
  dahinter. **Richtung umkehren** zeigt die andere Seite (den Zulauf), **Ganzes Netz** alles,
  was zusammenhängt.
- Im Modell erscheint der Bereich als eigene Ebene in **Orange**, über alle Geschosse und
  durch Wände sichtbar; in 3D werden nur die betroffenen Geschosse gezeigt. Pins anderer
  Bauteile sind solange ausgeblendet, die übrigen Leitungen treten zurück.
  - **durchgezogen**: im Plan verbunden,
  - **gestrichelt orange**: nur über eine im Schacht **versetzt gezeichnete** Steigleitung
    verbunden (bis 1 m Versatz – wahrscheinlich, aber nicht sicher),
  - **gestrichelt magenta**: im Plan gar nicht angeschlossen, trägt aber nur Bauteile
    derselben Anlage (laut AKS) wie der Bereich.
- Darunter eine **Tabelle je Geschoss** (Netzteile, Rohrlänge, Räume, Bauteile); aufgeklappt
  die Räume (nächster Raumstempel an den Rohren – ungefähr) und die Bauteile im Bereich.
  Ein Tipp auf eine Zeile wechselt in das Geschoss.
- Liegen am Bauteil Leitungen mehrerer Medien (z. B. kalt/warm/Zirkulation), lässt sich
  das Medium oben umschalten.
- Bei Zählern steht dazu, hinter welchem Zähler er hängt und welche Zähler hinter ihm
  liegen, und – mit Energiemanager – der Verbrauch der letzten 12 Monate.
- **Als Einspeisung festlegen**: Wo das Wasser (bzw. das Medium) ins Haus kommt, erkennt
  der Gebäudenavigator am Verteiler oder am tiefsten Geschoss. Stimmt das nicht, das
  Bauteil an der Einspeisung (z. B. Hauswasserzähler) so markieren – dann gilt die
  Fließrichtung von dort aus, für den Bereich dahinter, die Zählerbereiche und die
  automatischen Verknüpfungen.
- **Ausblenden** (oder Karte schließen) beendet die Anzeige; im Fenster **Leitungen**
  lässt sich der Bereich auch kurz aus- und einschalten.
- Das Netz wird nach dem Umwandeln von TGA-Plänen automatisch neu berechnet (1,5 Minuten
  nach der letzten Umwandlung, bei EPH etwa eine Minute). Stand und **Jetzt neu berechnen**
  unter **Verwaltung → Geschosse & Pläne → Leitungsnetz**. TGA-Pläne von **vor Version 0.9**
  einmal neu umwandeln – erst dann enthalten sie die Rohrnetzdaten.
- Grenzen: Lücken in den Plänen (nicht verbundene Rohre) trennen das Netz; Kreuzungen
  ohne Formstück verbinden nicht. Das Ergebnis ist eine Hilfe zum Finden, kein Nachweis.

## Zählerbereiche
Welcher Teil des Netzes hinter welchem Zähler liegt, zeigt **Leitungen → Zählerbereiche
zeigen** (oder in der Karte eines Zählers **Zählerbereiche**): je Zähler die Leitungen
stromab bis zum nächsten Zähler in einer eigenen Farbe, über alle Geschosse.

- Im Panel steht der **Zählerbaum**: eingerückt = hängt im Netz hinter dem Zähler darüber.
  Je Zähler Geschosse, Rohrlänge und Anzahl Bauteile im Bereich; mit Energiemanager
  zusätzlich Verbrauch, ungezählter Anteil und Grundlast.
- Eine Zeile antippen hebt nur diesen Bereich hervor (die anderen werden grau), noch
  einmal antippen oder **Alle farbig** zeigt wieder alle. **Karte** öffnet den Zähler.
- Bei mehreren Medien (Trinkwasser kalt, warm …) oben umschalten.
- „kein eigener Bereich im Plan“: der Zähler sitzt im Plan am Leitungsende oder neben dem
  Strang – dann ist sein Bereich aus den Plänen nicht ablesbar.
- Netzteile vor dem ersten Zähler (oder in Netzen ohne Zähler) bleiben ungefärbt.

## Energiemanager
Mit `em_url`, `em_benutzer` und `em_passwort` (siehe Konfiguration) holt der
Gebäudenavigator Werte aus dem Energiemanager. Zuordnung über das Feld **EM-Zähler** des
Zähler-Bauteils: beim Bearbeiten eine Auswahlliste der EM-Zähler; eingetragen wird der
Zählername aus dem Energiemanager (der Teil vor „ - “) oder dessen Zählernummer.

In der Karte eines Zählers erscheint der Abschnitt **Energiemanager**:
- **Letzte 12 Monate** gegen den **Vorjahreszeitraum**, als Balken je Monat
  (grau = Vorjahr, hellblau = laufender Monat),
- **Unterzähler (EM)** und **Ungezählter Rest** = Zähler minus Summe seiner Unterzähler
  laut Zählerbaum im Energiemanager,
- **Grundlast nachts**: kleinster Stundenwert je Tag der letzten 4 Wochen gegen dieselben
  Tage im Vorjahr. Hinweise **Dauerlauf** (nur bei Unterzählern: nachts an allen 7 letzten
  Tagen Verbrauch – Hauptzähler laufen nachts oft durch) und **Grundlast gestiegen** (über
  das 1,5-Fache des Vorjahres). **Hauptzähler** = oberster Zähler im Zählerbaum des
  Energiemanagers oder direkt darunter (z. B. Hauswasserzähler und die Bereichszähler);
  alles darunter ist **Unterzähler**. Virtuelle Summenzähler zählen dabei nicht mit.
- **Im EM unter**: die Zähler darüber im Zählerbaum des Energiemanagers.

Die Werte werden eine Stunde zwischengespeichert. Beim ersten Öffnen der Zählerübersicht
holt der Gebäudenavigator die Werte aller Zähler im Hintergrund – das kann ein bis zwei
Minuten dauern; solange steht dort „Werte werden geholt (x von y)“. Ist der Energiemanager
nicht erreichbar, läuft der Gebäudenavigator ohne die Werte weiter. Der Status steht unter
**Verwaltung → Geschosse & Pläne → Verknüpfungen aus dem Netz**.

## Schema und Fließrichtung
Grundlage sind die „versorgt“-Verknüpfungen zwischen Bauteilen. Daraus entsteht ohne
Zeichnen ein Fließschema; im Plan erscheinen dieselben Verbindungen als Pfeile.

- **Automatisch aus dem Leitungsnetz**: Sobald das Leitungsnetz berechnet ist, verknüpft
  der Gebäudenavigator die Bauteile, die an den Rohren sitzen, in Fließrichtung
  (Einspeisung → Zähler → Schieber …; bei Abwasser zur Grundleitung hin). Dazu kommen
  „versorgt“-Verbindungen aus dem Zählerbaum des Energiemanagers, wenn das Netz sie nicht
  schon zeigt. Im Schema sind sie **blau** (Netz) bzw. **violett** (Energiemanager),
  **gestrichelt** = nur über einen versetzt gezeichneten Schacht verbunden (unsicher);
  in der Karte tragen sie das Zeichen **automatisch**.
- Sie werden nach jeder Netzberechnung und nach Änderungen an Bauteilen (Lage, Typ,
  Geschoss) neu abgeglichen. Eine **gelöschte** automatische Verbindung wird nicht wieder
  angelegt; eine von Hand angelegte Verbindung in Gegenrichtung hat Vorrang.
  Stand und **Jetzt ableiten** unter **Verwaltung → Geschosse & Pläne → Verknüpfungen aus
  dem Netz**.

- **Strang verbinden** (Anlagen-Karte): im Plan die Bauteile **in Fließrichtung**
  nacheinander antippen (Übergabe → Schieber → Verteiler …). Jedes Paar wird verbunden.
  **Rückgängig** löst die letzte Verbindung, **Neuer Abzweig**: nächstes Antippen beginnt
  einen neuen Ast (z. B. wieder an der Übergabe), **Fertig** beendet.
  Geht auch über mehrere Geschosse (Geschoss wechseln und weiter antippen).
- **Schema** (Anlagen-Karte): alle Bauteile der Anlage samt Teilanlagen von links
  (Quelle) nach rechts. Gestrichelt = Bauteil einer anderen Anlage, das direkt
  angeschlossen ist. Unverbundene Bauteile stehen unten unter „Noch nicht verbunden“.
  Ein Rücklauf zur Quelle wird als Linie unter dem Schema zurückgeführt.
  Bauteil antippen → Karte im Plan. **Verbinden** im Schema: erst das versorgende, dann
  das versorgte Bauteil antippen (und so weiter); eine Verbindung antippen löscht sie.
- **Im Plan zeigen** zeichnet die Verbindungen der Anlage als Pfeile in Anlagenfarbe.
- Die Anordnung im Schema ist automatisch; sie folgt allein den Verbindungen.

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
- **2D** (Standard am Handy): Grundriss von oben, Raum- und Türnummern beim Hineinzoomen.
- **3D**: Über **Ebenen** wählen, welche Geschosse zu sehen sind – *Nur gewähltes*,
  *Mit darunter* (Standard: gewähltes Geschoss und alles darunter, wie ein Schnitt durchs Haus)
  oder *Alle* – oder einzelne Geschosse per Haken aus- und einblenden.
  **Auseinanderziehen** (Schieberegler) spreizt die Geschosse um bis zu 30 m.
  Das gewählte Geschoss wird voll gezeichnet, die anderen nur als blasse Wände.
- **Suche** nach Kennung, Name, Raum, Typ oder Türnummer – die Ansicht fliegt hin.
- **Filter** blendet Bauteiltypen aus, ebenso die Raum- und Türnummern im 2D-Plan.

## Daten
Alles liegt im Add-on-Ordner `/data` (Datenbank, Pläne, Fotos) und ist damit im
Home-Assistant-Backup enthalten.
