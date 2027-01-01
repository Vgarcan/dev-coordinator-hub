/* Reuse the project's small line icon set across Pages and Django. */
(() => {
  const glyphs = {
  "coins": '<ellipse cx="9" cy="7" rx="6" ry="3"/><path d="M3 7v5c0 1.7 2.7 3 6 3s6-1.3 6-3V7"/><path d="M15 10.1c3.4 0 6 1.3 6 3s-2.7 3-6 3-6-1.3-6-3v5c0 1.7 2.7 3 6 3s6-1.3 6-3v-5"/>',
  "calendar": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v5m10-5v5M3 11h18m-13 4h5"/>',
  "question": '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.6 2.2c-.8.4-1.1.9-1.1 1.8m0 3v.1"/>',
  "target": '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
  "filter": '<path d="M3 7h3m4 0h11M3 17h11m4 0h3"/><circle cx="8" cy="7" r="2"/><circle cx="16" cy="17" r="2"/>',
  "guide": '<circle cx="12" cy="12" r="9"/><path d="m10 8 6 4-6 4z"/>',
  "layout-dashboard": "<rect x=\"3\" y=\"3\" width=\"8\" height=\"8\" rx=\"1.5\"/><rect x=\"13\" y=\"3\" width=\"8\" height=\"5\" rx=\"1.5\"/><rect x=\"13\" y=\"10\" width=\"8\" height=\"11\" rx=\"1.5\"/><rect x=\"3\" y=\"13\" width=\"8\" height=\"8\" rx=\"1.5\"/>",
  "folder-git": "<path d=\"M3 7V5a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z\"/><circle cx=\"10\" cy=\"12\" r=\"1\"/><circle cx=\"14\" cy=\"16\" r=\"1\"/><path d=\"M10 13v3h4\"/>",
  "kanban": "<rect x=\"3\" y=\"3\" width=\"18\" height=\"18\" rx=\"2\"/><path d=\"M9 3v18M15 3v18M5.5 7h1M11.5 7h1M17.5 7h1M11.5 11h1\"/>",
  "activity": "<path d=\"M2 12h4l3-7 5 14 3-7h5\"/>",
  "shield": "<path d=\"M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z\"/><path d=\"m9 12 2 2 4-4\"/>",
  "layers": "<path d=\"m12 2 9 5-9 5-9-5 9-5Zm-9 10 9 5 9-5M3 17l9 5 9-5\"/>",
  "code-2": "<path d=\"m8 8-4 4 4 4m8-8 4 4-4 4m-3-15-3 18\"/>",
  "chevrons-up-down": "<path d=\"m7 10 5-5 5 5m-10 4 5 5 5-5\"/>",
  "clock": "<circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"M12 7v5l3 2\"/>",
  "check-circle": "<circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"m8 12 3 3 5-6\"/>",
  "arrow-right": "<path d=\"M5 12h14m-7-7 7 7-7 7\"/>",
  "x": "<path d=\"M18 6 6 18M6 6l12 12\"/>",
  "search": "<circle cx=\"10.5\" cy=\"10.5\" r=\"7\"/><path d=\"m16 16 5 5\"/>",
  "book": "<path d=\"M5 4h13a1 1 0 0 1 1 1v16H6a3 3 0 0 1-3-3V6a2 2 0 0 1 2-2ZM3 18a3 3 0 0 1 3-3h13M8 8h6M8 11h4M16 15v6\"/>",
  "cycle": "<path d=\"M20 8A9 9 0 0 0 5 6L3 9m0-6v6h6m-5 7a9 9 0 0 0 15 2l2-3m0 6v-6h-6M12 8v4l3 2\"/>",
  "list": "<path d=\"m3 6 1.5 1.5L7 4.8M10 6h11M3 12l1.5 1.5L7 11m3 1h11M3 18l1.5 1.5L7 17m3 1h11\"/>",
  "chat": "<path d=\"M5 4h11a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H9l-5 4v-4a2 2 0 0 1-2-2V7a3 3 0 0 1 3-3ZM8 8h6m-6 3h3m10-2v9l-2-1v4l-4-3h-3\"/>",
  "users": "<circle cx=\"9\" cy=\"8\" r=\"3.6\"/><path d=\"M2 20v-2c0-3 3-4 7-4s7 1 7 4v2M16 4.5a3.5 3.5 0 0 1 0 7M18 14c3 .5 4 2 4 4v2\"/>",
  "moon": "<path d=\"M20.5 14A9 9 0 0 1 10 3.5 9 9 0 1 0 20.5 14Z\"/>",
  "sun": "<circle cx=\"12\" cy=\"12\" r=\"4\"/><path d=\"M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5\"/>",
  "grid": "<rect x=\"3\" y=\"3\" width=\"7\" height=\"7\" rx=\"1.5\"/><rect x=\"14\" y=\"3\" width=\"7\" height=\"7\" rx=\"1.5\"/><rect x=\"3\" y=\"14\" width=\"7\" height=\"7\" rx=\"1.5\"/><rect x=\"14\" y=\"14\" width=\"7\" height=\"7\" rx=\"1.5\"/>",
  "menu": "<path d=\"M3 6h18M3 12h18M3 18h18\"/>",
  "picture": "<rect x=\"3\" y=\"4\" width=\"18\" height=\"16\" rx=\"2\"/><circle cx=\"8.5\" cy=\"9.5\" r=\"1.6\"/><path d=\"m4 18 5.5-5 3.5 3 3-2.5 4.5 4\"/>",
  "folder": "<path d=\"M3 7V6a2 2 0 0 1 2-2h4l2 3h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z\"/>",
  "file": "<path d=\"M6 3h8l5 5v12a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Zm8 0v5h5\"/>",
  "down": "<path d=\"m6 9 6 6 6-6\"/>",
  "next": "<path d=\"m9 6 6 6-6 6\"/>"
};
  // Only constant artwork is installed here. Record content never becomes an icon.
  function draw() {
    document.querySelectorAll('[data-glyph]:empty').forEach(node => {
      const shape = glyphs[node.dataset.glyph];
      if (shape) node.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + shape + '</svg>';
    });
  }
  draw();
  document.addEventListener('dc:render', draw);
})();
