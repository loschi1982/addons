#!/usr/bin/env sh
# Startet den Gebäudenavigator (FastAPI via uvicorn).
# Liest die HA-Add-on-Optionen aus /data/options.json und reicht sie als
# Umgebungsvariablen weiter.
set -e

leseoption() {
    python3 - "$1" <<'PY'
import json, sys
try:
    with open("/data/options.json") as fh:
        wert = json.load(fh).get(sys.argv[1], "")
    print(",".join(wert) if isinstance(wert, list) else (wert or ""))
except Exception:
    print("")
PY
}

GN_BEARBEITER="$(leseoption bearbeiter)"
GN_QR_BASIS_URL="$(leseoption qr_basis_url)"
export GN_BEARBEITER GN_QR_BASIS_URL
export GN_DATEN="/data"
export GN_DWG2DXF="/usr/local/bin/dwg2dxf"

echo "[Gebäudenavigator] Bearbeiter: ${GN_BEARBEITER:-<alle>}"
echo "[Gebäudenavigator] QR-Basis: ${GN_QR_BASIS_URL:-<aus dem Browser>}"

cd /app
# --no-proxy-headers: client.host muss die echte Gegenstelle (Ingress-Gateway) sein.
exec python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8099 --no-proxy-headers
