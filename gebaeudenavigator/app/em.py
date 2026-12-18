"""Anbindung an den Energiemanager (EM): Zählerbaum, Verbräuche, ungezählter Rest, Grundlast.

Nur lesend, nur aus dem Hauptprozess, mit Zwischenspeicher (``GUELTIG_S``). Zugang über die
Add-on-Optionen ``em_url``, ``em_benutzer``, ``em_passwort`` – am besten ein eigener
Nur-Lese-Benutzer im EM. Passwort und Token verlassen das Add-on nie (nicht im Browser,
nicht im Log, nicht in Fehlermeldungen).

**Zuordnung** Bauteil ↔ EM-Zähler über das Feld „EM-Zähler“ am Bauteil: der Zählername
im EM bis „ - “ (z. B. ``X01001-ANL001TEI001ZZZ101``); Zusätze wie „(vermutlich)“ zählen
nicht. Alternativ die Zählernummer oder die EM-ID.

**EM-Falle**: ``analytics/timeseries`` rechnet m³, l, kg … mit Energiefaktoren in „kWh“
um (auch Wasser). Meldet die Reihe „kWh“, der Zähler aber eine andere Einheit, wird mit
``FAKTOR`` zurückgerechnet.

**Laufzeit**: der EM rechnet jede Reihe einzeln aus den Ablesungen (auf HA 0,4–4 s je Zähler
und Anfrage). Darum Anfragen zu höchstens ``PAKET`` Zählern, Zwischenspeicher **je Zähler**
und für die Übersicht (``vorladen``) ein Hintergrund-Thread – alle 18 EPH-Zähler samt
Unterzählern in einer Anfrage liefen in den Timeout.

**Lastgang** (``lastgang``): Stundenwerte eines Zählers über ``LASTGANG_TAGE`` in Stücken zu
``LASTGANG_STUECK`` Tagen, im Hintergrund-Thread mit Fortschritt; zwischengespeichert wird nur das
Ergebnis von ``lastgang.auswerten`` (kompakt, je Zähler und Tag).
"""

from __future__ import annotations

import json
import logging
import re
import statistics
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta

from . import lastgang as lastgang_rechnung
from .config import get_settings

log = logging.getLogger("gebaeudenavigator.em")

GUELTIG_S = 3600.0          # Zählerliste und Verbräuche so lange zwischenspeichern
FEHLER_PAUSE_S = 60.0       # nach einem Fehler so lange nicht erneut fragen
TIMEOUT_S = 60.0
PAKET = 4                   # Zähler je Zeitreihen-Anfrage
FELD = "EM-Zähler"
#: EM-Umrechnung in „kWh“ (EM: analytics_service.CONVERSION_FACTORS) – hier rückwärts
FAKTOR = {"m³": 10.3, "l": 9.8, "kg": 4.8, "MWh": 1000.0}
MONATE = 25                 # laufender Monat + 24 volle
GRUNDLAST_TAGE = 28
MIN_STUNDEN = 20            # Tag zählt für die Grundlast nur mit so vielen Stundenwerten
LASTGANG_TAGE = 735         # Lastgang: 105 Wochen bis gestern (zwei Jahre + Vorjahresvergleich)
LASTGANG_STUECK = 92        # Tage Stundenwerte je Anfrage (der EM rechnet je Reihe aus den Ablesungen)

_sperre = threading.Lock()
_token: dict = {}
_cache: dict = {}
_fehler: dict = {}
_laeufe: dict = {}


class EmFehler(Exception):
    """EM nicht eingerichtet, nicht erreichbar oder Anmeldung abgelehnt (Text ohne Geheimnisse)."""


def konfiguriert() -> bool:
    s = get_settings()
    return bool(s.em_url and s.em_benutzer and s.em_passwort)


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

def _anfrage(methode: str, pfad: str, params: dict | None = None, daten: dict | None = None,
             token: str | None = None) -> object:
    s = get_settings()
    url = s.em_url.rstrip("/") + pfad
    if params:
        url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    kopf = {"Accept": "application/json", "User-Agent": "gebaeudenavigator"}
    body = None
    if daten is not None:
        body = json.dumps(daten).encode()
        kopf["Content-Type"] = "application/json"
    if token:
        kopf["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=body, headers=kopf, method=methode)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            return json.loads(r.read().decode("utf-8") or "null")
    except urllib.error.HTTPError as e:
        raise EmFehler(f"Energiemanager antwortet mit {e.code} ({pfad.split('?')[0]}).") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        grund = getattr(e, "reason", e)
        raise EmFehler(f"Energiemanager nicht erreichbar ({type(grund).__name__}).") from None
    except ValueError:
        raise EmFehler("Energiemanager lieferte keine gültige Antwort.") from None


def _anmelden(neu: bool = False) -> str:
    s = get_settings()
    schl = (s.em_url, s.em_benutzer)
    with _sperre:
        t = _token.get(schl)
        if t and not neu and t[1] > time.time():
            return t[0]
    try:
        r = _anfrage("POST", "/api/v1/auth/login", daten={"username": s.em_benutzer, "password": s.em_passwort})
    except EmFehler as e:
        if "401" in str(e) or "403" in str(e):
            raise EmFehler("Anmeldung am Energiemanager abgelehnt – Benutzer/Passwort in den Add-on-Optionen prüfen.") from None
        raise
    if not isinstance(r, dict) or not r.get("access_token"):
        raise EmFehler("Anmeldung am Energiemanager lieferte kein Token.")
    dauer = float(r.get("expires_in") or 1800)
    with _sperre:
        _token[schl] = (r["access_token"], time.time() + max(60.0, dauer - 120.0))
    return r["access_token"]


def _get(pfad: str, params: dict | None = None) -> object:
    if not konfiguriert():
        raise EmFehler("Energiemanager ist nicht eingerichtet (Add-on-Optionen em_url, em_benutzer, em_passwort).")
    try:
        return _anfrage("GET", pfad, params, token=_anmelden())
    except EmFehler as e:
        if "401" not in str(e):
            raise
        return _anfrage("GET", pfad, params, token=_anmelden(neu=True))


def _zwischen(schluessel, holen):
    """Ergebnis von ``holen()`` mit Zwischenspeicher; nach Fehlern eine Pause (EM nicht fluten)."""
    jetzt = time.time()
    with _sperre:
        c = _cache.get(schluessel)
        if c and c[0] > jetzt:
            return c[1]
        f = _fehler.get(schluessel)
        if f and f[0] > jetzt:
            raise EmFehler(f[1])
    try:
        wert = holen()
    except EmFehler as e:
        with _sperre:
            _fehler[schluessel] = (jetzt + FEHLER_PAUSE_S, str(e))
        raise
    with _sperre:
        _cache[schluessel] = (jetzt + GUELTIG_S, wert)
        _fehler.pop(schluessel, None)
    return wert


def leere_zwischenspeicher() -> None:
    with _sperre:
        _cache.clear()
        _fehler.clear()
        _laeufe.clear()


# ---------------------------------------------------------------------------
# Zähler und Zuordnung
# ---------------------------------------------------------------------------

def schluessel(text: str | None) -> str:
    """Vergleichsschlüssel: Teil vor „ - “, ohne Klammerzusatz, ohne Leerraum, groß."""
    t = (text or "").split(" - ")[0]
    t = re.sub(r"\(.*?\)", "", t)
    return re.sub(r"\s+", "", t).upper()


def zaehler_liste() -> list[dict]:
    def holen():
        r = _get("/api/v1/meters/tree")
        items = r.get("items", []) if isinstance(r, dict) else (r or [])
        out = []
        for m in items:
            if not isinstance(m, dict) or not m.get("id"):
                continue
            name = m.get("name") or ""
            out.append({
                "id": str(m["id"]), "name": name, "nummer": m.get("meter_number") or "",
                "art": m.get("energy_type") or "", "einheit": m.get("unit") or "",
                "eltern_id": str(m["parent_meter_id"]) if m.get("parent_meter_id") else None,
                "ort": m.get("location") or "", "virtuell": bool(m.get("is_virtual")),
                "schluessel": schluessel(name),
            })
        return out
    s = get_settings()
    return _zwischen(("zaehler", s.em_url, s.em_benutzer), holen)


def zuordnen(wert: str | None, liste: list[dict]) -> dict | None:
    """EM-Zähler zum Feldwert „EM-Zähler“ (Name bis „ - “, Zählernummer oder ID)."""
    k = schluessel(wert)
    if not k:
        return None
    roh = (wert or "").strip()
    for m in liste:
        if m["schluessel"] == k or m["id"] == roh:
            return m
    treffer = [m for m in liste if m["nummer"] and schluessel(m["nummer"]) == k]
    return treffer[0] if len(treffer) == 1 else None


def kinder(liste: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for m in liste:
        if m["eltern_id"]:
            out[m["eltern_id"]].append(m)
    return out


# ---------------------------------------------------------------------------
# Werte
# ---------------------------------------------------------------------------

def _wert(v: float, reihe: dict, einheit: str) -> float:
    if (reihe.get("unit") or "kWh") == "kWh" and einheit in FAKTOR:
        return v / FAKTOR[einheit]
    return v


def _reihen(ids: list[str], von: date, bis: date, koernung: str) -> dict[str, list[tuple[str, float]]]:
    if not ids:
        return {}
    einheit = {m["id"]: m["einheit"] for m in zaehler_liste()}
    r = _get("/api/v1/analytics/timeseries", {
        "meter_ids": ",".join(ids), "start_date": von.isoformat(), "end_date": bis.isoformat(), "granularity": koernung,
    })
    out: dict[str, list[tuple[str, float]]] = {}
    for reihe in r if isinstance(r, list) else []:
        mid = str(reihe.get("meter_id"))
        e = einheit.get(mid, "")
        out[mid] = [(p["timestamp"], _wert(float(p.get("value") or 0.0), reihe, e))
                    for p in reihe.get("data") or [] if p.get("timestamp")]
    return out


def monatsanfang(d: date, zurueck: int) -> date:
    j, m = d.year, d.month - zurueck
    while m <= 0:
        j, m = j - 1, m + 12
    return date(j, m, 1)


def _aus_speicher(art: str, ids: list[str], tag: str) -> tuple[dict, list[str]]:
    """(Werte im Zwischenspeicher, fehlende IDs); ein Zähler in der Fehlerpause → ``EmFehler``."""
    jetzt = time.time()
    da, fehlt = {}, []
    with _sperre:
        for i in ids:
            c = _cache.get((art, i, tag))
            if c and c[0] > jetzt:
                da[i] = c[1]
                continue
            f = _fehler.get((art, i, tag))
            if f and f[0] > jetzt:
                raise EmFehler(f[1])
            fehlt.append(i)
    return da, fehlt


def _je_zaehler(art: str, ids: list[str], heute: date, holen, fortschritt=None) -> dict:
    """Werte je Zähler: aus dem Zwischenspeicher, fehlende in Paketen zu ``PAKET`` Zählern.
    ``holen(paket)`` liefert für **jeden** Zähler des Pakets einen Eintrag."""
    tag = heute.isoformat()
    out, fehlt = _aus_speicher(art, sorted(set(ids)), tag)
    for k in range(0, len(fehlt), PAKET):
        paket = fehlt[k:k + PAKET]
        try:
            erg = holen(paket)
        except EmFehler as e:
            with _sperre:
                bis = time.time() + FEHLER_PAUSE_S
                for i in paket:
                    _fehler[(art, i, tag)] = (bis, str(e))
            raise
        with _sperre:
            bis = time.time() + GUELTIG_S
            for i in paket:
                _cache[(art, i, tag)] = (bis, erg[i])
                _fehler.pop((art, i, tag), None)
        out.update({i: erg[i] for i in paket})
        if fortschritt:
            fortschritt(len(paket))
    return out


def monatswerte(ids: list[str], heute: date | None = None, fortschritt=None) -> dict[str, dict[str, float]]:
    """{EM-ID: {"JJJJ-MM": Verbrauch}} für den laufenden und die 24 vollen Monate davor."""
    heute = heute or date.today()

    def holen(paket):
        roh = _reihen(paket, monatsanfang(heute, MONATE - 1), heute, "monthly")
        return {mid: {ts[:7]: v for ts, v in roh.get(mid, [])} for mid in paket}
    return _je_zaehler("monate", ids, heute, holen, fortschritt)


def grundlast(ids: list[str], heute: date | None = None, fortschritt=None) -> dict[str, dict]:
    """Kleinster Stundenwert je Tag (letzte ``GRUNDLAST_TAGE`` Tage und dieselben Tage vor einem Jahr)."""
    heute = heute or date.today()

    def tageswerte(paket: list[str], von: date, bis: date) -> dict[str, list[tuple[str, float]]]:
        roh = _reihen(paket, von, bis, "hourly")
        out = {}
        for mid, werte in roh.items():
            je_tag: dict[str, list[float]] = defaultdict(list)
            for ts, v in werte:
                je_tag[ts[:10]].append(v)
            out[mid] = [(t, min(v)) for t, v in sorted(je_tag.items()) if len(v) >= MIN_STUNDEN]
        return out

    def holen(paket):
        bis = heute - timedelta(days=1)
        von = bis - timedelta(days=GRUNDLAST_TAGE - 1)
        jetzt = tageswerte(paket, von, bis)
        vorher = tageswerte(paket, von - timedelta(days=364), bis - timedelta(days=364))
        out = {}
        for mid in paket:
            t = jetzt.get(mid, [])
            v = vorher.get(mid, [])
            out[mid] = {
                "tage": t,
                "aktuell": round(statistics.median([x for _, x in t[-7:]]), 4) if t else None,
                "vorjahr": round(statistics.median([x for _, x in v]), 4) if v else None,
                "daten_bis": t[-1][0] if t else None,
            }
        return out
    return _je_zaehler("grundlast", ids, heute, holen, fortschritt)


def vorladen(monat_ids: list[str], grund_ids: list[str], heute: date | None = None) -> dict | None:
    """Fehlende Werte im Hintergrund holen (für die Übersicht aller Zähler).

    ``None`` = alles im Zwischenspeicher; sonst Fortschritt ``{"fertig", "gesamt"}`` in Zählern.
    Scheitert ein Paket, steht es in der Fehlerpause → der nächste Aufruf wirft ``EmFehler``."""
    heute = heute or date.today()
    tag = heute.isoformat()
    mi, gi = sorted(set(monat_ids)), sorted(set(grund_ids))
    _, fm = _aus_speicher("monate", mi, tag)
    _, fg = _aus_speicher("grundlast", gi, tag)
    if not fm and not fg:
        return None
    schl = (tuple(mi), tuple(gi), tag)
    with _sperre:
        lauf = _laeufe.get(schl)
        if lauf is None or not lauf["thread"].is_alive():
            lauf = {"fertig": 0, "gesamt": len(fm) + len(fg)}

            def weiter(n: int, lauf=lauf) -> None:
                with _sperre:
                    lauf["fertig"] += n

            def arbeit() -> None:
                t0 = time.time()
                try:
                    monatswerte(fm, heute, weiter)
                    grundlast(fg, heute, weiter)
                    log.info("Energiemanager: %d Reihen in %.1f s geholt", len(fm) + len(fg), time.time() - t0)
                except EmFehler as e:
                    log.warning("Energiemanager: %s", e)
                except Exception:
                    log.exception("Energiemanager: Werte holen fehlgeschlagen")

            lauf["thread"] = threading.Thread(target=arbeit, name="em-vorladen", daemon=True)
            _laeufe[schl] = lauf
            lauf["thread"].start()
        return {"fertig": lauf["fertig"], "gesamt": lauf["gesamt"]}


def _summe(werte: dict[str, float], monate: list[str]) -> float | None:
    da = [werte[m] for m in monate if m in werte]
    return round(sum(da), 3) if da else None


def kennzahlen(mid: str, monate: dict[str, dict[str, float]], kinder_ids: list[str], heute: date | None = None) -> dict:
    """12 volle Monate, Vorjahr, Änderung, ungezählter Rest (Zähler − Unterzähler)."""
    heute = heute or date.today()
    zwoelf = [monatsanfang(heute, i).isoformat()[:7] for i in range(12, 0, -1)]
    davor = [monatsanfang(heute, i).isoformat()[:7] for i in range(24, 12, -1)]
    w = monate.get(mid, {})
    j12, vj12 = _summe(w, zwoelf), _summe(w, davor)
    k12 = [_summe(monate.get(k, {}), zwoelf) for k in kinder_ids]
    unter = round(sum(x for x in k12 if x is not None), 3) if kinder_ids else None
    belegt = [m for m in sorted(w) if w[m]]
    return {
        "j12": j12, "vj12": vj12,
        "aenderung": round((j12 - vj12) / vj12 * 100, 1) if j12 is not None and vj12 else None,
        "unterzaehler12": unter,
        "rest12": round(j12 - unter, 3) if j12 is not None and unter is not None else None,
        "rest_anteil": round((j12 - unter) / j12 * 100, 1) if j12 and unter is not None else None,
        "daten_bis": belegt[-1] if belegt else None,
        "zeitraum": [zwoelf[0], zwoelf[-1]],
    }


# ---------------------------------------------------------------------------
# Lastgang (Stundenwerte über zwei Jahre)
# ---------------------------------------------------------------------------

def lastgang_zeitraum(heute: date) -> tuple[date, date]:
    """Ortstage von…bis (bis gestern – heute ist noch nicht vollständig)."""
    bis = heute - timedelta(days=1)
    return bis - timedelta(days=LASTGANG_TAGE - 1), bis


def _stuecke(von: date, bis: date) -> list[tuple[date, date]]:
    """UTC-Tage in Stücken; ab dem Vortag, weil der Ortstag um 22/23 Uhr UTC beginnt."""
    out, a = [], von - timedelta(days=1)
    while a <= bis:
        b = min(bis, a + timedelta(days=LASTGANG_STUECK - 1))
        out.append((a, b))
        a = b + timedelta(days=1)
    return out


def lastgang(mid: str, heute: date | None = None) -> tuple[dict | None, dict | None]:
    """(Ergebnis, None) aus dem Zwischenspeicher oder (None, Fortschritt ``{"fertig", "gesamt"}`` in
    Stücken) – dann holt ein Hintergrund-Thread die Stundenwerte. Scheiterte das Holen, steht der Zähler
    in der Fehlerpause → ``EmFehler``."""
    heute = heute or date.today()
    tag = heute.isoformat()
    schl = ("lastgang", mid, tag)
    with _sperre:
        jetzt = time.time()
        c = _cache.get(schl)
        if c and c[0] > jetzt:
            return c[1], None
        f = _fehler.get(schl)
        if f and f[0] > jetzt:
            raise EmFehler(f[1])
        lauf = _laeufe.get(schl)
        if lauf is None or not lauf["thread"].is_alive():
            von, bis = lastgang_zeitraum(heute)
            stuecke = _stuecke(von, bis)
            lauf = {"fertig": 0, "gesamt": len(stuecke)}

            def arbeit(lauf=lauf) -> None:
                t0 = time.time()
                try:
                    werte: list[tuple[str, float]] = []
                    for a, b in stuecke:
                        werte += _reihen([mid], a, b, "hourly").get(mid, [])
                        with _sperre:
                            lauf["fertig"] += 1
                    erg = lastgang_rechnung.auswerten(werte, von, bis)
                except EmFehler as e:
                    log.warning("Energiemanager (Lastgang): %s", e)
                    with _sperre:
                        _fehler[schl] = (time.time() + FEHLER_PAUSE_S, str(e))
                    return
                except Exception:
                    log.exception("Energiemanager: Lastgang fehlgeschlagen")
                    with _sperre:
                        _fehler[schl] = (time.time() + FEHLER_PAUSE_S, "Lastgang konnte nicht berechnet werden.")
                    return
                with _sperre:
                    ende = time.time()
                    for k in [k for k, v in _cache.items() if k[0] == "lastgang" and v[0] <= ende]:
                        del _cache[k]
                    _cache[schl] = (ende + GUELTIG_S, erg)
                    _fehler.pop(schl, None)
                log.info("Energiemanager: Lastgang %d Stundenwerte in %.1f s", len(werte), time.time() - t0)

            lauf["thread"] = threading.Thread(target=arbeit, name="em-lastgang", daemon=True)
            _laeufe[schl] = lauf
            lauf["thread"].start()
        return None, {"fertig": lauf["fertig"], "gesamt": lauf["gesamt"]}
