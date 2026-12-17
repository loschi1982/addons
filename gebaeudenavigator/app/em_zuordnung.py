"""Vorschläge EM-Zähler ↔ Zähler-Bauteil (0.21.1, Anlagennummern + Gleichstand 0.21.2).

Zähler-Bauteile werden über das Feld „EM-Zähler“ mit dem Energiemanager verbunden. Steht im EM-Namen
dieselbe AKS wie in der Kennung, ist das eindeutig. Oft nummerieren EM und Pläne aber verschieden: der EM
nach der Zähleranlage (``X03010-ZAE901LST005KMZ007`` = Ort + AKS der Aufschaltung), die Pläne nach der
versorgten Anlage (``KAE901KKS001WMZ001``). Für diese Zähler bewertet ``vorschlaege`` jedes Paar
(EM-Zähler ohne Bauteil, Zähler-Bauteil ohne EM-Zähler) gleichen Mediums nach Hinweisen:

- **Standort-Text** des EM-Zählers (Feld ``location``, z. B. „Trafostationen 3.OG“) gegen Raumnamen,
  Bauteilnamen, Typen und Anlagen hinter dem Plan-Zähler (``versorgt`` bis zum nächsten Zähler) und am
  Zähler selbst – Wörter nach Seltenheit gewichtet (ein Wort, das bei allen Kandidaten vorkommt, zählt nicht);
- **Anlagennummer** im Standort-Text („RLT905“, Kurzform „RLT95“ = RLT095/RLT905/RLT950) gegen die Anlage des
  Plan-Zählers (voll) und die Anlagen dahinter (halb); eine andere Nummer derselben Art an der eigenen Anlage
  zählt dagegen, und gleiche Begriffe zählen dann nicht (0.23.0);
- **Regelgruppe** (0.22.0): Bauteile, die laut Kennzeichnung zum Zähler gehören (``zusammenhaenge``: misst,
  gehört zusammen), zählen wie der Zähler selbst – ein Zähler einer Zähleranlage bekommt so die Anlage, die er misst;
- **Register** eines Lüftungsgeräts: „VE KVS“ im EM-Text gehört zu Nummer 003 (Kreislaufverbund), ohne diesen
  Zusatz zu 001 (Erhitzer) bzw. 002 (Kühler);
- **Geschosse** im Standort-Text („2.UG-04.OG“) gegen die Geschosse dahinter;
- **Raum** aus dem EM-Namen gegen den Raum des Plan-Zählers;
- **gleiche Zählernummer** (KMZ013) bei Plan-Zählern einer Zähleranlage, die anders aufgeschaltet sind;
- **EM-Elternzähler** = Zähler davor im Netz.

„Sicher“ ist ein Vorschlag nur mit einem sachlichen Hinweis (Anlage, Nummer, Begriff, Elternzähler); Raum und
Geschoss allein reichen nicht, und Wörter des Raumnamens zählen nicht zusätzlich zum gleichen Raum.

Je Bauteil und je EM-Zähler höchstens ein Vorschlag (global nach Punkten); bei Gleichstand keiner – dann
wählt man selbst aus den Kandidaten. Wörter von Sammel-Eltern (mehr als ``MAX_KINDER_ELTERN`` Kinder, z. B.
die Einspeisung eines Mediums) zählen nicht, sie stehen bei fast allen Kandidaten. Geschrieben wird nur auf
Knopfdruck im Browser (Feld „EM-Zähler“ per Bauteil-PATCH – Historie, Abgleich wie bei Hand-Änderungen).
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import unicodedata
from collections import defaultdict, deque

from . import em, fluss, gewerke, stromanschluss, zusammenhaenge
from .cad.aks import aus_stlb, etage_von_geschoss, ort_schluessel, stufen

#: EM-Energieart → Medium
ART_MEDIUM = {
    "electricity": "strom", "district_heating": "waerme", "heating": "waerme", "heat": "waerme",
    "district_cooling": "kaelte", "cooling": "kaelte", "water": "wasser", "gas": "gas", "natural_gas": "gas",
}
#: Zähler-Kürzel (letzte AKS-Stufe) → Medium
KUERZEL_MEDIUM = {
    "WMZ": "waerme", "KMZ": "kaelte", "KWZ": "wasser", "WWZ": "wasser", "WAZ": "wasser", "WZA": "wasser",
    "ELZ": "strom", "GAZ": "gas", "GZA": "gas",
}
GEWERK_MEDIUM = {"hzg": "waerme", "klt": "kaelte", "san": "wasser", "elt": "strom", "fm": "strom"}
#: erste AKS-Stufe einer Zähleranlage – deren Nummern zählen durchs ganze Haus (KMZ013 ist eindeutig)
ZAEHLERANLAGE = re.compile(r"^Z[A-Z]{2}\d{3}")
MEDIUM_NAME = {"waerme": "Wärme", "kaelte": "Kälte", "wasser": "Wasser", "strom": "Strom", "gas": "Gas"}

#: ab so vielen Punkten ein Vorschlag; „sicher“ mit Abstand zum nächstbesten
MIN_PUNKTE = 3.0
SICHER_PUNKTE = 6.0
SICHER_ABSTAND = 2.5
MAX_DAHINTER = 3000           # Bauteile je Zähler, die für den Text betrachtet werden
MAX_ALTERNATIVEN = 4
MAX_KINDER_ELTERN = 8         # EM-Eltern mit mehr Kindern sind Sammelzähler – ihre Wörter zählen nicht
ANLAGE_PUNKTE = 5.0           # Anlagennummer im Standort-Text = Anlage des Plan-Zählers (nur dahinter: halb)
ANLAGE_KURZ_PUNKTE = 3.0      # Kurzform (zwei Ziffern) – mehrdeutig
NUMMER_PUNKTE = 6.0           # gleiche Zählernummer einer Zähleranlage – Nummern zählen durchs ganze Haus
ANLAGE_ANDERE = -2.0          # eigene Anlage hat eine andere Nummer derselben Art
_STOPP = {"zahler", "zaehler", "anlage", "anlagen", "bereich", "bereiche", "gebaude", "gesamt", "summe"}
_AKS_IM_TEXT = re.compile(r"[A-Z]{3}\d{3}(?:[A-Z]{3}[0-9A-Z]{3}){0,2}|\b[A-Z]{3}(?:\d{2}[A-Za-z]|[A-Z]{2}\d|\d\+\d)\b")
#: Anlagennummer; Sondernummern (``cad/aks.py``): RLT93a, RLTXY9, RLT8+9
_ANLAGE_IM_TEXT = re.compile(r"(?<![A-Za-z0-9])([A-Z]{3})(?:\s?(\d{2}[a-z])(?![A-Za-z0-9])|([A-Z]{2}\d|\d\+\d)(?![A-Za-z0-9])|"
                             r"\s?(\d{2,3}(?:/\d{2,3})*)(?![0-9]))")
REGISTER_PUNKTE = 2.0         # Register des Lüftungsgeräts passt (KVS ↔ 003) bzw. passt nicht (Abzug)
_KVS = re.compile(r"KVS|Kreislaufverbund|\bWRG\b|W(?:ä|ae)rmer(?:ü|ue)ckgew", re.I)
_REGISTER_NAME = {1: "Erhitzer", 2: "Kühler", 3: "Kreislaufverbund"}
_LEER = {"", "null", "none", "-"}


def standort(m: dict) -> str:
    """Standort-Text des EM-Zählers; „NULL“ (aus Importen) gilt als leer."""
    s = (m.get("ort") or "").strip()
    return "" if s.casefold() in _LEER else s


def anlage_code(aks: str | None) -> str | None:
    """Erste AKS-Stufe einer Anlage (``RLT905``), nicht die einer Zähleranlage (``ZAE…``)."""
    st = stufen(aks or "")
    return st[0] if st and not st[0].startswith("Z") else None


def register(teile: list[zusammenhaenge.Teil]) -> int | None:
    """Register eines Lüftungsgeräts, an dem der Zähler sitzt (1 Erhitzer, 2 Kühler, 3 Kreislaufverbund): aus der
    eigenen Nummer in der Zuluft (``teile[0]`` = Zähler), sonst aus seiner Regelgruppe."""
    for t in teile:
        if t.tei.startswith("ZUA") and t.nr in _REGISTER_NAME:
            return t.nr
    return None


def anlagen_im_text(text: str) -> list[tuple[str, set[str]]]:
    """Anlagennummern im Text: [(gelesen, mögliche Codes)]. „RLT905“ → {RLT905}; zwei Ziffern sind eine
    Kurzform („RLT95“ → {RLT095, RLT905, RLT950}); „RLT904/908“ sind zwei; „RLT 93a“ → {RLT93A}, „RLTXY9“.
    Zähler-Kürzel (WMZ901) und Zähleranlagen zählen nicht."""
    out = []
    for m in _ANLAGE_IM_TEXT.finditer(text or ""):
        art = m.group(1)
        if art.startswith("Z") or art in KUERZEL_MEDIUM:
            continue
        if sonder := m.group(2) or m.group(3):
            out.append((art + sonder, {art + sonder.upper()}))
            continue
        for d in m.group(4).split("/"):
            ziele = {art + d} if len(d) == 3 else {art + "0" + d, art + d[0] + "0" + d[1], art + d + "0"}
            out.append((art + d, ziele))
    return out


def _norm(text: str) -> str:
    t = (text or "").casefold().replace("ß", "ss")
    return "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))


def woerter(text: str) -> dict[str, str]:
    """Stamm → Wort. Stamm = die ersten 7 Buchstaben (Aufzugsmaschinenräume ≈ Aufzugsmaschinenraum,
    Trafostationen ≈ Trafostation); Wörter unter 4 Zeichen und reine Zahlen fallen weg."""
    out: dict[str, str] = {}
    roh = _AKS_IM_TEXT.sub(" ", text or "")
    for w in re.findall(r"[a-z0-9]+", _norm(roh)):
        if len(w) < 4 or sum(c.isdigit() for c in w) >= 3 or w in _STOPP:
            continue                           # kurz, Zahl, Ort-Code (x01005) oder Füllwort
        out.setdefault(w[:7], w)
    return out


_GESCHOSS = re.compile(r"\b(\d{1,2})\s*\.?\s*(UG|OG)\b|\b(UG|OG)\s*0?(\d{1,2})\b|\b(EG)\b")
_BEREICH_BIS = re.compile(r"\s*(?:-|–|bis)\s*", re.I)


def _etage(m: re.Match) -> str:
    if m.group(5):
        return "00"
    zahl, art = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
    return f"U{int(zahl)}" if art == "UG" else f"{int(zahl):02d}"


def geschosse_im_text(text: str, etagen: dict[str, tuple[int, int]]) -> set[int]:
    """Geschoss-ids zu „3.OG“, „2.UG-04.OG“, „EG bis 2.OG“, „OG07“. ``etagen``: AKS-Etage → (id, sortierung)."""
    t = (text or "").upper()
    treffer = list(_GESCHOSS.finditer(t))
    out: set[int] = set()
    i = 0
    while i < len(treffer):
        a = treffer[i]
        ea = etagen.get(_etage(a))
        if i + 1 < len(treffer) and _BEREICH_BIS.fullmatch(t[a.end():treffer[i + 1].start()]):
            eb = etagen.get(_etage(treffer[i + 1]))
            if ea and eb:
                lo, hi = sorted((ea[1], eb[1]))
                out |= {gid for gid, s in etagen.values() if lo <= s <= hi}
            i += 2
            continue
        if ea:
            out.add(ea[0])
        i += 1
    return out


def medium_bauteil(kennung: str, gewerk: str | None) -> str | None:
    st = stufen(kennung or "")
    k = st[-1][:3] if st else ""
    if k == "WMZ" and gewerk == "klt":
        return "kaelte"          # Wärmemengenzähler einer Kälteanlage misst Kälte
    if k in KUERZEL_MEDIUM:
        return KUERZEL_MEDIUM[k]
    return GEWERK_MEDIUM.get(gewerk or "")


def medium_em(m: dict) -> str | None:
    if m.get("art") in ART_MEDIUM:
        return ART_MEDIUM[m["art"]]
    aks, _ = aus_stlb(m.get("name", ""))
    st = stufen(aks)
    return KUERZEL_MEDIUM.get(st[-1][:3]) if st else None


def _echte_eltern(m: dict, nach_id: dict[str, dict]) -> list[dict]:
    out, gesehen = [], {m["id"]}
    p = nach_id.get(m.get("eltern_id") or "")
    while p is not None and p["id"] not in gesehen:
        gesehen.add(p["id"])
        if not p.get("virtuell"):
            out.append(p)
        p = nach_id.get(p.get("eltern_id") or "")
    return out


def _klartext(name: str) -> str:
    """EM-Name ohne Ort + AKS („X03010-ZAE901LST005KMZ007 - Kühlung“ → „Kühlung“)."""
    aks, _ = aus_stlb(name)
    t = name
    if aks:
        t = t[t.find(aks) + len(aks):]
    return _AKS_IM_TEXT.sub(" ", t).strip(" -–")


def vorschlaege(conn: sqlite3.Connection, gid: int, liste: list[dict], treffer: dict[int, dict]) -> dict:
    """Vorschläge für alle EM-Zähler ohne Bauteil (``treffer`` = {Bauteil: EM-Zähler} aus dem Feld)."""
    nach_id = {m["id"]: m for m in liste}
    zugeordnet = {m["id"] for m in treffer.values()}
    bauteil_von_em = {m["id"]: b for b, m in treffer.items()}

    geschosse = {r["id"]: dict(r) for r in conn.execute(
        "SELECT id, kurz, sortierung FROM geschosse WHERE gebaeude_id=?", (gid,))}
    etagen = {}
    for g in geschosse.values():
        e = etage_von_geschoss(g["kurz"])
        if e and e not in etagen:
            etagen[e] = (g["id"], g["sortierung"])
    raumname: dict[tuple, str] = {}
    for r in conn.execute("SELECT r.nummer, r.name FROM raeume r JOIN geschosse g ON g.id = r.geschoss_id "
                          "WHERE g.gebaeude_id=?", (gid,)):
        k = ort_schluessel(r["nummer"])
        if k and r["name"]:
            raumname.setdefault(k, r["name"])
    typen = {r["id"]: dict(r) for r in conn.execute("SELECT id, name, schluessel FROM bauteiltypen")}
    anlagen = {r["id"]: dict(r) for r in conn.execute(
        "SELECT id, name, aks, eltern_id FROM anlagen WHERE gebaeude_id=?", (gid,))}
    rows = {r["id"]: r for r in conn.execute(
        "SELECT * FROM bauteile WHERE gebaeude_id=? AND status<>'entfernt'", (gid,))}
    zuordnung = gewerke.Zuordnung(conn, gid)
    nach, von = defaultdict(list), defaultdict(list)
    # ohne Verteiler → Gerät (Stromkreis): hinter dem Gerät beginnt ein anderes Medium
    for v in conn.execute("SELECT von_id, zu_id FROM verknuepfungen WHERE art='versorgt' AND quelle IS NOT ?",
                          (stromanschluss.QUELLE,)):
        if v["von_id"] in rows and v["zu_id"] in rows:
            nach[v["von_id"]].append(v["zu_id"])
            von[v["zu_id"]].append(v["von_id"])
    # Regelgruppe je Zähler: was er laut Kennzeichnung misst bzw. womit er zusammengehört
    gruppe = defaultdict(list)
    for v in conn.execute("SELECT von_id, zu_id FROM verknuepfungen WHERE art IN (?, ?) ORDER BY art DESC, von_id, zu_id",
                          (zusammenhaenge.MISST, zusammenhaenge.GRUPPE)):
        if v["von_id"] in rows and v["zu_id"] in rows:
            gruppe[v["von_id"]].append(v["zu_id"])
            gruppe[v["zu_id"]].append(v["von_id"])
    ist_z = {bid for bid, r in rows.items() if fluss.ist_zaehler(typen.get(r["typ_id"]))}

    def anlagen_text(aid) -> list[str]:
        out, gesehen = [], set()
        while aid in anlagen and aid not in gesehen and len(out) < 4:
            gesehen.add(aid)
            out.append(anlagen[aid]["name"])
            aid = anlagen[aid]["eltern_id"]
        return out

    def anlagen_codes(aid) -> set[str]:
        out, gesehen = set(), set()
        while aid in anlagen and aid not in gesehen and len(gesehen) < 4:
            gesehen.add(aid)
            c = anlage_code(anlagen[aid]["aks"])
            if c:
                out.add(c)
            aid = anlagen[aid]["eltern_id"]
        return out

    def raum_text(r) -> str:
        k = ort_schluessel(r["raum"] or "")
        return raumname.get(k, "") if k else ""

    # Kandidaten: Zähler-Bauteile ohne EM-Treffer, mit Kontext (am Zähler + dahinter) und Zählern davor
    kandidaten = []
    wcache: dict[str, dict[str, str]] = {}
    for bid in sorted(ist_z - set(treffer)):
        r = rows[bid]
        g, _ = zuordnung(r)
        medium = medium_bauteil(r["kennung"], g)
        texte = [r["name"], raum_text(r), *anlagen_text(r["anlage_id"])]
        eigene = anlagen_codes(r["anlage_id"]) | ({anlage_code(r["kennung"])} - {None})
        nachbarn = [rows[x] for x in gruppe.get(bid, []) if x not in ist_z]
        for rx in nachbarn:
            texte += [rx["name"], (typen.get(rx["typ_id"]) or {}).get("name", ""), *anlagen_text(rx["anlage_id"])[:2]]
            eigene |= anlagen_codes(rx["anlage_id"]) | ({anlage_code(rx["kennung"])} - {None})
        codes = set(eigene)
        stock = set()
        gesehen, q = {bid}, deque(nach[bid])
        while q and len(gesehen) < MAX_DAHINTER:
            x = q.popleft()
            if x in gesehen:
                continue
            gesehen.add(x)
            if x in ist_z:
                continue                       # dahinter beginnt der nächste Zählerbereich
            rx = rows[x]
            stock.add(rx["geschoss_id"])
            texte += [rx["name"], (typen.get(rx["typ_id"]) or {}).get("name", ""), raum_text(rx),
                      *anlagen_text(rx["anlage_id"])[:2]]
            codes |= anlagen_codes(rx["anlage_id"]) | ({anlage_code(rx["kennung"])} - {None})
            q.extend(nach[x])
        davor, gesehen, q = set(), {bid}, deque(von[bid])
        while q and len(gesehen) < MAX_DAHINTER:
            x = q.popleft()
            if x in gesehen:
                continue
            gesehen.add(x)
            if x in ist_z:
                davor.add(x)
                continue
            q.extend(von[x])
        w: dict[str, str] = {}
        for t in texte:
            if t not in wcache:
                wcache[t] = woerter(t)
            for s, wort in wcache[t].items():
                w.setdefault(s, wort)
        st = stufen(r["kennung"])
        reg = register([t for rx in (r, *nachbarn)
                        if (t := zusammenhaenge.teil(rx["id"], rx["kennung"], rx["raum"])) is not None])
        if reg == 2 and medium == "waerme":
            medium = "kaelte"                  # Wärmemengenzähler am Kühler-Register misst Kälte
        kandidaten.append({
            "bauteil_id": bid, "geschoss_id": r["geschoss_id"], "kennung": r["kennung"], "name": r["name"], "raum": r["raum"] or "",
            "raum_name": raum_text(r), "geschoss": (geschosse.get(r["geschoss_id"]) or {}).get("kurz", ""),
            "gewerk": g, "medium": medium, "woerter": w, "stock": stock or {r["geschoss_id"]},
            "ort": ort_schluessel(r["raum"] or ""), "davor": davor, "codes": codes, "eigene": eigene,
            "nummer": st[-1] if st and ZAEHLERANLAGE.match(r["kennung"]) else None,
            "raum_woerter": set(woerter(raum_text(r))),
            "register": reg,
            "em_feld": (json.loads(r["felder"] or "{}") or {}).get(em.FELD) or "",
        })

    # Seltenheit je Medium: Wörter, die bei vielen Kandidaten stehen, zählen wenig
    df: dict[str | None, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    anzahl: dict[str | None, int] = defaultdict(int)
    for k in kandidaten:
        anzahl[k["medium"]] += 1
        for s in k["woerter"]:
            df[k["medium"]][s] += 1

    def gewicht(medium, s) -> float:
        n = max(anzahl[medium], 2)
        d = df[medium].get(s, 0)
        return 0.0 if d == 0 else max(0.0, 1.0 - math.log(d) / math.log(n))

    kinder: dict[str, int] = defaultdict(int)
    for m in liste:
        if m.get("eltern_id"):
            kinder[m["eltern_id"]] += 1
    offen = [m for m in liste if not m.get("virtuell") and m["id"] not in zugeordnet]
    paare = []
    em_info = {}
    for m in offen:
        medium = medium_em(m)
        aks, ort = aus_stlb(m["name"])
        st = stufen(aks)
        eltern = _echte_eltern(m, nach_id)
        text = " ".join([standort(m), _klartext(m["name"])])
        ew = woerter(text)
        ew_eltern = {s: w for p in eltern[:2] if kinder[p["id"]] <= MAX_KINDER_ELTERN
                     for s, w in woerter(_klartext(p["name"])).items() if s not in ew}
        i = m["name"].find(aks) if aks else -1
        rest = m["name"][i + len(aks):] if i >= 0 else m["name"]       # ohne Ort + AKS der Zähleranlage
        em_codes = anlagen_im_text(f"{standort(m)} {rest}")
        em_arten = {c[:3] for _, ziele in em_codes for c in ziele}
        em_ziele = {c for _, ziele in em_codes for c in ziele}
        stock = geschosse_im_text(text, etagen)
        ok = ort_schluessel(ort) if ort else None
        kvs = bool(_KVS.search(text))
        em_info[m["id"]] = {"medium": medium, "eltern": eltern}
        eltern_bauteil = next((bauteil_von_em[p["id"]] for p in eltern if p["id"] in bauteil_von_em), None)
        for k in kandidaten:
            if medium is None or k["medium"] not in (medium, None):
                continue
            if k["medium"] is None and medium not in ("waerme", "kaelte"):
                continue
            punkte, gruende = 0.0, []
            sachlich = False                   # Hinweis, der nicht bloß den Ort beschreibt
            if k["medium"] is None:
                punkte -= 1.0
            # Wörter des Raumnamens zählen nicht noch einmal, wenn derselbe Raum ohnehin zählt
            schon = k["raum_woerter"] if ok and ok == k["ort"] else ()
            gleich = [(s, w) for s, w in ew.items() if s in k["woerter"] and s not in schon]
            tp = sum(3.0 * gewicht(medium if k["medium"] else None, s) for s, _ in gleich)
            tp += sum(1.5 * gewicht(medium if k["medium"] else None, s) for s in ew_eltern if s in k["woerter"])
            tp = min(tp, 6.0)
            # nennt der EM-Text eine Anlagennummer, sprechen gleiche Begriffe nicht für eine andere Anlage
            # derselben Art (zwei Anlagen „Küche …“, seit die Anlagen Klartextnamen haben)
            andere = sorted(c for c in k["eigene"] if c[:3] in em_arten and c not in em_ziele) \
                if em_ziele and not em_ziele & k["eigene"] else []
            if tp >= 0.5 and not andere:
                sachlich = True
                punkte += tp
                worte = [k["woerter"][s] for s, _ in gleich] + [k["woerter"][s] for s in ew_eltern if s in k["woerter"]]
                gruende.append(f"Begriffe: {', '.join(dict.fromkeys(worte))}")
            if stock:
                schnitt = stock & k["stock"]
                if ok and ok == k["ort"] and stock == {k["geschoss_id"]}:
                    punkte += 3.0              # nur das Geschoss des Raums: für alle Zähler im Raum gleich
                elif schnitt:
                    anteil = len(schnitt) / len(stock | k["stock"])
                    punkte += 3.0 * anteil
                    namen = sorted((geschosse[g]["sortierung"], geschosse[g]["kurz"]) for g in schnitt if g in geschosse)
                    gruende.append(f"Geschosse: {', '.join(n for _, n in namen[:6])}{' …' if len(namen) > 6 else ''}")
                else:
                    punkte -= 1.0
            if em_codes:
                moegl = []
                for gelesen, ziele in em_codes:
                    voll = ANLAGE_PUNKTE if len(ziele) == 1 else ANLAGE_KURZ_PUNKTE
                    if ziele & k["eigene"]:
                        moegl.append((voll, gelesen, ziele & k["eigene"], ""))
                    elif ziele & k["codes"]:
                        moegl.append((voll / 2, gelesen, ziele & k["codes"], " dahinter"))
                best = max(moegl, default=None, key=lambda x: x[0])
                if best:
                    sachlich = True
                    punkte += best[0]
                    treffer_c = sorted(best[2])
                    gruende.append(f"Anlage {best[1]}" + ("" if treffer_c == [best[1].upper()] else f" ≈ {', '.join(treffer_c)}")
                                   + best[3])
                    if k["register"] and not best[3]:
                        passt = (k["register"] == 3) == kvs
                        if passt or kvs or k["register"] == 3:
                            punkte += REGISTER_PUNKTE if passt else -REGISTER_PUNKTE
                            gruende.append(("" if passt else "anderes ") + f"Register {k['register']:03d} {_REGISTER_NAME[k['register']]}")
                elif andere:
                    punkte += ANLAGE_ANDERE
                    gruende.append(f"andere Anlage {', '.join(andere)} (EM: {', '.join(g for g, _ in em_codes)})")
            if ok and k["ort"]:
                if ok == k["ort"]:
                    punkte += 3.0
                    gruende.append(f"gleicher Raum {k['raum']}")
                elif ok[:2] == k["ort"][:2]:
                    punkte += 0.5
            if st and k["nummer"] and st[-1] == k["nummer"]:
                sachlich = True
                punkte += NUMMER_PUNKTE
                gruende.append(f"gleiche Zählernummer {k['nummer']}")
            if eltern_bauteil is not None and eltern_bauteil in k["davor"]:
                sachlich = True
                punkte += 3.0
                gruende.append(f"im Netz hinter {rows[eltern_bauteil]['kennung']} (EM-Elternzähler)")
            if punkte >= MIN_PUNKTE:
                paare.append((round(punkte, 2), m["id"], k["bauteil_id"], gruende, sachlich))

    # global nach Punkten, je Bauteil und EM-Zähler einmal; gleich gute freie Alternative = Gleichstand
    paare.sort(key=lambda p: (-p[0], p[1], p[2]))
    vergeben_em: dict[str, int] = {}
    vergeben_bt: dict[int, str] = {}
    gleichstand: set[str] = set()
    je_punkte: dict[float, list] = defaultdict(list)
    for p in paare:
        je_punkte[p[0]].append(p)

    def frei_em(mid) -> bool:
        return mid not in vergeben_em and mid not in gleichstand

    for punkte, mid, bid, *_ in paare:
        if not frei_em(mid) or bid in vergeben_bt:
            continue
        gleich = [q for q in je_punkte[punkte] if (q[1] == mid and q[2] != bid and q[2] not in vergeben_bt)
                  or (q[2] == bid and q[1] != mid and frei_em(q[1]))]
        if gleich:
            gleichstand.add(mid)
            gleichstand.update(q[1] for q in gleich if q[2] == bid)
            continue
        vergeben_em[mid], vergeben_bt[bid] = bid, mid
    je_em: dict[str, list] = defaultdict(list)
    for p in paare:
        je_em[p[1]].append(p)
    kand_von = {k["bauteil_id"]: k for k in kandidaten}

    def kurz_kand(p) -> dict:
        k = kand_von[p[2]]
        anderer = vergeben_bt.get(p[2])
        return {"bauteil_id": k["bauteil_id"], "kennung": k["kennung"], "name": k["name"], "raum": k["raum"],
                "raum_name": k["raum_name"], "geschoss": k["geschoss"], "punkte": p[0], "gruende": p[3],
                "em_feld": k["em_feld"],
                "vergeben_an": nach_id[anderer]["name"] if anderer and anderer != p[1] else None}

    out = []
    for m in offen:
        info = em_info[m["id"]]
        liste_m = je_em.get(m["id"], [])
        bester = vergeben_em.get(m["id"])
        erste = [p for p in liste_m if p[2] == bester]
        rest = [p for p in liste_m if p[2] != bester][:MAX_ALTERNATIVEN]
        kand = [kurz_kand(p) for p in erste + rest]
        sicher = False
        if erste:
            naechster = max((p[0] for p in liste_m if p[2] != bester), default=0.0)
            # nur Raum und Geschoss reichen nicht: in Technikzentralen stehen viele Zähler nebeneinander
            sicher = erste[0][4] and erste[0][0] >= SICHER_PUNKTE and erste[0][0] - naechster >= SICHER_ABSTAND
        out.append({
            "em": {"id": m["id"], "name": m["name"], "nummer": m.get("nummer", ""), "art": m.get("art", ""),
                   "einheit": m.get("einheit", ""), "standort": standort(m),
                   "eltern": [p["name"] for p in info["eltern"][:2]]},
            "medium": info["medium"], "medium_name": MEDIUM_NAME.get(info["medium"] or "", "?"),
            "vorschlag": bester, "sicher": sicher, "gleichstand": m["id"] in gleichstand, "kandidaten": kand,
        })
    out.sort(key=lambda e: (e["vorschlag"] is None, not e["sicher"],
                            -(e["kandidaten"][0]["punkte"] if e["kandidaten"] else 0), e["em"]["name"]))
    return {
        "em_gesamt": len([m for m in liste if not m.get("virtuell")]),
        "em_mit_bauteil": len(zugeordnet),
        "kandidaten": len(kandidaten),
        "vorschlaege": sum(1 for e in out if e["vorschlag"] is not None),
        "sicher": sum(1 for e in out if e["sicher"]),
        "gleichstand": len(gleichstand),
        "offen": out,
    }
