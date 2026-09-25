// debug-overlay.js – zuschaltbare Diagnose-Anzeige für die AR-Pipeline.
// Kein import/export – schreibt auf window.AR.debug.
//
// Einschalten (drei Wege):
//   1. URL-Parameter ?debug=1
//   2. Lange auf den Abmelden-Knopf drücken (ca. 1 Sekunde)
//   3. In der Konsole: window.AR.debug.toggle()
//
// Die Einstellung wird in localStorage gemerkt, bleibt also über einen
// Neustart der App hinweg aktiv. Für Besucher ist die Anzeige unsichtbar,
// solange sie nicht ausdrücklich eingeschaltet wird.

(function () {
  'use strict';

  var STORAGE_KEY = 'ar_debug';
  var LONGPRESS_MS = 900;
  var RENDER_INTERVAL = 250; // Anzeige 4× pro Sekunde aktualisieren

  var enabled = false;
  var panel   = null;

  // Laufende Messwerte
  var info = {};

  // FPS-Messung über ein gleitendes Zeitfenster
  var frameCount   = 0;
  var fpsWindowStart = 0;
  var fps          = 0;

  var lastRender = 0;

  function readStoredFlag() {
    try {
      if (new URLSearchParams(window.location.search).get('debug') === '1') return true;
      return localStorage.getItem(STORAGE_KEY) === '1';
    } catch (e) {
      return false;
    }
  }

  function storeFlag(val) {
    try {
      if (val) localStorage.setItem(STORAGE_KEY, '1');
      else     localStorage.removeItem(STORAGE_KEY);
    } catch (e) { /* privater Modus – dann eben nur für diese Sitzung */ }
  }

  function ensurePanel() {
    if (panel) return panel;
    panel = document.createElement('div');
    panel.id = 'ar-debug';
    panel.className = 'ar-debug';
    document.body.appendChild(panel);

    // Tippen auf die Anzeige blendet sie wieder aus
    panel.addEventListener('click', function () { disable(); });
    return panel;
  }

  function enable() {
    enabled = true;
    storeFlag(true);
    ensurePanel().classList.remove('hidden');
    render(true);
  }

  function disable() {
    enabled = false;
    storeFlag(false);
    if (panel) panel.classList.add('hidden');
  }

  function toggle() { if (enabled) disable(); else enable(); }
  function isEnabled() { return enabled; }

  // Von app.js pro gezeichnetem Frame aufgerufen – zählt die Bildrate.
  function frame(timestamp) {
    frameCount++;
    if (!fpsWindowStart) fpsWindowStart = timestamp;
    var span = timestamp - fpsWindowStart;
    if (span >= 500) {
      fps = Math.round((frameCount * 1000) / span);
      frameCount = 0;
      fpsWindowStart = timestamp;
    }
  }

  // Übernimmt beliebige Kennzahlen zur Anzeige.
  function setInfo(obj) {
    if (!enabled) return;
    Object.keys(obj).forEach(function (k) { info[k] = obj[k]; });
  }

  function render(force) {
    if (!enabled) return;
    var now = performance.now();
    if (!force && now - lastRender < RENDER_INTERVAL) return;
    lastRender = now;

    var o = window.AR.onnx ? window.AR.onnx.getStats() : {};
    var t = window.AR.camera ? window.AR.camera.getTransform() : null;

    var rows = [
      ['Bildrate',     fps + ' fps'],
      ['Kamerabild',   t && t.ok ? t.videoWidth + '×' + t.videoHeight : '–'],
      ['Anzeige',      t ? Math.round(t.rect.width) + '×' + Math.round(t.rect.height) +
                          ' @dpr ' + (window.AR.camera.getDpr() || 1) : '–'],
      ['cover-Faktor', t && t.ok ? t.scale.toFixed(3) : '–'],
      ['Beschnitt',    t && t.ok ? Math.round(t.offsetX) + ' / ' + Math.round(t.offsetY) + ' px' : '–'],
      ['—', ''],
      ['Modell',       window.AR.onnx && window.AR.onnx.isModelLoaded() ? 'geladen' : 'keins'],
      ['Backend',      o.backend || '–'],
      ['Ausgabe',      (o.outputDims || '–') + ' ' + (o.layout || '')],
      ['Inferenz',     o.lastInferenceMs ? o.lastInferenceMs.toFixed(0) + ' ms' : '–'],
      ['Gesamt',       o.lastTotalMs ? o.lastTotalMs.toFixed(0) + ' ms' : '–'],
      ['Kandidaten',   (o.candidates != null ? o.candidates : '–') + ' → ' +
                       (o.afterNms != null ? o.afterNms : '–') + ' nach NMS'],
      ['—', ''],
      ['Raum',         info.room || '–'],
      ['Klassen',      info.classCount != null ? info.classCount : '–'],
      ['Zuordnung',    info.matched != null ? info.matched + ' / ' + (info.afterNms != null ? info.afterNms : '?') : '–'],
      ['QR sichtbar',  info.qrCount != null ? info.qrCount : '–'],
      ['Overlays',     info.overlayCount != null ? info.overlayCount : '–'],
    ];

    var html = '<div class="ar-debug__title">AR-Diagnose <span>tippen zum Schliessen</span></div>';
    rows.forEach(function (r) {
      if (r[0] === '—') { html += '<div class="ar-debug__sep"></div>'; return; }
      html += '<div class="ar-debug__row"><span>' + r[0] + '</span><b>' + r[1] + '</b></div>';
    });

    ensurePanel().innerHTML = html;
  }

  // Langes Drücken auf den Abmelden-Knopf schaltet die Anzeige um.
  // Bewusst kein sichtbarer Schalter – die App läuft im Besucherbetrieb.
  function bindLongPress() {
    var btn = document.getElementById('logout-btn');
    if (!btn) return;

    var timer = null;
    var fired = false;

    function start() {
      fired = false;
      timer = setTimeout(function () { fired = true; toggle(); }, LONGPRESS_MS);
    }
    function cancel() { if (timer) { clearTimeout(timer); timer = null; } }

    btn.addEventListener('touchstart', start, { passive: true });
    btn.addEventListener('mousedown',  start);
    ['touchend', 'touchcancel', 'touchmove', 'mouseup', 'mouseleave'].forEach(function (ev) {
      btn.addEventListener(ev, cancel);
    });

    // Nach einem Langdruck den normalen Klick (Abmelden) unterdrücken
    btn.addEventListener('click', function (e) {
      if (fired) { e.stopImmediatePropagation(); e.preventDefault(); fired = false; }
    }, true);
  }

  if (readStoredFlag()) enable();
  bindLongPress();

  window.AR = window.AR || {};
  window.AR.debug = {
    isEnabled: isEnabled,
    enable:    enable,
    disable:   disable,
    toggle:    toggle,
    frame:     frame,
    setInfo:   setInfo,
    render:    render,
  };
})();
