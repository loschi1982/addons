// foto.js – Fotos vor dem Upload im Browser verkleinern (Handyfotos haben
// oft 4–12 MB; 2000 px Kantenlänge reichen völlig, um ein Bauteil wiederzufinden).

const MAX_KANTE = 2000;

export async function verkleinereBild(datei) {
  let bild;
  try {
    bild = await createImageBitmap(datei, { imageOrientation: 'from-image' });
  } catch (_) {
    return datei;            // unbekanntes Format: unverändert hochladen (Server prüft)
  }
  const faktor = Math.min(1, MAX_KANTE / Math.max(bild.width, bild.height));
  if (faktor === 1 && datei.type === 'image/jpeg' && datei.size < 1.5e6) return datei;
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(bild.width * faktor);
  canvas.height = Math.round(bild.height * faktor);
  canvas.getContext('2d').drawImage(bild, 0, 0, canvas.width, canvas.height);
  bild.close?.();
  const blob = await new Promise((ok) => canvas.toBlob(ok, 'image/jpeg', 0.85));
  if (!blob) return datei;
  return new File([blob], (datei.name || 'foto').replace(/\.[^.]+$/, '') + '.jpg', { type: 'image/jpeg' });
}
