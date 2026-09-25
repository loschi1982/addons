// qr-scanner.js – jsQR-Loop auf Video-Element.
// Kein import/export – schreibt auf window.AR.qr.
//
// Einheiten: dieses Modul rechnet ausschliesslich in VIDEOPIXELN.
// Die Umrechnung auf den Bildschirm macht window.AR.camera – nur dort ist
// bekannt, wie das Video per object-fit dargestellt und beschnitten wird.
//
// Der Scanner benutzt ein eigenes Offscreen-Canvas. Früher bekam er das
// sichtbare #ar-canvas übergeben, malte dort das Videobild und schwarze
// Rechtecke über erkannte Codes und setzte die Canvas-Größe auf die
// Videoauflösung. Der Renderer zeichnete gleichzeitig in CSS-Pixeln in
// dasselbe Element – Koordinatensystem und Bildinhalt kollidierten.
//
// Optimierungen:
// - Scan läuft max. alle SCAN_INTERVAL ms (nicht jeden RAF-Frame)
// - Scan-Auflösung auf MAX_SCAN_W begrenzt (jsQR braucht kein Full-HD)
// - Mehrere QR-Codes pro Frame via Übermalen
// - Leere/ungültige Werte werden sofort verworfen

(function () {
  'use strict';

  var rafId        = null;
  var lastScanTime = 0;
  var SCAN_INTERVAL = 120; // ms zwischen zwei Scan-Durchläufen

  // Obergrenze der Scan-Auflösung – nur als Notbremse für ungewöhnlich
  // hochauflösende Streams gedacht. Bei den üblichen 1280×720 wird NICHT
  // herunterskaliert.
  //
  // Hintergrund: die Lesedistanz hängt daran, wie viele Kamerapixel auf ein
  // QR-Modul fallen (jsQR braucht etwa 2,5). Jede Verkleinerung des
  // Scanbildes verkürzt die Distanz im gleichen Verhältnis. Bei den
  // gedruckten Etiketten mit rund 0,9 mm Modulgröße ist das direkt spürbar,
  // deshalb wird hier nicht mehr auf Verdacht gespart – die Rechenzeit ist
  // durch die Inferenz im Worker ohnehin frei geworden.
  var MAX_SCAN_W = 1920;

  // Offscreen-Canvas für den Scan – gehört allein diesem Modul
  var scanCanvas = null;
  var scanCtx    = null;

  // Cooldown pro QR-Wert
  var cooldownMap = {};
  var COOLDOWN_MS = 2000;

  // Positions-Callbacks pro QR-Wert: value → callback(box in Videopixeln)
  var positionCallbacks = {};

  // Aktuell sichtbare Codes: value → { value, box, quad, lastSeen }
  // Der Renderer (app.js) liest das jeden Frame und zeichnet die Umrandung.
  // Früher zeichnete dieser Scanner selbst – die Markierung wurde aber im
  // selben Frame vom clearCanvas() des Renderers wieder gelöscht und war
  // dadurch für den Besucher nie sichtbar.
  var visibleCodes = {};
  var VISIBLE_TTL  = 400; // ms ohne neuen Treffer → Code gilt als verschwunden

  function setPositionCallback(value, cb)  { positionCallbacks[value] = cb; }
  function clearPositionCallback(value)    { delete positionCallbacks[value]; }
  function clearAllPositionCallbacks()     { positionCallbacks = {}; }

  function startQrScanner(videoEl, onResult) {
    stopQrScanner();

    if (!scanCanvas) {
      scanCanvas = document.createElement('canvas');
      scanCtx    = scanCanvas.getContext('2d', { willReadFrequently: true });
    }

    function loop(timestamp) {
      rafId = requestAnimationFrame(loop);
      if (videoEl.readyState < videoEl.HAVE_ENOUGH_DATA) return;

      // Scan drosseln: nicht jeden Frame, nur alle SCAN_INTERVAL ms
      if (timestamp - lastScanTime < SCAN_INTERVAL) return;
      lastScanTime = timestamp;

      var vw = videoEl.videoWidth  || 0;
      var vh = videoEl.videoHeight || 0;
      if (!vw || !vh) return;

      // Volle Auflösung nutzen; nur oberhalb von MAX_SCAN_W verkleinern.
      // Seitenverhältnis bleibt dabei erhalten.
      var scanScale = Math.min(1, MAX_SCAN_W / vw);
      var sw = Math.max(1, Math.round(vw * scanScale));
      var sh = Math.max(1, Math.round(vh * scanScale));

      if (scanCanvas.width !== sw || scanCanvas.height !== sh) {
        scanCanvas.width  = sw;
        scanCanvas.height = sh;
      }

      scanCtx.drawImage(videoEl, 0, 0, sw, sh);

      var found = scanAll(scanCtx, sw, sh);
      var now   = Date.now();

      // Rückrechnung Scan-Pixel → Videopixel
      var inv = 1 / (scanScale || 1);

      found.forEach(function (code) {
        var val = (code.data || '').trim();
        if (!val) return;

        var quad = locationToQuad(code.location, inv);
        var box  = quadToBox(quad);

        visibleCodes[val] = { value: val, box: box, quad: quad, lastSeen: now };

        // Positions-Callback für bereits bekannte Overlays
        if (positionCallbacks[val]) positionCallbacks[val](box);

        var entry = cooldownMap[val];
        var isNew = !entry || (now - entry.lastTime) > COOLDOWN_MS;
        if (isNew) {
          cooldownMap[val] = { lastTime: now };
          onResult(val, box);
        }
      });

      pruneVisibleCodes(now);
    }

    loop(0);
  }

  // Entfernt Codes die seit VISIBLE_TTL nicht mehr im Bild waren.
  function pruneVisibleCodes(now) {
    Object.keys(visibleCodes).forEach(function (val) {
      if (now - visibleCodes[val].lastSeen > VISIBLE_TTL) delete visibleCodes[val];
    });
  }

  // Liste der aktuell sichtbaren Codes, Boxen und Ecken in Videopixeln.
  function getVisibleCodes() {
    pruneVisibleCodes(Date.now());
    return Object.keys(visibleCodes).map(function (val) { return visibleCodes[val]; });
  }

  // Mehrere QR-Codes pro Frame: erkannten Bereich übermalen, nochmal scannen
  function scanAll(ctx, w, h) {
    var found     = [];
    var maxPasses = 10;

    for (var i = 0; i < maxPasses; i++) {
      var imgData = ctx.getImageData(0, 0, w, h);
      var code    = jsQR(imgData.data, w, h, { inversionAttempts: 'dontInvert' });
      if (!code) break;

      // Leere Codes nicht sammeln, aber übermalen damit die Loop weiterläuft
      var val = (code.data || '').trim();
      if (val) found.push(code);

      var loc  = code.location;
      var xs   = [loc.topLeftCorner.x, loc.topRightCorner.x, loc.bottomRightCorner.x, loc.bottomLeftCorner.x];
      var ys   = [loc.topLeftCorner.y, loc.topRightCorner.y, loc.bottomRightCorner.y, loc.bottomLeftCorner.y];
      var minX = Math.max(0, Math.min.apply(null, xs) - 10);
      var minY = Math.max(0, Math.min.apply(null, ys) - 10);
      var maxX = Math.min(w, Math.max.apply(null, xs) + 10);
      var maxY = Math.min(h, Math.max.apply(null, ys) + 10);

      ctx.fillStyle = '#000';
      ctx.fillRect(minX, minY, maxX - minX, maxY - minY);
    }

    return found;
  }

  // Die vier Ecken des Codes in Videopixeln – in Umlaufreihenfolge,
  // damit der Renderer die perspektivische Form nachzeichnen kann.
  function locationToQuad(loc, inv) {
    return [
      { x: loc.topLeftCorner.x     * inv, y: loc.topLeftCorner.y     * inv },
      { x: loc.topRightCorner.x    * inv, y: loc.topRightCorner.y    * inv },
      { x: loc.bottomRightCorner.x * inv, y: loc.bottomRightCorner.y * inv },
      { x: loc.bottomLeftCorner.x  * inv, y: loc.bottomLeftCorner.y  * inv },
    ];
  }

  // Umschließendes Rechteck der vier Ecken
  function quadToBox(quad) {
    var xs = quad.map(function (p) { return p.x; });
    var ys = quad.map(function (p) { return p.y; });
    var minX = Math.min.apply(null, xs);
    var minY = Math.min.apply(null, ys);
    return {
      x: minX,
      y: minY,
      w: Math.max.apply(null, xs) - minX,
      h: Math.max.apply(null, ys) - minY,
    };
  }

  function stopQrScanner() {
    if (rafId !== null) { cancelAnimationFrame(rafId); rafId = null; }
    clearAllPositionCallbacks();
    visibleCodes = {};
  }

  function resetCooldown() { cooldownMap = {}; }

  window.AR = window.AR || {};
  window.AR.qr = {
    startQrScanner:        startQrScanner,
    stopQrScanner:         stopQrScanner,
    resetCooldown:         resetCooldown,
    setPositionCallback:   setPositionCallback,
    clearPositionCallback: clearPositionCallback,
    getVisibleCodes:       getVisibleCodes,
  };
})();
