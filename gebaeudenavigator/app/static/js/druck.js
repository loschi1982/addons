// druck.js – Etikettenseite: Druckknopf (Inline-Skripte sind per CSP verboten).
document.getElementById('drucken')?.addEventListener('click', () => window.print());
