# Pulseboard — контракт REST API v1

Документ описывает HTTP API, которое обслуживает `pulseboard/server.py` и с которым
работает SPA-интерфейс из `pulseboard/web/`. Это единственный источник истины по путям,
полям и кодам ответов.

## Общие правила

- База: `http://127.0.0.1:8765` (по умолчанию сервер слушает только localhost).
- Все API-эндпоинты начинаются с `/api/v1/`.
- Формат: JSON, `Content-Type: application/json; charset=utf-8`.
- Аутентификации нет: доска однопользовательская и локальная. CORS не настроен —
  фронтенд обслуживается тем же сервером (same-origin).
- Время на сервере — UTC, строки ISO 8601 вида `2026-12-20T06:40:54Z`.
  Источник истины по времени — сервер; клиент не передаёт «прошло секунд».
- Даты (`due_date`) — строка `YYYY-MM-DD` или `null`.
- Доска одна. При первом запуске создаются доска «Моя доска» и три колонки:
  «Надо сделать», «В работе», «Готово».

### Ошибки

Единый конверт:

```json
{ "error": { "code": "validation_error", "message": "Поле title обязательно" } }
```

Коды: `invalid_json` (400), `validation_error` (422), `not_found` (404),
`method_not_allowed` (405), `payload_too_large` (413), `internal_error` (500).
Для `validation_error` может присутствовать `error.field` — имя поля.

## Модели

### Column

```json
{ "id": 1, "title": "Надо сделать", "position": 1000 }
```

### Card

```json
{
  "id": 1,
  "column_id": 1,
  "title": "Собрать демо-данные",
  "description": "Описание (может быть пустым)",
  "priority": "medium",
  "tags": ["demo", "docs"],
  "due_date": "2026-12-25",
  "position": 1000,
  "created_at": "2026-12-20T06:00:00Z",
  "updated_at": "2026-12-20T06:00:00Z",
  "tracked_seconds": 125,
  "timer_running": false,
  "timer_started_at": null,
  "overdue": false
}
```

- `priority`: `low` | `medium` | `high`.
- `tags`: массив строк (до 10 тегов, каждый до 30 символов, без дублей).
- `tracked_seconds`: суммарное время по всем интервалам карточки; у идущего таймера
  учитывается время до текущего момента (целые секунды, не меньше 0).
- `overdue`: `true`, если `due_date` задан и меньше сегодняшней даты UTC.
- `timer_started_at`: время старта текущего таймера или `null`.

### Board

```json
{
  "id": 1,
  "title": "Моя доска",
  "created_at": "2026-12-20T06:00:00Z",
  "columns": [ { "id": 1, "title": "Надо сделать", "position": 1000, "cards": [] } ]
}
```

Колонки отсортированы по `position` (затем по `id`), карточки внутри колонки — по
`position` (затем по `id`).

## Эндпоинты

### Служебные

| Метод | Путь | Ответ |
| --- | --- | --- |
| GET | `/api/v1/health` | `{ "status": "ok", "version": "1.0.0" }` |

### Доска

| Метод | Путь | Тело | Ответ |
| --- | --- | --- | --- |
| GET | `/api/v1/board` | — | Board |
| PATCH | `/api/v1/board` | `{ "title": "..." }` | Board |

`title` — строка после `strip()` длиной 1–200 символов.

### Колонки

| Метод | Путь | Тело | Ответ |
| --- | --- | --- | --- |
| POST | `/api/v1/columns` | `{ "title": "..." }` | 201 Column (в конец доски) |
| PATCH | `/api/v1/columns/{id}` | `{ "title": "..." }` | Column |
| DELETE | `/api/v1/columns/{id}` | — | 204, пустое тело |

Удаление колонки каскадно удаляет её карточки и их интервалы времени (UI обязан
предупредить пользователя).

### Карточки

| Метод | Путь | Тело | Ответ |
| --- | --- | --- | --- |
| POST | `/api/v1/columns/{id}/cards` | `{ "title": "...", "description"?, "priority"?, "tags"?, "due_date"? }` | 201 Card (в конец колонки) |
| PATCH | `/api/v1/cards/{id}` | любое подмножество полей карточки | Card |
| DELETE | `/api/v1/cards/{id}` | — | 204, пустое тело |
| POST | `/api/v1/cards/{id}/move` | `{ "column_id": 2, "after_card_id"?: 5 }` | `{ "card": Card }` |

Правила:

- `PATCH /cards/{id}` принимает `title`, `description`, `priority`, `tags`, `due_date`;
  неизвестные поля игнорируются; пустой объект допустим (возвращается карточка как есть).
- `description` — строка до 5000 символов, по умолчанию `""`.
- `move`:
  - `column_id` обязателен и должен существовать;
  - `after_card_id: null` — поставить карточку в начало колонки;
  - `after_card_id` не передан — поставить в конец колонки;
  - `after_card_id: <id>` — поставить сразу после указанной карточки (она должна быть
    в целевой колонке и не совпадать с перемещаемой, иначе 422);
  - порядок поддерживается дробными `position`; при исчерпании зазора сервер
    перенумеровывает колонку с шагом 1000;
  - возвращается обновлённая карточка.

### Таймер

Таймер — событие на сервере. Глобально активен не более чем один таймер: запуск
таймера на карточке останавливает таймеры других карточек.

| Метод | Путь | Тело | Ответ |
| --- | --- | --- | --- |
| GET | `/api/v1/timer` | — | `{ "active": false, "card": null, "started_at": null, "elapsed_seconds": 0 }` или `{ "active": true, "card": Card, "started_at": "...", "elapsed_seconds": 12 }` |
| POST | `/api/v1/cards/{id}/timer/start` | — | `{ "card_id": 1, "active": true, "started_at": "...", "stopped_cards": [2] }` |
| POST | `/api/v1/cards/{id}/timer/stop` | — | `{ "card_id": 1, "active": false, "stopped": true, "tracked_seconds": 125 }` |

- `timer/start` для карточки, на которой таймер уже идёт, идемпотентен: вернёт тот же
  `started_at`, `stopped_cards: []`.
- `timer/stop`, если таймер на карточке не идёт, не ошибка: `stopped: false`,
  `tracked_seconds` — текущее суммарное время карточки.

### Статистика и активность

`GET /api/v1/stats?days=7` (`days` — целое 1–90, по умолчанию 7):

```json
{
  "today": "2026-12-20",
  "total_cards": 8,
  "overdue": 1,
  "by_column": [
    { "id": 1, "title": "Надо сделать", "cards": 3, "seconds": 600 }
  ],
  "by_priority": { "low": 2, "medium": 4, "high": 2 },
  "days": [
    { "date": "2026-12-14", "seconds": 0 },
    { "date": "2026-12-20", "seconds": 125 }
  ],
  "total_seconds": 125,
  "active_timer": { "card_id": 1, "started_at": "...", "elapsed_seconds": 12 }
}
```

- `days` — ровно `days` дней по возрастанию даты, заканчивая сегодняшним (UTC).
- `seconds` за день считается как пересечение интервалов `[started_at, ended_at ?: now]`
  с границами дня UTC.
- `active_timer` — `null`, если активного таймера нет.
- `total_seconds` — сумма `seconds` по всем дням окна.

`GET /api/v1/activity?limit=50` (`limit` — целое 1–200, по умолчанию 50):

```json
{ "items": [ { "id": 12, "created_at": "...", "card_id": 3, "action": "card_moved", "details": "..." } ] }
```

Новые события первыми. Возможные `action`: `card_created`, `card_updated`,
`card_moved`, `card_deleted`, `column_created`, `column_updated`, `column_deleted`,
`timer_started`, `timer_stopped`, `board_updated`, `imported`, `demo_seeded`.

### Экспорт и импорт

`GET /api/v1/export` возвращает документ:

```json
{
  "format": "pulseboard-export",
  "version": 1,
  "exported_at": "2026-12-20T06:40:54Z",
  "board": { "title": "Моя доска" },
  "columns": [ { "id": 1, "title": "Надо сделать", "position": 1000 } ],
  "cards": [
    {
      "id": 1, "column_id": 1, "title": "...", "description": "",
      "priority": "medium", "tags": [], "due_date": null, "position": 1000,
      "created_at": "...", "updated_at": "..."
    }
  ],
  "time_entries": [ { "card_id": 1, "started_at": "...", "ended_at": "..." } ]
}
```

`POST /api/v1/import` (тело — экспортный документ; `?dry_run=1` — только проверка):

```json
{ "dry_run": true, "summary": { "columns": 3, "cards": 8, "time_entries": 5, "running_timers": 0 } }
```

- Без `dry_run` импорт **заменяет** состояние доски целиком в одной транзакции:
  при любой ошибке валидации ничего не меняется.
- Пустой список `columns` допустим — создаются три стандартные колонки.
- Проверки: `format == "pulseboard-export"`, `version == 1`, `board.title` 1–200,
  уникальные положительные `id` колонок и карточек, `card.column_id` существует,
  корректные `priority`/`tags`/`due_date`/`position`, `started_at` — валидная дата,
  `ended_at` — `null` или дата не раньше `started_at`, не более одного интервала
  с `ended_at: null`.
- Без `dry_run` в ответ добавляется `"board": Board`.
- `running_timers` — число интервалов с `ended_at: null`.

## Статика

- `GET /` и `GET /<путь без расширения>` → `index.html` (`Cache-Control: no-store`).
- `GET /app.js`, `/style.css`, `/core.js` и другие существующие файлы из `pulseboard/web/`
  → файл с корректным `Content-Type` (`no-cache`).
- Выход за пределы каталога `web/` запрещён — 404.
- Отсутствующий файл с расширением → 404; не-GET запрос к статике → 405.
