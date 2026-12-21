// review-room page: reads the round from the server and renders it.
// All text is inserted as text, never as HTML.
(function () {
  'use strict';
  var token = new URLSearchParams(location.search).get('t') || '';

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  function renderSection(block) {
    var s = el('section', 'block');
    s.id = 'b-' + block.id;
    s.dataset.block = block.id;
    s.appendChild(el('h2', null, block.title || ''));
    String(block.text || '').split(/\n\s*\n/).forEach(function (para) {
      if (para.trim()) s.appendChild(el('p', null, para.trim()));
    });
    return s;
  }

  function render(state) {
    document.title = state.topic + ' · review';
    document.getElementById('topic').textContent = state.topic;
    document.getElementById('meta').textContent = state.round ? 'Round ' + state.round : 'Nothing published yet';
    var doc = document.getElementById('doc');
    doc.textContent = '';
    state.blocks.forEach(function (b) { if (b.type === 'section') doc.appendChild(renderSection(b)); });
  }

  fetch('/api/state?t=' + encodeURIComponent(token), { cache: 'no-store' })
    .then(function (r) { if (!r.ok) throw new Error('This link is not valid.'); return r.json(); })
    .then(render)
    .catch(function (e) { document.getElementById('topic').textContent = e.message; });
})();
