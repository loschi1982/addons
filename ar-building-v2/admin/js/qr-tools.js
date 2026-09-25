// ===================================================
// qr-tools.js – QR-Erzeugung, Vorschau und Etikettendruck
// Gemeinsam genutzt von rooms.js und objects.js (vorher dort doppelt).
//
// Zwei Dinge sind hier bewusst geregelt, weil sie direkt die Lesbarkeit
// am Marker bestimmen:
//
// 1. RUHEZONE: Die QR-Spezifikation verlangt ringsum 4 Module Weißrand.
//    qrcodejs zeichnet den Code ohne diesen Rand bis an die Canvas-Kante.
//    Fehlt die Ruhezone, findet der Decoder die Finder-Muster am Rand
//    unzuverlässig – das äußert sich als sporadisches Nicht-Erkennen.
//    generateQRDataUrl() setzt den Rand deshalb selbst.
//
// 2. GRÖSSE: Die Lesedistanz hängt linear an der Modulgröße, also an der
//    physischen Kantenlänge des Codes. Die Etiketten waren fest auf
//    2 × 2,5 cm eingestellt – das ergibt bei einer Marker-ID wie
//    "object:42" rund 0,9 mm je Modul und nur etwa 30 cm Lesedistanz.
//    Die Größe ist im Druckdialog jetzt einstellbar.
// ===================================================

import { openModal } from './admin-app.js';

// Ruhezone in Modulen – von der QR-Spezifikation vorgegeben.
const QUIET_MODULES = 4;

// Auflösung des erzeugten Codes in Pixeln (ohne Ruhezone).
// 560 px reichen für einen 6-cm-Druck bei über 300 dpi.
const RENDER_PX = 560;

// Angebotene Kantenlängen des Codes im Druckdialog (cm)
const SIZE_OPTIONS = [2, 3, 4, 5, 6];
const DEFAULT_SIZE_CM = 4;
const SIZE_STORAGE_KEY = 'ar_qr_label_cm';

// --- Annahmen für die Reichweitenschätzung -------------------------
// Die Besucher-App scannt mit der Breite des Kamerabildes (typisch 1280 px).
// jsQR braucht ungefähr 2,5 Kamerapixel je Modul, und ein Handy hat rund
// 65° horizontalen Bildwinkel – daraus ergibt sich die Szenenbreite je
// Meter Abstand. Das Ergebnis ist ein Richtwert, kein Messwert.
const SCAN_PX       = 1280;
const PX_PER_MODULE = 2.5;
const FOV_FACTOR    = 1.27;

// ====================================================
// ERZEUGUNG
// ====================================================

// Kleine Vorschau in der Tabellenzeile. Rein dekorativ – hier ist keine
// Ruhezone nötig, der Code wird nicht vom Bildschirm abgescannt.
export function renderThumbQR(containerId, markerValue) {
  const el = document.getElementById(containerId);
  if (!el) return;
  new QRCode(el, { text: markerValue, width: 48, height: 48,
    colorDark: '#000', colorLight: '#fff', correctLevel: QRCode.CorrectLevel.M });
}

// Erzeugt den Code als PNG-DataURL – mit korrekter Ruhezone.
// Rückgabe: { dataUrl, moduleCount, totalModules }
//   moduleCount  = Kantenlänge des Codes in Modulen (z.B. 21 bei Version 1)
//   totalModules = inkl. Ruhezone, also moduleCount + 2 × 4
export function generateQRDataUrl(markerValue, sizePx = RENDER_PX) {
  return new Promise((resolve, reject) => {
    const tmp = document.createElement('div');
    tmp.style.cssText = 'position:absolute;left:-9999px;top:-9999px;';
    document.body.appendChild(tmp);

    let qr;
    try {
      qr = new QRCode(tmp, { text: markerValue, width: sizePx, height: sizePx,
        colorDark: '#000', colorLight: '#fff', correctLevel: QRCode.CorrectLevel.M });
    } catch (e) {
      document.body.removeChild(tmp);
      reject(e);
      return;
    }

    setTimeout(() => {
      try {
        const src = tmp.querySelector('canvas');
        if (!src) { reject(new Error('QR-Canvas nicht gefunden')); return; }

        // Modulanzahl aus der Bibliothek lesen. qrcodejs 1.0.0 hält das
        // QR-Objekt unter _oQRCode – interne Schnittstelle, deshalb mit
        // Rückfall auf 21 (Version 1), was für kurze Marker-IDs stimmt.
        let moduleCount = 21;
        try {
          const n = qr._oQRCode.getModuleCount();
          if (n > 0) moduleCount = n;
        } catch (e) { /* Rückfall bleibt */ }

        const pxPerModule = src.width / moduleCount;
        const pad = Math.round(QUIET_MODULES * pxPerModule);

        const out = document.createElement('canvas');
        out.width  = src.width  + pad * 2;
        out.height = src.height + pad * 2;
        const ctx = out.getContext('2d');
        ctx.fillStyle = '#fff';
        ctx.fillRect(0, 0, out.width, out.height);
        ctx.drawImage(src, pad, pad);

        resolve({
          dataUrl:      out.toDataURL('image/png'),
          moduleCount:  moduleCount,
          totalModules: moduleCount + QUIET_MODULES * 2,
        });
      } catch (e) {
        reject(e);
      } finally {
        if (tmp.parentNode) document.body.removeChild(tmp);
      }
    }, 60);
  });
}

// Geschätzte Lesedistanz in cm für eine Code-Kantenlänge in cm.
export function estimateRangeCm(codeSizeCm, moduleCount) {
  const moduleMm     = (codeSizeCm * 10) / moduleCount;
  const sceneWidthMm = (SCAN_PX / PX_PER_MODULE) * moduleMm;
  return Math.round(sceneWidthMm / FOV_FACTOR / 10);
}

// ====================================================
// EINZEL-DIALOG
// ====================================================

export function openQRDialog(markerId, name) {
  openModal(`QR-Code: ${name}`, `
    <div style="display:flex;flex-direction:column;align-items:center;gap:20px;padding:10px 0;">
      <div id="qr-dialog-preview" style="background:#fff;padding:8px;border-radius:6px;min-height:200px;
           display:flex;align-items:center;justify-content:center;">
        <span style="color:#888;font-size:13px;">Erzeuge Code…</span>
      </div>
      <p style="font-size:13px;color:var(--muted);text-align:center;">
        Marker-ID: <code>${esc(markerId)}</code><br/>
        <span id="qr-dialog-info"></span>
      </p>
      <div style="display:flex;gap:12px;flex-wrap:wrap;justify-content:center;">
        <button class="btn-primary" id="qr-btn-download">⬇ Herunterladen</button>
        <button class="btn-secondary" id="qr-btn-print">🖨 Drucken</button>
      </div>
    </div>
  `);

  // Vorschau aus derselben Quelle wie der Druck – inklusive Ruhezone,
  // damit sichtbar ist, was tatsächlich auf dem Etikett landet.
  let generated = null;
  const preview = document.getElementById('qr-dialog-preview');

  generateQRDataUrl(markerId).then(res => {
    generated = res;
    preview.innerHTML =
      `<img src="${res.dataUrl}" alt="QR-Code" style="width:200px;height:200px;display:block;" />`;
    const info = document.getElementById('qr-dialog-info');
    if (info) {
      info.textContent =
        `${res.moduleCount}×${res.moduleCount} Module · empfohlen ab ${DEFAULT_SIZE_CM} cm Kantenlänge ` +
        `(ca. ${estimateRangeCm(DEFAULT_SIZE_CM, res.moduleCount)} cm Lesedistanz)`;
    }
  }).catch(e => {
    preview.innerHTML = `<span style="color:#c00;font-size:13px;">Fehler: ${esc(e.message)}</span>`;
  });

  document.getElementById('qr-btn-download').addEventListener('click', async () => {
    try {
      const res = generated || await generateQRDataUrl(markerId);
      const a = document.createElement('a');
      a.href = res.dataUrl;
      a.download = `qr-${markerId.replace(/[^a-zA-Z0-9_-]/g, '_')}.png`;
      a.click();
    } catch (e) { alert('Download fehlgeschlagen: ' + e.message); }
  });

  document.getElementById('qr-btn-print').addEventListener('click', async () => {
    try {
      const res = generated || await generateQRDataUrl(markerId);
      openPrintWindow([{ markerId, name, ...res }]);
    } catch (e) { alert('Druckvorbereitung fehlgeschlagen: ' + e.message); }
  });
}

// ====================================================
// SAMMELDRUCK
// ====================================================

// items: Objekte mit marker_id und name (Räume oder Objekte)
export async function printAllQR(items) {
  if (!items.length) return;
  const entries = await Promise.all(items.map(async it => {
    const res = await generateQRDataUrl(it.marker_id);
    return { markerId: it.marker_id, name: it.name, ...res };
  }));
  openPrintWindow(entries);
}

function openPrintWindow(entries) {
  // Beim Sammeldruck können unterschiedlich lange Marker-IDs zu
  // verschiedenen QR-Versionen führen. Für die Reichweitenangabe wird
  // deshalb der ungünstigste Fall herangezogen.
  const maxModules = Math.max(...entries.map(e => e.moduleCount));

  const labels = entries.map(e => `
    <div class="label" data-modules="${e.moduleCount}" data-total="${e.totalModules}">
      <div class="label-text">${escHtml(e.markerId)}</div>
      <img src="${e.dataUrl}" alt="${escHtml(e.markerId)}" />
    </div>`).join('');

  const options = SIZE_OPTIONS
    .map(cm => `<option value="${cm}">${String(cm).replace('.', ',')} cm</option>`)
    .join('');

  const win = window.open('', '_blank', 'width=900,height=700');
  if (!win) { alert('Das Druckfenster wurde vom Browser blockiert.'); return; }

  win.document.write(`<!DOCTYPE html><html lang="de"><head><meta charset="UTF-8"/>
<title>QR-Codes drucken</title><style>
*{box-sizing:border-box;margin:0;padding:0;}
body{font-family:sans-serif;background:#fff;}
.toolbar{padding:12px 16px;background:#f5f5f5;border-bottom:1px solid #ddd;
  display:flex;align-items:center;gap:14px;flex-wrap:wrap;}
.toolbar button{padding:8px 18px;background:#1a73e8;color:#fff;border:none;border-radius:5px;
  font-size:14px;font-weight:600;cursor:pointer;}
.toolbar button:hover{background:#1558b0;}
.toolbar label{font-size:13px;color:#333;font-weight:600;}
.toolbar select{padding:6px 8px;font-size:14px;border:1px solid #bbb;border-radius:4px;}
.toolbar .info{font-size:13px;color:#555;}
.toolbar .hint{font-size:12px;color:#777;width:100%;}
.grid{display:flex;flex-wrap:wrap;gap:6px;padding:16px;align-items:flex-start;}
.label{display:flex;flex-direction:column;align-items:center;justify-content:flex-start;
  border:1px dashed #ccc;background:#fff;}
.label-text{font-size:5pt;font-weight:600;color:#000;text-align:center;word-break:break-all;
  max-width:100%;line-height:1.2;padding:0.5mm 0;flex-shrink:0;}
/* Das Bild enthält die Ruhezone bereits – kein zusätzliches Padding,
   sonst wird der Code für die gewählte Kantenlänge zu klein. */
.label img{display:block;width:100%;height:auto;image-rendering:pixelated;}
@media print{
  .toolbar{display:none;}
  .grid{padding:4mm;gap:3mm;}
  .label{border:none;page-break-inside:avoid;}
}
</style></head><body>
<div class="toolbar">
  <button onclick="window.print()">🖨 Drucken</button>
  <label for="size-sel">QR-Kantenlänge:</label>
  <select id="size-sel">${options}</select>
  <span class="info" id="size-info"></span>
  <span class="hint">Die Kantenlänge bezieht sich auf den schwarzen Code. Der weiße Rand
    (Ruhezone, 4 Module) ist Teil des Bildes und muss beim Zuschneiden stehen bleiben –
    ohne ihn sinkt die Erkennungsrate deutlich.</span>
</div>
<div class="grid">${labels}</div>
<script>
(function () {
  var MAX_MODULES = ${maxModules};
  var SCAN_PX = ${SCAN_PX}, PX_PER_MODULE = ${PX_PER_MODULE}, FOV_FACTOR = ${FOV_FACTOR};
  var KEY = ${JSON.stringify(SIZE_STORAGE_KEY)};
  var sel = document.getElementById('size-sel');
  var info = document.getElementById('size-info');

  function estimate(cm, modules) {
    var moduleMm = (cm * 10) / modules;
    return Math.round((SCAN_PX / PX_PER_MODULE) * moduleMm / FOV_FACTOR / 10);
  }

  function apply(cm) {
    var labels = document.querySelectorAll('.label');
    for (var i = 0; i < labels.length; i++) {
      var el = labels[i];
      var modules = parseInt(el.getAttribute('data-modules'), 10) || 21;
      var total   = parseInt(el.getAttribute('data-total'), 10) || (modules + 8);
      // Das Bild enthält den Code plus Ruhezone. Damit der CODE die
      // gewählte Kantenlänge bekommt, muss das Bild entsprechend
      // breiter sein.
      var imgCm = cm * (total / modules);
      el.style.width = imgCm.toFixed(2) + 'cm';
    }
    var range = estimate(cm, MAX_MODULES);
    var imgCmMax = cm * ((MAX_MODULES + 8) / MAX_MODULES);
    info.textContent = labels.length + ' Etikett' + (labels.length !== 1 ? 'en' : '') +
      ' · Etikett ' + imgCmMax.toFixed(1).replace('.', ',') + ' cm breit' +
      ' · geschätzte Lesedistanz ca. ' + range + ' cm';
    try { localStorage.setItem(KEY, String(cm)); } catch (e) {}
  }

  var stored = null;
  try { stored = localStorage.getItem(KEY); } catch (e) {}
  sel.value = stored && sel.querySelector('option[value="' + stored + '"]')
    ? stored : '${DEFAULT_SIZE_CM}';

  sel.addEventListener('change', function () { apply(parseFloat(sel.value)); });
  apply(parseFloat(sel.value));
})();
<\/script>
</body></html>`);
  win.document.close();
}

// ====================================================
// HILFSFUNKTIONEN
// ====================================================

function esc(s) {
  return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}
function escHtml(s) {
  return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}
