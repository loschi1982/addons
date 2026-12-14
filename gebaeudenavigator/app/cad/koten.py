"""Höhenkoten aus Deckenspiegeln (absolute Höhen, z. B. m ü. NN).

Zwei Formen kommen vor:

- **Kotenblock**: ein INSERT mit Attributen, die eine kleine Tabelle bilden – je Zeile eine
  Bezeichnung (DS, UKRD, UKAD, LH, OKFF, OKRD) und ein Wert („+12.345“, „~11.90“). Die Attribut-
  *Namen* passen nicht immer zum Inhalt, daher zählt nur der Text, und Bezeichnung und Wert werden
  über die Zeile (gleiche Höhe im Block) zusammengeführt. OKRD ist hier die Rohdecke **unter** dem
  Fußboden des Geschosses (OKFF − Fußbodenaufbau).
- **Text**: „UKAD +21.512“, „+18.73 UKRD.“, „VK STB-Decke 30cm / UKRD +24.125“. Hier ist eine
  genannte OKRD meist die Oberkante der Decke **darüber** – sie wird deshalb nicht übernommen.

Ergebnis je Kote: ``{"x", "y", "q": "block"|"text", "ukad"?, "ukrd"?, "okff"?, "okrd"?}``
(Planeinheiten für x/y, Werte in Metern wie im Plan beschriftet).
"""

from __future__ import annotations

import math
import re

#: plausible absolute Höhen (m); außerhalb sind es Maße, Nummern oder Tippfehler
MIN_WERT, MAX_WERT = -50.0, 300.0
_BEZ = ("UKRD", "UKAD", "OKFF", "OKRD", "DS", "LH")
_ZAHL = re.compile(r"[+~±]?\s*(-?\d{1,3}[.,]\d{1,3})(?![\d.,]*\s*(?:cm|mm|m\b))")
_ZEILE_VORN = re.compile(r"^(UKRD|UKAD|OKFF|OKRD|DS|LH)\b\.?\s*(.*)$", re.I)
_ZEILE_HINTEN = re.compile(r"^(.*?)\s*\b(UKRD|UKAD|OKFF|OKRD)\.?$", re.I)
#: in Texten: Bezeichnung vor oder hinter dem Wert; „UK“ allein nur an einer Rohdecke (STB)
_TEXT_VORN = re.compile(r"\b(UK\s?AD|UK\s?RD|OK\s?FF)\b\.?\s*[+]?\s*(-?\d{1,3}[.,]\d{1,3})", re.I)
_TEXT_HINTEN = re.compile(r"([+]\s?-?\d{1,3}[.,]\d{1,3})\s*(UK\s?AD|UK\s?RD|OK\s?FF)\b", re.I)
_TEXT_UK_STB = re.compile(r"STB.*?\bUK\.?\s*[+]\s?(-?\d{1,3}[.,]\d{1,3})", re.I)


def _wert(text: str) -> float | None:
    m = _ZAHL.search(text or "")
    if not m:
        return None
    w = float(m.group(1).replace(",", "."))
    return w if MIN_WERT < w < MAX_WERT else None


def _schluessel(bez: str) -> str:
    return re.sub(r"\s+", "", bez).lower()


def aus_block(einfuegung, attribute) -> dict | None:
    """Kotenblock → Werte. ``attribute``: Liste (x, y, Höhe, Text) in Zeichnungskoordinaten."""
    if not attribute:
        return None
    ix, iy = einfuegung[0], einfuegung[1]
    drehung = math.radians(einfuegung[2]) if len(einfuegung) > 2 else 0.0
    c, s = math.cos(-drehung), math.sin(-drehung)
    lokal = []
    for x, y, h, t in attribute:
        dx, dy = x - ix, y - iy
        lokal.append((dx * c - dy * s, dx * s + dy * c, h or 0.0, t.strip()))
    lokal.sort(key=lambda a: -a[1])
    hoehen = sorted(a[2] for a in lokal if a[2] > 0)
    toleranz = 0.5 * (hoehen[len(hoehen) // 2] if hoehen else 0.0) or 1e-6
    zeilen: list[list] = []
    for a in lokal:
        if zeilen and abs(zeilen[-1][0][1] - a[1]) <= toleranz:
            zeilen[-1].append(a)
        else:
            zeilen.append([a])
    kote: dict = {}
    for z in zeilen:
        text = " ".join(a[3] for a in sorted(z, key=lambda a: a[0]))
        m = _ZEILE_VORN.match(text)
        if m:
            bez, rest = m.group(1).upper(), m.group(2)
        else:
            m = _ZEILE_HINTEN.match(text)
            if not m:
                continue
            bez, rest = m.group(2).upper(), m.group(1)
        if bez in ("DS", "LH"):
            continue
        w = _wert(rest)
        if w is not None:
            kote[bez.lower()] = w
    return kote or None


def aus_text(text: str) -> dict:
    """Höhenangaben in einem freien Text (ohne OKRD, s. Moduldoku)."""
    kote: dict = {}
    for m in _TEXT_VORN.finditer(text or ""):
        w = _wert(m.group(2))
        if w is not None:
            kote.setdefault(_schluessel(m.group(1)), w)
    for m in _TEXT_HINTEN.finditer(text or ""):
        w = _wert(m.group(1))
        if w is not None:
            kote.setdefault(_schluessel(m.group(2)), w)
    if "ukrd" not in kote:
        m = _TEXT_UK_STB.search(text or "")
        if m and (w := _wert(m.group(1))) is not None:
            kote["ukrd"] = w
    return kote


def lese_koten(msp) -> list[dict]:
    """Alle Höhenkoten im Modellbereich (oberste Ebene)."""
    erg: list[dict] = []
    for e in msp:
        typ = e.dxftype()
        if typ == "INSERT":
            att = []
            for a in getattr(e, "attribs", []) or []:
                t = (a.dxf.text or "").strip()
                if t:
                    p = a.dxf.insert
                    att.append((p[0], p[1], a.dxf.get("height", 0.0), t))
            if not att or not any(re.search(r"\b(UKRD|UKAD|OKFF|OKRD)\b", t, re.I) for *_, t in att):
                continue
            p = e.dxf.insert
            k = aus_block((p[0], p[1], e.dxf.get("rotation", 0.0)), att)
            if k:
                erg.append({"x": round(p[0], 4), "y": round(p[1], 4), "q": "block", **k})
        elif typ in ("TEXT", "MTEXT"):
            try:
                text = e.plain_text() if typ == "MTEXT" else e.dxf.text
            except Exception:  # kaputtes MTEXT: überspringen
                continue
            if not text or not re.search(r"UK|OK", text, re.I):
                continue
            k = aus_text(text)
            if k:
                p = e.dxf.insert
                erg.append({"x": round(p[0], 4), "y": round(p[1], 4), "q": "text", **k})
    return erg
