// huelle.js – Außenhaut eines Gebäudes im Browser: Dachfläche als Dreiecksnetz mit schneller Höhenabfrage
// (Raster-Index), Fassadenelemente. Die Geometrie baut der Viewer (setzeHuelle), die Daten kommen von /api/huelle.
//
// Höhen relativ wie die Geschosshöhen (hoehe_m). Geschosse mit `auf_dach` legen ihre Plan-Ebenen, Geräte und
// Bauteile auf diese Fläche: Höhe = dach(x, y) statt Geschosshöhe.

const ZELLE = 4;   // m – Rasterweite des Index
const RAND_ZUSCHNITT = 3;   // m – so weit darf ein Grundriss über die Dachkante hinausragen (Zuschnitt)
const ZELLE_MASKE = 0.5;    // m – Rasterweite der Zuschnitt-Maske

export class Huelle {
  constructor(daten) {
    this.daten = daten;
    this.stand = daten.stand;
    const v = [...daten.kante.map((p) => [p[0], p[1], p[2]]), ...daten.punkte.map((p) => [p.x, p.y, p.z])];
    this.punkte = v;
    this.dreiecke = daten.dreiecke || [];
    this.elemente = daten.elemente || [];
    this.zMin = Math.min(...v.map((p) => p[2]));
    const zs = v.map((p) => p[2]).sort((a, b) => a - b);
    this.zMitte = zs.length ? zs[Math.floor(zs.length / 2)] : 0;   // Median – Blickhöhe der Kamera
    this.unten = Number.isFinite(daten.unten) ? daten.unten : null;
    // Raster: je Zelle die Dreiecke, deren Rahmen sie berührt
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const [x, y] of v) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }
    this.rahmen = [x0, y0, x1, y1];
    this.nx = Math.max(1, Math.ceil((x1 - x0) / ZELLE));
    this.ny = Math.max(1, Math.ceil((y1 - y0) / ZELLE));
    this.zellen = new Map();
    this.dreiecke.forEach((t, i) => {
      const xs = t.map((k) => v[k][0]), ys = t.map((k) => v[k][1]);
      const [ia, ib] = [this._ix(Math.min(...xs)), this._ix(Math.max(...xs))];
      const [ja, jb] = [this._iy(Math.min(...ys)), this._iy(Math.max(...ys))];
      for (let a = ia; a <= ib; a++) {
        for (let b = ja; b <= jb; b++) {
          const k = b * this.nx + a;
          if (!this.zellen.has(k)) this.zellen.set(k, []);
          this.zellen.get(k).push(i);
        }
      }
    });
  }

  _ix(x) { return Math.min(this.nx - 1, Math.max(0, Math.floor((x - this.rahmen[0]) / ZELLE))); }
  _iy(y) { return Math.min(this.ny - 1, Math.max(0, Math.floor((y - this.rahmen[1]) / ZELLE))); }

  // Höhe der Dachfläche an (x, y) oder null (außerhalb)
  hoehe(x, y) {
    if (x < this.rahmen[0] || x > this.rahmen[2] || y < this.rahmen[1] || y > this.rahmen[3]) return null;
    const liste = this.zellen.get(this._iy(y) * this.nx + this._ix(x));
    if (!liste) return null;
    const v = this.punkte;
    for (const i of liste) {
      const [a, b, c] = this.dreiecke[i];
      const [x1, y1, z1] = v[a], [x2, y2, z2] = v[b], [x3, y3, z3] = v[c];
      const d = (y2 - y3) * (x1 - x3) + (x3 - x2) * (y1 - y3);
      if (Math.abs(d) < 1e-12) continue;
      const l1 = ((y2 - y3) * (x - x3) + (x3 - x2) * (y - y3)) / d;
      const l2 = ((y3 - y1) * (x - x3) + (x1 - x3) * (y - y3)) / d;
      const l3 = 1 - l1 - l2;
      if (l1 >= -1e-9 && l2 >= -1e-9 && l3 >= -1e-9) return l1 * z1 + l2 * z2 + l3 * z3;
    }
    return null;
  }

  // Höhe auf dem Dach, außerhalb die nächste Kantenhöhe (Plan-Linien knapp neben der Attika)
  hoeheOderRand(x, y) {
    const h = this.hoehe(x, y);
    if (h !== null) return h;
    let best = null, bestD = Infinity;
    for (const [px, py, pz] of this.daten.kante) {
      const d = (px - x) ** 2 + (py - y) ** 2;
      if (d < bestD) { bestD = d; best = pz; }
    }
    return bestD < 15 * 15 ? best : null;
  }

  // Liegt (x, y) in der Draufsicht innerhalb der Dachkante oder höchstens RAND_ZUSCHNITT daneben?
  // (Zuschnitt der Grundrisse: Detailschnitte und Legenden neben dem Plan fallen weg)
  innen(x, y) {
    const m = this._maske || (this._maske = this._baueMaske());
    const i = Math.floor((x - m.x0) / ZELLE_MASKE), j = Math.floor((y - m.y0) / ZELLE_MASKE);
    return i >= 0 && j >= 0 && i < m.nx && j < m.ny && m.feld[j * m.nx + i] === 1;
  }

  // Rahmen der Zuschnitt-Maske [x0, y0, x1, y1]
  zuschnittRahmen() {
    const m = this._maske || (this._maske = this._baueMaske());
    return [m.x0, m.y0, m.x0 + m.nx * ZELLE_MASKE, m.y0 + m.ny * ZELLE_MASKE];
  }

  _baueMaske() {
    const k = this.daten.kante, r = RAND_ZUSCHNITT, Z = ZELLE_MASKE;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const [x, y] of k) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }
    x0 -= r; y0 -= r; x1 += r; y1 += r;
    const nx = Math.ceil((x1 - x0) / Z), ny = Math.ceil((y1 - y0) / Z);
    const feld = new Uint8Array(nx * ny);
    // innen: zeilenweise Schnittpunkte mit der Kante (gerade-ungerade), Zellmitte zählt
    for (let j = 0; j < ny; j++) {
      const y = y0 + (j + 0.5) * Z;
      const xs = [];
      for (let a = 0; a < k.length; a++) {
        const p = k[a], q = k[(a + 1) % k.length];
        if ((p[1] > y) !== (q[1] > y)) xs.push(p[0] + ((y - p[1]) * (q[0] - p[0])) / (q[1] - p[1]));
      }
      xs.sort((a, b) => a - b);
      for (let s = 0; s + 1 < xs.length; s += 2) {
        const ia = Math.max(0, Math.ceil((xs[s] - x0) / Z - 0.5)), ib = Math.min(nx - 1, Math.floor((xs[s + 1] - x0) / Z - 0.5));
        for (let i = ia; i <= ib; i++) feld[j * nx + i] = 1;
      }
    }
    // Rand: Zellen, deren Mitte höchstens r von einer Kantenstrecke entfernt ist
    for (let a = 0; a < k.length; a++) {
      const [px, py] = k[a], [qx, qy] = k[(a + 1) % k.length];
      const dx = qx - px, dy = qy - py, l2 = dx * dx + dy * dy || 1;
      const ia = Math.max(0, Math.floor((Math.min(px, qx) - r - x0) / Z)), ib = Math.min(nx - 1, Math.floor((Math.max(px, qx) + r - x0) / Z));
      const ja = Math.max(0, Math.floor((Math.min(py, qy) - r - y0) / Z)), jb = Math.min(ny - 1, Math.floor((Math.max(py, qy) + r - y0) / Z));
      for (let j = ja; j <= jb; j++) {
        const cy = y0 + (j + 0.5) * Z;
        for (let i = ia; i <= ib; i++) {
          const cx = x0 + (i + 0.5) * Z;
          const t = Math.max(0, Math.min(1, ((cx - px) * dx + (cy - py) * dy) / l2));
          if ((cx - px - t * dx) ** 2 + (cy - py - t * dy) ** 2 <= r * r) feld[j * nx + i] = 1;
        }
      }
    }
    return { x0, y0, nx, ny, feld };
  }

  // Mitte eines Fassadenelements, ein Stück nach innen versetzt (dort steht das Bauteil)
  elementMitte(e, innen = 0.3) {
    const mx = (e.x0 + e.x1) / 2, my = (e.y0 + e.y1) / 2;
    const [rx0, ry0, rx1, ry1] = this.rahmen;
    const cx = (rx0 + rx1) / 2, cy = (ry0 + ry1) / 2;
    let nx = -(e.y1 - e.y0), ny = e.x1 - e.x0;
    const l = Math.hypot(nx, ny) || 1;
    nx /= l; ny /= l;
    if (nx * (cx - mx) + ny * (cy - my) < 0) { nx = -nx; ny = -ny; }
    return { x: mx + nx * innen, y: my + ny * innen, z: (e.z0 + e.z1) / 2 };
  }
}
