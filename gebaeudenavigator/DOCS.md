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
  HV → UV), „gehört zu“, „siehe auch“ – oder als Zusammenhang: „regelt“, „überwacht“,
  „schaltet ab“, „misst“, „gehört zusammen mit“ (siehe *Zusammenhänge zwischen Bauteilen*).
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
  mehreren Geschossen, zeigt die 3D-Ansicht genau diese Geschosse. Mit Leitungsnetz aus den
  TGA-Plänen kommen die **Leitungen der Anlage** dazu (siehe „Anlagen mit ihren Leitungen“).
- **+ Bauteil** setzt ein neues Bauteil direkt in diese (Teil-)Anlage, **+ Teilanlage**
  legt eine Ebene darunter an, **Bearbeiten** ändert Name, Gewerk, Farbe oder „Gehört zu“
  (umhängen).
- **Verwaltung → Anlagen**: der ganze Baum mit ↑ ↓ zum Sortieren.
- Löschen einer Anlage: ihre Teilanlagen und Bauteile rücken eine Ebene nach oben.
- Die Suche findet Bauteile auch über den Anlagenpfad („Heizungsanlage“ findet alle
  Bauteile beider Stränge).

### Namen aus den Plänen
Nach dem AKS-Import heißen alle Anlagen einer Art gleich („RLT905 Lufttechnische Anlagen“). Wofür eine
Lüftungsanlage da ist, steht in den Lüftungs-, Heizungs- und Kälteplänen als Text neben ihrer Kurznummer
(„Anl. 95 - Archiv“) und im Standort-Text des Energiemanagers („RLT905 Archiv 2.OG“).
**Verwaltung → Anlagen → Namen aus den Plänen …** liest diese Texte und schlägt je Anlage einen Namen vor:

- Unter **Fundstelle** steht der Originaltext mit Geschoss (bzw. „EM“). Stehen in den Plänen verschiedene Namen,
  sind sie als Auswahl unter dem Eingabefeld; die Zahl dahinter sagt, an wie vielen Stellen der Name steht.
- **Angehakt** sind nur Namen ohne Widerspruch, die bei keiner anderen Anlage vorkommen. „Gleicher Name auch
  bei …“ kann stimmen (zwei Anlagen für denselben Bereich) oder ein Schreibfehler in der Quelle sein.
- Jeder Name lässt sich vor dem Übernehmen ändern; eine eigene Eingabe setzt den Haken von selbst.
- **auch Anlagen ohne Namen im Plan** zeigt den Rest zum Eintragen von Hand. Die Räume, in denen die Bauteile
  der Anlage hängen, stehen als Hinweis daneben – sie sagen nicht sicher, was die Anlage versorgt.
- **Ausgewählte übernehmen** setzt den Namen hinter die Kennzeichnung: „RLT905 Archiv“. Ohne Klick wird nichts
  geschrieben. Danach findet die Suche die Anlage und ihre Bauteile über diesen Namen, und die Vorschläge
  unter *EM-Zähler zuordnen* berücksichtigen ihn.

Anlagen, die schon von Hand benannt sind, erscheinen nicht. Ein erneuter AKS-Import ändert Namen nicht. Die Pläne
müssen dafür nicht neu umgewandelt werden. Vorschläge gibt es fast nur für Lüftungsanlagen: Andere Anlagen nennen
die Pläne nicht mit Namen.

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
   erscheinen als **Leitungen** (siehe unten). Ein ganzer Plansatz darf auf einmal
   hochgeladen werden: umgewandelt wird nacheinander (Stand „wartet (3 davor)“, siehe
   „Daten und Auslastung“).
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
  Steht ein **Zähler nur als Kennzeichnung** im Plan (Heizungspläne: das Etikett „WMZ“
  liegt neben dem Rohr, das Zählersymbol selbst hat keine AKS), sitzt er auf dem passenden
  Zählersymbol bis 5 m daneben (Wärme-/Kältemengenzähler bzw. Wasserzähler, jedes Symbol
  nur einmal). Die Vorschau zählt diese Fälle unter „Zähler am Symbol“.
  Ebenso **Lüftungsbauteile** (die Lüftungspläne haben keine Datenblöcke, nur Etiketten):
  Brandschutz-, Entrauchungs- und Jalousieklappen, Ventilatoren, Volumenstromregler, Filter,
  Erhitzer und Kühler sitzen auf dem passenden Bauteil im Plan bis 2,5 m neben dem Etikett –
  mit dessen Höhe („Bauteile am Plan-Objekt“). Andere Kürzel bleiben am Etikett.
  **Höhe** über dem Fußboden ebenfalls aus dem Datenblock (so sitzt der Pin in 3D an
  seinem Rohr); ohne Höhe im Plan 1,0 m.
- **Zugang** steht zunächst auf „noch nicht erfasst“ – beim Rundgang nachtragen.
- Zähler haben das Feld **EM-Zähler** für die Nummer im Energiemanager (z. B. KWZ999);
  die Suche findet das Bauteil auch darüber.
- **Stromverteiler** (Starkstrompläne, Art **TGA Elektro (Starkstrom)**): Unterverteiler und
  NS-Hauptverteiler stehen im Plan nur als Teilanlage (z. B. `NSI001UNV001`), sind aber ein
  Schrank – sie werden Bauteile (Typ Unterverteilung bzw. Hauptverteilung, Kennung = AKS).
  Name und Zuleitung kommen aus der Beschriftung daneben („03-B1S SV-Allg. Zul. aus 02-B1S-HV“
  → Name „03-B1S SV-Allg.“, Felder **Verteiler** „03-B1S“ und **Einspeisung von** „02-B1S-HV“).
  Steht die Beschriftung mehr als 3 m entfernt (bis 10 m), meldet die Vorschau das zum Prüfen.
  Beschriftete Verteiler **ohne AKS** (z. B. Hotel- oder Gastro-UV) werden ebenfalls Bauteile
  („Stromverteiler ohne AKS“), je Name einmal; Beschriftungen eines anderen Geschosses und
  Daten-/Antennenverteiler nicht. Die Kennzeichnungen stecken bei den EPH-Plänen im
  eingebundenen Verteilerplan – dafür die Starkstrompläne mit Version 0.16 umwandeln.
  Aus „Einspeisung von“ entstehen „versorgt“-Verknüpfungen (siehe *Schema und Fließrichtung*);
  an die Verteiler kommt über das Feld **EM-Zähler** der Stromzähler aus dem Energiemanager.
- **GA-Schaltschränke** (Gebäudeautomationspläne, Art **TGA Gebäudeautomation**): ein Schrank
  steht im Plan nur als Teilanlage „Schaltschrank“ einer GA-Anlage (z. B. `LST901SSS001`) – er wird
  ein Bauteil vom Typ **Schaltschrank** (Kennung = AKS), auch wenn Komponenten darunter hängen
  (Leckagewächter im Schrank). Sitzt das Schrank-Symbol auf einer Funktionserhalt-Ebene (E90), heißt
  das Bauteil „Schaltschrank (E90)“ und bekommt das Feld **Funktionserhalt**.
- **GA-Komponenten am Symbol**: Raumbediengeräte, Fühler, CO-Melder, Hupen, Leckage-Melder,
  Reparaturschalter … haben im GA-Plan nur ein Etikett neben dem Symbol. Sie sitzen auf dem
  passenden Symbol bis 1,5 m daneben, Schaltschränke auf dem Schrank-Symbol bis 3 m („GA am
  Symbol“). Komponenten an Lüftungsgeräten haben meist kein eigenes Symbol und bleiben am Etikett.
  Gewerk ist das der Anlage: der Temperaturfühler einer Zuluftanlage gehört zur Lüftung.

- **Sondernummern**: Anlagen, deren Nummer nicht aus drei Ziffern besteht, kommen ebenfalls mit –
  Buchstaben und Ziffer (`RLTXY9`), Ziffern und Buchstabe (`RLT93a`, gespeichert als `RLT93A`) oder eine
  Anlage für zwei Geräte (`RLT8+9`). Der Buchstabe O an Stelle einer Null wird zur Null. Der Bericht
  nennt diese Anlagen („entspricht nicht dem AKS-Schema – so übernommen“).
- **Zusammenhänge** zwischen den Bauteilen (Ventil regelt Kühldecke …) werden beim Import gleich
  mit abgeleitet, siehe *Zusammenhänge zwischen Bauteilen*.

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
Heizung und Kälte stehen oft in denselben Plänen und heißen beide nur VL/RL – dann
entscheidet die Kostengruppe: `K_422_VL_STATISCH` ist **Heizung Vorlauf**, `K_435_VL_6-12`
**Kälte Vorlauf** (43x = Kälte). Kältemittelleitungen (`…KAELTEMITTEL`, Saug-/
Flüssigkeits-/Druckleitung `SL`/`FL`/`DL` der Kühlräume) sind ein eigenes Medium, die
Begleitheizung (Heizband) bleibt eine graue Linie.
Lüftungskanäle nach Luftart: **Zuluft**, **Abluft** (auch Fett- und Spülabluft), **Außenluft**,
**Fortluft** (auch „Abluft-Fortluft“), Umluft und **Entrauchung**; sie gehören zum Gewerk
**Lüftung**, Kälte-Leitungen zum Gewerk **Kälte** (beide einzeln ein- und ausblendbar).
Kanäle erscheinen von oben als **Umriss** wie im Lüftungsplan, in 3D als **Kasten** in ihrer
echten Höhe; die Brandschutzbekleidung (`…PROMAT`) ist ausgeblendet.

- Ein- und ausblenden über **Ebenen** (siehe *Ansicht*): je Gewerk, aufgeklappt je
  Medium – die Liste ist zugleich die Legende. In 2D sieht man die Leitungen des gewählten
  Geschosses, in 3D (Schalter **Leitungen aller sichtbaren Geschosse**) das ganze
  Leitungsnetz aller eingeblendeten Geschosse. Solange Leitungen sichtbar sind, tritt der
  Grundriss etwas zurück.
- **In 3D** liegen die Rohre in ihrer echten Höhe über dem Fußboden, so wie sie im
  TGA-Plan stehen (z. B. unter der Decke, Abwasser mit Gefälle, Leitungen unter dem
  Boden darunter). Steig- und Fallleitungen stehen senkrecht. In 2D liegen alle flach
  auf dem Grundriss.
- Fallleitungen erscheinen von oben als kleiner Kreis, Formstücke als Umriss.
- Welche Layer Leitung, graue Linie (z. B. Sanitärobjekte) oder ausgeblendet sind
  (Beschriftung, Dämmung, eingebundene Fremdpläne), schlägt der Gebäudenavigator vor;
  ändern unter **Verwaltung → Geschosse & Pläne → Layer**.
- **Starkstrom, Fernmelde, Gebäudeautomation** haben keine Leitungen nach Medium, sondern
  **je Kostengruppe eine Ebene** (eigene Farbe, eigener Schalter), z. B. **443 NS-Schaltanlagen**,
  **444 NS-Installation** (Steckdosen, Trassen, Unterverteiler), **445 Beleuchtung** und
  **445 Sicherheitsbeleuchtung** (eigene Ebene), 446 Blitzschutz; 451 Telekommunikation …
  457 Übertragungsnetze; 480 Gebäudeautomation. Die Kostengruppe kommt aus dem Layernamen
  (`H_445_BELEUCHTUNG`, `K_444_INSTALLATIONSGERAETE`). Im Ebenen-Fenster heißen sie
  **Plan-Ebenen** bzw. **Kostengruppen** (bei der Gebäudeautomation **Themen**, siehe unten). Steckt im Plan ein eingebundener Plan derselben
  Kostengruppen (EPH: Verteilerplan mit NSHV, Unterverteilern, Trassen), bleiben dessen Layer
  an; Architektur und fremde Kostengruppen darin bleiben aus. Ein Leitungsnetz („Bereich
  dahinter“) gibt es für diese Ebenen nicht.
- TGA-Pläne, die **vor Version 0.7** hochgeladen wurden, einmal **neu umwandeln** –
  vorher wurden die Rohre nicht gelesen. Ab **Version 0.8** kommt die Höhe dazu: Pläne
  von vorher zeigen die Rohre in 3D flach am Boden, bis sie neu umgewandelt sind.

## Höhen aus Deckenspiegeln
Deckenspiegel (Deckenpläne) tragen **Höhenkoten** – Oberkante Fertigfußboden (OKFF),
Unterkante Rohdecke (UKRD), Unterkante abgehängte Decke (UKAD), meist als absolute Höhen
(z. B. „OKFF +12.40“, „UKAD ~15.20“). Daraus holt der Gebäudenavigator:

- **Geschosshöhen**: Deckenspiegel je Geschoss unter **Verwaltung → Geschosse & Pläne** mit
  der Art **Deckenspiegel (Höhen)** hochladen (mehrere je Geschoss sind möglich; sie
  erscheinen nicht im Modell). Am Plan steht danach, wie viele Koten gefunden wurden. Im
  Abschnitt **Höhen aus Deckenspiegeln** steht je Geschoss die häufigste Fußbodenkote und
  der **Vorschlag** für Höhe (relativ zum Geschoss mit Höhe 0, meist EG) und Geschosshöhe (bis
  zum Fußboden darüber). Übernommen wird erst mit **Übernehmen** (je Geschoss) bzw. **Alle
  Vorschläge übernehmen** – vorher ändert sich nichts. Steht in einem Geschoss keine
  Fußbodenkote, aber die Rohdecke darunter (OKRD), wird der Fußbodenaufbau aus den anderen
  Geschossen dazugerechnet (Hinweis in der Tabelle). Steht im Deckenspiegel gar keine
  Fußbodenhöhe, gibt es keinen Vorschlag – dann die Höhe von Hand eintragen (z. B. aus einem
  Schnitt). Die Deckenhöhen dieses Geschosses richten sich danach und zählen nur, solange sie
  in die Geschosshöhe passen.
- **Leuchten und Melder in 3D**: die Ebenen **445 Beleuchtung**, **Sicherheitsbeleuchtung**,
  **454 Elektroakustik** (Lautsprecher) und **456 Gefahrenmelde/Alarm** der Elektro- und
  Fernmeldepläne hängen in 3D unter der Decke – an jeder Stelle die Höhe der nächsten Kote
  (abgehängte Decke vor Rohdecke, bis 12 m entfernt, sonst die typische Deckenhöhe des
  Geschosses). Das geschieht von selbst, sobald
  der Deckenspiegel umgewandelt ist; ohne Deckenspiegel bleiben die Ebenen am Boden.
- **Bauteile an der Decke**: Bauteiltypen mit Haken **Decke** (Reiter *Bauteiltypen*;
  vorbelegt für Leuchten, Melder, Lautsprecher, nicht Hand-/Druckknopfmelder) können mit
  **Bauteile an der Decke auf Deckenhöhe setzen** auf die Deckenhöhe ihres Standorts gesetzt
  werden. Das betrifft nur Bauteile, die noch auf der Vorgabehöhe 1,0 m stehen und nie von
  Hand in der Höhe geändert wurden; die Änderung steht in der Historie des Bauteils.

## Elektrogeräte und Stromkreise
Leuchten, Steckdosen, Schalter, Melder, Anschlüsse … der Starkstrom- und Fernmeldepläne
sind **anklickbar**, ohne dass man sie als Bauteile anlegen muss (wie die Türnummern).
Sie kommen aus den Symbolen auf den Kostengruppen-Ebenen (444 Installation, 445 Beleuchtung,
Sicherheitsbeleuchtung, 45x …); Kennzeichnungs- und Datenblöcke zählen nicht.

- **Im Plan**: ab etwa Raumgröße im Bild (Hereinzoomen) liegt über jedem Gerätesymbol des
  gewählten Geschosses ein kleiner Ring in der Farbe seiner Ebene. Antippen öffnet die
  **Gerätekarte**: Gerät (z. B. „Steckdose 2-fach“, „Leuchte L12“), Stromkreis(e), Verteiler,
  nächster Raum, Ebene, Höhe (an der Decke, wenn ein Deckenspiegel da ist) und die übrigen
  Angaben aus dem Plan. Ausgeblendete Ebenen (*Ebenen*-Fenster) blenden auch ihre Geräte aus.
- **Stromkreis**: steht am Gerät ein Stromkreis wie `01-X1A-12`, gehört er zum Verteiler
  `01-X1A` – das ist der Verteiler-Bauteil mit dem Feld **Verteiler** `01-X1A` bzw.
  `01-X1A-UV` (der Zusatz UV/HV/SV … darf fehlen, solange der Name eindeutig ist). Auf der
  Karte führt der Verteiler-Link zur UV; **n Geräte** hebt alle Geräte dieses Stromkreises
  hervor, über alle Geschosse, mit gestrichelten Linien zur UV. Geräte mit mehreren
  Stromkreisen (z. B. Leuchte mit Notlicht) stehen bei jedem.
- **Suche**: einen Stromkreis eintippen (`01-X1A-12`) zeigt gleich seine Geräte; ein
  Anfang (`01-X1A-1`) listet die passenden Stromkreise.
- **An der UV**: der Knopf **Stromkreise (Plan)** auf der Karte eines Verteilers listet seine
  Stromkreise mit Anzahl und Art der Geräte und den Geschossen und hebt alle Geräte hervor;
  ein Stromkreis daraus zeigt nur dessen Geräte. **Hervorhebung aus** im *Ebenen*-Fenster
  beendet das.
- **Als Bauteil übernehmen** (Gerätekarte) braucht man nur, wenn ein Gerät Fotos, Zugang,
  QR-Etikett oder Verknüpfungen bekommen soll. Name, Stelle, Höhe, Raum und das Feld
  **Stromkreis** werden vorbelegt, den Typ wählt man selbst. Das Bauteil bekommt dann von
  selbst eine „versorgt“-Verknüpfung von seiner UV („Was sperrt das ab?“).
- Geräte ohne Stromkreis im Plan sind trotzdem anklickbar (Karte ohne Verbindung).
- Starkstrom- und Fernmeldepläne, die **vor Version 0.19** hochgeladen wurden, einmal **neu
  umwandeln** – vorher wurden die Geräte nicht gelesen. Die Anzahl steht danach am Plan
  (**Geräte n**).

### Stromkreis von Durchlauferhitzer, Umluftkühler, Hygienespülung …
Diese Bauteile kommen aus den Sanitär-, Heizungs- und Kälteplänen, ihr Stromanschluss steht im
Starkstromplan. Der Gebäudenavigator bringt beides zusammen, wenn

- das Anschluss-Symbol im Plan das Gerät **nennt** („DLE 21 kW“, „ULK“, „Anschl. Hygienespülung“),
- ein **passendes Bauteil** im selben Geschoss höchstens **1,5 m** daneben liegt (bei mehreren das
  nächste, jedes Symbol nur einmal).

Erkannt werden Durchlauferhitzer, Hygienespülung, Umluftkühler, Splitgerät, Pumpe, Hebeanlage,
Ventilator, Rohrbegleitheizung, Druckhaltung, Druckerhöhung, Lufterhitzer, Leckagemelder,
Rauchschutzvorhang, Enthärtung, Osmose und Fettabscheider. Die Nähe allein genügt nicht: neben fast
jedem Bauteil liegt irgendeine Steckdose. Steht am Symbol nur „230 V“, bleibt das Bauteil deshalb
ohne Stromkreis.

- **Karte des Bauteils**: Zeile **Stromkreis** mit Verteiler, dem Text aus dem Plan und dem Abstand
  zum Symbol. Der Stromkreis führt zu allen Geräten daran, der Text zum Symbol im Plan.
- **Karte des Symbols**: **Anschluss für** nennt das Bauteil. **Karte des Stromkreises**:
  **Versorgte Bauteile**.
- **„Was sperrt das ab?“** nennt am Durchlauferhitzer neben den Wasserschiebern auch den Verteiler.
  Beim Schieber dahinter steht er nicht – der Strom endet am Gerät. Auch das Schema zeigt diese
  Verbindungen nicht.
- **Fehlt oder stimmt er nicht?** Stromkreis im Feld **Stromkreis** des Bauteils eintragen, das gilt
  vor dem Plan. Eine falsche Verbindung in der Karte löschen (**×**); sie kommt nicht wieder.
- Nach dem Update auf 0.24.0 entstehen die Verbindungen von selbst, etwa eine Minute nach dem
  Start. Pläne müssen nicht neu umgewandelt werden. Die Anzahl steht unter **Verwaltung → Geschosse &
  Pläne → Verknüpfungen aus dem Netz**.

## Gebäudeautomation (GA-Pläne)
GA-Pläne (Art **TGA Gebäudeautomation**) stehen oft nur unter der Kostengruppe 480, dafür mit
dem Thema im Layernamen (`H_480_Feldgeraete`, `K_480_Schaltschrank_E90`). Jedes Thema ist eine
eigene Ebene im Gewerk **Gebäudeautomation** (im Ebenen-Fenster unter **Themen**):

| Ebene | Inhalt (Beispiele) |
|---|---|
| 480 Feldgeräte | Temperatur-, Feuchte-, Luftqualitätsfühler, Ventilatoren, Leckage-Melder, Reparaturschalter |
| 480 Einzelraumregelung | Einzelraumregler, Raumbediengeräte, ERR-Schränkchen |
| 480 Schaltschränke | Schaltschränke mit und ohne Funktionserhalt (E90 steht im Namen) |
| 480 BSK-Verteiler | Verteiler für die Brandschutzklappen |
| 480 CO-Warnanlage | CO- und Gasmessfühler, Warntransparente |
| 480 Hupen / Not-Aus | Hupen, Warnhupen, Not-Aus-Schalter |
| 480 Nachströmung, Regelzonen, Revisionsöffnungen | Nachström-Öffnungen, Zonen-Schraffur, Revisionsöffnungen |

Andere Themen landen in **480 Gebäudeautomation sonstiges**; Layer mit eigener Kostengruppe
(481 …) behalten ihre Kostengruppen-Ebene. Beschriftung bleibt aus.

- Die **Symbole** sind anklickbar wie die Elektrogeräte (siehe oben), mit lesbarem Namen
  („Temp-F“ → Temperaturfühler, „SS 800x400“ → Schaltschrank 800 × 400). Einen Stromkreis
  haben GA-Symbole nicht.
- Die **AKS-Kennzeichnungen** der GA-Pläne übernimmt der AKS-Import (siehe dort): Schaltschränke
  werden Bauteile, Komponenten sitzen auf ihrem Symbol. Ein Symbol, auf dem ein Bauteil sitzt,
  zeigt auf seiner Karte **Bauteil öffnen**. Wird ein Schrank-Symbol von Hand übernommen, sind
  Typ **Schaltschrank** und Funktionserhalt vorbelegt.
- GA-Pläne enthalten keine Zähler; die Zähler kommen aus dem Energiemanager (Feld **EM-Zähler**).

## Außenhaut (Fassade und Dach)
Ein Gebäude kann eine **Außenhaut** bekommen: Fassade, Dachfläche und Fassadenelemente
(Fenster, Paneele). In 3D steht sie halb durchsichtig um die Geschosse; **Ebenen → Gebäude →
Außenhaut** schaltet sie ein und aus. Oben wird sie über dem höchsten sichtbaren Geschoss
abgeschnitten, damit man von oben in das gewählte Geschoss sieht. Ist ein Geschoss „auf dem
Dach“ zu sehen, erscheint die ganze Hülle. Mit **Abstand** (Geschosse auseinandergezogen)
ist sie aus, weil sie dann zu keinem Geschoss passt.

- **Einlesen**: unter **Verwaltung → Geschosse & Pläne → Außenhaut** eine JSON-Datei hochladen
  (ersetzt die vorhandene nach Rückfrage). Alle Lagen in Gebäudekoordinaten (Meter, wie die
  Position eines Bauteils), Höhen relativ wie die Geschosshöhen:
  ```json
  {
    "format": "gn-huelle-1",
    "quelle": "Fassadenansichten 2024",
    "unten": 0,
    "kante": [[-20, -10, 10], [20, -10, 10], [20, 10, 10], [-20, 10, 10]],
    "punkte": [{"name": "First 1", "x": -15, "y": 0, "z": 15},
               {"name": "First 2", "x": 15, "y": 0, "z": 15}],
    "elemente": [{"x0": -20, "y0": -10, "x1": -18, "y1": -10, "z0": 3, "z1": 6,
                  "name": "Süd 1", "typ": "F1", "bereich": "Büro"}]
  }
  ```
  - `kante`: Dachrand (Traufe/Attika) als Ring [x, y, Höhe], mindestens 3 Punkte. Die
    Fassade läuft senkrecht von `unten` (sonst vom tiefsten Geschoss) bis zu dieser Kante.
  - `punkte`: Höhenpunkte auf dem Dach (First, Kehlen, Tiefpunkte). Zwischen Kante und
    Punkten wird die Fläche aus Dreiecken gebildet. **Grate und Firste als Punktreihe**
    angeben, sonst schneidet die Fläche quer darüber.
  - `elemente`: Fassadenelemente als senkrechte Rechtecke von (x0, y0) bis (x1, y1), Höhe
    z0 … z1; `name`, `typ` und `bereich` (Nutzungsbereich) sind frei.
- **Zuschnitt der Grundrisse**: Sobald es eine Außenhaut gibt, fällt in den Architektur-Grundrissen alles
  weg, was mehr als 3 m außerhalb der Dachkante liegt – Detailschnitte, Ansichten und Legenden, die im
  Plan neben dem Grundriss gezeichnet sind und sonst in 3D als Wandstücke herumstehen. Das gilt in 2D und
  3D und unabhängig davon, ob die Ebene Außenhaut zu sehen ist; die Bodenplatte schrumpft mit.
- **Höhenpunkte** lassen sich in der Verwaltung einzeln ergänzen und löschen (aufklappbare
  Liste im Abschnitt Außenhaut), etwa wenn die Dachfläche an einer Stelle nicht stimmt.
- **Auf Dach** (Haken in der Geschosstabelle): die Plan-Ebenen, Geräte und Bauteile dieses
  Geschosses liegen in 3D auf der Dachfläche statt auf einer festen Höhe – für die
  Dachaufsicht eines Hauses mit schrägem oder gewölbtem Dach. In 2D ändert sich nichts.
- **Fassadenelement antippen** (3D) öffnet seine Karte: Fassade, Elementtyp,
  Nutzungsbereich, Breite, Höhe, das Geschoss dahinter und der nächste Raum. **Als Bauteil
  übernehmen** legt ein Bauteil vom Typ **Fassadenelement / Fenster** an. Der Pin steht knapp
  hinter der Fassade in dem Geschoss, in dem die Mitte des Elements liegt. Name und die
  Felder Fassade, Elementtyp und Nutzungsbereich sind vorbelegt. Danach zeigt die Karte des
  Elements **Bauteil öffnen**.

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
- **Luft und Wasser getrennt**: Brandschutz-, Entrauchungs- und Jalousieklappen, Ventilatoren,
  Volumenstromregler, Filter und Lüftungsgeräte hängen nur an Lüftungskanälen, alle anderen
  Bauteile (Zähler, Pumpen, Ventile …) nie – auch wenn ein Kanal näher liegt. Nennt die Anlage
  eine Luftart („Zuluftanlage“, „Abluftkanal“), gilt diese zuerst; ein Lüftungsgerät hängt
  sonst in jedem Luftnetz. Ein Filter einer Sanitäranlage zählt als Wasserfilter.
- **Zähler nur am eigenen Medium** (ab 0.22.1): Ein Zähler hängt nur an einer Leitung, die zu dem passt, was er misst –
  ein Kältezähler nie am Trinkwasser, ein Kaltwasserzähler nicht an der Warmwasserleitung daneben. Maßgeblich ist das
  Feld **Medium** am Zähler (Kaltwasser, Warmwasser, Wärme, Kälte, Gas …), sonst das Kürzel der Kennung (KWZ, WWZ, WMZ,
  KMZ, GAZ). Wärmemengenzähler einer Kälteanlage zählen als Kältezähler, an Lüftungsgeräten ist beides möglich. Liegt
  keine passende Leitung näher als 0,5 m, bleibt der Zähler ohne Leitung; stimmt das Medium nicht, das Feld am Bauteil
  ändern. Zähler ohne Angabe hängen wie bisher an der nächsten Leitung.
- **Elektro-Bauteile** (Verteilungen, Stromzähler …) hängen an keiner Leitung und haben keinen „Bereich dahinter“.
- Bei Zählern steht dazu, hinter welchem Zähler er hängt und welche Zähler hinter ihm
  liegen, und – mit Energiemanager – der Verbrauch der letzten 12 Monate.
- **Als Einspeisung festlegen**: Wo das Wasser (bzw. das Medium) ins Haus kommt, erkennt
  der Gebäudenavigator am Verteiler oder am tiefsten Geschoss. Stimmt das nicht, das
  Bauteil an der Einspeisung (z. B. Hauswasserzähler) so markieren – dann gilt die
  Fließrichtung von dort aus, für den Bereich dahinter, die Zählerbereiche und die
  automatischen Verknüpfungen.
- **Ausblenden** (oder Karte schließen) beendet die Anzeige; im Fenster **Ebenen**
  lässt sich der Bereich auch kurz aus- und einschalten.
- Das Netz wird nach dem Umwandeln von TGA-Plänen automatisch neu berechnet (1,5 Minuten
  nach der letzten Umwandlung, bei EPH etwa eine Minute). Stand und **Jetzt neu berechnen**
  unter **Verwaltung → Geschosse & Pläne → Leitungsnetz**. TGA-Pläne von **vor Version 0.9**
  einmal neu umwandeln – erst dann enthalten sie die Rohrnetzdaten.
- **Lüftungskanäle über die Decke**: Ein senkrechter Kanal, der oben im Geschoss offen endet,
  wird mit dem Kanal verbunden, der im Geschoss darüber am Fußboden in seinem Querschnitt
  liegt (und umgekehrt). Ab **0.15** – danach einmal **Jetzt neu berechnen**.
- Grenzen: Lücken in den Plänen (nicht verbundene Rohre) trennen das Netz; Kreuzungen
  ohne Formstück verbinden nicht. Das Ergebnis ist eine Hilfe zum Finden, kein Nachweis.

## Zählerschema
**Ebenen → Zählerschema** (oder in der Karte eines Zählers **Zählerschema**) zeigt die
Zähler als Baum von links nach rechts: Einspeisung → Bereichszähler → Unterzähler. Im
Modell bekommt dazu jeder Zähler seinen **Bereich** – die Leitungen stromab bis zum
nächsten Zähler – in einer eigenen Farbe, über alle Geschosse.

- Wer unter wem hängt, kommt aus dem **Zählerbaum des Energiemanagers**, wenn der Zähler
  dort zugeordnet ist; sonst aus dem Leitungsnetz (hängt im Netz hinter dem Zähler davor).
  Zähler im Energiemanager ohne Bauteil (z. B. der Hauswasserzähler oder eine Einspeisung)
  stehen **gestrichelt** davor.
- Je Kasten: Farbe des Bereichs, EM-Name bzw. Kennung, Name, Verbrauch der letzten
  12 Monate mit ▲/▼ gegenüber dem Jahr davor, der **ungezählte** Anteil (was keiner der
  Unterzähler erfasst) und Hinweise wie **Dauerlauf** oder **Grundlast ↑**. Ohne
  Energiemanager stehen dort Geschosse und Rohrlänge des Bereichs.
- **Kasten antippen** färbt in 3D nur diesen Bereich und die Bereiche dahinter, alles
  andere wird grau; noch einmal antippen oder **Alle farbig** zeigt wieder alle.
  **›** öffnet die Karte des Zählers.
- Zähler ohne Werte und ohne eigenen Bereich im Plan (am Leitungsende oder neben dem
  Strang gezeichnet) sind zu **„+ n weitere“** zusammengefasst – antippen klappt sie auf.
- Hängen unter einem Zähler sechs oder mehr Zähler aus den TGA-Plänen, die es im
  Energiemanager nicht gibt (z. B. Wohnungs- oder Hotelzähler), stehen sie zusammen in
  **„+ n Plan-Zähler ohne EM-Werte“**. Ihre Bereiche sind in 3D trotzdem farbig, und wer den
  Zähler darüber antippt, sieht sie mit.
- Gibt es ringsum gar keinen Zähler im Energiemanager (z. B. bei Trinkwasser warm), bleiben
  die fünf Zähler mit den größten Bereichen stehen, der Rest steht unter **„+ n weitere
  Plan-Zähler“**.
- Bei mehreren Medien (Trinkwasser kalt, warm …) oben umschalten; **− / +** zoomt.
- **Heizung und Kälte** sind je ein Medium im Schema: Wärme- und Kältemengenzähler sitzen
  mal im Vorlauf, mal im Rücklauf – beide zählen mit, der Bereich ist der Kreis dahinter
  (vom Verteiler aus gesehen). Wer unter wem hängt, ergibt sich ohne Energiemanager nur
  innerhalb von Vor- bzw. Rücklauf.
- Netzteile vor dem ersten Zähler (oder in Netzen ohne Zähler) bleiben ungefärbt.

## Anlagen mit ihren Leitungen
Kanäle und Rohre tragen in den TGA-Plänen keine Kennzeichnung – die Bauteile daran schon. Aus dem Leitungsnetz
und den Bauteilen, die daran hängen, ordnet der Gebäudenavigator jedes Kanal- und Rohrstück einer Anlage zu. So
lässt sich z. B. eine Lüftungsanlage mit nur ihren Kanälen zeigen.

- **Anlage → Im Plan zeigen** (oder in der Bauteil-Karte neben der Anlage **Anlage im Plan**, das zeigt die
  oberste Anlage): die Leitungen der Anlage samt Teilanlagen, je Medium in seiner Farbe (Zuluft, Abluft,
  Heizung …), dazu ihre Bauteile. Die übrigen Leitungen und Pins sind ausgeblendet, in 3D stehen nur die
  Geschosse der Anlage. **Ebenen → Übrige Leitungen blass zeigen** holt den Rest blass dazu (bleibt gemerkt).
- **durchgezogen** = sicher: an diesem Stück hängt ein Bauteil der Anlage, oder es liegt im selben
  Leitungsabschnitt dahinter.
- **gestrichelt** = vermutet: kein Bauteil der Anlage daran, aber eine Kennzeichnung der Anlage steht daneben
  oder das Stück schließt dicht an eine Leitung der Anlage an.
- Das Fenster **Ebenen** zeigt je Medium Teile, davon vermutet, und die ungefähre Länge.
- **Übersicht**: Im Fenster **Ebenen** im Kopf eines Gewerks (Lüftung, Heizung, Kälte, Sanitär) **Anlagen**
  antippen – alle Leitungen des Gewerks werden nach Anlage gefärbt, rechts (am Handy unten) die Liste mit
  Teilen, Geschossen und Anteil „vermutet“. Eine Zeile antippen hebt die Anlage hervor (die anderen grau),
  **Nur diese zeigen** öffnet sie allein. **Eine Leitung im Modell antippen** wählt ihre Anlage in der Liste.
- Regeln:
  - Jedes Stück gehört der Anlage des nächsten Bauteils **stromauf** (in Fließrichtung): der Heizkreis eines
    Lufterhitzers ab seinem ersten eigenen Ventil zur Lüftungsanlage, der Strang davor zur Verteilung.
  - Gehören mindestens **80 %** der Bauteile an einem zusammenhängenden Leitungsabschnitt zu einer Anlage,
    gehört ihr der ganze Abschnitt – eine einzelne fremde Klappe schneidet nichts heraus.
  - **Zähler** teilen nichts ab (sie gehören meist zu einer Zähleranlage).
  - Eine Anlage bekommt nur Leitungen **ihres Gewerks**: Sanitäranlagen Wasser und Abwasser, Heizungsanlagen die
    Heizung, Kälteanlagen die Kälte. Lüftungsanlagen bekommen außer den Kanälen auch ihre Erhitzer- und
    Kühlerkreise, Kondensat gehört zu Sanitär, Kälte oder Lüftung. Ein einzelnes fachfremdes Bauteil an einer
    Leitung zählt dort nicht. Anlagen ohne Gewerk zählen überall – das Gewerk lässt sich an der Anlage einstellen.
  - Abschnitte ganz ohne Bauteile: Kennzeichnungen der Anlage bis 1,5 m daneben (nur, wenn die Luftart passt –
    eine Zuluft-Kennzeichnung zählt nicht am Abluftkanal) oder ein Anschluss bis 0,3 m an genau eine Anlage
    → vermutet.
- Nichts davon wird gespeichert: Die Zuordnung wird aus dem aktuellen Netz und den Bauteilen gerechnet und
  ändert sich mit, wenn Bauteile, Anlagen oder Pläne sich ändern. Der **erste Aufruf** nach einem Neustart des
  Add-ons rechnet im Hintergrund (etwa eine Minute, es erscheint ein Hinweis), danach geht es in Bruchteilen
  einer Sekunde.
- Grenzen: Außen- und Fortluftkanäle, Entrauchung und Kondensat haben oft keine Bauteile mit Kennzeichnung –
  dort bleibt vieles ohne Anlage oder ist nur vermutet. Wie beim Bereich hinter einem Bauteil gilt: eine Hilfe
  zum Finden, kein Nachweis.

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

Die Werte werden eine Stunde zwischengespeichert. Beim ersten Öffnen des Zählerschemas
holt der Gebäudenavigator die Werte aller Zähler im Hintergrund – das kann ein bis zwei
Minuten dauern; solange steht dort „Werte werden geholt (x von y)“. Ist der Energiemanager
nicht erreichbar, läuft der Gebäudenavigator ohne die Werte weiter. Der Status steht unter
**Verwaltung → Geschosse & Pläne → Verknüpfungen aus dem Netz**.

### Lastgang
**Lastgang** in der Zählerkarte (auch neben jedem Unterzähler und als **∿** im Zählerschema,
dort auch für Zähler, die es nur im Energiemanager gibt) zeigt die Stundenwerte der letzten
zwei Jahre (bis gestern):
- **Tageswerte** als Linie: **Grundlast** (kleinster Stundenwert je Tag), **Mittel**, **Spitze**
  (größter Stundenwert) oder **Tagessumme**; Zeitraum 90 Tage, 1 Jahr oder alles; **Vorjahr**
  legt dieselbe Größe 364 Tage früher (gleiche Wochentage) grau dahinter. Antippen oder
  Darüberfahren zeigt den Tag mit Wert, Vorjahr und Zahl der Stundenwerte. Ist die Grundlast
  fast immer 0 (Heizung), ist **Mittel** vorgewählt.
- **Stundenwerte** als Teppich: je Spalte ein Tag (an der Linie darüber ausgerichtet), je Zeile
  eine Stunde in Ortszeit, hell = wenig, dunkel = viel. So sieht man Nachtbetrieb, Wochenenden,
  Sommerpause und ab wann sich etwas geändert hat.
- **Sprünge**: Tage, ab denen sich das Niveau deutlich ändert (Median der 14 Tage davor gegen
  danach, gemessen an der Streuung). Gestrichelt in Linie und Teppich; Antippen in der Liste
  hebt den Sprung hervor. Ein Sprung sagt, *ab wann* – nicht *warum*.
- **Datenqualität** als Streifen unter der Linie: keine Werte, unvollständige Tage,
  **Ersatzwerte** (Tag wie der Vortag oder alle Stunden gleich – so sehen nachgetragene oder
  gleichmäßig verteilte Werte aus), **Ausreißer** (z. B. Nachholwert nach einer Lücke) und
  **Nullwerte am Stück** bei Zählern, die sonst nie auf 0 fallen (Ausfall?). Ersatzwerte und
  Ausreißer zählen bei den Sprüngen nicht.
- Oben die Zähler darüber und die Unterzähler im Energiemanager – antippen öffnet deren Lastgang.
- **Tageswerte als Tabelle** zum Nachlesen.

Liefert ein Zähler im Energiemanager nur Tageswerte, gibt es nur die Tagessumme. Das erste
Öffnen holt die Stundenwerte im Hintergrund in Vierteljahres-Stücken (je nach Energiemanager
einige Sekunden bis eine Minute), danach eine Stunde aus dem Zwischenspeicher.

### EM-Zähler zuordnen
**Verwaltung → EM-Zähler** (nur mit eingerichtetem Energiemanager) listet die EM-Zähler, die
noch an keinem Bauteil hängen, und schlägt je Zähler einen Plan-Zähler gleichen Mediums vor
(Wärme, Kälte, Wasser, Strom), der selbst noch keinen EM-Zähler hat. Das hilft, wenn
Energiemanager und Pläne verschieden nummerieren – etwa der EM nach der Zähleranlage
(`X03010-ZAE901LST005KMZ007`) und der Plan nach der versorgten Anlage (`KAE901KKS001WMZ001`).
Bewertet werden:
- der **Standort-Text** des EM-Zählers (z. B. „Trafostationen 3.OG“) gegen Raumnamen,
  Bauteile und Anlagen **hinter** dem Plan-Zähler (über die „versorgt“-Verknüpfungen bis zum
  nächsten Zähler) und am Zähler selbst – seltene Begriffe zählen mehr als häufige,
- eine **Anlagennummer** im Standort-Text („RLT905 Foyer“, auch kurz „RLT95“) gegen die Anlage
  des Plan-Zählers (zählt voll) und die Anlagen dahinter (zählt halb); hat der Plan-Zähler selbst
  eine andere Nummer derselben Art (RLT906), zählt das dagegen, und gleiche Begriffe zählen dann nicht,
- die **Geschosse** im Standort-Text („2.UG-04.OG“) gegen die Geschosse dahinter,
- der **Raum** im EM-Namen gegen den Raum des Plan-Zählers,
- das **Register** eines Lüftungsgeräts: Zähler 001 sitzt am Erhitzer, 002 am Kühler (misst also Kälte),
  003 am Kreislaufverbund – „KVS“ oder „WRG“ im Standort-Text passt nur zu 003,
- die **Regelgruppe** des Plan-Zählers (siehe *Zusammenhänge zwischen Bauteilen*): Misst ein Zähler der
  Zähleranlage laut Plan einen Umluftkühler, zählt dessen Anlage als seine eigene,
- eine **gleiche Zählernummer** (KMZ013) bei anders aufgeschalteten Zählern einer Zähleranlage,
- der **EM-Elternzähler**, wenn er im Netz vor dem Plan-Zähler liegt.

Jeder Vorschlag zeigt seine Gründe und Punkte, die Auswahlliste die Alternativen. **Sicher**
heißt: deutlich mehr Punkte als der nächstbeste Kandidat und mindestens ein Hinweis, der nicht nur den
Ort beschreibt (Anlage, Nummer, Begriff, Elternzähler). Raum und Geschoss allein reichen nicht. **Gleichstand** heißt: mehrere
Plan-Zähler sind gleich gut (z. B. zwei Wärmezähler derselben Anlage im selben Raum) – dann gibt
es keinen Vorschlag, die Kandidaten stehen in der Auswahlliste. **Übernehmen** trägt den EM-Namen in
das Feld **EM-Zähler** des Bauteils ein (mit Historie, wie beim Bearbeiten); „Alle sicheren
übernehmen“ macht das für alle sicheren auf einmal. Ohne Klick wird nichts geschrieben.

## Schema und Fließrichtung
Grundlage sind die „versorgt“-Verknüpfungen zwischen Bauteilen. Daraus entsteht ohne
Zeichnen ein Fließschema; im Plan erscheinen dieselben Verbindungen als Pfeile.

- **Automatisch aus dem Leitungsnetz**: Sobald das Leitungsnetz berechnet ist, verknüpft
  der Gebäudenavigator die Bauteile, die an den Rohren sitzen, in Fließrichtung
  (Einspeisung → Zähler → Schieber …; bei Abwasser zur Grundleitung hin). Dazu kommen
  „versorgt“-Verbindungen aus dem Zählerbaum des Energiemanagers, wenn das Netz sie nicht
  schon zeigt. **Stromverteiler** werden über ihre Zuleitung verknüpft: Feld **Einspeisung von**
  (aus der Beschriftung im Starkstromplan) ↔ Feld **Verteiler** eines anderen Bauteils, nur bei
  eindeutigem Namen. Geräte mit Stromkreis im Plan bekommen ihren Verteiler dazu (siehe
  *Elektrogeräte und Stromkreise*). Im Schema sind sie **blau** (Netz), **gelbbraun** (Zuleitung) bzw. **violett** (Energiemanager),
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

## Zusammenhänge zwischen Bauteilen
Fühler, Regler, Schalter und Schaltschränke hängen an keiner Leitung. Wozu sie gehören, steht
trotzdem im Plan – der Gebäudenavigator liest es aus der Kennzeichnung (AKS) und zeigt es in der
Karte des Bauteils unter **Zusammenhänge**:

| Zusammenhang | Beispiel |
|---|---|
| regelt / wird geregelt von | Raumbediengerät → Heiz- und Kühlventil, Regelventil → Kühldecke, Frequenzumformer → Ventilator |
| überwacht | Druckwächter → Filter, Feuchtefühler → Kühldecke, Frostschutzwächter → Erhitzer |
| schaltet ab | Reparaturschalter → Ventilator |
| verstellt, begrenzt | Stellantrieb → Klappe, Volumenstrombegrenzer → Umluftkühler |
| misst | Wärmemengenzähler → Erhitzer |
| gehört zusammen mit | Pumpe, Schmutzfänger und Ventil einer Regelgruppe |

Unter jedem Eintrag steht, woran er erkannt wurde:
- **Etiketten im Plan beieinander**: Kennzeichnungen einer Regelgruppe stehen direkt übereinander.
- **gleiche Nummer**: Ventil 007 und Umluftkühler 007 derselben Teilanlage im selben Raum (GA-Pläne
  zählen dasselbe Bauteil als 707).
- **Zone**: Raumbediengerät und Ventile tragen dieselbe Zonennummer, im selben Raum.
- **Register**: im Zuluftgerät ist 001 der Erhitzer, 002 der Kühler, 003 der Kreislaufverbund.
- **vermutlich**: Der Plan legt es nahe, sagt es aber nicht eindeutig – etwa das einzige
  Raumbediengerät im Raum oder ein Druckwächter, der Filter oder Ventilator überwachen kann.

**Zusammenhänge im Plan** hebt die Bauteile hervor und zeichnet violette Linien zu ihnen.

- Zusammenhänge sind **keine Versorgung**: „Was sperrt das ab?“, „Was hängt dran?“, das Schema und
  die Zählerbereiche richten sich weiter nur nach „versorgt“. Elektro- und Regelungsbauteile hängen
  seit Version 0.22.0 auch nicht mehr am nächstgelegenen Rohr – vorher stand so manches
  Raumbediengerät fälschlich in einer Absperrkette.
- Sie entstehen beim **AKS-Import** und werden mit den Verknüpfungen aus dem Netz nachgeführt.
  Ein gelöschter Zusammenhang (**×**) kommt nicht wieder, ein von Hand angelegter hat Vorrang.
- Die Zahl je Art steht unter **Verwaltung → Geschosse & Pläne → Verknüpfungen aus dem Netz**.
- Nach dem Update auf 0.22.0 leitet der Gebäudenavigator alles einmal von selbst neu ab (etwa eine
  Minute nach dem Start). Für Anlagen mit Sondernummern den **AKS-Import** einmal wiederholen.

## QR-Etiketten
- **Verwaltung → Etiketten**: Adresse und Größe wählen (mit geschätzter Lesedistanz),
  Bauteile auswählen, drucken.
- **Etiketten-Vorrat**: Leere Etiketten vorab drucken und beim Rundgang aufkleben. Wird ein
  solches Etikett gescannt, legt man das Bauteil direkt vor Ort an.
- Scannen mit der normalen Handykamera öffnet das Bauteil in Home Assistant; in der App
  geht es auch über das **QR-Symbol** oben.
- **Raum-Etiketten**: in der Raumkarte **QR-Etikett** – der Code startet die Begehung in diesem Raum
  (siehe *Begehung*).
- Vor dem großen Druck einmal testen: Etikett drucken, mit dem Handy scannen und in
  **Verwaltung → Diagnose** nachsehen, ob die Kennung angekommen ist.

## Ansicht
- **2D** (Standard am Handy): Grundriss von oben, Raum- und Türnummern beim Hineinzoomen.
- **Geschossleiste** links: alle Geschosse von oben nach unten wie ein Aufzugstableau,
  mit der Zahl der Bauteile. Antippen wählt das Geschoss. In 3D blendet das **Auge** ein
  Geschoss ein oder aus; unten in der Leiste steht, welche Geschosse 3D zeigt – *Nur
  dieses*, *Mit darunter* (Standard: gewähltes Geschoss und alles darunter, wie ein Schnitt
  durchs Haus), *Alle* oder *Eigene* (per Auge) – und der Regler **Abstand**, der die
  Geschosse um bis zu 30 m auseinanderzieht. Das gewählte Geschoss wird voll gezeichnet,
  die anderen nur als blasse Wände. Am Handy öffnet der Knopf mit dem Geschossnamen
  (z. B. **OG07 ▾**) dieselbe Liste; am PC klappt er die Leiste ein und aus.
- **Ebenen** (Knopf rechts oben) schaltet ein und aus, was zu sehen ist:
  - **Gebäude**: Wände, Grundriss, Möblierung, Raum- und Türnummern, Außenhaut (wenn
    eingelesen, siehe oben).
  - **Gewerke** nach DIN 276 (Sanitär, Heizung, Lüftung, Kälte, Elektro, …): der Haken vor dem
    Namen schaltet das ganze Gewerk, darunter getrennt **Bauteile** (die Pins) und **Leitungen**.
    **Alle:** Bauteile / Leitungen schaltet sie für alle Gewerke auf einmal – z. B. alle Pins
    weg, nur die Leitungen bleiben. Ausgewählte Bauteile, „Im Plan zeigen“, „Bereich dahinter“
    und Ketten bleiben trotzdem sichtbar. **▸** klappt auf zu den Leitungen je Medium und den
    Bauteilen je Typ; ein halber Haken heißt, dass ein Teil davon aus ist.
    Hat das Gewerk eine **Legende** (siehe unten), steht neben dem Namen der Knopf **Legende**.
  - **Anzeige**: Leitungen aller sichtbaren Geschosse (3D), **Bauteile anderer Geschosse
    (3D)** – Standard aus, sonst stehen über allen Etagen Pins –, Bauteile „außer Betrieb“.
  - Darunter der eingeblendete Bereich bzw. die Zählerbereiche und der Knopf
    **Zählerschema**; **Alle Ebenen zeigen** schaltet alles wieder ein.
  Die Auswahl merkt sich der Browser.
- **Suche** nach Kennung, Name, Raum, Typ oder Türnummer – die Ansicht fliegt hin.
- **Legende** – die Symbolerklärung eines Plansatzes als Bild (schwarzer Hintergrund wie im
  CAD). Hochladen unter **Verwaltung → Geschosse & Pläne → Legenden**: Titel, Gewerke
  (eine Legende kann zu mehreren gehören, z. B. Elektro und Fernmelde) und die DWG/DXF der
  Legende (bis 50 MB). Danach öffnet **Ebenen → Legende** beim Gewerk ein Fenster:
  **− / +**, Strg + Mausrad oder zwei Finger zoomen, Doppelklick vergrößert, ziehen verschiebt,
  **⤢** passt ein. Am PC lässt sich das Fenster am Kopf verschieben und unten rechts in der
  Größe ändern, am Handy füllt es den Bildschirm. Steht die Legende im Papierbereich der
  Zeichnung (Modellbereich fast leer), wird das größte Layout gezeigt.

## Begehung
Durchs Gebäude gehen wie bei einem Rundgang – in einem beliebigen Raum beginnen, nicht an einem
festen Standort. Gezeigt wird nur das Geschoss, in dem man steht (Wände, Grundriss auf dem Boden,
Leitungen in ihrer Höhe). Alle Türen sind offen: in den Plänen sind Türen Lücken in der Wand,
gestoppt wird man nur von Wänden.

**Einstieg**
- **Begehen** neben 2D/3D öffnet *Wo beginnen?*: Raumnummer oder -name eintippen (Treffer im
  aktuellen Geschoss zuerst, Enter nimmt den ersten) oder **Hier beginnen** (Bildmitte).
- In der **Raumkarte**: **Hier begehen**, **Link kopieren** (Link der Form `…?raum=EG-101`, öffnet die
  Begehung direkt in diesem Raum – auch aus einem anderen Gebäude) und **QR-Etikett** (Druckseite
  mit QR-Code auf diesen Link, Größe wie bei den Bauteil-Etiketten). Ein Raum-Etikett an der Tür
  startet den Rundgang dort mit der Handykamera.
- In der **Bauteilkarte**: **Von hier begehen** – man steht 1,5 m davor und schaut darauf.

**Gehen**
- PC: **W/S** bzw. **↑/↓** vor und zurück, **A/D** seitwärts, **←/→** drehen, **Q/E** ebenfalls drehen,
  **Umschalt** schneller. Bild ziehen = umsehen (auch nach oben und unten).
- Handy: **Joystick** unten links (weit ausgelenkt = schneller), auf dem Bild ziehen = umsehen.
- Boden antippen: man geht dorthin, bis zur nächsten Wand. Die **Minikarte** (Norden oben, etwa
  30 m Ausschnitt, Blickrichtung als Fächer) antippen: man springt an die Stelle.
- **Durch Wände** für Stellen, an denen der Plan keine Öffnung hat (z. B. Tür als Linie gezeichnet).
  Beim Ausschalten rückt man auf die nächste freie Stelle.

**Ansicht**: **Ich** (Augenhöhe 1,63 m) oder **Figur** (Figur 1,75 m, Kamera dahinter; steht hinter ihr
eine Wand, rückt die Kamera näher und die Figur wird durchsichtig). Taste **V** schaltet um, der Browser
merkt sich die Wahl.

**Geschoss**: **▼ ▲** oder die Geschossleiste (am PC auch **Bild ↑/↓**). Man bleibt an derselben
Stelle; steht dort eine Wand, geht es zur nächsten freien Stelle (bis 3 m). Geschosse ohne Grundriss
lassen sich begehen, aber ohne Wände.

**Was man sieht**
- Oben links der Raum, in dem man steht (nächster Raumstempel bis 12 m ohne Wand dazwischen).
- **Bauteile** im aktuellen Geschoss bis 25 m, nicht hinter Wänden – höchstens die 150 nächsten,
  die Kennung an den 30 nächsten bis 8 m, weiter entfernte kleiner. Antippen öffnet die Karte.
- **Raumschilder** (Nummer und Name in 2,2 m Höhe) für Räume in Sichtweite bis 15 m.
- **Elektrogeräte** (Ringe) bis 6 m.
- **Zähler** im Bild bis 12 m (am PC die drei, am Handy die zwei nächsten) bekommen eine kleine Karte:
  EM-Zähler, Verbrauch der letzten 12 Monate, Änderung zum Vorjahr und eine Kurve über 13 Monate
  (kräftig: aktuell, grau gestrichelt: Vorjahr; der laufende Monat gepunktet). Über die Kurve fahren
  zeigt den Wert des Monats. Antippen öffnet die Zählerkarte mit Lastgang. Ohne EM-Zähler am Bauteil
  steht dort „keine EM-Werte“.
- **Ebenen** wirken wie sonst: Gewerke, Bauteile, Leitungen, Räume, Geräte. *Wände* aus blendet sie
  nur aus – anstoßen kann man trotzdem (dafür **Durch Wände**).

**Beenden**: Knopf **Beenden** oder **Esc** – zurück in 3D mit dem letzten Standort in der Bildmitte.

## Gewerke
Jedes Bauteil gehört zu einem Gewerk – danach richten sich die Ebenen. Es ergibt sich
automatisch, in dieser Reihenfolge:
1. von Hand im Bauteil gewählt (**Bearbeiten → Gewerk**),
2. aus der **Anlage** (bzw. der übergeordneten Anlage); AKS-Anlagen bekommen es aus der
   Kostengruppe im Katalog (41x Sanitär, 42x Heizung, 43x Lüftung, 435 oder „Kälte…“/„Kühl…“
   im Anlagennamen Kälte, 44x Elektro, 45x Fernmelde/IT, 48x Gebäudeautomation …); Teilanlagen
   erben das Gewerk ihrer Anlage,
3. aus dem **Leitungsnetz**: das Medium der Leitung, an der das Bauteil sitzt (Trinkwasser
   → Sanitär, Heizungsvorlauf → Heizung …); wird nach jeder Netzberechnung aufgefrischt.
   Seit 0.15 erst nach der Anlage – die nächste Leitung ist nicht immer die eigene (ein
   Kältezähler neben dem Lüftungskanal),
4. aus dem **Bauteiltyp** (Verwaltung → Bauteiltypen),
5. sonst *Sonstige*.
In der Karte steht das Gewerk mit seiner Herkunft. Anlagen und Bauteiltypen haben eine feste
Auswahl; alte Freitexte (z. B. „HLS“, „ELT“) wurden beim Update auf 0.11 umgestellt, Kälte-Anlagen
aus „Lüftung / Kälte“ beim Update auf 0.14, Fernmelde-Anlagen (Katalog-KG 45x) aus „Elektro“
beim Update auf 0.16.

## Daten und Auslastung
Alles liegt im Add-on-Ordner `/data` (Datenbank, Pläne, Fotos). Gesichert wird es mit der
ganzen virtuellen Maschine oder im Home-Assistant-Backup – dort nur, **wenn** das Backup
Add-ons einschließt (Einstellungen → System → Backups). Während eines HA-Backups hält Home
Assistant das Add-on kurz an (sonst könnte die Datenbank mitten in einem Schreibvorgang
kopiert werden); danach startet es von selbst wieder.

### Kopien der Datenbank
Jede Nacht ab 3 Uhr legt das Add-on eine Kopie der Datenbank ab; die letzten 7 bleiben
(war das Add-on nachts aus, kommt sie beim nächsten Start). **Verwaltung → Diagnose →
Kopien der Datenbank** (nur Bearbeiter):
- **Jetzt eine Kopie anlegen** – etwa vor einem großen Import.
- **Herunterladen** – die Kopie als Datei.
- **Auf diesen Stand zurücksetzen** – Bauteile, Anlagen, Verknüpfungen und Felder bekommen den
  Stand der Kopie, was seitdem geändert wurde, geht verloren. Vorher legt das Add-on eine Kopie
  des jetzigen Stands an („vor dem Zurücksetzen“), damit lässt sich das Zurücksetzen
  rückgängig machen. Geht nur, wenn gerade nichts umgewandelt oder berechnet wird.

Pläne, Fotos und Legenden sind Dateien und werden nicht zurückgesetzt: Ein Plan, der nach der
Kopie gelöscht wurde, steht danach mit „Dateien fehlen“ in der Liste und muss neu hochgeladen
werden; ein Plan, der nach der Kopie hochgeladen wurde, fehlt in der Liste. Kopien vor einem
Update der Datenbank („vor Update“) lassen sich nur herunterladen.

Das Add-on teilt sich Prozessor und Arbeitsspeicher mit Home Assistant. Damit HA flüssig
bleibt:
- **Schwere Arbeiten laufen nacheinander**: Pläne und Legenden umwandeln, Leitungsnetz
  berechnen, Verknüpfungen ableiten. Wartende Pläne stehen in der Verwaltung als
  „wartet (n davor)“. Sie starten erst, wenn genug Arbeitsspeicher frei ist.
- Sie laufen mit **niedriger Priorität**. Wird der Speicher knapp, beendet das System zuerst
  eine Umwandlung, nicht Home Assistant.
- Nach einem Start rechnet das Add-on nach etwa 2 Minuten die Fließrichtung und die Anlagen
  mit ihren Leitungen **im Voraus** – „Anlage im Plan“ antwortet dann sofort.

Was gerade jemand am Bildschirm abwartet (Karte, Bereich dahinter, „Jetzt ableiten“), rechnet
weiter sofort.

**Verwaltung → Diagnose → Auslastung und Speicher** zeigt Kerne, freien Arbeitsspeicher,
die Warteschlange und wie viel Platz die Daten belegen (Original-Pläne, umgewandelte Pläne,
Leitungsnetz, Fotos …).
