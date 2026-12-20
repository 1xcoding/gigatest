(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.PulseCore = factory();
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  var PRIORITIES = ['low', 'medium', 'high'];
  var PRIORITY_LABELS = { low: 'Низкий', medium: 'Средний', high: 'Высокий' };
  var ACTIVITY_LABELS = {
    card_created: 'Создана карточка',
    card_updated: 'Изменена карточка',
    card_moved: 'Перемещена карточка',
    card_deleted: 'Удалена карточка',
    column_created: 'Создана колонка',
    column_updated: 'Изменена колонка',
    column_deleted: 'Удалена колонка',
    timer_started: 'Запущен таймер',
    timer_stopped: 'Остановлен таймер',
    board_updated: 'Изменена доска',
    imported: 'Импорт доски',
    demo_seeded: 'Загружены демо-данные'
  };

  function pad2(n) {
    return String(n).padStart(2, '0');
  }

  function isIsoDate(value) {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
    var parts = value.split('-').map(Number);
    var dt = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
    return dt.getUTCFullYear() === parts[0] && dt.getUTCMonth() === parts[1] - 1 && dt.getUTCDate() === parts[2];
  }

  function formatDateRu(isoDate) {
    if (!isIsoDate(isoDate)) return isoDate == null ? '' : String(isoDate);
    var p = isoDate.split('-');
    return p[2] + '.' + p[1] + '.' + p[0];
  }

  function formatDateTime(iso) {
    if (iso == null || iso === '') return '';
    var d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '';
    return pad2(d.getDate()) + '.' + pad2(d.getMonth() + 1) + '.' + d.getFullYear() + ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }

  function matchesFilters(card, filters) {
    if (!card || typeof card !== 'object') return false;
    var f = filters || {};
    var query = typeof f.query === 'string' ? f.query.trim().toLowerCase() : '';
    if (query) {
      var parts = [card.title, card.description];
      if (Array.isArray(card.tags)) parts = parts.concat(card.tags);
      var haystack = parts.filter(function (v) { return typeof v === 'string'; }).join(' ').toLowerCase();
      var terms = query.split(/\s+/).filter(Boolean);
      for (var i = 0; i < terms.length; i++) {
        if (haystack.indexOf(terms[i]) === -1) return false;
      }
    }
    if (f.priority && PRIORITIES.indexOf(f.priority) !== -1 && card.priority !== f.priority) return false;
    if (f.tag) {
      var tags = Array.isArray(card.tags) ? card.tags : [];
      if (tags.indexOf(f.tag) === -1) return false;
    }
    if (f.overdueOnly && card.overdue !== true) return false;
    return true;
  }

  function filterCards(cards, filters) {
    if (!Array.isArray(cards)) return [];
    return cards.filter(function (card) { return matchesFilters(card, filters); });
  }

  function hasActiveFilters(filters) {
    var f = filters || {};
    return !!(typeof f.query === 'string' && f.query.trim()) || !!f.priority || !!f.tag || !!f.overdueOnly;
  }

  function priorityLabel(priority) {
    if (typeof priority === 'string' && Object.prototype.hasOwnProperty.call(PRIORITY_LABELS, priority)) {
      return PRIORITY_LABELS[priority];
    }
    return priority == null ? '' : String(priority);
  }

  function formatDuration(seconds) {
    var s = Math.floor(Number(seconds));
    if (!Number.isFinite(s) || s <= 0) return '0 мин';
    var hours = Math.floor(s / 3600);
    var minutes = Math.floor((s % 3600) / 60);
    var secs = s % 60;
    if (hours > 0) return minutes > 0 ? hours + ' ч ' + minutes + ' мин' : hours + ' ч';
    if (minutes > 0) return secs > 0 ? minutes + ' мин ' + secs + ' с' : minutes + ' мин';
    return secs + ' с';
  }

  function formatClock(seconds) {
    var s = Math.floor(Number(seconds));
    if (!Number.isFinite(s) || s < 0) s = 0;
    var h = Math.floor(s / 3600);
    var m = Math.floor((s % 3600) / 60);
    var sec = s % 60;
    var base = pad2(m) + ':' + pad2(sec);
    return h > 0 ? h + ':' + base : base;
  }

  function tickSeconds(baseSeconds, fetchedAtMs, nowMs) {
    var base = Number(baseSeconds);
    var baseSafe = Number.isFinite(base) ? Math.max(0, Math.floor(base)) : 0;
    var fetched = Number(fetchedAtMs);
    var now = Number(nowMs);
    if (!Number.isFinite(fetched) || !Number.isFinite(now) || now <= fetched) return baseSafe;
    return baseSafe + Math.floor((now - fetched) / 1000);
  }

  function normalizeColumns(input) {
    var columns = [];
    if (!Array.isArray(input) || input.length === 0) return columns;
    var first = input[0];
    if (first && typeof first === 'object' && Array.isArray(first.cards)) {
      for (var i = 0; i < input.length; i++) {
        var col = input[i];
        if (!col) continue;
        columns.push({ id: col.id, cards: Array.isArray(col.cards) ? col.cards.slice() : [] });
      }
      return columns;
    }
    var byColumn = new Map();
    for (var j = 0; j < input.length; j++) {
      var card = input[j];
      if (!card || card.column_id == null) continue;
      var key = card.column_id;
      if (!byColumn.has(key)) {
        var entry = { id: key, cards: [] };
        byColumn.set(key, entry);
        columns.push(entry);
      }
      byColumn.get(key).cards.push(card);
    }
    return columns;
  }

  function computeMoveTarget(cards, cardId, direction) {
    var columns = normalizeColumns(cards);
    if (!columns.length) return null;
    var dir = String(direction || '').toLowerCase();
    var ci = -1;
    var idx = -1;
    for (var c = 0; c < columns.length; c++) {
      var list = columns[c].cards;
      for (var i = 0; i < list.length; i++) {
        if (list[i] && list[i].id === cardId) { ci = c; idx = i; break; }
      }
      if (ci !== -1) break;
    }
    if (ci === -1) return null;
    var column = columns[ci];
    if (dir === 'up') {
      if (idx <= 0) return null;
      return { columnId: column.id, afterCardId: idx - 2 >= 0 ? column.cards[idx - 2].id : null };
    }
    if (dir === 'down') {
      if (idx >= column.cards.length - 1) return null;
      return { columnId: column.id, afterCardId: column.cards[idx + 1].id };
    }
    if (dir === 'left' || dir === 'right') {
      var next = ci + (dir === 'left' ? -1 : 1);
      if (next < 0 || next >= columns.length) return null;
      return { columnId: columns[next].id };
    }
    return null;
  }

  function buildMovePayload(target) {
    if (!target || target.columnId == null) return null;
    var payload = { column_id: target.columnId };
    if (Object.prototype.hasOwnProperty.call(target, 'afterCardId') && target.afterCardId !== undefined) {
      payload.after_card_id = target.afterCardId;
    }
    return payload;
  }

  function buildExportFilename(dateInput) {
    var d = dateInput instanceof Date ? dateInput : (dateInput != null ? new Date(dateInput) : new Date());
    if (Number.isNaN(d.getTime())) d = new Date(0);
    return 'pulseboard-export-' + d.getUTCFullYear() + '-' + pad2(d.getUTCMonth() + 1) + '-' + pad2(d.getUTCDate()) + '.json';
  }

  function escapeHtml(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function parseTags(input) {
    var source = Array.isArray(input) ? input.join(',') : String(input == null ? '' : input);
    var seen = new Set();
    var result = [];
    var parts = source.split(/[,;\n]+/);
    for (var i = 0; i < parts.length; i++) {
      var tag = parts[i].trim().slice(0, 30);
      if (!tag || seen.has(tag)) continue;
      seen.add(tag);
      result.push(tag);
      if (result.length >= 10) break;
    }
    return result;
  }

  function formatTags(tags) {
    if (!Array.isArray(tags)) return '';
    return tags.filter(function (t) { return typeof t === 'string' && t; }).join(', ');
  }

  function buildCardPayload(form) {
    var f = form || {};
    var title = typeof f.title === 'string' ? f.title.trim() : '';
    if (!title) return { ok: false, field: 'title', error: 'Поле «Заголовок» обязательно' };
    if (title.length > 200) return { ok: false, field: 'title', error: 'Заголовок не должен превышать 200 символов' };
    var description = typeof f.description === 'string' ? f.description : '';
    if (description.length > 5000) return { ok: false, field: 'description', error: 'Описание не должно превышать 5000 символов' };
    var priority = PRIORITIES.indexOf(f.priority) !== -1 ? f.priority : null;
    if (!priority) return { ok: false, field: 'priority', error: 'Недопустимый приоритет' };
    var rawDue = f.due_date == null ? '' : String(f.due_date).trim();
    var dueDate = null;
    if (rawDue) {
      if (!isIsoDate(rawDue)) return { ok: false, field: 'due_date', error: 'Срок должен быть в формате ГГГГ-ММ-ДД' };
      dueDate = rawDue;
    }
    return {
      ok: true,
      payload: { title: title, description: description, priority: priority, tags: parseTags(f.tags), due_date: dueDate }
    };
  }

  function validateBoardTitle(input) {
    var title = typeof input === 'string' ? input.trim() : '';
    if (!title) return { ok: false, error: 'Название доски не может быть пустым' };
    if (title.length > 200) return { ok: false, error: 'Название доски не должно превышать 200 символов' };
    return { ok: true, title: title };
  }

  function parseFiltersFromQuery(search) {
    var params;
    if (search instanceof URLSearchParams) params = search;
    else if (typeof search === 'string') params = new URLSearchParams(search);
    else if (search && typeof search.toString === 'function') params = new URLSearchParams(search.toString());
    else params = new URLSearchParams('');
    var priority = params.get('priority') || '';
    var overdueRaw = params.get('overdue') || '';
    return {
      query: params.get('q') || '',
      priority: PRIORITIES.indexOf(priority) !== -1 ? priority : '',
      tag: params.get('tag') || '',
      overdueOnly: overdueRaw === '1' || overdueRaw === 'true'
    };
  }

  function buildQueryFromFilters(filters) {
    var f = filters || {};
    var params = new URLSearchParams();
    var q = typeof f.query === 'string' ? f.query.trim() : '';
    if (q) params.set('q', q);
    if (PRIORITIES.indexOf(f.priority) !== -1) params.set('priority', f.priority);
    var tag = typeof f.tag === 'string' ? f.tag.trim() : '';
    if (tag) params.set('tag', tag);
    if (f.overdueOnly) params.set('overdue', '1');
    return params.toString();
  }

  function collectTags(source) {
    var set = new Set();
    function addCard(card) {
      if (!card || !Array.isArray(card.tags)) return;
      for (var i = 0; i < card.tags.length; i++) {
        var tag = card.tags[i];
        if (typeof tag === 'string' && tag.trim()) set.add(tag);
      }
    }
    var list = Array.isArray(source) ? source : (source && Array.isArray(source.columns) ? source.columns : []);
    for (var j = 0; j < list.length; j++) {
      var item = list[j];
      if (!item) continue;
      if (Array.isArray(item.cards)) item.cards.forEach(addCard);
      else addCard(item);
    }
    return Array.from(set).sort(function (a, b) { return a.localeCompare(b, 'ru'); });
  }

  function dayBarPercents(days) {
    if (!Array.isArray(days) || days.length === 0) return [];
    var values = days.map(function (d) { return Math.max(0, Number(d && d.seconds) || 0); });
    var max = Math.max.apply(null, values);
    if (max <= 0) return values.map(function () { return 0; });
    return values.map(function (v) { return v <= 0 ? 0 : Math.max(4, Math.min(100, Math.round((v / max) * 100))); });
  }

  function formatActivityAction(action) {
    if (typeof action !== 'string' || !action) return 'Событие';
    return ACTIVITY_LABELS[action] || action;
  }

  function importSummaryLines(summary) {
    var s = summary && typeof summary === 'object' ? summary : {};
    function num(v) { return Number.isFinite(Number(v)) ? Number(v) : 0; }
    return [
      { label: 'Колонок', value: num(s.columns) },
      { label: 'Карточек', value: num(s.cards) },
      { label: 'Интервалов времени', value: num(s.time_entries) },
      { label: 'Активных таймеров', value: num(s.running_timers) }
    ];
  }

  function plural(n, one, few, many) {
    var abs = Math.abs(Number(n)) % 100;
    var last = abs % 10;
    if (abs > 10 && abs < 20) return many;
    if (last === 1) return one;
    if (last >= 2 && last <= 4) return few;
    return many;
  }

  return {
    PRIORITIES: PRIORITIES,
    matchesFilters: matchesFilters,
    filterCards: filterCards,
    hasActiveFilters: hasActiveFilters,
    priorityLabel: priorityLabel,
    formatDuration: formatDuration,
    formatClock: formatClock,
    tickSeconds: tickSeconds,
    computeMoveTarget: computeMoveTarget,
    buildMovePayload: buildMovePayload,
    buildExportFilename: buildExportFilename,
    escapeHtml: escapeHtml,
    parseTags: parseTags,
    formatTags: formatTags,
    buildCardPayload: buildCardPayload,
    isIsoDate: isIsoDate,
    formatDateRu: formatDateRu,
    formatDateTime: formatDateTime,
    validateBoardTitle: validateBoardTitle,
    parseFiltersFromQuery: parseFiltersFromQuery,
    buildQueryFromFilters: buildQueryFromFilters,
    collectTags: collectTags,
    dayBarPercents: dayBarPercents,
    formatActivityAction: formatActivityAction,
    importSummaryLines: importSummaryLines,
    plural: plural
  };
});
