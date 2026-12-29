// review-room page: reads the round from the server and renders it as a review workspace. The
// document sits in the centre; each item has a marker at its right edge, and its conversation is a
// thread in the right rail. The left rail filters the document and lists its sections.
// All text is inserted as text, never as HTML.
(function () {
  'use strict';
  var token = new URLSearchParams(location.search).get('t') || '';
  // The review's path on the project's server, for example /r/csv-export: its data and mockups live under it.
  var base = (location.pathname.match(/^\/r\/[a-z0-9-]+/) || [''])[0];
  var POLL_MS = 3000;
  var THEME_KEY = 'review-room:theme';
  var comments = [];       // the comments this reader receives, as the server sent them last
  var activeBlock = '';    // the block whose threads the rail shows open, and the document highlights
  var activeThread = '';   // the open thread, or '' for every thread of the active block
  var composing = null;    // the new comment or ask the rail is writing: { block, quote, ask }, or null
  var replyDrafts = {};    // comment id -> the reply text that is not sent yet
  var seen = {};           // comment id -> how many of its messages this browser has shown
  var seenKey = '';
  var filter = 'all';      // the filter of the left rail: needs, new or all
  var blockOrder = [];     // every block id, in document order
  var sectionOf = {};      // block id -> the id of its section
  var people = [];         // who is invited, as the leader's activity panel receives it
  var me = { name: '', role: '' };
  var myLink = '';         // the id of this reader's link, as in the "by" of what they wrote
  var can = {};            // the actions the server allows this reader, for example can.comment
  var lastComments = '';
  var lastAnswers = '';
  var lastVotes = '';
  var lastActivity = '';
  var shownDone = '';          // what the done mark in the bar shows now, so a poll redraws it only on a change
  var votes = [];              // the votes this reader receives, for the cards of the round
  var blocksById = {};         // every block of the round, by id, for the activity panel
  var lastCan = '';
  var shownRoundState = '';   // what the round-state line shows now, so a poll redraws it only on a change
  var shownRound = 0;
  var newBlocks = {};
  var updatedBlocks = {};  // the blocks that the leader changed with Apply in this round
  var shownUpdated = '';   // the updated blocks this page shows, so a poll sees a new Apply
  var submitted = false;   // the round is submitted: a proposal for it can no longer be applied
  var lastChat = '';
  var chatParts = null;    // the parts of the leader's chat panel, made once, so a redraw keeps unsent text
  var finalShown = '';     // the final input as the panel draws it now, so a poll redraws it only on a change
  var finalSaved = '';     // the text the server holds; text in the box that differs from it is not saved yet
  var finalParts = null;   // the parts of the leader's final-input panel, made once per page render
  var picks = {};          // question id -> the option id the leader picked
  var notes = {};          // question id -> the leader's note with that pick
  var pickRounds = {};     // question id -> the round of that pick, so a card finds the thread of its note
  var pickTimes = {};      // question id -> when the server saved that pick and its note
  var noteDrafts = {};     // question id -> note text that is not saved yet, so a redraw keeps it
  var noteComments = {};   // question id -> true when Save posted the note as a comment on the card
  var noteSaving = {};     // question id -> true while a Save of its note waits for the server
  var questions = [];      // the question cards of the round, in document order
  var lastVisited = null;  // the card "Next open question" went to last
  var reviewClosed = false;   // the review is closed: no card waits for a pick
  var nowWf = null;        // the workflow page that the Now tab shows, as the server sent it last
  var nowTodos = null;     // the to-dos of "Your turn", or null for a reader who does not receive them
  var lastTodos = '';
  var lastWorkflow = '';   // the workflow as the bar and the tab draw it now, so a poll redraws only on a change
  var showMe = { requests: [], pictures: [] };   // the Show me requests and the pictures on the cards
  var lastPictures = '';
  // What "Show me" can ask for: the button on the card, and the words under it while Claude works.
  var SHOW_ME = [['diagram', 'A diagram', 'a diagram'], ['mockup', 'One mockup', 'one mockup'],
                 ['options', 'Three mockup options', 'three mockup options']];
  // The names of the text fields of a block, as a question card and a proposed change show them.
  var FIELD_NAMES = { title: 'Title', text: 'Text', context: 'Context', changes: 'What your pick changes',
                      problem: 'The problem', decide: 'What you decide', why: 'Why it matters' };
  var CARD_NAMES = { problem: 'Problem', decide: 'You decide' };   // the shorter names on a card of an older round
  // The rating scales, with what each one measures and the anchor word of each score: scales.js.
  var SCALES = window.REVIEW_ROOM_SCALES || [];
  var LETTERS = 'ABCDEFGHI';   // an option's letter; the number keys 1-9 pick the option with that place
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

  function api(path, payload) {
    var init = { cache: 'no-store' };
    if (payload) {
      init.method = 'POST';
      init.headers = { 'Content-Type': 'application/json' };
      init.body = JSON.stringify(payload);
    }
    return fetch(base + path + '?t=' + encodeURIComponent(token), init).then(function (r) {
      if (r.ok) return r.json();
      return r.text().then(function (msg) { throw new Error(msg || 'The server refused the request.'); });
    });
  }

  // A poll redraws a part of the page from new data. keep() runs such a redraw and then gives the reader
  // back what they had: the focus, the text cursor in a text box, the scroll position of each list, and
  // the place they read. A redrawn element is found again by what it is: the items it sits in, its tag,
  // and its name or label; a control whose label changed (a count in it, for example) is found by its
  // place alone, when only one control is there. The place they read is an anchor (the focused control,
  // or the element in the view) that stays at the same height on the screen, even when text above it grows.
  function placeKey(node) {
    var where = [];
    for (var n = node.parentElement; n && n !== document.body; n = n.parentElement) {
      var id = n.dataset.block || n.dataset.option || n.dataset.step || n.dataset.thread || n.id;
      if (id) where.push(id);
    }
    return where.join('/') + '|' + node.tagName + '|' + node.className;
  }

  function controlKey(node) {
    var name = node.getAttribute('aria-label') || node.name || (node.tagName === 'BUTTON' ? node.textContent : '');
    return placeKey(node) + '|' + name;
  }

  function sameControls(key, tag, keyOf) {
    return Array.prototype.filter.call(document.querySelectorAll(tag), function (n) { return (keyOf || controlKey)(n) === key; });
  }

  // Where an element is, so that the same element is found again after a redraw.
  function locate(node) {
    var key = controlKey(node);
    return { key: key, place: placeKey(node), tag: node.tagName, nth: sameControls(key, node.tagName).indexOf(node) };
  }

  function find(spot) {
    var found = sameControls(spot.key, spot.tag)[spot.nth];
    if (found) return found;
    var samePlace = sameControls(spot.place, spot.tag, placeKey);
    return samePlace.length === 1 ? samePlace[0] : null;
  }

  function keep(draw) {
    var focused = document.activeElement && document.activeElement !== document.body ? document.activeElement : null;
    var focusedAt = focused && locate(focused);
    var cursor = focused && typeof focused.selectionStart === 'number'
      ? [focused.selectionStart, focused.selectionEnd, focused.selectionDirection] : null;
    var lists = Array.prototype.filter.call(document.querySelectorAll('body *'), function (n) {
      return n.scrollTop > 0 || n.scrollLeft > 0;
    }).map(function (n) { return { at: locate(n), top: n.scrollTop, left: n.scrollLeft }; });
    var pageX = window.scrollX, pageY = window.scrollY;
    // A reader at the top of the page, with nothing focused, stays at the top.
    var anchor = focused || (pageY > 0 ? document.elementFromPoint(window.innerWidth / 2, window.innerHeight / 3) : null);
    var anchorAt = anchor && locate(anchor);
    var anchorTop = anchor ? anchor.getBoundingClientRect().top : 0;
    var result = draw();
    if (focused && !focused.isConnected) {
      var refocus = find(focusedAt);
      if (refocus) {
        refocus.focus({ preventScroll: true });
        if (cursor && typeof refocus.setSelectionRange === 'function') refocus.setSelectionRange(cursor[0], cursor[1], cursor[2]);
      }
    }
    lists.forEach(function (list) {
      var n = find(list.at);
      if (n) { n.scrollTop = list.top; n.scrollLeft = list.left; }
    });
    var anchorNow = anchor && (anchor.isConnected ? anchor : find(anchorAt));
    if (anchorNow) window.scrollBy(0, anchorNow.getBoundingClientRect().top - anchorTop);
    else if (window.scrollX !== pageX || window.scrollY !== pageY) window.scrollTo(pageX, pageY);
    return result;
  }

  // The text a reader selected inside this block's own words, or ''.
  function selectedQuote(node) {
    var sel = window.getSelection();
    if (!sel || sel.isCollapsed) return '';
    function isOwnText(n) {
      var e = n && (n.nodeType === 1 ? n : n.parentElement);
      var say = e && e.closest('.say');
      return say && say.closest('[data-block]') === node;
    }
    return isOwnText(sel.anchorNode) && isOwnText(sel.focusNode) ? sel.toString().trim() : '';
  }

  function svgIcon(d) {
    var svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('class', 'i');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    var path = document.createElementNS(SVG_NS, 'path');
    path.setAttribute('d', d);
    svg.appendChild(path);
    return svg;
  }
  var ICON_COMMENT = 'M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z';
  var ICON_ADD = 'M12 5v14M5 12h14';
  var KIND = { section: 'section', item: 'item', paragraph: 'paragraph', question: 'question', diagram: 'diagram' };

  // The messages of a comment, and how many of them this reader has not seen yet. What the reader
  // wrote is never new to them. A browser that cannot store what it saw shows it all as new until opened.
  function messagesOf(c) { return [c].concat(c.replies); }

  function unreadIn(c) {
    return messagesOf(c).slice(seen[c.id] || 0).filter(function (m) { return m.by !== myLink; }).length;
  }

  function loadSeen(key) {
    if (key === seenKey) return;
    seenKey = key;
    try { seen = JSON.parse(localStorage.getItem(seenKey) || '{}') || {}; } catch (e) { seen = {}; }
  }

  function markSeen(list) {
    list.forEach(function (c) { seen[c.id] = messagesOf(c).length; });
    try { localStorage.setItem(seenKey, JSON.stringify(seen)); } catch (e) { /* the page works without it */ }
  }

  function commentsOn(id) { return comments.filter(function (c) { return c.block === id; }); }

  // The right rail: on a narrow screen it is a drawer, and a marker opens it.
  function openRail(tab) {
    var rail = document.getElementById('rail');
    if (!rail.matches(':popover-open') && !rail.checkVisibility()) rail.showPopover();
    selectTab(document.getElementById('tab-' + (tab || 'threads')));
  }

  // Show one thread, or every thread of a block, as open: in the rail and, highlighted, in the document.
  // What it shows is read now.
  function activate(blockId, threadId, scrollDoc) {
    activeBlock = blockId;
    activeThread = threadId || '';
    markSeen(commentsOn(blockId).filter(function (c) { return !threadId || c.id === threadId; }));
    keep(drawConversations);
    var node = document.getElementById('b-' + blockId);
    if (node && scrollDoc) node.scrollIntoView({ block: 'center', behavior: reducedMotion() ? 'auto' : 'smooth' });
  }

  function reducedMotion() { return window.matchMedia('(prefers-reduced-motion: reduce)').matches; }

  // Scroll the rail, not the page, so that a thread shows in it.
  function revealInRail(node) {
    var panel = node && node.closest('.rail-panel');
    if (!panel) return;
    var top = node.offsetTop - panel.offsetTop, bottom = top + node.offsetHeight;
    if (top < panel.scrollTop || bottom > panel.scrollTop + panel.clientHeight) panel.scrollTop = Math.max(0, top - 8);
  }

  // A count marker opens the threads of its block in the rail.
  function showThreads(blockId) {
    openRail('threads');
    activate(blockId, '', false);
    var first = document.querySelector('#thread-list .thread[data-for="' + CSS.escape(blockId) + '"]');
    revealInRail(first);
    if (first) first.querySelector('.t-anchor').focus({ preventScroll: true });
  }

  // The new comment, or the leader's ask to Claude, written in the rail. It posts at once; everyone who may
  // read it sees it on the next poll. An ask also wakes Claude.
  function buildComposer() {
    var form = document.getElementById('composer');
    form.textContent = '';
    var where = el('p', 'hint');
    var quote = el('blockquote', 'quote');
    var box = el('textarea');
    box.required = true;
    var post = el('button', 'primary');
    post.type = 'submit';
    var cancel = el('button', null, 'Cancel');
    cancel.type = 'button';
    var row = el('div', 'actions');
    row.appendChild(post);
    row.appendChild(cancel);
    var error = el('p', 'error');
    error.setAttribute('role', 'alert');
    [where, quote, box, row, error].forEach(function (n) { form.appendChild(n); });
    cancel.addEventListener('click', closeComposer);
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var sent = composing;   // Cancel, or a new composer, may replace it before the server answers
      var payload = { block: sent.block, text: box.value };
      if (sent.quote) payload.quote = sent.quote;
      post.disabled = true;
      error.textContent = '';
      postComment(sent.ask ? '/api/asks' : '/api/comments', payload, function () {
        if (composing === sent) closeComposer();
      })
        .then(function (saved) { activate(sent.block, saved.id, false); })
        .catch(function (err) { error.textContent = err.message; })
        .then(function () { post.disabled = false; });
    });
    return { form: form, where: where, quote: quote, box: box, post: post, error: error };
  }

  var composer = null;

  // Post a comment or an ask by the comment path. sent() runs when the server took it; then the threads
  // show it, and the reader's own comment is not new to them. It gives the saved comment.
  function postComment(path, payload, sent) {
    return api(path, payload).then(function (saved) {
      sent(saved);
      seen[saved.id] = 1;
      return refreshComments().then(function () { return saved; });
    });
  }

  function openComposer(blockId, quote, ask) {
    if (!composer) composer = buildComposer();
    composing = { block: blockId, quote: quote || '', ask: !!ask };
    composer.where.textContent = (ask ? 'Ask Claude about ' : 'New comment on ') + anchorName(blockId);
    composer.box.setAttribute('aria-label', ask ? 'Your question to Claude' : 'Your comment');
    composer.box.placeholder = ask ? 'Ask Claude. Claude answers under the ' + (KIND[blocksById[blockId].type] || 'item') + '.'
      : 'Write a comment. It posts at once.';
    composer.post.textContent = ask ? 'Ask Claude' : 'Post comment';
    composer.quote.textContent = quote || '';
    composer.quote.hidden = !quote;
    composer.error.textContent = '';
    composer.form.hidden = false;
    openRail('threads');
    activate(blockId, '', false);
    revealInRail(composer.form);
    composer.box.focus();
  }

  function closeComposer() {
    composing = null;
    if (!composer) return;
    composer.box.value = '';
    composer.form.hidden = true;
  }

  // The marker at the right edge of a block: a count of its comments (blue when one is new to this
  // reader, sepia when Claude has answered a thread there), or a "+" that shows on hover or focus,
  // when the reader may comment.
  function drawMarker(node) {
    var gut = node.querySelector(':scope > .gut, :scope > .sec-head > .gut');
    if (!gut) return;
    gut.textContent = '';
    var id = node.dataset.block, kind = KIND[blocksById[id] && blocksById[id].type] || 'item';
    var list = commentsOn(id);
    if (list.length) {
      var unread = list.reduce(function (n, c) { return n + unreadIn(c); }, 0);
      var answered = list.some(function (c) { return c.state === 'answered'; });
      var count = el('button', 'marker' + (unread ? ' unread' : '') + (answered ? ' answered' : ''));
      count.type = 'button';
      count.appendChild(svgIcon(ICON_COMMENT));
      count.appendChild(document.createTextNode(String(list.length)));
      var also = (unread ? ', ' + unread + ' new' : '') + (answered ? ', Claude answered' : '');
      count.setAttribute('aria-label', list.length + (list.length === 1 ? ' comment' : ' comments') +
        (also ? also + ',' : '') + ' on this ' + kind);
      count.addEventListener('click', function () { showThreads(id); });
      gut.appendChild(count);
    } else if (can.comment) {
      var add = el('button', 'marker add');
      add.type = 'button';
      add.setAttribute('aria-label', 'Comment on this ' + kind);
      add.appendChild(svgIcon(ICON_ADD));
      var quote = '';
      // Read a selection before the click moves the focus and clears it.
      add.addEventListener('mousedown', function () { quote = selectedQuote(node); });
      add.addEventListener('click', function () { openComposer(id, quote); quote = ''; });
      gut.appendChild(add);
    }
    if (can.ask) {
      var ask = el('button', 'marker ask', 'Ask');
      ask.type = 'button';
      ask.setAttribute('aria-label', 'Ask Claude about this ' + kind);
      var asked = '';
      ask.addEventListener('mousedown', function () { asked = selectedQuote(node); });
      ask.addEventListener('click', function () { openComposer(id, asked, true); asked = ''; });
      gut.appendChild(ask);
    }
  }

  // Under a block: the latest ask about it, in a sepia "Claude explains" box with the ask above
  // Claude's clarification. Earlier asks are only counted; the count opens the thread.
  function drawExplains(node) {
    var at = node.querySelector(':scope > .sec-head') || node;
    var old = at.querySelector(':scope > .explains');
    if (old) old.remove();
    var id = node.dataset.block;
    var asks = commentsOn(id).filter(function (c) { return c.kind === 'ask'; });
    if (!asks.length) return;
    var ask = asks[asks.length - 1];
    var answers = ask.replies.filter(function (r) { return r.kind === 'clarification'; });
    var box = el('div', 'explains');
    box.setAttribute('role', 'note');
    var q = el('p', 'q', (ask.by === myLink ? 'You' : ask.author) + ' asked' +
      (ask.quote ? ' about \u201c' + ask.quote + '\u201d' : '') + ': ');
    q.appendChild(el('b', null, ask.text));
    box.appendChild(q);
    if (answers.length) {
      var who = el('p', 'who');
      var mini = el('span', 'mini', 'C');
      mini.setAttribute('aria-hidden', 'true');
      who.appendChild(mini);
      who.appendChild(document.createTextNode('Claude explains'));
      box.appendChild(who);
      box.appendChild(el('p', 'a', answers[answers.length - 1].text));
    } else {
      box.appendChild(el('p', 'waiting', 'Waiting for Claude'));
    }
    if (asks.length > 1) {
      var earlier = el('button', 'link earlier-asks', (asks.length - 1) + ' earlier');
      earlier.type = 'button';
      earlier.setAttribute('aria-label', (asks.length - 1) + ' earlier ' + (asks.length > 2 ? 'asks' : 'ask') +
        ' about this ' + (KIND[blocksById[id] && blocksById[id].type] || 'item') + ': open the thread');
      earlier.addEventListener('click', function () { showThreads(id); });
      box.appendChild(earlier);
    }
    at.appendChild(box);
  }

  // Where a thread is: the section, and the first words of the block.
  function anchorName(id) {
    var section = blocksById[sectionOf[id]];
    var own = id === sectionOf[id] ? '' : blockName(id);
    return section ? (section.title || section.id) + (own ? ' · ' + own : '') : blockName(id);
  }

  // A block that is new or changed since the round before gets a blue edge and a "New" mark; a block
  // that the leader changed with Apply gets an "Updated" mark.
  function markNew(node, block, where) {
    if (newBlocks[block.id]) {
      node.classList.add('new');
      where.insertBefore(el('span', 'mark', 'New'), where.firstChild);
    }
    if (updatedBlocks[block.id]) {
      node.classList.add('updated');
      where.insertBefore(el('span', 'mark outline', 'Updated'), where.firstChild);
    }
  }

  // One commentable unit of a section: its content, and the marker column at its right edge.
  function unit(tag, block) {
    var node = el(tag, 'unit ' + block.type);
    node.id = 'b-' + block.id;
    node.dataset.block = block.id;
    var body = el('div', 'body');
    node.appendChild(body);
    node.appendChild(el('div', 'gut'));
    return { node: node, body: body };
  }

  function renderItem(block) {
    var u = unit(block.type === 'item' ? 'li' : 'div', block);
    var say = el('p', 'say', block.text || '');
    u.body.appendChild(say);
    markNew(u.node, block, u.body);
    return u.node;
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

  function drawingOf(block) {
    var box = el('div', 'drawing');
    if (!block.drawing) {
      box.appendChild(el('p', 'hint', 'This drawing cannot be shown.'));
      return box;
    }
    var svg = buildDrawing(block.drawing);
    var view = String(block.drawing.attrs.viewBox || '').trim().split(/[\s,]+/).map(Number);
    if (!svg.hasAttribute('width') && view.length === 4 && view[2] > 0) {
      svg.setAttribute('width', view[2]);   // its own size; the styles only shrink it to fit the page
      svg.setAttribute('height', view[3]);
    }
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', block.title || 'Diagram');
    box.appendChild(svg);
    return box;
  }

  // "Improve this diagram": a chat request to Claude that names the diagram. It wakes Claude, and
  // Claude proposes a hand-drawn SVG in the chat; the leader applies it.
  function improveButton(block) {
    var row = el('div', 'actions');
    var button = el('button', null, 'Improve this diagram');
    button.type = 'button';
    var status = el('p', 'hint');
    status.setAttribute('role', 'status');
    button.addEventListener('click', function () {
      button.disabled = true;
      status.textContent = '';
      api('/api/chat', { improve: block.id,
                         text: 'Please redraw the diagram "' + block.title + '" (' + block.id + ') as a clearer, ' +
                               'hand-drawn SVG.' })
        .then(function () {
          status.textContent = 'Sent to Claude in the chat. Claude proposes a new drawing there.';
          return refreshChat();
        })
        .catch(function (err) { status.textContent = err.message; button.disabled = false; });
    });
    row.appendChild(button);
    row.appendChild(status);
    return row;
  }

  // A diagram: its title, the drawing (hand-drawn SVG, or Mermaid drawn by the server), and a caption.
  function renderDiagram(block) {
    var u = unit('figure', block);
    var title = el('p', 'say diagram-title', block.title);
    u.body.appendChild(title);
    u.body.appendChild(drawingOf(block));
    if (block.caption) u.body.appendChild(el('p', 'say caption', block.caption));
    if (block.mermaid !== undefined && can.improve_diagram) u.body.appendChild(improveButton(block));
    markNew(u.node, block, title);
    return u.node;
  }

  function pickedOption(card) {
    return card.options.filter(function (o) { return o.id === picks[card.id]; })[0] || null;
  }

  function letterOf(card, option) { return LETTERS.charAt(card.options.indexOf(option)); }

  // What a card shows of its decision: the state chip, the picked option, the pick line and the note's state.
  function showPick(node, card) {
    showNoteState(node, card);
    var option = pickedOption(card);
    Array.prototype.forEach.call(node.querySelectorAll('.option'), function (box) {
      box.toggleAttribute('data-picked', !!option && box.dataset.option === option.id);
    });
    node.querySelector('.chip.state').textContent = option ? 'Decided: ' + letterOf(card, option) : 'Open';
    node.querySelector('.pick').textContent = !option ? 'No option picked yet.'
      : (me.role === 'leader' ? 'Your pick: ' : 'The leader picked: ') + option.label;
  }

  // The leader picks an option, with the note in the card's note box. A failed pick puts the old one back,
  // and its error shows in errorBox (the options' own error line when none is given).
  function sendPick(card, optionId, errorBox) {
    var node = document.getElementById('b-' + card.id);
    var error = errorBox || node.querySelector('.options > .error');
    var note = node.querySelector('.d-foot textarea');
    var before = picks[card.id];
    error.textContent = '';
    picks[card.id] = optionId;   // show it at once; the server's answer confirms it
    showPick(node, card);
    return api('/api/answers', { question: card.id, option: optionId, note: note ? note.value : '' })
      .then(function (answer) {
        picks[card.id] = answer.option;
        notes[card.id] = answer.note || '';
        pickTimes[card.id] = answer.at;
        if (note && note.value.trim() === notes[card.id]) delete noteDrafts[card.id];
        delete noteComments[card.id];
      })
      .catch(function (err) { error.textContent = err.message; picks[card.id] = before; })
      .then(function () {
        Array.prototype.forEach.call(node.querySelectorAll('.option input'), function (r) {
          r.checked = r.value === picks[card.id];
        });
        showPick(node, card); renderNext(); drawNavigation();
      });
  }

  // A rating is a score, or { score, why }.
  function scoreOf(rating) { return typeof rating === 'object' && rating ? rating.score : rating; }
  function whyOf(rating) { return typeof rating === 'object' && rating ? rating.why : ''; }

  // One rating: a button with the scale's name, a 5-segment bar, the score and its anchor word. A click
  // opens what the scale measures, what each score means on it, and the reason for this score.
  function ratingRow(card, option, scale) {
    var rating = option.ratings[scale.key], score = scoreOf(rating), why = whyOf(rating);
    var row = el('div', 'rating');
    row.setAttribute('role', 'listitem');
    var button = el('button', 'r-btn');
    button.type = 'button';
    button.setAttribute('aria-expanded', 'false');
    button.appendChild(el('span', 'r-label', scale.name));
    var bar = el('span', 'r-bar');
    bar.setAttribute('aria-hidden', 'true');
    for (var i = 1; i <= 5; i += 1) bar.appendChild(el('i', i <= score ? 'on' : null));
    button.appendChild(bar);
    button.appendChild(el('b', 'r-num', String(score)));
    button.appendChild(el('span', 'sr', ' of 5, '));
    button.appendChild(el('span', 'r-word', scale.anchors[score - 1]));
    var detail = el('div', 'r-detail');
    detail.id = 'rate-' + card.id + '-' + option.id + '-' + scale.key;
    detail.hidden = true;
    detail.appendChild(el('p', 'scale', scale.name + ': ' + scale.measures));
    detail.appendChild(el('p', 'anchors', scale.anchors.map(function (w, n) { return (n + 1) + ' ' + w; }).join(' · ')));
    detail.appendChild(el('p', 'score', score + ' of 5: ' + scale.anchors[score - 1] + '.' + (why ? ' Why: ' + why + '.' : '')));
    button.setAttribute('aria-controls', detail.id);
    button.addEventListener('click', function () {
      detail.hidden = !detail.hidden;
      button.setAttribute('aria-expanded', String(!detail.hidden));
    });
    row.appendChild(button);
    row.appendChild(detail);
    return row;
  }

  // "Shortcomings": the weakest point first, then every rating of 3 or less with its reason. Always shown.
  function shortcomings(option) {
    var list = [['Weakest point: ', option.weakness]];
    SCALES.forEach(function (scale) {
      var rating = option.ratings[scale.key], score = scoreOf(rating);
      if (score <= 3) list.push([scale.name + ' ' + score + '/5: ', whyOf(rating) || scale.anchors[score - 1]]);
    });
    var box = el('div', 'short');
    var head = el('p', 'short-head', 'Shortcomings · ');
    head.appendChild(el('b', null, String(list.length)));
    box.appendChild(head);
    var ul = el('ul');
    list.forEach(function (x) {
      var li = el('li');
      li.appendChild(el('span', 'k', x[0]));
      li.appendChild(el('span', 'say', x[1]));
      ul.appendChild(li);
    });
    box.appendChild(ul);
    return box;
  }

  // One option: its letter, label, the votes by name, the example, the ratings and its shortcomings.
  // For the leader a click anywhere on the option, outside its buttons and selected text, picks it.
  function renderOption(card, option) {
    var box = el('div', 'option' + (option.id === card.recommended ? ' recommended' : ''));
    box.dataset.option = option.id;
    var idBase = 'opt-' + card.id + '-' + option.id;
    var letter = el('span', 'letter', letterOf(card, option));
    letter.id = idBase + '-letter';
    var label = el('span', 'say option-label', option.label);
    label.id = idBase + '-label';
    if (can.pick) {
      var radio = el('input');
      radio.type = 'radio';
      radio.name = 'pick-' + card.id;
      radio.value = option.id;
      radio.checked = picks[card.id] === option.id;
      radio.setAttribute('aria-labelledby', letter.id + ' ' + label.id);
      radio.addEventListener('change', function () { if (radio.checked) sendPick(card, option.id); });
      box.appendChild(radio);
      box.addEventListener('click', function (e) {
        if (e.target === radio || e.target.closest('button, a, input, textarea') || !getSelection().isCollapsed) return;
        if (!radio.checked) radio.click();
        radio.focus({ preventScroll: true });
      });
    }
    box.appendChild(letter);
    var head = el('span', 'option-head');
    head.appendChild(label);
    if (option.id === card.recommended) head.appendChild(el('small', null, 'Recommended'));
    box.appendChild(head);
    var tally = el('span', 'votes');
    tally.setAttribute('role', 'status');
    box.appendChild(tally);
    box.appendChild(el('span', 'say o-ex', option.example));
    var rates = el('div', 'rates');
    rates.setAttribute('role', 'list');
    rates.setAttribute('aria-label', 'Ratings, 5 is best');
    SCALES.forEach(function (scale) { rates.appendChild(ratingRow(card, option, scale)); });
    box.appendChild(rates);
    box.appendChild(shortcomings(option));
    return box;
  }

  // The votes on one option: the names, and for an invited person a button to vote.
  function showVotes(card, option, error) {
    var tally = document.querySelector('#b-' + CSS.escape(card.id) + ' .option[data-option="' + CSS.escape(option.id) + '"] .votes');
    if (!tally) return;
    tally.textContent = '';
    var cast = votes.filter(function (v) { return v.question === card.id && v.option === option.id; });
    var names = cast.map(function (v) { return v.author; });
    tally.appendChild(el('span', null, !names.length ? 'No votes yet.'
      : names.length + (names.length === 1 ? ' vote: ' : ' votes: ') + names.join(', ')));
    var mine = cast.some(function (v) { return v.by === myLink; });
    if (mine) tally.appendChild(el('span', 'your-vote', 'Your vote'));
    if (!can.vote || mine) return;
    var button = el('button', 'vote', 'Vote for this option');
    button.type = 'button';
    button.addEventListener('click', function () { sendVote(card, option, error, button); });
    tally.appendChild(button);
  }

  function sendVote(card, option, error, button) {
    if (button) button.disabled = true;
    error.textContent = '';
    return api('/api/votes', { question: card.id, option: option.id })
      .then(function () { lastVotes = ''; return refreshVotes(); })
      .catch(function (err) { error.textContent = err.message; if (button) button.disabled = false; });
  }

  function showAllVotes() {
    questions.forEach(function (card) {
      var error = document.querySelector('#b-' + CSS.escape(card.id) + ' .options > .error');
      card.options.forEach(function (o) { showVotes(card, o, error); });
    });
  }

  // The votes of invited people. Every open page follows a new vote without a reload.
  function refreshVotes() {
    return api('/api/votes').then(function (data) {
      var text = JSON.stringify(data.votes);
      if (text === lastVotes) return;
      lastVotes = text;
      votes = data.votes;
      keep(function () { showAllVotes(); drawNavigation(); });
    });
  }

  // The text in a card's note box differs from the note the server holds.
  function noteUnsaved(box, cardId) { return box.value.trim() !== (notes[cardId] || ''); }

  // The leader's optional note with the pick. Only Save sends it: with a pick, Save stores the note with
  // the pick; without one, it posts the note as a comment on the card. A pick also takes the note along.
  // The box says whether its text is saved, from the server's answer.
  function noteBox(card) {
    var foot = el('div', 'd-foot');
    var note = el('textarea');
    note.rows = 1;
    note.setAttribute('aria-label', 'A note with your pick (optional)');
    note.placeholder = 'Add a note to your pick (optional)';
    note.value = card.id in noteDrafts ? noteDrafts[card.id] : notes[card.id] || '';
    var row = el('div', 'note-row');
    var save = el('button', 'save-note', 'Save');
    save.type = 'button';
    save.setAttribute('aria-label', 'Save the note');
    var state = el('span', 'note-state');
    state.setAttribute('role', 'status');
    var error = el('p', 'error');
    error.setAttribute('role', 'alert');
    note.addEventListener('input', function () {
      if (noteUnsaved(note, card.id)) noteDrafts[card.id] = note.value; else delete noteDrafts[card.id];
      delete noteComments[card.id];
      showNoteState(foot.closest('[data-block]'), card);
    });
    save.addEventListener('click', function () {
      noteSaving[card.id] = true;   // one Save at a time, also when a redraw makes a new button
      save.disabled = true;
      error.textContent = '';
      var saved = picks[card.id] ? sendPick(card, picks[card.id], error) : saveNoteAsComment(card, note, error);
      saved.then(function () {
        delete noteSaving[card.id];
        showNoteState(document.getElementById('b-' + card.id), card);
        checkWaitingRound();
      });
    });
    row.appendChild(note);
    row.appendChild(save);
    row.appendChild(state);
    foot.appendChild(row);
    foot.appendChild(error);
    return foot;
  }

  // Without a pick, Save posts the note as a comment on the card, by the comment path. The box then clears.
  function saveNoteAsComment(card, note, error) {
    var text = note.value;
    return postComment('/api/comments', { block: card.id, text: text }, function () {
      if (note.value !== text) return;   // text typed while the comment was sent stays in the box
      note.value = '';
      delete noteDrafts[card.id];
      noteComments[card.id] = true;
    })
      .catch(function (err) { error.textContent = err.message; });
  }

  // "Not saved" while the box differs from the saved note; else when and how the note was saved.
  // Save works only when there is something to save.
  function showNoteState(node, card) {
    var box = node && node.querySelector('.d-foot textarea');
    if (!box) return;
    var unsaved = noteUnsaved(box, card.id);
    var time = pickTimes[card.id] ? clock(pickTimes[card.id]) : '';
    var state = node.querySelector('.note-state');
    state.textContent = unsaved ? 'Not saved'
      : noteComments[card.id] && !box.value ? 'Saved as a comment'
      : notes[card.id] ? (time ? 'Saved ' + time : 'Saved') : '';
    state.dataset.state = unsaved ? 'unsaved' : 'saved';
    node.querySelector('.save-note').disabled = !!noteSaving[card.id] || !unsaved || (!picks[card.id] && !box.value.trim());
  }

  // Named texts of a question card, as a list of a name and its text each.
  function cardTexts(fields, card, kind) {
    var list = el('dl', 'context' + (kind ? ' ' + kind : ''));
    fields.forEach(function (f) {
      list.appendChild(el('dt', null, CARD_NAMES[f] || FIELD_NAMES[f]));
      list.appendChild(el('dd', 'say', card[f]));
    });
    return list;
  }

  // A question card: the state and the importance, the question with its texts, and the lettered options.
  function renderQuestion(card) {
    var u = unit('div', card), node = u.node, body = u.body;
    node.tabIndex = -1;   // "Next open question" and the keys move the focus here
    var head = el('div', 'd-head');
    head.appendChild(el('span', 'chip state', 'Open'));
    var importance = el('span', 'chip imp', card.importance);
    importance.dataset.importance = card.importance.toLowerCase().replace(/ /g, '-');   // its colour
    head.appendChild(importance);
    body.appendChild(head);
    markNew(node, card, head);
    if (can.show_me) showMeControl(card, head, body);
    // A card opens with its context, then the question, then what the pick changes. A card of an older
    // round has no context: it shows the question, then its problem, what you decide and why it matters.
    if (card.context) {
      body.appendChild(cardTexts(['context'], card, 'stacked'));
      body.appendChild(el('h3', 'say', card.title));
      body.appendChild(cardTexts(['changes'], card, 'stacked'));
    } else {
      body.appendChild(el('h3', 'say', card.title));
      body.appendChild(cardTexts(['problem', 'decide', 'why'], card));
    }
    var options = el('div', 'options');
    options.setAttribute('role', can.pick ? 'radiogroup' : 'group');
    options.setAttribute('aria-label', 'Options for: ' + card.title);
    options.appendChild(el('p', 'hint', can.vote ? 'Invited people vote. Votes are advice. The leader\'s pick decides.'
      : 'On every scale, 5 is best. Click a rating for its meaning. Votes are advice; the leader\'s pick decides.'));
    var error = el('p', 'error');
    error.setAttribute('role', 'alert');
    card.options.forEach(function (o) { options.appendChild(renderOption(card, o)); });
    options.appendChild(error);
    body.appendChild(options);
    var foot = can.pick ? noteBox(card) : el('div', 'd-foot');
    var pick = el('p', 'pick');
    pick.setAttribute('role', 'status');
    foot.insertBefore(pick, foot.firstChild);
    body.appendChild(foot);
    showPick(node, card);
    questions.push(card);
    return node;
  }

  // "Show me" on a card: the leader asks Claude for a diagram, one mockup or three mockup options.
  // Like an ask, it wakes Claude; the picture comes under the card.
  function showMeControl(card, head, body) {
    var toggle = el('button', 'ghost show-me', 'Show me');
    toggle.type = 'button';
    toggle.setAttribute('aria-expanded', 'false');
    toggle.setAttribute('aria-label', 'Show me: ask Claude for a picture of this question');
    var choices = el('div', 'show-choices');
    choices.id = 'show-' + card.id;
    choices.hidden = true;
    toggle.setAttribute('aria-controls', choices.id);
    choices.setAttribute('role', 'group');
    choices.setAttribute('aria-label', 'Show me as');
    var error = el('p', 'error');
    error.setAttribute('role', 'alert');
    SHOW_ME.forEach(function (c) {
      var b = el('button', null, c[1]);
      b.type = 'button';
      b.addEventListener('click', function () {
        b.disabled = true;
        error.textContent = '';
        api('/api/show-me', { question: card.id, choice: c[0] })
          .then(function () {
            choices.hidden = true;
            toggle.setAttribute('aria-expanded', 'false');
            toggle.focus();
            return refreshPictures();
          })
          .catch(function (err) { error.textContent = err.message; })
          .then(function () { b.disabled = false; });
      });
      choices.appendChild(b);
    });
    choices.appendChild(error);
    toggle.addEventListener('click', function () {
      choices.hidden = !choices.hidden;
      toggle.setAttribute('aria-expanded', String(!choices.hidden));
    });
    head.appendChild(toggle);
    body.appendChild(choices);
  }

  // On a question card, before its options: Claude's pictures of it, each marked New in the round it
  // came, and the Show me requests that still wait for Claude. The reader sees them before choosing.
  function drawPictures() {
    questions.forEach(function (card) {
      var node = document.getElementById('b-' + card.id);
      var body = node && node.querySelector(':scope > .body');
      if (!body) return;
      var old = body.querySelector(':scope > .pictures');
      if (old) old.remove();
      var pictures = showMe.pictures.filter(function (p) { return p.question === card.id && p.round <= shownRound; });
      var waiting = showMe.requests.filter(function (r) { return r.question === card.id && r.state === 'waiting'; });
      if (!pictures.length && !waiting.length) return;
      var box = el('div', 'pictures');
      pictures.forEach(function (p) { box.appendChild(renderPicture(p)); });
      waiting.forEach(function (r) {
        var line = el('div', 'picture waiting-for');
        line.setAttribute('role', 'note');
        var choice = SHOW_ME.filter(function (c) { return c[0] === r.choice; })[0];
        line.appendChild(el('p', 'q', (r.by === myLink ? 'You' : r.author) + ' asked for ' + (choice ? choice[2] : r.choice) + '.'));
        line.appendChild(el('p', 'waiting', 'Waiting for Claude'));
        if (can.dismiss_show_me) line.appendChild(dismissButton(r));
        box.appendChild(line);
      });
      body.insertBefore(box, body.querySelector(':scope > .options'));
    });
  }

  // The leader dismisses a Show me request that still waits, for example a mockup no longer needed.
  function dismissButton(r) {
    var b = el('button', 'ghost dismiss', 'Dismiss');
    b.type = 'button';
    b.setAttribute('aria-label', 'Dismiss this request');
    b.addEventListener('click', function () {
      b.disabled = true;
      api('/api/show-me/' + encodeURIComponent(r.id) + '/dismiss', {})
        .then(refreshPictures)
        .catch(function (err) { b.disabled = false; b.title = err.message; });
    });
    return b;
  }

  // What the line above a picture says: who made it, and whether it answers a request.
  function pictureLine(p) {
    if (p.kind !== 'mockups') return p.request ? 'Claude shows it as a diagram' : 'Claude added a diagram';
    var n = p.mockups.length;
    if (p.request) return n === 3 ? 'Claude shows three mockup options' : 'Claude shows it as a mockup';
    return n === 1 ? 'Claude added a mockup' : 'Claude added ' + n + ' mockups';
  }

  // One of Claude's pictures of a card, a diagram or mockups: sepia, so it never reads as the document.
  function renderPicture(p) {
    var fig = el('figure', 'picture');
    var who = el('p', 'who');
    // New in the round it came in; a picture added after the submit is new in the next round, where it is read.
    if (p.round === shownRound || (p.after_submit && p.round === shownRound - 1)) who.appendChild(el('span', 'mark', 'New'));
    var mini = el('span', 'mini', 'C');
    mini.setAttribute('aria-hidden', 'true');
    who.appendChild(mini);
    who.appendChild(document.createTextNode(pictureLine(p)));
    fig.appendChild(who);
    if (p.kind === 'mockups') {
      fig.classList.add('mockups');
      var row = el('div', 'mockup-row');
      p.mockups.forEach(function (m) { row.appendChild(renderMockup(m)); });
      fig.appendChild(row);
      return fig;
    }
    fig.appendChild(el('p', 'diagram-title', p.title));
    fig.appendChild(drawingOf(p));
    if (p.caption) fig.appendChild(el('figcaption', 'caption', p.caption));
    return fig;
  }

  // One mockup: its screenshot as a plain image, never the mockup itself, and Open live.
  // A click on the screenshot opens it full size. Without a screenshot, Open live is all there is.
  function renderMockup(m) {
    var item = el('div', 'mockup');
    item.appendChild(el('p', 'mockup-title', m.title));
    if (m.screenshot) {
      var zoom = el('button', 'shot-open');
      zoom.type = 'button';
      zoom.setAttribute('aria-label', 'Show the screenshot of ' + m.title + ' full size');
      zoom.appendChild(screenshot(m, 'lazy'));
      zoom.addEventListener('click', function () { openScreenshot(m); });
      item.appendChild(zoom);
    }
    if (m.caption) item.appendChild(el('p', 'caption', m.caption));
    var open = el('button', 'open-live', 'Open live');
    open.type = 'button';
    open.setAttribute('aria-label', 'Open live: ' + m.title);
    open.addEventListener('click', function () { openLive(m); });
    item.appendChild(open);
    return item;
  }

  function screenshot(m, loading) {
    var img = el('img', 'shot');
    img.src = base + m.screenshot;
    img.alt = 'Screenshot of ' + m.title;
    img.loading = loading;
    img.decoding = 'async';
    return img;
  }

  // A mockup's screenshot at its full size, in a dialog that scrolls when the image is larger than the
  // screen. Esc, Close or a click outside the dialog closes it.
  function openScreenshot(m) {
    var dialog = document.getElementById('shot-dialog');
    dialog.textContent = '';
    var head = el('div', 'live-head');
    head.appendChild(el('h2', null, m.title));
    var close = el('button', null, 'Close');
    close.type = 'button';
    close.addEventListener('click', function () { dialog.close(); });
    head.appendChild(close);
    dialog.appendChild(head);
    var view = el('div', 'shot-view');
    view.appendChild(screenshot(m, 'eager'));
    dialog.appendChild(view);
    dialog.onclose = function () { dialog.textContent = ''; };
    if (!dialog.open) dialog.showModal();
    close.focus();
  }

  // A click on the shade around a modal dialog lands on the dialog element itself, outside its box.
  function closeOnClickOutside(dialog) {
    dialog.addEventListener('click', function (e) {
      if (e.target !== dialog) return;
      var r = dialog.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) dialog.close();
    });
  }

  // Open live: the mockup runs only in a locked frame (ADR-0008). sandbox="allow-scripts" without
  // allow-same-origin gives it an opaque origin, so it cannot read this page, its data or the link in
  // its address; the server sends the same sandbox as the mockup's own policy. The frame is removed on
  // close, so a mockup never runs in the background.
  function openLive(m) {
    var dialog = document.getElementById('live-dialog');
    dialog.textContent = '';
    var head = el('div', 'live-head');
    head.appendChild(el('h2', null, m.title));
    var close = el('button', 'close-live', 'Close');
    close.type = 'button';
    close.addEventListener('click', function () { dialog.close(); });
    head.appendChild(close);
    dialog.appendChild(head);
    dialog.appendChild(el('p', 'hint', 'A locked frame: the mockup cannot see this page or your link.'));
    var frame = document.createElement('iframe');
    frame.setAttribute('sandbox', 'allow-scripts');
    frame.setAttribute('referrerpolicy', 'no-referrer');
    frame.title = m.title;
    frame.src = base + m.live;
    dialog.appendChild(frame);
    dialog.onclose = function () { dialog.textContent = ''; };
    if (!dialog.open) dialog.showModal();
    close.focus();
  }

  function refreshPictures() {
    return api('/api/pictures').then(function (data) {
      var text = JSON.stringify(data);
      if (text === lastPictures) return;
      lastPictures = text;
      showMe = data;
      keep(drawPictures);
    });
  }

  function openQuestions() {
    return questions.filter(function (card) { return !pickedOption(card); });
  }

  // "Next open question" in the sticky bar: the count, and a visit to each unanswered card in turn.
  function renderNext() {
    var slot = document.getElementById('next-question');
    if (!slot) return;
    slot.textContent = '';
    if (!questions.length || reviewClosed) return;
    var open = openQuestions();
    if (!open.length) {
      slot.appendChild(el('p', 'done', 'Every question has an answer.'));
      return;
    }
    var next = el('button', null, 'Next open question (' + open.length + ' open)');
    next.type = 'button';
    next.addEventListener('click', function () {
      var from = questions.map(function (c) { return c.id; }).indexOf(lastVisited);
      var later = open.filter(function (c) { return questions.indexOf(c) > from; });
      goToCard((later[0] || open[0]).id);
    });
    slot.appendChild(next);
  }

  // Show a question card in the Review tab, in the middle of the screen, with the focus on it.
  function goToCard(id) {
    selectTab(document.getElementById('tab-review'));
    var node = document.getElementById('b-' + id);
    if (!node) return;
    lastVisited = id;
    node.scrollIntoView({ block: 'center' });
    node.focus({ preventScroll: true });
  }

  function renderSection(block) {
    var s = el('section', 'section');
    s.id = 'b-' + block.id;
    s.dataset.block = block.id;
    var head = el('div', 'sec-head');
    var title = el('h2', 'say', block.title || '');
    head.appendChild(title);
    head.appendChild(el('div', 'gut'));
    s.appendChild(head);
    markNew(s, block, title);
    blockOrder.push(block.id);
    sectionOf[block.id] = block.id;
    String(block.text || '').split(/\n\s*\n/).forEach(function (para) {
      if (para.trim()) s.appendChild(el('p', 'say sec-text', para.trim()));
    });
    var list = null;
    (block.blocks || []).forEach(function (b) {
      blockOrder.push(b.id);
      sectionOf[b.id] = block.id;
      if (b.type === 'item') {
        if (!list) { list = el('ul', 'items'); s.appendChild(list); }
        list.appendChild(renderItem(b));
      } else if (b.type === 'paragraph') {
        list = null;
        s.appendChild(renderItem(b));
      } else if (b.type === 'question') {
        list = null;
        s.appendChild(renderQuestion(b));
      } else if (b.type === 'diagram') {
        list = null;
        s.appendChild(renderDiagram(b));
      }
    });
    return s;
  }

  function renderMessage(m, cls, kind) {
    var n = el('div', cls);
    var by = el('p', 'by');
    var mini = el('span', 'mini', m.role === 'claude' ? 'C' : initials(m.author));
    mini.setAttribute('aria-hidden', 'true');
    by.appendChild(mini);
    by.appendChild(el('span', 'who', m.author));
    var label = kind || MESSAGE_KIND[m.kind];
    by.appendChild(el('span', 'when', ' · ' + (label ? label + ', ' : '') + 'round ' + m.round));
    n.appendChild(by);
    n.appendChild(el('p', 'said', m.text));
    return n;
  }

  var STATUS = { included: 'In the final input', not_included: 'Not included' };
  var MESSAGE_KIND = { ask: 'asked Claude', clarification: 'clarification' };

  // A message of a thread is a chat bubble: the reader's own on the right, everyone else's on the
  // left, and Claude's in sepia.
  function bubbleClass(m) {
    return (m.by === myLink ? ' mine' : '') + (m.role === 'claude' ? ' from-claude' : '');
  }

  // A comment and its replies, as the rail shows it.
  function renderComment(c) {
    var card = el('article', 'comment');
    if (c.quote) card.appendChild(el('blockquote', 'quote', c.quote));
    card.appendChild(renderMessage(c, 'message' + bubbleClass(c), c.note ? 'note on the pick' : ''));
    if (STATUS[c.status]) card.appendChild(el('p', 'status ' + c.status, STATUS[c.status]));
    c.replies.forEach(function (r) { card.appendChild(renderMessage(r, 'message reply' + bubbleClass(r))); });
    return card;
  }

  // Whether Claude has replied to the last message of a thread. The server works it out.
  var THREAD_STATE = { waiting: 'Waiting for Claude', answered: 'Answered' };

  function stateChip(c) {
    var chip = el('span', 'thread-state', THREAD_STATE[c.state]);
    chip.dataset.state = c.state;
    return chip;
  }

  // The reply box of a thread. Text that is not sent yet survives every redraw.
  function replyForm(c) {
    var form = el('form', 'reply-form');
    var box = el('textarea');
    box.required = true;
    box.setAttribute('aria-label', 'Your reply to ' + c.author);
    box.placeholder = 'Reply…';
    box.value = replyDrafts[c.id] || '';
    box.addEventListener('input', function () { replyDrafts[c.id] = box.value; });
    var send = el('button', null, 'Reply');
    send.type = 'submit';
    var row = el('div', 'actions');
    row.appendChild(send);
    var error = el('p', 'error');
    error.setAttribute('role', 'alert');
    form.appendChild(box);
    form.appendChild(row);
    form.appendChild(error);
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      send.disabled = true;
      error.textContent = '';
      api('/api/comments/' + encodeURIComponent(c.id) + '/replies', { text: box.value })
        .then(function () {
          delete replyDrafts[c.id];
          seen[c.id] = messagesOf(c).length + 1;   // the reader's own reply is not new to them
          return refreshComments();
        })
        .catch(function (err) { error.textContent = err.message; send.disabled = false; });
    });
    return form;
  }

  // Where a note's thread is: the section of its card, and whose note it is.
  function noteAnchor(c) {
    var section = blocksById[sectionOf[c.block]];
    return (section ? (section.title || section.id) + ' · ' : '') +
      (c.by === myLink ? 'your note on the pick' : 'the leader\'s note on the pick');
  }

  // One thread in the rail: where it is, the comment, its replies, and the reply box.
  function threadOf(c) {
    var t = el('article', 'thread');
    t.dataset.thread = c.id;
    t.dataset.for = c.block;
    if (c.block === activeBlock && (!activeThread || activeThread === c.id)) t.dataset.active = '';
    var head = el('button', 't-anchor');
    head.type = 'button';
    head.appendChild(el('span', 'where', c.note ? noteAnchor(c) : anchorName(c.block)));
    if (THREAD_STATE[c.state]) head.appendChild(stateChip(c));
    if (unreadIn(c)) {
      head.appendChild(el('span', 'unread-dot'));
      head.appendChild(el('span', 'sr', ' (new)'));
    }
    head.addEventListener('click', function () { activate(c.block, c.id, true); });
    t.appendChild(head);
    t.appendChild(renderComment(c));
    if (can.reply) t.appendChild(replyForm(c));
    return t;
  }

  // The threads in the rail, in document order, and the comments whose block left the document.
  function drawThreads() {
    var list = document.getElementById('thread-list');
    list.textContent = '';
    var inDoc = {};
    blockOrder.forEach(function (id) {
      inDoc[id] = true;
      var on = commentsOn(id);
      on.forEach(function (c) { list.appendChild(threadOf(c)); });
      // The "+" marker shows only on a block without comments; the open block offers one more here.
      if (id === activeBlock && on.length && can.comment && !(composing && composing.block === id)) {
        var more = el('button', 'new-comment', 'New comment on this ' + (KIND[blocksById[id].type] || 'item'));
        more.type = 'button';
        more.addEventListener('click', function () { openComposer(id, ''); });
        list.appendChild(more);
      }
    });
    var unread = comments.filter(function (c) { return inDoc[c.block] && unreadIn(c); }).length;
    document.getElementById('thread-count').textContent = comments.length ? String(comments.length) : '';
    document.getElementById('threads-head').textContent = !comments.length
      ? (can.comment ? 'No comments yet. Click + next to an item, or select words in it.' : 'No comments yet.')
      : 'In document order' + (unread ? ' · ' + unread + ' new' : '');
    // Folded at the end of the rail, so they do not push the threads of the document down. The
    // element stays from one redraw to the next, so it keeps the reader's choice to open it.
    var earlier = document.getElementById('earlier'), earlierList = document.getElementById('earlier-list');
    earlierList.textContent = '';
    var left = comments.filter(function (c) { return !inDoc[c.block]; });
    earlier.hidden = left.length === 0;
    earlier.querySelector('summary').textContent = 'Earlier comments · ' + left.length;
    left.forEach(function (c) {
      earlierList.appendChild(el('p', 'hint', 'On item ' + c.block + ', round ' + c.round + ', no longer in the document'));
      earlierList.appendChild(renderComment(c));
    });
  }

  // Everything that follows the comments: the markers, the highlight, the threads, and the left rail.
  function drawConversations() {
    Array.prototype.forEach.call(document.querySelectorAll('#doc [data-block]'), function (node) {
      drawMarker(node);
      drawExplains(node);
      node.toggleAttribute('data-active', node.dataset.block === activeBlock && !!activeBlock);
    });
    drawThreads();
    drawNoteReplies();
    drawNavigation();
  }

  // The thread that the leader's note on the current pick of a card became, once Claude replied to it.
  function noteThreadOf(card) {
    if (!notes[card.id]) return null;
    return comments.filter(function (c) {
      return c.note && c.block === card.id && c.note.round === pickRounds[card.id];
    })[0] || null;
  }

  // Claude's reply to the note on a pick, under the note on the card, in sepia. A card without a note
  // box (a submitted round, or a reader who does not pick) shows the note itself first.
  function drawNoteReplies() {
    questions.forEach(function (card) {
      var node = document.getElementById('b-' + card.id);
      if (!node) return;
      var old = node.querySelector('.note-reply');
      if (old) old.remove();
      var thread = noteThreadOf(card);
      var answers = thread ? thread.replies.filter(function (r) { return r.role === 'claude'; }) : [];
      if (!answers.length) return;
      var mine = thread.by === myLink;
      var box = el('div', 'note-reply');
      if (!node.querySelector('.d-foot textarea')) {
        var said = el('p', 'note-said');
        said.appendChild(el('span', 'note-label', mine ? 'Your note' : 'The leader\'s note'));
        said.appendChild(el('span', null, thread.text));
        box.appendChild(said);
      }
      var answer = renderMessage(answers[answers.length - 1], 'note-answer message from-claude',
                                 mine ? 'replied to your note' : 'replied to the leader\'s note');
      answer.setAttribute('role', 'note');
      var open = el('button', 'link', can.reply ? 'Reply' : 'Open the thread');
      open.type = 'button';
      open.addEventListener('click', function () {
        openRail('threads');
        activate(card.id, thread.id, false);
        var t = document.querySelector('#thread-list .thread[data-thread="' + CSS.escape(thread.id) + '"]');
        revealInRail(t);
        var reply = t && t.querySelector('textarea');
        if (reply) reply.focus({ preventScroll: true });
      });
      answer.appendChild(open);
      box.appendChild(answer);
      node.querySelector('.d-foot').appendChild(box);
    });
  }

  function refreshComments() {
    return api('/api/comments').then(function (data) {
      var text = JSON.stringify(data.comments);
      if (text === lastComments) return;
      lastComments = text;
      comments = data.comments;
      hearComments(comments);
      keep(drawConversations);
    });
  }

  // What needs this reader: a question that waits for their pick or their vote, or a comment that is new to them.
  function needsYou(id) {
    var b = blocksById[id];
    if (b && b.type === 'question') {
      if (can.pick && !picks[id]) return true;
      if (can.vote && !votes.some(function (v) { return v.question === id && v.by === myLink; })) return true;
    }
    return commentsOn(id).some(function (c) { return unreadIn(c) > 0; });
  }

  function isNew(id) { return !!(newBlocks[id] || updatedBlocks[id]); }

  // The left rail and the progress in the top bar.
  function drawNavigation() {
    drawFilters();
    drawOutline();
    drawProgress();
  }

  function drawFilters() {
    // Every count is of units: items, paragraphs, questions and diagrams. A section shows its own
    // comments on its marker.
    var units = Array.prototype.slice.call(document.querySelectorAll('#doc .unit'));
    var needs = 0;
    units.forEach(function (node) {
      var on = needsYou(node.dataset.block);
      node.toggleAttribute('data-needs', on);
      if (on) needs += 1;
    });
    var counts = { needs: needs, all: units.length,
                   'new': units.filter(function (n) { return isNew(n.dataset.block); }).length };
    Array.prototype.forEach.call(document.querySelectorAll('#filters button'), function (b) {
      var count = b.querySelector('.count');
      count.textContent = String(counts[b.dataset.filter]);
      count.toggleAttribute('data-zero', counts[b.dataset.filter] === 0);   // grey: nothing to see
      b.setAttribute('aria-pressed', String(b.dataset.filter === filter));
      if (b.dataset.filter === 'new') b.querySelector('.label').textContent = 'New in round ' + shownRound;
    });
    document.getElementById('doc').dataset.filter = filter;
  }

  // The outline: each section, with a dot for an open question, for something new, and for comments.
  function drawOutline() {
    var toc = document.getElementById('toc');
    toc.textContent = '';
    blockOrder.filter(function (id) { return sectionOf[id] === id; }).forEach(function (id) {
      var inside = blockOrder.filter(function (b) { return sectionOf[b] === id; });
      var link = el('a');
      link.href = '#b-' + id;
      link.appendChild(el('span', null, blocksById[id].title || id));
      var dots = el('span', 'dots');
      [['open', 'open question', inside.some(function (b) {
          return blocksById[b].type === 'question' && !picks[b]; })],
       ['new', 'new in this round', inside.some(isNew)],
       ['thread', 'has comments', inside.some(function (b) { return commentsOn(b).length > 0; })]
      ].forEach(function (d) {
        if (!d[2]) return;
        dots.appendChild(el('span', 'dot ' + d[0]));
        dots.appendChild(el('span', 'sr', ', ' + d[1]));
      });
      link.appendChild(dots);
      link.addEventListener('click', function () {
        var outline = document.getElementById('outline');
        if (outline.matches(':popover-open')) outline.hidePopover();
      });
      var item = el('li');
      item.appendChild(link);
      toc.appendChild(item);
    });
    followScroll();
  }

  // The outline marks the section the reader is in.
  function followScroll() {
    var line = (parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--bar-h')) || 0) + 48;
    var here = null;
    Array.prototype.forEach.call(document.querySelectorAll('#doc > .section'), function (s) {
      if (!here || s.getBoundingClientRect().top <= line) here = s;
    });
    Array.prototype.forEach.call(document.querySelectorAll('#toc a'), function (a) {
      if (here && a.getAttribute('href') === '#' + here.id) a.setAttribute('aria-current', 'location');
      else a.removeAttribute('aria-current');
    });
  }

  // The progress in the top bar: how many questions have a pick.
  function drawProgress() {
    var slot = document.getElementById('progress');
    slot.textContent = '';
    slot.hidden = !questions.length;
    if (!questions.length) return;
    var decided = questions.length - openQuestions().length;
    // Drawn, not a native <progress>: Firefox shows the empty track of one in a near-white colour.
    var meter = el('span', 'meter');
    meter.setAttribute('role', 'progressbar');
    meter.setAttribute('aria-label', 'Questions decided');
    meter.setAttribute('aria-valuemin', '0');
    meter.setAttribute('aria-valuemax', String(questions.length));
    meter.setAttribute('aria-valuenow', String(decided));
    var fill = el('span', 'fill');
    fill.style.width = (100 * decided / questions.length) + '%';
    meter.appendChild(fill);
    slot.appendChild(meter);
    slot.appendChild(el('span', null, decided + ' of ' + questions.length + ' decided'));
  }

  // The invited people in the top bar, each with a done mark. Only the leader receives this list.
  function drawReviewers() {
    var list = document.getElementById('reviewers');
    list.textContent = '';
    var invited = people.filter(function (p) { return p.role === 'invited'; });
    list.hidden = !invited.length;
    invited.forEach(function (p) {
      var item = el('li');
      item.title = p.name + (p.done ? ', done reviewing' : ', still reviewing') + (p.present ? ', on the page now' : '');
      item.appendChild(el('span', null, initials(p.name)));
      item.firstChild.setAttribute('aria-hidden', 'true');
      item.appendChild(el('span', 'sr', p.name + ': ' + (p.done ? 'done reviewing' : 'still reviewing')));
      item.toggleAttribute('data-done', !!p.done);
      list.appendChild(item);
    });
  }

  function initials(name) {
    return String(name).split(/\s+/).filter(Boolean).slice(0, 2).map(function (w) { return w[0]; }).join('').toUpperCase();
  }

  // The state of the round, for everyone; the leader also gets the buttons that change it.
  function renderRoundState(state) {
    var slot = document.getElementById('round-state');
    if (!slot || !state.round) return;
    var key = [state.comments, state.blind, state.submitted, state.finished, !!state.closed,
      JSON.stringify(state.next_round)].join();
    if (slot.firstChild && key === shownRoundState) return;
    shownRoundState = key;
    slot.textContent = '';
    var choiceSlot = document.getElementById('next-round');
    var buttons = document.getElementById('round-buttons');   // in the "Round options" popover, next to the state
    choiceSlot.textContent = '';
    buttons.textContent = '';
    if (state.finished || state.closed) {
      slot.appendChild(el('p', null, 'The review is ' + (state.finished ? 'finished' : 'closed') +
        '. You can read the page; nobody comments, votes or picks now.'));
      return;
    }
    var said = state.submitted ? 'Round ' + state.round + ' is submitted. Claude answers it in the next round.'
      : state.comments === 'closed' ? 'Comments are closed. Only the leader writes.' : 'Comments are open.';
    if (state.blind) said += ' This round is blind. Each invited person sees only their own comments.';
    slot.appendChild(el('p', null, said));
    var error = el('p', 'error');
    error.setAttribute('role', 'alert');
    if (state.submitted) {
      if (can.keep_state && state.next_round && choiceSlot) renderNextRoundChoice(choiceSlot, state, error);
      slot.appendChild(error);
      return;
    }
    function button(label, change) {
      var b = el('button', null, label);
      b.type = 'button';
      b.addEventListener('click', function () {
        b.disabled = true;
        change.round = state.round;
        api('/api/round', change)
          .then(function (now) {
            state.comments = now.comments;
            state.blind = now.blind;
            renderRoundState(state);
          })
          .catch(function (err) { error.textContent = err.message; b.disabled = false; });
      });
      buttons.appendChild(b);
    }
    if (can.close_comments) {
      if (state.comments === 'closed') button('Reopen comments', { comments: 'open' });
      else button('Close comments', { comments: 'closed' });
    }
    if (can.blind) {
      if (state.blind) button('End blind', { blind: false });
      else button('Make this round blind', { blind: true });
    }
    if (can.keep_state && state.next_round && choiceSlot) renderNextRoundChoice(choiceSlot, state, error);
    slot.appendChild(error);
  }

  // The leader's choice for the next round. Without it, the next round starts open and not blind.
  function renderNextRoundChoice(slot, state, error) {
    var box = el('fieldset', 'next-round');
    box.appendChild(el('legend', null, 'In the next round:'));
    function choice(name, label, checked, change) {
      var line = el('label');
      var input = el('input');
      input.type = 'checkbox';
      input.name = name;
      input.checked = checked;
      input.addEventListener('change', function () {
        input.disabled = true;
        var payload = change(input.checked);
        payload.round = state.round;
        api('/api/round/next', payload)
          .then(function (now) {
            error.textContent = '';
            state.next_round = now.next_round;
            renderRoundState(state);
            var again = slot.querySelector('input[name="' + name + '"]');   // keep the focus where it was
            if (again) again.focus();
          })
          .catch(function (err) { error.textContent = err.message; input.checked = !input.checked; input.disabled = false; });
      });
      line.appendChild(input);
      line.appendChild(document.createTextNode(' ' + label));
      box.appendChild(line);
    }
    choice('keep-closed', 'Keep comments closed', state.next_round.comments === 'closed',
      function (on) { return { comments: on ? 'closed' : 'open' }; });
    choice('keep-blind', 'Keep the round blind', state.next_round.blind, function (on) { return { blind: on }; });
    slot.appendChild(box);
  }

  // The leader's final input: the text box that Claude's draft fills, the points the text left out,
  // and a preview of exactly what Claude receives when the leader submits.
  function buildFinal() {
    var panel = document.getElementById('final');
    panel.textContent = '';
    var parts = { title: el('h2', null, 'Final input'), hint: el('p', 'hint'), box: el('textarea'),
                  save: el('button', null, 'Save'), error: el('p', 'error'), points: el('ul', 'points'),
                  preview: el('pre', 'preview'), empty: el('p', 'hint', 'Claude receives no text yet.') };
    parts.box.rows = 8;
    parts.box.setAttribute('aria-label', 'Your final input');
    parts.save.type = 'button';
    parts.save.addEventListener('click', function () {
      parts.save.disabled = true;
      parts.error.textContent = '';
      saveFinal()
        .catch(function (err) { parts.error.textContent = err.message; })
        .then(function () { parts.save.disabled = false; });
    });
    parts.error.setAttribute('role', 'alert');
    var row = el('div', 'actions');
    row.appendChild(parts.save);
    [parts.title, parts.hint, parts.box, row, parts.error, el('h3', null, 'Points your input left out'),
     parts.points, el('h3', null, 'Preview: exactly what Claude receives'), parts.empty, parts.preview]
      .forEach(function (n) { panel.appendChild(n); });
    panel.hidden = false;
    return parts;
  }

  function saveFinal() {
    return api('/api/final', { round: shownRound, text: finalParts.box.value }).then(showFinal);
  }

  var POINT_STATE = { open: 'Open', added: 'Added to your input', dismissed: 'Dismissed' };

  function leftOutPoint(point, submitted) {
    var row = el('li', 'point ' + point.state);
    row.appendChild(el('span', 'said', point.text));
    var said = POINT_STATE[point.state];
    if (point.from === 'check') said += ' · found by the left-out check';
    row.appendChild(el('span', 'state', said));
    if (submitted) return row;
    function decide(label, state) {
      var b = el('button', state === 'added' ? 'primary' : null, label);
      b.type = 'button';
      b.addEventListener('click', function () {
        b.disabled = true;
        finalParts.error.textContent = '';
        api('/api/final/left-out/' + encodeURIComponent(point.id), { round: shownRound, state: state })
          .then(showFinal)
          .catch(function (err) { finalParts.error.textContent = err.message; b.disabled = false; });
      });
      row.appendChild(b);
    }
    if (point.state === 'open') {
      decide('Add to my input', 'added');
      decide('Dismiss', 'dismissed');
    } else {
      decide('Undo', 'open');
    }
    return row;
  }

  function showFinal(final) {
    if (!finalParts) finalParts = buildFinal();   // a render since the request started drops the old panel
    var key = JSON.stringify(final);
    if (key === finalShown) return;
    finalShown = key;
    var parts = finalParts;
    parts.title.textContent = final.submitted ? 'Final input of round ' + final.round + ' (submitted)' : 'Final input';
    parts.hint.textContent = final.submitted ? 'Claude received the preview below.'
      : !final.started ? 'Close comments, then ask Claude in the terminal to draft the final input. ' +
        'Claude writes a summary of all comments here. You can also write it yourself.'
      : 'Edit the text. Then add or dismiss each point that your input left out.';
    if (parts.box.value === finalSaved) parts.box.value = final.text;   // keep text that is not saved yet
    finalSaved = final.text;
    parts.box.readOnly = final.submitted;
    parts.save.hidden = final.submitted;
    parts.points.textContent = '';
    if (!final.left_out.length) parts.points.appendChild(el('li', 'hint', 'No points left out.'));
    final.left_out.forEach(function (p) { parts.points.appendChild(leftOutPoint(p, final.submitted)); });
    parts.preview.textContent = final.preview;
    parts.preview.hidden = !final.preview;
    parts.empty.hidden = !!final.preview;
  }

  function refreshFinal() {
    var panel = document.getElementById('final');
    if (!can.read_final || !shownRound) { panel.hidden = true; return Promise.resolve(); }
    return api('/api/final').then(function (final) {
      // The final input of a newer round waits for that round, or the box would take its text as saved.
      if (final.round !== shownRound) return;
      keep(function () { showFinal(final); });
    });
  }

  // "I'm done reviewing" for an invited person, and the mark that says they are done.
  function renderDone(state) {
    var slot = document.getElementById('done-mark');
    if (!slot || !state.round) return;
    var key = [state.done, !!can.done].join();
    if (key === shownDone) return;
    shownDone = key;
    slot.textContent = '';
    if (!state.done && !can.done) return;
    var error = el('p', 'error');
    error.setAttribute('role', 'alert');
    function mark(done, label) {
      var b = el('button', done ? 'primary' : null, label);
      b.type = 'button';
      b.addEventListener('click', function () {
        b.disabled = true;
        api('/api/done', { round: state.round, done: done })
          .then(function (now) { state.done = now.done; renderDone(state); })
          .catch(function (err) { error.textContent = err.message; b.disabled = false; });
      });
      slot.appendChild(b);
    }
    if (state.done) {
      slot.appendChild(el('p', 'done', 'You are done reviewing round ' + state.round + '.'));
      if (can.done) mark(false, 'Undo');
    } else {
      mark(true, 'I\'m done reviewing');
    }
    slot.appendChild(error);
  }

  // The top bar: "Next open question", the round state with the leader's buttons, the done mark of an
  // invited person, the reload notice, and the one main action of the leader: "Submit round to Claude".
  function renderBar(state) {
    var bar = document.getElementById('bar');
    var line = bar.querySelector('.bar-line');
    Array.prototype.forEach.call(bar.querySelectorAll('.submit-part'), function (n) { n.remove(); });
    ['reload', 'next-question', 'round-state', 'round-buttons', 'next-round', 'done-mark'].forEach(function (id) {
      var slot = document.getElementById(id);
      slot.textContent = '';
      delete slot.dataset.said;
    });
    renderNext();
    shownRoundState = '';
    renderRoundState(state);
    shownDone = '';
    renderDone(state);
    if (!can.submit || !state.round || state.finished || state.closed) return;
    var error = el('p', 'error submit-part');
    error.setAttribute('role', 'alert');
    line.appendChild(error);
    function showSubmitted() {
      line.insertBefore(el('p', 'done submit-part', 'Submitted. Claude is working on the next round.'), error);
    }
    if (state.submitted) return showSubmitted();
    var submit = el('button', 'primary submit-part', 'Submit round to Claude');
    submit.type = 'button';
    submit.id = 'submit-round';
    submit.addEventListener('click', function () {
      submit.disabled = true;
      error.textContent = '';
      // Text in the final-input box that is not saved yet is saved first, so the dialog shows it.
      var saved = finalParts && finalParts.box.value !== finalSaved ? saveFinal() : Promise.resolve();
      saved
        .then(function () { return can.read_final ? api('/api/final') : null; })
        .then(function (final) {
          openSubmitDialog(state, final, function () { submit.remove(); showSubmitted(); });
        })
        .catch(function (err) { error.textContent = err.message; })
        .then(function () { submit.disabled = false; });
    });
    bar.insertBefore(submit, line);
  }

  // The submit dialog: exactly what Claude receives (the picks, with their notes, and the final input),
  // and a warning about each question without a pick. Its Submit sends the round; "Keep reviewing" does not.
  function openSubmitDialog(state, final, done) {
    var dialog = document.getElementById('submit-dialog');
    dialog.textContent = '';
    dialog.appendChild(el('h2', null, 'Submit round ' + state.round + ' to Claude'));
    dialog.appendChild(el('p', 'hint', 'Claude receives exactly this. Then Claude answers in round ' + (state.round + 1) + '.'));
    dialog.appendChild(el('h3', null, 'Your picks'));
    var list = el('ul', 'staged');
    questions.forEach(function (card) {
      var option = pickedOption(card);
      if (!option) return;
      var item = el('li');
      item.appendChild(el('span', 'said', card.title + ' → ' + letterOf(card, option) + ', ' + option.label));
      if (notes[card.id]) item.appendChild(el('span', 'note', 'Note: ' + notes[card.id]));
      list.appendChild(item);
    });
    if (!list.firstChild) list.appendChild(el('li', 'hint', questions.length ? 'No picks yet.' : 'This round has no questions.'));
    dialog.appendChild(list);
    var open = openQuestions();
    if (open.length) {
      var warn = el('div', 'warn');
      warn.setAttribute('role', 'alert');
      warn.appendChild(el('p', null, open.length + (open.length === 1 ? ' question has no pick. ' : ' questions have no pick. ') +
        'Claude reports the votes and does not decide ' + (open.length === 1 ? 'it:' : 'them:')));
      var titles = el('ul');
      open.forEach(function (c) { titles.appendChild(el('li', null, c.title)); });
      warn.appendChild(titles);
      dialog.appendChild(warn);
    } else if (questions.length) {
      dialog.appendChild(el('p', 'hint', 'Every question has a pick.'));
    }
    var unsaved = questions.filter(function (card) {
      var box = document.getElementById('b-' + card.id).querySelector('.d-foot textarea');
      return box && noteUnsaved(box, card.id);
    });
    if (unsaved.length) {
      var lost = el('div', 'warn unsaved');
      lost.setAttribute('role', 'alert');
      lost.appendChild(el('p', null, (unsaved.length === 1 ? 'A note box holds' : unsaved.length + ' note boxes hold') +
        ' text that is not saved. Claude does not receive it. Keep reviewing and press Save on:'));
      var cards = el('ul');
      unsaved.forEach(function (c) { cards.appendChild(el('li', null, c.title)); });
      lost.appendChild(cards);
      dialog.appendChild(lost);
    }
    dialog.appendChild(el('h3', null, 'Your final input'));
    if (final && final.preview) {
      dialog.appendChild(el('pre', 'preview', final.preview));
    } else {
      dialog.appendChild(el('p', 'hint', 'No final input. Claude reads the comments of this round instead.'));
    }
    var error = el('p', 'error');
    error.setAttribute('role', 'alert');
    var row = el('div', 'actions');
    var keepOn = el('button', null, 'Keep reviewing');
    keepOn.type = 'button';
    keepOn.addEventListener('click', function () { dialog.close(); });
    var send = el('button', 'primary', 'Submit');
    send.type = 'button';
    send.addEventListener('click', function () {
      send.disabled = true;
      error.textContent = '';
      api('/api/submit', { round: state.round })
        .then(function () { dialog.close(); done(); })
        .catch(function (err) { error.textContent = err.message; send.disabled = false; })
        .then(function () { return refreshFinal(); });   // the left-out check may have found new points
    });
    row.appendChild(keepOn);
    row.appendChild(send);
    dialog.appendChild(error);
    dialog.appendChild(row);
    if (!dialog.open) dialog.showModal();
    send.focus();
  }

  // The reload bar: what changed, and a button. A new round replaces a notice about an Apply; its button
  // shows the round in place, so text that is not sent yet stays. An Apply notice reloads the page.
  function offerReload(said, newRound) {
    var notice = document.getElementById('reload');
    if (notice.dataset.said === said || (notice.textContent && !newRound)) return;
    notice.textContent = '';
    notice.dataset.said = said;
    notice.appendChild(el('span', null, said));
    var reload = el('button', 'primary', newRound ? 'Show it now' : 'Reload');
    reload.type = 'button';
    reload.addEventListener('click', function () {
      if (!newRound) return location.reload();
      reload.disabled = true;
      api('/api/state').then(showRound).catch(function () { reload.disabled = false; });
    });
    notice.appendChild(reload);
  }

  // The reader is writing: a text box has the focus, or holds text that is not sent or saved yet. Then a
  // new round waits, so nothing typed is lost. A box the page does not know counts as unsent when it holds text.
  function writing() {
    if (typing(document.activeElement) || document.querySelector('dialog[open]')) return true;
    return Array.prototype.some.call(document.querySelectorAll('textarea, input'), function (box) {
      if (!typing(box) || box.readOnly) return false;
      if (finalParts && box === finalParts.box) return box.value !== finalSaved;   // also text deleted, not saved
      var card = box.closest('.d-foot') && box.closest('[data-block]');
      if (card) return noteUnsaved(box, card.dataset.block);   // the note box of a question card, also a note deleted
      return !!box.value.trim();
    });
  }

  // A new round that waits for the reader comes as soon as they stop writing: when a text box loses the
  // focus, or its text is sent or cleared. The poll checks too, every few seconds.
  var roundWaits = false, checkSoon = null;
  function checkWaitingRound() {
    if (!roundWaits || checkSoon) return;
    checkSoon = setTimeout(function () { checkSoon = null; checkRound().catch(function () {}); }, 300);
  }

  // Show a new round in place: the picks first, so a decided card never shows as open, then the round
  // with its conversations. keep() gives back the scroll position and the focus; the open thread stays.
  var showing = null;
  function showRound(state) {
    if (showing) return showing;
    roundWaits = false;
    showing = api('/api/answers').then(function (data) {
      lastAnswers = JSON.stringify(data.answers);
      takeAnswers(data.answers);
      noteComments = {};
      lastVotes = '';
      return redraw(state);
    }).then(function () { return Promise.all([refreshVotes(), refreshFinal(), refreshActivity()]); });
    return showing.then(function () { showing = null; }, function (err) { showing = null; throw err; });
  }

  // Draw the round again, with its conversations, for example after a change of what the reader may do.
  function redraw(state) {
    // A comment that is still being written stays in the rail, and a reply keeps its text, while the
    // reader may still send them: they live outside the document that render() draws again.
    keep(function () { render(state); });
    lastComments = '';
    lastChat = '';
    lastPictures = '';
    return Promise.all([refreshComments(), refreshChat(), refreshWorkflow(), refreshPictures()]);
  }

  // A page that is open when Claude publishes a new round shows it at once, unless the reader is writing:
  // then the reload bar says so, and the round comes when the text is sent or cleared. A page that is
  // open when the leader applies a change from the chat offers a reload.
  // In the same round, the page follows the round state: when what the reader may do changes
  // (comments close, or the leader submits), the page draws the round again.
  function checkRound() {
    return api('/api/state').then(function (state) {
      hearRound(state.round);
      if (state.round === shownRound) {
        if (state.can.join() !== lastCan) return redraw(state);
        if (state.updated.join() !== shownUpdated) offerReload('The leader applied a change from the chat. ');
        return keep(function () { renderDone(state); renderRoundState(state); });
      }
      if (state.round <= shownRound || showing) return;
      if (!writing()) return showRound(state);
      roundWaits = true;
      offerReload('Claude published round ' + state.round + '. It shows when you send or clear your text. ', true);
    });
  }

  function renderChanges(state) {
    var box = el('section', 'changes');
    box.appendChild(el('h2', null, 'What changed in round ' + state.round));
    var list = el('ul');
    state.changes.forEach(function (c) { list.appendChild(el('li', null, c)); });
    box.appendChild(list);
    return box;
  }

  // Keep the leader's picks as the server sent them: the option, the note and the round of each pick.
  function takeAnswers(answers) {
    picks = {};
    notes = {};
    pickRounds = {};
    pickTimes = {};
    answers.forEach(function (a) {
      picks[a.question] = a.option;
      notes[a.question] = a.note || '';
      pickRounds[a.question] = a.round;
      pickTimes[a.question] = a.at;
    });
  }

  // The leader's picks. Other open pages follow a new pick without a reload.
  function refreshAnswers() {
    return api('/api/answers').then(function (data) {
      var text = JSON.stringify(data.answers);
      if (text === lastAnswers) return;
      lastAnswers = text;
      var before = notes;
      takeAnswers(data.answers);
      keep(function () {
        questions.forEach(function (card) {
          var node = document.getElementById('b-' + card.id);
          Array.prototype.forEach.call(node.querySelectorAll('input'), function (r) {
            r.checked = r.value === picks[card.id];
          });
          // The note box follows the saved note, unless it holds a note that is not saved yet.
          var box = node.querySelector('.d-foot textarea');
          if (box && box.value === (before[card.id] || '')) box.value = notes[card.id] || '';
          showPick(node, card);
        });
        drawNoteReplies();
        renderNext();
        drawNavigation();
      });
    });
  }

  // What an activity line says about a block: a question's title, or the first words of the block.
  function blockName(id) {
    var b = blocksById[id];
    if (!b) return 'item ' + id + ' (no longer in the document)';
    var words = String(b.title || b.text || id);
    return words.length > 60 ? words.slice(0, 57) + '…' : words;
  }

  function optionLabel(questionId, optionId) {
    var card = blocksById[questionId];
    var option = card && (card.options || []).filter(function (o) { return o.id === optionId; })[0];
    return option ? option.label : optionId;
  }

  function clock(at) {
    var d = new Date(at);
    return isNaN(d) ? '' : d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }

  // Go to the item that an activity line is about, and move the focus there.
  function jumpTo(id) {
    var node = document.getElementById('b-' + id);
    if (!node) return;
    if (node.tabIndex < 0 && !node.hasAttribute('tabindex')) node.tabIndex = -1;
    node.scrollIntoView({ block: 'center' });
    node.focus({ preventScroll: true });
  }

  function activityLine(e) {
    var said = e.type === 'vote' ? ' voted for ' + optionLabel(e.block, e.option) + ' on '
      : e.type === 'reply' ? ' replied on ' : e.type === 'ask' ? ' asked Claude about '
      : e.type === 'clarification' ? ' clarified ' : ' commented on ';
    var line = e.author + said + blockName(e.block);
    var when = clock(e.at) + (e.round !== shownRound ? ' · round ' + e.round : '');
    var entry = el(blocksById[e.block] ? 'button' : 'p', 'entry');
    if (entry.tagName === 'BUTTON') {
      entry.type = 'button';
      entry.addEventListener('click', function () { jumpTo(e.block); });
    }
    entry.appendChild(el('span', 'said', line));
    entry.appendChild(el('span', 'when', when));
    if (e.text) entry.appendChild(el('span', 'text', e.text));
    return entry;
  }

  function personLine(p) {
    var parts = [p.present ? 'on the page now' : 'not on the page'];
    if (p.role === 'invited') parts.push(p.done ? 'done reviewing' : 'still reviewing');
    var row = el('li', 'person' + (p.present ? ' present' : ''));
    row.appendChild(el('span', 'name', p.name + (p.role === 'leader' ? ' (leader)' : '')));
    row.appendChild(el('span', 'state', ' · ' + parts.join(' · ')));
    return row;
  }

  // The leader's activity panel: who is here, who is done, and each comment and vote, newest first.
  function refreshActivity() {
    var panel = document.getElementById('activity');
    enableTab('activity', !!can.read_activity);
    if (!can.read_activity) { people = []; drawReviewers(); return Promise.resolve(); }
    return api('/api/activity').then(function (data) {
      var text = JSON.stringify(data);
      if (text === lastActivity) return;
      lastActivity = text;
      keep(function () { drawActivity(panel, data); });
    });
  }

  // The people and the activity lines of the panel.
  function drawActivity(panel, data) {
    panel.textContent = '';
    panel.appendChild(el('h2', null, 'People'));
    var list = el('ul', 'people');
    data.people.forEach(function (p) { list.appendChild(personLine(p)); });
    panel.appendChild(list);
    people = data.people;
    drawReviewers();
    panel.appendChild(el('h2', null, 'Activity'));
    if (!data.activity.length) panel.appendChild(el('p', 'hint', 'No comments or votes yet.'));
    var entries = el('div', 'entries');
    data.activity.forEach(function (e) { entries.appendChild(activityLine(e)); });
    panel.appendChild(entries);
  }

  // The leader's chat with Claude. Claude answers here, and may propose a change to the wording of
  // the page; it changes the page only when the leader clicks Apply. Answers and decisions change in a round.

  function buildChat() {
    var panel = document.getElementById('chat');
    panel.textContent = '';
    var parts = { messages: el('div', 'messages'), status: el('p', 'hint'), box: el('textarea'),
                  send: el('button', 'primary', 'Send'), error: el('p', 'error') };
    panel.appendChild(el('p', 'hint', 'Ask Claude what a part of the page means. Claude can propose ' +
      'clearer wording; click Apply to use it. Answers and decisions change only in a round.'));
    parts.messages.setAttribute('aria-live', 'polite');
    parts.status.setAttribute('role', 'status');
    parts.box.rows = 3;
    parts.box.setAttribute('aria-label', 'Your message to Claude');
    parts.error.setAttribute('role', 'alert');
    parts.send.type = 'button';
    parts.send.addEventListener('click', function () {
      parts.send.disabled = true;
      parts.error.textContent = '';
      api('/api/chat', { text: parts.box.value })
        .then(function () { parts.box.value = ''; return refreshChat(); })
        .catch(function (err) { parts.error.textContent = err.message; })
        .then(function () { parts.send.disabled = false; });
    });
    var row = el('div', 'actions');
    row.appendChild(parts.send);
    [parts.messages, parts.status, parts.box, row, parts.error].forEach(function (n) { panel.appendChild(n); });
    return parts;
  }

  // One proposed change: for each block, its new text, next to the text the page shows now.
  function renderProposal(m) {
    var box = el('div', 'proposal');
    var current = m.proposal.round === shownRound && !m.proposal.applied;
    m.proposal.blocks.forEach(function (change) {
      box.appendChild(el('p', 'label', 'Change to: ' + blockName(change.id)));
      Object.keys(change).forEach(function (field) {
        if (field === 'id' || field === 'drawing') return;
        if (field === 'svg' || field === 'mermaid') {   // a new drawing: show it, not its markup
          if (current && blocksById[change.id]) {
            box.appendChild(el('p', 'was', 'Drawing now:'));
            box.appendChild(drawingOf(blocksById[change.id]));
          }
          box.appendChild(el('p', 'said', current ? 'Drawing after Apply:' : 'Drawing:'));
          box.appendChild(drawingOf({ title: blockName(change.id), drawing: change.drawing }));
          return;
        }
        var name = FIELD_NAMES[field] || field;
        if (current && blocksById[change.id]) {
          box.appendChild(el('p', 'was', name + ' now: ' + (blocksById[change.id][field] || '')));
        }
        box.appendChild(el('p', 'said', name + (current ? ' after Apply: ' : ': ') + change[field]));
      });
    });
    if (m.proposal.applied) {
      box.appendChild(el('p', 'applied', 'Applied'));
    } else if (m.proposal.round > shownRound) {
      box.appendChild(el('p', 'hint', 'Reload the page to read round ' + m.proposal.round + ' and apply this change.'));
    } else if (!current || submitted) {
      box.appendChild(el('p', 'hint', 'Not applied. This change was for round ' + m.proposal.round + '.'));
    } else if (can.apply) {
      var apply = el('button', 'primary', 'Apply');
      apply.type = 'button';
      apply.addEventListener('click', function () {
        apply.disabled = true;
        chatParts.error.textContent = '';
        api('/api/chat/' + encodeURIComponent(m.id) + '/apply', {})
          .then(function () { return api('/api/state'); })
          .then(redraw)
          .catch(function (err) { chatParts.error.textContent = err.message; apply.disabled = false; });
      });
      box.appendChild(apply);
    }
    return box;
  }

  function refreshChat() {
    enableTab('chat', !!can.chat);
    if (!can.chat) return Promise.resolve();
    return api('/api/chat').then(function (data) {
      if (!chatParts) chatParts = buildChat();
      var text = JSON.stringify(data.messages);
      if (text === lastChat) return;
      lastChat = text;
      var list = chatParts.messages;
      keep(function () {
        list.textContent = '';
        if (!data.messages.length) list.appendChild(el('p', 'hint', 'No messages yet.'));
        data.messages.forEach(function (m) {
          var n = renderMessage(m, 'message' + (m.role === 'claude' ? ' from-claude' : ''));
          if (m.proposal) n.appendChild(renderProposal(m));
          list.appendChild(n);
        });
      });
      list.scrollTop = list.scrollHeight;   // a new message shows at the end of the list
      var last = data.messages[data.messages.length - 1];
      chatParts.status.textContent = last && last.role === 'leader' ? 'Sent. Claude answers here.' : '';
    });
  }

  // The workflow: where the work is in the mattpocock-skills flow. The commands of the flow are
  // user-only: the page shows each one with Copy, and never runs it.

  // One command to type, with a Copy button. Without the clipboard, Copy selects the command.
  function commandLine(command) {
    var row = el('div', 'command');
    var code = el('code', null, command);
    var status = el('span', 'hint copied');
    status.setAttribute('role', 'status');
    row.appendChild(code);
    row.appendChild(copyButton(command, code, status));
    row.appendChild(status);
    return row;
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

  // What the next step needs, and the next-step button, the working state, or the command to type.
  // A button in the workflow bar that sends one change of the workflow for the step the reader sees,
  // then draws the bar again.
  function workflowButton(panel, label, path, step, cls) {
    var error = el('p', 'error');
    error.setAttribute('role', 'alert');
    var button = el('button', cls || null, label);
    button.type = 'button';
    button.addEventListener('click', function () {
      button.disabled = true;
      api(path, { step: step })
        .then(function () { return refreshWorkflow(); })
        .catch(function (err) { error.textContent = err.message; button.disabled = false; });
    });
    panel.appendChild(button);
    panel.appendChild(error);
  }

  function renderNextStep(panel, wf) {
    panel.appendChild(el('h3', null, 'What the next step, ' + wf.next_name + ', needs'));
    var list = el('ul', 'checklist');
    if (!wf.checklist.length) list.appendChild(el('li', 'hint', 'Claude has not listed it yet.'));
    wf.checklist.forEach(function (line) {
      list.appendChild(el('li', line.done ? 'done' : 'todo', (line.done ? 'Done: ' : 'To do: ') + line.text));
    });
    panel.appendChild(list);
    if (wf.preparing) {
      var working = el('p', 'working', 'Claude is preparing the next step, ' + wf.next_name + '…');
      working.setAttribute('role', 'status');
      working.setAttribute('aria-busy', 'true');
      panel.appendChild(working);
      if (can.prepare_step) {
        panel.appendChild(el('p', 'hint', 'No answer from Claude? Stop waiting, then ask again.'));
        workflowButton(panel, 'Stop waiting', '/api/workflow/stop', wf.step);
      }
      return;
    }
    if (wf.ready && can.prepare_step) {
      panel.appendChild(el('p', null, wf.next_name + ' is ready. Type this command in your Claude Code session:'));
      panel.appendChild(commandLine(wf.ready.command));
      if (wf.ready.note) panel.appendChild(el('p', 'hint', wf.ready.note));
      return;
    }
    if (wf.ready) {
      panel.appendChild(el('p', null, wf.next_name + ' is ready. The leader starts it.'));
      return;
    }
    if (can.prepare_step) workflowButton(panel, 'Prepare the next step: ' + wf.next_name, '/api/workflow/prepare', wf.step, 'primary');
  }

  // The end of the review: the spec issue that holds its result. The server built the link.
  function renderFinished(finished) {
    var box = el('p', 'finished', 'This review is finished. Its result is the spec issue ');
    box.setAttribute('role', 'status');
    box.appendChild(githubLink(finished.url, finished.repo + '#' + finished.spec + ' ' + finished.title));
    box.appendChild(document.createTextNode('.'));
    return box;
  }

  // The result of a closed stage or review: a link that the server checked. The page checks it again:
  // only an https link opens, in a new tab.
  function resultLink(close) {
    if (!/^https:\/\/\S+$/.test(close.url || '')) return el('span', null, close.result);
    var a = el('a', null, close.result);
    a.href = close.url;
    a.rel = 'noopener noreferrer';
    a.target = '_blank';
    return a;
  }

  // "Reopen" for a closed stage, or for the closed review (stage null). The leader's reopen wakes Claude.
  function reopenButton(stage, label) {
    var box = el('span', 'reopen');
    var error = el('span', 'error');
    error.setAttribute('role', 'alert');
    var button = el('button', null, 'Reopen');
    button.type = 'button';
    button.setAttribute('aria-label', label);
    button.addEventListener('click', function () {
      button.disabled = true;
      (stage ? api('/api/stages/reopen', { stage: stage }) : api('/api/review/reopen', {}))
        .then(function () { return Promise.all([refreshWorkflow(), checkRound()]); })
        .catch(function (err) { error.textContent = err.message; button.disabled = false; });
    });
    box.appendChild(button);
    box.appendChild(error);
    return box;
  }

  // The GitHub check's warning (wf.warning): GitHub shows that the work is past the current stage, for
  // example every ticket is merged while the stage is still Build. The server wrote the sentence; the page
  // adds the link of the spec issue. One function, so every place that shows the warning shows it the same way.
  function stageWarning(warning) {
    var box = el('p', 'stage-warning', warning.text + ' ');
    box.setAttribute('role', 'status');
    box.dataset.stage = warning.stage;
    box.appendChild(githubLink(warning.url, 'Open the spec issue'));
    return box;
  }

  // The Closed banner on the Review tab: the result of the review, its focus, and the leader's Reopen.
  function renderClosedBanner(closed) {
    var banner = document.getElementById('closed-banner');
    banner.textContent = '';
    banner.hidden = !closed;
    if (!closed) return;
    var head = el('p', 'closed-head');
    head.appendChild(el('strong', null, 'This review is closed.'));
    head.appendChild(document.createTextNode(' Result: '));
    head.appendChild(resultLink(closed));
    banner.appendChild(head);
    banner.appendChild(el('p', 'closed-focus', closed.focus));
    banner.appendChild(el('p', 'hint', 'You can read everything. Comments, votes and picks are closed.'));
    if (can.reopen) banner.appendChild(reopenButton(null, 'Reopen the review'));
  }

  // The workflow bar at the top of every page: the current step, the stages, and what the next step needs.
  // A closed stage is ticked, with its result.
  function renderWorkflowBar(wf) {
    var panel = document.getElementById('workflow');
    panel.textContent = '';
    var at = wf.steps.map(function (s) { return s.id; }).indexOf(wf.step);
    panel.appendChild(el('p', 'step-now', 'Step ' + (at + 1) + ' of ' + wf.steps.length + ': ' + wf.name));
    var steps = el('ol', 'steps');
    wf.stages.forEach(function (s, i) {
      var item = el('li', s.state === 'closed' ? 'closed' : s.state === 'current' ? 'current' : i < at ? 'past' : 'later',
        s.state === 'closed' ? '✓ ' + s.name : s.name);
      item.dataset.stage = s.id;
      if (s.state === 'current') item.setAttribute('aria-current', 'step');
      if (s.state === 'closed') {
        item.title = s.focus;
        var result = el('span', 'result');
        result.appendChild(resultLink(s));
        item.appendChild(result);
      }
      steps.appendChild(item);
    });
    panel.appendChild(steps);
    if (wf.warning) panel.appendChild(stageWarning(wf.warning));
    if (wf.finished) panel.appendChild(renderFinished(wf.finished));
    if (wf.next) renderNextStep(panel, wf);
    else panel.appendChild(el('p', 'hint', 'This is the last step of the flow.'));
    panel.hidden = false;
    document.getElementById('meta-step').textContent = ' · Step: ' + wf.name;
  }

  // The Workflow tab: the flow explained, with a diagram that marks the current step.
  function renderWorkflowTab(wf) {
    var panel = document.getElementById('workflow-tab');
    panel.textContent = '';
    panel.appendChild(el('h2', null, 'The workflow'));
    panel.appendChild(el('p', null, 'The work moves through the five steps of the mattpocock-skills flow. ' +
      'You start each step: type its command in your Claude Code session. This page never runs a command. ' +
      'Click "Prepare the next step", and Claude makes ready what the next step needs.'));
    panel.appendChild(drawingOf({ title: 'The workflow. The current step is ' + wf.name + '.', drawing: wf.drawing }));
    panel.appendChild(el('p', 'hint', wf.legend));
    if (wf.warning) panel.appendChild(stageWarning(wf.warning));
    var list = el('ol', 'flow-steps');
    wf.steps.forEach(function (s, i) {
      var stage = wf.stages[i];
      var current = stage.state === 'current';
      var item = el('li', current ? 'current' : stage.state === 'closed' ? 'closed' : null);
      item.dataset.step = s.id;
      var head = el('h3', null, (stage.state === 'closed' ? '✓ ' : '') + s.name);
      if (current) {
        item.setAttribute('aria-current', 'step');
        head.appendChild(el('span', 'here', 'You are here'));
      }
      item.appendChild(head);
      if (stage.state === 'closed') {
        var closed = el('p', 'stage-result', 'Closed ' + when(stage.at) + '. Result: ');
        closed.appendChild(resultLink(stage));
        closed.appendChild(document.createTextNode('. ' + stage.focus));
        if (can.reopen) closed.appendChild(reopenButton(stage.id, 'Reopen the stage ' + s.name));
        item.appendChild(closed);
      }
      item.appendChild(el('p', null, s.does));
      item.appendChild(el('p', 'label', 'You type:'));
      item.appendChild(commandLine(s.command));
      list.appendChild(item);
    });
    panel.appendChild(list);
    var moved = el('p', 'hint', 'The status, the timeline and the tickets are on the Progress tab. ');
    moved.appendChild(progressButton('Open the Progress tab'));
    panel.appendChild(moved);
  }

  // The Progress tab: Claude's status in full, then the timeline, then the ticket list.
  function renderProgressTab(wf) {
    var panel = document.getElementById('progress-tab');
    panel.textContent = '';
    panel.appendChild(el('h2', null, 'Progress'));
    var status = el('section', 'progress-status');
    status.id = 'progress-status';
    status.tabIndex = -1;
    status.setAttribute('aria-label', "Claude's status");
    status.appendChild(el('h3', null, "Claude's status"));
    var line = el('p', 'claude-status');
    if (wf.status) statusLine(line, wf.status, false);
    else line.textContent = 'No status from Claude now.';
    status.appendChild(line);
    panel.appendChild(status);
    renderTickets(panel, wf.tickets);
  }

  // A button that opens the Progress tab and puts the focus on the status there.
  function progressButton(label) {
    var button = el('button', 'link to-progress', label);
    button.type = 'button';
    button.addEventListener('click', function () {
      selectTab(document.getElementById('tab-progress'));
      document.getElementById('progress-status').focus();
    });
    return button;
  }

  // A link to GitHub that the server built. The page checks it again: only an https link to github.com.
  function githubLink(href, text) {
    if (!/^https:\/\/github\.com\/[A-Za-z0-9._\/-]+$/.test(href)) return el('span', null, text);
    var a = el('a', null, text);
    a.href = href;
    a.rel = 'noopener noreferrer';
    a.target = '_blank';
    return a;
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

  // When a ticket started, when Claude expects it done (and "late" when that is past), and when it was done.
  function ticketTimes(ticket) {
    var list = el('dl', 'ticket-times');
    [['Started', ticket.started, false], ['Estimate', ticket.estimate, ticket.late], ['Done', ticket.done, false]]
      .forEach(function (time) {
      if (!time[1]) return;
      var row = el('div');
      row.appendChild(el('dt', null, time[0]));
      var value = el('dd');
      value.appendChild(timeOf(time[1]));
      if (time[2]) value.appendChild(el('span', 'late', 'late'));
      row.appendChild(value);
      list.appendChild(row);
    });
    return list;
  }

  // The pull request of a ticket that waits for the leader's approval, with its link.
  function approvalMark(pr) {
    var mark = el('p', 'approval', me.role === 'leader' ? 'Waits for your approval: ' : 'Waits for the leader\'s approval: ');
    mark.appendChild(githubLink(pr.url, 'PR #' + pr.number));
    return mark;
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

  function drawTimeline(box, list) {
    var now = new Date();
    var rows = list.map(function (t) { return { ticket: t, bar: barOf(t, now) }; }).sort(function (a, b) {
      var sa = a.bar.start ? a.bar.start.getTime() : Infinity, sb = b.bar.start ? b.bar.start.getTime() : Infinity;
      return (sa === sb ? 0 : sa < sb ? -1 : 1) || a.ticket.number - b.ticket.number;
    });
    var starts = rows.filter(function (r) { return r.bar.start; }).map(function (r) { return r.bar.start.getTime(); });
    var t0 = new Date(starts.length ? Math.min.apply(null, starts) : now.getTime());
    t0.setMinutes(0, 0, 0);
    var t1 = Math.max.apply(null, [now.getTime()].concat(rows.filter(function (r) { return r.bar.end; })
      .map(function (r) { return r.bar.end.getTime(); }))) + 30 * 60000;
    var span = t1 - t0.getTime();
    function x(d) { return TL.x0 + Math.max(0, Math.min(1, (d.getTime() - t0.getTime()) / span)) * (TL.x1 - TL.x0); }
    var bottom = TL.top + TL.row * rows.length;
    var drawing = svgNode('svg', { viewBox: '0 0 ' + TL.width + ' ' + (bottom + 30), role: 'img' });
    drawing.appendChild(svgNode('title', {}, 'Build progress of ' + rows.length + ' tickets, until now ' + hhmm(now)));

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

  // The timeline section, above the ticket list. It is drawn again with each refresh of the list (the
  // server reads the list every minute), so the now line moves on.
  function renderTimeline(box, list) {
    var section = el('section', 'timeline');
    section.id = 'timeline';
    section.setAttribute('aria-label', 'Build progress');
    section.appendChild(el('h3', null, 'Build progress'));
    section.appendChild(el('p', 'hint', 'Green: done. Blue: building or PR open, to its estimate. ' +
      'Red: past its estimate. Times are in your time zone; the thick line is now.'));
    var drawing = el('div', 'drawing');
    section.appendChild(drawing);
    box.appendChild(section);
    drawTimeline(drawing, list);
  }

  // The tickets of the spec issue, with their state. The server reads them from GitHub on a timer;
  // after a failed read it keeps the last list, and the page says when that list was read.
  function renderTickets(panel, t) {
    var box = el('section', 'tickets');
    box.id = 'tickets';
    box.setAttribute('aria-label', 'Tickets');
    panel.appendChild(box);
    if (!t || !t.linked) {
      box.appendChild(el('h3', null, 'Tickets'));
      box.appendChild(el('p', 'hint', 'No spec issue is linked yet. When the spec issue exists, Claude links it, ' +
        'and the timeline and the tickets show here.'));
      return;
    }
    var head = el('p', null, 'The tickets of the spec issue ');
    head.appendChild(githubLink(t.spec_url, t.repo + '#' + t.spec));
    head.appendChild(document.createTextNode('. The list updates from GitHub every minute.'));
    box.appendChild(head);
    if (t.list && !t.list.length) box.appendChild(el('p', 'hint', 'The spec issue has no tickets yet.'));
    if (t.list && t.list.length) {
      renderTimeline(box, t.list);
      box.appendChild(el('h3', null, 'Tickets'));
      var list = el('ul', 'ticket-list');
      t.list.forEach(function (ticket) {
        var item = el('li', 'ticket');
        item.dataset.state = ticket.state;
        item.appendChild(el('span', 'ticket-state', ticket.state_name));
        item.appendChild(githubLink(ticket.url, '#' + ticket.number + ' ' + ticket.title));
        if (ticket.needs_approval) item.appendChild(approvalMark(ticket.needs_approval));
        var times = ticketTimes(ticket);
        if (times.firstChild) item.appendChild(times);
        list.appendChild(item);
      });
      box.appendChild(list);
    }
    if (t.updated) box.appendChild(el('p', 'hint updated', 'Updated ' + when(t.updated) + '.'));
    if (t.error) {
      var failed = el('p', 'error ticket-error', 'The last update failed at ' + when(t.failed) + ': ' + t.error +
        (t.list ? ' The list above is from the last update that worked.' : ' The list shows when an update works.'));
      failed.setAttribute('role', 'status');
      box.appendChild(failed);
    } else if (!t.list) {
      box.appendChild(el('p', 'hint', 'Reading the tickets from GitHub…'));
    }
  }

  // The browser tab's title: the topic and the project, so the leader tells review tabs apart. While Claude
  // waits for the leader, the leader's tab starts with a marker, so the tab asks for attention even in the background.
  // Changes that arrive while the tab is in the background (a new round, a comment, a reply, a clarification,
  // a ticket done) count as new: the title starts with "(N new)" and the icon gets a green dot, until the reader
  // looks at the tab again. "● Waiting" comes first: while Claude waits, the title and the icon show only that,
  // and the count goes on under it.
  var titleParts = { name: 'Review', waiting: false, fresh: 0 };
  function showTitle() {
    var dot = !titleParts.waiting && titleParts.fresh > 0;
    document.title = (titleParts.waiting ? '● Waiting · ' : dot ? '(' + titleParts.fresh + ' new) ' : '') + titleParts.name;
    var icon = document.querySelector('link[rel=icon]'), href = dot ? '/icon-new.svg' : '/icon.svg';
    if (icon && icon.getAttribute('href') !== href) icon.setAttribute('href', href);
  }

  function countNew(n) {
    if (!n || !document.hidden) return;
    titleParts.fresh += n;
    showTitle();
  }

  document.addEventListener('visibilitychange', function () {
    if (document.hidden || !titleParts.fresh) return;
    titleParts.fresh = 0;
    showTitle();
  });

  // What the page received before, so it counts only what is new: the messages of each thread, the latest
  // round and the tickets that are done. Null until the first answer, so what the page finds at load is not new.
  var heardMessages = null, heardRound = null, heardDone = null;

  function hearComments(list) {
    var now = {}, added = 0;
    list.forEach(function (c) {
      now[c.id] = 1 + c.replies.length;
      if (heardMessages) added += Math.max(0, now[c.id] - (heardMessages[c.id] || 0));
    });
    heardMessages = now;
    countNew(added);
  }

  function hearRound(round) {
    if (heardRound !== null && round > heardRound) countNew(round - heardRound);
    heardRound = Math.max(heardRound || 0, round);
  }

  function hearTickets(t) {
    if (!t || !t.list) return;
    var now = {}, added = 0;
    t.list.forEach(function (ticket) {
      if (ticket.state !== 'merged' && ticket.state !== 'closed') return;
      var key = ticket.repo + '#' + ticket.number;
      now[key] = true;
      if (heardDone && !heardDone[key]) added += 1;
    });
    heardDone = now;
    countNew(added);
  }

  // Claude's status in the top bar: Waiting for you (amber, with the reason and maybe a link that opens in
  // a new tab), or what Claude is working on, or nothing. Only the leader reads "Waiting for you".
  // In the top bar, the label is a button that opens the Progress tab.
  function renderStatus(status) {
    var box = document.getElementById('claude-status');
    titleParts.waiting = !!status && status.kind === 'waiting' && me.role === 'leader';   // only the leader acts
    showTitle();
    box.textContent = '';
    box.hidden = !status;
    if (status) statusLine(box, status, true);
  }

  // One status line: its label, then its text, with the link when it has one. With `opens`, the label is
  // a button that opens the Progress tab.
  function statusLine(box, status, opens) {
    box.dataset.kind = status.kind;
    box.title = 'Since ' + when(status.at);
    var waiting = status.kind === 'waiting';
    var label = waiting ? (me.role === 'leader' ? 'Waiting for you' : 'Claude waits for the leader') : 'Claude is working';
    var head = el('strong', null, opens ? undefined : label);
    if (opens) {
      head.appendChild(progressButton(label));
      head.lastChild.setAttribute('aria-label', label + ': open the Progress tab');
    }
    box.appendChild(head);
    box.appendChild(document.createTextNode(': '));
    // The server allows only an https link; the page checks it again and shows any other as plain text.
    if (!/^https:\/\/\S+$/.test(status.link || '')) return box.appendChild(el('span', null, status.text));
    var a = el('a', null, status.text);
    a.href = status.link;
    a.rel = 'noopener noreferrer';
    a.target = '_blank';
    box.appendChild(a);
  }

  function refreshWorkflow() {
    return api('/api/workflow').then(function (wf) {
      var text = JSON.stringify(wf);
      if (text === lastWorkflow) return;
      lastWorkflow = text;
      hearTickets(wf.tickets);
      nowWf = wf;
      keep(function () {
        renderNowTab();
        renderStatus(wf.status);
        renderClosedBanner(wf.closed);
        renderWorkflowBar(wf);
        renderWorkflowTab(wf);
        renderProgressTab(wf);
      });
    });
  }

  // The Now tab, which opens first: where the work is (the five stages), Your turn (every to-do with its
  // button), what Claude is doing, and the closed stages with their result and focus. The server finds and
  // keeps the to-dos; only the leader and Claude receive them.
  function refreshTodos() {
    if (!can.read_todos) {
      if (nowTodos === null) return Promise.resolve();
      nowTodos = null;
      lastTodos = '';
      return Promise.resolve(keep(renderNowTab));
    }
    return api('/api/todos').then(function (data) {
      var text = JSON.stringify(data.todos);
      if (text === lastTodos) return;
      lastTodos = text;
      nowTodos = data.todos;
      keep(renderNowTab);
    });
  }

  function renderNowTab() {
    var panel = document.getElementById('now-tab');
    if (!nowWf) return;
    panel.textContent = '';
    panel.appendChild(whereWeAre(nowWf));
    if (nowTodos) panel.appendChild(yourTurn(nowTodos));
    panel.appendChild(claudeIsDoing(nowWf));
    var closed = nowWf.stages.filter(function (s) { return s.state === 'closed'; });
    if (closed.length) panel.appendChild(closedStagesCard(closed));
  }

  function nowCard(id, title) {
    var card = el('section', 'now-card');
    card.id = id;
    var head = el('h2', null, title);
    head.id = id + '-title';
    head.tabIndex = -1;
    card.setAttribute('aria-labelledby', head.id);
    card.appendChild(head);
    return card;
  }

  // Where we are: the current stage and its place, and the five stages; a closed stage is ticked.
  function whereWeAre(wf) {
    var current = wf.stages.filter(function (s) { return s.state === 'current'; })[0];
    var title = wf.closed ? 'Where we are: the review is closed'
      : current ? 'Where we are: ' + current.name + ' · step ' + (wf.stages.indexOf(current) + 1) + ' of ' + wf.stages.length
      : 'Where we are: every stage is closed';
    var card = nowCard('now-where', title);
    var list = el('ol', 'stage-pills');
    wf.stages.forEach(function (s) {
      var item = el('li', s.state, (s.state === 'closed' ? '✓ ' : '') + s.name);
      item.dataset.stage = s.id;
      if (s.state === 'current' && !wf.closed) item.setAttribute('aria-current', 'step');
      list.appendChild(item);
    });
    card.appendChild(list);
    if (wf.warning) card.appendChild(stageWarning(wf.warning));
    if (wf.closed) {
      var result = el('p', 'now-result', 'Result: ');
      result.appendChild(resultLink(wf.closed));
      result.appendChild(document.createTextNode('. ' + wf.closed.focus));
      card.appendChild(result);
    }
    return card;
  }

  // Your turn: every to-do, each with its button. With none: "All done."
  function yourTurn(list) {
    var card = nowCard('your-turn', list.length ? 'Your turn · ' + list.length : 'Your turn');
    if (!list.length) {
      card.appendChild(el('p', 'all-done', 'All done. Nothing is waiting for you.'));
      return card;
    }
    var rows = el('ul', 'todos');
    list.forEach(function (t) { rows.appendChild(todoRow(t)); });
    card.appendChild(rows);
    return card;
  }

  // One to-do: its text, then its button. A command shows as code, and Copy copies it.
  function todoRow(t) {
    var row = el('li', 'todo');
    row.dataset.todo = t.id;
    row.dataset.kind = t.kind;
    var text = el('span', 'todo-text');
    var code = null;
    if (t.command) {
      var at = t.text.indexOf(t.command);
      code = el('code', null, t.command);
      if (at < 0) {
        text.appendChild(document.createTextNode(t.text + ' '));
        text.appendChild(code);
      } else {
        text.appendChild(document.createTextNode(t.text.slice(0, at)));
        text.appendChild(code);
        text.appendChild(document.createTextNode(t.text.slice(at + t.command.length)));
      }
    } else {
      text.textContent = t.text;
    }
    row.appendChild(text);
    var status = el('span', 'hint copied');
    status.setAttribute('role', 'status');
    var actions = el('span', 'todo-actions');
    var action = todoAction(t, code, status);
    if (action) actions.appendChild(action);
    if (!t.found && can.tick_todo) actions.appendChild(tickButton(t, status));
    row.appendChild(actions);
    row.appendChild(status);
    return row;
  }

  // The button of a to-do: Open PR, Copy, Go (to the card) or Answer (its link, or the chat with Claude).
  function todoAction(t, code, status) {
    if (t.kind === 'command') return copyButton(t.command, code, status, 'todo-go');
    if (t.kind === 'question') {
      var go = el('button', 'todo-go', 'Go');
      go.type = 'button';
      go.setAttribute('aria-label', 'Go to the first open question card');
      go.addEventListener('click', function () { goToCard(t.questions[0]); });
      return go;
    }
    var label = t.kind === 'approve' ? 'Open PR' : 'Answer';
    if (/^https:\/\/\S+$/.test(t.link || '')) {
      var a = el('a', 'todo-go', label);
      a.href = t.link;
      a.rel = 'noopener noreferrer';
      a.target = '_blank';
      return a;
    }
    if (t.kind !== 'answer' || !can.chat) return null;
    var answer = el('button', 'todo-go', label);
    answer.type = 'button';
    answer.setAttribute('aria-label', 'Answer in the chat with Claude');
    answer.addEventListener('click', function () {
      selectTab(document.getElementById('tab-review'));
      openRail('chat');
      if (chatParts) chatParts.box.focus();
    });
    return answer;
  }

  // Done: the leader ticks a to-do that Claude added. The tick wakes Claude.
  function tickButton(t, status) {
    var done = el('button', null, 'Done');
    done.type = 'button';
    done.setAttribute('aria-label', 'Done: ' + t.text);
    done.addEventListener('click', function () {
      done.disabled = true;
      api('/api/todos/' + encodeURIComponent(t.id) + '/tick', {})
        .then(function () { return refreshTodos(); })
        .then(function () { document.getElementById('your-turn-title').focus(); })   // the row is gone
        .catch(function (err) { status.textContent = err.message; done.disabled = false; });
    });
    return done;
  }

  // Claude is doing: Claude's status, and the next step that Claude prepares.
  function claudeIsDoing(wf) {
    var card = nowCard('now-doing', 'Claude is doing');
    var rows = el('ul', 'doing');
    if (wf.status) {
      var line = el('li', 'claude-status');
      statusLine(line, wf.status, false);
      rows.appendChild(line);
    }
    if (wf.preparing) rows.appendChild(el('li', 'claude-status', 'Preparing the next step, ' + wf.next_name + '.'));
    if (!rows.children.length) rows.appendChild(el('li', 'hint', 'Nothing now. Claude has not said what it is doing.'));
    card.appendChild(rows);
    return card;
  }

  // Closed stages: each one with its date, its result and the line on its focus.
  function closedStagesCard(closed) {
    var card = nowCard('now-closed', 'Closed stages');
    var rows = el('ul', 'closed-stages');
    closed.forEach(function (s) {
      var row = el('li');
      row.dataset.stage = s.id;
      var head = el('p', 'closed-line', '✓ ' + s.name + ' closed ');
      head.appendChild(timeOf(s.at));
      head.appendChild(document.createTextNode(' · Result: '));
      head.appendChild(resultLink(s));
      row.appendChild(head);
      row.appendChild(el('p', 'closed-focus', s.focus));
      rows.appendChild(row);
    });
    card.appendChild(rows);
    return card;
  }

  // Tabs: Now, Review, Workflow and Progress in the top bar, and Threads, Activity and Chat in the rail.
  // The arrow keys move between the tabs of one list. The address keeps the top-bar tab (#review, for
  // example), so a reload and a shared link open the same tab.
  function tabsOf(tab) {
    return Array.prototype.filter.call(tab.closest('[role=tablist]').querySelectorAll('[role=tab]'),
      function (t) { return !t.hidden; });
  }

  function selectTab(tab) {
    tabsOf(tab).forEach(function (t) {
      var on = t === tab;
      t.setAttribute('aria-selected', String(on));
      t.tabIndex = on ? 0 : -1;
      document.getElementById(t.getAttribute('aria-controls')).hidden = !on;
    });
    if (tab.closest('.tabs') && location.hash !== '#' + tab.id.slice(4)) {
      history.replaceState(null, '', '#' + tab.id.slice(4));
    }
  }

  // A rail tab that this reader may not use is hidden, with its panel.
  function enableTab(name, on) {
    var tab = document.getElementById('tab-' + name);
    if (tab.hidden === !on) return;
    tab.hidden = !on;
    if (!on) {
      document.getElementById(name).hidden = true;
      if (tab.getAttribute('aria-selected') === 'true') selectTab(document.getElementById('tab-threads'));
      tab.setAttribute('aria-selected', 'false');
    }
  }

  function setUpTabs() {
    var first = location.hash.length > 1 && document.getElementById('tab-' + location.hash.slice(1));
    if (first && first.closest('.tabs')) selectTab(first);
    Array.prototype.forEach.call(document.querySelectorAll('[role=tab]'), function (tab) {
      tab.addEventListener('click', function () { selectTab(tab); });
      tab.addEventListener('keydown', function (e) {
        var step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
        if (!step) return;
        var tabs = tabsOf(tab);
        var to = tabs[(tabs.indexOf(tab) + step + tabs.length) % tabs.length];
        selectTab(to);
        to.focus();
      });
    });
  }

  function render(state) {
    me = state.me;
    myLink = state.by;
    lastCan = state.can.join();
    can = {};
    state.can.forEach(function (action) { can[action] = true; });
    shownRound = state.round;
    newBlocks = {};
    questions = [];
    state['new'].forEach(function (id) { newBlocks[id] = true; });
    updatedBlocks = {};
    state.updated.forEach(function (id) { updatedBlocks[id] = true; });
    shownUpdated = state.updated.join();
    submitted = state.submitted;
    blocksById = {};
    (function index(blocks) {
      blocks.forEach(function (b) { blocksById[b.id] = b; index(b.blocks || []); });
    })(state.blocks);
    lastActivity = '';
    lastWorkflow = '';   // what the reader may do decides the next-step button
    lastTodos = '';
    reviewClosed = !!state.closed;
    finalShown = '';
    finalSaved = '';
    finalParts = null;
    titleParts.name = state.topic + ' · ' + state.project;
    hearRound(state.round);
    showTitle();
    document.getElementById('topic').textContent = state.topic;
    var meta = document.getElementById('meta');
    meta.textContent = state.project + ' · ' + (state.round ? 'Round ' + state.round : 'Nothing published yet') +
      ' · Reading as ' + me.name;
    meta.appendChild(el('span', null, ''));
    meta.lastChild.id = 'meta-step';
    loadSeen('review-room:seen:' + location.host + ':' + state.topic + ':' + myLink);
    blockOrder = [];
    sectionOf = {};
    var doc = document.getElementById('doc');
    doc.textContent = '';
    doc.classList.toggle('can-ask', !!can.ask);
    if (state.changes.length) doc.appendChild(renderChanges(state));
    state.blocks.forEach(function (b) { if (b.type === 'section') doc.appendChild(renderSection(b)); });
    if (composing && (!(composing.ask ? can.ask : can.comment) || !blocksById[composing.block])) closeComposer();
    if (activeBlock && !blocksById[activeBlock]) activeBlock = activeThread = '';
    document.getElementById('sel-pop').hidden = true;
    renderBar(state);
    drawKeys();
    showAllVotes();
    drawConversations();
    drawPictures();
  }

  // The theme toggle. theme.js, in the head, already put the kept theme on the page before it showed.
  function setUpTheme() {
    function use(name) {
      document.documentElement.dataset.theme = name;
      var input = document.querySelector('#theme input[value="' + name + '"]');
      if (input) input.checked = true;
    }
    use(document.documentElement.dataset.theme || 'dark');
    Array.prototype.forEach.call(document.querySelectorAll('#theme input'), function (input) {
      input.addEventListener('change', function () {
        use(input.value);
        try { localStorage.setItem(THEME_KEY, input.value); } catch (e) { /* only for this visit */ }
      });
    });
  }

  // The left rail's filters dim what does not match, so each item keeps its place.
  function setUpFilters() {
    Array.prototype.forEach.call(document.querySelectorAll('#filters button'), function (b) {
      b.addEventListener('click', function () { filter = b.dataset.filter; drawFilters(); });
    });
  }

  // Selected words inside an item offer "Comment on selection", next to the selection.
  function setUpSelection() {
    var pop = document.getElementById('sel-pop');
    var chosen = null;
    document.addEventListener('selectionchange', function () {
      var sel = window.getSelection();
      var at = sel && sel.anchorNode && (sel.anchorNode.nodeType === 1 ? sel.anchorNode : sel.anchorNode.parentElement);
      var node = at && at.closest('#doc [data-block]');
      var quote = can.comment && node ? selectedQuote(node) : '';
      if (!quote) { pop.hidden = true; chosen = null; return; }
      chosen = { block: node.dataset.block, quote: quote };
      var r = sel.getRangeAt(0).getBoundingClientRect();
      pop.hidden = false;
      pop.style.top = Math.max(8, r.top - pop.offsetHeight - 8) + 'px';
      pop.style.left = Math.max(8, Math.min(window.innerWidth - pop.offsetWidth - 8, r.left)) + 'px';
    });
    pop.addEventListener('mousedown', function (e) { e.preventDefault(); });   // keep the selection
    pop.addEventListener('click', function () {
      if (!chosen) return;
      pop.hidden = true;
      openComposer(chosen.block, chosen.quote);
    });
    window.addEventListener('scroll', function () { pop.hidden = true; }, { passive: true });
  }

  // The rails stay under the top bar, whose height changes with the text size and the screen width.
  function setUpLayout() {
    var bar = document.getElementById('bar');
    function measure() { document.documentElement.style.setProperty('--bar-h', bar.offsetHeight + 'px'); }
    measure();
    if (window.ResizeObserver) new ResizeObserver(measure).observe(bar);
    var waiting = false;
    window.addEventListener('scroll', function () {
      if (waiting) return;
      waiting = true;
      requestAnimationFrame(function () { waiting = false; followScroll(); });
    }, { passive: true });
  }

  // The keys. None fires while the reader types in a text box, with a dialog open, or on the Workflow tab.
  // J and K move between the items of the document, N goes to the next open question, C comments on the
  // item in focus, 1-9 pick (or, for an invited person, vote for) an option of the card in focus, and
  // Ctrl+Enter (Cmd+Enter on a Mac) opens the submit dialog.
  var MAC = /Mac|iPhone|iPad/.test(navigator.platform || '');

  function typing(node) {
    if (!node || node.nodeType !== 1) return false;
    if (node.isContentEditable || /^(TEXTAREA|SELECT)$/.test(node.tagName)) return true;
    return node.tagName === 'INPUT' && !/^(radio|checkbox|button|submit|reset|range|color|file)$/.test(node.type);
  }

  function units() {
    return Array.prototype.filter.call(document.querySelectorAll('#doc .unit'), function (n) { return n.checkVisibility(); });
  }

  function focusUnit(node) {
    if (!node.hasAttribute('tabindex')) node.tabIndex = -1;
    node.focus({ preventScroll: true });
    node.scrollIntoView({ block: 'nearest', behavior: reducedMotion() ? 'auto' : 'smooth' });
  }

  function keyList() {
    var list = [['J', 'next item'], ['K', 'previous item'], ['N', 'next open question']];
    if (can.comment) list.push(['C', 'comment on the item']);
    if (can.pick) list.push(['1–9', 'pick an option']);
    else if (can.vote) list.push(['1–9', 'vote for an option']);
    if (can.submit && !submitted) list.push([MAC ? '⌘+Enter' : 'Ctrl+Enter', 'submit the round']);
    return list;
  }

  function drawKeys() {
    var box = document.getElementById('keys');
    box.textContent = '';
    keyList().forEach(function (k) {
      var item = el('li');
      item.appendChild(el('kbd', null, k[0]));
      item.appendChild(document.createTextNode(' ' + k[1]));
      box.appendChild(item);
    });
  }

  function setUpKeys() {
    document.addEventListener('keydown', function (e) {
      if (e.defaultPrevented || typing(e.target) || document.querySelector('dialog[open]')) return;
      if (document.getElementById('review-tab').hidden) return;
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && !e.altKey) {
        var submit = document.getElementById('submit-round');
        if (submit) { e.preventDefault(); submit.click(); }
        return;
      }
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      var at = document.activeElement && document.activeElement.closest && document.activeElement.closest('#doc .unit');
      var key = e.key.toLowerCase();
      if (key === 'j' || key === 'k') {
        var list = units(), i = list.indexOf(at);
        var to = key === 'j' ? list[i + 1] || (i < 0 ? list[0] : null) : i > 0 ? list[i - 1] : null;
        if (to) { e.preventDefault(); focusUnit(to); }
      } else if (key === 'n') {
        var next = document.querySelector('#next-question button');
        if (next) { e.preventDefault(); next.click(); }
      } else if (key === 'c' && at && can.comment) {
        e.preventDefault();
        openComposer(at.dataset.block, '');
      } else if (/^[1-9]$/.test(e.key) && at && blocksById[at.dataset.block].type === 'question') {
        var card = blocksById[at.dataset.block], option = card.options[Number(e.key) - 1];
        if (!option) return;
        e.preventDefault();
        if (can.pick) {
          var radio = at.querySelector('.option[data-option="' + CSS.escape(option.id) + '"] input');
          radio.checked = true;
          sendPick(card, option.id);
        } else if (can.vote) {
          sendVote(card, option, at.querySelector('.options > .error'));
        }
      }
    });
  }

  // Tell the server that this page is open, for the leader's list of who is here now.
  function sayOpen() {
    return api('/api/presence', {});
  }

  setUpTheme();
  setUpTabs();
  setUpFilters();
  setUpSelection();
  setUpLayout();
  setUpKeys();
  closeOnClickOutside(document.getElementById('shot-dialog'));
  ['focusout', 'input', 'submit'].forEach(function (type) { document.addEventListener(type, checkWaitingRound); });
  // The picks come before the first draw, so a card never shows as open for a moment when it is decided.
  Promise.all([api('/api/state'), api('/api/answers')])
    .then(function (both) {
      lastAnswers = JSON.stringify(both[1].answers);
      takeAnswers(both[1].answers);
      render(both[0]);
    })
    .then(function () { sayOpen().catch(function () {}); })
    .then(refreshAnswers)
    .then(refreshVotes)
    .then(refreshComments)
    .then(refreshActivity)
    .then(refreshFinal)
    .then(refreshChat)
    .then(refreshWorkflow)
    .then(refreshTodos)
    .then(refreshPictures)
    .then(function () { setInterval(function () {
      sayOpen().catch(function () {});
      refreshComments().catch(function () {});
      refreshAnswers().catch(function () {});
      refreshVotes().catch(function () {});
      checkRound().catch(function () {});
      refreshActivity().catch(function () {});
      refreshFinal().catch(function () {});
      refreshChat().catch(function () {});
      refreshWorkflow().catch(function () {});
      refreshTodos().catch(function () {});
      refreshPictures().catch(function () {});
    }, POLL_MS); })
    .catch(function (e) { document.getElementById('topic').textContent = e.message; });
})();
