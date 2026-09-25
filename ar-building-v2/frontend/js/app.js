// app.js – Einstiegspunkt. Koordiniert alle Module über window.AR.*.
//
// Zeichnen: Dieses Modul ist der einzige Taktgeber für #ar-canvas. Pro Frame
// wird genau einmal gelöscht und dann alles neu gezeichnet – QR-Markierungen
// und Objektboxen. Der QR-Scanner und der Detektor liefern nur Daten, kein
// Modul zeichnet mehr selbst.
//
// Einheiten: Detektor und QR-Scanner liefern VIDEOPIXEL. Erst hier werden sie
// über window.AR.camera in Bildschirmkoordinaten umgerechnet – dort ist die
// object-fit-Darstellung des Videos bekannt.

(function () {
  'use strict';

  var appEl       = document.getElementById('app');
  var cameraVideo = document.getElementById('camera-video');
  var arCanvas    = document.getElementById('ar-canvas');

  // Erkennung: Mindestabstand zwischen zwei Inferenzen.
  // Der Renderer läuft unabhängig davon mit voller Bildrate weiter.
  var DETECT_INTERVAL = 200;
  var lastDetectStart = 0;

  // ONNX-Cache: objectId → { obj, target, shown, confidence, lastSeen }
  // target = zuletzt erkannte Box, shown = geglättete Box die gezeichnet wird
  var detectedObjects = {};
  var OVERLAY_TIMEOUT = 800;

  // Glättung: Anteil, um den sich die gezeichnete Box pro Frame dem Zielwert
  // annähert. Ohne das springt sie nur alle DETECT_INTERVAL ms und zittert.
  var SMOOTH_FACTOR = 0.35;

  // Raumwechsel erkennen, um alte Erkennungen zu verwerfen
  var lastRoomId = null;

  // Diagnose
  var lastMatched = 0;

  // Nach einem Abmelden und erneuten Anmelden läuft startApp ein zweites Mal.
  // Ohne diese Merker würde dann ein weiterer Renderloop gestartet (doppeltes
  // Löschen und Zeichnen pro Frame) und ein weiterer Resize-Listener angehängt.
  var loopRunning     = false;
  var listenersBound  = false;

  // QR-Overlays: marker_id → { el, obj, timer }
  // Mehrere gleichzeitig möglich – jedes hat sein eigenes DOM-Element und Timer
  var qrOverlays = {};

  // Marker-Cache: marker_id → { type: 'room'|'object', data: obj }
  // Verhindert wiederholte API-Calls für denselben Marker
  var markerCache = {};

  // ----------------------------------------------------------------
  // SSL-Hinweis
  // ----------------------------------------------------------------

  function showSslNoticeIfNeeded() {
    if (sessionStorage.getItem('ar_ssl_ok')) return;
    var notice = document.getElementById('ssl-notice');
    notice.classList.remove('hidden');
    document.getElementById('ssl-notice-ok').addEventListener('click', function () {
      sessionStorage.setItem('ar_ssl_ok', '1');
      notice.classList.add('hidden');
    });
  }

  // ----------------------------------------------------------------
  // App starten
  // ----------------------------------------------------------------

  async function startApp(role) {
    appEl.classList.remove('hidden');
    window.AR.arOverlay.initCanvas(arCanvas);
    window.AR.stats.startTracking(role);

    arCanvas.style.pointerEvents = 'none';
    document.getElementById('object-overlays').style.pointerEvents = 'none';

    // Raum-Overlay explizit klickbar machen – Inline-Style hat höhere Priorität
    // als CSS-Klassen und stellt sicher dass kein überlagerndes Element Klicks blockt.
    document.getElementById('room-overlay').style.pointerEvents = 'auto';

    try {
      await window.AR.camera.startCamera(cameraVideo);
    } catch (e) {
      alert('Kamerazugriff verweigert. Bitte Erlaubnis in den Browser-Einstellungen erteilen.');
      return;
    }

    // Video und Canvas registrieren, damit auch Module ohne eigene
    // DOM-Referenzen (z.B. room-view.js) umrechnen können.
    window.AR.camera.bindView(cameraVideo, arCanvas);
    window.AR.camera.resizeCanvas(cameraVideo, arCanvas);

    if (!listenersBound) {
      listenersBound = true;
      window.addEventListener('resize', onViewChange);
      window.addEventListener('orientationchange', onViewChange);
      // Nach einer Drehung liefert das Videoelement neue Maße erst verzögert
      cameraVideo.addEventListener('loadedmetadata', onViewChange);
    }

    window.AR.qr.resetCooldown();
    window.AR.qr.startQrScanner(cameraVideo, handleQrResult);

    if (!loopRunning) {
      loopRunning = true;
      requestAnimationFrame(mainLoop);
    }
  }

  function onViewChange() {
    window.AR.camera.resizeCanvas(cameraVideo, arCanvas);
  }

  // ----------------------------------------------------------------
  // QR-Ergebnis verarbeiten
  // ----------------------------------------------------------------

  // box ist in Videopixeln (vom QR-Scanner)
  function handleQrResult(qrValue, box) {
    var sessionId = window.AR.stats.getSessionId();

    if (!qrValue || qrValue.startsWith('login:')) return;

    // Cache-Treffer: kein API-Call nötig
    var cached = markerCache[qrValue];
    if (cached) {
      if (cached.type === 'room')   window.AR.roomView.activateRoom(qrValue, sessionId);
      if (cached.type === 'object') showQrObjectOverlay(qrValue, cached.data, box, sessionId);
      return;
    }

    // Erst als Raum probieren, dann als Objekt
    window.AR.api.getRoomByMarker(qrValue)
      .then(function (room) {
        markerCache[qrValue] = { type: 'room', data: room };
        window.AR.roomView.activateRoom(qrValue, sessionId);
      })
      .catch(function () {
        window.AR.api.getObjectByMarker(qrValue)
          .then(function (obj) {
            markerCache[qrValue] = { type: 'object', data: obj };
            showQrObjectOverlay(qrValue, obj, box, sessionId);
          })
          .catch(function () { console.warn('[App] Kein Raum/Objekt für Marker:', qrValue); });
      });
  }

  // ----------------------------------------------------------------
  // QR-Objekt-Overlays – mehrere gleichzeitig, jedes folgt seinem Code
  // ----------------------------------------------------------------

  function showQrObjectOverlay(markerValue, obj, box, sessionId) {
    var existing = qrOverlays[markerValue];

    if (existing) {
      // Overlay existiert bereits → nur Timer zurücksetzen, Position wird
      // über setPositionCallback auf jedem Frame aktualisiert
      resetOverlayTimer(markerValue);
      return;
    }

    // Neues Overlay erstellen
    var el = document.createElement('div');
    el.className = 'object-overlay';
    el.innerHTML =
      '<div class="object-overlay__name">' + esc(obj.name)             + '</div>' +
      '<div class="object-overlay__desc">' + esc(obj.short_desc || '') + '</div>' +
      '<div class="object-overlay__hint">Tippen für Details</div>';

    document.getElementById('object-overlays').appendChild(el);

    qrOverlays[markerValue] = { el: el, obj: obj, timer: null };

    // Initiale Position
    positionQrOverlay(el, box);

    // QR-Scanner ruft diesen Callback auf jedem Frame auf solange der Code sichtbar ist
    window.AR.qr.setPositionCallback(markerValue, function (newBox) {
      positionQrOverlay(el, newBox);
      resetOverlayTimer(markerValue);
    });

    // Click → Detailansicht
    setTimeout(function () {
      el.addEventListener('click', function (e) {
        e.stopPropagation();
        removeQrObjectOverlay(markerValue);
        window.AR.objectView.openDetailPanel(obj, sessionId);
      });
    }, 0);

    resetOverlayTimer(markerValue);
  }

  // videoBox ist in Videopixeln und wird hier auf den Bildschirm umgerechnet.
  function positionQrOverlay(el, videoBox) {
    if (!el || !videoBox) return;
    var box = window.AR.camera.toScreen(videoBox);

    // Tatsächliche Maße messen statt fester Zahlen – die Kachel wächst
    // mit der Länge von Name und Kurzbeschreibung.
    var w = el.offsetWidth  || 180;
    var h = el.offsetHeight || 80;

    // Rechts neben dem Code, bei Platzmangel links davon
    var left = box.x + box.w + 8;
    if (left + w > window.innerWidth) left = box.x - w - 8;

    left = Math.max(4, Math.min(window.innerWidth  - w - 4, left));
    var top = Math.max(4, Math.min(window.innerHeight - h - 4, box.y));

    el.style.position = 'absolute';
    el.style.left = left + 'px';
    el.style.top  = top  + 'px';
  }

  // 5s kein QR-Frame → Overlay entfernen
  function resetOverlayTimer(markerValue) {
    var entry = qrOverlays[markerValue];
    if (!entry) return;
    if (entry.timer) clearTimeout(entry.timer);
    entry.timer = setTimeout(function () {
      removeQrObjectOverlay(markerValue);
    }, 5000);
  }

  function removeQrObjectOverlay(markerValue) {
    var entry = qrOverlays[markerValue];
    if (!entry) return;
    window.AR.qr.clearPositionCallback(markerValue);
    if (entry.timer) clearTimeout(entry.timer);
    entry.el.remove();
    delete qrOverlays[markerValue];
  }

  function removeAllQrOverlays() {
    Object.keys(qrOverlays).forEach(removeQrObjectOverlay);
  }

  // ----------------------------------------------------------------
  // Haupt-Loop
  // ----------------------------------------------------------------

  function mainLoop(timestamp) {
    requestAnimationFrame(mainLoop);
    window.AR.debug.frame(timestamp);

    // Raumwechsel: Objekte des alten Raums sofort verwerfen, sonst bleiben
    // sie bis zum OVERLAY_TIMEOUT stehen und werden weiter gezeichnet.
    var room   = window.AR.roomView.getCurrentRoom();
    var roomId = room ? room.id : null;
    if (roomId !== lastRoomId) {
      lastRoomId = roomId;
      detectedObjects = {};
      window.AR.arOverlay.clearAllOverlays();
    }

    // Immer zuerst löschen – auch wenn danach abgebrochen wird. Sonst friert
    // das letzte Bild auf dem Canvas ein und scheint durch den transparenten
    // oberen Rand des Detail-Panels hindurch.
    window.AR.arOverlay.clearCanvas();

    if (window.AR.objectView.isDetailOpen()) return;

    var t = window.AR.camera.getTransform();
    if (!t.ok) return;

    // 1. Erkannte QR-Codes markieren. Der Scanner zeichnet nicht selbst,
    //    deshalb bleibt die Markierung jetzt tatsächlich sichtbar.
    var codes = window.AR.qr.getVisibleCodes();
    codes.forEach(function (code) {
      window.AR.arOverlay.drawQrOutline(code.quad.map(function (p) {
        return window.AR.camera.videoPointToScreen(p.x, p.y, t);
      }));
    });

    // 2. Erkennung anstossen – ohne await, damit der Renderer weiterläuft.
    //    isBusy() verhindert überlappende Inferenzen.
    if (window.AR.onnx.isModelLoaded() &&
        timestamp - lastDetectStart >= DETECT_INTERVAL &&
        !window.AR.onnx.isBusy()) {
      lastDetectStart = timestamp;
      runDetection();
    }

    // 3. Objektboxen und Overlays zeichnen
    renderDetections(t);

    // 4. Diagnose
    if (window.AR.debug.isEnabled()) {
      var o = window.AR.onnx.getStats();
      window.AR.debug.setInfo({
        room:         room ? room.name : null,
        classCount:   Object.keys(window.AR.roomView.getClassIdMap()).length,
        matched:      lastMatched,
        afterNms:     o.afterNms,
        qrCount:      codes.length,
        overlayCount: window.AR.arOverlay.getOverlayCount(),
      });
      window.AR.debug.render(false);
    }
  }

  // Führt eine Erkennung durch und aktualisiert die Zielboxen.
  // Läuft nebenläufig zum Renderer – das Ergebnis kommt einige Frames später.
  async function runDetection() {
    // Raum merken: die Erkennung läuft nebenläufig, und der Besucher kann
    // währenddessen einen anderen Raum scannen. Ein spät eintreffendes
    // Ergebnis darf dann keine Objekte des alten Raums mehr eintragen.
    var startedInRoom = window.AR.roomView.getCurrentRoom();
    var startedRoomId = startedInRoom ? startedInRoom.id : null;

    var detections = await window.AR.onnx.detect(cameraVideo);
    if (!detections) return;

    var room      = window.AR.roomView.getCurrentRoom();
    var roomId    = room ? room.id : null;
    if (roomId !== startedRoomId) return;

    var classMap  = window.AR.roomView.getClassIdMap();
    var now       = Date.now();
    var roundSeen = {};
    var matched   = 0;

    // Die Liste ist nach Konfidenz sortiert (aus der NMS). Pro Objekt wird
    // deshalb der erste Treffer genommen – der mit dem höchsten Wert.
    detections.forEach(function (det) {
      var obj = classMap[det.classId];
      if (!obj || roundSeen[obj.id]) return;
      roundSeen[obj.id] = true;
      matched++;

      var entry = detectedObjects[obj.id];
      if (!entry) {
        detectedObjects[obj.id] = {
          obj: obj, target: det.box, shown: det.box,
          confidence: det.confidence, lastSeen: now,
        };
        window.AR.stats.trackObjectDetected(obj.id, room ? room.id : null);
      } else {
        entry.obj        = obj;
        entry.target     = det.box;
        entry.confidence = det.confidence;
        entry.lastSeen   = now;
      }
    });

    lastMatched = matched;
  }

  function renderDetections(t) {
    var now       = Date.now();
    var sessionId = window.AR.stats.getSessionId();
    var activeIds = {};

    Object.keys(detectedObjects).forEach(function (id) {
      var entry = detectedObjects[id];

      if (now - entry.lastSeen > OVERLAY_TIMEOUT) {
        delete detectedObjects[id];
        return;
      }
      entry.shown = smoothBox(entry.shown, entry.target);

      var screenBox = window.AR.camera.videoBoxToScreen(entry.shown, t);

      // Das Kamerabild wird per object-fit:cover beschnitten – ein erkanntes
      // Objekt kann also ausserhalb des sichtbaren Bereichs liegen. Dann darf
      // auch keine Beschriftung erscheinen: sie würde an den Bildschirmrand
      // geklemmt und auf etwas zeigen, das der Besucher nicht sieht.
      // Der Eintrag bleibt erhalten, damit das Overlay beim Zurückschwenken
      // sofort wieder da ist.
      if (!isOnScreen(screenBox)) return;

      activeIds[parseInt(id, 10)] = true;

      window.AR.arOverlay.drawBoundingBox(screenBox, entry.obj.name, entry.confidence);
      window.AR.arOverlay.upsertObjectOverlay(entry.obj, screenBox, function (o) {
        window.AR.objectView.openDetailPanel(o, sessionId);
      });
    });

    window.AR.arOverlay.removeStaleOverlays(activeIds);
  }

  // Überschneidet die Box den sichtbaren Bereich?
  function isOnScreen(box) {
    return box.x + box.w > 0 && box.x < window.innerWidth &&
           box.y + box.h > 0 && box.y < window.innerHeight;
  }

  // Bewegt die gezeichnete Box anteilig auf die zuletzt erkannte zu.
  // Springt das Ziel weiter als eine Boxbreite – etwa weil das Gerät
  // geschwenkt wurde – wird ohne Gleiten übernommen, sonst würde das
  // Rechteck sichtbar über das Bild wandern.
  function smoothBox(shown, target) {
    var jump = Math.abs(target.x - shown.x) + Math.abs(target.y - shown.y);
    if (jump > Math.max(target.w, target.h)) return target;

    var f = SMOOTH_FACTOR;
    return {
      x: shown.x + (target.x - shown.x) * f,
      y: shown.y + (target.y - shown.y) * f,
      w: shown.w + (target.w - shown.w) * f,
      h: shown.h + (target.h - shown.h) * f,
    };
  }

  function esc(str) {
    return String(str)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  // ----------------------------------------------------------------
  // Logout
  // ----------------------------------------------------------------

  document.getElementById('logout-btn').addEventListener('click', function () {
    window.AR.stats.stopTracking();
    window.AR.qr.stopQrScanner();
    window.AR.qr.resetCooldown();
    window.AR.camera.stopCamera();
    window.AR.audio.stopAllAudio();
    window.AR.arOverlay.clearAllOverlays();
    window.AR.arOverlay.clearCanvas();
    window.AR.arOverlay.hideRoomOverlay();
    window.AR.roomView.deactivateRoom();
    window.AR.auth.clearSession();
    removeAllQrOverlays();

    detectedObjects = {};
    lastRoomId      = null;

    appEl.classList.add('hidden');
    window.AR.auth.initLoginScreen(function (role) { startApp(role); });
  });

  // ----------------------------------------------------------------
  // Detail-Panel schließen
  // ----------------------------------------------------------------

  document.getElementById('detail-close').addEventListener('click', function () {
    window.AR.objectView.closeDetailPanel();
  });

  // ----------------------------------------------------------------
  // Init
  // ----------------------------------------------------------------

  showSslNoticeIfNeeded();

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/service-worker.js').catch(function () {});
  }

  if (window.AR.auth.isLoggedIn()) {
    startApp(window.AR.auth.getRole());
  } else {
    window.AR.auth.initLoginScreen(function (role) { startApp(role); });
  }

})();
