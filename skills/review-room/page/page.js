// review-room page: reads the round from the server and renders it, with the
// conversation of each item in place under that item.
// All text is inserted as text, never as HTML.
(function () {
  'use strict';
  var token = new URLSearchParams(location.search).get('t') || '';
  var POLL_MS = 3000;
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
  var questions = [];      // the question cards of the round, in document order
  var lastVisited = null;  // the card "Next open question" went to last
  var lastWorkflow = '';   // the workflow as the bar and the tab draw it now, so a poll redraws only on a change
  // The names of the text fields of a block, as a question card and a proposed change show them.
  var FIELD_NAMES = { title: 'Title', text: 'Text', problem: 'The problem', decide: 'What you decide',
                      why: 'Why it matters' };
  var RATINGS = [['user_experience', 'User experience'], ['correctness', 'Correctness'],
                 ['risk', 'Risk'], ['cost', 'Cost']];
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
    return fetch(path + '?t=' + encodeURIComponent(token), init).then(function (r) {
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
      var id = n.dataset.block || n.dataset.option || n.dataset.step || n.id;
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

  // The form for a new comment on a block, or for a reply to one comment.
  function openForm(node, quote, replyTo, quiet) {
    var slot = node.querySelector(':scope > .compose, :scope > .section-conversation > .compose');
    slot.textContent = '';
    var form = el('form', 'form');
    if (replyTo) form.appendChild(el('p', 'hint', 'Reply to ' + replyTo.author + ': ' + replyTo.text));
    if (quote) form.appendChild(el('blockquote', 'quote', quote));
    var box = el('textarea');
    box.rows = 3;
    box.required = true;
    box.setAttribute('aria-label', replyTo ? 'Your reply' : 'Your comment');
    form.appendChild(box);
    var save = el('button', 'primary', 'Save');
    save.type = 'submit';
    var cancel = el('button', null, 'Cancel');
    cancel.type = 'button';
    cancel.addEventListener('click', function () { slot.textContent = ''; });
    var row = el('div', 'actions');
    row.appendChild(save);
    row.appendChild(cancel);
    form.appendChild(row);
    var error = el('p', 'error');
    error.setAttribute('role', 'alert');
    form.appendChild(error);
    form.draft = { block: node.dataset.block, quote: quote, replyTo: replyTo, box: box };
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var payload = replyTo ? { text: box.value } : { block: node.dataset.block, text: box.value };
      if (quote && !replyTo) payload.quote = quote;
      var path = replyTo ? '/api/comments/' + encodeURIComponent(replyTo.id) + '/replies' : '/api/comments';
      save.disabled = true;
      api(path, payload)
        .then(function () { slot.textContent = ''; return refreshComments(); })
        .catch(function (err) { error.textContent = err.message; save.disabled = false; });
    });
    slot.appendChild(form);
    if (!quiet) box.focus();
    return box;
  }

  // The "Comment" button, the conversation and the form slot of one block.
  function addConversation(node, where, label) {
    if (can.comment) {
      var button = el('button', 'comment-button', label);
      button.type = 'button';
      var quote = '';
      // Read the selection before the click moves the focus and clears it.
      button.addEventListener('mousedown', function () { quote = selectedQuote(node); });
      button.addEventListener('click', function () { openForm(node, quote); quote = ''; });
      where.appendChild(button);
    }
    where.appendChild(el('div', 'thread'));
    where.appendChild(el('div', 'compose'));
  }

  // A block that is new or changed since the round before gets a "New" mark; a block that the
  // leader changed with Apply gets an "Updated" mark.
  function markNew(node, block) {
    if (newBlocks[block.id]) {
      node.classList.add('new');
      node.appendChild(el('p', 'badge', 'New'));
    }
    if (updatedBlocks[block.id]) {
      node.classList.add('updated');
      node.appendChild(el('p', 'badge outline', 'Updated'));
    }
  }

  function renderItem(block) {
    var node = el(block.type === 'item' ? 'li' : 'div', 'item ' + block.type);
    node.id = 'b-' + block.id;
    node.dataset.block = block.id;
    markNew(node, block);
    node.appendChild(el('p', 'say', block.text || ''));
    addConversation(node, node, 'Comment');
    return node;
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
    var node = el('figure', 'item diagram');
    node.id = 'b-' + block.id;
    node.dataset.block = block.id;
    markNew(node, block);
    node.appendChild(el('p', 'say diagram-title', block.title));
    node.appendChild(drawingOf(block));
    if (block.caption) node.appendChild(el('p', 'say caption', block.caption));
    if (block.mermaid !== undefined && can.improve_diagram) node.appendChild(improveButton(block));
    addConversation(node, node, 'Comment');
    return node;
  }

  function pickedOption(card) {
    return card.options.filter(function (o) { return o.id === picks[card.id]; })[0] || null;
  }

  function showPick(node, card) {
    var line = node.querySelector(':scope > .pick');
    var option = pickedOption(card);
    Array.prototype.forEach.call(node.querySelectorAll('.option'), function (box) {
      box.toggleAttribute('data-picked', !!option && box.dataset.option === option.id);
    });
    line.textContent = !option ? 'No option picked yet.'
      : (can.pick ? 'Your pick: ' : 'The leader picked: ') + option.label;
  }

  function renderOption(card, option, error) {
    var box = el('div', 'option' + (option.id === card.recommended ? ' recommended' : ''));
    box.dataset.option = option.id;
    var head = el('label', 'option-head');
    if (can.pick) {
      var radio = el('input');
      radio.type = 'radio';
      radio.name = 'pick-' + card.id;
      radio.value = option.id;
      radio.checked = picks[card.id] === option.id;
      radio.addEventListener('change', function () {
        var before = picks[card.id];
        error.textContent = '';
        api('/api/answers', { question: card.id, option: option.id })
          .then(function (answer) { picks[card.id] = answer.option; })
          .catch(function (err) {
            error.textContent = err.message;
            Array.prototype.forEach.call(box.parentNode.querySelectorAll('input'), function (r) {
              r.checked = r.value === before;
            });
          })
          .then(function () { showPick(document.getElementById('b-' + card.id), card); renderNext(); });
      });
      head.appendChild(radio);
    }
    head.appendChild(el('span', 'say option-label', option.label));
    if (option.id === card.recommended) head.appendChild(el('span', 'badge', 'Recommended'));
    box.appendChild(head);
    [['Example: ', option.example], ['Weakest point: ', option.weakness]].forEach(function (f) {
      var line = el('p', 'option-text');
      line.appendChild(el('span', 'label', f[0]));
      line.appendChild(el('span', 'say', f[1]));
      box.appendChild(line);
    });
    var ratings = el('ul', 'ratings');
    RATINGS.forEach(function (r) {
      ratings.appendChild(el('li', null, r[1] + ': ' + option.ratings[r[0]] + ' of 5'));
    });
    box.appendChild(ratings);
    var tally = el('div', 'votes');
    tally.setAttribute('role', 'status');
    box.appendChild(tally);
    return box;
  }

  // The votes on one option: the count with the names, and for an invited person a button to vote.
  function showVotes(card, option, error) {
    var tally = document.querySelector('#b-' + CSS.escape(card.id) + ' .option[data-option="' + CSS.escape(option.id) + '"] .votes');
    if (!tally) return;
    tally.textContent = '';
    var cast = votes.filter(function (v) { return v.question === card.id && v.option === option.id; });
    var names = cast.map(function (v) { return v.author; });
    tally.appendChild(el('span', null, !names.length ? 'No votes yet.'
      : names.length + (names.length === 1 ? ' vote: ' : ' votes: ') + names.join(', ')));
    var mine = cast.some(function (v) { return v.by === myLink; });
    if (mine) tally.appendChild(el('span', 'badge', 'Your vote'));
    if (!can.vote || mine) return;
    var button = el('button', 'vote', 'Vote for this option');
    button.type = 'button';
    button.addEventListener('click', function () {
      button.disabled = true;
      error.textContent = '';
      api('/api/votes', { question: card.id, option: option.id })
        .then(function () { lastVotes = ''; return refreshVotes(); })
        .catch(function (err) { error.textContent = err.message; button.disabled = false; });
    });
    tally.appendChild(button);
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
      keep(showAllVotes);
    });
  }

  // A question card: the problem, what the leader decides, why it matters, and the options.
  function renderQuestion(card) {
    var node = el('div', 'item question');
    node.id = 'b-' + card.id;
    node.dataset.block = card.id;
    node.tabIndex = -1;   // "Next open question" moves the focus here
    markNew(node, card);
    node.appendChild(el('p', 'badge importance', card.importance));
    node.appendChild(el('h3', 'say', card.title));
    ['problem', 'decide', 'why'].forEach(function (field) {
      node.appendChild(el('p', 'label', FIELD_NAMES[field]));
      node.appendChild(el('p', 'say', card[field]));
    });
    var options = el('fieldset', 'options');
    options.appendChild(el('legend', null, 'Options'));
    options.appendChild(el('p', 'hint', 'Ratings go from 1 to 5, and 5 is best. For risk, 5 is the least risk.'));
    options.appendChild(el('p', 'hint', 'Invited people vote. Votes are advice. The leader\'s pick decides.'));
    var error = el('p', 'error');
    error.setAttribute('role', 'alert');
    card.options.forEach(function (o) { options.appendChild(renderOption(card, o, error)); });
    options.appendChild(error);
    node.appendChild(options);
    var pick = el('p', 'pick');
    pick.setAttribute('role', 'status');
    node.appendChild(pick);
    showPick(node, card);
    addConversation(node, node, 'Comment');
    questions.push(card);
    return node;
  }

  function openQuestions() {
    return questions.filter(function (card) { return !pickedOption(card); });
  }

  // "Next open question" in the sticky bar: the count, and a visit to each unanswered card in turn.
  function renderNext() {
    var slot = document.getElementById('next-question');
    if (!slot) return;
    slot.textContent = '';
    if (!questions.length) return;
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
      var card = later[0] || open[0];
      lastVisited = card.id;
      var node = document.getElementById('b-' + card.id);
      node.scrollIntoView({ block: 'center' });
      node.focus({ preventScroll: true });
    });
    slot.appendChild(next);
  }

  function renderSection(block) {
    var s = el('section', 'block');
    s.id = 'b-' + block.id;
    s.dataset.block = block.id;
    markNew(s, block);
    s.appendChild(el('h2', 'say', block.title || ''));
    String(block.text || '').split(/\n\s*\n/).forEach(function (para) {
      if (para.trim()) s.appendChild(el('p', 'say', para.trim()));
    });
    var list = null;
    (block.blocks || []).forEach(function (b) {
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
    var conversation = el('div', 'section-conversation');
    s.appendChild(conversation);
    addConversation(s, conversation, 'Comment on this section');
    return s;
  }

  function renderMessage(m, cls) {
    var n = el('div', cls);
    n.appendChild(el('p', 'by', m.author + ' · round ' + m.round));
    n.appendChild(el('p', 'said', m.text));
    return n;
  }

  var STATUS = { included: 'In the final input', not_included: 'Not included' };

  function renderComment(c) {
    var card = el('article', 'comment');
    if (c.quote) card.appendChild(el('blockquote', 'quote', c.quote));
    card.appendChild(renderMessage(c, 'message'));
    if (STATUS[c.status]) card.appendChild(el('p', 'badge status ' + c.status, STATUS[c.status]));
    c.replies.forEach(function (r) { card.appendChild(renderMessage(r, 'message reply')); });
    return card;
  }

  function renderComments(comments) {
    var shown = {};
    Array.prototype.forEach.call(document.querySelectorAll('[data-block]'), function (node) {
      var thread = node.querySelector(':scope > .thread, :scope > .section-conversation > .thread');
      thread.textContent = '';
      shown[node.dataset.block] = true;
      comments.filter(function (c) { return c.block === node.dataset.block; }).forEach(function (c) {
        var card = renderComment(c);
        if (can.reply) {
          var reply = el('button', 'link', 'Reply');
          reply.type = 'button';
          reply.addEventListener('click', function () { openForm(node, '', c); });
          card.appendChild(reply);
        }
        thread.appendChild(card);
      });
    });
    // A comment whose block left the document in a later round stays visible here.
    var earlier = document.getElementById('earlier');
    earlier.textContent = '';
    var left = comments.filter(function (c) { return !shown[c.block]; });
    earlier.hidden = left.length === 0;
    if (!left.length) return;
    earlier.appendChild(el('h2', null, 'Comments on items that are no longer in the document'));
    left.forEach(function (c) {
      earlier.appendChild(el('p', 'hint', 'On item ' + c.block + ', round ' + c.round));
      earlier.appendChild(renderComment(c));
    });
  }

  function refreshComments() {
    return api('/api/comments').then(function (data) {
      var text = JSON.stringify(data.comments);
      if (text === lastComments) return;
      lastComments = text;
      keep(function () { renderComments(data.comments); });
    });
  }

  // The state of the round, for everyone; the leader also gets the buttons that change it.
  function renderRoundState(state) {
    var slot = document.getElementById('round-state');
    if (!slot || !state.round) return;
    var key = [state.comments, state.blind, state.submitted, state.finished, JSON.stringify(state.next_round)].join();
    if (slot.firstChild && key === shownRoundState) return;
    shownRoundState = key;
    slot.textContent = '';
    var choiceSlot = document.getElementById('next-round');
    if (choiceSlot) choiceSlot.textContent = '';
    if (state.finished) {
      slot.appendChild(el('p', null, 'The review is finished. You can read the page; nobody comments, votes or picks now.'));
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
      slot.appendChild(b);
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
    return api('/api/final').then(function (final) { keep(function () { showFinal(final); }); });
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

  // The sticky bar: the round state, "Submit round to Claude" for the leader, and the reload notice.
  function renderBar(state) {
    var bar = document.getElementById('bar');
    bar.textContent = '';
    var notice = el('div', 'notice');
    notice.id = 'reload';
    notice.setAttribute('role', 'status');
    bar.appendChild(notice);
    var next = el('div', 'notice');
    next.id = 'next-question';
    bar.appendChild(next);
    renderNext();
    var roundState = el('div', 'notice');
    roundState.id = 'round-state';
    roundState.setAttribute('role', 'status');
    bar.appendChild(roundState);
    var choice = el('div', 'notice');   // outside the status region: it holds controls, not news
    choice.id = 'next-round';
    bar.appendChild(choice);
    renderRoundState(state);
    var doneMark = el('div', 'notice');
    doneMark.id = 'done-mark';
    doneMark.setAttribute('role', 'status');
    bar.appendChild(doneMark);
    shownDone = '';
    renderDone(state);
    if (!can.submit || !state.round || state.finished) return;
    var error = el('p', 'error');
    error.setAttribute('role', 'alert');
    function submitted() {
      bar.insertBefore(el('p', 'done', 'Submitted. Claude is working on the next round.'), error);
    }
    if (state.submitted) {
      bar.appendChild(error);
      return submitted();
    }
    var submit = el('button', 'primary', 'Submit round to Claude');
    submit.type = 'button';
    submit.addEventListener('click', function () {
      submit.disabled = true;
      error.textContent = '';
      // Text in the final-input box that is not saved yet: save it and stop, so the leader reads the
      // preview first. The preview always shows exactly what Claude receives.
      if (finalParts && finalParts.box.value !== finalSaved) {
        saveFinal()
          .then(function () { error.textContent = 'Your text is saved. Read the preview, then submit again.'; })
          .catch(function (err) { error.textContent = err.message; })
          .then(function () { submit.disabled = false; });
        return;
      }
      api('/api/submit', { round: state.round })
        .then(function () { submit.remove(); submitted(); })
        .catch(function (err) { error.textContent = err.message; submit.disabled = false; })
        .then(function () { return refreshFinal(); });   // the left-out check may have found new points
    });
    bar.appendChild(submit);
    bar.appendChild(error);
  }

  // The reload bar: what changed, and a Reload button. A new round replaces a notice about an Apply.
  function offerReload(said, newRound) {
    var notice = document.getElementById('reload');
    if (notice.dataset.said === said || (notice.textContent && !newRound)) return;
    notice.textContent = '';
    notice.dataset.said = said;
    notice.appendChild(el('span', null, said));
    var reload = el('button', 'primary', 'Reload');
    reload.type = 'button';
    reload.addEventListener('click', function () { location.reload(); });
    notice.appendChild(reload);
  }

  // Draw the round again, with its conversations, for example after a change of what the reader may do.
  function redraw(state) {
    var drafts = Array.prototype.map.call(document.querySelectorAll('#doc form.form'), function (form) {
      return { block: form.draft.block, quote: form.draft.quote, replyTo: form.draft.replyTo, text: form.draft.box.value };
    });
    keep(function () {
      render(state);
      // A comment or a reply that is still being written stays open, if the reader may still send it.
      drafts.forEach(function (d) {
        var node = document.querySelector('[data-block="' + CSS.escape(d.block) + '"]');
        if (node && (d.replyTo ? can.reply : can.comment)) openForm(node, d.quote, d.replyTo, true).value = d.text;
      });
    });
    lastComments = '';
    lastChat = '';
    return Promise.all([refreshComments(), refreshChat(), refreshWorkflow()]);
  }

  // A page opened before Claude published a new round says so, and offers a reload; so does a page
  // that is open when the leader applies a change from the chat.
  // In the same round, the page follows the round state: when what the reader may do changes
  // (comments close, or the leader submits), the page draws the round again.
  function checkRound() {
    return api('/api/state').then(function (state) {
      if (state.round === shownRound) {
        if (state.can.join() !== lastCan) return redraw(state);
        if (state.updated.join() !== shownUpdated) offerReload('The leader applied a change from the chat. ');
        return keep(function () { renderDone(state); renderRoundState(state); });
      }
      if (state.round > shownRound) offerReload('Claude published round ' + state.round + '. ', true);
    });
  }

  function renderChanges(state) {
    var box = el('section', 'block changes');
    box.appendChild(el('h2', null, 'What changed in round ' + state.round));
    var list = el('ul', 'items');
    state.changes.forEach(function (c) { list.appendChild(el('li', null, c)); });
    box.appendChild(list);
    return box;
  }

  // The leader's picks. Other open pages follow a new pick without a reload.
  function refreshAnswers() {
    return api('/api/answers').then(function (data) {
      var text = JSON.stringify(data.answers);
      if (text === lastAnswers) return;
      lastAnswers = text;
      picks = {};
      data.answers.forEach(function (a) { picks[a.question] = a.option; });
      keep(function () {
        questions.forEach(function (card) {
          var node = document.getElementById('b-' + card.id);
          Array.prototype.forEach.call(node.querySelectorAll('input'), function (r) {
            r.checked = r.value === picks[card.id];
          });
          showPick(node, card);
        });
        renderNext();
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
      : e.type === 'reply' ? ' replied on ' : ' commented on ';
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
    if (!can.read_activity) { panel.hidden = true; return Promise.resolve(); }
    return api('/api/activity').then(function (data) {
      var text = JSON.stringify(data);
      if (text === lastActivity) return;
      lastActivity = text;
      keep(function () { drawActivity(panel, data); });
    });
  }

  // The people and the activity lines of the panel.
  function drawActivity(panel, data) {
    panel.hidden = false;
    panel.textContent = '';
    panel.appendChild(el('h2', null, 'People'));
    var people = el('ul', 'people');
    data.people.forEach(function (p) { people.appendChild(personLine(p)); });
    panel.appendChild(people);
    panel.appendChild(el('h2', null, 'Activity'));
    if (!data.activity.length) panel.appendChild(el('p', 'hint', 'No comments or votes yet.'));
    var list = el('div', 'entries');
    data.activity.forEach(function (e) { list.appendChild(activityLine(e)); });
    panel.appendChild(list);
  }

  // The leader's chat with Claude. Claude answers here, and may propose a change to the wording of
  // the page; it changes the page only when the leader clicks Apply. Answers and decisions change in a round.

  function buildChat() {
    var panel = document.getElementById('chat');
    panel.textContent = '';
    var parts = { messages: el('div', 'messages'), status: el('p', 'hint'), box: el('textarea'),
                  send: el('button', 'primary', 'Send'), error: el('p', 'error') };
    panel.appendChild(el('h2', null, 'Chat with Claude'));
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
    panel.hidden = false;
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
      box.appendChild(el('p', 'badge', 'Applied'));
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
    var panel = document.getElementById('chat');
    if (!can.chat) { panel.hidden = true; return Promise.resolve(); }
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
    var copy = el('button', null, 'Copy');
    copy.type = 'button';
    copy.setAttribute('aria-label', 'Copy the command ' + command);
    var status = el('span', 'hint copied');
    status.setAttribute('role', 'status');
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
    row.appendChild(code);
    row.appendChild(copy);
    row.appendChild(status);
    return row;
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

  // The workflow bar at the top of every page: the current step, and what the next step needs.
  function renderWorkflowBar(wf) {
    var panel = document.getElementById('workflow');
    panel.textContent = '';
    var at = wf.steps.map(function (s) { return s.id; }).indexOf(wf.step);
    panel.appendChild(el('p', 'step-now', 'Step ' + (at + 1) + ' of ' + wf.steps.length + ': ' + wf.name));
    var steps = el('ol', 'steps');
    wf.steps.forEach(function (s, i) {
      var item = el('li', i < at ? 'past' : i === at ? 'current' : 'later', s.name);
      if (i === at) item.setAttribute('aria-current', 'step');
      steps.appendChild(item);
    });
    panel.appendChild(steps);
    if (wf.finished) panel.appendChild(renderFinished(wf.finished));
    if (wf.next) renderNextStep(panel, wf);
    else panel.appendChild(el('p', 'hint', 'This is the last step of the flow.'));
    panel.hidden = false;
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
    var list = el('ol', 'flow-steps');
    wf.steps.forEach(function (s) {
      var item = el('li', s.id === wf.step ? 'current' : null);
      item.dataset.step = s.id;
      var head = el('h3', null, s.name);
      if (s.id === wf.step) {
        item.setAttribute('aria-current', 'step');
        head.appendChild(el('span', 'badge', 'You are here'));
      }
      item.appendChild(head);
      item.appendChild(el('p', null, s.does));
      item.appendChild(el('p', 'label', 'You type:'));
      item.appendChild(commandLine(s.command));
      list.appendChild(item);
    });
    panel.appendChild(list);
    renderTickets(panel, wf.tickets);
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

  // The tickets of the spec issue, with their state. The server reads them from GitHub on a timer;
  // after a failed read it keeps the last list, and the page says when that list was read.
  function renderTickets(panel, t) {
    var box = el('section', 'tickets');
    box.id = 'tickets';
    box.setAttribute('aria-label', 'Tickets');
    panel.appendChild(box);
    box.appendChild(el('h2', null, 'Tickets'));
    if (!t || !t.linked) {
      box.appendChild(el('p', 'hint', 'No spec issue yet. When the spec issue exists, Claude links it, ' +
        'and its tickets show here.'));
      return;
    }
    var head = el('p', null, 'The tickets of the spec issue ');
    head.appendChild(githubLink(t.spec_url, t.repo + '#' + t.spec));
    head.appendChild(document.createTextNode('. The list updates from GitHub every minute.'));
    box.appendChild(head);
    if (t.list && !t.list.length) box.appendChild(el('p', 'hint', 'The spec issue has no tickets yet.'));
    if (t.list && t.list.length) {
      var list = el('ul', 'ticket-list');
      t.list.forEach(function (ticket) {
        var item = el('li', 'ticket');
        item.dataset.state = ticket.state;
        item.appendChild(el('span', 'badge ticket-state', ticket.state_name));
        item.appendChild(githubLink(ticket.url, '#' + ticket.number + ' ' + ticket.title));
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

  function refreshWorkflow() {
    return api('/api/workflow').then(function (wf) {
      var text = JSON.stringify(wf);
      if (text === lastWorkflow) return;
      lastWorkflow = text;
      keep(function () {
        renderWorkflowBar(wf);
        renderWorkflowTab(wf);
      });
    });
  }

  // The two tabs: the review itself, and the Workflow tab. The arrow keys move between them.
  function setUpTabs() {
    var tabs = Array.prototype.slice.call(document.querySelectorAll('[role=tab]'));
    function show(tab) {
      tabs.forEach(function (t) {
        var on = t === tab;
        t.setAttribute('aria-selected', String(on));
        t.tabIndex = on ? 0 : -1;
        document.getElementById(t.getAttribute('aria-controls')).hidden = !on;
      });
    }
    tabs.forEach(function (tab, i) {
      tab.addEventListener('click', function () { show(tab); });
      tab.addEventListener('keydown', function (e) {
        var step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
        if (!step) return;
        var to = tabs[(i + step + tabs.length) % tabs.length];
        show(to);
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
    finalShown = '';
    finalSaved = '';
    finalParts = null;
    document.title = state.topic + ' · review';
    document.getElementById('topic').textContent = state.topic;
    document.getElementById('meta').textContent =
      (state.round ? 'Round ' + state.round : 'Nothing published yet') + ' · Reading as ' + me.name;
    var doc = document.getElementById('doc');
    doc.textContent = '';
    if (state.changes.length) doc.appendChild(renderChanges(state));
    state.blocks.forEach(function (b) { if (b.type === 'section') doc.appendChild(renderSection(b)); });
    var earlier = el('section', 'block earlier');
    earlier.id = 'earlier';
    earlier.hidden = true;
    doc.appendChild(earlier);
    renderBar(state);
    showAllVotes();
  }

  // Tell the server that this page is open, for the leader's list of who is here now.
  function sayOpen() {
    return api('/api/presence', {});
  }

  setUpTabs();
  api('/api/state')
    .then(render)
    .then(function () { sayOpen().catch(function () {}); })
    .then(refreshAnswers)
    .then(refreshVotes)
    .then(refreshComments)
    .then(refreshActivity)
    .then(refreshFinal)
    .then(refreshChat)
    .then(refreshWorkflow)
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
    }, POLL_MS); })
    .catch(function (e) { document.getElementById('topic').textContent = e.message; });
})();
