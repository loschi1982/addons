"""Klartextnamen für Lüftungsanlagen vorschlagen (0.23.0).

Nach dem AKS-Import heißen alle Anlagen einer Art gleich („RLT905 Lufttechnische Anlagen“). Wozu eine Anlage
da ist, steht in den TGA-Plänen nur als loser Text mit der **Kurznummer**: „Anl. 95 - Archiv“, „Küche 2.OG /
Anlage 96 / ZU 1.000 m³/h“, „Werkstatt (Anl. 97)“. ``vorschlaege`` liest die gespeicherten Plantexte
(``texte.json``, entsteht bei jeder Umwandlung), ordnet die Kurznummer einer Anlage zu und holt den Namen

1. hinter der Nummer in derselben Zeile,
2. sonst aus der Zeile darunter,
3. sonst davor bzw. aus der Zeile darüber.

Bauteile, Maße und Hinweise („Rohrventilator“, „V= …“, „ins 3.OG“) sind kein Name. Zweite Quelle ist der
Standort-Text im Energiemanager („RLT905 Erhitzer Archiv 2.OG“), dort steht die volle Nummer.

Kurznummer → Anlage: 95 → 095, 9.5 → 950, 95.1 → 951, 95(1) → 951, 95a → 95A, WC 05 → WC5. Sie gilt nur für
die Anlagenart, von der es im Gewerk Lüftung die meisten Anlagen gibt, und nur in Lüftungs-, Heizungs- und
Kälteplänen (``PLANARTEN``) – dort meint „Anlage 5“ die Lüftungsanlage, in Sanitärplänen z. B. eine Hebeanlage.

Ohne Fund bleibt das Feld leer; die Räume der Bauteile stehen nur als Hinweis daneben (wo die Teile hängen, sagt
nicht sicher, was die Anlage versorgt).

Geschrieben wird nur auf Knopfdruck (``uebernimm``): „RLT905 Archiv“ – die Kennzeichnung bleibt vorn.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter, defaultdict
from typing import NamedTuple

from . import gewerke
from .cad.aks import ort_schluessel, stufen
from .em_zuordnung import anlagen_im_text
from .jobs import plan_ordner

PLANARTEN = ("tga-rlt", "tga-hzg", "tga-klt", "tga-hls")
MAX_NAME = 80                 # wie models.AnlageNeu
MAX_ALTERNATIVEN = 6
MAX_FUNDSTELLEN = 3
MAX_RAEUME = 4
DEUTLICH = 2.0                # bester Vorschlag so viel mal besser als der nächste mit anderem Inhalt
# je Fundstelle: hinter der Nummer > Zeile darunter > davor; der EM nennt die Anlage mit voller Nummer
_GEWICHT = {"dahinter": 3.0, "darunter": 2.5, "davor": 2.0, "em": 2.5}


class Nennung(NamedTuple):
    schluessel: str           # Nummernteil der AKS („095“, „951“, „95A“, „WC5“)
    name: str
    ort: str                  # dahinter | darunter | davor


# --- Kurznummer ----------------------------------------------------------------

_ANL = re.compile(r"(?<![A-Za-zÄÖÜäöüß])(?:RLT[\s-]*)?(?:Anlagen?|Anl)\b\s*[.:]?\s*-?\s*(?=\d|WC\s?\d)", re.I)
#: keine Nummer, sondern ein Messwert: „3.210 W“, „95 W“, „12.000 m³/h“
_KEIN_WERT = r"(?![\d]|[.,]\d|\s*(?:k?W|k?Pa|mm|cm|m[³²3/]|kg|l/[sh]|%|°|K\b|x\s?\d)(?![A-Za-zäöü]))"
_NR = re.compile(
    r"(?:WC\s?0?(?P<wc>\d{1,2})(?P<wcb>[a-z])?(?![A-Za-z\d])"
    r"|(?P<n>\d{1,3})(?:\.(?P<sub>\d{1,2})(?:\.\d)?|\s?\((?P<kl>\d)\))?"
    r"(?:(?P<b>[A-Za-z])(?![A-Za-zäöü])|[ .](?P<bl>[a-d])(?![A-Za-zäöü.]))?" + _KEIN_WERT + r")")
_UND = re.compile(r"\s*[/+]\s*(?=\d)")


def schluessel(m: re.Match) -> str | None:
    """Nummernteil der AKS zu einer Kurznummer; None = passt in kein Schema."""
    if m["wc"]:
        return f"WC{int(m['wc'])}" if len(m["wc"].lstrip("0")) == 1 and not m["wcb"] else None
    n, sub, b = int(m["n"]), m["sub"] or m["kl"], m["b"] or m["bl"]
    if b and b.casefold() == "z":        # „95z“ = Zuluft der Anlage 95
        b = None
    if b:
        return f"{n:02d}{b.upper()}" if n < 100 and not sub else None
    if sub is None:
        return f"{n:03d}"
    s = f"{n}{sub}"
    return s if len(s) == 3 else s + "0" if len(s) == 2 else None


# --- Name ----------------------------------------------------------------------

_FALTEN = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def falte(text: str) -> str:
    """Vergleichsform: klein, Umlaute ausgeschrieben, nur Buchstaben und Ziffern."""
    return re.sub(r"[^a-z0-9]+", "", text.casefold().translate(_FALTEN))


#: Funktionskürzel der Luftwege vor dem Namen („-ZU“, „AB/ER:“, „NS ER“)
_KUERZEL = re.compile(r"(?:(?:ZU|AB|ER|AU|FO|NS|UL|UM|NSER|VZU|VAB)(?![A-Za-zäöüÄÖÜ])|(?:Zul?|Abl?)\.?/(?:Zul?|Abl?)\b)\.?")
_LUFTWEG = r"(?:Zu|Ab|Fort|Au(?:ß|ss)en|Um)(?:-\s?(?:/|und|u\.|\+)\s?(?:Ab|Zu|Fort))?luft"
#: Wörter, die vor dem eigentlichen Namen stehen und nichts über die Anlage sagen
_VORSPANN = re.compile(
    rf"(?:{_LUFTWEG}(?:/Entr\.)?|Zul\.?|Abl\.?|Erhitzer|K(?:ü|ue)hler|Vorerhitzer|VE|KVS|WRG|L(?:ü|ue)ftungsger(?:ä|ae)t|"
    r"(?:RLT[\s-]*)?Anl(?:age)?\.?)(?![A-Za-zäöüß])", re.I)
_RAND = " \t-–:;,./+=&>*_"
#: ab hier folgt ein Wert, Maß oder Hinweis
_ENDE = re.compile(
    r"\b[A-Za-zΔ]{1,6}[.,\w]*\s*=|(?<![\w.])\d[\d.,']*\s*(?:m[³3²/\\y]|k?W\b|k?Pa\b|mm\b|cm\b|kg\b|l/|°|%|x\s?\d)|"
    r"\d+\s?[x/]\s?\d{2,}|[ØΔ]|\bDN\s*\d|\b(?:Fabr?|Typ|Gr|Abm|Gew|Vol)\b\s*[.:;]|\bsiehe\b|\bs\.\s|\\[A-Za-z]|\[|"
    r"\((?!\s*\d{1,2}\s?\.?\s?(?:OG|UG)\b|\s*EG\b)", re.I)
#: Bauteile, Arbeiten und Hersteller – eine Zeile damit ist kein Anlagenname
_KEIN_NAME = re.compile(
    r"ventilator|klappe|geraet|erhitzer|kuehler|kuehldecke|ans(?:chl|augung)|anbindung|einbind|regel|pumpe|filter|gitter|"
    r"kanal|kanael|plenum|ladeluke|deflektor|gehaeuse|daemm|daemp|verkleid|promat|verriegel|szenario|bedienung|aufbau|"
    r"summe|gesamt|gleichzeit|nachstroem|ueberstroem|zentrale|schaltschr|leistung|planung|anlage|^v?anl\d|^system$|raumnr|oeffnung|komponent|schema|stueck|"
    r"^(?:kvs|wrg|bsk|erk|ek|ulk|wt|jk|rlt|vvs|sd)|"
    r"trox|helios|wildeboer|systemair|flaekt|huber|siemens|wilo|fabrikat", re.I)
_SAETZE = re.compile(r"(?:ins?|im|aus|vom?|von|nach|ueber|über|zur|zum|für|fuer|mit|je|an|bei|bis|oder|und|ca)\b", re.I)
#: nur Luftweg, Medium oder Himmelsrichtung – sagt nicht, wofür die Anlage da ist
_NUR_FUNKTION = re.compile(
    rf"(?:{_LUFTWEG}|Entrauchung|Entr\.?|Nachstr(?:ö|oe)mung|K(?:ä|ae)lte|Heizung|KW|WC|Nord|S(?:ü|ue)d|Ost|West|max\.?|"
    r"\W|\d)+", re.I)
_GESCHOSS = re.compile(r"(\d{1,2})\s?\.\s?(OG|UG)\b", re.I)
_NUR_GESCHOSS = re.compile(r"(?:\W|\d|OG|UG|EG|bis|und|u\.)+", re.I)
_LANG = ((re.compile(r"\bTechnikr\.(?!\w)"), "Technikraum"), (re.compile(r"\bEntr\.(?!\w)"), "Entrauchung"),
         (re.compile(r"\bKl\.\s(?=Saal)"), "Kleiner "), (re.compile(r"\bv\.\s(?=[A-ZÄÖÜ])"), "vor "))


def reinige(stueck: str) -> str | None:
    """Textstück ohne Kürzel, Maße und Vorspann; None = kein Anlagenname."""
    s = re.sub(r"\s+", " ", stueck).strip(_RAND + ")")
    while True:                                        # „ZU: Zuluft Archiv“ → „Archiv“
        m = _KUERZEL.match(s) or _VORSPANN.match(s) or re.match(r"\(\s*(?:\d\.|[A-Z]{2})\s*\)|\d{1,3}(?=\s*-\s*[A-Z]|$)", s)
        if not m or not m.end():
            break
        s = s[m.end():].lstrip(_RAND + ")")
    if m := _ENDE.search(s):
        s = s[:m.start()]
    s = s.strip(_RAND + "(\"„“”'")
    s = re.sub(r"[\s(-]+(?:ZU|AB|ER|AU|FO|NS)\)?$", "", s).strip(_RAND + "(\"„“”'")
    if not s or _SAETZE.match(s) or _NUR_FUNKTION.fullmatch(s) or any(_KEIN_NAME.search(falte(w)) for w in s.split()):
        return None
    if not any(len(re.sub(r"[^A-Za-zÄÖÜäöüß]", "", w)) >= 4 for w in re.split(r"[\s/+-]", s)):
        return None
    for muster, lang in _LANG:
        s = muster.sub(lang, s)
    s = _GESCHOSS.sub(lambda g: f"{g[1]}.{g[2].upper()}", s)
    if s.isupper():                                    # „KANTINE - LAGER“ → „Kantine - Lager“
        s = re.sub(r"[A-ZÄÖÜ]{4,}", lambda g: g[0][0] + g[0][1:].lower(), s)
    s = re.sub(r"(?<=[a-zäöüß])- (?=[A-ZÄÖÜ])", "-", s).replace("\"", "").replace(">", "")
    s = re.sub(r"\s*\+\s*", " + ", s) + ")" * (s.count("(") - s.count(")"))
    return re.sub(r"\s+", " ", s).strip() or None


def nennungen(text: str) -> list[Nennung]:
    """Alle (Kurznummer, Name) in einem Plantext."""
    zeilen = [re.sub(r"\s+", " ", z).strip() for z in (text or "").splitlines()]
    zeilen = [z for z in zeilen if z]
    stellen: list[list[tuple[int, int, list[str]]]] = []   # je Zeile: (Anfang, Ende, Schlüssel)
    for z in zeilen:
        treffer, ab = [], 0
        while m := _ANL.search(z, ab):
            ks, ende = [], m.end()
            while nr := _NR.match(z, ende):
                if k := schluessel(nr):
                    ks.append(k)
                ende = nr.end()
                if not (u := _UND.match(z, ende)) or not _NR.match(z, u.end()):
                    break
                ende = u.end()
            if ende > m.end():
                treffer.append((m.start(), ende, ks))
            ab = max(ende, m.end())
        stellen.append(treffer)
    out: list[Nennung] = []
    for i, treffer in enumerate(stellen):
        z = zeilen[i]
        for j, (anfang, ende, ks) in enumerate(treffer):
            if not ks:
                continue
            bis = treffer[j + 1][0] if j + 1 < len(treffer) else len(z)
            naechste = zeilen[i + 1] if j + 1 == len(treffer) and i + 1 < len(zeilen) and not stellen[i + 1] else ""
            rest = z[ende:bis]
            name, ort = reinige(rest), "dahinter"
            if name and naechste and (re.search(r"[A-Za-zäöüß][-+]$", rest) or _NUR_GESCHOSS.fullmatch(naechste)):
                trenner = "" if rest.endswith("-") and naechste[0].isupper() else " "    # Umbruch mitten im Namen
                name = reinige(rest + trenner + naechste) or name
            if not name and naechste and not _ist_angabe(rest):
                name, ort = reinige(naechste), "darunter"
            if not name and j == 0:
                davor = z[:anfang]
                if not _ist_angabe(davor):
                    davor = zeilen[i - 1] if i and not stellen[i - 1] else ""
                name, ort = reinige(davor), "davor"
            if name:
                out += [Nennung(k, name, ort) for k in dict.fromkeys(ks)]
    return out


def _ist_angabe(s: str) -> bool:
    """Steht im Rest der Zeile schon etwas (Bauteil, Wert, Hinweis) – nicht nur Kürzel und Satzzeichen?"""
    s = re.sub(r"^[\s\W]*-?\d(?=\W|$)", "", s)
    for muster in (_KUERZEL, _VORSPANN):
        s = muster.sub(" ", s)
    return bool(re.search(r"[A-Za-zÄÖÜäöü]{2,}|\d{2,}", s))


# --- Vorschläge ----------------------------------------------------------------

def _katalognamen(conn: sqlite3.Connection) -> dict[str, str]:
    return {r["kuerzel"]: r["name"] for r in conn.execute("SELECT kuerzel, name FROM aks_katalog WHERE art='anlage'")}


def ist_automatisch(a: dict, katalog: dict[str, str]) -> bool:
    """Trägt die Anlage noch den Namen aus dem Import (AKS + Katalogname)?"""
    return a["name"].strip() in (a["aks"], f"{a['aks']} {katalog.get(a['aks'][:3], '')}".strip()[:MAX_NAME])


def _schoenste(schreibweisen: Counter) -> str:
    """Aus gleichen Namen die lesbarste Schreibweise: mit Umlauten, nicht zerhackt, häufig."""
    return min(schreibweisen, key=lambda s: (-sum(c in "äöüÄÖÜß" for c in s), len(s), -schreibweisen[s], s))


def _anfaenge(name: str) -> set[str]:
    """Wortanfänge (4 Zeichen) – Werkstattlager ≈ Werkstatt."""
    return {falte(w)[:4] for w in re.findall(r"[A-Za-zÄÖÜäöüß]{4,}", name)}


def vorschlaege(conn: sqlite3.Connection, gid: int, texte, em_liste: list[dict] = ()) -> dict:
    """Vorschläge je Anlage. ``texte`` = (Geschoss, [{"text": …}]) je Plan, ``em_liste`` = Zähler aus
    ``em.zaehler_liste`` (leer ohne Energiemanager)."""
    katalog = _katalognamen(conn)
    alle = {r["id"]: dict(r) for r in conn.execute(
        "SELECT id, eltern_id, name, gewerk, aks FROM anlagen WHERE gebaeude_id=? ORDER BY sortierung, name, id", (gid,))}
    ag = gewerke.anlagen_gewerke(alle)
    oberste = {a["aks"]: a for a in alle.values() if a["eltern_id"] is None and len(stufen(a["aks"] or "")) == 1}
    luft = [c for c, a in oberste.items() if ag.get(a["id"]) == "rlt"]
    art = Counter(c[:3] for c in luft).most_common(1)[0][0] if luft else None
    # Anlage → gefalteter Name → Fundstellen
    funde: dict[str, dict[str, dict]] = defaultdict(dict)

    def merke(code: str, name: str, ort: str, quelle: str, original: str) -> None:
        g = funde[code].setdefault(falte(name), {"schreibweisen": Counter(), "punkte": 0.0, "stellen": {}})
        g["schreibweisen"][name] += 1
        if (quelle, original) not in g["stellen"]:
            g["stellen"][(quelle, original)] = {"quelle": quelle, "text": original}
            g["punkte"] += _GEWICHT[ort]

    treffer = [(geschoss, t["text"]) for geschoss, liste in texte for t in liste
               if art and _ANL.search(t.get("text") or "")]
    umlaute = {falte(w): w for _, roh in treffer for w in re.findall(r"[A-Za-zÄÖÜäöüß]{4,}", roh)
               if not w.isupper() and re.search(r"[äöüÄÖÜß]", w)}
    for geschoss, roh in treffer:
        for n in nennungen(roh):
            if art + n.schluessel in oberste:         # „Kueche“ → „Küche“, wenn es irgendwo so steht
                name = re.sub(r"[A-Za-z]{4,}", lambda w: umlaute.get(falte(w[0]), w[0]), n.name)
                merke(art + n.schluessel, name, n.ort, geschoss, re.sub(r"\s+", " ", roh).strip()[:160])
    for m in em_liste or ():
        ort = (m.get("ort") or "").strip()
        for code, name in _aus_em(ort):
            if code in oberste:
                merke(code, name, "em", "EM", ort[:160])

    zeilen, benannt = [], 0
    raeume = _raeume(conn, gid, alle)
    for code, a in sorted(oberste.items()):
        if not ist_automatisch(a, katalog):
            benannt += code[:3] == art
            continue
        gruppen = sorted(funde.get(code, {}).values(), key=lambda g: (-g["punkte"], _schoenste(g["schreibweisen"])))
        if not gruppen and code[:3] != art:
            continue
        deutlich = False
        if gruppen:
            # „Archiv“ und „Archiv Nord“ widersprechen sich nicht, „Archiv“ und „Küche“ schon
            bester = _anfaenge(_schoenste(gruppen[0]["schreibweisen"]))
            andere = [g["punkte"] for g in gruppen[1:] if not bester & _anfaenge(_schoenste(g["schreibweisen"]))]
            deutlich = not andere or gruppen[0]["punkte"] >= DEUTLICH * max(andere)
        r = raeume.get(a["id"], Counter())
        zeilen.append({
            "anlage_id": a["id"], "aks": code, "alt": a["name"], "deutlich": deutlich, "gleich": [],
            "namen": [{"name": _schoenste(g["schreibweisen"]), "anzahl": len(g["stellen"]),
                       "fundstellen": list(g["stellen"].values())[:MAX_FUNDSTELLEN]} for g in gruppen[:MAX_ALTERNATIVEN]],
            "bauteile": sum(r.values()),
            "raeume": [{"name": n, "anzahl": x} for n, x in r.most_common() if n][:MAX_RAEUME],
        })
    # zwei Anlagen mit demselben Vorschlag: kann stimmen, kann aber auch ein Schreibfehler in der Quelle sein
    je_name = defaultdict(list)
    for z in zeilen:
        if z["namen"]:
            je_name[falte(z["namen"][0]["name"])].append(z)
    for gleiche in je_name.values():
        for z in gleiche if len(gleiche) > 1 else ():
            z["deutlich"] = False
            z["gleich"] = [x["aks"] for x in gleiche if x is not z]
    return {"art": art, "anlagen": zeilen, "benannt": benannt}


def _raeume(conn: sqlite3.Connection, gid: int, anlagen: dict[int, dict]) -> dict[int, Counter]:
    """Oberste Anlage → Raumnamen ihrer Bauteile (samt Teilanlagen); '' = ohne Raumname."""
    wurzel: dict[int, int] = {}
    for aid in anlagen:
        x, gesehen = aid, set()
        while anlagen[x]["eltern_id"] in anlagen and x not in gesehen:
            gesehen.add(x)
            x = anlagen[x]["eltern_id"]
        wurzel[aid] = x
    def raum(nummer: str | None):
        return ort_schluessel(nummer or "") or (nummer or "").strip().upper()

    namen = {(r["geschoss_id"], raum(r["nummer"])): r["name"] or "" for r in conn.execute(
        "SELECT r.geschoss_id, r.nummer, r.name FROM raeume r JOIN geschosse g ON g.id = r.geschoss_id "
        "WHERE g.gebaeude_id=?", (gid,))}
    out: dict[int, Counter] = defaultdict(Counter)
    for b in conn.execute("SELECT anlage_id, geschoss_id, raum FROM bauteile WHERE gebaeude_id=? AND status<>'entfernt' "
                          "AND anlage_id IS NOT NULL", (gid,)):
        if b["anlage_id"] in wurzel:
            out[wurzel[b["anlage_id"]]][namen.get((b["geschoss_id"], raum(b["raum"])), "")] += 1
    return out


def _aus_em(ort: str) -> list[tuple[str, str]]:
    """(volle Nummer, Name) aus dem Standort-Text; nur eindeutige Nummern am Textanfang („RLT905 Archiv 2.OG“)."""
    gelesen = anlagen_im_text(ort)
    if len(gelesen) != 1 or len(gelesen[0][1]) != 1:
        return []
    wort, ziele = gelesen[0]
    m = re.match(rf"\s*{re.escape(wort[:3])}\s?{re.escape(wort[3:])}(?![/\d])", ort)
    name = reinige(re.split(r",\s*VE\b|\bVE\s*KVS", ort[m.end():])[0]) if m else None
    return [(next(iter(ziele)), name)] if name else []


# --- Übernehmen ------------------------------------------------------------------

def uebernimm(conn: sqlite3.Connection, gid: int, namen: list[dict]) -> dict:
    """Namen setzen (``{"anlage_id", "name", "alt"}``). Heißt die Anlage inzwischen anders als ``alt``,
    bleibt sie unverändert und steht in ``uebersprungen``."""
    ok, uebersprungen = 0, []
    for n in namen:
        a = conn.execute("SELECT id, name, aks FROM anlagen WHERE id=? AND gebaeude_id=?", (n["anlage_id"], gid)).fetchone()
        if a is None or not a["aks"] or a["name"] != n["alt"]:
            uebersprungen.append(a["name"] if a else f"Anlage {n['anlage_id']}")
            continue
        name = re.sub(r"\s+", " ", n["name"]).strip()
        if name.upper().startswith(a["aks"]):          # Kennzeichnung nicht doppelt
            name = name[len(a["aks"]):].strip()
        if not name:
            uebersprungen.append(a["name"])
            continue
        conn.execute("UPDATE anlagen SET name=? WHERE id=?", (f"{a['aks']} {name}"[:MAX_NAME].strip(), a["id"]))
        ok += 1
    return {"uebernommen": ok, "uebersprungen": uebersprungen}


def lies_texte(conn: sqlite3.Connection, gid: int) -> list[tuple[str, list[dict]]]:
    """(Geschoss, Plantexte) der aktiven Lüftungs-, Heizungs- und Kältepläne."""
    out = []
    for p in conn.execute(
            f"SELECT p.id, g.kurz FROM plaene p JOIN geschosse g ON g.id = p.geschoss_id WHERE g.gebaeude_id=? AND p.aktiv=1 "
            f"AND p.status='fertig' AND p.art IN ({', '.join('?' * len(PLANARTEN))}) ORDER BY g.sortierung, p.id",
            (gid, *PLANARTEN)):
        pfad = plan_ordner(p["id"]) / "texte.json"
        if pfad.exists():
            out.append((p["kurz"], json.loads(pfad.read_text(encoding="utf-8"))))
    return out
