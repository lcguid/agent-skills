// review-room Home: the project's page at /. It lists every review of the project with the leader's link
// into it. Only the project's leader link opens it; each review keeps its own links. All text is inserted
// as text, never as HTML.
(function () {
  'use strict';
  var token = new URLSearchParams(location.search).get('t') || '';
  var POLL_MS = 3000;

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  // One line for a review: its topic as the link, and where it stands, for example "Round 3".
  function reviewItem(r) {
    var item = el('li', 'review-line');
    item.dataset.review = r.slug;
    var link = el('a', null, r.topic);
    if (r.link) link.href = r.link;
    item.appendChild(link);
    var where = r.round ? 'Round ' + r.round : 'No round yet';
    if (r.finished) where += ' · Finished';
    item.appendChild(el('span', 'meta', where));
    if (r.elsewhere) item.appendChild(el('p', 'hint', 'Its own older server still serves it. Stop that server to serve it here.'));
    return item;
  }

  function show(home) {
    document.getElementById('project').textContent = home.project;
    document.title = 'Home · ' + home.project;
    var list = document.getElementById('reviews');
    list.textContent = '';
    home.reviews.forEach(function (r) { list.appendChild(reviewItem(r)); });
    document.getElementById('home-note').textContent = home.reviews.length ? '' : 'No review yet.';
  }

  function refresh() {
    return fetch('/api/home?t=' + encodeURIComponent(token), { cache: 'no-store' }).then(function (r) {
      if (r.ok) return r.json().then(show);
      return r.text().then(function (msg) { document.getElementById('home-note').textContent = msg; });
    }).catch(function () {
      document.getElementById('home-note').textContent = 'The server does not answer. It may have stopped.';
    });
  }

  refresh();
  setInterval(function () { if (!document.hidden) refresh(); }, POLL_MS);
})();
