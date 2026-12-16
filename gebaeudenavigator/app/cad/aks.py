"""AKS (Anlagenkennzeichnungssystem) aus TGA-Plänen lesen.

Zwei Arten von Blöcken werden erkannt – nur über die **Attribut-Namen**, nicht über
Blocknamen (die heißen je Planer anders):

- **Kennzeichnung**: Attribute ``ANL``/``AN`` (Anlage), ``TEI``/``TN`` (Teilanlage),
  ``KOM``/``KNR`` (Komponente), dazu ``BEREICH``/``ETAGE``/``RAUM`` (Ort).
  ``---`` heißt „leer“. Beispiel: WSA 001 / KWL 002 / KWZ 003 in A-01-001.
- **Datenblock** (CAFM): Attribute ``BAUTEIL``, ``PRODUKT``, ``DN``, ``FABRIKAT``,
  ``TYP`` und ``STLBNUM``; Präfixe wie ``1-``/``10-`` vor dem Namen werden entfernt.
  ``STLBNUM`` = Ort + AKS ohne Trenner, z. B. ``A00123WSA001KWL002KWZ003``.

Der Worker speichert nur die Rohattribute mit Lage und Handle (``aks.json``);
zerlegt wird erst beim Import. So wirken Verbesserungen am Zerlegen ohne neue Umwandlung.

**Eingebundene Pläne** (gebundene XREFs, Layer ``<datei>$0$<layer>``): Blöcke und Texte darin
werden eine Ebene tief mitgelesen (EPH-Starkstrom: die Kennzeichnungen der Unterverteiler stehen
im eingebundenen Verteilerplan). Handle = ``<Handle der Einfügung>/<Handle im Block>``.
**Verteiler-Beschriftungen**: Texte auf Layern mit „Verteil…“/„NSHV“ (``beschriftungen``), daraus
holt der Import Name und Zuleitung eines Verteilers („03-B1S SV-Allg. Zul. aus 02-B1S-HV“).
"""

from __future__ import annotations

import re

#: Nummer einer AKS-Stufe: drei Ziffern; manche Planer schreiben Platzhalter wie „4.1“
#: (EPH OG13/OG16: DWE4.1) oder zwei Ziffern + Buchstabe (EPH-Lüftung: Rauchdruckanlage je
#: Treppenhaus wie RDA07C) – die werden so übernommen und beim Import gemeldet. Dazu Sondernummern
#: (seit 0.22.0): zwei Buchstaben + Ziffer (Anlage XY9), Buchstabe + zwei Ziffern (X01), zwei Ziffern +
#: Kleinbuchstabe (93a, gespeichert als 93A) und eine Anlage für zwei Geräte (8+9). Buchstabe O statt
#: Ziffer 0 (XO1 neben X01 für dieselbe Anlage) wird zur Ziffer.
_NR = r"(?:\d{3}|\d{1,2}\.\d{1,2}|\d{2}[A-Za-z]|[A-Z]{2}\d|[A-Z]\d{2}|\d\+\d)"
#: eine AKS-Stufe: drei Buchstaben + Nummer (WSA001)
STUFE = re.compile(rf"([A-Z]{{3}})({_NR})")
_AKS = re.compile(rf"^(?:[A-Z]{{3}}{_NR}){{1,3}}$")
#: STLBNUM: Bereich, Etage (00, 07, U2), Raum (082, 106b, 23a), optional Trenner, 1–3 AKS-Stufen
_STLB = re.compile(rf"^([A-Za-z])(\d{{2}}|U\d)(\d{{2,3}}[a-z]?)[-_ ]?((?:[A-Z]{{3}}{_NR}){{1,3}})")
_O_STATT_NULL = re.compile(r"(?<=[A-Z]{3}[A-Z])O(?=\d)")
_LEER = {"", "-", "--", "---", "*"}
_PRAEFIX = re.compile(r"^\d+-")
MAX_BLOECKE = 50000
MAX_TEXTE = 5000
#: Layer mit Verteiler-Beschriftungen (Unterverteiler, Hauptverteiler, NSHV)
_VERTEILER_LAYER = re.compile(r"verteil|nshv|schaltanlage", re.I)


def tag_normal(tag: str) -> str:
    """``10-STLBNUM`` -> ``STLBNUM``."""
    return _PRAEFIX.sub("", (tag or "").strip().upper())


def ist_kennzeichnung(a: dict) -> bool:
    return "ANL" in a and "AN" in a


def ist_datenblock(a: dict) -> bool:
    return "STLBNUM" in a or ("BAUTEIL" in a and "PRODUKT" in a)


def _attribute(e) -> dict[str, str]:
    a: dict[str, str] = {}
    for att in e.attribs:
        tag = tag_normal(att.dxf.get("tag", ""))
        if tag and tag not in a:
            a[tag] = (att.dxf.get("text", "") or "").strip()[:200]
    return a


def _text(e) -> str:
    s = e.dxf.get("text", "") if e.dxftype() == "TEXT" else e.plain_text()
    return " ".join((s or "").split())[:300]


def _ist_beschriftung(e, layer: str) -> bool:
    return e.dxftype() in ("TEXT", "MTEXT") and bool(_VERTEILER_LAYER.search(layer.rsplit("$0$", 1)[-1]))


def _gebundene_bloecke(doc) -> set[str]:
    """Blöcke eingebundener Pläne mit Kennzeichnungen/Datenblöcken oder Verteiler-Beschriftungen."""
    namen: set[str] = set()
    if doc is None:
        return namen
    for blk in doc.blocks:
        if blk.name.startswith("*"):
            continue
        for e in blk:
            layer = e.dxf.get("layer", "")
            if "$0$" in layer and ((e.dxftype() == "INSERT" and e.attribs) or _ist_beschriftung(e, layer)):
                namen.add(blk.name)
                break
    return namen


def lese_aks(msp) -> dict:
    """Kennzeichnungen, Datenblöcke und Verteiler-Beschriftungen aus dem Modellbereich.

    Oberste Ebene plus eine Ebene tief in eingebundenen Plänen (nur Objekte auf ``…$0$…``-Layern).
    Rückgabe ``{"kennzeichnungen": [...], "datenbloecke": [...], "beschriftungen": [...]}``, je Eintrag
    ``{"x", "y", "z", "h" (Handle), "layer", "a" (Attribute, Namen normalisiert)}`` bzw. bei
    Beschriftungen ``"t"`` (Text) statt ``"a"`` – in Planeinheiten (z = Höhe über FFB, bei
    EPH-Datenblöcken die Höhe der Armatur).
    """
    kennz: list[dict] = []
    daten: list[dict] = []
    texte: list[dict] = []

    def lage(e, h: str, layer: str) -> dict:
        p = e.dxf.insert
        return {"x": float(p.x), "y": float(p.y), "z": float(p.z), "h": h, "layer": layer}

    def block(e, h: str, layer: str) -> None:
        if len(kennz) + len(daten) >= MAX_BLOECKE or not e.attribs:
            return
        a = _attribute(e)
        if ist_kennzeichnung(a):
            kennz.append({**lage(e, h, layer), "a": a})
        elif ist_datenblock(a):
            daten.append({**lage(e, h, layer), "a": a})

    def beschriftung(e, h: str, layer: str) -> None:
        if len(texte) < MAX_TEXTE and (s := _text(e)):
            texte.append({**lage(e, h, layer), "t": s})

    gebunden = _gebundene_bloecke(getattr(msp, "doc", None))
    for e in msp:
        try:
            layer, h = e.dxf.get("layer", ""), str(e.dxf.get("handle", "") or "")
            if e.dxftype() == "INSERT":
                block(e, h, layer)
                if e.dxf.name in gebunden:
                    m = e.matrix44()
                    for k in msp.doc.blocks[e.dxf.name]:
                        kl = k.dxf.get("layer", "")
                        if "$0$" not in kl or not ((k.dxftype() == "INSERT" and k.attribs) or _ist_beschriftung(k, kl)):
                            continue
                        kopie = k.copy()
                        kopie.transform(m)
                        kh = f"{h}/{k.dxf.get('handle', '')}"
                        if k.dxftype() == "INSERT":
                            block(kopie, kh, kl)
                        else:
                            beschriftung(kopie, kh, kl)
            elif _ist_beschriftung(e, layer):
                beschriftung(e, h, layer)
        except Exception:  # einzelne kaputte Blöcke überspringen
            continue
    return {"kennzeichnungen": kennz, "datenbloecke": daten, "beschriftungen": texte}


# ---------------------------------------------------------------------------
# Zerlegen
# ---------------------------------------------------------------------------

def _wert(a: dict, k: str) -> str:
    v = (a.get(k) or "").strip()
    return "" if v in _LEER else v


def _aks_normal(aks: str) -> str:
    """Einheitliche Schreibweise je Stufe: Großbuchstaben, Ziffer 0 statt Buchstabe O."""
    return "".join(_O_STATT_NULL.sub("0", c + n) for c, n in STUFE.findall(aks.upper()))


def _stufe(code: str, nr: str) -> str:
    code = code.strip().upper()
    nr = nr.strip().upper()
    if nr.isdigit() and len(nr) < 3:
        nr = nr.zfill(3)
    s = code + nr
    return _aks_normal(s) if STUFE.fullmatch(s) else ""


def ort_text(bereich: str, etage: str, raum: str) -> str:
    """Ort aus den drei Teilen, Etage vereinheitlicht (``001`` -> ``01``, ``u2`` -> ``U2``)."""
    # EPH-Starkstrom schreibt „-A-“ / „-07“ (Rahmen-Striche aus dem Blockfeld)
    bereich, etage = (bereich or "").strip(" -").upper(), (etage or "").strip(" -").upper()
    raum = (raum or "").strip(" -")
    if etage.isdigit():
        etage = f"{int(etage):02d}"
    if not (bereich and etage and raum):
        return ""
    return f"{bereich}-{etage}-{raum}"


def aus_kennzeichnung(a: dict) -> tuple[str, str]:
    """(AKS, Ort) aus den Attributen einer Kennzeichnung; AKS leer, wenn unlesbar."""
    aks = _stufe(_wert(a, "ANL"), _wert(a, "AN"))
    if aks:
        tei, tn = _wert(a, "TEI"), _wert(a, "TN")
        if tei and tn:
            t = _stufe(tei, tn)
            aks = aks + t if t else ""
            kom, knr = _wert(a, "KOM"), _wert(a, "KNR")
            if aks and kom and knr:
                k = _stufe(kom, knr)
                aks = aks + k if k else ""
    return aks, ort_text(a.get("BEREICH", ""), a.get("ETAGE", ""), a.get("RAUM", ""))


def aus_stlb(text: str) -> tuple[str, str]:
    """(AKS, Ort) aus STLBNUM, z. B. ``A00123WSA001KWL002KWZ003`` -> (WSA001KWL002KWZ003, A-00-123)."""
    m = _STLB.match((text or "").strip())
    if not m:
        return "", ""
    return _aks_normal(m.group(4)), ort_text(m.group(1), m.group(2), m.group(3))


def normgerecht(stufe: str) -> bool:
    """``DWE001`` ja, ``DWE4.1`` nein."""
    return bool(re.fullmatch(r"[A-Z]{3}\d{3}", stufe))


def etage_von_geschoss(kurz: str) -> str | None:
    """Geschosskürzel -> AKS-Etage: UG02 -> U2, EG -> 00, OG07 -> 07 (sonst None)."""
    k = (kurz or "").strip().upper().replace(".", "")
    if m := re.fullmatch(r"UG0?(\d)", k):
        return f"U{m.group(1)}"
    if re.fullmatch(r"EG\d*", k):
        return "00"
    if m := re.fullmatch(r"OG(\d{1,2})", k):
        return f"{int(m.group(1)):02d}"
    return None


def stufen(aks: str) -> list[str]:
    """``WSA001KWL002KWZ003`` -> [``WSA001``, ``KWL002``, ``KWZ003``]."""
    return ["".join(t) for t in STUFE.findall(aks)] if _AKS.match(aks or "") else []


def ort_schluessel(nummer: str) -> tuple[str, str, str] | None:
    """Vergleichsschlüssel für Raumnummern: ``A-01-001`` und ``A-01-1`` sind gleich."""
    teile = (nummer or "").strip().split("-")
    if len(teile) < 3:
        return None
    bereich, etage, raum = teile[0].upper(), teile[1].upper(), "-".join(teile[2:]).lower()
    if etage.isdigit():
        etage = f"{int(etage):02d}"
    raum = raum.lstrip("0") or "0"
    return bereich, etage, raum
