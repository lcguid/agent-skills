// review-room page: reads the round from the server and renders it, with the
// conversation of each item in place under that item.
// All text is inserted as text, never as HTML.
(function () {
  'use strict';
  var token = new URLSearchParams(location.search).get('t') || '';
  var POLL_MS = 3000;
  var me = { name: '', role: '' };
  var lastComments = '';
  var shownRound = 0;
  var newBlocks = {};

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
  function openForm(node, quote, replyTo) {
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
    box.focus();
  }

  // The "Comment" button, the conversation and the form slot of one block.
  function addConversation(node, where, label) {
    if (me.role === 'leader') {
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

  // A block that is new or changed since the round before gets a "New" mark.
  function markNew(node, block) {
    if (!newBlocks[block.id]) return;
    node.classList.add('new');
    node.appendChild(el('p', 'badge', 'New'));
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

  function renderComment(c) {
    var card = el('article', 'comment');
    if (c.quote) card.appendChild(el('blockquote', 'quote', c.quote));
    card.appendChild(renderMessage(c, 'message'));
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
        if (me.role === 'leader') {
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
      renderComments(data.comments);
    });
  }

  // The sticky bar: "Submit round to Claude" for the leader, and the reload notice.
  function renderBar(state) {
    var bar = document.getElementById('bar');
    bar.textContent = '';
    var notice = el('div', 'notice');
    notice.id = 'reload';
    notice.setAttribute('role', 'status');
    bar.appendChild(notice);
    if (me.role !== 'leader' || !state.round) return;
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
      api('/api/submit', { round: state.round })
        .then(function () { submit.remove(); submitted(); })
        .catch(function (err) { error.textContent = err.message; submit.disabled = false; });
    });
    bar.appendChild(submit);
    bar.appendChild(error);
  }

  // A page opened before Claude published a new round says so, and offers a reload.
  function checkRound() {
    return api('/api/state').then(function (state) {
      var notice = document.getElementById('reload');
      if (state.round <= shownRound || notice.textContent) return;
      notice.appendChild(el('span', null, 'Claude published round ' + state.round + '. '));
      var reload = el('button', 'primary', 'Reload');
      reload.type = 'button';
      reload.addEventListener('click', function () { location.reload(); });
      notice.appendChild(reload);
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

  function render(state) {
    me = state.me;
    shownRound = state.round;
    newBlocks = {};
    state['new'].forEach(function (id) { newBlocks[id] = true; });
    document.title = state.topic + ' · review';
    document.getElementById('topic').textContent = state.topic;
    document.getElementById('meta').textContent = state.round ? 'Round ' + state.round : 'Nothing published yet';
    var doc = document.getElementById('doc');
    doc.textContent = '';
    if (state.changes.length) doc.appendChild(renderChanges(state));
    state.blocks.forEach(function (b) { if (b.type === 'section') doc.appendChild(renderSection(b)); });
    var earlier = el('section', 'block earlier');
    earlier.id = 'earlier';
    earlier.hidden = true;
    doc.appendChild(earlier);
    renderBar(state);
  }

  api('/api/state')
    .then(render)
    .then(refreshComments)
    .then(function () { setInterval(function () {
      refreshComments().catch(function () {});
      checkRound().catch(function () {});
    }, POLL_MS); })
    .catch(function (e) { document.getElementById('topic').textContent = e.message; });
})();
