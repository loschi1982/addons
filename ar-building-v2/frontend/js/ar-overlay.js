// ar-overlay.js – Canvas-Zeichnungen + schwebende HTML-Overlays.
// Kein import/export – schreibt auf window.AR.arOverlay.
//
// Dieses Modul ist der ALLEINIGE Zeichner auf #ar-canvas. Alle übergebenen
// Koordinaten sind Viewport-CSS-Pixel (window.AR.camera rechnet Videopixel
// dorthin um). Der Kontext ist per setTransform auf devicePixelRatio
// skaliert – es wird also in CSS-Pixeln gezeichnet, aber scharf dargestellt.

(function () {
  'use strict';

  var ctx            = null;
  var canvasEl       = null;
  var activeOverlays = {}; // objectId → DOM-Element

  var ACCENT = '74,158,255';

  // Aktueller Raum + Session – werden von updateRoomOverlay gesetzt
  // damit der Click-Handler darauf zugreifen kann.
  var currentRoom      = null;
  var currentSessionId = null;

  function initCanvas(canvas) {
    canvasEl = canvas;
    ctx = canvas.getContext('2d');
  }

  // Löscht in CSS-Pixeln. Der Backing-Store ist dpr-mal größer, der Kontext
  // aber entsprechend skaliert – mit canvas.width würde ein Vielfaches der
  // Fläche gelöscht werden (harmlos, aber irreführend).
  function clearCanvas() {
    if (!ctx || !canvasEl) return;
    var dpr = window.AR.camera.getDpr() || 1;
    ctx.clearRect(0, 0, canvasEl.width / dpr, canvasEl.height / dpr);
  }

  // Eckwinkel statt durchgezogenem Rechteck: verdeckt weniger vom Objekt
  // und liest sich als Zielmarkierung. box in Viewport-CSS-Pixeln.
  function drawBoundingBox(box, label, confidence) {
    if (!ctx) return;

    var len = Math.max(8, Math.min(28, Math.min(box.w, box.h) * 0.22));
    var x1 = box.x, y1 = box.y, x2 = box.x + box.w, y2 = box.y + box.h;

    ctx.strokeStyle = 'rgba(' + ACCENT + ',0.95)';
    ctx.lineWidth   = 2.5;
    ctx.lineCap     = 'round';
    ctx.beginPath();
    // links oben
    ctx.moveTo(x1, y1 + len); ctx.lineTo(x1, y1); ctx.lineTo(x1 + len, y1);
    // rechts oben
    ctx.moveTo(x2 - len, y1); ctx.lineTo(x2, y1); ctx.lineTo(x2, y1 + len);
    // rechts unten
    ctx.moveTo(x2, y2 - len); ctx.lineTo(x2, y2); ctx.lineTo(x2 - len, y2);
    // links unten
    ctx.moveTo(x1 + len, y2); ctx.lineTo(x1, y2); ctx.lineTo(x1, y2 - len);
    ctx.stroke();

    if (!label) return;

    var text = confidence != null
      ? label + '  ' + Math.round(confidence * 100) + '%'
      : label;

    // font MUSS vor measureText gesetzt werden – sonst wird mit der
    // Standardschrift gemessen und die Plakette passt nicht zum Text.
    ctx.font = '600 12px Inter, system-ui, sans-serif';
    ctx.textBaseline = 'middle';

    var padX = 7, chipH = 20;
    var chipW = ctx.measureText(text).width + padX * 2;

    // Plakette über der Box, bei Platzmangel darunter
    var chipY = y1 - chipH - 4;
    if (chipY < 2) chipY = Math.min(y2 + 4, window.innerHeight - chipH - 2);
    var chipX = Math.max(2, Math.min(x1, window.innerWidth - chipW - 2));

    ctx.fillStyle = 'rgba(' + ACCENT + ',0.85)';
    roundRect(chipX, chipY, chipW, chipH, 5);
    ctx.fill();

    ctx.fillStyle = '#fff';
    ctx.fillText(text, chipX + padX, chipY + chipH / 2);
  }

  // Umrandung eines erkannten QR-Codes. quad sind die vier Ecken in
  // Viewport-CSS-Pixeln, in Umlaufreihenfolge – dadurch folgt die
  // Markierung auch einer schrägen Ansicht des Codes.
  function drawQrOutline(quad) {
    if (!ctx || !quad || quad.length < 4) return;
    ctx.strokeStyle = 'rgba(' + ACCENT + ',0.9)';
    ctx.lineWidth   = 3;
    ctx.lineJoin    = 'round';
    ctx.beginPath();
    ctx.moveTo(quad[0].x, quad[0].y);
    for (var i = 1; i < quad.length; i++) ctx.lineTo(quad[i].x, quad[i].y);
    ctx.closePath();
    ctx.stroke();
  }

  function roundRect(x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y,     x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x,     y + h, r);
    ctx.arcTo(x,     y + h, x,     y,     r);
    ctx.arcTo(x,     y,     x + w, y,     r);
    ctx.closePath();
  }

  // Erstellt oder aktualisiert ein schwebendes Objekt-Overlay an einer Box.
  // box ist in Viewport-CSS-Pixeln. #object-overlays liegt als
  // position:absolute mit inset:0 in .app (position:fixed inset:0) –
  // Viewport-Koordinaten gelten darin unverändert, kein window.scrollX/Y
  // addieren (die App ist fixed, kein Scroll möglich).
  function upsertObjectOverlay(object, box, onDetailClick) {
    var container = document.getElementById('object-overlays');
    var id  = 'obj-overlay-' + object.id;
    var el  = document.getElementById(id);

    if (!el) {
      el = document.createElement('div');
      el.id        = id;
      el.className = 'object-overlay';
      el.innerHTML =
        '<div class="object-overlay__name">'  + esc(object.name)               + '</div>' +
        '<div class="object-overlay__desc">'  + esc(object.short_desc || '')   + '</div>' +
        '<div class="object-overlay__hint">Tippen für Details</div>';

      container.appendChild(el);
      activeOverlays[object.id] = el;

      // Click-Handler erst im nächsten Tick registrieren.
      // Verhindert dass ein noch laufendes Touch-Event (z.B. QR-Scan-Tippen)
      // das soeben eingefügte Overlay sofort auslöst.
      setTimeout(function () {
        el.addEventListener('click', function (e) {
          e.stopPropagation();
          onDetailClick(object);
        });
      }, 0);
    }

    // Unterhalb der Box, horizontal an ihrer Mitte ausgerichtet.
    // Früher sass das Overlay im Mittelpunkt der Box und verdeckte damit
    // genau das Objekt, das es beschreibt.
    var w = el.offsetWidth  || 180;
    var h = el.offsetHeight || 70;

    var left = box.x + box.w / 2 - w / 2;
    var top  = box.y + box.h + 8;

    // Kein Platz darunter → über die Box legen
    if (top + h > window.innerHeight - 4) top = box.y - h - 8;
    top  = Math.max(4, Math.min(window.innerHeight - h - 4, top));
    left = Math.max(4, Math.min(window.innerWidth  - w - 4, left));

    el.style.position  = 'absolute';
    el.style.left      = left + 'px';
    el.style.top       = top  + 'px';
    el.style.transform = '';
  }

  // Entfernt Overlays deren Objekt-ID nicht mehr in activeIds ist.
  function removeStaleOverlays(activeIds) {
    Object.keys(activeOverlays).forEach(function (idStr) {
      var id = parseInt(idStr, 10);
      if (!activeIds[id]) {
        activeOverlays[idStr].remove();
        delete activeOverlays[idStr];
      }
    });
  }

  // Entfernt alle Objekt-Overlays (z.B. beim Raumwechsel).
  function clearAllOverlays() {
    Object.keys(activeOverlays).forEach(function (id) { activeOverlays[id].remove(); });
    activeOverlays = {};
  }

  function getOverlayCount() { return Object.keys(activeOverlays).length; }

  // Aktualisiert das Raum-Overlay (rechts oben) und registriert den Click-Handler.
  // room und sessionId werden als Modul-Variablen gespeichert damit der Handler
  // bei jedem Klick immer den aktuell aktiven Raum öffnet.
  function updateRoomOverlay(room, sensors, sessionId) {
    currentRoom      = room;
    currentSessionId = sessionId;

    var overlay = document.getElementById('room-overlay');
    overlay.classList.remove('hidden');
    document.getElementById('room-overlay-name').textContent = room.name;
    document.getElementById('room-overlay-desc').textContent = room.short_desc || '';

    var sc = document.getElementById('room-overlay-sensors');
    sc.innerHTML = (sensors || []).map(function (s) {
      return '<span class="sensor-chip">' + esc(s.friendly_name || s.entity_id) +
             ': ' + esc(s.state) + (s.unit ? ' ' + esc(s.unit) : '') + '</span>';
    }).join('');

    // Click-Handler nur einmalig registrieren.
    // data-click-bound verhindert dass bei jedem Raumwechsel ein weiterer
    // Handler angehängt wird – currentRoom/currentSessionId sind immer aktuell.
    if (!overlay.dataset.clickBound) {
      overlay.dataset.clickBound = '1';
      overlay.style.cursor = 'pointer';
      overlay.addEventListener('click', function () {
        if (!currentRoom) return;
        window.AR.objectView.openRoomDetailPanel(currentRoom, currentSessionId);
      });
    }
  }

  function hideRoomOverlay() {
    var overlay = document.getElementById('room-overlay');
    overlay.classList.add('hidden');
    currentRoom      = null;
    currentSessionId = null;
  }

  // XSS-Schutz: wandelt gefährliche HTML-Zeichen in harmlose Entities um.
  function esc(str) {
    return String(str)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  window.AR = window.AR || {};
  window.AR.arOverlay = {
    initCanvas:          initCanvas,
    clearCanvas:         clearCanvas,
    drawBoundingBox:     drawBoundingBox,
    drawQrOutline:       drawQrOutline,
    upsertObjectOverlay: upsertObjectOverlay,
    removeStaleOverlays: removeStaleOverlays,
    clearAllOverlays:    clearAllOverlays,
    getOverlayCount:     getOverlayCount,
    updateRoomOverlay:   updateRoomOverlay,
    hideRoomOverlay:     hideRoomOverlay,
  };
})();
