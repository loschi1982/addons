// onnx-detector.js – ONNX Runtime Web, Inferenz im Browser.
// Kein import/export – schreibt auf window.AR.onnx.
//
// Ablauf pro Erkennung:
//   1. Videobild per Letterbox (Seitenverhältnis erhalten) auf 640×640 bringen
//   2. Inferenz – möglichst in einem Worker, damit Kamera und QR-Scan
//      nicht stocken
//   3. Rohausgabe parsen, Non-Maximum-Suppression, Rückrechnung in Videopixel
//
// Alle zurückgegebenen Boxen liegen in VIDEOPIXELN. Die Umrechnung auf den
// Bildschirm macht window.AR.camera.videoBoxToScreen – nur dort ist bekannt,
// wie das Video per object-fit dargestellt wird.

(function () {
  'use strict';

  var session         = null;
  var loadedModelPath = null;

  var INPUT_W        = 640;
  var INPUT_H        = 640;
  var CONF_THRESHOLD = 0.45;
  var IOU_THRESHOLD  = 0.45;
  var MAX_DETECTIONS = 40;

  // Graufüllung der Letterbox-Ränder. 114 ist der Wert, mit dem YOLO
  // trainiert wird – ein anderer Randton verschiebt die Statistik des Bildes.
  var PAD_VALUE = 114;

  // Wiederverwendetes Canvas für die Vorverarbeitung. Früher wurde pro Frame
  // ein neues Element erzeugt, was den Garbage Collector unnötig belastet hat.
  var preCanvas = null;
  var preCtx    = null;

  // Wiederverwendeter Eingabepuffer – 3 × 640 × 640 Floats sind 4,9 MB,
  // die nicht bei jeder Erkennung neu alloziert werden sollten.
  var inputData = new Float32Array(3 * INPUT_W * INPUT_H);

  // Verhindert überlappende Inferenzen. Dauert ein Durchlauf länger als das
  // Erkennungsintervall, startete früher ein zweiter session.run() auf
  // derselben Session – das bringt keinen Gewinn und kann ORT durcheinander
  // bringen.
  var inFlight = false;

  // Diagnose für das Debug-Overlay
  var stats = {
    lastInferenceMs: 0,
    lastTotalMs:     0,
    candidates:      0,
    afterNms:        0,
    inputName:       '',
    outputDims:      '',
    layout:          '',
    backend:         '',
  };

  // ----------------------------------------------------------------
  // Laufzeit-Konfiguration
  // ----------------------------------------------------------------

  var runtimeConfigured = false;
  var useProxy          = false;

  // Konfiguriert ORT einmalig vor der ersten Session.
  // proxy = true verlagert die WASM-Inferenz in einen Worker: der Hauptthread
  // bleibt frei, Kamerabild und QR-Scan laufen dadurch flüssig weiter.
  // Threads brauchen SharedArrayBuffer, das ohne Cross-Origin-Isolation
  // (COOP/COEP-Header) nicht verfügbar ist – deshalb die Abfrage.
  function configureRuntime(wantProxy) {
    if (typeof ort === 'undefined' || !ort.env || !ort.env.wasm) return;

    var threadsPossible =
      typeof SharedArrayBuffer !== 'undefined' && self.crossOriginIsolated === true;

    ort.env.wasm.numThreads = threadsPossible
      ? Math.min(4, Math.max(1, navigator.hardwareConcurrency || 1))
      : 1;

    ort.env.wasm.simd  = true;
    ort.env.wasm.proxy = !!wantProxy;

    useProxy          = !!wantProxy;
    runtimeConfigured = true;

    stats.backend = 'wasm' +
      (ort.env.wasm.proxy ? ' (Worker)' : ' (Hauptthread)') +
      ', ' + ort.env.wasm.numThreads + ' Thread(s)';
  }

  // ----------------------------------------------------------------
  // Modell laden
  // ----------------------------------------------------------------

  async function loadModel(modelPath) {
    if (!modelPath || modelPath === loadedModelPath) return;
    if (session) { try { await session.release(); } catch (e) {} session = null; }
    loadedModelPath = null;

    if (!runtimeConfigured) configureRuntime(true);

    // Erst mit Worker versuchen. Schlägt das fehl – etwa weil eine
    // Content-Security-Policy den Blob-Worker blockt – nochmal ohne Worker,
    // damit die Erkennung nicht komplett ausfällt.
    var created = await createSession(modelPath);
    if (!created && useProxy) {
      console.warn('[ONNX] Worker-Inferenz nicht möglich – Rückfall auf Hauptthread');
      configureRuntime(false);
      created = await createSession(modelPath);
    }

    if (created) {
      loadedModelPath = modelPath;
      console.log('[ONNX] Modell geladen:', modelPath, '–', stats.backend);
    }
  }

  async function createSession(modelPath) {
    try {
      session = await ort.InferenceSession.create(modelPath, {
        executionProviders: ['wasm'],
        graphOptimizationLevel: 'all',
      });
      stats.inputName = session.inputNames[0] || '';
      return true;
    } catch (e) {
      console.error('[ONNX] Laden fehlgeschlagen:', e);
      session = null;
      return false;
    }
  }

  function isModelLoaded() { return session !== null; }

  async function unloadModel() {
    if (session) { try { await session.release(); } catch (e) {} session = null; loadedModelPath = null; }
  }

  // ----------------------------------------------------------------
  // Erkennung
  // ----------------------------------------------------------------

  async function detect(videoEl) {
    if (!session || inFlight) return null;
    if (videoEl.readyState < videoEl.HAVE_ENOUGH_DATA) return null;

    var vw = videoEl.videoWidth  || 0;
    var vh = videoEl.videoHeight || 0;
    if (!vw || !vh) return null;

    inFlight = true;
    var tStart = performance.now();

    try {
      var lb     = preprocessFrame(videoEl, vw, vh);
      var tensor = new ort.Tensor('float32', inputData, [1, 3, INPUT_H, INPUT_W]);

      var feeds = {};
      feeds[session.inputNames[0]] = tensor;

      var tInfer = performance.now();
      var output = await session.run(feeds);
      stats.lastInferenceMs = performance.now() - tInfer;

      var result = parseOutput(output, lb);
      stats.lastTotalMs = performance.now() - tStart;
      return result;
    } catch (e) {
      console.error('[ONNX] Inferenz-Fehler:', e);
      return null;
    } finally {
      inFlight = false;
    }
  }

  // Skaliert das Videobild unter Beibehaltung des Seitenverhältnisses auf
  // 640×640 und füllt die entstehenden Ränder grau (Letterbox).
  //
  // Früher wurde das Bild einfach auf 640×640 gequetscht. Das Modell sah
  // dadurch verzerrte Objekte, wie sie im Training nie vorkamen – das kostet
  // Treffergenauigkeit, besonders bei hohen oder breiten Objekten.
  //
  // Rückgabe: Faktor und Ränder, um die Boxen zurückzurechnen.
  function preprocessFrame(videoEl, vw, vh) {
    if (!preCanvas) {
      preCanvas = document.createElement('canvas');
      preCanvas.width  = INPUT_W;
      preCanvas.height = INPUT_H;
      preCtx = preCanvas.getContext('2d', { willReadFrequently: true });
    }

    var ratio = Math.min(INPUT_W / vw, INPUT_H / vh);
    var newW  = Math.round(vw * ratio);
    var newH  = Math.round(vh * ratio);
    var padX  = Math.floor((INPUT_W - newW) / 2);
    var padY  = Math.floor((INPUT_H - newH) / 2);

    preCtx.fillStyle = 'rgb(' + PAD_VALUE + ',' + PAD_VALUE + ',' + PAD_VALUE + ')';
    preCtx.fillRect(0, 0, INPUT_W, INPUT_H);
    preCtx.drawImage(videoEl, 0, 0, vw, vh, padX, padY, newW, newH);

    var imgData = preCtx.getImageData(0, 0, INPUT_W, INPUT_H).data;
    var plane   = INPUT_W * INPUT_H;
    for (var i = 0; i < plane; i++) {
      inputData[i]             = imgData[i * 4]     / 255;
      inputData[i + plane]     = imgData[i * 4 + 1] / 255;
      inputData[i + 2 * plane] = imgData[i * 4 + 2] / 255;
    }

    return { ratio: ratio, padX: padX, padY: padY, videoWidth: vw, videoHeight: vh };
  }

  // Liest die Rohausgabe und liefert Boxen in Videopixeln.
  //
  // YOLO-Exporte kommen in zwei Anordnungen vor:
  //   [1, 4+Klassen, Boxen]  – kanalweise (Standard bei YOLOv8)
  //   [1, Boxen, 4+Klassen]  – boxweise (manche Exportwege, z.B. mit NMS-Plugin)
  // Welche vorliegt, lässt sich an den Größen ablesen: die Boxanzahl ist um
  // Größenordnungen höher als 4+Klassen. Früher war nur die erste Variante
  // fest verdrahtet – ein transponierter Export lieferte stillschweigend Unsinn.
  function parseOutput(output, lb) {
    var raw  = output[Object.keys(output)[0]];
    var data = raw.data;
    var dims = raw.dims;

    stats.outputDims = '[' + Array.prototype.join.call(dims, ',') + ']';

    if (!dims || dims.length < 3) {
      stats.candidates = 0; stats.afterNms = 0; stats.layout = 'unbekannt';
      return [];
    }

    var a = dims[1];
    var b = dims[2];

    var channelFirst = a <= b;   // [1, 4+nc, N]
    var numBoxes     = channelFirst ? b : a;
    var numChannels  = channelFirst ? a : b;
    var numClasses   = numChannels - 4;

    stats.layout = channelFirst ? '[1,4+nc,N]' : '[1,N,4+nc]';

    if (numClasses < 1) {
      stats.candidates = 0; stats.afterNms = 0;
      return [];
    }

    // Zugriff auf einen Kanal einer Box, unabhängig von der Anordnung
    function at(channel, boxIdx) {
      return channelFirst
        ? data[channel * numBoxes + boxIdx]
        : data[boxIdx * numChannels + channel];
    }

    var candidates = [];
    for (var i = 0; i < numBoxes; i++) {
      var bestClass = -1, bestConf = 0;
      for (var c = 0; c < numClasses; c++) {
        var conf = at(4 + c, i);
        if (conf > bestConf) { bestConf = conf; bestClass = c; }
      }
      if (bestConf < CONF_THRESHOLD || bestClass < 0) continue;

      // Modellkoordinaten (0..640, inkl. Letterbox-Rand) → Videopixel
      var cx = at(0, i), cy = at(1, i), bw = at(2, i), bh = at(3, i);
      var x  = (cx - bw / 2 - lb.padX) / lb.ratio;
      var y  = (cy - bh / 2 - lb.padY) / lb.ratio;
      var w  = bw / lb.ratio;
      var h  = bh / lb.ratio;

      // Auf das Videobild begrenzen – Boxen können über den Rand ragen
      var x2 = Math.min(lb.videoWidth,  x + w);
      var y2 = Math.min(lb.videoHeight, y + h);
      x = Math.max(0, x);
      y = Math.max(0, y);
      if (x2 - x < 1 || y2 - y < 1) continue;

      candidates.push({
        classId:    bestClass,
        confidence: bestConf,
        box:        { x: x, y: y, w: x2 - x, h: y2 - y },
      });
    }

    stats.candidates = candidates.length;
    var kept = nms(candidates, IOU_THRESHOLD);
    stats.afterNms = kept.length;
    return kept;
  }

  // Non-Maximum-Suppression: YOLO liefert für ein Objekt viele überlappende
  // Kandidaten. Ohne diesen Schritt wurden alle gezeichnet – sichtbar als
  // Bündel übereinanderliegender Rechtecke, und das Overlay sprang innerhalb
  // eines Frames mehrfach auf eine andere Box.
  // Klassenweise: zwei verschiedene Objekte dürfen sich überlappen.
  function nms(candidates, iouThr) {
    candidates.sort(function (p, q) { return q.confidence - p.confidence; });

    var keep = [];
    for (var i = 0; i < candidates.length && keep.length < MAX_DETECTIONS; i++) {
      var cand = candidates[i];
      var suppressed = false;
      for (var j = 0; j < keep.length; j++) {
        if (keep[j].classId !== cand.classId) continue;
        if (iou(keep[j].box, cand.box) > iouThr) { suppressed = true; break; }
      }
      if (!suppressed) keep.push(cand);
    }
    return keep;
  }

  function iou(p, q) {
    var x1 = Math.max(p.x, q.x);
    var y1 = Math.max(p.y, q.y);
    var x2 = Math.min(p.x + p.w, q.x + q.w);
    var y2 = Math.min(p.y + p.h, q.y + q.h);
    var iw = Math.max(0, x2 - x1);
    var ih = Math.max(0, y2 - y1);
    var inter = iw * ih;
    var union = p.w * p.h + q.w * q.h - inter;
    return union <= 0 ? 0 : inter / union;
  }

  function getStats() { return stats; }
  function isBusy()   { return inFlight; }

  window.AR = window.AR || {};
  window.AR.onnx = {
    loadModel:     loadModel,
    isModelLoaded: isModelLoaded,
    unloadModel:   unloadModel,
    detect:        detect,
    getStats:      getStats,
    isBusy:        isBusy,
  };
})();
