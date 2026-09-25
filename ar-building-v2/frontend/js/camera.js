// camera.js – Kamera-Stream, Screen Wake Lock und Bild-Geometrie.
// Kein import/export – schreibt auf window.AR.camera.

(function () {
  'use strict';

  var activeStream = null;
  var wakeLock     = null;

  // Backing-Store-Faktor des AR-Canvas. Auf 2 begrenzt: mehr bringt optisch
  // nichts, kostet aber auf Handys mit dpr 3 deutlich Füllrate.
  var MAX_DPR = 2;
  var currentDpr = 1;

  async function startCamera(videoEl) {
    stopCamera();
    var stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } },
      audio: false,
    });
    videoEl.srcObject = stream;
    activeStream = stream;

    await new Promise(function (resolve) {
      videoEl.onloadedmetadata = function () { videoEl.play().then(resolve).catch(resolve); };
    });

    await acquireWakeLock();
    return stream;
  }

  function stopCamera() {
    if (activeStream) { activeStream.getTracks().forEach(function (t) { t.stop(); }); activeStream = null; }
    releaseWakeLock();
  }

  async function acquireWakeLock() {
    if (!('wakeLock' in navigator)) return;
    try {
      wakeLock = await navigator.wakeLock.request('screen');
      wakeLock.addEventListener('release', function () { if (activeStream) acquireWakeLock(); });
    } catch (e) { /* nicht unterstützt – kein Fehler */ }
  }

  function releaseWakeLock() {
    if (wakeLock) { wakeLock.release().catch(function () {}); wakeLock = null; }
  }

  // ----------------------------------------------------------------
  // Canvas-Größe
  // ----------------------------------------------------------------

  // Setzt den Backing-Store des Canvas auf CSS-Größe × devicePixelRatio und
  // skaliert den Zeichen-Kontext entsprechend. Danach wird in CSS-Pixeln
  // gezeichnet, die Darstellung ist aber scharf.
  //
  // WICHTIG: Dieses Canvas gehört allein dem Renderer (ar-overlay.js).
  // Der QR-Scanner benutzt sein eigenes Offscreen-Canvas in Videoauflösung –
  // früher teilten sich beide dieses Element, wodurch Koordinatensystem und
  // Bildinhalt kollidierten.
  function resizeCanvas(videoEl, canvas) {
    var rect = canvas.getBoundingClientRect();
    var dpr  = Math.min(window.devicePixelRatio || 1, MAX_DPR);

    var w = Math.max(1, Math.round(rect.width  * dpr));
    var h = Math.max(1, Math.round(rect.height * dpr));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width  = w;
      canvas.height = h;
    }

    // setTransform muss nach dem Setzen von width/height erfolgen –
    // eine Größenänderung setzt den Kontext-Zustand zurück.
    var ctx = canvas.getContext('2d');
    if (ctx) ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    currentDpr = dpr;
    return dpr;
  }

  function getDpr() { return currentDpr; }

  // ----------------------------------------------------------------
  // Bild-Geometrie: Videopixel → Bildschirmkoordinaten
  // ----------------------------------------------------------------

  // Das Videoelement wird per CSS mit `object-fit: cover` dargestellt:
  // Es füllt den Rahmen vollständig aus, der überstehende Teil wird
  // beschnitten. Eine einfache Streckung (Rahmenbreite / Videobreite)
  // ist deshalb falsch, sobald Video- und Bildschirm-Seitenverhältnis
  // voneinander abweichen – was auf dem Handy immer der Fall ist.
  //
  // cover bedeutet: Skalierungsfaktor = max(Breitenverhältnis, Höhenverhältnis).
  // Der Überstand wird mittig abgeschnitten, also je zur Hälfte an
  // beiden Rändern – das ergibt einen negativen Offset.
  //
  // Rückgabe enthält absolute Viewport-Koordinaten (rect.left/top sind
  // eingerechnet), damit alle Verbraucher dieselbe Bezugsgröße nutzen.
  function getViewTransform(videoEl, canvas) {
    var rect = canvas.getBoundingClientRect();
    var vw   = videoEl.videoWidth  || 0;
    var vh   = videoEl.videoHeight || 0;

    if (!vw || !vh) {
      return { ok: false, scale: 1, offsetX: rect.left, offsetY: rect.top,
               rect: rect, videoWidth: 0, videoHeight: 0 };
    }

    var scale = Math.max(rect.width / vw, rect.height / vh);
    return {
      ok: true,
      scale: scale,
      offsetX: rect.left + (rect.width  - vw * scale) / 2,
      offsetY: rect.top  + (rect.height - vh * scale) / 2,
      rect: rect,
      videoWidth: vw,
      videoHeight: vh,
    };
  }

  // box: { x, y, w, h } in Videopixeln → Viewport-CSS-Pixel
  function videoBoxToScreen(box, t) {
    return {
      x: box.x * t.scale + t.offsetX,
      y: box.y * t.scale + t.offsetY,
      w: box.w * t.scale,
      h: box.h * t.scale,
    };
  }

  // Einzelpunkt in Videopixeln → Viewport-CSS-Pixel
  function videoPointToScreen(x, y, t) {
    return { x: x * t.scale + t.offsetX, y: y * t.scale + t.offsetY };
  }

  // ----------------------------------------------------------------
  // Gebundene Sicht
  // ----------------------------------------------------------------

  // Video- und Canvas-Element werden einmal von app.js registriert.
  // Danach können Module ohne eigene DOM-Referenzen umrechnen –
  // z.B. room-view.js, das die QR-Box für das Video-Overlay braucht.
  var boundVideo  = null;
  var boundCanvas = null;

  function bindView(videoEl, canvas) {
    boundVideo  = videoEl;
    boundCanvas = canvas;
  }

  // Aktuelle Transformation der gebundenen Sicht.
  // getBoundingClientRect wird pro Aufruf gelesen; der Browser liefert das
  // gepufferte Ergebnis solange kein Layout angefallen ist, und die Werte
  // bleiben dadurch auch bei Drehung des Geräts korrekt.
  function getTransform() {
    if (!boundVideo || !boundCanvas) {
      return { ok: false, scale: 1, offsetX: 0, offsetY: 0,
               rect: { left: 0, top: 0, width: 0, height: 0 },
               videoWidth: 0, videoHeight: 0 };
    }
    return getViewTransform(boundVideo, boundCanvas);
  }

  // box in Videopixeln → Viewport-CSS-Pixel, mit der gebundenen Sicht
  function toScreen(box) {
    return videoBoxToScreen(box, getTransform());
  }

  window.AR = window.AR || {};
  window.AR.camera = {
    bindView:           bindView,
    getTransform:       getTransform,
    toScreen:           toScreen,
    startCamera:        startCamera,
    stopCamera:         stopCamera,
    resizeCanvas:       resizeCanvas,
    getDpr:             getDpr,
    getViewTransform:   getViewTransform,
    videoBoxToScreen:   videoBoxToScreen,
    videoPointToScreen: videoPointToScreen,
  };
})();
