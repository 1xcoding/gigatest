(function () {
  'use strict';

  var core = window.PulseCore;
  var API_BASE = '/api/v1';
  var els = {};

  var state = {
    board: null,
    filters: core.parseFiltersFromQuery(window.location.search),
    fetchedAt: Date.now(),
    quickAdd: { columnId: null, value: '' },
    dragCardId: null,
    focusCardId: null,
    stats: { open: false, days: 7, handle: null, content: null, seq: 0 },
    activity: { open: false, handle: null, content: null, seq: 0 }
  };

  var activeModal = null;

  function ApiError(message, code, status, field) {
    this.name = 'ApiError';
    this.message = message;
    this.code = code || 'http_error';
    this.status = status || 0;
    this.field = field || null;
  }
  ApiError.prototype = Object.create(Error.prototype);
  ApiError.prototype.constructor = ApiError;

  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        var value = attrs[key];
        if (value == null || value === false) return;
        if (key === 'class') node.className = value;
        else if (key === 'text') node.textContent = value;
        else if (key === 'dataset') Object.assign(node.dataset, value);
        else if (key.indexOf('on') === 0 && typeof value === 'function') node.addEventListener(key.slice(2).toLowerCase(), value);
        else if (value === true) node.setAttribute(key, '');
        else node.setAttribute(key, String(value));
      });
    }
    function append(child) {
      if (child == null || child === false) return;
      if (Array.isArray(child)) { child.forEach(append); return; }
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    if (children != null) append(children);
    return node;
  }

  function cacheEls() {
    els.boardTitle = document.getElementById('board-title');
    els.timerBadge = document.getElementById('timer-badge');
    els.btnStats = document.getElementById('btn-stats');
    els.btnActivity = document.getElementById('btn-activity');
    els.btnExport = document.getElementById('btn-export');
    els.btnImport = document.getElementById('btn-import');
    els.importFile = document.getElementById('import-file');
    els.filterQuery = document.getElementById('filter-query');
    els.filterPriority = document.getElementById('filter-priority');
    els.filterTag = document.getElementById('filter-tag');
    els.filterOverdue = document.getElementById('filter-overdue');
    els.btnResetFilters = document.getElementById('btn-reset-filters');
    els.board = document.getElementById('board');
    els.loading = document.getElementById('loading');
    els.toasts = document.getElementById('toasts');
    els.modalRoot = document.getElementById('modal-root');
  }

  function showToast(message, type, timeoutMs) {
    var kind = type || 'info';
    var toast = el('div', { class: 'toast toast-' + kind, role: kind === 'error' ? 'alert' : 'status' }, [
      el('span', { class: 'toast-message', text: message == null ? '' : String(message) }),
      el('button', { type: 'button', class: 'toast-close', 'aria-label': 'Закрыть уведомление' }, '×')
    ]);
    function remove() { if (toast.isConnected) toast.remove(); }
    toast.querySelector('.toast-close').addEventListener('click', remove);
    els.toasts.append(toast);
    while (els.toasts.children.length > 4) els.toasts.firstElementChild.remove();
    var ttl = timeoutMs != null ? timeoutMs : (kind === 'error' ? 6000 : 3500);
    window.setTimeout(remove, ttl);
  }

  function handleApiError(err) {
    var message = err && err.message ? err.message : 'Произошла неизвестная ошибка';
    showToast(message, 'error');
  }

  function api(path, options) {
    var opts = options || {};
    var init = { method: opts.method || 'GET', headers: { Accept: 'application/json' } };
    if (opts.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    return fetch(API_BASE + path, init).catch(function () {
      throw new ApiError('Не удалось связаться с сервером. Проверьте, что Pulseboard запущен, и повторите попытку.', 'network_error', 0);
    }).then(function (response) {
      if (response.status === 204) return null;
      return response.text().then(function (text) { return text; }, function () { return ''; }).then(function (text) {
        var data = null;
        if (text) {
          try { data = JSON.parse(text); } catch (e) { data = null; }
        }
        if (!response.ok) {
          var apiErr = data && typeof data === 'object' ? data.error : null;
          var message = apiErr && typeof apiErr.message === 'string' && apiErr.message
            ? apiErr.message
            : 'Ошибка сервера (HTTP ' + response.status + ')';
          throw new ApiError(message, apiErr && apiErr.code, response.status, apiErr && apiErr.field);
        }
        if (data === null) {
          throw new ApiError('Сервер вернул некорректный ответ', 'invalid_response', response.status);
        }
        return data;
      });
    });
  }

  function refreshBoard() {
    return api('/board').then(function (board) {
      state.board = board;
      state.fetchedAt = Date.now();
      renderBoard();
      if (state.stats.open) loadStats();
      return board;
    }, function (err) {
      handleApiError(err);
      if (!state.board) renderLoadError(err && err.message ? err.message : 'неизвестная ошибка');
      return null;
    });
  }

  function renderLoadError(message) {
    var box = els.loading;
    box.textContent = '';
    box.hidden = false;
    box.append(
      el('p', { class: 'state-error-text', text: 'Не удалось загрузить доску: ' + message }),
      el('button', {
        type: 'button',
        class: 'btn',
        onClick: function () {
          box.textContent = 'Загрузка доски…';
          refreshBoard();
        }
      }, 'Повторить')
    );
  }

  function getColumn(columnId) {
    if (!state.board || !Array.isArray(state.board.columns)) return null;
    for (var i = 0; i < state.board.columns.length; i++) {
      if (state.board.columns[i].id === columnId) return state.board.columns[i];
    }
    return null;
  }

  function findCard(cardId) {
    if (!state.board || !Array.isArray(state.board.columns)) return null;
    for (var i = 0; i < state.board.columns.length; i++) {
      var column = state.board.columns[i];
      var cards = Array.isArray(column.cards) ? column.cards : [];
      for (var j = 0; j < cards.length; j++) {
        if (cards[j].id === cardId) return { card: cards[j], column: column };
      }
    }
    return null;
  }

  var lastTagKey = null;

  function renderTagOptions() {
    var tags = core.collectTags(state.board);
    var current = state.filters.tag || '';
    if (current && tags.indexOf(current) === -1) tags.unshift(current);
    var key = JSON.stringify(tags);
    if (key !== lastTagKey) {
      lastTagKey = key;
      els.filterTag.textContent = '';
      els.filterTag.append(new Option('Все', ''));
      tags.forEach(function (tag) { els.filterTag.append(new Option(tag, tag)); });
    }
    els.filterTag.value = tags.indexOf(current) !== -1 ? current : '';
  }

  function syncFilterControls() {
    var f = state.filters;
    if (document.activeElement !== els.filterQuery && els.filterQuery.value !== f.query) {
      els.filterQuery.value = f.query;
    }
    if (els.filterPriority.value !== (f.priority || '')) els.filterPriority.value = f.priority || '';
    if (els.filterOverdue.checked !== !!f.overdueOnly) els.filterOverdue.checked = !!f.overdueOnly;
    if (els.filterTag.value !== (f.tag || '')) els.filterTag.value = f.tag || '';
  }

  function syncResetButton() {
    els.btnResetFilters.hidden = !core.hasActiveFilters(state.filters);
  }

  function applyUrlState() {
    var query = core.buildQueryFromFilters(state.filters);
    var url = window.location.pathname + (query ? '?' + query : '') + window.location.hash;
    window.history.replaceState(null, '', url);
  }

  function onFiltersChanged() {
    syncResetButton();
    renderBoard();
    applyUrlState();
  }

  function resetFilters() {
    state.filters = { query: '', priority: '', tag: '', overdueOnly: false };
    syncFilterControls();
    onFiltersChanged();
  }

  function renderBoard() {
    if (!state.board) return;
    els.loading.hidden = true;
    if (document.activeElement !== els.boardTitle) els.boardTitle.value = state.board.title || '';
    renderTagOptions();
    syncFilterControls();
    syncResetButton();
    els.board.textContent = '';
    var columns = Array.isArray(state.board.columns) ? state.board.columns : [];
    columns.forEach(function (column) {
      els.board.append(renderColumn(column));
    });
    els.board.append(renderAddColumn());
    applyLiveTick();
    if (state.focusCardId != null) {
      var target = els.board.querySelector('[data-card-id="' + state.focusCardId + '"]');
      state.focusCardId = null;
      if (target) {
        target.focus({ preventScroll: true });
        target.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      }
    }
    if (state.quickAdd.columnId != null) {
      var input = els.board.querySelector('[data-quick-add-input="' + state.quickAdd.columnId + '"]');
      if (input) {
        input.focus({ preventScroll: true });
        input.setSelectionRange(input.value.length, input.value.length);
      } else {
        state.quickAdd = { columnId: null, value: '' };
      }
    }
  }

  function renderAddColumn() {
    return el('div', { class: 'add-column-wrap' }, [
      el('button', { type: 'button', class: 'btn btn-add-column', 'data-action': 'add-column' }, '+ Новая колонка')
    ]);
  }

  function renderColumn(column) {
    var title = column.title || 'Без названия';
    var allCards = Array.isArray(column.cards) ? column.cards : [];
    var visible = core.filterCards(allCards, state.filters);
    var filtering = core.hasActiveFilters(state.filters);
    var section = el('section', { class: 'column', 'data-column-id': column.id, 'aria-label': 'Колонка «' + title + '»' });

    var countText = filtering ? visible.length + ' из ' + allCards.length : String(allCards.length);
    var header = el('header', { class: 'column-header' }, [
      el('h2', { class: 'column-title', text: title, title: title }),
      el('span', { class: 'column-count', title: 'Карточек в колонке', text: countText }),
      el('div', { class: 'column-actions' }, [
        el('button', { type: 'button', class: 'btn btn-ghost btn-small', 'data-action': 'rename-column', 'aria-label': 'Переименовать колонку «' + title + '»', title: 'Переименовать колонку' }, 'Переименовать'),
        el('button', { type: 'button', class: 'btn btn-ghost btn-small btn-danger-text', 'data-action': 'delete-column', 'aria-label': 'Удалить колонку «' + title + '»', title: 'Удалить колонку' }, 'Удалить')
      ])
    ]);

    var cardsBox = el('div', { class: 'cards', 'data-cards': '', 'data-column-id': column.id });
    cardsBox.append(el('div', { class: 'drop-start', 'data-drop-start': '', 'aria-hidden': 'true' }));
    if (visible.length === 0) {
      cardsBox.append(el('p', { class: 'column-empty', text: allCards.length === 0 ? 'Пока нет карточек' : 'Нет карточек по фильтру' }));
    } else {
      visible.forEach(function (card) { cardsBox.append(renderCard(card, column)); });
    }

    var footer = el('div', { class: 'column-footer' });
    if (state.quickAdd.columnId === column.id) {
      var form = el('form', { class: 'quick-add', 'data-quick-add': String(column.id) });
      var input = el('input', {
        type: 'text',
        class: 'input',
        'data-quick-add-input': String(column.id),
        placeholder: 'Название карточки',
        'aria-label': 'Название новой карточки в колонке «' + title + '»',
        maxlength: '200',
        autocomplete: 'off'
      });
      input.value = state.quickAdd.value || '';
      input.addEventListener('input', function () { state.quickAdd.value = input.value; });
      input.addEventListener('keydown', function (event) {
        if (event.key === 'Escape') { event.preventDefault(); closeQuickAdd(); }
      });
      form.addEventListener('submit', function (event) {
        event.preventDefault();
        addCardFromQuick(column.id);
      });
      form.append(
        input,
        el('div', { class: 'quick-add-actions' }, [
          el('button', { type: 'submit', class: 'btn btn-primary btn-small' }, 'Добавить'),
          el('button', { type: 'button', class: 'btn btn-ghost btn-small', 'data-action': 'quick-add-cancel' }, 'Отмена')
        ])
      );
      footer.append(form);
    } else {
      footer.append(el('button', {
        type: 'button',
        class: 'btn btn-ghost btn-add-card',
        'data-action': 'add-card',
        'aria-label': 'Добавить карточку в колонку «' + title + '»'
      }, '+ Карточка'));
    }

    section.append(header, cardsBox, footer);
    return section;
  }

  function renderCard(card, column) {
    var running = !!card.timer_running;
    var overdue = !!card.overdue;
    var now = Date.now();
    var liveSeconds = running ? core.tickSeconds(card.tracked_seconds, state.fetchedAt, now) : Math.max(0, Number(card.tracked_seconds) || 0);
    var classes = 'card' + (running ? ' is-running' : '') + (overdue ? ' is-overdue' : '');
    var aria = 'Карточка «' + (card.title || 'Без названия') + '», приоритет: ' + core.priorityLabel(card.priority).toLowerCase() +
      (overdue ? ', просрочено' : '') + (running ? ', таймер идёт' : '');

    var article = el('article', {
      class: classes,
      tabindex: '0',
      draggable: 'true',
      'data-card-id': card.id,
      'data-column-id': column.id,
      'aria-label': aria,
      title: 'Перетащите мышью или нажмите Alt+стрелки, чтобы переместить. Enter — изменить, Delete — удалить.'
    });

    article.append(el('div', { class: 'card-head' }, [
      el('h3', { class: 'card-title', text: card.title || 'Без названия' }),
      el('span', { class: 'badge priority-' + (card.priority || 'medium'), text: core.priorityLabel(card.priority) })
    ]));

    if (card.description) article.append(el('p', { class: 'card-desc', text: card.description }));

    if (Array.isArray(card.tags) && card.tags.length) {
      var tagList = el('div', { class: 'tag-list', 'aria-label': 'Теги' });
      card.tags.forEach(function (tag) { tagList.append(el('span', { class: 'tag', text: '#' + tag })); });
      article.append(tagList);
    }

    if (card.due_date) {
      var meta = el('div', { class: 'card-meta' });
      meta.append(el('span', { class: 'due' + (overdue ? ' due-overdue' : ''), text: 'Срок: ' + core.formatDateRu(card.due_date) }));
      if (overdue) meta.append(el('span', { class: 'badge overdue-badge', text: 'Просрочено' }));
      article.append(meta);
    }

    var timeRow = el('div', { class: 'card-time-row' }, [
      el('span', { class: 'card-time', title: 'Суммарное время по карточке' }, [
        el('span', { class: 'card-time-label', text: 'Время: ' }),
        el('span', { class: 'card-time-value', 'data-time-card': String(card.id), text: core.formatDuration(liveSeconds) })
      ])
    ]);
    if (running) {
      timeRow.append(el('span', { class: 'badge running-badge' }, [
        el('span', { class: 'running-dot', 'aria-hidden': 'true' }),
        el('span', { text: 'Таймер: ' }),
        el('span', { class: 'card-clock', 'data-clock-card': String(card.id), text: core.formatClock(liveSeconds) })
      ]));
    }
    article.append(timeRow);

    article.append(el('div', { class: 'card-actions' }, [
      running
        ? el('button', { type: 'button', class: 'btn btn-small btn-stop', 'data-action': 'timer-stop', 'aria-label': 'Остановить таймер на карточке «' + (card.title || '') + '»' }, 'Стоп')
        : el('button', { type: 'button', class: 'btn btn-small btn-primary', 'data-action': 'timer-start', 'aria-label': 'Запустить таймер на карточке «' + (card.title || '') + '»' }, 'Старт'),
      el('button', { type: 'button', class: 'btn btn-small', 'data-action': 'edit-card', 'aria-label': 'Изменить карточку «' + (card.title || '') + '»' }, 'Изменить'),
      el('button', { type: 'button', class: 'btn btn-small btn-danger-ghost', 'data-action': 'delete-card', 'aria-label': 'Удалить карточку «' + (card.title || '') + '»' }, 'Удалить')
    ]));

    return article;
  }

  function getActiveTimer() {
    if (!state.board || !Array.isArray(state.board.columns)) return null;
    var now = Date.now();
    for (var i = 0; i < state.board.columns.length; i++) {
      var cards = Array.isArray(state.board.columns[i].cards) ? state.board.columns[i].cards : [];
      for (var j = 0; j < cards.length; j++) {
        if (cards[j].timer_running) {
          return { card: cards[j], seconds: core.tickSeconds(cards[j].tracked_seconds, state.fetchedAt, now) };
        }
      }
    }
    return null;
  }

  function renderTimerBadge(activeInfo) {
    var active = activeInfo === undefined ? getActiveTimer() : activeInfo;
    var badge = els.timerBadge;
    if (!active) {
      badge.hidden = true;
      badge.textContent = '';
      delete badge.dataset.cardId;
      return;
    }
    badge.hidden = false;
    badge.textContent = '';
    badge.append(
      el('span', { class: 'running-dot', 'aria-hidden': 'true' }),
      el('span', { class: 'timer-badge-title', text: active.card.title || 'Без названия' }),
      el('span', { class: 'timer-badge-clock', text: core.formatClock(active.seconds) })
    );
    badge.dataset.cardId = String(active.card.id);
    badge.setAttribute('aria-label', 'Активный таймер: ' + (active.card.title || 'Без названия') + ', прошло ' + core.formatDuration(active.seconds));
  }

  function applyLiveTick() {
    if (!state.board) { renderTimerBadge(null); return; }
    var now = Date.now();
    var active = null;
    (state.board.columns || []).forEach(function (column) {
      (column.cards || []).forEach(function (card) {
        if (!card.timer_running) return;
        var seconds = core.tickSeconds(card.tracked_seconds, state.fetchedAt, now);
        var timeEl = els.board.querySelector('[data-time-card="' + card.id + '"]');
        if (timeEl) timeEl.textContent = core.formatDuration(seconds);
        var clockEl = els.board.querySelector('[data-clock-card="' + card.id + '"]');
        if (clockEl) clockEl.textContent = core.formatClock(seconds);
        active = { card: card, seconds: seconds };
      });
    });
    renderTimerBadge(active);
  }

  function openQuickAdd(columnId) {
    state.quickAdd = { columnId: columnId, value: '' };
    renderBoard();
  }

  function closeQuickAdd() {
    var columnId = state.quickAdd.columnId;
    state.quickAdd = { columnId: null, value: '' };
    renderBoard();
    if (columnId != null) {
      var btn = els.board.querySelector('.column[data-column-id="' + columnId + '"] [data-action="add-card"]');
      if (btn) btn.focus();
    }
  }

  function focusQuickAdd(columnId) {
    var input = els.board.querySelector('[data-quick-add-input="' + columnId + '"]');
    if (input) input.focus();
  }

  function addCardFromQuick(columnId) {
    var title = (state.quickAdd.value || '').trim();
    if (!title) {
      showToast('Введите название карточки', 'error');
      focusQuickAdd(columnId);
      return;
    }
    if (title.length > 200) {
      showToast('Заголовок не должен превышать 200 символов', 'error');
      focusQuickAdd(columnId);
      return;
    }
    api('/columns/' + columnId + '/cards', { method: 'POST', body: { title: title } }).then(function () {
      state.quickAdd = { columnId: columnId, value: '' };
      return refreshBoard();
    }, function (err) {
      handleApiError(err);
      focusQuickAdd(columnId);
    }).then(function (board) {
      if (board) focusQuickAdd(columnId);
    });
  }

  function saveBoardTitle() {
    if (!state.board) return;
    var result = core.validateBoardTitle(els.boardTitle.value);
    if (!result.ok) {
      showToast(result.error, 'error');
      els.boardTitle.value = state.board.title || '';
      return;
    }
    if (result.title === state.board.title) {
      els.boardTitle.value = result.title;
      return;
    }
    api('/board', { method: 'PATCH', body: { title: result.title } }).then(function () {
      return refreshBoard();
    }, function (err) {
      els.boardTitle.value = state.board.title || '';
      handleApiError(err);
    }).then(function (board) {
      if (board) showToast('Название доски сохранено', 'success');
    });
  }

  function addColumn() {
    promptDialog({
      title: 'Новая колонка',
      label: 'Название колонки',
      placeholder: 'Например, «В работе»',
      confirmLabel: 'Создать',
      maxLength: 200,
      requiredMessage: 'Введите название колонки'
    }).then(function (title) {
      if (title == null) return;
      return api('/columns', { method: 'POST', body: { title: title } }).then(function () {
        return refreshBoard();
      }, function (err) {
        handleApiError(err);
        return null;
      }).then(function (board) {
        if (board) showToast('Колонка создана', 'success');
      });
    });
  }

  function renameColumn(columnId) {
    var column = getColumn(columnId);
    if (!column) return;
    promptDialog({
      title: 'Переименовать колонку',
      label: 'Название колонки',
      value: column.title || '',
      confirmLabel: 'Сохранить',
      maxLength: 200,
      requiredMessage: 'Введите название колонки'
    }).then(function (title) {
      if (title == null || title === column.title) return;
      return api('/columns/' + columnId, { method: 'PATCH', body: { title: title } }).then(function () {
        return refreshBoard();
      }, function (err) {
        handleApiError(err);
      });
    });
  }

  function deleteColumn(columnId) {
    var column = getColumn(columnId);
    if (!column) return;
    var count = Array.isArray(column.cards) ? column.cards.length : 0;
    confirmDialog({
      title: 'Удалить колонку?',
      message: 'Колонка «' + column.title + '» будет удалена, а вместе с ней — все её карточки (' + count +
        ' шт.) и их интервалы времени. Отменить это действие нельзя.',
      confirmLabel: 'Удалить колонку',
      danger: true
    }).then(function (ok) {
      if (!ok) return;
      return api('/columns/' + columnId, { method: 'DELETE' }).then(function () {
        return refreshBoard();
      }, function (err) {
        handleApiError(err);
        return null;
      }).then(function (board) {
        if (board) showToast('Колонка удалена', 'success');
      });
    });
  }

  function startTimer(cardId) {
    api('/cards/' + cardId + '/timer/start', { method: 'POST' }).then(function (result) {
      var stopped = result && Array.isArray(result.stopped_cards) ? result.stopped_cards.length : 0;
      return refreshBoard().then(function (board) {
        if (board && stopped > 0) showToast('Таймер запущен. Таймер на другой карточке остановлен.', 'info');
      });
    }, function (err) {
      handleApiError(err);
    });
  }

  function stopTimer(cardId) {
    api('/cards/' + cardId + '/timer/stop', { method: 'POST' }).then(function () {
      return refreshBoard();
    }, function (err) {
      handleApiError(err);
      return null;
    }).then(function (board) {
      if (board) showToast('Таймер остановлен', 'success');
    });
  }

  function moveCard(cardId, target) {
    var payload = core.buildMovePayload(target);
    if (!payload) return Promise.resolve(false);
    return api('/cards/' + cardId + '/move', { method: 'POST', body: payload }).then(function () {
      return refreshBoard().then(function (board) { return !!board; });
    }, function (err) {
      state.focusCardId = null;
      handleApiError(err);
      return false;
    });
  }

  function keyboardMove(cardId, direction) {
    if (!state.board) return;
    var target = core.computeMoveTarget(state.board.columns, cardId, direction);
    if (!target) return;
    state.focusCardId = cardId;
    moveCard(cardId, target);
  }

  function showFormError(errorBox, message) {
    errorBox.textContent = message || 'Проверьте заполнение полей';
    errorBox.hidden = false;
  }

  function formField(labelText, control, hint, required) {
    var children = [
      el('span', { class: 'field-caption', text: labelText + (required ? ' *' : '') }),
      control
    ];
    if (hint) children.push(el('span', { class: 'field-hint', text: hint }));
    return el('label', { class: 'field', for: control.id }, children);
  }

  function editCard(cardId) {
    var found = findCard(cardId);
    if (!found) return;
    var card = found.card;

    var form = el('form', { class: 'form', novalidate: 'novalidate' });
    var errorBox = el('p', { class: 'form-error', role: 'alert', hidden: 'hidden' });

    var titleInput = el('input', { type: 'text', class: 'input', id: 'edit-title', maxlength: '200', autocomplete: 'off', required: 'required' });
    titleInput.value = card.title || '';
    var descInput = el('textarea', { class: 'input textarea', id: 'edit-description', rows: '4', maxlength: '5000' });
    descInput.value = card.description || '';
    var prioritySelect = el('select', { class: 'input', id: 'edit-priority' });
    [['low', 'Низкий'], ['medium', 'Средний'], ['high', 'Высокий']].forEach(function (p) {
      prioritySelect.append(new Option(p[1], p[0]));
    });
    prioritySelect.value = core.PRIORITIES.indexOf(card.priority) !== -1 ? card.priority : 'medium';
    var tagsInput = el('input', { type: 'text', class: 'input', id: 'edit-tags', autocomplete: 'off', placeholder: 'через запятую, до 10 тегов' });
    tagsInput.value = core.formatTags(card.tags || []);
    var dueInput = el('input', { type: 'date', class: 'input', id: 'edit-due' });
    dueInput.value = card.due_date || '';

    var cancelBtn = el('button', { type: 'button', class: 'btn' }, 'Отмена');
    var submitBtn = el('button', { type: 'submit', class: 'btn btn-primary' }, 'Сохранить');

    form.append(
      formField('Заголовок', titleInput, null, true),
      formField('Описание', descInput),
      formField('Приоритет', prioritySelect),
      formField('Теги', tagsInput, 'До 10 тегов, каждый до 30 символов. Разделяйте запятой.'),
      formField('Срок', dueInput),
      errorBox,
      el('div', { class: 'modal-actions' }, [cancelBtn, submitBtn])
    );

    var handle = openModal({ title: 'Редактирование карточки', body: form });
    var controls = { title: titleInput, description: descInput, priority: prioritySelect, tags: tagsInput, due_date: dueInput };

    cancelBtn.addEventListener('click', function () { handle.close(); });

    form.addEventListener('submit', function (event) {
      event.preventDefault();
      var result = core.buildCardPayload({
        title: titleInput.value,
        description: descInput.value,
        priority: prioritySelect.value,
        tags: tagsInput.value,
        due_date: dueInput.value
      });
      if (!result.ok) {
        showFormError(errorBox, result.error);
        var field = controls[result.field];
        if (field) field.focus();
        return;
      }
      errorBox.hidden = true;
      submitBtn.disabled = true;
      cancelBtn.disabled = true;
      api('/cards/' + cardId, { method: 'PATCH', body: result.payload }).then(function () {
        handle.close();
        state.focusCardId = cardId;
        return refreshBoard();
      }, function (err) {
        submitBtn.disabled = false;
        cancelBtn.disabled = false;
        showFormError(errorBox, err && err.message ? err.message : 'Не удалось сохранить карточку');
        handleApiError(err);
      }).then(function (board) {
        if (board) showToast('Карточка обновлена', 'success');
      });
    });
  }

  function deleteCard(cardId) {
    var found = findCard(cardId);
    if (!found) return;
    confirmDialog({
      title: 'Удалить карточку?',
      message: 'Карточка «' + found.card.title + '» и все её интервалы времени будут удалены безвозвратно.',
      confirmLabel: 'Удалить',
      danger: true
    }).then(function (ok) {
      if (!ok) return;
      return api('/cards/' + cardId, { method: 'DELETE' }).then(function () {
        return refreshBoard();
      }, function (err) {
        handleApiError(err);
        return null;
      }).then(function (board) {
        if (board) showToast('Карточка удалена', 'success');
      });
    });
  }

  function onBoardClick(event) {
    var actionEl = event.target.closest ? event.target.closest('[data-action]') : null;
    if (!actionEl || !els.board.contains(actionEl)) return;
    var action = actionEl.getAttribute('data-action');
    if (action === 'add-column') { addColumn(); return; }
    var columnEl = actionEl.closest('.column');
    var columnId = columnEl ? Number(columnEl.getAttribute('data-column-id')) : null;
    if (action === 'add-card') { openQuickAdd(columnId); return; }
    if (action === 'quick-add-cancel') { closeQuickAdd(); return; }
    if (action === 'rename-column') { renameColumn(columnId); return; }
    if (action === 'delete-column') { deleteColumn(columnId); return; }
    var cardEl = actionEl.closest('.card');
    var cardId = cardEl ? Number(cardEl.getAttribute('data-card-id')) : null;
    if (action === 'timer-start') { startTimer(cardId); return; }
    if (action === 'timer-stop') { stopTimer(cardId); return; }
    if (action === 'edit-card') { editCard(cardId); return; }
    if (action === 'delete-card') { deleteCard(cardId); return; }
  }

  function onBoardKeydown(event) {
    var cardEl = event.target && event.target.closest ? event.target.closest('.card') : null;
    if (!cardEl || event.target !== cardEl) return;
    if (event.altKey) {
      var dirMap = { ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right' };
      var dir = dirMap[event.key];
      if (dir) {
        event.preventDefault();
        var id = Number(cardEl.getAttribute('data-card-id'));
        keyboardMove(id, dir);
        return;
      }
    }
    if (event.key === 'Enter') {
      event.preventDefault();
      editCard(Number(cardEl.getAttribute('data-card-id')));
      return;
    }
    if (event.key === 'Delete') {
      event.preventDefault();
      deleteCard(Number(cardEl.getAttribute('data-card-id')));
    }
  }

  function clearDropIndicators() {
    var marked = els.board.querySelectorAll('.drop-after, .drop-start-active, .drop-end-active, .drag-over');
    for (var i = 0; i < marked.length; i++) {
      marked[i].classList.remove('drop-after', 'drop-start-active', 'drop-end-active', 'drag-over');
    }
  }

  function onDragStart(event) {
    var cardEl = event.target && event.target.closest ? event.target.closest('.card') : null;
    if (!cardEl || !els.board.contains(cardEl)) return;
    var cardId = Number(cardEl.getAttribute('data-card-id'));
    state.dragCardId = cardId;
    if (event.dataTransfer) {
      event.dataTransfer.effectAllowed = 'move';
      try { event.dataTransfer.setData('text/plain', String(cardId)); } catch (e) { /* игнорируем */ }
    }
    window.setTimeout(function () {
      if (state.dragCardId === cardId) cardEl.classList.add('dragging');
    }, 0);
    els.board.classList.add('is-dragging');
  }

  function onDragEnd() {
    state.dragCardId = null;
    els.board.classList.remove('is-dragging');
    var dragging = els.board.querySelectorAll('.dragging');
    for (var i = 0; i < dragging.length; i++) dragging[i].classList.remove('dragging');
    clearDropIndicators();
  }

  function onDragOver(event) {
    if (state.dragCardId == null) return;
    var columnEl = event.target && event.target.closest ? event.target.closest('.column') : null;
    if (!columnEl || !els.board.contains(columnEl)) return;
    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
    var target = event.target;
    var dropStart = target.closest('[data-drop-start]');
    var hoverCard = target.closest('.card');
    var cardsBox = target.closest('[data-cards]');
    clearDropIndicators();
    columnEl.classList.add('drag-over');
    if (dropStart) {
      dropStart.classList.add('drop-start-active');
    } else if (hoverCard && columnEl.contains(hoverCard)) {
      if (Number(hoverCard.getAttribute('data-card-id')) !== state.dragCardId) {
        hoverCard.classList.add('drop-after');
      }
    } else {
      var box = cardsBox || columnEl.querySelector('[data-cards]');
      if (box) box.classList.add('drop-end-active');
    }
  }

  function onDragLeave(event) {
    if (state.dragCardId == null) return;
    if (!event.relatedTarget || !els.board.contains(event.relatedTarget)) {
      clearDropIndicators();
    }
  }

  function onDrop(event) {
    if (state.dragCardId == null) return;
    var columnEl = event.target && event.target.closest ? event.target.closest('.column') : null;
    if (!columnEl || !els.board.contains(columnEl)) return;
    event.preventDefault();
    var cardId = state.dragCardId;
    state.dragCardId = null;
    var columnId = Number(columnEl.getAttribute('data-column-id'));
    var dropStart = event.target.closest('[data-drop-start]');
    var hoverCard = event.target.closest('.card');
    els.board.classList.remove('is-dragging');
    var dragging = els.board.querySelectorAll('.dragging');
    for (var i = 0; i < dragging.length; i++) dragging[i].classList.remove('dragging');
    clearDropIndicators();
    var target;
    if (dropStart) {
      target = { columnId: columnId, afterCardId: null };
    } else if (hoverCard && columnEl.contains(hoverCard)) {
      var overId = Number(hoverCard.getAttribute('data-card-id'));
      if (overId === cardId) return;
      target = { columnId: columnId, afterCardId: overId };
    } else {
      target = { columnId: columnId };
    }
    state.focusCardId = cardId;
    moveCard(cardId, target);
  }

  function openModal(options) {
    var opts = options || {};
    closeModal();
    var previousFocus = document.activeElement;
    var backdrop = el('div', { class: 'modal-backdrop' });
    var dialog = el('div', {
      class: 'modal' + (opts.size ? ' modal-' + opts.size : ''),
      role: 'dialog',
      'aria-modal': 'true',
      'aria-label': opts.title || 'Диалог',
      tabindex: '-1'
    });
    var closeBtn = el('button', { type: 'button', class: 'modal-close', 'aria-label': 'Закрыть окно' }, '×');
    var header = el('div', { class: 'modal-header' }, [
      el('h2', { class: 'modal-title', text: opts.title || '' }),
      closeBtn
    ]);
    var bodyWrap = el('div', { class: 'modal-body' });
    if (opts.body) bodyWrap.append(opts.body);
    dialog.append(header, bodyWrap);
    if (opts.footer) dialog.append(opts.footer);
    backdrop.append(dialog);

    var handle = {
      dialog: dialog,
      body: bodyWrap,
      backdrop: backdrop,
      previousFocus: previousFocus,
      onClose: opts.onClose || null,
      close: function () { if (activeModal === handle) closeModal(); }
    };

    closeBtn.addEventListener('click', function () { handle.close(); });
    backdrop.addEventListener('mousedown', function (event) { if (event.target === backdrop) handle.close(); });

    els.modalRoot.append(backdrop);
    activeModal = handle;
    document.body.classList.add('modal-open');

    var focusTarget = opts.initialFocus
      || bodyWrap.querySelector('input:not([type="hidden"]), textarea, select, button')
      || (opts.footer && opts.footer.querySelector('button:not([disabled])'))
      || dialog.querySelector('button')
      || dialog;
    if (focusTarget && typeof focusTarget.focus === 'function') {
      focusTarget.focus({ preventScroll: true });
    }
    return handle;
  }

  function closeModal() {
    var modal = activeModal;
    if (!modal) return;
    activeModal = null;
    modal.backdrop.remove();
    document.body.classList.remove('modal-open');
    var prev = modal.previousFocus;
    if (prev && prev.isConnected && typeof prev.focus === 'function') {
      prev.focus({ preventScroll: true });
    }
    if (typeof modal.onClose === 'function') modal.onClose();
  }

  function onDocumentKeydown(event) {
    if (!activeModal) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      activeModal.close();
      return;
    }
    if (event.key === 'Tab') {
      var focusables = Array.prototype.slice.call(activeModal.dialog.querySelectorAll(
        'button:not([disabled]), [href], input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
      )).filter(function (node) { return node.offsetParent !== null || node === document.activeElement; });
      if (focusables.length === 0) {
        event.preventDefault();
        activeModal.dialog.focus();
        return;
      }
      var first = focusables[0];
      var last = focusables[focusables.length - 1];
      var current = document.activeElement;
      if (event.shiftKey) {
        if (current === first || !activeModal.dialog.contains(current)) { event.preventDefault(); last.focus(); }
      } else if (current === last || !activeModal.dialog.contains(current)) {
        event.preventDefault();
        first.focus();
      }
    }
  }

  function confirmDialog(options) {
    var opts = options || {};
    return new Promise(function (resolve) {
      var done = false;
      var handle;
      function finish(value) {
        if (done) return;
        done = true;
        if (handle) handle.close();
        resolve(value);
      }
      var cancelBtn = el('button', { type: 'button', class: 'btn' }, opts.cancelLabel || 'Отмена');
      var okBtn = el('button', { type: 'button', class: 'btn ' + (opts.danger ? 'btn-danger' : 'btn-primary') }, opts.confirmLabel || 'Подтвердить');
      cancelBtn.addEventListener('click', function () { finish(false); });
      okBtn.addEventListener('click', function () { finish(true); });
      var body = el('p', { class: 'confirm-text', text: opts.message || '' });
      var footer = el('div', { class: 'modal-footer' }, [
        el('div', { class: 'modal-actions' }, [cancelBtn, okBtn])
      ]);
      handle = openModal({
        title: opts.title || 'Подтверждение',
        body: body,
        footer: footer,
        onClose: function () { if (!done) { done = true; resolve(false); } }
      });
    });
  }

  function promptDialog(options) {
    var opts = options || {};
    return new Promise(function (resolve) {
      var done = false;
      var handle;
      function finish(value) {
        if (done) return;
        done = true;
        if (handle) handle.close();
        resolve(value);
      }
      var input = el('input', {
        type: 'text',
        class: 'input',
        id: 'prompt-input',
        maxlength: String(opts.maxLength || 200),
        autocomplete: 'off',
        placeholder: opts.placeholder || ''
      });
      input.value = opts.value || '';
      var errorBox = el('p', { class: 'form-error', role: 'alert', hidden: 'hidden' });
      var cancelBtn = el('button', { type: 'button', class: 'btn' }, 'Отмена');
      var submitBtn = el('button', { type: 'submit', class: 'btn btn-primary' }, opts.confirmLabel || 'Сохранить');
      var form = el('form', { class: 'form', novalidate: 'novalidate' }, [
        formField(opts.label || 'Значение', input, null, true),
        errorBox,
        el('div', { class: 'modal-actions' }, [cancelBtn, submitBtn])
      ]);
      cancelBtn.addEventListener('click', function () { finish(null); });
      input.addEventListener('input', function () { errorBox.hidden = true; });
      form.addEventListener('submit', function (event) {
        event.preventDefault();
        var value = input.value.trim();
        if (!value) {
          errorBox.textContent = opts.requiredMessage || 'Поле не может быть пустым';
          errorBox.hidden = false;
          input.focus();
          return;
        }
        finish(value);
      });
      handle = openModal({
        title: opts.title || 'Ввод',
        body: form,
        onClose: function () { if (!done) { done = true; resolve(null); } }
      });
    });
  }

  function statTile(label, value, sub) {
    var node = el('div', { class: 'stat-tile' }, [
      el('span', { class: 'stat-tile-label', text: label }),
      el('span', { class: 'stat-tile-value', text: value })
    ]);
    if (sub) node.append(el('span', { class: 'stat-tile-sub', text: sub }));
    return node;
  }

  function renderStats(stats, content) {
    content.textContent = '';
    var s = stats || {};
    var tiles = el('div', { class: 'stat-tiles' });
    tiles.append(
      statTile('Всего карточек', String(s.total_cards != null ? s.total_cards : 0)),
      statTile('Всего времени', core.formatDuration(s.total_seconds)),
      statTile('Просрочено', String(s.overdue != null ? s.overdue : 0))
    );
    if (s.active_timer) {
      tiles.append(statTile('Активный таймер', core.formatClock(s.active_timer.elapsed_seconds),
        'Карточка #' + s.active_timer.card_id + ' · ' + core.formatDuration(s.active_timer.elapsed_seconds)));
    } else {
      tiles.append(statTile('Активный таймер', 'нет'));
    }
    content.append(tiles);

    content.append(el('h3', { class: 'panel-section-title', text: 'Карточки и время по колонкам' }));
    var byColumn = Array.isArray(s.by_column) ? s.by_column : [];
    if (byColumn.length) {
      var table = el('table', { class: 'stats-table' });
      table.append(el('thead', {}, el('tr', {}, [
        el('th', { text: 'Колонка' }),
        el('th', { class: 'num', text: 'Карточек' }),
        el('th', { class: 'num', text: 'Время' })
      ])));
      var tbody = el('tbody');
      byColumn.forEach(function (col) {
        tbody.append(el('tr', {}, [
          el('td', { text: col.title != null ? col.title : 'Без названия' }),
          el('td', { class: 'num', text: String(col.cards != null ? col.cards : 0) }),
          el('td', { class: 'num', text: core.formatDuration(col.seconds) })
        ]));
      });
      table.append(tbody);
      content.append(table);
    } else {
      content.append(el('p', { class: 'panel-empty', text: 'Колонок пока нет' }));
    }

    if (s.by_priority && typeof s.by_priority === 'object') {
      content.append(el('h3', { class: 'panel-section-title', text: 'По приоритету' }));
      var pTable = el('table', { class: 'stats-table' });
      pTable.append(el('thead', {}, el('tr', {}, [
        el('th', { text: 'Приоритет' }),
        el('th', { class: 'num', text: 'Карточек' })
      ])));
      var pBody = el('tbody');
      ['high', 'medium', 'low'].forEach(function (key) {
        pBody.append(el('tr', {}, [
          el('td', { text: core.priorityLabel(key) }),
          el('td', { class: 'num', text: String(s.by_priority[key] != null ? s.by_priority[key] : 0) })
        ]));
      });
      pTable.append(pBody);
      content.append(pTable);
    }

    content.append(el('h3', { class: 'panel-section-title', text: 'Время по дням' }));
    var days = Array.isArray(s.days) ? s.days : [];
    if (days.length) {
      var percents = core.dayBarPercents(days);
      var maxSeconds = days.reduce(function (acc, d) { return Math.max(acc, Number(d && d.seconds) || 0); }, 0);
      var bars = el('div', {
        class: 'bars',
        role: 'img',
        'aria-label': 'Столбчатая диаграмма времени по дням, максимум ' + core.formatDuration(maxSeconds)
      });
      var axis = el('div', { class: 'bars-axis', 'aria-hidden': 'true' });
      days.forEach(function (day, index) {
        var pct = percents[index] || 0;
        var title = core.formatDateRu(day.date) + ' — ' + core.formatDuration(day.seconds);
        bars.append(el('div', { class: 'bar-col' + (pct === 0 ? ' is-empty' : ''), title: title }, [
          el('div', { class: 'bar-track' }, el('div', { class: 'bar-fill', style: 'height: ' + pct + '%' }))
        ]));
        var parts = String(day.date || '').split('-');
        axis.append(el('div', { class: 'bar-day', text: parts.length === 3 ? parts[2] + '.' + parts[1] : String(day.date || '') }));
      });
      content.append(bars, axis, el('p', {
        class: 'bars-caption',
        text: 'Максимум за период: ' + core.formatDuration(maxSeconds) + '. Всего за период: ' + core.formatDuration(s.total_seconds) + '.'
      }));
    } else {
      content.append(el('p', { class: 'panel-empty', text: 'Нет данных по дням' }));
    }
  }

  function loadStats() {
    if (!state.stats.open || !state.stats.content) return;
    var seq = ++state.stats.seq;
    var content = state.stats.content;
    content.textContent = '';
    content.append(el('p', { class: 'stats-loading', text: 'Загрузка статистики…' }));
    api('/stats?days=' + state.stats.days).then(function (stats) {
      if (seq !== state.stats.seq || !state.stats.open) return;
      renderStats(stats, content);
    }, function (err) {
      if (seq !== state.stats.seq || !state.stats.open) return;
      content.textContent = '';
      content.append(el('p', {
        class: 'panel-empty',
        text: 'Не удалось загрузить статистику: ' + (err && err.message ? err.message : 'неизвестная ошибка')
      }));
      handleApiError(err);
    });
  }

  function openStats() {
    if (state.stats.open) return;
    var content = el('div', { class: 'stats-content' });
    var daysSelect = el('select', { class: 'input', 'aria-label': 'Период статистики' });
    [7, 14, 30, 90].forEach(function (d) {
      daysSelect.append(new Option('За ' + d + ' ' + core.plural(d, 'день', 'дня', 'дней'), String(d)));
    });
    daysSelect.value = String(state.stats.days);
    daysSelect.addEventListener('change', function () {
      state.stats.days = Number(daysSelect.value) || 7;
      loadStats();
    });
    var refreshBtn = el('button', { type: 'button', class: 'btn btn-small' }, 'Обновить');
    refreshBtn.addEventListener('click', function () { loadStats(); });
    var toolbar = el('div', { class: 'panel-toolbar' }, [
      el('label', { class: 'field' }, [el('span', { text: 'Период' }), daysSelect]),
      refreshBtn
    ]);
    var body = el('div', {}, [toolbar, content]);
    state.stats.content = content;
    state.stats.open = true;
    state.stats.handle = openModal({
      title: 'Статистика',
      size: 'wide',
      body: body,
      onClose: function () {
        state.stats.open = false;
        state.stats.handle = null;
        state.stats.content = null;
        state.stats.seq++;
      }
    });
    loadStats();
  }

  function renderActivity(data, content) {
    content.textContent = '';
    var items = data && Array.isArray(data.items) ? data.items : [];
    if (!items.length) {
      content.append(el('p', { class: 'panel-empty', text: 'Событий пока нет' }));
      return;
    }
    var list = el('ul', { class: 'activity-list' });
    items.forEach(function (item) {
      var entry = el('li', { class: 'activity-item' }, [
        el('time', { class: 'activity-time', datetime: item.created_at || '', text: core.formatDateTime(item.created_at) || '—' }),
        el('span', { class: 'activity-action', text: core.formatActivityAction(item.action) })
      ]);
      if (item.details) entry.append(el('span', { class: 'activity-details', text: String(item.details) }));
      list.append(entry);
    });
    content.append(list);
  }

  function loadActivity() {
    if (!state.activity.open || !state.activity.content) return;
    var seq = ++state.activity.seq;
    var content = state.activity.content;
    content.textContent = '';
    content.append(el('p', { class: 'stats-loading', text: 'Загрузка активности…' }));
    api('/activity?limit=20').then(function (data) {
      if (seq !== state.activity.seq || !state.activity.open) return;
      renderActivity(data, content);
    }, function (err) {
      if (seq !== state.activity.seq || !state.activity.open) return;
      content.textContent = '';
      content.append(el('p', {
        class: 'panel-empty',
        text: 'Не удалось загрузить активность: ' + (err && err.message ? err.message : 'неизвестная ошибка')
      }));
      handleApiError(err);
    });
  }

  function openActivity() {
    if (state.activity.open) return;
    var content = el('div', { class: 'activity-content' });
    var refreshBtn = el('button', { type: 'button', class: 'btn btn-small' }, 'Обновить');
    refreshBtn.addEventListener('click', function () { loadActivity(); });
    var toolbar = el('div', { class: 'panel-toolbar' }, [
      el('span', { class: 'field-hint', text: 'Последние 20 событий доски' }),
      refreshBtn
    ]);
    var body = el('div', {}, [toolbar, content]);
    state.activity.content = content;
    state.activity.open = true;
    state.activity.handle = openModal({
      title: 'Активность',
      size: 'wide',
      body: body,
      onClose: function () {
        state.activity.open = false;
        state.activity.handle = null;
        state.activity.content = null;
        state.activity.seq++;
      }
    });
    loadActivity();
  }

  function exportBoard() {
    fetch(API_BASE + '/export', { headers: { Accept: 'application/json' } }).then(function (response) {
      if (!response.ok) {
        return response.text().then(function (text) {
          var message = 'Ошибка сервера (HTTP ' + response.status + ')';
          try {
            var data = JSON.parse(text);
            if (data && data.error && data.error.message) message = data.error.message;
          } catch (e) { /* оставляем общий текст */ }
          throw new ApiError(message, 'export_error', response.status);
        });
      }
      return response.blob().then(function (blob) {
        var filename = core.buildExportFilename(new Date());
        var url = URL.createObjectURL(blob);
        var link = el('a', { href: url, download: filename });
        link.style.display = 'none';
        document.body.append(link);
        link.click();
        link.remove();
        window.setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
        showToast('Экспорт сохранён: ' + filename, 'success');
      });
    }).catch(function (err) {
      if (err instanceof ApiError) handleApiError(err);
      else showToast('Не удалось связаться с сервером. Проверьте, что Pulseboard запущен, и повторите попытку.', 'error');
    });
  }

  function readFileText(file) {
    if (typeof file.text === 'function') return file.text();
    return new Promise(function (resolve, reject) {
      var reader = new FileReader();
      reader.onload = function () { resolve(String(reader.result || '')); };
      reader.onerror = function () { reject(reader.error || new Error('Не удалось прочитать файл')); };
      reader.readAsText(file);
    });
  }

  function showImportConfirm(fileName, doc, dry) {
    var summary = dry && dry.summary ? dry.summary : {};
    var grid = el('div', { class: 'summary-grid' });
    core.importSummaryLines(summary).forEach(function (row) {
      grid.append(el('div', { class: 'summary-item' }, [
        el('span', { class: 'summary-label', text: row.label }),
        el('span', { class: 'summary-value', text: String(row.value) })
      ]));
    });
    var body = el('div', {}, [
      el('p', { class: 'import-file-name', text: 'Файл: ' + fileName }),
      grid,
      el('p', {
        class: 'warning-box',
        text: 'Внимание: импорт полностью заменит текущую доску — все колонки, карточки и интервалы времени будут удалены. Отменить это действие нельзя.'
      })
    ]);
    var handle;
    var busy = false;
    var cancelBtn = el('button', { type: 'button', class: 'btn' }, 'Отмена');
    var okBtn = el('button', { type: 'button', class: 'btn btn-danger' }, 'Импортировать и заменить');
    cancelBtn.addEventListener('click', function () { if (!busy) handle.close(); });
    okBtn.addEventListener('click', function () {
      if (busy) return;
      busy = true;
      okBtn.disabled = true;
      cancelBtn.disabled = true;
      okBtn.textContent = 'Импорт…';
      api('/import', { method: 'POST', body: doc }).then(function () {
        handle.close();
        return refreshBoard();
      }, function (err) {
        busy = false;
        okBtn.disabled = false;
        cancelBtn.disabled = false;
        okBtn.textContent = 'Импортировать и заменить';
        handleApiError(err);
        return null;
      }).then(function (board) {
        if (board) showToast('Данные доски импортированы', 'success');
      });
    });
    var footer = el('div', { class: 'modal-footer' }, [
      el('div', { class: 'modal-actions' }, [cancelBtn, okBtn])
    ]);
    handle = openModal({ title: 'Импорт доски', body: body, footer: footer });
  }

  function onImportFileChosen(event) {
    var file = event.target.files && event.target.files[0];
    if (!file) return;
    readFileText(file).then(function (text) {
      var doc;
      try {
        doc = JSON.parse(text);
      } catch (e) {
        showToast('Файл не является корректным JSON', 'error');
        return null;
      }
      return api('/import?dry_run=1', { method: 'POST', body: doc }).then(function (dry) {
        showImportConfirm(file.name || 'файл.json', doc, dry);
      }, function (err) {
        handleApiError(err);
      });
    }, function () {
      showToast('Не удалось прочитать файл', 'error');
    }).then(function () {
      els.importFile.value = '';
    });
  }

  function bindEvents() {
    els.boardTitle.addEventListener('change', saveBoardTitle);
    els.boardTitle.addEventListener('keydown', function (event) {
      if (event.key === 'Enter') {
        event.preventDefault();
        els.boardTitle.blur();
      } else if (event.key === 'Escape') {
        els.boardTitle.value = state.board ? state.board.title || '' : '';
        els.boardTitle.blur();
      }
    });

    els.filterQuery.addEventListener('input', function () {
      state.filters.query = els.filterQuery.value;
      onFiltersChanged();
    });
    els.filterPriority.addEventListener('change', function () {
      state.filters.priority = els.filterPriority.value;
      onFiltersChanged();
    });
    els.filterTag.addEventListener('change', function () {
      state.filters.tag = els.filterTag.value;
      onFiltersChanged();
    });
    els.filterOverdue.addEventListener('change', function () {
      state.filters.overdueOnly = els.filterOverdue.checked;
      onFiltersChanged();
    });
    els.btnResetFilters.addEventListener('click', resetFilters);

    els.btnStats.addEventListener('click', openStats);
    els.btnActivity.addEventListener('click', openActivity);
    els.btnExport.addEventListener('click', exportBoard);
    els.btnImport.addEventListener('click', function () {
      els.importFile.value = '';
      els.importFile.click();
    });
    els.importFile.addEventListener('change', onImportFileChosen);

    els.timerBadge.addEventListener('click', function () {
      var id = els.timerBadge.dataset.cardId;
      if (!id) return;
      var target = els.board.querySelector('[data-card-id="' + id + '"]');
      if (target) {
        target.scrollIntoView({ block: 'center', inline: 'center', behavior: 'smooth' });
        target.focus({ preventScroll: true });
      } else {
        showToast('Карточка с активным таймером скрыта фильтрами', 'info');
      }
    });

    els.board.addEventListener('click', onBoardClick);
    els.board.addEventListener('keydown', onBoardKeydown);
    els.board.addEventListener('dragstart', onDragStart);
    els.board.addEventListener('dragend', onDragEnd);
    els.board.addEventListener('dragover', onDragOver);
    els.board.addEventListener('dragleave', onDragLeave);
    els.board.addEventListener('drop', onDrop);
    document.addEventListener('keydown', onDocumentKeydown);
  }

  function init() {
    cacheEls();
    bindEvents();
    syncFilterControls();
    syncResetButton();
    window.setInterval(applyLiveTick, 1000);
    refreshBoard();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
