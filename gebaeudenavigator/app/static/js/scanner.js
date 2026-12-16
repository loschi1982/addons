// scanner.js – QR-Etiketten mit der Kamera lesen.
// Erst BarcodeDetector (Android/Chrome, schnell), sonst jsQR (lokal mitgeliefert).
// Rückfall ohne Live-Kamera: Foto aufnehmen und das Standbild dekodieren.

import { el, $, setze } from './dom.js';
import { statisch } from './api.js';

const KENNUNG = /^[A-Z0-9][A-Z0-9\-_./+]{0,39}$/;

// Kennung aus QR-Inhalt: Link mit ?b=… oder blanke Kennung
export function kennungAusText(text) {
  const t = (text || '').trim();
  try {
    const u = new URL(t);
    const b = u.searchParams.get('b');
    if (b) return b.trim().toUpperCase();
  } catch (_) { /* kein Link */ }
  const k = t.toUpperCase();
  return KENNUNG.test(k) ? k : null;
}

let jsqrLaden = null;
function ladeJsQR() {
  if (window.jsQR) return Promise.resolve(window.jsQR);
  if (!jsqrLaden) {
    jsqrLaden = new Promise((ok, nein) => {
      const s = document.createElement('script');
      s.src = `${statisch}/vendor/jsqr/jsQR.js`;
      s.onload = () => ok(window.jsQR);
      s.onerror = () => nein(new Error('QR-Leser konnte nicht geladen werden.'));
      document.head.append(s);
    });
  }
  return jsqrLaden;
}

async function erkenneQuelle(quelle, canvas) {
  if ('BarcodeDetector' in window) {
    try {
      const det = new window.BarcodeDetector({ formats: ['qr_code'] });
      const codes = await det.detect(quelle);
      if (codes.length) return codes[0].rawValue;
      return null;
    } catch (_) { /* weiter mit jsQR */ }
  }
  const jsQR = await ladeJsQR();
  const w = quelle.videoWidth || quelle.width, h = quelle.videoHeight || quelle.height;
  if (!w || !h) return null;
  const f = Math.min(1, 1024 / Math.max(w, h));
  canvas.width = Math.round(w * f); canvas.height = Math.round(h * f);
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  ctx.drawImage(quelle, 0, 0, canvas.width, canvas.height);
  const bild = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const code = jsQR(bild.data, bild.width, bild.height, { inversionAttempts: 'attemptBoth' });
  return code ? code.data : null;
}

export function oeffneScanner(beiTreffer) {
  const vb = $('#vollbild');
  const video = el('video', { playsinline: true, muted: true, autoplay: true });
  const canvas = el('canvas', { hidden: true });
  const text = el('div', { class: 'text', text: 'QR-Etikett in den Rahmen halten …' });
  const fotoEingabe = el('input', { type: 'file', accept: 'image/*', capture: 'environment', hidden: true });
  let strom = null, aktiv = true;

  const schliessen = () => {
    aktiv = false;
    if (strom) strom.getTracks().forEach((t) => t.stop());
    vb.hidden = true;
    vb.replaceChildren();
  };
  const treffer = (inhalt) => {
    const k = kennungAusText(inhalt);
    if (!k) { text.textContent = `Kein Gebäudenavigator-Etikett: ${inhalt.slice(0, 60)}`; return false; }
    schliessen();
    beiTreffer(k);
    return true;
  };

  fotoEingabe.addEventListener('change', async () => {
    const datei = fotoEingabe.files[0];
    if (!datei) return;
    try {
      const bild = await createImageBitmap(datei);
      const inhalt = await erkenneQuelle(bild, canvas);
      if (!inhalt || !treffer(inhalt)) text.textContent = 'Auf dem Foto wurde kein QR-Code erkannt.';
    } catch (e) { text.textContent = `Foto nicht lesbar: ${e.message}`; }
  });

  setze(vb,
    el('div', { class: 'vb-kopf' },
      el('h2', { text: 'Etikett scannen' }),
      el('button', { class: 'knopf', type: 'button', onclick: () => fotoEingabe.click() }, 'Foto statt Kamera'),
      el('button', { class: 'icon klein', type: 'button', 'aria-label': 'Schließen', onclick: schliessen }, '✕')),
    el('div', { class: 'scanner' }, video, el('div', { class: 'rahmen' }), text),
    canvas, fotoEingabe);
  vb.hidden = false;

  (async () => {
    try {
      strom = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false,
      });
      if (!aktiv) { strom.getTracks().forEach((t) => t.stop()); return; }
      video.srcObject = strom;
      await video.play();
    } catch (e) {
      text.textContent = `Kamera nicht verfügbar (${e.name || e.message}). Bitte „Foto statt Kamera“ nutzen.`;
      return;
    }
    const schleife = async () => {
      if (!aktiv) return;
      try {
        if (video.readyState >= 2) {
          const inhalt = await erkenneQuelle(video, canvas);
          if (inhalt && treffer(inhalt)) return;
        }
      } catch (e) { text.textContent = e.message; }
      setTimeout(schleife, 250);
    };
    schleife();
  })();
}

// Für die Diagnose-Seite
export async function kameraTest() {
  const strom = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: 'environment' } } });
  const spur = strom.getVideoTracks()[0];
  const info = spur.getSettings ? spur.getSettings() : {};
  strom.getTracks().forEach((t) => t.stop());
  return `${spur.label || 'Kamera'} ${info.width || '?'}×${info.height || '?'}`;
}
