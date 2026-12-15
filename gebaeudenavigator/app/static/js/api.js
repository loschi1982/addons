// api.js – Zugriff auf die interne API (ingress-tauglich über apiBase).

const K = window.__GN__ || { apiBase: '', version: '0', statisch: 'static' };
export const apiBase = K.apiBase || '';
export const version = K.version;
export const statisch = K.statisch;

export function url(pfad) {
  return apiBase + pfad;
}

function meldung(daten, status) {
  if (daten && typeof daten === 'object') {
    if (typeof daten.detail === 'string') return daten.detail;
    if (Array.isArray(daten.detail)) {
      return daten.detail.map((d) => `${(d.loc || []).slice(-1)[0] || ''}: ${d.msg}`).join('; ');
    }
  }
  if (status === 401 || status === 403) return 'Keine Berechtigung.';
  if (status === 413) return 'Datei ist zu groß.';
  return `Fehler ${status}`;
}

export async function api(pfad, { methode = 'GET', json, form, signal } = {}) {
  const opt = { method: methode, headers: {}, credentials: 'same-origin', signal };
  if (json !== undefined) {
    opt.headers['Content-Type'] = 'application/json';
    opt.body = JSON.stringify(json);
  } else if (form) {
    opt.body = form;
  }
  const r = await fetch(url(pfad), opt);
  const typ = r.headers.get('content-type') || '';
  const daten = typ.includes('application/json') ? await r.json() : await r.text();
  if (!r.ok) {
    const f = new Error(meldung(daten, r.status));
    f.status = r.status;
    f.daten = daten;
    throw f;
  }
  return daten;
}

export const get = (p) => api(p);
export const post = (p, json) => api(p, { methode: 'POST', json });
export const patch = (p, json) => api(p, { methode: 'PATCH', json });
export const put = (p, json) => api(p, { methode: 'PUT', json });
export const del = (p) => api(p, { methode: 'DELETE' });

export function qs(obj) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(obj)) if (v !== undefined && v !== null && v !== '') p.set(k, v);
  const s = p.toString();
  return s ? '?' + s : '';
}
