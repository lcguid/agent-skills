// review-room Home: the project's page at /. Only the project's leader link opens it; each review keeps its own
// links. It has three tabs:
// - Now (it opens first): Your turn (every to-do of every topic, with the topic in front and a button that goes
//   to its place), Topics in flight (one lane per review or tracked batch, with its five stages), Claude is doing,
//   and Closed topics.
// - Reviews: every review with the leader's link into it.
// - Progress: the tickets of every lane on one timeline.
// All text is inserted as text, never as HTML.
(function () {
  'use strict';
  var token = new URLSearchParams(location.search).get('t') || '';
  var POLL_MS = 3000;
  var common = window.REVIEW_ROOM_COMMON;
  var el = common.el;
  var shown = '';   // the Home data the page draws now, so a poll redraws only on a change

  // One line for a review: its topic as the link, and where it stands, for example "Round 3".
  function reviewItem(r) {
    var item = el('li', 'review-line');
    item.dataset.review = r.slug;
    var link = el('a', null, r.topic);
    if (r.link) link.href = r.link;
    item.appendChild(link);
    var where = r.kind === 'batch' ? 'Tracked batch' : r.round ? 'Round ' + r.round : 'No round yet';
    if (r.finished) where += ' · Finished';
    if (r.closed) where += ' · Closed';
    item.appendChild(el('span', 'meta', where));
    if (r.elsewhere) item.appendChild(el('p', 'hint', 'Its own older server still serves it. Stop that server to serve it here.'));
    return item;
  }

  // A link into a lane's own page, at one of its tabs (#now or #review). The server built the link; the page
  // takes only a path on this server or an http(s) address, and nothing else.
  function placeOf(lane, tab) {
    return /^(\/r\/|https?:\/\/)/.test(lane.link || '') ? lane.link + '#' + tab : null;
  }

  // A link to a place: a page on this server opens here; an https page opens in a new tab (common.httpsLink).
  function linkTo(href, cls, text, label) {
    var a = /^https:/.test(href) ? common.httpsLink(href, text, cls) : el('a', cls, text);
    if (a.tagName !== 'A') return a;
    if (!a.href) a.href = href;
    if (label) a.setAttribute('aria-label', label);
    return a;
  }

  function card(id, title) {
    var box = el('section', 'now-card');
    box.id = id;
    var head = el('h2', null, title);
    head.id = id + '-title';
    head.tabIndex = -1;
    box.setAttribute('aria-labelledby', head.id);
    box.appendChild(head);
    return box;
  }

  function inFlight(lane) { return !lane.closed; }

  // Your turn: every to-do of every lane, the topic in front. With none: "All done."
  function yourTurn(lanes) {
    var rows = [], topics = 0;
    lanes.forEach(function (lane) {
      if (lane.todos.length) topics += 1;
      lane.todos.forEach(function (t) { rows.push(todoRow(lane, t)); });
    });
    var title = !rows.length ? 'Your turn' : 'Your turn · ' + rows.length +
      (topics > 1 ? ' (across ' + topics + ' topics)' : '');
    var box = card('your-turn', title);
    if (!rows.length) {
      box.appendChild(el('p', 'all-done', 'All done. Nothing is waiting for you.'));
      return box;
    }
    var list = el('ul', 'todos');
    rows.forEach(function (row) { list.appendChild(row); });
    box.appendChild(list);
    return box;
  }

  // One to-do: the topic, its text (a command shows as code), its button, and Done for a to-do Claude added.
  function todoRow(lane, t) {
    var row = el('li', 'todo');
    row.dataset.todo = t.id;
    row.dataset.kind = t.kind;
    row.dataset.review = lane.slug;
    var parts = common.todoText(t), code = parts.code;
    parts.text.insertBefore(el('span', 'todo-topic', lane.topic + ' · '), parts.text.firstChild);
    row.appendChild(parts.text);
    var status = el('span', 'hint copied');
    status.setAttribute('role', 'status');
    var actions = el('span', 'todo-actions');
    var action = todoAction(lane, t, code, status);
    if (action) actions.appendChild(action);
    if (t.kind === 'signoff' && lane.path) {
      actions.appendChild(common.signOffButton(t.request, function (body) {
        return postToLane(lane, '/api/signoffs', body);
      }, refresh, 'Sign off: ' + lane.topic + ' · ' + t.text));
    }
    if (!t.found && lane.path) actions.appendChild(tickButton(lane, t, status));
    row.appendChild(actions);
    row.appendChild(status);
    return row;
  }

  // The button of a to-do: Copy for a command, Open PR or Answer for its link, Go to the question cards of the
  // review (its first open card), or Answer on the topic's own Now tab, where the chat with Claude is one click away.
  function todoAction(lane, t, code, status) {
    if (t.kind === 'command') return common.copyButton(t.command, code, status, 'todo-go');
    var label = t.kind === 'approve' || t.kind === 'signoff' ? 'Open PR' : t.kind === 'question' ? 'Go' : 'Answer';
    var href = /^https:\/\/\S+$/.test(t.link || '') ? t.link
      : placeOf(lane, t.kind === 'question' ? 'review/' + encodeURIComponent(t.questions[0]) : 'now');
    return href && linkTo(href, t.kind === 'signoff' ? 'todo-more' : 'todo-go', label, label + ': ' + lane.topic + ' · ' + t.text);
  }

  // A write from the Home goes to its review with the review's own leader link, through the review's own
  // permission check: a tick or a sign-off wakes Claude there. It returns a promise that fails with the refusal.
  function postToLane(lane, path, body) {
    var leader = new URL(lane.link, location.href).searchParams.get('t') || '';
    return fetch(lane.path + path + '?t=' + encodeURIComponent(leader), { method: 'POST', cache: 'no-store',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      .then(function (r) {
        if (!r.ok) return r.text().then(function (msg) { throw new Error(msg || 'The server refused the request.'); });
      });
  }

  // Done: the leader ticks a to-do that Claude added.
  function tickButton(lane, t, status) {
    var done = el('button', null, 'Done');
    done.type = 'button';
    done.setAttribute('aria-label', 'Done: ' + lane.topic + ' · ' + t.text);
    done.addEventListener('click', function () {
      done.disabled = true;
      postToLane(lane, '/api/todos/' + encodeURIComponent(t.id) + '/tick', {})
        .then(function () { return refresh().then(function () { document.getElementById('your-turn-title').focus(); }); })
        .catch(function (err) { status.textContent = err.message; done.disabled = false; });
    });
    return done;
  }

  // Topics in flight: one lane per review or tracked batch, with its five stages. A closed stage is ticked, with
  // its result as a link and its focus on hover; under the stages, the focus of the last closed stage.
  function topicsInFlight(lanes) {
    var box = card('lanes', 'Topics in flight · ' + lanes.length);
    if (!lanes.length) box.appendChild(el('p', 'hint', 'No topic is in flight.'));
    lanes.forEach(function (lane) { box.appendChild(laneOf(lane)); });
    return box;
  }

  function laneOf(lane) {
    var box = el('div', 'lane');
    box.dataset.review = lane.slug;
    var head = el('h3');
    var place = placeOf(lane, 'now');
    head.appendChild(place ? linkTo(place, null, lane.topic) : el('span', null, lane.topic));
    if (lane.kind === 'batch') {
      head.appendChild(el('span', 'meta', ' · Tracked batch '));
      head.appendChild(common.githubLink(lane.issue.url, lane.issue.repo + '#' + lane.issue.number));
    } else if (lane.tickets && lane.tickets.linked) {
      head.appendChild(el('span', 'meta', ' · spec '));
      head.appendChild(common.githubLink(lane.tickets.spec_url, lane.tickets.repo + '#' + lane.tickets.spec));
    }
    box.appendChild(head);
    var pills = el('ol', 'stage-pills');
    pills.setAttribute('aria-label', 'Stages of ' + lane.topic);
    lane.stages.forEach(function (s) {
      var item = el('li', s.state, (s.state === 'closed' ? '✓ ' : '') + s.name + stageCount(lane, s));
      item.dataset.stage = s.id;
      if (s.state === 'current') item.setAttribute('aria-current', 'step');
      if (s.state === 'closed') {
        item.title = s.focus;
        item.appendChild(document.createTextNode(' · '));
        item.appendChild(common.resultLink(s));
      }
      pills.appendChild(item);
    });
    box.appendChild(pills);
    var last = null;   // the stage closed last; of two closed at the same time, the later stage
    lane.stages.forEach(function (s) { if (s.state === 'closed' && (!last || s.at >= last.at)) last = s; });
    if (last) box.appendChild(el('p', 'lane-focus', last.name + ': ' + last.focus));
    if (lane.warning) box.appendChild(common.stageWarning(lane.warning, lane.kind === 'batch' ? 'Open the issue' : null));
    return box;
  }

  // The current Build stage counts its tickets, for example "Build · 2 of 4 tickets".
  function stageCount(lane, s) {
    var list = lane.tickets && lane.tickets.list;
    if (s.state !== 'current' || s.id !== 'build' || !list || !list.length) return '';
    var done = list.filter(function (t) { return t.state === 'merged' || t.state === 'closed'; }).length;
    return ' · ' + done + ' of ' + list.length + ' tickets';
  }

  // Claude is doing: the status of each topic, and the next step Claude prepares, the topic in front.
  function claudeIsDoing(lanes) {
    var box = card('now-doing', 'Claude is doing');
    var rows = el('ul', 'doing');
    lanes.forEach(function (lane) {
      if (lane.status) {
        var line = el('li', 'claude-status');
        line.dataset.kind = lane.status.kind;
        line.dataset.review = lane.slug;
        var label = lane.status.kind === 'waiting' ? 'Waiting for you' : 'Working';
        line.appendChild(document.createTextNode(lane.topic + ' · ' + label + ': '));
        line.appendChild(common.httpsLink(lane.status.link, lane.status.text));
        rows.appendChild(line);
      }
      if (lane.preparing) rows.appendChild(el('li', 'claude-status', lane.topic + ' · Preparing the next step, ' +
        lane.next_name + '.'));
    });
    if (!rows.children.length) rows.appendChild(el('li', 'hint', 'Nothing now. Claude has not said what it is doing.'));
    box.appendChild(rows);
    return box;
  }

  // Closed topics: each with its date, its result and the line on its focus.
  function closedTopics(lanes) {
    var box = card('closed-topics', 'Closed topics');
    var rows = el('ul', 'closed-stages');
    lanes.forEach(function (lane) {
      var row = el('li');
      row.dataset.review = lane.slug;
      var head = el('p', 'closed-line', '✓ ');
      var place = placeOf(lane, 'review');
      head.appendChild(place ? linkTo(place, null, lane.topic) : el('span', null, lane.topic));
      head.appendChild(document.createTextNode(' · closed '));
      head.appendChild(common.timeOf(lane.closed.at));
      head.appendChild(document.createTextNode(' · Result: '));
      head.appendChild(common.resultLink(lane.closed));
      row.appendChild(head);
      row.appendChild(el('p', 'closed-focus', lane.closed.focus));
      rows.appendChild(row);
    });
    box.appendChild(rows);
    return box;
  }

  function renderNow(lanes) {
    var panel = document.getElementById('now-tab');
    panel.textContent = '';
    var open = lanes.filter(inFlight), closed = lanes.filter(function (l) { return !inFlight(l); });
    panel.appendChild(yourTurn(lanes));
    panel.appendChild(topicsInFlight(open));
    panel.appendChild(claudeIsDoing(open));
    if (closed.length) panel.appendChild(closedTopics(closed));
  }

  // Progress: the tickets of every lane on one timeline, grouped by lane.
  function renderProgress(lanes) {
    var panel = document.getElementById('progress-tab');
    panel.textContent = '';
    panel.appendChild(el('h2', null, 'Progress'));
    var list = [];
    lanes.forEach(function (lane) {
      ((lane.tickets && lane.tickets.list) || []).forEach(function (t) { list.push(Object.assign({}, t, { lane: lane.topic })); });
    });
    if (!list.length) {
      panel.appendChild(el('p', 'hint', 'No topic has tickets yet. When Claude links a spec issue or adds a tracked ' +
        'batch, its tickets show here on one timeline.'));
      return;
    }
    var section = el('section', 'timeline');
    section.id = 'timeline';
    section.setAttribute('aria-label', 'Build progress of every topic');
    section.appendChild(el('h3', null, 'Build progress of every topic'));
    section.appendChild(el('p', 'hint', 'One group of rows per topic. Green: done. Blue: building or PR open, to its ' +
      'estimate. Red: past its estimate. Times are in your time zone; the thick line is now.'));
    var drawing = el('div', 'drawing');
    section.appendChild(drawing);
    panel.appendChild(section);
    common.drawTimeline(drawing, list);
  }

  function show(home) {
    var text = JSON.stringify(home);
    if (text === shown) return;
    shown = text;
    document.getElementById('project').textContent = home.project;
    document.title = 'Home · ' + home.project;
    var list = document.getElementById('reviews');
    list.textContent = '';
    home.reviews.forEach(function (r) { list.appendChild(reviewItem(r)); });
    document.getElementById('home-note').textContent = home.reviews.length ? '' : 'No review yet.';
    renderNow(home.reviews);
    renderProgress(home.reviews);
  }

  function refresh() {
    return fetch('/api/home?t=' + encodeURIComponent(token), { cache: 'no-store' }).then(function (r) {
      if (r.ok) return r.json().then(show);
      return r.text().then(function (msg) { document.getElementById('home-note').textContent = msg; });
    }).catch(function () {
      document.getElementById('home-note').textContent = 'The server does not answer. It may have stopped.';
    });
  }

  // Tabs: Now, Reviews and Progress. The arrow keys move between them; the address keeps the tab (#progress,
  // for example), so a reload opens the same tab.
  var tabs = Array.prototype.slice.call(document.querySelectorAll('[role=tab]'));
  function selectTab(tab) {
    tabs.forEach(function (t) {
      var on = t === tab;
      t.setAttribute('aria-selected', String(on));
      t.tabIndex = on ? 0 : -1;
      document.getElementById(t.getAttribute('aria-controls')).hidden = !on;
    });
    if (location.hash !== '#' + tab.id.slice(4)) history.replaceState(null, '', '#' + tab.id.slice(4));
  }
  tabs.forEach(function (tab) {
    tab.addEventListener('click', function () { selectTab(tab); });
    tab.addEventListener('keydown', function (e) {
      var step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
      if (!step) return;
      var to = tabs[(tabs.indexOf(tab) + step + tabs.length) % tabs.length];
      selectTab(to);
      to.focus();
    });
  });
  var first = location.hash.length > 1 && document.getElementById('tab-' + location.hash.slice(1));
  if (first && tabs.indexOf(first) >= 0) selectTab(first);

  refresh();
  setInterval(function () { if (!document.hidden) refresh(); }, POLL_MS);
})();
