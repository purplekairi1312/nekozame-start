// nekozame-start: the page. A picture behind, widgets placed on a 3x3 grid, and a settings
// panel at the side, the way Tabliss (https://tabliss.io, GPL-3.0) works; none of its code is here.
// Copyright (C) 2026 purplekairi1312  SPDX-License-Identifier: GPL-3.0-or-later
(function () {
  'use strict';
  var DATA = JSON.parse(document.getElementById('data').textContent);
  var LAYOUT = DATA.layout;
  var api = location.protocol + '//' + location.hostname + ':' + (DATA.port || '8934');
  var $ = function (id) { return document.getElementById(id); };
  var ticks = [], panelOpen = false, focus = false, dirty = false, saving = null, said = '';
  var POSITIONS = ['topLeft', 'topCentre', 'topRight', 'middleLeft', 'middleCentre', 'middleRight', 'bottomLeft', 'bottomCentre', 'bottomRight'];
  var ENGINES = [['DuckDuckGo', 'https://duckduckgo.com/?q=%s'], ['Startpage', 'https://www.startpage.com/sp/search?query=%s'],
    ['Brave', 'https://search.brave.com/search?q=%s'], ['Mojeek', 'https://www.mojeek.com/search?q=%s'],
    ['Wikipedia', 'https://en.wikipedia.org/w/index.php?search=%s'], ['Google', 'https://www.google.com/search?q=%s'],
    ['Bing', 'https://www.bing.com/search?q=%s']];

  function el(tag, attrs, kids) {
    var e = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === 'text') e.textContent = v;
      else if (k.slice(0, 2) === 'on') e.addEventListener(k.slice(2), v);
      else if (k === 'value') e.value = v;
      else if (k === 'checked') e.checked = !!v;
      else e.setAttribute(k, v === true ? '' : v);
    });
    (kids || []).forEach(function (k) { if (k) e.appendChild(typeof k === 'string' ? document.createTextNode(k) : k); });
    return e;
  }
  function size(n) {
    var u = ['B', 'KiB', 'MiB', 'GiB', 'TiB'], i = 0;
    n = Number(n) || 0;
    while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
    return (i && n < 10 ? n.toFixed(1) : Math.round(n)) + ' ' + u[i];
  }
  function answer(w, box) {      // what the server found for this widget, or its error in small
    var a = (DATA.widgets || {})[w.id];
    if (a && a.error) box.appendChild(el('small', { 'class': 'err', text: a.error }));
    return a && !a.error ? a : null;
  }
  function dayKey(d) { return d.getFullYear() + '-' + ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2); }
  function sideOf() {            // where the photo goes beside its neighbour, by the picture behind
    var name = decodeURIComponent((($('bg').dataset.url || '').split('/').pop() || ''));
    return ((LAYOUT.background || {}).sides || {})[name] || (/\.right\.[a-z]+$/i.test(name) ? 'tilt' : 'left');
  }
  function copy(text) {          // works on plain http too, where the clipboard API is not offered
    return function (e) {
      var b = e.currentTarget, t = el('textarea', { value: text, style: 'position:fixed;opacity:0' });
      document.body.appendChild(t); t.select();
      try { document.execCommand('copy'); b.textContent = 'Copied'; setTimeout(function () { b.textContent = text; }, 900); } catch (x) {}
      t.remove();
    };
  }
  function pick(list) { return list[Math.floor(Math.random() * list.length)]; }
  function typing() { return /^(INPUT|TEXTAREA|SELECT)$/.test((document.activeElement || {}).tagName || ''); }

  // ---- the widgets ----------------------------------------------------------------
  // draw(box, data, widget) fills the box; fields are what the settings panel offers for it:
  // [key, label, type, default or options, shown-when, min, max, step]
  var shownPhoto = '';
  var W = {
    time: {
      name: 'Time', description: 'Clock and date', size: 24,
      fields: [['mode', 'Format', 'select', [['24', '24-hour'], ['12', '12-hour']]], ['seconds', 'Seconds', 'checkbox'], ['date', 'Date', 'checkbox', true]],
      draw: function (box, d) {
        var h = el('h1', { 'class': 'time' }), day = el('h3', { 'class': 'date' });
        box.appendChild(h);
        if (d.date !== false) box.appendChild(day);
        var tick = function () {
          var now = new Date(), opt = { hour: '2-digit', minute: '2-digit' };
          if (d.seconds) opt.second = '2-digit';
          opt.hour12 = d.mode === '12';
          h.textContent = now.toLocaleTimeString('en-GB', opt).replace(/ ?(am|pm)$/i, function (m) { return ' ' + m.trim().toUpperCase(); });
          day.textContent = now.toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' });
        };
        tick(); ticks.push(tick);
      }
    },
    greeting: {
      name: 'Greeting', description: 'Greeting for the time of day', size: 28,
      fields: [['name', 'Name', 'text']],
      draw: function (box, d) {
        var h = el('h2');
        box.appendChild(h);
        var tick = function () {
          var hr = new Date().getHours();
          var t = hr < 3 ? 'Sleep well' : hr < 6 ? 'Rise and shine' : hr < 10 ? 'Good morning' : hr < 14 ? 'Hello' : hr < 18 ? 'Good afternoon' : hr < 22 ? 'Good evening' : 'Good night';
          h.textContent = t + (d.name ? ', ' + d.name : '');
        };
        tick(); ticks.push(tick);
      }
    },
    search: {
      name: 'Search', description: 'Search the web and the links', size: 18,
      fields: [['engine', 'Search engine', 'select', ENGINES.map(function (e) { return [e[1], e[0]]; }).concat([['other', 'Other']])],
        ['url', 'URL (%s = the words)', 'text', '', function (d) { return d.engine === 'other'; }], ['placeholder', 'Placeholder', 'text']],
      draw: function (box, d) {
        var engine = d.engine === 'other' ? d.url : d.engine;
        if (!/^https?:\/\/\S+%s/.test(engine || '')) engine = ENGINES[0][1];
        var input = el('input', { type: 'search', 'class': 'find', placeholder: d.placeholder || 'Type to search', autocomplete: 'off', 'aria-label': 'Search' });
        var filter = function () {
          var q = input.value.trim().toLowerCase();
          [].forEach.call(document.querySelectorAll('.links a'), function (a) { a.classList.toggle('hide', !!q && a.textContent.toLowerCase().indexOf(q) < 0); });
        };
        input.addEventListener('input', filter);
        input.addEventListener('keydown', function (e) {
          if (e.key === 'Escape') { input.value = ''; filter(); input.blur(); }
          if (e.key !== 'Enter') return;
          // a link that matches opens; an address is gone to; anything else is searched (Shift: always searched)
          var q = input.value.trim(), a = document.querySelector('.links a:not(.hide)');
          if (!q) return;
          if (a && !e.shiftKey) location.href = a.href;
          else if (!e.shiftKey && /^(https?:\/\/\S+|[\w-]+(\.[\w-]+)+(\/\S*)?)$/.test(q)) location.href = /^https?:/.test(q) ? q : 'https://' + q;
          else location.href = engine.replace('%s', encodeURIComponent(q));
        });
        box.appendChild(input);
      }
    },
    links: {
      name: 'Links', description: 'Bookmarks and services, with their state', size: 13,
      fields: [['style', 'Show as', 'select', [['both', 'Icon and name'], ['name', 'Name'], ['icon', 'Icon'], ['tiles', 'Tiles']]],
        ['columns', 'Columns', 'range', 6, function (d) { return d.style !== 'tiles'; }, 1, 12, 1],
        ['newtab', 'Open in a new tab', 'checkbox'], ['keys', 'Number keys 1-9 open links', 'checkbox']],
      draw: function (box, d) {
        var style = d.style || 'both', list = el('div', { 'class': 'links ' + (style === 'tiles' ? 'tiles' : 'list') });
        if (style !== 'tiles') list.style.gridTemplateColumns = 'repeat(' + Math.min(d.columns || 6, DATA.links.length || 1) + ', auto)';
        DATA.links.forEach(function (l, n) {
          var kids = [];
          if (style === 'tiles') kids.push(l.icon ? el('i', { 'class': 'sl' }, [el('img', { src: l.icon, alt: '' })]) : el('i', { 'class': 'sl l', text: l.name.slice(0, 1) || '?' }));
          else if (style !== 'name' && l.icon) kids.push(el('img', { 'class': 'fav', src: l.icon, alt: '' }));
          else if (style !== 'name') kids.push(el('b', { 'class': 'fav letter', text: (l.name.slice(0, 1) || '?').toUpperCase() }));
          if (style === 'icon') { if (l.down) kids.push(el('small', { text: 'down' })); list.appendChild(el('a', { href: l.url, rel: 'noreferrer', target: d.newtab ? '_blank' : null, 'class': l.down ? 'down' : null, title: l.name }, kids)); return; }
          kids.push(el('span', { text: l.name }));
          if (l.small) kids.push(el('small', { text: l.small }));
          list.appendChild(el('a', { href: l.url, rel: 'noreferrer', target: d.newtab ? '_blank' : null, 'class': l.down ? 'down' : null,
            title: l.note || (d.keys && n < 9 ? 'Press ' + (n + 1) + ' or click to visit' : null) }, kids));
        });
        /* a last line that is not full sits centred under the others instead of hanging at the left */
        if (style !== 'tiles') { var cols = Math.min(d.columns || 6, DATA.links.length || 1), rest = DATA.links.length % cols;
          if (rest && DATA.links.length > cols) { var last = el('div', { 'class': 'lastrow' }), as = [].slice.call(list.children).slice(-rest); as.forEach(function (a) { last.appendChild(a); }); list.appendChild(last); } }
        box.appendChild(list);
      }
    },
    photo: {
      name: 'Photo', description: 'One of your photos, as a print', size: 24,
      fields: [['height', 'Height', 'range', 280, null, 80, 700, 10], ['beside', 'Beside the next widget', 'checkbox'], ['tilt', 'Tilted', 'checkbox'], ['plain', 'No border', 'checkbox']],
      draw: function (box, d) {
        if (!DATA.photos.length) return;
        if (DATA.photos.indexOf(shownPhoto) < 0) shownPhoto = pick(DATA.photos);
        var img = el('img', { 'class': 'print' + (d.tilt ? ' tilt' : '') + (d.plain ? ' bare' : ''), alt: '', src: shownPhoto });
        img.style.height = (d.height || 280) + 'px';
        box.appendChild(img);
      }
    },
    message: {
      name: 'Message', description: 'A line of your own', size: 28,
      fields: [['text', 'Message', 'textarea']],
      draw: function (box, d) { box.appendChild(el('h3', { 'class': 'message', text: d.text || '' })); }
    },
    notes: {
      name: 'Notes', description: 'Notes, written on the page', size: 16,
      fields: [],
      draw: function (box, d) {
        var t = el('textarea', { 'class': 'notes', rows: '4', placeholder: 'Notes', value: d.text || '', spellcheck: 'false' });
        var fit = function () { t.style.height = 'auto'; t.style.height = t.scrollHeight + 2 + 'px'; };
        t.addEventListener('input', function () { d.text = t.value; fit(); save(); });
        box.appendChild(t);
        setTimeout(fit, 0);
      }
    },
    todo: {
      name: 'To-dos', description: 'A list to tick off', size: 16,
      fields: [['hideDone', 'Hide finished', 'checkbox']],
      draw: function (box, d, w) {
        d.items = Array.isArray(d.items) ? d.items : [];
        var list = el('div', { 'class': 'todo' });
        d.items.forEach(function (it, n) {
          if (it.done && d.hideDone) return;
          list.appendChild(el('label', { 'class': it.done ? 'done' : null }, [
            el('input', { type: 'checkbox', checked: it.done, onchange: function (e) { it.done = e.target.checked; save(); redraw(w); } }),
            el('span', { text: it.text }),
            el('button', { type: 'button', text: '\u2715', title: 'Remove', onclick: function (e) { e.preventDefault(); d.items.splice(n, 1); save(); redraw(w); } })]));
        });
        var add = el('input', { type: 'text', placeholder: 'Add', 'aria-label': 'Add', onkeydown: function (e) {
          if (e.key !== 'Enter' || !add.value.trim()) return;
          d.items.push({ text: add.value.trim().slice(0, 300), done: false }); save(); redraw(w);
          var again = document.querySelector('[data-id="' + w.id + '"] input[type=text]'); if (again) again.focus();
        } });
        list.appendChild(add);
        box.appendChild(list);
      }
    }
  };

  W.torrents = {
    name: 'Torrents', description: 'Downloads in qBittorrent', size: 15,
    fields: [['url', 'Web UI address', 'text', 'http://host:8080'], ['username', 'User name', 'text'], ['password', 'Password', 'password'],
      ['max', 'Torrents shown', 'range', 5, null, 0, 15, 1]],
    draw: function (box, d, w) {
      var a = answer(w, box);
      if (!a) return;
      var list = el('div', { 'class': 'torrents' });
      list.appendChild(el('a', { 'class': 'speeds', href: d.url, rel: 'noreferrer', title: 'qBittorrent' }, [
        el('span', { text: '\u2193 ' + size(a.down) + '/s' }), el('span', { text: '\u2191 ' + size(a.up) + '/s' }), el('span', { text: a.active + ' active' })]));
      a.torrents.slice(0, d.max === undefined ? 5 : d.max).forEach(function (t) {
        var bar = el('i'); bar.style.width = Math.round(t.done * 100) + '%';
        list.appendChild(el('div', { 'class': 'tor' }, [el('b', {}, [el('span', { text: t.name }), el('span', { text: Math.round(t.done * 100) + '%' })]), el('div', { 'class': 'meter' }, [bar])]));
      });
      box.appendChild(list);
    }
  };
  W.minecraft = {
    name: 'Minecraft server status', description: 'Players on Minecraft servers', size: 16,
    fields: [['names', 'Player names', 'checkbox', true], ['version', 'Version', 'checkbox']],
    draw: function (box, d, w) {
      var a = answer(w, box), list = el('div', { 'class': 'mc' });
      if (!a) return;
      a.servers.forEach(function (sv, n) {
        var src = (d.servers || [{ address: d.address, label: d.label }])[n] || {}, name = src.label || src.address || '';
        var row = el('div', {}, [el('b', {}, [el('span', { text: name }), el('span', { 'class': sv.error ? 'err' : null, text: sv.error || sv.online + '/' + sv.max })])]);
        if (!sv.error && d.names !== false && sv.names.length) row.appendChild(el('small', { text: sv.names.slice(0, 12).join(', ') }));
        if (!sv.error && d.version && sv.version) row.appendChild(el('small', { text: sv.version }));
        list.appendChild(row);
      });
      box.appendChild(list);
    }
  };
  W.tailscale = {
    name: 'Tailscale', description: 'Machines of your tailnet', size: 15,
    fields: [['offline', 'Offline machines', 'checkbox', true], ['address', 'Addresses', 'checkbox']],
    draw: function (box, d, w) {
      var a = answer(w, box);
      if (!a) return;
      var list = el('div', { 'class': 'ts' });
      a.machines.forEach(function (m) {
        if (!m.online && d.offline === false) return;
        list.appendChild(el('div', { 'class': m.online ? 'on' : 'off', title: m.online ? 'Online' : 'Offline' }, [el('i'),
          el('button', { type: 'button', text: m.name, title: 'Copy', onclick: copy(m.name) }),
          d.address ? el('button', { type: 'button', 'class': 'ip', text: m.ip, title: 'Copy', onclick: copy(m.ip) }) : null]));
      });
      box.appendChild(list);
    }
  };
  W.weather = {
    name: 'Weather', description: 'Weather now, from Open-Meteo', size: 20,
    fields: [['place', 'Location', 'text'], ['units', 'Units', 'select', [['c', '\u00b0C'], ['f', '\u00b0F']]], ['details', 'Details', 'checkbox'], ['name', 'Location name', 'checkbox']],
    draw: function (box, d, w) {
      var a = answer(w, box);
      if (!a) return;
      box.appendChild(el('h2', { 'class': 'temp', text: a.temp + '\u00b0' }));
      if (a.text) box.appendChild(el('h3', { text: a.text }));
      if (d.name) box.appendChild(el('small', { text: a.place }));
      if (d.details) box.appendChild(el('div', { 'class': 'details' }, [['Feels like', a.feels + '\u00b0'], ['Humidity', a.humidity + '%'], ['High', a.high + '\u00b0'], ['Low', a.low + '\u00b0']].map(function (x) {
        return el('span', {}, [el('b', { text: x[1] }), el('small', { text: x[0] })]);
      })));
    }
  };
  W.quote = {
    name: 'Quote', description: 'Quote of the day, or your own', size: 20,
    fields: [['source', 'Source', 'select', [['wikiquote', 'Wikiquote, quote of the day'], ['theme', 'Wikiquote, by theme'], ['poetry', 'PoetryDB, poems'],
        ['zen', 'ZenQuotes'], ['bible', 'Bible verse'], ['own', 'Your own']]],
      ['theme', 'Theme', 'select', ['Love', 'Death', 'Dreams', 'Night', 'Moon', 'Stars', 'Sea', 'Rain', 'Winter', 'Flowers', 'Nature', 'Music', 'Art', 'Poetry',
        'Time', 'Memory', 'Silence', 'Solitude', 'Freedom', 'Hope'].map(function (t) { return [t, t]; }).concat([['other', 'Other']]), function (d) { return d.source === 'theme'; }],
      ['page', 'Wikiquote page', 'text', 'Emily Dickinson', function (d) { return d.source === 'theme' && d.theme === 'other'; }],
      ['poet', 'Poet', 'text', 'Emily Dickinson', function (d) { return d.source === 'poetry'; }],
      ['lines', 'Quotes', 'textarea', 'Text - Author', function (d) { return d.source === 'own'; }],
      ['every', 'New quote', 'select', [['visit', 'Every visit'], ['hour', 'Every hour'], ['day', 'Every day']], function (d) { return d.source === 'own'; }],
      ['every', 'New quote', 'select', [['hour', 'Every hour'], ['day', 'Every day']], function (d) { return d.source && d.source !== 'own' && d.source !== 'wikiquote'; }]],
    draw: function (box, d, w) {
      var text = '', author = '', url = '';
      if (d.source === 'own') {
        var all = String(d.lines || '').split('\n').map(function (l) { return l.trim(); }).filter(Boolean);
        if (!all.length) return;
        var span = d.every === 'day' ? 86400000 : 3600000;
        var line = d.every === 'hour' || d.every === 'day' ? all[Math.floor((Date.now() - new Date().getTimezoneOffset() * 60000) / span) % all.length] : pick(all);
        var cut = line.lastIndexOf(' - ');
        text = cut > 0 ? line.slice(0, cut) : line; author = cut > 0 ? line.slice(cut + 3) : '';
      } else {
        var a = answer(w, box);
        if (!a) return;
        text = a.text; author = a.author; url = a.url;
      }
      box.appendChild(el('h3', { 'class': 'quote', text: text }));
      if (author) box.appendChild(el(url ? 'a' : 'span', { 'class': 'by', text: author, href: url || null, rel: 'noreferrer' }));
    }
  };
  W.contributions = {
    name: 'Contributions', description: 'Activity on GitHub, GitLab, Codeberg, Forgejo, Gitea or your own git', size: 14,
    fields: [['title', 'Title', 'text'], ['weeks', 'Weeks', 'range', 26, null, 4, 53, 1], ['months', 'Months', 'checkbox', true],
      ['count', 'Total', 'checkbox', true], ['list', 'Sources', 'checkbox', true]],
    draw: function (box, d, w) {
      if (d.title) box.appendChild(el('h3', { text: d.title }));
      var a = answer(w, box);
      if (!a) return;
      var weeks = d.weeks || 26, grid = el('div', { 'class': 'cal' }), heads = el('div', { 'class': 'months' }), end = new Date(), day = new Date(), col = 0, last = -1;
      day.setDate(end.getDate() - end.getDay() - (weeks - 1) * 7);
      for (; day <= end; day.setDate(day.getDate() + 1)) {
        var key = dayKey(day);
        if (day.getDay() === 0) {
          col++;
          if (day.getMonth() !== last && day.getDate() <= 7) {       // a month's name over its first whole week
            var m = el('span', { text: day.toLocaleDateString('en-GB', { month: 'short' }) }); m.style.gridColumn = col;
            heads.appendChild(m);
          }
          if (day.getDate() <= 7) last = day.getMonth();
        }
        grid.appendChild(el('i', { 'class': 'l' + (a.levels[key] || 0), title: key + (a.counts && a.counts[key] ? ': ' + a.counts[key] : '') }));
      }
      var wrap = el('div', { 'class': 'calwrap' });
      if (d.months !== false) wrap.appendChild(heads);
      wrap.appendChild(grid);
      box.appendChild(wrap);
      if (d.count !== false && a.total !== null && a.total !== undefined) box.appendChild(el('small', { text: a.total + ' contributions in the last year' }));
      var srcs = d.sources || [d], names = { github: 'GitHub', gitlab: 'GitLab', codeberg: 'Codeberg', forgejo: '', local: 'git' };
      if (d.list !== false) {
        var parts = srcs.map(function (x, n) {
          var kind = x.service || 'github', where = kind === 'local' ? x.folder : kind === 'forgejo' ? String(x.host || '').replace(/^https?:\/\//, '') + ' ' + (x.user || '') : x.user;
          var count = (a.each || [])[n];
          return (names[kind] + ' ' + (where || '')).trim() + (srcs.length > 1 ? ': ' + (count === null || count === undefined ? 'no answer' : count) : '');
        });
        box.appendChild(el('small', { text: parts.join(' \u00b7 ') }));
      } else if (a.note) box.appendChild(el('small', { 'class': 'err', text: a.note }));
    }
  };

  // ---- the dashboard ---------------------------------------------------------------
  function background() {
    var bg = $('bg'), shade = $('shade'), b = LAYOUT.background || {};
    var night = new Date().getHours() >= 20 || new Date().getHours() < 7;
    var set = night ? (DATA.night.length ? DATA.night : DATA.day) : (DATA.day.length ? DATA.day : DATA.night);
    var blur = Number(b.blur) || 0, lum = Number(b.luminosity) || 0;
    bg.style.filter = blur ? 'blur(' + blur + 'px)' : '';
    bg.style.transform = blur ? 'scale(' + (1 + blur / 300) + ')' : '';
    shade.style.background = lum < 0 ? 'rgba(11,10,13,' + (-lum) + ')' : 'rgba(255,255,255,' + lum + ')';
    if (!set.length) { document.body.classList.add('ready'); return; }
    var url = set.indexOf(bg.dataset.url) >= 0 ? bg.dataset.url : pick(set);
    if (bg.dataset.url === url) return;
    bg.dataset.url = url;
    var im = new Image(), show = function () { bg.style.backgroundImage = 'url("' + url + '")'; document.body.classList.add('ready'); };
    im.onload = show; im.onerror = show; im.src = url;
    setTimeout(function () { document.body.classList.add('ready'); }, 3000);   // a slow picture doesn't hold the page back
  }

  function widgetBox(w) {
    var def = W[w.key], box = el('div', { 'class': 'widget w-' + w.key, 'data-id': w.id });
    box.style.fontSize = (w.size || def.size) + 'px';
    if (w.colour) box.style.color = w.colour;
    if (w.font) box.style.fontFamily = w.font;
    def.draw(box, w.data, w);
    return box;
  }
  function draw() {
    var root = $('widgets');
    if (typing() && root.contains(document.activeElement)) return;     // not under someone's cursor
    ticks = [];
    root.textContent = '';
    POSITIONS.forEach(function (p) {
      var mine = LAYOUT.widgets.filter(function (w) { return w.position === p && W[w.key]; });
      if (!mine.length) return;
      var slot = el('div', { 'class': 'slot ' + p });
      mine.forEach(function (w) { w.data = w.data || {}; });
      for (var i = 0; i < mine.length; i++) {
        if (mine[i].key === 'photo' && mine[i].data.beside && mine[i + 1]) {
          slot.appendChild(el('div', { 'class': 'pair ' + sideOf() }, [widgetBox(mine[i]), widgetBox(mine[i + 1])]));
          i++;
        } else slot.appendChild(widgetBox(mine[i]));
      }
      root.appendChild(slot);
    });
    root.classList.toggle('off', focus);
    fit();
  }
  // ---- fitting the window: the nine places are laid out for a wide screen. When the window is
  // too small for what is in them (places run into each other, or off the edge), the whole
  // widget layer is drawn smaller, step by step, until they clear. Below half size nothing
  // would be readable, so from there the places stack in one column, as on a phone.
  var fitAt = 0;
  function fit() {
    var root = $('widgets'), html = document.documentElement;
    if (!root) return;
    fitAt = Date.now();
    html.classList.remove('stack'); root.style.zoom = '';
    if (window.innerWidth <= 700 || !root.children.length) return;
    var clash = function () {
      var vw = root.clientWidth, vh = root.clientHeight;
      if (root.scrollWidth > vw + 2 || root.scrollHeight > vh + 2) return true;
      var b = root.getBoundingClientRect(), r = [].map.call(root.children, function (s) { return s.getBoundingClientRect(); }), pad = 10;
      for (var i = 0; i < r.length; i++) {
        if (r[i].left < b.left - 2 || r[i].top < b.top - 2 || r[i].right > b.right + 2 || r[i].bottom > b.bottom + 2) return true;
        for (var j = i + 1; j < r.length; j++)
          if (r[i].left + pad < r[j].right - pad && r[j].left + pad < r[i].right - pad && r[i].top + pad < r[j].bottom - pad && r[j].top + pad < r[i].bottom - pad) return true;
      }
      return false;
    };
    for (var z = 1; clash(); ) {
      z = Math.round((z - 0.05) * 100) / 100;
      if (z < 0.5) { root.style.zoom = ''; html.classList.add('stack'); return; }
      root.style.zoom = z;
    }
  }
  var fitTimer;
  function fitSoon() { clearTimeout(fitTimer); fitTimer = setTimeout(fit, 120); }
  window.addEventListener('resize', fitSoon);
  window.addEventListener('load', fitSoon);
  // a widget that fills in later (weather, a photo that finishes loading) can change what fits;
  // the size changes our own shrinking causes are not a reason to fit again
  if (window.ResizeObserver) new ResizeObserver(function () { if (Date.now() - fitAt > 400) fitSoon(); }).observe($('widgets'));
  if (window.MutationObserver) new MutationObserver(function () { if (Date.now() - fitAt > 400) fitSoon(); }).observe($('widgets'), { childList: true, subtree: true, characterData: true });
  function redraw(w) {
    var old = document.querySelector('.widget[data-id="' + w.id + '"]');
    if (old && w.key !== 'time' && w.key !== 'greeting') old.replaceWith(widgetBox(w)); else draw();
  }

  // ---- saving: the whole layout, a moment after the last change --------------------
  function save() {
    dirty = true;
    clearTimeout(saving);
    saving = setTimeout(function () {
      var sent = JSON.stringify(LAYOUT);
      fetch(api + '/layout', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: sent })
        .then(function (r) { return r.json().then(function (j) { return r.ok ? '' : (j.error || 'Not saved'); }); })
        .catch(function () { return 'Not saved'; })
        .then(function (err) { said = err; if (sent === JSON.stringify(LAYOUT)) dirty = !!err; note(); if (!err) fresh(); });
    }, 500);
  }
  function note() { var n = $('said'); if (n) n.textContent = said; }

  function fresh() {
    return fetch('data.json', { cache: 'no-store' }).then(function (r) { return r.ok ? r.json() : Promise.reject(); }).then(function (j) {
      var layout = j.layout; delete j.layout;
      var same = JSON.stringify(layout) === JSON.stringify(LAYOUT);
      Object.keys(j).forEach(function (k) { DATA[k] = j[k]; });
      if (!dirty && !panelOpen && !same) { LAYOUT = layout; background(); }
      draw();
    }).catch(function () {});
  }

  // ---- the three buttons in the corner ----------------------------------------------
  function icon(paths) {
    var svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    paths.forEach(function (d) {
      var p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      p.setAttribute('d', d); svg.appendChild(p);
    });
    return svg;
  }
  var ICONS = {
    settings: ['M4 7h9', 'M17 7h3', 'M4 17h3', 'M11 17h9', 'M13 4.5v5h4v-5z', 'M7 14.5v5h4v-5z'],
    eye: ['M2 12s3.6-6.5 10-6.5S22 12 22 12s-3.6 6.5-10 6.5S2 12 2 12z', 'M12 9.2a2.8 2.8 0 1 0 0 5.6a2.8 2.8 0 0 0 0-5.6z'],
    full: ['M4 9V4h5', 'M20 9V4h-5', 'M4 15v5h5', 'M20 15v5h-5']
  };
  function toggleFocus() { focus = !focus; $('widgets').classList.toggle('off', focus); overlay(); }
  function toggleFull() { if (document.fullscreenElement) document.exitFullscreen(); else if (document.documentElement.requestFullscreen) document.documentElement.requestFullscreen(); }
  function overlay() {
    var o = $('overlay');
    o.textContent = '';
    o.appendChild(el('button', { type: 'button', title: 'Settings (S)', 'aria-label': 'Settings', onclick: togglePanel }, [icon(ICONS.settings)]));
    o.appendChild(el('button', { type: 'button', 'class': focus ? '' : 'on-hover', title: 'Toggle widgets (W)', 'aria-label': 'Toggle widgets', onclick: toggleFocus }, [icon(ICONS.eye)]));
    if (document.documentElement.requestFullscreen) o.appendChild(el('button', { type: 'button', 'class': 'on-hover', title: 'Toggle fullscreen (F)', 'aria-label': 'Toggle fullscreen', onclick: toggleFull }, [icon(ICONS.full)]));
  }

  // ---- the settings panel -------------------------------------------------------------
  var open = {};      // which widgets and sections show their settings
  function togglePanel() {
    panelOpen = !panelOpen;
    $('settings').hidden = !panelOpen;
    if (panelOpen) panel(); else fresh();
  }
  function changed(w) { if (w) redraw(w); else { background(); draw(); } save(); }

  function field(d, f, w) {
    var key = f[0], label = f[1], type = f[2], input;
    if (f[4] && !f[4](d)) return null;
    if (type === 'checkbox') {
      input = el('input', { type: 'checkbox', checked: d[key] === undefined ? f[3] === true : d[key], onchange: function () { d[key] = input.checked; changed(w); } });
      return el('label', { 'class': 'check' }, [input, ' ' + label]);
    }
    if (type === 'select') {
      input = el('select', { onchange: function () { d[key] = input.value; changed(w); panel(); } },
        f[3].map(function (o) { return el('option', { value: o[0], text: o[1] }); }));
      input.value = d[key] === undefined ? f[3][0][0] : d[key];
      if (input.selectedIndex < 0) input.selectedIndex = 0;
    } else if (type === 'range') {
      input = el('input', { type: 'range', min: f[5], max: f[6], step: f[7], value: d[key] === undefined ? f[3] : d[key], oninput: function () { d[key] = Number(input.value); changed(w); } });
    } else if (type === 'textarea') {
      input = el('textarea', { rows: '3', value: d[key] || '', placeholder: typeof f[3] === 'string' ? f[3] : '', oninput: function () { d[key] = input.value; changed(w); } });
    } else {
      input = el('input', { type: type === 'password' ? 'password' : 'text', value: d[key] || '', autocomplete: 'off',
        placeholder: type === 'password' ? (d.saved ? 'Saved' : '') : (typeof f[3] === 'string' ? f[3] : ''),
        oninput: function () { d[key] = input.value; changed(w); } });
    }
    return el('label', {}, [label, input]);
  }
  function section(name, kids, id) {
    var shown = !!open[id], body = el('div', { hidden: !shown }, kids);
    return el('div', { 'class': 'fold' }, [el('button', { type: 'button', 'class': 'foldhead', text: (shown ? '\u2212 ' : '+ ') + name, onclick: function () { open[id] = !shown; panel(); } }), body]);
  }
  function positionInput(w) {
    return el('div', { 'class': 'grid9' }, POSITIONS.map(function (p) {
      return el('button', { type: 'button', 'class': w.position === p ? 'on' : null, title: p.replace(/([A-Z])/g, ' $1').toLowerCase(), 'aria-label': p,
        onclick: function () { w.position = p; draw(); save(); panel(); } });
    }));
  }
  function move(w, by) {
    var all = LAYOUT.widgets, i = all.indexOf(w), same = all.filter(function (x) { return x.position === w.position; });
    var other = same[same.indexOf(w) + by];
    if (!other) return;
    var j = all.indexOf(other); all[i] = other; all[j] = w;
    draw(); save(); panel();
  }
  function widgetSet(w) {
    var def = W[w.key], isOpen = !!open[w.id], head = [
      el('button', { type: 'button', title: 'Remove widget', text: '\u2715', onclick: function () { LAYOUT.widgets.splice(LAYOUT.widgets.indexOf(w), 1); draw(); save(); panel(); } }),
      el('button', { type: 'button', title: (isOpen ? 'Close' : 'Edit') + ' widget settings', text: isOpen ? '\u2212' : '+', onclick: function () { open[w.id] = !isOpen; panel(); } }),
      el('button', { type: 'button', title: 'Move widget down', text: '\u2193', onclick: function () { move(w, 1); } }),
      el('button', { type: 'button', title: 'Move widget up', text: '\u2191', onclick: function () { move(w, -1); } }),
      el('h4', { text: def.name, onclick: function () { open[w.id] = !isOpen; panel(); } })];
    var set = el('fieldset', { 'class': 'wset' }, [el('div', { 'class': 'title' }, head)]);
    if (!isOpen) { set.appendChild(el('p', { text: def.description })); return set; }
    def.fields.forEach(function (f) { var x = field(w.data, f, w); if (x) set.appendChild(x); });
    if (w.key === 'links') set.appendChild(linksEditor());
    if (w.key === 'photo') set.appendChild(pictureSet('photos', 'Photos'));
    if (w.key === 'contributions') set.appendChild(sourcesEditor(w));
    if (w.key === 'minecraft') set.appendChild(serversEditor(w));
    var size = el('input', { type: 'range', min: '4', max: '100', step: '1', value: w.size || def.size, oninput: function () { w.size = Number(size.value); redraw(w); save(); } });
    set.appendChild(section('Display Settings', [el('div', { 'class': 'field' }, [el('span', { text: 'Position' }), positionInput(w)]), el('label', {}, ['Size', size])], w.id + ':d'));
    var font = el('input', { type: 'text', value: w.font || '', placeholder: 'Zen Antique', oninput: function () { if (font.value.trim()) w.font = font.value.trim(); else delete w.font; redraw(w); save(); } });
    var colour = el('input', { type: 'color', value: w.colour || '#ffffff', oninput: function () { w.colour = colour.value; redraw(w); save(); } });
    set.appendChild(section('Font Settings', [el('label', {}, ['Font', font]), el('label', {}, ['Colour', colour])], w.id + ':f'));
    return set;
  }

  // minecraft: one or more servers
  function serversEditor(w) {
    var d = w.data, box = el('div', { 'class': 'sources' });
    if (!Array.isArray(d.servers)) {
      d.servers = [{ address: d.address || '', label: d.label || '' }];
      delete d.address; delete d.label;
    }
    d.servers.forEach(function (sv, n) {
      var address = el('input', { type: 'text', value: sv.address || '', placeholder: 'host:25565', autocomplete: 'off', oninput: function () { sv.address = address.value; save(); } });
      var label = el('input', { type: 'text', value: sv.label || '', autocomplete: 'off', oninput: function () { sv.label = label.value; redraw(w); save(); } });
      box.appendChild(el('div', { 'class': 'source' }, [
        el('button', { type: 'button', text: '\u2715', title: 'Remove server', onclick: function () { d.servers.splice(n, 1); save(); panel(); } }),
        el('label', {}, ['Server address', address]), el('label', {}, ['Name', label])]));
    });
    box.appendChild(el('button', { type: 'button', 'class': 'addlink', text: 'Add server', onclick: function () { d.servers.push({ address: '', label: '' }); save(); panel(); } }));
    return box;
  }

  // contributions: one or more sources, added up
  var SERVICES = [['github', 'GitHub'], ['gitlab', 'GitLab'], ['codeberg', 'Codeberg'], ['forgejo', 'Forgejo, Gitea'], ['local', 'Folder with git repositories']];
  function sourcesEditor(w) {
    var d = w.data, box = el('div', { 'class': 'sources' });
    if (!Array.isArray(d.sources)) {       // from before there could be several
      d.sources = [{ service: d.service || 'github', user: d.user || '', host: d.host || '', folder: d.folder || '' }];
      ['service', 'user', 'host', 'folder'].forEach(function (k) { delete d[k]; });
    }
    var text = function (src, key, label, hint) {
      var input = el('input', { type: 'text', value: src[key] || '', placeholder: hint || '', autocomplete: 'off', oninput: function () { src[key] = input.value; save(); } });
      return el('label', {}, [label, input]);
    };
    d.sources.forEach(function (src, n) {
      var kind = el('select', { 'aria-label': 'Service', onchange: function () { src.service = kind.value; save(); panel(); } }, SERVICES.map(function (o) { return el('option', { value: o[0], text: o[1] }); }));
      kind.value = src.service || 'github';
      var set = el('div', { 'class': 'source' }, [
        el('button', { type: 'button', text: '\u2715', title: 'Remove source', onclick: function () { d.sources.splice(n, 1); save(); panel(); } }), kind]);
      if (kind.value === 'local') {
        set.appendChild(text(src, 'folder', 'Folder', '/srv/git or host:/srv/git'));
        set.appendChild(text(src, 'user', 'Author'));
      } else {
        set.appendChild(text(src, 'user', 'User name'));
        if (kind.value === 'gitlab') set.appendChild(text(src, 'host', 'Server address', 'https://gitlab.com'));
        if (kind.value === 'forgejo') set.appendChild(text(src, 'host', 'Server address', 'https://git.example.org'));
      }
      box.appendChild(set);
    });
    box.appendChild(el('button', { type: 'button', 'class': 'addlink', text: 'Add source', onclick: function () { d.sources.push({ service: 'github', user: '' }); save(); panel(); } }));
    return box;
  }

  // pictures: the photos and the backgrounds by day and by night, kept on the server
  var pics = null;
  function send(path, body, type) {
    return fetch(api + path, { method: 'POST', body: body || '', headers: { 'Content-Type': type || 'text/plain' } })
      .then(function (r) { return r.json().then(function (j) { if (r.ok && j.folders) pics.folders = j.folders; return r.ok ? '' : (j.error || 'Not saved'); }); })
      .catch(function () { return 'Not saved'; });
  }
  function afterPictures(err) { said = err || ''; fresh().then(function () { background(); panel(); }); }
  function pictureSet(key, name) {
    var box = el('div', { 'class': 'pics' }), q = 'folder=' + encodeURIComponent(key) + '&name=';
    if (!pics) {
      fetch(api + '/pictures', { cache: 'no-store' }).then(function (r) { return r.json(); }).then(function (j) { pics = j; panel(); })
        .catch(function () { pics = { folders: {}, paths: {}, down: true }; panel(); });
      return el('div', { 'class': 'field' }, [el('span', { text: name }), box]);
    }
    if (pics.down) return el('div', { 'class': 'field' }, [el('span', { text: name }), el('small', { text: 'Settings service not running' })]);
    (pics.folders[key] || []).forEach(function (n) {
      var kids = [el('img', { src: pics.paths[key] + '/' + encodeURIComponent(n), alt: '' }),
        el('button', { type: 'button', text: '\u2715', title: 'Remove', onclick: function () { send('/pictures/remove?' + q + encodeURIComponent(n)).then(afterPictures); } })];
      if (key !== 'photos') {
        var b = LAYOUT.background, side = el('select', { title: 'Photo', 'aria-label': 'Photo', onchange: function () {
          b.sides = b.sides || {}; b.sides[n] = side.value; draw(); save();
        } }, [['left', 'Photo left'], ['right', 'Photo right'], ['tilt', 'Photo right, tilted']].map(function (o) { return el('option', { value: o[0], text: o[1] }); }));
        side.value = (b.sides || {})[n] || (/\.right\.[a-z]+$/i.test(n) ? 'tilt' : 'left');
        kids.push(side);
      }
      box.appendChild(el('span', { 'class': 'pic' + (key !== 'photos' ? ' sided' : '') }, kids));
    });
    var file = el('input', { type: 'file', accept: 'image/jpeg,image/png,image/webp,image/gif', multiple: true, hidden: true, onchange: function () {
      var list = [].slice.call(file.files), err = '';
      (function next() {
        var f = list.shift();
        if (!f) return afterPictures(err);
        send('/pictures?' + q + encodeURIComponent(f.name), f, f.type || 'image/jpeg').then(function (e) { err = e || err; next(); });
      })();
    } });
    box.appendChild(el('label', { 'class': 'pic add', title: 'Add' }, ['+', file]));
    return el('div', { 'class': 'field' }, [el('span', { text: name }), box]);
  }

  // the links themselves live in start.org; they are changed here and saved in one go
  var conf = null, confSaid = '', openLink = null;
  function linksEditor() {
    var box = el('div', { 'class': 'linkset' });
    if (!conf) {
      fetch(api + '/config', { cache: 'no-store' }).then(function (r) { return r.json(); }).then(function (j) { conf = j; panel(); })
        .catch(function () { conf = { down: true }; panel(); });
      return box;
    }
    if (conf.down) { box.appendChild(el('small', { text: 'Settings service not running' })); return box; }
    var NAMES = { name: 'Name', url: 'URL', note: 'Description', check: 'Check', widget: 'Widget', icon: 'Icon URL' };
    var touch = function () { conf.changed = true; var b = $('links-save'); if (b) b.hidden = false; };
    conf.groups.forEach(function (g) {
      if (g.kind !== 'services' && g.kind !== 'bookmarks') return;
      box.appendChild(el('h5', { text: g.name }));
      g.items.forEach(function (it, n) {
        var isOpen = openLink === it;
        box.appendChild(el('div', { 'class': 'lrow' }, [
          el('button', { type: 'button', text: '\u2715', title: 'Remove link', onclick: function () { g.items.splice(n, 1); touch(); panel(); } }),
          el('button', { type: 'button', text: '\u2193', title: 'Move link down', onclick: function () { if (n < g.items.length - 1) { g.items.splice(n + 1, 0, g.items.splice(n, 1)[0]); touch(); panel(); } } }),
          el('button', { type: 'button', text: '\u2191', title: 'Move link up', onclick: function () { if (n) { g.items.splice(n - 1, 0, g.items.splice(n, 1)[0]); touch(); panel(); } } }),
          el('b', { text: it.name || it.url || 'New link', onclick: function () { openLink = isOpen ? null : it; panel(); } })]));
        if (!isOpen) return;
        conf.kinds[g.kind].forEach(function (k) {
          var input = el('input', { type: 'text', value: it[k] || '', oninput: function () { it[k] = input.value; touch(); } });
          box.appendChild(el('label', {}, [NAMES[k] || k, input]));
        });
      });
      box.appendChild(el('button', { type: 'button', 'class': 'addlink', text: 'Add link', onclick: function () {
        var it = {}; conf.kinds[g.kind].forEach(function (k) { it[k] = ''; }); it.url = 'https://';
        g.items.push(it); openLink = it; touch(); panel();
      } }));
    });
    box.appendChild(el('p', {}, [
      el('button', { type: 'button', id: 'links-save', 'class': 'main', text: 'Save links', hidden: !conf.changed, onclick: function () {
        confSaid = 'Saving\u2026'; panel();
        fetch(api + '/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ settings: conf.settings, groups: conf.groups }) })
          .then(function (r) { return r.json().then(function (j) { return r.ok ? '' : (j.error || 'Not saved'); }); })
          .catch(function () { return 'Not saved'; })
          .then(function (err) { confSaid = err; if (!err) { conf = null; openLink = null; fresh(); } panel(); });
      } }), ' ', el('small', { text: confSaid })]));
    return box;
  }

  function pathOf(node, root) { var p = []; while (node && node !== root) { p.unshift([].indexOf.call(node.parentNode.children, node)); node = node.parentNode; } return p; }
  function nodeAt(path, root) { var n = root; for (var i = 0; i < path.length && n; i++) n = n.children[path[i]]; return n; }
  function panel() {
    if (!panelOpen) return;
    var root = $('settings'), plane = root.querySelector('.plane'), at = plane ? plane.scrollTop : 0, b = LAYOUT.background;
    var had = document.activeElement && root.contains(document.activeElement) ? pathOf(document.activeElement, root) : null;
    root.textContent = '';
    var blur = el('input', { type: 'range', min: '0', max: '50', step: '1', value: b.blur || 0, oninput: function () { b.blur = Number(blur.value); background(); save(); } });
    var lum = el('input', { type: 'range', min: '-1', max: '1', step: '0.05', value: b.luminosity || 0, oninput: function () { b.luminosity = Number(lum.value); background(); save(); } });
    var add = el('select', { 'aria-label': 'Add a new widget', onchange: function () {
      if (!add.value) return;
      var id = add.value + '-' + Date.now().toString(36);
      LAYOUT.widgets.push({ id: id, key: add.value, position: 'middleCentre', data: {} });
      open[id] = true; draw(); save(); panel();
    } }, [el('option', { value: '', text: 'Add a new widget' })].concat(Object.keys(W).sort(function (a, b) { return W[a].name.localeCompare(W[b].name); }).map(function (k) { return el('option', { value: k, text: W[k].name }); })));
    plane = el('div', { 'class': 'plane' }, [
      el('h2', { text: 'Background' }),
      pictureSet('top/day', 'Day'), pictureSet('top/night', 'Night'),
      el('label', {}, ['Blur', blur]), el('label', {}, ['Luminosity', lum]),
      el('h2', { text: 'Widgets' }),
      el('label', {}, [add])
    ].concat(LAYOUT.widgets.filter(function (w) { return W[w.key]; }).map(widgetSet)).concat([
      el('p', { 'class': 'io' }, [
        el('a', { text: 'Import', onclick: importer }), ', ', el('a', { text: 'export', onclick: exporter }), ' or ',
        el('a', { text: 'reset', onclick: function () { if (confirm('Reset the widgets and the background settings? Links and pictures are kept.')) { LAYOUT = defaults(); open = {}; background(); draw(); save(); panel(); } } }),
        ' your settings']),
      el('p', { 'class': 'said', id: 'said', text: said })]));
    root.appendChild(el('a', { 'class': 'away', onclick: togglePanel }));
    root.appendChild(plane);
    plane.scrollTop = at;
    if (had) { var again = nodeAt(had, root); if (again && again.focus) again.focus(); }
  }
  function defaults() {
    return { background: { blur: 0, luminosity: -0.3 }, widgets: ['photo', 'time', 'search', 'links'].map(function (k) { return { id: k, key: k, position: 'middleCentre', data: k === 'photo' ? { beside: true, height: 430 } : {} }; }) };
  }
  function exporter() {
    var a = el('a', { href: URL.createObjectURL(new Blob([JSON.stringify(LAYOUT, null, 1)], { type: 'application/json' })), download: 'start-settings.json' });
    document.body.appendChild(a); a.click(); a.remove();
  }
  function importer() {
    var input = el('input', { type: 'file', accept: 'application/json,.json', onchange: function () {
      var r = new FileReader();
      r.onload = function () {
        try {
          var j = JSON.parse(r.result);
          if (!j || !Array.isArray(j.widgets)) throw 0;
          LAYOUT = { background: j.background || { blur: 0, luminosity: -0.3 }, widgets: j.widgets.filter(function (w) { return w && W[w.key] && POSITIONS.indexOf(w.position) >= 0; }) };
          background(); draw(); save(); panel();
        } catch (e) { said = 'Not a settings file'; note(); }
      };
      if (input.files[0]) r.readAsText(input.files[0]);
    } });
    input.click();
  }

  // ---- start -----------------------------------------------------------------------------
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && panelOpen) return togglePanel();
    if (typing() || e.ctrlKey || e.metaKey || e.altKey) return;
    var k = e.key.toLowerCase();
    if (k === 's') { e.preventDefault(); togglePanel(); }
    else if (k === 'w') toggleFocus();
    else if (k === 'f') toggleFull();
    else if (/^[1-9]$/.test(k) && !panelOpen && LAYOUT.widgets.some(function (w) { return w.key === 'links' && w.data && w.data.keys; })) {
      var l = DATA.links[Number(k) - 1];
      if (l) location.href = l.url;
    }
  });
  window.startTest = { panel: togglePanel, open: open, layout: function () { return LAYOUT; } };
  background(); draw(); overlay();
  setInterval(function () { ticks.forEach(function (t) { t(); }); }, 1000);
  setInterval(function () { if (!panelOpen) { fresh(); background(); } }, 60000);
  document.addEventListener('visibilitychange', function () { if (!document.hidden && !panelOpen) fresh(); });
})();
