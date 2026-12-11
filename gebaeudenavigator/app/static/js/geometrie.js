// geometrie.js – Ansichtsdatei (GNV1) laden und entpacken.
//
// Format siehe app/cad/geometrie_format.py:
//   "GNV1" | u32 Header-Länge | Header-JSON | float32 Segmente*4 | float32 Dreiecke*6
//   | float32 Höhen*2 (nur Leitungsgruppen mit z0; m über Fußboden, NaN = keine)
// Die Datei kommt gzip-komprimiert (der Supervisor entfernt Content-Encoding,
// daher entpacken wir selbst per DecompressionStream).

import { url } from './api.js';

const cache = new Map();

export function ladeAnsicht(planId, hash) {
  const schluessel = `${planId}/${hash}`;
  if (!cache.has(schluessel)) {
    cache.set(schluessel, lade(planId, hash).catch((e) => { cache.delete(schluessel); throw e; }));
  }
  return cache.get(schluessel);
}

async function lade(planId, hash) {
  const r = await fetch(url(`/api/plaene/${planId}/ansicht/${hash}`), { credentials: 'same-origin' });
  if (!r.ok) throw new Error(`Plan konnte nicht geladen werden (${r.status}).`);
  let puffer = await r.arrayBuffer();
  const kopf = new Uint8Array(puffer, 0, 2);
  if (kopf[0] === 0x1f && kopf[1] === 0x8b) {
    if (!('DecompressionStream' in window)) {
      throw new Error('Dieser Browser ist zu alt (DecompressionStream fehlt). Bitte aktualisieren.');
    }
    const strom = new Blob([puffer]).stream().pipeThrough(new DecompressionStream('gzip'));
    puffer = await new Response(strom).arrayBuffer();
  }
  return lies(puffer);
}

export function lies(puffer) {
  const magie = new TextDecoder().decode(new Uint8Array(puffer, 0, 4));
  if (magie !== 'GNV1') throw new Error('Unbekanntes Plan-Format.');
  const n = new DataView(puffer).getUint32(4, true);
  const header = JSON.parse(new TextDecoder().decode(new Uint8Array(puffer, 8, n)));
  const start = 8 + n;
  const seg = new Float32Array(puffer, start, header.segmente * 4);
  const tri = new Float32Array(puffer, start + header.segmente * 16, header.dreiecke * 6);
  const z = new Float32Array(puffer, start + header.segmente * 16 + header.dreiecke * 24, (header.hoehen || 0) * 2);
  return { header, seg, tri, z };
}
