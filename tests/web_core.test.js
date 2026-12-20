'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');

const core = require('../pulseboard/web/core.js');

const sampleCards = [
  {
    id: 1,
    title: 'Собрать демо-данные',
    description: 'Подготовить примеры для документации',
    priority: 'medium',
    tags: ['demo', 'docs'],
    overdue: false,
    column_id: 1
  },
  {
    id: 2,
    title: 'Починить экспорт',
    description: 'JSON и имена файлов',
    priority: 'high',
    tags: ['bug', 'backend'],
    overdue: true,
    column_id: 1
  },
  {
    id: 3,
    title: 'Обновить README',
    description: '',
    priority: 'low',
    tags: ['docs'],
    overdue: false,
    column_id: 2
  }
];

test('UMD-модуль экспортирует все нужные функции', () => {
  const names = [
    'filterCards', 'matchesFilters', 'formatDuration', 'formatClock', 'computeMoveTarget',
    'buildMovePayload', 'buildExportFilename', 'hasActiveFilters', 'priorityLabel',
    'formatActivityAction', 'dayBarPercents', 'collectTags', 'parseTags',
    'buildCardPayload', 'validateBoardTitle', 'parseFiltersFromQuery', 'buildQueryFromFilters'
  ];
  for (const name of names) {
    assert.equal(typeof core[name], 'function', `функция ${name} должна быть экспортирована`);
  }
  assert.deepEqual(core.PRIORITIES, ['low', 'medium', 'high']);
});

test('matchesFilters: пустые фильтры пропускают всё', () => {
  assert.equal(core.matchesFilters(sampleCards[0], {}), true);
  assert.equal(core.matchesFilters(sampleCards[0], null), true);
  assert.equal(core.matchesFilters(null, {}), false);
});

test('matchesFilters: поиск по заголовку, описанию и тегам без учёта регистра', () => {
  assert.equal(core.matchesFilters(sampleCards[0], { query: 'ДЕМО' }), true);
  assert.equal(core.matchesFilters(sampleCards[0], { query: 'документации' }), true);
  assert.equal(core.matchesFilters(sampleCards[1], { query: 'backend' }), true);
  assert.equal(core.matchesFilters(sampleCards[1], { query: 'readme' }), false);
});

test('matchesFilters: многословный запрос требует наличия всех слов', () => {
  assert.equal(core.matchesFilters(sampleCards[0], { query: 'демо документации' }), true);
  assert.equal(core.matchesFilters(sampleCards[0], { query: 'демо экспорт' }), false);
  assert.equal(core.matchesFilters(sampleCards[1], { query: '  json   файлов ' }), true);
});

test('matchesFilters: фильтр по приоритету и тегу', () => {
  assert.equal(core.matchesFilters(sampleCards[1], { priority: 'high' }), true);
  assert.equal(core.matchesFilters(sampleCards[0], { priority: 'high' }), false);
  assert.equal(core.matchesFilters(sampleCards[2], { tag: 'docs' }), true);
  assert.equal(core.matchesFilters(sampleCards[1], { tag: 'docs' }), false);
  assert.equal(core.matchesFilters(sampleCards[2], { tag: 'DOCS' }), false);
});

test('matchesFilters: только просроченные', () => {
  assert.equal(core.matchesFilters(sampleCards[1], { overdueOnly: true }), true);
  assert.equal(core.matchesFilters(sampleCards[0], { overdueOnly: true }), false);
  assert.equal(core.matchesFilters({ id: 9, title: 'x' }, { overdueOnly: true }), false);
});

test('matchesFilters: некорректный приоритет игнорируется', () => {
  assert.equal(core.matchesFilters(sampleCards[0], { priority: 'urgent' }), true);
});

test('filterCards: комбинация фильтров, копия массива и защита от мусора', () => {
  const result = core.filterCards(sampleCards, { query: 'docs', tag: 'docs' });
  assert.deepEqual(result.map((c) => c.id), [1, 3]);
  const byText = core.filterCards(sampleCards, { query: 'док', tag: 'docs' });
  assert.deepEqual(byText.map((c) => c.id), [1]);
  const overdue = core.filterCards(sampleCards, { overdueOnly: true });
  assert.deepEqual(overdue.map((c) => c.id), [2]);
  const all = core.filterCards(sampleCards, {});
  assert.equal(all.length, 3);
  assert.notEqual(all, sampleCards);
  assert.deepEqual(core.filterCards(null, {}), []);
  assert.deepEqual(core.filterCards(undefined, { query: 'x' }), []);
});

test('hasActiveFilters', () => {
  assert.equal(core.hasActiveFilters({}), false);
  assert.equal(core.hasActiveFilters({ query: '   ', priority: '', tag: '', overdueOnly: false }), false);
  assert.equal(core.hasActiveFilters({ query: 'x' }), true);
  assert.equal(core.hasActiveFilters({ priority: 'low' }), true);
  assert.equal(core.hasActiveFilters({ tag: 'docs' }), true);
  assert.equal(core.hasActiveFilters({ overdueOnly: true }), true);
});

test('formatDuration: читаемый русский формат', () => {
  assert.equal(core.formatDuration(0), '0 мин');
  assert.equal(core.formatDuration(-15), '0 мин');
  assert.equal(core.formatDuration(NaN), '0 мин');
  assert.equal(core.formatDuration(1), '1 с');
  assert.equal(core.formatDuration(59), '59 с');
  assert.equal(core.formatDuration(60), '1 мин');
  assert.equal(core.formatDuration(125), '2 мин 5 с');
  assert.equal(core.formatDuration(120), '2 мин');
  assert.equal(core.formatDuration(3599), '59 мин 59 с');
  assert.equal(core.formatDuration(3600), '1 ч');
  assert.equal(core.formatDuration(3660), '1 ч 1 мин');
  assert.equal(core.formatDuration(3665), '1 ч 1 мин');
  assert.equal(core.formatDuration(7325), '2 ч 2 мин');
  assert.equal(core.formatDuration('125'), '2 мин 5 с');
});

test('formatClock: часы, минуты и секунды с ведущими нулями', () => {
  assert.equal(core.formatClock(0), '00:00');
  assert.equal(core.formatClock(5), '00:05');
  assert.equal(core.formatClock(65), '01:05');
  assert.equal(core.formatClock(600), '10:00');
  assert.equal(core.formatClock(3600), '1:00:00');
  assert.equal(core.formatClock(3665), '1:01:05');
  assert.equal(core.formatClock(36000), '10:00:00');
  assert.equal(core.formatClock(-10), '00:00');
  assert.equal(core.formatClock(NaN), '00:00');
});

test('tickSeconds: добавляет прошедшие секунды к базовому времени', () => {
  assert.equal(core.tickSeconds(10, 1000, 1000), 10);
  assert.equal(core.tickSeconds(10, 1000, 1999), 10);
  assert.equal(core.tickSeconds(10, 1000, 2000), 11);
  assert.equal(core.tickSeconds(10, 1000, 3999), 12);
  assert.equal(core.tickSeconds(10, 1000, 500), 10);
  assert.equal(core.tickSeconds(0, 1000, 4000), 3);
  assert.equal(core.tickSeconds(-5, 1000, 2000), 1);
  assert.equal(core.tickSeconds('abc', 1000, 2000), 1);
});

test('computeMoveTarget: вертикальные перемещения внутри колонки', () => {
  const columns = [
    { id: 1, cards: [{ id: 11 }, { id: 12 }, { id: 13 }] },
    { id: 2, cards: [{ id: 21 }] },
    { id: 3, cards: [] }
  ];
  assert.equal(core.computeMoveTarget(columns, 11, 'up'), null);
  assert.deepEqual(core.computeMoveTarget(columns, 12, 'up'), { columnId: 1, afterCardId: null });
  assert.deepEqual(core.computeMoveTarget(columns, 13, 'up'), { columnId: 1, afterCardId: 11 });
  assert.deepEqual(core.computeMoveTarget(columns, 11, 'down'), { columnId: 1, afterCardId: 12 });
  assert.deepEqual(core.computeMoveTarget(columns, 12, 'down'), { columnId: 1, afterCardId: 13 });
  assert.equal(core.computeMoveTarget(columns, 13, 'down'), null);
});

test('computeMoveTarget: горизонтальные перемещения в соседние колонки (в конец)', () => {
  const columns = [
    { id: 1, cards: [{ id: 11 }, { id: 12 }] },
    { id: 2, cards: [{ id: 21 }] },
    { id: 3, cards: [] }
  ];
  const toCol2 = core.computeMoveTarget(columns, 11, 'right');
  assert.deepEqual(toCol2, { columnId: 2 });
  assert.equal('afterCardId' in toCol2, false);
  assert.deepEqual(core.computeMoveTarget(columns, 21, 'right'), { columnId: 3 });
  assert.deepEqual(core.computeMoveTarget(columns, 21, 'left'), { columnId: 1 });
  assert.equal(core.computeMoveTarget(columns, 11, 'left'), null);
  assert.equal(core.computeMoveTarget(columns, 21, 'right').afterCardId, undefined);
});

test('computeMoveTarget: плоский список карточек, неизвестные карточки и направления', () => {
  const flat = [
    { id: 11, column_id: 1 },
    { id: 12, column_id: 1 },
    { id: 21, column_id: 2 }
  ];
  assert.deepEqual(core.computeMoveTarget(flat, 12, 'up'), { columnId: 1, afterCardId: null });
  assert.deepEqual(core.computeMoveTarget(flat, 11, 'down'), { columnId: 1, afterCardId: 12 });
  assert.deepEqual(core.computeMoveTarget(flat, 12, 'right'), { columnId: 2 });
  assert.equal(core.computeMoveTarget(flat, 999, 'up'), null);
  assert.equal(core.computeMoveTarget(flat, 11, 'sideways'), null);
  assert.equal(core.computeMoveTarget([], 11, 'up'), null);
  assert.equal(core.computeMoveTarget(null, 11, 'up'), null);
});

test('buildMovePayload: различает «в конец», «в начало» и «после карточки»', () => {
  assert.deepEqual(core.buildMovePayload({ columnId: 2, afterCardId: 5 }), { column_id: 2, after_card_id: 5 });
  assert.deepEqual(core.buildMovePayload({ columnId: 2, afterCardId: null }), { column_id: 2, after_card_id: null });
  const endPayload = core.buildMovePayload({ columnId: 2 });
  assert.deepEqual(endPayload, { column_id: 2 });
  assert.equal('after_card_id' in endPayload, false);
  assert.equal(JSON.stringify(endPayload), '{"column_id":2}');
  assert.equal(core.buildMovePayload({ columnId: 2, afterCardId: undefined }).after_card_id, undefined);
  assert.equal(core.buildMovePayload(null), null);
  assert.equal(core.buildMovePayload({}), null);
});

test('buildExportFilename: имя файла по UTC-дате', () => {
  assert.equal(core.buildExportFilename(new Date('2026-12-20T06:40:54Z')), 'pulseboard-export-2026-12-20.json');
  assert.equal(core.buildExportFilename('2026-12-20T06:40:54Z'), 'pulseboard-export-2026-12-20.json');
  assert.equal(core.buildExportFilename(new Date(Date.UTC(2026, 0, 5))), 'pulseboard-export-2026-01-05.json');
  assert.equal(core.buildExportFilename(new Date('invalid')), 'pulseboard-export-1970-01-01.json');
});

test('escapeHtml: экранирует спецсимволы', () => {
  assert.equal(core.escapeHtml('<script>alert("x")&\'</script>'), '&lt;script&gt;alert(&quot;x&quot;)&amp;&#39;&lt;/script&gt;');
  assert.equal(core.escapeHtml(null), '');
  assert.equal(core.escapeHtml(undefined), '');
  assert.equal(core.escapeHtml(42), '42');
  assert.equal(core.escapeHtml('обычный текст'), 'обычный текст');
});

test('parseTags и formatTags: очистка, дубли, лимиты', () => {
  assert.deepEqual(core.parseTags(' demo, docs , demo,, '), ['demo', 'docs']);
  assert.deepEqual(core.parseTags(['a', 'b', 'a']), ['a', 'b']);
  assert.deepEqual(core.parseTags('a; b\nc'), ['a', 'b', 'c']);
  assert.deepEqual(core.parseTags(''), []);
  assert.deepEqual(core.parseTags(null), []);
  const many = Array.from({ length: 15 }, (_, i) => `tag${i}`).join(',');
  assert.equal(core.parseTags(many).length, 10);
  assert.equal(core.parseTags('x'.repeat(45))[0].length, 30);
  assert.equal(core.formatTags(['demo', 'docs']), 'demo, docs');
  assert.equal(core.formatTags([]), '');
  assert.equal(core.formatTags(null), '');
});

test('buildCardPayload: валидация и нормализация формы', () => {
  const ok = core.buildCardPayload({
    title: '  Задача  ',
    description: 'Описание',
    priority: 'high',
    tags: 'demo, docs, demo',
    due_date: '2026-12-25'
  });
  assert.deepEqual(ok, {
    ok: true,
    payload: {
      title: 'Задача',
      description: 'Описание',
      priority: 'high',
      tags: ['demo', 'docs'],
      due_date: '2026-12-25'
    }
  });

  const emptyDue = core.buildCardPayload({ title: 'x', priority: 'low', due_date: '' });
  assert.equal(emptyDue.ok, true);
  assert.equal(emptyDue.payload.due_date, null);
  assert.equal(emptyDue.payload.description, '');
  assert.deepEqual(emptyDue.payload.tags, []);

  const noTitle = core.buildCardPayload({ title: '   ', priority: 'low' });
  assert.equal(noTitle.ok, false);
  assert.equal(noTitle.field, 'title');

  const longTitle = core.buildCardPayload({ title: 'a'.repeat(201), priority: 'low' });
  assert.equal(longTitle.ok, false);
  assert.equal(longTitle.field, 'title');

  const longDesc = core.buildCardPayload({ title: 'x', priority: 'low', description: 'b'.repeat(5001) });
  assert.equal(longDesc.ok, false);
  assert.equal(longDesc.field, 'description');

  const badPriority = core.buildCardPayload({ title: 'x', priority: 'urgent' });
  assert.equal(badPriority.ok, false);
  assert.equal(badPriority.field, 'priority');

  const badDate = core.buildCardPayload({ title: 'x', priority: 'low', due_date: '2026-02-30' });
  assert.equal(badDate.ok, false);
  assert.equal(badDate.field, 'due_date');

  const nullForm = core.buildCardPayload(null);
  assert.equal(nullForm.ok, false);
});

test('isIsoDate и formatDateRu', () => {
  assert.equal(core.isIsoDate('2026-12-20'), true);
  assert.equal(core.isIsoDate('2024-02-29'), true);
  assert.equal(core.isIsoDate('2026-02-29'), false);
  assert.equal(core.isIsoDate('2026-13-01'), false);
  assert.equal(core.isIsoDate('2026-00-10'), false);
  assert.equal(core.isIsoDate('20.12.2026'), false);
  assert.equal(core.isIsoDate(''), false);
  assert.equal(core.isIsoDate(null), false);
  assert.equal(core.isIsoDate(20261220), false);
  assert.equal(core.formatDateRu('2026-12-25'), '25.12.2026');
  assert.equal(core.formatDateRu('2026-01-05'), '05.01.2026');
  assert.equal(core.formatDateRu('не дата'), 'не дата');
  assert.equal(core.formatDateRu(null), '');
});

test('formatDateTime: локальное время в формате ДД.ММ.ГГГГ ЧЧ:ММ', () => {
  const local = new Date(2026, 11, 20, 9, 5);
  assert.equal(core.formatDateTime(local.toISOString()), '20.12.2026 09:05');
  const local2 = new Date(2026, 0, 5, 23, 59);
  assert.equal(core.formatDateTime(local2.toISOString()), '05.01.2026 23:59');
  assert.equal(core.formatDateTime('не дата'), '');
  assert.equal(core.formatDateTime(null), '');
});

test('validateBoardTitle', () => {
  assert.deepEqual(core.validateBoardTitle('  Моя доска  '), { ok: true, title: 'Моя доска' });
  assert.equal(core.validateBoardTitle('').ok, false);
  assert.equal(core.validateBoardTitle('   ').ok, false);
  assert.equal(core.validateBoardTitle('a'.repeat(200)).ok, true);
  assert.equal(core.validateBoardTitle('a'.repeat(201)).ok, false);
  assert.equal(core.validateBoardTitle(null).ok, false);
  assert.equal(core.validateBoardTitle(123).ok, false);
});

test('parseFiltersFromQuery: чтение и валидация query-параметров', () => {
  assert.deepEqual(core.parseFiltersFromQuery(''), { query: '', priority: '', tag: '', overdueOnly: false });
  assert.deepEqual(
    core.parseFiltersFromQuery('?q=демо&priority=high&tag=docs&overdue=1'),
    { query: 'демо', priority: 'high', tag: 'docs', overdueOnly: true }
  );
  assert.deepEqual(
    core.parseFiltersFromQuery('q=test&priority=urgent&overdue=true'),
    { query: 'test', priority: '', tag: '', overdueOnly: true }
  );
  assert.deepEqual(
    core.parseFiltersFromQuery('overdue=0'),
    { query: '', priority: '', tag: '', overdueOnly: false }
  );
  assert.deepEqual(
    core.parseFiltersFromQuery(new URLSearchParams('priority=low&tag=bug')),
    { query: '', priority: 'low', tag: 'bug', overdueOnly: false }
  );
  assert.equal(core.parseFiltersFromQuery('q=%D0%B4%D0%B5%D0%BC%D0%BE').query, 'демо');
});

test('buildQueryFromFilters: сериализация и обратимость', () => {
  assert.equal(core.buildQueryFromFilters({}), '');
  assert.equal(core.buildQueryFromFilters(null), '');
  assert.equal(
    core.buildQueryFromFilters({ query: 'demo', priority: 'high', tag: 'docs', overdueOnly: true }),
    'q=demo&priority=high&tag=docs&overdue=1'
  );
  assert.equal(core.buildQueryFromFilters({ query: '  ', priority: 'urgent', tag: '', overdueOnly: false }), '');
  const filters = { query: 'демо данные', priority: 'low', tag: 'docs', overdueOnly: true };
  assert.deepEqual(core.parseFiltersFromQuery(core.buildQueryFromFilters(filters)), filters);
});

test('collectTags: уникальные теги из доски и плоского списка', () => {
  const board = {
    columns: [
      { id: 1, cards: [{ id: 1, tags: ['docs', 'demo'] }, { id: 2, tags: ['demo', ''] }] },
      { id: 2, cards: [{ id: 3, tags: ['bug'] }, { id: 4, tags: 'нет массива' }] }
    ]
  };
  assert.deepEqual(core.collectTags(board), ['bug', 'demo', 'docs']);
  assert.deepEqual(core.collectTags(sampleCards), ['backend', 'bug', 'demo', 'docs']);
  assert.deepEqual(core.collectTags([]), []);
  assert.deepEqual(core.collectTags(null), []);
});

test('dayBarPercents: высоты столбиков относительно максимума', () => {
  assert.deepEqual(core.dayBarPercents([]), []);
  assert.deepEqual(core.dayBarPercents([{ seconds: 0 }, { seconds: 0 }]), [0, 0]);
  assert.deepEqual(core.dayBarPercents([{ seconds: 0 }, { seconds: 125 }, { seconds: 250 }]), [0, 50, 100]);
  assert.deepEqual(core.dayBarPercents([{ seconds: 0 }, { seconds: 1 }, { seconds: 1000 }]), [0, 4, 100]);
  assert.deepEqual(core.dayBarPercents([{ seconds: 100 }, { seconds: 33 }, { seconds: 33 }]), [100, 33, 33]);
  assert.deepEqual(core.dayBarPercents([{ seconds: -5 }, { seconds: 10 }]), [0, 100]);
});

test('priorityLabel', () => {
  assert.equal(core.priorityLabel('low'), 'Низкий');
  assert.equal(core.priorityLabel('medium'), 'Средний');
  assert.equal(core.priorityLabel('high'), 'Высокий');
  assert.equal(core.priorityLabel('urgent'), 'urgent');
  assert.equal(core.priorityLabel(null), '');
  assert.equal(core.priorityLabel(undefined), '');
});

test('formatActivityAction: русские подписи событий', () => {
  assert.equal(core.formatActivityAction('card_created'), 'Создана карточка');
  assert.equal(core.formatActivityAction('card_moved'), 'Перемещена карточка');
  assert.equal(core.formatActivityAction('timer_started'), 'Запущен таймер');
  assert.equal(core.formatActivityAction('timer_stopped'), 'Остановлен таймер');
  assert.equal(core.formatActivityAction('imported'), 'Импорт доски');
  assert.equal(core.formatActivityAction('demo_seeded'), 'Загружены демо-данные');
  assert.equal(core.formatActivityAction('unknown_action'), 'unknown_action');
  assert.equal(core.formatActivityAction(''), 'Событие');
  assert.equal(core.formatActivityAction(null), 'Событие');
});

test('importSummaryLines: строки сводки импорта', () => {
  assert.deepEqual(
    core.importSummaryLines({ columns: 3, cards: 8, time_entries: 5, running_timers: 1 }),
    [
      { label: 'Колонок', value: 3 },
      { label: 'Карточек', value: 8 },
      { label: 'Интервалов времени', value: 5 },
      { label: 'Активных таймеров', value: 1 }
    ]
  );
  assert.deepEqual(
    core.importSummaryLines(null),
    [
      { label: 'Колонок', value: 0 },
      { label: 'Карточек', value: 0 },
      { label: 'Интервалов времени', value: 0 },
      { label: 'Активных таймеров', value: 0 }
    ]
  );
});

test('plural: русские формы множественного числа', () => {
  assert.equal(core.plural(1, 'карточка', 'карточки', 'карточек'), 'карточка');
  assert.equal(core.plural(2, 'карточка', 'карточки', 'карточек'), 'карточки');
  assert.equal(core.plural(4, 'карточка', 'карточки', 'карточек'), 'карточки');
  assert.equal(core.plural(5, 'карточка', 'карточки', 'карточек'), 'карточек');
  assert.equal(core.plural(11, 'карточка', 'карточки', 'карточек'), 'карточек');
  assert.equal(core.plural(12, 'карточка', 'карточки', 'карточек'), 'карточек');
  assert.equal(core.plural(21, 'карточка', 'карточки', 'карточек'), 'карточка');
  assert.equal(core.plural(0, 'карточка', 'карточки', 'карточек'), 'карточек');
  assert.equal(core.plural(22, 'день', 'дня', 'дней'), 'дня');
});
