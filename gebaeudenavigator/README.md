# Gebäudenavigator

Home-Assistant-Add-on: 2,5D-Gebäudemodell aus DWG-Grundrissen, in dem Bauteile der
Haustechnik (Schieber, Unterverteilungen, Pumpen, Zähler …) punktgenau hinterlegt,
beschrieben und verknüpft werden.

## Funktionen
- DWG/DXF-Upload je Geschoss, automatische Umwandlung (LibreDWG + ezdxf), Layer-Rollen
- Ansicht 2D / 3D (Geschosse aus- und einblendbar, auseinanderziehbar), Raum- und Türnummern aus dem Plan
- Begehung: durchs Geschoss gehen (Ich-Ansicht oder Figur), Start in jedem Raum per Suche, Link oder Raum-QR,
  Zähler in Sichtweite mit Verbrauchskurve
- Bauteile mit Typ, Zugang, Feldern, Fotos, Historie
- Anlagenstruktur: Anlage → Teilanlage → … (z. B. 1 Heizungsanlage, 1.1 Heizungsstrang 1), im Plan hervorheben
- Verknüpfungen „versorgt“ → *Was sperrt das ab?* / *Was hängt dran?*, Fließschema je Anlage, Pfeile im Plan
- QR-Etiketten inkl. Vorrat, Scanner, Suche mit Hinfliegen
- Mehrere Gebäude (je eigenes Kürzel, Wechsel oben links; QR-Scan wechselt automatisch)
- Anmeldung über Home Assistant, Bearbeiter-Liste

Anleitung: siehe [DOCS.md](DOCS.md).
