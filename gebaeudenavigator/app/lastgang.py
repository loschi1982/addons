"""Lastgang eines Zählers aus den Stundenwerten des Energiemanagers – reine Rechnung, ohne EM-Zugriff.

**Ortszeit**: der EM liefert Stunden mit UTC-Versatz (``2026-03-29T01:00:00+00:00``). Gruppiert wird
nach Tag und Stunde in Europe/Berlin – mit eigener Sommerzeitregel, weil der Alpine-Container kein
tzdata hat: MESZ (UTC+2) vom letzten Sonntag im März 01:00 UTC bis zum letzten Sonntag im Oktober
01:00 UTC, sonst MEZ (UTC+1). Die doppelte Stunde im Oktober wird in der Matrix gemittelt (Werte sind
Verbrauch je Stunde = mittlere Leistung), die Tagessumme nimmt beide.

**Ergebnis** (``auswerten``):
- Tageswerte: Anzahl Stunden, kleinster/mittlerer/größter Stundenwert, Tagessumme. Kleinster, mittlerer
  und größter Wert nur an Tagen mit ``MIN_STUNDEN``; liefert der Zähler nur Tageswerte
  (``aufloesung`` = ``tag``), gibt es nur die Tagessumme.
- Matrix Tage × 24 Ortsstunden (float32, NaN = kein Wert) für den Teppich, dazu die Farbskala
  (2-/98-%-Wert, Ausreißer verschieben sie nicht).
- Datenqualität je Tag (ein Kennzeichen, Vorrang in dieser Reihenfolge): ``luecke`` (kein Wert),
  ``spitze`` (Stundenwert über ``SPITZE_FAKTOR`` × 99-%-Wert oder deutlich negativ – Nachholwert nach
  einer Lücke, Zählertausch), ``ersatz`` (Tag gleich dem Vortag oder alle Stunden gleich – Ersatzwerte,
  gleichmäßig verteilte Nachträge), ``null`` (≥ ``NULL_TAGE`` Tage am Stück ganz 0 bei einem Zähler, dessen
  kleinster Stundenwert sonst über 0 liegt – Ausfall?), ``teil`` (weniger als ``MIN_STUNDEN``).
- Sprünge je Größe (``spruenge``): Median der ``FENSTER`` Tage davor gegen danach, gemessen am Rauschen
  (MAD) beider Fenster; nur gültige Tage ohne Kennzeichen außer ``teil``.
"""

from __future__ import annotations

import base64
import math
from datetime import date, datetime, time, timedelta, timezone

import numpy as np

MIN_STUNDEN = 20            # Tag gilt mit so vielen Stundenwerten als vollständig
FENSTER = 14                # Tage vor/nach einem Sprung
MIN_GUELTIG = 7             # gültige Tage je Fenster
KURZ = 7                    # Tage je Seite für die genaue Grenze eines Sprungs
SPRUNG_PUNKTE = 4.0         # |Änderung| ≥ so viel × Rauschen (1,4826 × MAD)
SPRUNG_ANTEIL = 0.15        # … und ≥ 15 % des höheren Niveaus
SPRUNG_MINDEST = 0.05       # … und ≥ 5 % des 90-%-Werts der ganzen Reihe (nicht im Rauschen um 0)
MAX_SPRUENGE = 12
SPITZE_FAKTOR = 5.0
NULL_TAGE = 3
GROESSEN = ("min", "mittel", "max", "summe")

#: Verbrauch je Stunde → Leistung
LEISTUNG = {"kWh": "kW", "MWh": "MW", "Wh": "W", "m³": "m³/h", "l": "l/h", "kg": "kg/h", "t": "t/h"}


def leistung_einheit(einheit: str | None) -> str:
    e = (einheit or "").strip()
    return LEISTUNG.get(e, f"{e}/h" if e else "je Stunde")


# ---------------------------------------------------------------------------
# Ortszeit
# ---------------------------------------------------------------------------

def _letzter_sonntag(jahr: int, monat: int) -> date:
    d = date(jahr, monat, 31)           # März und Oktober haben 31 Tage
    return d - timedelta(days=(d.weekday() + 1) % 7)


def utc_versatz(utc: datetime) -> int:
    """Stunden Versatz Europe/Berlin für eine (naive) UTC-Zeit: 2 in der Sommerzeit, sonst 1."""
    beginn = datetime.combine(_letzter_sonntag(utc.year, 3), time(1))
    ende = datetime.combine(_letzter_sonntag(utc.year, 10), time(1))
    return 2 if beginn <= utc < ende else 1


def ortszeit(ts: str) -> datetime | None:
    """ISO-Zeit des EM (mit Versatz; ohne = UTC) → naive Ortszeit Europe/Berlin."""
    try:
        t = datetime.fromisoformat(str(ts).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is not None:
        t = t.astimezone(timezone.utc).replace(tzinfo=None)
    return t + timedelta(hours=utc_versatz(t))


# ---------------------------------------------------------------------------
# Auswertung
# ---------------------------------------------------------------------------

def _runde(v: float | None, stellen: int = 4) -> float | None:
    if v is None or not math.isfinite(v):
        return None
    r = round(float(v), stellen)
    return 0.0 if r == 0 else r


def _liste(a: np.ndarray, stellen: int = 4) -> list:
    return [_runde(float(v), stellen) for v in a]


def auswerten(werte: list[tuple[str, float]], von: date, bis: date) -> dict:
    """Stundenwerte (Zeit, Verbrauch) → Tageswerte, Matrix, Qualität, Sprünge für die Ortstage von…bis."""
    n_tage = max(0, (bis - von).days + 1)
    idx, std, val = [], [], []
    for ts, v in werte:
        if v is None:
            continue
        try:
            x = float(v)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(x):
            continue
        t = ortszeit(ts)
        if t is None:
            continue
        i = (t.date() - von).days
        if 0 <= i < n_tage:
            idx.append(i)
            std.append(t.hour)
            val.append(x)
    i_a = np.asarray(idx, dtype=np.int64)
    h_a = np.asarray(std, dtype=np.int64)
    v_a = np.asarray(val, dtype=np.float64)

    anzahl = np.bincount(i_a, minlength=n_tage).astype(np.int64)
    summe = np.bincount(i_a, weights=v_a, minlength=n_tage)
    kleinst = np.full(n_tage, np.inf)
    groesst = np.full(n_tage, -np.inf)
    if len(v_a):
        np.minimum.at(kleinst, i_a, v_a)
        np.maximum.at(groesst, i_a, v_a)
    zelle_s = np.zeros(n_tage * 24)
    zelle_n = np.zeros(n_tage * 24)
    if len(v_a):
        np.add.at(zelle_s, i_a * 24 + h_a, v_a)
        np.add.at(zelle_n, i_a * 24 + h_a, 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        matrix = np.where(zelle_n > 0, zelle_s / np.maximum(zelle_n, 1), np.nan).reshape(n_tage, 24)

    belegt = anzahl > 0
    voll = anzahl >= MIN_STUNDEN
    if not belegt.any():
        aufloesung = "keine"
    elif voll.sum() >= 0.5 * belegt.sum():
        aufloesung = "stunde"
    else:
        aufloesung = "tag"
    gueltig = voll if aufloesung == "stunde" else belegt

    # Ausreißer: Bezug = 99-%-Wert der positiven Werte (Stunden bzw. Tagessummen)
    flag = np.array([""] * n_tage, dtype=object)
    spitze = np.zeros(n_tage, dtype=bool)
    if aufloesung == "stunde":
        pos = v_a[v_a > 0]
        bezug = float(np.percentile(pos, 99)) if len(pos) >= 24 else 0.0
        if bezug > 0:
            schlecht = (v_a > SPITZE_FAKTOR * bezug) | (v_a < -0.05 * bezug)
            spitze[np.unique(i_a[schlecht])] = True
    elif aufloesung == "tag":
        pos = summe[belegt & (summe > 0)]
        bezug = float(np.percentile(pos, 99)) if len(pos) >= 10 else 0.0
        if bezug > 0:
            spitze = belegt & ((summe > SPITZE_FAKTOR * bezug) | (summe < -0.05 * bezug))

    # Ersatzwerte: Tag gleich dem Vortag oder alle Stunden gleich (> 0)
    ersatz = np.zeros(n_tage, dtype=bool)
    if aufloesung == "stunde":
        for i in range(n_tage):
            if not voll[i]:
                continue
            zeile = matrix[i]
            da = np.isfinite(zeile)
            w = zeile[da]
            if len(w) >= MIN_STUNDEN and w[0] > 0 and np.all(np.abs(w - w[0]) <= 1e-9 * max(1.0, abs(w[0]))):
                ersatz[i] = True
                continue
            if i and voll[i - 1] and summe[i] > 0:
                vor = matrix[i - 1]
                if np.array_equal(np.isfinite(vor), da) and np.allclose(vor[da], w, rtol=1e-9, atol=1e-12):
                    ersatz[i] = True

    # Nullwerte am Stück bei einem Zähler, der sonst nie auf 0 fällt (Hauptzähler mit Grundlast) –
    # Heizung im Sommer oder Wasser nachts dürfen 0 sein
    null = np.zeros(n_tage, dtype=bool)
    if aufloesung == "stunde":
        stetig = bool(voll.any()) and float(np.median(kleinst[voll])) > 0
    else:
        stetig = bool(gueltig.any()) and float(np.percentile(summe[gueltig], 10)) > 0
    if stetig:
        ganz_null = gueltig & (summe == 0) & (groesst <= 0)
        i = 0
        while i < n_tage:
            if ganz_null[i]:
                j = i
                while j < n_tage and ganz_null[j]:
                    j += 1
                if j - i >= NULL_TAGE:
                    null[i:j] = True
                i = j
            else:
                i += 1

    for i in range(n_tage):
        if not belegt[i]:
            flag[i] = "luecke"
        elif spitze[i]:
            flag[i] = "spitze"
        elif ersatz[i]:
            flag[i] = "ersatz"
        elif null[i]:
            flag[i] = "null"
        elif aufloesung == "stunde" and not voll[i]:
            flag[i] = "teil"

    leer = np.full(n_tage, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        reihen = {
            "min": np.where(voll, kleinst, np.nan) if aufloesung == "stunde" else leer,
            "mittel": np.where(voll, summe / np.maximum(anzahl, 1), np.nan) if aufloesung == "stunde" else leer,
            "max": np.where(voll, groesst, np.nan) if aufloesung == "stunde" else leer,
            "summe": np.where(gueltig, summe, np.nan),
        }

    # Sprünge nur auf sauberen Tagen
    sauber = gueltig & ~spitze & ~ersatz & ~null
    daten = [(von + timedelta(days=i)).isoformat() for i in range(n_tage)]
    spr = {g: spruenge(np.where(sauber, reihen[g], np.nan), daten) for g in GROESSEN}

    endlich = matrix[np.isfinite(matrix)]
    if aufloesung == "stunde" and len(endlich):
        skala = [_runde(float(np.percentile(endlich, 2))), _runde(float(np.percentile(endlich, 98)))]
    else:
        skala = [None, None]
    tage_mit = np.flatnonzero(belegt)
    zaehl = {k: int(np.sum(flag == k)) for k in ("luecke", "teil", "ersatz", "spitze", "null")}
    return {
        "von": von.isoformat(), "bis": bis.isoformat(), "aufloesung": aufloesung,
        "tage": {"datum": daten, "n": [int(x) for x in anzahl], **{g: _liste(reihen[g]) for g in GROESSEN},
                 "flag": [str(f) for f in flag]},
        "stunden": base64.b64encode(matrix.astype("<f4").tobytes()).decode("ascii") if aufloesung == "stunde" else None,
        "skala": skala,
        "spruenge": spr,
        "qualitaet": {"tage": n_tage, **zaehl,
                      "daten_von": daten[tage_mit[0]] if len(tage_mit) else None,
                      "daten_bis": daten[tage_mit[-1]] if len(tage_mit) else None},
    }


def spruenge(x: np.ndarray, daten: list[str]) -> list[dict]:
    """Niveausprünge einer Tagesreihe (NaN = nicht verwenden).

    Für jede Tagesgrenze: Median der ``FENSTER`` Tage davor/danach (je ≥ ``MIN_GUELTIG`` gültige),
    Rauschen = 1,4826 × größere MAD der beiden Fenster (mindestens 2 % des 90-%-Werts). Ein Sprung
    braucht ``SPRUNG_PUNKTE`` × Rauschen, ``SPRUNG_ANTEIL`` des höheren Niveaus und ``SPRUNG_MINDEST`` ×
    90-%-Wert. Je ±``FENSTER`` Tage bleibt der stärkste (bei Gleichstand der mit dem größeren Unterschied
    der Mittelwerte – der liegt genau auf der Grenze). Höchstens ``MAX_SPRUENGE``, nach Datum."""
    x = np.asarray(x, dtype=np.float64)
    n = len(x)
    ok = np.isfinite(x)
    if ok.sum() < 2 * MIN_GUELTIG:
        return []
    p90 = float(np.percentile(np.abs(x[ok]), 90))
    mindest = max(SPRUNG_MINDEST * p90, 1e-9)
    rausch_min = 0.02 * p90 + 1e-12
    fenster: dict[int, tuple[float, float, float]] = {}      # d → (Median davor, danach, |Δ Mittel|)
    kandidaten = []
    for d in range(1, n):
        a = x[max(0, d - FENSTER):d]
        b = x[d:d + FENSTER]
        a = a[np.isfinite(a)]
        b = b[np.isfinite(b)]
        if len(a) < MIN_GUELTIG or len(b) < MIN_GUELTIG:
            continue
        ma, mb = float(np.median(a)), float(np.median(b))
        fenster[d] = (ma, mb, abs(float(np.mean(b)) - float(np.mean(a))))
        delta = mb - ma
        if abs(delta) < mindest or abs(delta) < SPRUNG_ANTEIL * max(abs(ma), abs(mb)):
            continue
        rausch = 1.4826 * max(float(np.median(np.abs(a - ma))), float(np.median(np.abs(b - mb))))
        punkte = abs(delta) / max(rausch, rausch_min)
        if punkte < SPRUNG_PUNKTE:
            continue
        kandidaten.append((min(punkte, 1e6), fenster[d][2], d))
    kandidaten.sort(key=lambda k: (-k[0], -k[1], k[2]))
    gewaehlt: list[tuple] = []
    for k in kandidaten:
        if all(abs(k[2] - g[2]) > FENSTER for g in gewaehlt):
            gewaehlt.append(k)
        if len(gewaehlt) >= MAX_SPRUENGE:
            break
    # Genaue Grenze: bei klaren Sprüngen haben viele Nachbartage gleich viele Punkte (ein paar Tage des
    # anderen Niveaus ändern den Median nicht). Der Unterschied der Mittelwerte über je ``KURZ`` Tage ist
    # genau auf der Grenze am größten (jeder Tag daneben kostet 1/KURZ des Sprungs; ein gleichmäßiger
    # Verlauf wie die Heizkurve verschiebt ihn nicht). Gesucht wird ± ``KURZ`` Tage um den gewählten Tag.
    def kurz(e: int) -> float | None:
        a = x[max(0, e - KURZ):e]
        b = x[e:e + KURZ]
        a = a[np.isfinite(a)]
        b = b[np.isfinite(b)]
        return float(np.mean(b)) - float(np.mean(a)) if len(a) >= 3 and len(b) >= 3 else None

    genau = []
    for punkte, _, d in gewaehlt:
        richtung = np.sign(fenster[d][1] - fenster[d][0])
        beste, wert = d, -1.0
        for e in range(max(1, d - KURZ), min(n, d + KURZ + 1)):
            k = kurz(e)
            if k is not None and np.sign(k) == richtung and (abs(k) > wert + 1e-12 or (abs(abs(k) - wert) <= 1e-12 and abs(e - d) < abs(beste - d))):
                beste, wert = e, abs(k)
        ma, mb = fenster.get(beste, fenster[d])[:2]
        genau.append((punkte, beste, ma, mb))
    out = []
    for punkte, d, ma, mb in sorted(genau, key=lambda k: k[1]):
        out.append({
            "datum": daten[d], "index": d, "vorher": _runde(ma), "nachher": _runde(mb), "aenderung": _runde(mb - ma),
            # Prozent nur, wenn das Niveau davor nicht fast 0 ist (sonst „+140 000 %“)
            "prozent": _runde((mb - ma) / abs(ma) * 100, 1) if abs(ma) >= 0.05 * max(abs(ma), abs(mb)) and abs(ma) > 1e-12 else None,
            "punkte": _runde(punkte, 1),
        })
    return out
