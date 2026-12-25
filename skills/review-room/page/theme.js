// review-room: put the reader's kept theme (dark, light or system) on the page before it shows, so a
// reader who chose light never sees a dark flash. page.js wires the toggle that changes it.
(function () {
  'use strict';
  try {
    var theme = localStorage.getItem('review-room:theme');
    if (theme === 'light' || theme === 'system') document.documentElement.dataset.theme = theme;
  } catch (e) { /* dark, the default in index.html */ }
})();
