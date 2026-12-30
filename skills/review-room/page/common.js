// review-room common page code: what the review page (page.js) and the Home (home.js) both draw. It
// builds every element with createElement or createElementNS and puts every text in as text, never as HTML.
// It loads before the page's own script and gives its functions as window.REVIEW_ROOM_COMMON.
(function () {
  'use strict';
  var SVG_NS = 'http://www.w3.org/2000/svg';

  // The server sends a drawing as plain data, already checked against its allowlist. The page draws
  // only the same elements, and never an event handler, link or style, even if the server's check had a gap.
  var DRAWN = ['svg', 'g', 'title', 'desc', 'defs', 'marker', 'rect', 'circle', 'ellipse', 'line', 'polyline',
               'polygon', 'path', 'text', 'tspan'];
  var NEVER_SET = /^on|href|style|src/i;

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  // Build the SVG elements of a drawing with createElementNS, setAttribute and text nodes. The browser
  // never parses markup from a round.
  function buildDrawing(tree) {
    if (DRAWN.indexOf(tree.tag) < 0) return document.createTextNode('');
    var node = document.createElementNS(SVG_NS, tree.tag);
    Object.keys(tree.attrs).forEach(function (name) {
      if (NEVER_SET.test(name)) return;
      node.setAttribute(name, tree.attrs[name]);
    });
    tree.children.forEach(function (child) {
      node.appendChild(typeof child === 'string' ? document.createTextNode(child) : buildDrawing(child));
    });
    return node;
  }

  // Copy for a command: it puts the command on the clipboard, or, without the clipboard, selects the
  // command's code element. The status element says which one happened.
  function copyButton(command, code, status, cls) {
    var copy = el('button', cls || null, 'Copy');
    copy.type = 'button';
    copy.setAttribute('aria-label', 'Copy the command ' + command);
    copy.addEventListener('click', function () {
      function selectIt() {
        var range = document.createRange();
        range.selectNodeContents(code);
        getSelection().removeAllRanges();
        getSelection().addRange(range);
        status.textContent = 'The command is selected. Press Ctrl+C (or Cmd+C) to copy it.';
      }
      if (!navigator.clipboard || !navigator.clipboard.writeText) return selectIt();
      navigator.clipboard.writeText(command).then(function () { status.textContent = 'Copied.'; }, selectIt);
    });
    return copy;
  }

  // The result of a closed stage or review: a link that the server checked. The page checks it again:
  // only an https link opens, in a new tab.
  function resultLink(close) {
    return httpsLink(close.url, close.result);
  }

  // A link that the server checked, checked again: an https link opens in a new tab, with no referrer and no
  // opener. Any other address shows as plain text.
  function httpsLink(href, text, cls) {
    if (!/^https:\/\/\S+$/.test(href || '')) return el('span', cls || null, text);
    var a = el('a', cls || null, text);
    a.href = href;
    a.rel = 'noopener noreferrer';
    a.target = '_blank';
    return a;
  }

  // The text of a to-do: its command, when it has one, shows as code inside the text, and Copy copies it.
  // Returns the text element and the code element (or null).
  function todoText(t) {
    var text = el('span', 'todo-text');
    if (!t.command) {
      text.appendChild(document.createTextNode(t.text));
      return { text: text, code: null };
    }
    var code = el('code', null, t.command);
    var at = t.text.indexOf(t.command);
    text.appendChild(document.createTextNode(at < 0 ? t.text + ' ' : t.text.slice(0, at)));
    text.appendChild(code);
    if (at >= 0) text.appendChild(document.createTextNode(t.text.slice(at + t.command.length)));
    return { text: text, code: code };
  }

  // The GitHub check's warning (wf.warning): GitHub shows that the work is past the current stage, for
  // example every ticket is merged while the stage is still Build. The server wrote the sentence; the page
  // adds the link of the spec issue. One function, so every place that shows the warning shows it the same way.
  // A tracked batch on the Home names its issue with label: it has no spec issue.
  function stageWarning(warning, label) {
    var box = el('p', 'stage-warning', warning.text + ' ');
    box.setAttribute('role', 'status');
    box.dataset.stage = warning.stage;
    box.appendChild(githubLink(warning.url, label || 'Open the spec issue'));
    return box;
  }

  // A link to GitHub that the server built. The page checks it again: only an https link to github.com.
  function githubLink(href, text) {
    if (!/^https:\/\/github\.com\/[A-Za-z0-9._\/-]+$/.test(href)) return el('span', null, text);
    return httpsLink(href, text);
  }

  function when(at) {
    var d = new Date(at);
    return isNaN(d) ? at : d.toLocaleString();
  }

  // A time in the reader's own time zone, short: the day and the hour. The full time shows on hover.
  function timeOf(at) {
    var d = new Date(at);
    var t = el('time', null, isNaN(d) ? at : d.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }));
    t.dateTime = at;
    t.title = when(at);
    return t;
  }

  // The timeline above the ticket list: one row per ticket, a bar from its start to its done time (green),
  // to its estimate while it is built or its PR is open (blue), or to now when it is past its estimate (red).
  // The scale is in whole hours of the reader's clock; a thick line marks now. Every element is made here
  // with createElementNS, and every title goes in as text.
  var TL = { width: 960, nameX: 48, x0: 340, x1: 900, top: 54, row: 28, nameChars: 44 };

  // One element of the timeline, made by the same builder as a round's drawings, with its allowlist.
  function svgNode(tag, attrs, text) {
    return buildDrawing({ tag: tag, attrs: attrs || {}, children: text === undefined ? [] : [String(text)] });
  }

  function hhmm(d) {
    return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  }

  function dateOf(at) {
    var d = at ? new Date(at) : null;
    return d && !isNaN(d) ? d : null;
  }

  // A short label for the timeline: the part of the title after a "review-room …:" start, or the whole
  // title. The full title stays the row's accessible name and shows on hover.
  function shortTitle(title) {
    return title.replace(/^review-room\b[^:]{0,40}:\s*/i, '') || title;
  }

  // What a ticket's bar shows: its kind (done, late, building, waiting), where it ends, and its label.
  function barOf(ticket, now) {
    var start = dateOf(ticket.started), done = dateOf(ticket.done), est = dateOf(ticket.estimate);
    if (!start) return { kind: 'waiting', label: 'waiting to start' };
    if (done) return { kind: 'done', role: 'service', start: start, end: done, label: 'done ' + hhmm(done) };
    if (est && est < now) return { kind: 'late', role: 'risk', start: start, end: now, label: 'late · est. ' + hhmm(est) };
    return { kind: 'building', role: 'actor', start: start, end: est || now,
             label: ticket.state_name + (est ? ' · est. ' + hhmm(est) : '') };
  }

  // A ticket with a "lane" (the Home's timeline of every topic) goes in its lane's group: the lanes keep the
  // order of the list, and each group starts with a row that names its lane.
  function drawTimeline(box, list) {
    var now = new Date();
    var lanes = [];
    list.forEach(function (t) { if (t.lane !== undefined && lanes.indexOf(t.lane) < 0) lanes.push(t.lane); });
    var rows = list.map(function (t) { return { ticket: t, bar: barOf(t, now) }; }).sort(function (a, b) {
      var sa = a.bar.start ? a.bar.start.getTime() : Infinity, sb = b.bar.start ? b.bar.start.getTime() : Infinity;
      return lanes.indexOf(a.ticket.lane) - lanes.indexOf(b.ticket.lane) ||
        (sa === sb ? 0 : sa < sb ? -1 : 1) || a.ticket.number - b.ticket.number;
    });
    var tickets = rows.length;
    rows = rows.reduce(function (all, r) {
      var last = all[all.length - 1];
      if (lanes.length && (!last || last.ticket.lane !== r.ticket.lane)) {
        all.push({ lane: r.ticket.lane, ticket: r.ticket, bar: {} });
      }
      all.push(r);
      return all;
    }, []);
    var starts = rows.filter(function (r) { return r.bar.start; }).map(function (r) { return r.bar.start.getTime(); });
    var t0 = new Date(starts.length ? Math.min.apply(null, starts) : now.getTime());
    t0.setMinutes(0, 0, 0);
    var t1 = Math.max.apply(null, [now.getTime()].concat(rows.filter(function (r) { return r.bar.end; })
      .map(function (r) { return r.bar.end.getTime(); }))) + 30 * 60000;
    var span = t1 - t0.getTime();
    function x(d) { return TL.x0 + Math.max(0, Math.min(1, (d.getTime() - t0.getTime()) / span)) * (TL.x1 - TL.x0); }
    var bottom = TL.top + TL.row * rows.length;
    var drawing = svgNode('svg', { viewBox: '0 0 ' + TL.width + ' ' + (bottom + 30), role: 'img' });
    drawing.appendChild(svgNode('title', {}, 'Build progress of ' + tickets + ' tickets' +
      (lanes.length ? ' in ' + lanes.length + ' topics' : '') + ', until now ' + hhmm(now)));

    var hours = Math.ceil(span / 3600000), step = Math.max(1, Math.floor(hours / 8)), lastDay = '';
    for (var tick = new Date(t0); tick.getTime() <= t1; tick.setHours(tick.getHours() + step)) {
      var g = svgNode('g', { 'class': 'tick', 'data-at': tick.toISOString() });
      var tx = x(tick);
      g.appendChild(svgNode('text', { x: tx, y: TL.top - 18, 'text-anchor': 'middle', 'class': 'small muted' }, hhmm(tick)));
      g.appendChild(svgNode('line', { x1: tx, y1: TL.top - 12, x2: tx, y2: bottom, 'class': 'line dashed' }));
      // Over a long build the scale names the day too, where it changes.
      var day = tick.toLocaleDateString([], { month: 'short', day: 'numeric' });
      if (day !== lastDay && hours > 20) g.appendChild(svgNode('text', { x: tx, y: TL.top - 34, 'text-anchor': 'middle',
        'class': 'small muted day' }, day));
      lastDay = day;
      drawing.appendChild(g);
    }

    rows.forEach(function (r, i) {
      var y = TL.top + i * TL.row, bar = r.bar, t = r.ticket;
      if (r.lane !== undefined) {
        var head = svgNode('g', { 'class': 'tl-lane', 'data-lane': r.lane });
        head.appendChild(svgNode('text', { x: 10, y: y + 19, 'class': 'strong' }, r.lane));
        return drawing.appendChild(head);
      }
      var row = svgNode('g', { 'class': 'tl-row', 'data-ticket': t.number, 'data-bar': bar.kind,
        'aria-label': '#' + t.number + ' ' + t.title });
      row.appendChild(svgNode('title', {}, '#' + t.number + ' ' + t.title));
      var name = shortTitle(t.title);
      row.appendChild(svgNode('text', { x: 10, y: y + 17, 'class': 'small strong' }, '#' + t.number));
      row.appendChild(svgNode('text', { x: TL.nameX, y: y + 17, 'class': 'small name' },
        name.length > TL.nameChars ? name.slice(0, TL.nameChars - 1) + '…' : name));
      if (!bar.start) {
        row.appendChild(svgNode('text', { x: TL.x0, y: y + 17, 'class': 'small muted label' }, bar.label));
      } else {
        var from = x(bar.start), to = Math.max(x(bar.end), from + 4);
        row.appendChild(svgNode('rect', { x: from, y: y + 5, width: to - from, height: 16, rx: 4, 'class': bar.role }));
        // The label goes right of the bar; when it would leave the drawing, left of the bar.
        var lx = to + 6, anchor = 'start';
        if (lx + 7 * bar.label.length > TL.width - 5) { lx = from - 6; anchor = 'end'; }
        row.appendChild(svgNode('text', { x: lx, y: y + 17, 'text-anchor': anchor, 'class': 'small muted label' }, bar.label));
      }
      drawing.appendChild(row);
    });

    var line = svgNode('g', { 'class': 'now', 'data-at': now.toISOString() });
    var nx = x(now);
    line.appendChild(svgNode('line', { x1: nx, y1: TL.top - 12, x2: nx, y2: bottom + 6, 'class': 'line thick' }));
    line.appendChild(svgNode('text', { x: nx, y: bottom + 22, 'text-anchor': 'middle', 'class': 'small strong' },
      'now ' + hhmm(now)));
    drawing.appendChild(line);

    box.appendChild(drawing);
  }

  // The sign-off dialog: exactly what the leader signs off. It names the pull request, its title, the head commit
  // and each check, and says that Claude merges exactly this commit. Sign off works only while every check is
  // green; the server checks it again. send(body) posts the sign-off and returns a promise; done() runs after it.
  // One function, so the review page and the Home show the same dialog. Every text goes in as text.
  var CHECK_MARK = { green: '✓', running: '…', red: '✕' };
  var CHECK_WORD = { green: 'passed', running: 'running', red: 'failed' };
  function checksSummary(request) {
    var n = request.checks.length, short = (request.commit || '').slice(0, 7);
    var count = function (state) { return request.checks.filter(function (c) { return c.state === state; }).length; };
    var checks = function (k) { return k + (k === 1 ? ' check' : ' checks'); };
    if (!request.commit) return 'GitHub did not send the head commit of this pull request. Open it on GitHub.';
    if (request.checks_state === 'green') return 'All ' + checks(n) + ' passed on commit ' + short + '.';
    if (request.checks_state === 'red') return count('red') + ' of ' + checks(n) + ' failed on commit ' + short +
      '. You can sign off when every check is green.';
    if (request.checks_state === 'running') return count('running') + ' of ' + checks(n) + ' still run on commit ' +
      short + '. You can sign off when every check is green.';
    return 'No check has reported on commit ' + short + ' yet. You can sign off when every check is green.';
  }

  function signOffDialog(dialog, request, send, done) {
    dialog.textContent = '';
    var short = (request.commit || '').slice(0, 7);
    var title = el('h2', null, 'Sign off PR #' + request.pr + '?');
    title.id = 'signoff-dialog-title';
    dialog.appendChild(title);
    dialog.appendChild(el('p', 'hint signoff-pr', request.title || request.ticket_title || ''));
    var summary = el('p', 'signoff-summary', checksSummary(request));
    summary.dataset.state = request.checks_state;
    dialog.appendChild(summary);
    if (request.checks.length) {
      var list = el('ul', 'signoff-checks');
      list.setAttribute('aria-label', 'Checks on commit ' + short);
      request.checks.forEach(function (c) {
        var item = el('li');
        item.dataset.state = c.state;
        var mark = el('span', 'check-mark', CHECK_MARK[c.state] || '?');
        mark.setAttribute('aria-hidden', 'true');
        item.appendChild(mark);
        item.appendChild(el('span', 'check-name', c.name));
        item.appendChild(el('span', 'check-state', CHECK_WORD[c.state] || c.state));
        list.appendChild(item);
      });
      dialog.appendChild(list);
    }
    if (request.commit) {
      var exact = el('p', 'signoff-exact', 'Claude merges exactly commit ');
      var code = el('code', null, short);
      code.title = request.commit;
      exact.appendChild(code);
      exact.appendChild(document.createTextNode('. A later push needs a new sign-off.'));
      dialog.appendChild(exact);
    }
    var error = el('p', 'error');
    error.setAttribute('role', 'alert');
    dialog.appendChild(error);
    var row = el('div', 'actions');
    var cancel = el('button', null, 'Cancel');
    cancel.type = 'button';
    cancel.addEventListener('click', function () { dialog.close(); });
    var sign = el('button', 'primary signoff', 'Sign off');
    sign.type = 'button';
    var ready = request.checks_state === 'green' && !!request.commit;
    sign.disabled = !ready;
    sign.addEventListener('click', function () {
      sign.disabled = true;
      error.textContent = '';
      send({ repo: request.repo, pr: request.pr, commit: request.commit })
        .then(function () { dialog.close(); done(); })
        .catch(function (err) { error.textContent = err.message; sign.disabled = false; });
    });
    row.appendChild(cancel);
    row.appendChild(sign);
    dialog.appendChild(row);
    dialog.onclose = function () { dialog.textContent = ''; };
    if (!dialog.open) dialog.showModal();
    (ready ? sign : cancel).focus();
  }

  // Sign off: the button that opens the sign-off dialog for one request.
  function signOffButton(request, send, done, label) {
    var button = el('button', 'todo-go signoff-go', 'Sign off');
    button.type = 'button';
    button.setAttribute('aria-label', label || 'Sign off PR #' + request.pr);
    button.addEventListener('click', function () {
      signOffDialog(document.getElementById('signoff-dialog'), request, send, done);
    });
    return button;
  }

  window.REVIEW_ROOM_COMMON = {
    SVG_NS: SVG_NS, el: el, buildDrawing: buildDrawing, copyButton: copyButton, resultLink: resultLink,
    httpsLink: httpsLink, todoText: todoText, signOffButton: signOffButton,
    stageWarning: stageWarning, githubLink: githubLink, when: when, timeOf: timeOf, drawTimeline: drawTimeline
  };
})();
