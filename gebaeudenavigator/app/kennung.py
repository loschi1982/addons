"""Vergabe von Bauteil-Kennungen (z. B. ``LH-0042``).

Kennungen werden nie wiederverwendet: der Zähler im Gebäude steigt nur.
Vorgedruckte Etiketten („Vorrat“) reservieren Nummern im Voraus.
"""

from __future__ import annotations

import sqlite3


def formatiere(kurz: str, nummer: int) -> str:
    return f"{kurz.upper()}-{nummer:04d}"


def naechste(conn: sqlite3.Connection, gebaeude_id: int) -> str:
    """Nächste freie Kennung (überspringt Kennungen, die schon existieren)."""
    while True:
        row = conn.execute(
            "UPDATE gebaeude SET zaehler = zaehler + 1 WHERE id=? RETURNING zaehler, kurz",
            (gebaeude_id,),
        ).fetchone()
        if row is None:
            raise ValueError("Gebäude unbekannt")
        k = formatiere(row["kurz"], row["zaehler"])
        belegt = conn.execute(
            "SELECT 1 FROM bauteile WHERE kennung=? UNION SELECT 1 FROM vorrat WHERE kennung=?", (k, k)
        ).fetchone()
        if not belegt:
            return k


def ist_belegt(conn: sqlite3.Connection, kennung: str) -> bool:
    return conn.execute("SELECT 1 FROM bauteile WHERE kennung=?", (kennung,)).fetchone() is not None
