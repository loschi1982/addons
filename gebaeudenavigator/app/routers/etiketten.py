"""QR-Etiketten und Etiketten-Vorrat.

Der QR-Code enthält einen Link (``<basis>?b=LH-0042``), damit die normale
Handykamera das Bauteil direkt öffnet. Raum-Etiketten (``<basis>?raum=EG-208``) starten die Begehung im Raum. Die Basis ist die URL des HA-Panels
(vom Browser ermittelt oder per Option ``qr_basis_url`` fest vorgegeben).

Lesedistanz (übernommen aus ar-building-v2/admin/js/qr-tools.js): Handy-Kamera
~1280 px Breite, ~2,5 px je Modul, Bildwinkel-Faktor 1,27.
"""

from __future__ import annotations

import html
import re
from urllib.parse import quote, urlsplit

import segno
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from .. import __version__, db, kennung, models
from ..auth import Benutzer, bearbeiter
from ..config import get_settings

router = APIRouter(prefix="/api")

GROESSEN_CM = (2.0, 3.0, 4.0, 5.0, 6.0)
_SCAN_PX, _PX_JE_MODUL, _FOV = 1280, 2.5, 1.27


def lesedistanz_cm(kante_cm: float, module: int) -> int:
    modul_mm = kante_cm * 10 / module
    szene_mm = (_SCAN_PX / _PX_JE_MODUL) * modul_mm
    return round(szene_mm / _FOV / 10)


def qr_ziel(basis: str, k: str) -> str:
    trenner = "&" if "?" in basis else "?"
    return f"{basis}{trenner}b={quote(k)}"


def qr_raum_ziel(basis: str, nummer: str) -> str:
    trenner = "&" if "?" in basis else "?"
    return f"{basis}{trenner}raum={quote(nummer, safe='')}"


def _basis_pruefen(basis: str) -> str:
    basis = (basis or "").strip()
    if not basis:
        basis = get_settings().qr_basis_url
    if not basis:
        raise HTTPException(400, "Unbekannt, wohin die QR-Codes zeigen sollen (Option „qr_basis_url“).")
    teile = urlsplit(basis)
    if teile.scheme not in ("http", "https") or not teile.netloc:
        raise HTTPException(400, "QR-Basis muss eine http(s)-Adresse sein.")
    return basis.split("#")[0].rstrip("/")


@router.post("/vorrat")
def vorrat_anlegen(daten: models.VorratAnfrage, b: Benutzer = Depends(bearbeiter)):
    """Reserviert die nächsten N Kennungen für vorgedruckte Etiketten."""
    with db.verbindung() as conn:
        if not conn.execute("SELECT 1 FROM gebaeude WHERE id=?", (daten.gebaeude_id,)).fetchone():
            raise HTTPException(404, "Gebäude nicht gefunden.")
        neu = []
        for _ in range(daten.anzahl):
            k = kennung.naechste(conn, daten.gebaeude_id)
            conn.execute(
                "INSERT INTO vorrat (kennung, gebaeude_id, erstellt_von, erstellt_am) VALUES (?,?,?,?)",
                (k, daten.gebaeude_id, b.kurz, db.jetzt()),
            )
            neu.append(k)
    return {"kennungen": neu}


@router.get("/vorrat")
def vorrat(gebaeude_id: int):
    with db.verbindung() as conn:
        return [r["kennung"] for r in conn.execute(
            "SELECT kennung FROM vorrat WHERE gebaeude_id=? ORDER BY kennung", (gebaeude_id,)
        )]


@router.get("/etiketten/info")
def etiketten_info(basis: str = ""):
    """Größen mit geschätzter Lesedistanz für eine Beispiel-Kennung."""
    b = _basis_pruefen(basis)
    module = segno.make_qr(qr_ziel(b, "LH-0000"), error="m").symbol_size(border=0)[0]
    return {
        "basis": b,
        "groessen": [{"cm": g, "lesedistanz_cm": lesedistanz_cm(g, module)} for g in GROESSEN_CM],
    }


@router.get("/etiketten", response_class=HTMLResponse)
def etiketten(request: Request, kennungen: str, groesse_cm: float = 4.0, basis: str = ""):
    """Druckseite für Etiketten (eine Kennung je Etikett)."""
    b = _basis_pruefen(basis)
    if groesse_cm not in GROESSEN_CM:
        raise HTTPException(422, "Ungültige Etikettengröße.")
    liste = [k.strip().upper() for k in kennungen.split(",") if k.strip()]
    if not liste or len(liste) > 500:
        raise HTTPException(422, "1 bis 500 Kennungen angeben.")
    if any(not re.fullmatch(r"[A-Z0-9\-_./+]{1,40}", k) for k in liste):
        raise HTTPException(422, "Ungültige Kennung.")

    with db.verbindung() as conn:
        infos = {}
        platz = ",".join("?" * len(liste))
        for r in conn.execute(
            f"""SELECT b.kennung, b.name, t.name AS typ, g.kurz AS geschoss, b.raum
                  FROM bauteile b JOIN bauteiltypen t ON t.id=b.typ_id JOIN geschosse g ON g.id=b.geschoss_id
                 WHERE b.kennung IN ({platz})""",
            liste,
        ):
            infos[r["kennung"]] = r

    karten = []
    for k in liste:
        qr = segno.make_qr(qr_ziel(b, k), error="m")
        svg = qr.svg_inline(border=4, omitsize=True, dark="#000", light="#fff")
        info = infos.get(k)
        if info:
            zeile1 = html.escape(info["name"])
            zeile2 = html.escape(" · ".join(x for x in (info["typ"], info["geschoss"], info["raum"]) if x))
        else:
            zeile1 = "&nbsp;"
            zeile2 = "Etikett-Vorrat – beim Anbringen scannen"
        karten.append(
            f'<div class="etikett"><div class="qr">{svg}</div><div class="text">'
            f'<div class="kennung">{html.escape(k)}</div><div class="z1">{zeile1}</div>'
            f'<div class="z2">{zeile2}</div></div></div>'
        )

    return _druckseite(request, karten, b, groesse_cm)


@router.get("/etiketten/raeume", response_class=HTMLResponse)
def raum_etiketten(request: Request, gebaeude_id: int, nummern: str, groesse_cm: float = 4.0, basis: str = ""):
    """Druckseite für Raum-Etiketten: der QR-Code startet die Begehung in diesem Raum (``?raum=``)."""
    b = _basis_pruefen(basis)
    if groesse_cm not in GROESSEN_CM:
        raise HTTPException(422, "Ungültige Etikettengröße.")
    liste = [n.strip() for n in nummern.split(",") if n.strip()]
    if not liste or len(liste) > 500:
        raise HTTPException(422, "1 bis 500 Raumnummern angeben.")
    if any(not re.fullmatch(r"[A-Za-z0-9\-_./+]{1,40}", n) for n in liste):
        raise HTTPException(422, "Ungültige Raumnummer.")
    with db.verbindung() as conn:
        infos = {}
        for r in conn.execute(
            "SELECT r.nummer, r.name, g.kurz AS geschoss FROM raeume r JOIN geschosse g ON g.id = r.geschoss_id "
            "WHERE g.gebaeude_id=? ORDER BY g.sortierung, r.id", (gebaeude_id,),
        ):
            infos.setdefault(r["nummer"], r)
    karten = []
    for n in liste:
        svg = segno.make_qr(qr_raum_ziel(b, n), error="m").svg_inline(border=4, omitsize=True, dark="#000", light="#fff")
        info = infos.get(n)
        zeile1 = html.escape(info["name"]) if info and info["name"] else "&nbsp;"
        zeile2 = html.escape(f"Raum · {info['geschoss']} · Begehung starten") if info else "Raum · Begehung starten"
        karten.append(
            f'<div class="etikett"><div class="qr">{svg}</div><div class="text">'
            f'<div class="kennung">{html.escape(n)}</div><div class="z1">{zeile1}</div>'
            f'<div class="z2">{zeile2}</div></div></div>'
        )
    return _druckseite(request, karten, b, groesse_cm)


def _druckseite(request: Request, karten: list[str], b: str, groesse_cm: float) -> HTMLResponse:
    ingress = request.headers.get("X-Ingress-Path", "").rstrip("/")
    nonce = getattr(request.state, "nonce", "")
    g = groesse_cm
    anzahl = len(karten)
    seite = f"""<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<base href="{html.escape(ingress)}/">
<title>Etiketten ({anzahl})</title>
<style nonce="{nonce}">
  @page {{ margin: 8mm; }}
  body {{ font-family: Arial, Helvetica, sans-serif; margin: 0; color: #000; background: #fff; }}
  .hinweis {{ padding: 8px 12px; background: #fff7d6; border-bottom: 1px solid #e0c060; font-size: 14px; }}
  .hinweis button {{ font-size: 14px; margin-left: 8px; }}
  .bogen {{ display: flex; flex-wrap: wrap; gap: 3mm; padding: 4mm; }}
  .etikett {{ display: flex; align-items: center; gap: 3mm; border: 0.3mm dashed #999; padding: 2mm;
             break-inside: avoid; width: {g * 2.6 + 4:.1f}cm; box-sizing: border-box; }}
  .qr {{ width: {g:.1f}cm; height: {g:.1f}cm; flex: none; }}
  .qr svg {{ width: 100%; height: 100%; display: block; }}
  .text {{ min-width: 0; }}
  .kennung {{ font-weight: bold; font-size: {max(g * 4.5, 10):.0f}pt; letter-spacing: 0.5px; overflow-wrap: anywhere; }}
  .z1 {{ font-size: {max(g * 2.4, 7):.0f}pt; margin-top: 1mm; overflow-wrap: anywhere; }}
  .z2 {{ font-size: {max(g * 1.9, 6):.0f}pt; color: #333; margin-top: 0.5mm; overflow-wrap: anywhere; }}
  @media print {{ .hinweis {{ display: none; }} .etikett {{ border-color: #ccc; }} }}
</style></head><body>
<div class="hinweis">{anzahl} Etikett(en), QR-Kante {g:g} cm. Ziel: {html.escape(b)}
<button id="drucken" type="button">Drucken</button></div>
<div class="bogen">{''.join(karten)}</div>
<script nonce="{nonce}" src="static/{__version__}/js/druck.js"></script>
</body></html>"""
    return HTMLResponse(seite, headers={"Cache-Control": "no-store"})
