# C09 «Паркінги» - спільний проєкт курсів «Обмін даними у Web-застосунках» і «Розподілені та паралельні обчислення»

Структура - за шаблонами README обох курсів. Повні результати й механізм кожної ЛР - `results/<частина>-lrN/README.md`.

## 1. Курс і тема

| | |
|---|---|
| Курси | «Обмін даними у Web-застосунках» (Web) і «Розподілені та паралельні обчислення» (DPC) |
| Тема | C09 «Паркінги» (спільна тема Web + DPC) |
| Команда | Вадим, Дарина |

## 2. Проєкт

Водій бронює місце на рівні паркінгу на кілька годин; шлагбаум відкривається за бронюванням.
Головне навантаження - вечір п'ятниці біля торгового центру: багато одночасних бронювань останніх місць.

- **Ролі:** `user` - водій (бачить лише свої бронювання); `staff` - оператор (закриває рівень).
- **Головна операція:** `POST /v1/bookings` - усі години й бронювання в одній транзакції, 201 після фіксації.
- **Інваріанти:** у кожну годину бронювань на рівні не більше, ніж місць (`level_hour.free >= 0`);
  бронювання кількох годин займає всі години або жодної.
- **Гроші й час:** копійки `bigint`, неповна година - повна, тариф копіюється в бронювання;
  `timestamptz`, зона - `garage.tz` (`Europe/Kyiv`).
- **Зовнішня система** (ЛР4) - симулятор шлагбаума `POST /open`: 1-3 с, 10 % відмов 503.
- **Зміна ЛР6** - місця із зарядкою; старий клієнт без типу бронює звичайне місце.

```mermaid
stateDiagram-v2
    [*] --> confirmed: POST /v1/bookings
    confirmed --> cancelled: водій скасовує
    confirmed --> entered: в'їзд (з таблиці в'їздів DPC)
    confirmed --> expired: інтервал минув без в'їзду
```

`held` з картки не використовується: окремого підтвердження немає. `entered` у базі не зберігається -
Web обчислює його з в'їздів DPC. Схема даних - `migrations/`, рішення - розділ 9.

**Сутності (Web).**

| Сутність | Таблиця | Що зберігає |
|---|---|---|
| Паркінг | `garage(id, name, tz)` | назва й часова зона IANA |
| Рівень | `level(id, garage_id, name, spots, closed)` | кількість місць; закритий рівень не приймає нових бронювань |
| Тариф | `tariff(garage_id, minor_per_hour, currency)` | копійок за годину; **власник - DPC** (ЛР6), Web лише читає |
| Година рівня | `level_hour(level_id, hour, free)` | вільні місця в кожну годину |
| Бронювання | `booking(id, user_id, level_id, plate, from_hour, hours, tariff_minor_per_hour, price_minor, currency, status, version, created_at, expires_at)` | головна сутність |
| Користувач | `app_user(id, login, role, password_hash)` | роль `user` / `staff`, хеш пароля argon2id (ЛР3) |
| Сесія входу | `session(token_hash, user_id, created_at, expires_at)` | sha256 токена, строк 8 годин (ЛР3) |


**Числові параметри (навчальні припущення).**

| Параметр | Значення |
|---|---|
| Паркінги | `mall` «South Mall», `center` «City Centre», зона `Europe/Kyiv` (назви англійською, як в інтерфейсі клієнта) |
| Рівні | `mall-1` 40 місць, `mall-2` 40, `mall-one` 1 (для досліду гонки), `center-1` 20 |
| Тариф | `mall` 3000 коп./год, `center` 4000 коп./год, UAH |
| Тривалість бронювання | 1-24 години |
| Номер авто | текст 2-12 символів |
| Сторінка списку | `limit` 1-50, типово 20 |
| Користувачі (вхід ЛР3) | `u-1` user1 / `user1-pass`, `u-2` user2 / `user2-pass` (user), `s-1` staff1 / `staff1-pass` (staff) |
| Сесія входу | 8 годин (`SESSION_TTL_H`) |

## 3. Архітектура

```mermaid
flowchart LR
    C["Клієнт React + TS (Vite :5173)"] -->|HTTP, Bearer| N["nginx :8080"]
    N --> A1["app-a"] & A2["app-b"]
    A1 & A2 -->|транзакції, outbox| PG[("PostgreSQL")]
    P["publisher"] -->|SKIP LOCKED| PG
    P -->|domain-events| K[["Kafka"]]
    K -->|група worker| W["worker"] -->|POST /open| S["external-sim"]
    W -->|результат, outbox| PG
    K -->|група relay| R["relay"] -->|POST /v1/entries| D["DPC api :8000"]
    C -->|Barrier, Compute| D
    D -->|задачі process_entry| RAY["Ray: ray-head, ray-worker ×2"]
    RAY -->|POST /internal/effects| D
    D -->|черга, приймач ефектів, процеси| PG
    C -->|Report| D
    D -->|POST /jobs| SR["spark-runner"] --> SW["spark-worker ×2"]
    SW & D -->|Parquet, звіт| V[("том data")]
    CA["coordinator-a"] & CB["coordinator-b"] -->|оренда /roles/tariff-manager| E[("etcd")]
    CA & CB -->|"PUT /v1/tariff + покоління"| D
    C -->|Coordinator| D
```

### Спільний проєкт

Спільні лише PostgreSQL (одна база, спільна нумерація `migrations/`) і Kafka. Кожну таблицю змінює одна частина.

| Що | Хто змінює | Хто читає |
|---|---|---|
| каталог, `booking`, `level_hour`, користувачі, операції, outbox | Web | DPC читає `booking`, `level` у правилі в'їзду |
| зайнятість `garage_state`, `entry_request`, `entry`, `effect` (ЛР3) | DPC | Web обчислює `entered` з `entry` |
| `tariff`, `fence`, `tariff_history` (ЛР6) | DPC: лише власник ролі менеджера тарифу через ресурс із перевіркою покоління | Web показує тариф у каталозі й копіює його в бронювання на момент створення |

- **Web → DPC:** `relay` читає `entry.opened` з `domain-events` і надсилає `POST /v1/entries`
  (`event_id` = id операції, `booking_id`, `Idempotency-Key`). 202 - offset підтверджено; 429/5xx/мережа -
  повтор з паузою 1-8 с; інший 4xx остаточний.
- **Повтори:** той самий `event_id` DPC повертає тим самим запитом; другий в'їзд за бронюванням забороняє
  `UNIQUE (booking_id) WHERE direction = 'in'`.
- **Тариф:** ставить лише DPC (координатор-власник кожні 3 с за заповненістю, рішення B9). Web його не змінює:
  `GET /v1/garages` читає поточний `tariff`, бронювання зберігає `tariff_minor_per_hour` і `price = тариф × години`
  (перевірка - `results/dpc-lr6/booking.txt`: тариф DPC 5800 → бронювання 5800, ціна 11600 за 2 год).
- **Наскрізний приклад:** бронювання → «Open barrier» → операція `succeeded` → relay → в'їзд DPC `done` →
  бронювання `entered` у клієнті (`results/web-lr4/e2e.txt`). DPC зупинено на 20 с - relay дочекався,
  в'їзд записано один раз (`dpcdown.txt`).

## 4. Структура репозиторію

| Шлях | Призначення |
|---|---|
| `compose.yaml`, `.env.example` | спільний стенд обох частин |
| `migrations/` | спільні міграції PostgreSQL |
| `web/server/`, `web/openapi.yaml`, `web/asyncapi.yaml` | сервер Web і контракти |
| `web/client/` | клієнт React + TypeScript (поза Compose) |
| `dpc/api/`, `dpc/openapi.yaml` | сервіс DPC і контракт |
| `experiments/` | сценарії дослідів |
| `results/` | виводи перевірок і дослідів за ЛР |
| `docs/` | рішення, зміни плану, вимоги й стан пунктів |

## 5. Збирання й запуск

Потрібно: Docker Compose v2, ≥10 ГБ пам'яті для Docker (повний набір ≈3.9 ГіБ без навантаження),
`uv` для тестів і сценаріїв, Node.js 22 для клієнта. Усі команди - з кореня репозиторію.

```bash
cp .env.example .env
docker compose build app-a api coordinator-a spark-master external-sim   # по одному сервісу на образ
docker compose up -d
```

Для однієї ЛР досить її сервісів:

| ЛР | Команда |
|---|---|
| Web ЛР1-ЛР3 | `docker compose up -d nginx publisher` |
| Web ЛР4 | `docker compose up -d nginx publisher worker relay external-sim api` |
| Web ЛР5 | `docker compose up -d nginx publisher worker relay external-sim gateway-a gateway-b` |
| DPC ЛР1-ЛР2 | `docker compose up -d api` |
| DPC ЛР3 | `docker compose up -d api ray-head ray-worker` |
| DPC ЛР4 | `docker compose up -d api spark-master spark-worker-1 spark-worker-2 spark-runner`; дані - `docker compose run --rm generator` |
| DPC ЛР6 | `docker compose up -d api etcd coordinator-a coordinator-b` |
| DPC ЛР5 | `docker compose up -d api stream` (+ `broker`, `spark-master`, `spark-worker-*`); події - `docker compose run --rm --entrypoint sh generator /tools/generator/events_c09.sh` |

Код задач Ray виконують `ray-head` і `ray-worker` з образу `api`: після зміни `dpc/api/app` -
`docker compose up -d --build api ray-head ray-worker`.

Тести (проти запущеного стенда):

```bash
uv run --no-project --python 3.13 --with pytest --with httpx --with "psycopg[binary]" --with numpy --with pyarrow --with websockets pytest web/server/tests dpc/api/tests -v
```

Клієнт: `cd web/client && cp .env.example .env.local && npm install && npm run dev` → http://localhost:5173.

Адреси: Web API http://localhost:8080 (app-a :8001, app-b :8002), DPC api http://localhost:8000, Ray Dashboard :8265,
симулятор :8090, PostgreSQL :5432 (`app`/`app`), Kafka з хоста :9094, Kafka UI :8085 (профіль `observability`).
У Git Bash перед `docker compose exec` задайте `MSYS_NO_PATHCONV=1`.

## 6. Лабораторні роботи

### Web ЛР1. Контракт, модель і перша операція

| Пункт | Де реалізовано | Перевірка та свідчення |
|---|---|---|
| О1.1 Модель | розділи 2 і 9 | діаграма станів, інваріанти |
| О1.2 Схема БД | `migrations/001`-`003`, `900`, `901` | PK/FK, CHECK `free >= 0`, застосування з нуля |
| О1.3 Контракт | `web/openapi.yaml` | lint - 0 помилок (`results/web-lr1/openapi-lint.txt`) |
| О1.4 Головна операція | `web/server/app/bookings.py` | 201 + `Location`; 409 без зміни годин (`test_lr1.py`) |
| О1.5 Список із курсором | `bookings.py`, `cursor.py` | 7 бронювань по 3 - без пропусків і повторів |
| О1.6 `/health`, журнал | каркас | `results/web-lr1/log-lines.txt` |
| О1.7 Клієнт | `web/client/` | бронювання, 409 як Problem Details |
| Д1.1 Правило за часом | `web/server/app/rules.py` | минула година → 422 (`test_rules.py`) |

### Web ЛР2. Конкуренція та повторення запитів

| Пункт | Де реалізовано | Перевірка та свідчення |
|---|---|---|
| О2.1 Інваріант | `bookings.py` (`_reserve_hours`): `FOR UPDATE` годин у порядку | «Останнє місце», 10×20 запитів: захист - 0 перевищень, без захисту - 34 години понад місця |
| О2.2 Ідемпотентність | `web/server/app/idempotency.py`, `migrations/004` | повтор → той самий `id`; інше тіло → 422; два одночасні → одне бронювання |
| О2.3 Втрачена відповідь | `fault("after_commit_before_response")` | app-a без відповіді, повтор на app-b → той самий `id`, `free` змінено один раз |
| О2.4 Повтори в клієнті | `web/client/src/retry.ts` | після мережевої помилки одне бронювання |
| Д2.4 Умовна зміна | `PATCH` + `ETag`/`If-Match` | 428, 200, 412 (`test_lr2.py::test_7`) |
| Д2.5 Повторне скасування | `POST …/cancel` | 5 одночасних → `free` +1 один раз |

Блокування рядків обрано замість SERIALIZABLE, щоб не повторювати помилки 40001 під гонкою.
Докладно: [results/web-lr2/README.md](results/web-lr2/README.md).

### Web ЛР3. Вхід і доступ

| Пункт | Де реалізовано | Перевірка та свідчення |
|---|---|---|
| О3.1 Вхід | `web/server/app/auth.py`, `migrations/006` | токен з app-a діє на app-b; після виходу 401 на обох; невідомий логін і неправильний пароль - однакові |
| О3.2 Доступ до об'єктів | власник у кожному SQL; `POST /v1/levels/{id}/close` лише `staff` | чуже бронювання → 404 як неіснуюче; user → 403 |
| О3.3 Браузерні запити | CORS рівно `CLIENT_ORIGIN`, `web/tools/evil-origin/` | сторонній сайт не читає відповідь, форма → 401 |
| О3.4 Клієнт | `LoginPage.tsx`, `AccessPage.tsx` | вхід, 404 на чуже, закриття рівня персоналом |

Непрозорий токен у `Authorization` (sha256 у таблиці `session`, 8 год) замість JWT і cookie: вихід діє
одразу, CSRF неможливий. Пароль - argon2id. Докладно: [results/web-lr3/README.md](results/web-lr3/README.md).

### Web ЛР4. Довгі операції, події й зовнішня система

Шлях операції «відкрити шлагбаум»:

```mermaid
sequenceDiagram
    participant C as Клієнт
    participant A as app-a / app-b
    participant DB as PostgreSQL
    participant P as publisher
    participant K as Kafka domain-events
    participant W as worker
    participant S as external-sim /open
    participant R as relay
    participant D as DPC api
    C->>A: POST /v1/bookings/{id}/entries (Idempotency-Key)
    A->>DB: BEGIN; booking FOR UPDATE; operation pending; outbox entry.requested; COMMIT
    A-->>C: 202, Location /v1/operations/{op}, Retry-After 2
    P->>DB: SELECT ... FOR UPDATE SKIP LOCKED
    P->>K: send (acks=all, key = booking id)
    P->>DB: published_at = now(); COMMIT
    K->>W: entry.requested (група worker)
    W->>DB: operation running
    W->>S: POST /open, Idempotency-Key = op id, тайм-аут 10 с
    S-->>W: accepted / rejected (503 - повтор)
    W->>DB: BEGIN; processed_message; operation succeeded|failed; notification; outbox entry.opened; COMMIT
    W->>K: commit offset
    P->>K: entry.opened
    K->>R: entry.opened (група relay)
    R->>D: POST /v1/entries, event_id = op id, booking_id
    D-->>R: 202 (повтор - той самий запит)
    C->>A: GET /v1/operations/{op} ... succeeded
    C->>A: GET /v1/bookings/{id} -> status entered (LEFT JOIN entry DPC)
```

| Тип | Де записується | `data` |
|---|---|---|
| `booking.created` | транзакція `POST /v1/bookings` | `user_id`, `level_id`, `from_hour`, `hours` |
| `entry.requested` | транзакція `POST …/entries` | `operation_id`, `user_id`, `garage_id`, `plate` |
| `entry.opened` | транзакція результату обробника | `operation_id`, `user_id`, `garage_id`, `plate`, `opened_at`, `effect_id` |

| Пункт | Де реалізовано | Перевірка та свідчення |
|---|---|---|
| О4.1 Асинхронна операція | `web/server/app/operations.py`, `migrations/007` | 202 + `Location` + `Retry-After`; повтор ключа - та сама операція |
| О4.2 Outbox | `events.py`, `publisher.py` | події в транзакції операції, усі опубліковані |
| О4.3 Обробник | `worker.py`, `retrying.py` | `pending → running → succeeded`, ефект 1, сповіщення 1 |
| О4.4 Відмови | `fault("publisher_before_send")`, `fault("after_external_before_commit")` | після перезапуску - один ефект, одне сповіщення |
| О4.5 Клієнт | `BookingsPage.tsx` («Open barrier») | «Opened at …», бейдж Parked |
| Д4.1 CloudEvents 1.0 | `events.py`, `web/asyncapi.yaml` | конверт у Kafka UI, AsyncAPI valid |

Доставка подій - щонайменше один раз; повтори відсікає `processed_message` і ключ симулятора = id операції.
Докладно: [results/web-lr4/README.md](results/web-lr4/README.md).

### Web ЛР5. Сповіщення через WebSocket

Схема доставки:

```mermaid
flowchart LR
    C["причина: бронювання,<br>результат worker,<br>перевірка 15 хв"] --> N["add_notification:<br>notification + outbox<br>в одній транзакції"]
    N --> P["publisher"] --> K["Kafka<br>notifications<br>key = user id"]
    K -- "група gateway-a" --> GA["gateway-a :8091"]
    K -- "група gateway-b" --> GB["gateway-b :8092"]
    GA --> W1["з'єднання користувача<br>на gateway-a"]
    GB --> W2["з'єднання користувача<br>на gateway-b"]
```

| Пункт | Де реалізовано | Перевірка та свідчення |
|---|---|---|
| О5.1 Авторизоване підключення | `POST /v1/ws-tickets` (`tickets.py`, `migrations/009`); `gateway.py`: `Origin` і погашення квитка до `accept()` | повторний, прострочений, чужий Origin, без квитка → відмова (403 на рукостискання); вихід → 1008 лише для з'єднань цієї сесії (`auth.txt`) |
| О5.2 Доставка через два шлюзи | `notifications.py` (`notification.created` в outbox), `gateway.py` (група на шлюз, `user → з'єднання`) | клієнти одного користувача на :8091 і :8092 отримали ті самі `(id, position)`, інший користувач - нічого (`two.txt`) |
| О5.3 Стрічка й відновлення | `GET /v1/me/notifications?after=`, `/head`; алгоритм клієнта | сповіщення між підпискою й `head` застосовано раз; зупинка gateway-a → дочитано 3 пропущені; 50 паралельних → позиції 1..50, клієнт із розривами отримав кожне раз |
| О5.4 Клієнт сповіщень | `web/client/src/feed.ts`, `Notifications.tsx` | дзвіночок, список, тост, Live / Reconnecting…, пауза 1-30 с (рисунки `docs/img/web-lr5-*.png`) |

Квиток - 32 випадкові байти, 30 с, одноразовий (у базі sha256); з'єднання належить сесії, для якої видано
квиток. Вихід в одній транзакції видаляє сесію і пише `session.revoked`: кожен шлюз закриває з'єднання цієї
сесії кодом 1008, інші сесії користувача лишаються. Відмова до прийняття - `close(1008)` до `accept()`, що
uvicorn віддає як HTTP 403 (PC-22).

Алгоритм клієнта: квиток → WebSocket (живі кадри в буфер) → `head` → історія від `last_applied` до `head` →
буфер без уже застосованих → живі кадри; позиція з розривом → спершу історія до неї; обрив → новий квиток
з паузою, що зростає. `last_applied` - у `sessionStorage` окремо для кожного користувача. Запис, зафіксований
пізніше, не губиться: позиції видає лічильник користувача під `FOR UPDATE`, тож порядок позицій = порядок
комітів, усе до `head` уже зафіксовано, а пізніший запис отримає позицію після `head`.

Керована відмова (картка C09): `docker compose stop gateway-a` → клієнти gateway-a бачать «Reconnecting…»,
за 2.5 с через nginx підключаються до gateway-b і дочитують пропущене з історії; `docker compose start gateway-a`.
Межі: історія безстрокова, застарілого курсора немає (Д5.8 не робили); кожен шлюз читає всю тему (без реєстру
Д5.1); «Місце звільнилося» не зроблено - у системі немає підписок на рівень.
Докладно: [results/web-lr5/README.md](results/web-lr5/README.md).

### Web ЛР6. Зміна системи та поступове оновлення

Зміна картки - місця із зарядкою для електромобілів. Клієнт попередньої версії (N, тег `web-lr5`) без типу місця й
далі бронює звичайне місце; `level.spots` і `level_hour.free` лишаються звичайними місцями, місця EV - окремий пул
`level.ev_spots` / `level_hour_ev` з тим самим блокуванням годин у порядку часу.

| Крок (окремий коміт) | Що | Повернути N можна? |
|---|---|---|
| 1 expand | міграція 012: `level.ev_spots`, `level_hour_ev`, `booking.spot_type NULL` | так |
| 2 код N+1 | `spot_type` у запиті (`regular` типово, `ev` лише з прапорцем, інакше 422) і відповіді; читання `COALESCE(spot_type, 'regular')`; каталог і години - нові поля `ev_spots`, `ev_free`, `features.ev_booking` | так |
| 3 backfill | `scripts/backfill_spot_type.py`: NULL → `regular` порціями по 1000 з паузою, коли всі записувачі - N+1 | так |
| 4 constraint | 013 `DEFAULT 'regular'` + `CHECK (spot_type IS NOT NULL) NOT VALID`, 014 `VALIDATE CONSTRAINT`, 015 `CHECK (spot_type IN ('regular','ev'))` | так (перевірено) |
| 5 дані й прапорець | 905 `mall-1.ev_spots = 6`; SQL `SELECT count(*) FROM booking WHERE spot_type IS NULL` = 0 → `ev-booking` on у `web/configs/flags/flags.json` | ні: лише вперед |
| contract | нічого: старі поля не застаріли й не змінили змісту | - |

**Прапорець.** flagd (сервіс `flags`), OFREP `POST /ofrep/v1/evaluate/flags/ev-booking`, кеш у процесі 5 с;
flagd недоступний → вимкнено. Клієнт бачить прапорець у `features.ev_booking` каталогу й лише тоді показує вибір
Regular / EV charging; список бронювань має значок EV.

**Межа повернення - до кроку 5.** `APP_TAG=lr5 BUILD=0 sh web/tools/rolling-update.sh app-a app-b`: N не читає нових
колонок, а її вставка отримує `DEFAULT 'regular'`. Перевірено після кроку 4: N створює, повторює з тим самим ключем,
читає, змінює номер і скасовує (8/8 запитів клієнта N), її рядок має `regular`; потім знову N+1. Після появи
бронювань EV N бачить їх як звичайні: скасування через N повертає години в звичайний пул - дослід дав 3 звичайні
бронювання на 2 місцях і втрачене місце EV. Тому після кроку 5 зупинити нове - лише вимкнути прапорець.

**Сумісність (О6.2).** `docs/client-v1.json` - запити клієнта N у форматі `check --replay`; тест надсилає їх до N+1.

| Клієнт \ сервер | N | N+1 |
|---|---|---|
| N | так | так: нові поля пропускає, без `spot_type` - звичайне місце (`test_lr6.py::test_1`) |
| N+1 | так, без EV: немає `features`, вибору немає | так |

| Подія \ обробник | worker N | worker N+1 |
|---|---|---|
| `booking.created`, `entry.requested` v1 (без `spot_type`) | так | так: звичайне місце (`test_7[1]`, фікстура події N) |
| ті самі v2 (`schema_version: 2`, `spot_type`) | так: додані поля пропускає | так (`test_7[2]`) |

**Коректне завершення (О6.3).** SIGTERM (`app/shutdown.py`, з lifespan перед обробником uvicorn): `/ready` 503,
нові запити - 503 `shutting-down` (`Retry-After: 1`, nginx передає їх іншому екземпляру), через 1 с закривається
слухач, розпочаті запити дороблюються (`--timeout-graceful-shutdown 25`, `stop_grace_period` 30 с). Шлюз:
рукостискання - 503, з'єднання - 1012 порціями 20 % кожні 2 с. publisher, worker, relay дороблюють порцію /
повідомлення, фіксують лише зафіксоване в базі й виходять. Дослід: 6 довгих запитів на app-a в мить SIGTERM - усі
відповіли (4 × 200, 2 × 201, бронювання в базі), нові пішли на app-b, `shutdown.done` за 4.06 с; gateway-a закрив
5 з'єднань по одному кожні 2 с, 10 клієнтів дочитали 3 з 3 сповіщень без пропусків і дублів; worker дороблив
відкриття шлагбаума після SIGTERM і не прочитав його вдруге.

**Поступове оновлення (О6.4).** Під навантаженням (8 потоків: бронювання з `Idempotency-Key`, список, каталог, скасування) і з підключеним клієнтом сповіщень `rolling-update.sh` по черзі замінює app-a, app-b, gateway-a, gateway-b, worker, publisher, relay. Технічна помилка - 5xx або немає відповіді на будь-яку HTTP-спробу; 4xx окремо. N → N+1: 6056 запитів за 217.6 с, 0 технічних, 0 відмов 4xx; N+1 → N+1: 5880 за 238.2 с, 0 технічних. Клієнт сповіщень отримав 1012, перепідключився й дочитав 502 з 502 і 488 з 488 без пропусків і дублів. Перші два прогони зі `nginx -s reload` у скрипті дали 0.352 % і 0.406 % (обрив keep-alive під час reload) - звідси PC-31.

nginx: `proxy_next_upstream error timeout http_502 http_503 non_idempotent`. Повтор POST дозволено лише тому, що
головна операція має `Idempotency-Key` (повтор отримує збережений результат, нічого не бронює вдруге), PATCH -
`If-Match` (повтор після застосованої зміни - 412), скасування безпечне для повтору; 503 `shutting-down` і відмова
з'єднання означають, що запит не виконувався. Імена upstream перерозв'язуються кожні 2 с (`resolve`), тож скрипт не
робить `nginx -s reload`, який обривав keep-alive з'єднання клієнтів (PC-31).

```bash
sh web/tools/rolling-update.sh                                   # збирання, потім 7 сервісів по черзі
APP_TAG=lr5 BUILD=0 sh web/tools/rolling-update.sh app-a app-b   # повернення до N (до кроку 5)
uv run --no-project --python 3.13 --with httpx --with "psycopg[binary]" --with websockets \
    python experiments/web_lr6.py replay|nulls|flag|n-sees-ev|drain|drain-bg|rolling
```

| Пункт | Де реалізовано | Перевірка та свідчення |
|---|---|---|
| О6.1 Зміна й повернення | міграції 012-015, 905; `bookings.py`, `catalog.py`, `flags.py`; `scripts/backfill_spot_type.py`; клієнт `BookingPage.tsx` | кроки з `--list` після кожного; backfill 1417 рядків за 2 порції; прапорець off → 422, on → 201; повернення N після кроку 4 - 8/8 (`step*.txt`, `rollback-*.txt`) |
| О6.2 Сумісність | `docs/client-v1.json`, `events.py` (схема 2), `worker.py` | `test_lr6.py` 8 passed; replay на N і N+1 - 8/8 |
| О6.3 Коректне завершення | `shutdown.py`, `middleware.py`, `gateway.py` (`drain`), `broker.py`, `retrying.py` | `drain-app.txt`, `drain-gateway-worker.txt` |
| О6.4 Поступове оновлення | `web/tools/rolling-update.sh`, `nginx.conf`, `web_lr6.py rolling` | N → N+1: 6056 запитів, 217.6 с, технічних 0 %; N+1 → N+1: 5880, 238.2 с, 0 %; клієнт сповіщень - усі без пропусків і дублів (`rolling-*.txt`) |

Межі: повернення до N - лише до кроку 5; місця EV не входять у зайнятість DPC (Web не пише таблиць DPC); запит,
довший за 25 с, скасовується (транзакція відкочується). Докладно: [results/web-lr6/README.md](results/web-lr6/README.md).

### DPC ЛР1. Сервіс із чергою та модель виконання

Ресурс - зайнятість паркінгу `garage_state(spots, occupied)`, ефект - рядок `entry`.

```mermaid
flowchart LR
    B[шлагбаум / клієнт Barrier] -- "POST /v1/entries" --> A[Admission: черга повна? 429]
    A --> R[маршрут: INSERT entry_request queued, put_nowait] -- 202 + Location --> B
    R --> Q[(asyncio.Queue, QUEUE_CAPACITY)]
    Q --> W1[обробник 1] & W2[обробник ...] & W4[обробник WORKERS]
    W1 --> S[розпізнавання 100-500 мс, поза секцією]
    S --> T["транзакція: SELECT garage_state FOR UPDATE, правило, INSERT entry, UPDATE occupied, done/rejected"]
    T --> P[(PostgreSQL)]
```

| Пункт | Де реалізовано | Перевірка та свідчення |
|---|---|---|
| О1.1 Приймання | `dpc/api/app/entries.py`, `migrations/005` | 202 + `Location` до оброблення |
| О1.2 Обмежена черга | `asyncio.Queue(QUEUE_CAPACITY)`, 429 до FastAPI | 396×202, 42263×429; `/health` p95 52.6 мс |
| О1.3 Пул обробників | рівно `WORKERS` задач | `in_flight` ≤ 4 |
| О1.4 Захист ресурсу | `SELECT … FOR UPDATE` у транзакції | без захисту 27 авто на 5 місць, із захистом 5 |
| О1.5 Час і метрики | `GET /v1/entries/{id}`, `/metrics` | відповідь 28 мс проти виконання 1647 мс (p50) |
| Д1.4 Завершення | SIGTERM → 503, дренаж черги | 50 запитів дооброблено за 4.0 с, втрат 0 |

Докладно: [results/dpc-lr1/README.md](results/dpc-lr1/README.md).

### DPC ЛР2. Паралельний чисельний розрахунок

Інтеграл заповненості паркінгу `O(t)` за день (машино-години); еталон - точна первісна.

```mermaid
flowchart LR
    C[клієнт Compute / сценарій] -- "POST /v1/compute" --> R["маршрут (цикл подій): перевірка, Job, 202"]
    R -- run_in_executor --> T["потік: split [0, n) на p діапазонів, Pool(p) forkserver"]
    T -- "Task(a, b, n, lo, hi, ...)" --> P1["процес 1: [0, n/p)"] & P2["процес ..."] & Pp["процес p: [.., n)"]
    P1 & P2 & Pp -- "блоки numpy по block вузлів" --> S1[локальна сума] & S2[...] & Sp[локальна сума]
    S1 & S2 & Sp -- "p чисел" --> J["головний процес: Σ, × C·h (h/3), похибка"]
    J --> G["GET /v1/compute/{id}"]
```

| Пункт | Де реалізовано | Перевірка та свідчення |
|---|---|---|
| О2.1 Паралельне інтегрування | `dpc/api/app/integrate.py`, `compute.py` | 1, 2, 4 процеси, 3 методи, відносна похибка ≤ 1e-9 |
| О2.2 Точність | `experiments/dpc_lr2_compute.py accuracy` | E(n)/E(2n) = 16 і 4 за теорією |
| О2.3 Прискорення | `… bench`, профіль `py-spy` | S₄ 1.76; блок 10⁴ замість 10⁶ - S₄ 2.12 (обмеження - пам'ять) |
| О2.4 Спільна сума | режими `none` / `lock` / `local` | без блокування 0/5 у допуску, з ним 5/5 |

Клієнт - сторінки «Barrier» і «Compute» (`web/client/src/`). Докладно: [results/dpc-lr2/README.md](results/dpc-lr2/README.md).

### DPC ЛР3. Розподілена обробка в Ray і відновлення

Оброблення в'їзду - задача Ray; ресурс змінює лише приймач ефектів api. `EXECUTION=ray` (типово) або `local` (пул ЛР1
для порівняння); правило допуску в обох режимах - одна функція `entries.admit`.

```mermaid
flowchart LR
    Q[(черга ЛР1, 50; повна - 429)] --> W["обробник: місце диспетчера (≤ IN_FLIGHT_LIMIT 8), потім запит"]
    W -- process_entry.remote --> T["задача Ray: розпізнавання 100-500 мс"]
    T -- "POST /internal/effects, ключ event_id" --> R["приймач: effect ON CONFLICT → FOR UPDATE → правило → entry, occupied, рішення"]
    T -- "fault(after_effect_before_ack), return" --> W
```

Приймач `POST /internal/effects` (той самий Bearer-токен; лише для задач Ray, в `openapi.yaml` не описаний) приймає
`effect_key` (= `event_id`), `request_id` і поля в'їзду. Перша доставка - транзакція зі зміною ресурсу й рішенням
`accepted`/`rejected`; повтор - збережене рішення з `repeated: true` без змін. Ресурс змінює приймач, а не задача:
лише він може в одній транзакції з ключем перевірити, що ефект ще не прийнято. Повтор задачі після смерті процесу -
`max_retries=3`, ключ той самий. Обробники черги не беруть запит, поки 8 задач не завершено, тож сповільнення не
подає нових задач без меж: надлишок чекає в черзі ЛР1 і отримує 429.

| Пункт | Де реалізовано | Перевірка та свідчення |
|---|---|---|
| О3.1 Задачі Ray | `dpc/api/app/raytasks.py`, диспетчер у `entries.py` | результати за готовністю; 42 тести в режимі ray, 19 у local |
| О3.2 Обмеження задач | `IN_FLIGHT_LIMIT`, `/metrics` `in_flight` | приймач +500 мс: max `in_flight` 8, задач у Ray ≤ 8, черга 50, 99.4 % 429 |
| О3.3 Приймання ефекту | `POST /internal/effects`, `migrations/008` | повтор і 8 одночасних доставок - один ефект; відмова зберігається |
| О3.4 Відмова після ефекту | `fault("after_effect_before_ack")` у задачі | `fault.hit`, спроба 0 FAILED, 1 FINISHED; `effect` 1, `entry` 1, `invariant_ok` true |

Регрес: О1.4 у режимі ray - `invariant_ok` true; наскрізний шлях Web ЛР4 - `entered`, в'їзд 1.
Докладно: [results/dpc-lr3/README.md](results/dpc-lr3/README.md).

### DPC ЛР4. Пакетний звіт у Spark

Звіт картки: сесії, середня тривалість стоянки й виручка за паркінгами; гарячий ключ - `mall` (45 % рядків).
Стенд: `docker compose up -d api spark-master spark-worker-1 spark-worker-2 spark-runner`; дані - у томі `data`:

```bash
docker compose run --rm generator                                                 # small: 1e5 рядків, seed 909
docker compose run --rm generator --out /data/c09/big --rows 10000000 --jobs 4    # big: 1e7 рядків
```

```mermaid
flowchart LR
    A["api: POST /v1/reports/main/refresh"] -->|POST /jobs| R["spark-runner (драйвер)"]
    R --> W["spark-worker-1, -2: Parquet → join garages → groupBy garage_id"]
    R -->|Parquet + rows.json| N["/data/reports/runs/{run}"] -->|"tmp + os.replace"| P["/data/reports/current"]
    G["api: GET /v1/reports/main"] --> P
    F["api: GET .../reference (pyarrow, без Spark)"] --> P
```

| Набір | Рядків | Розмір фактів | seed | Частка `mall` |
|---|---|---|---|---|
| small | 10⁵ | 2.7 МБ | 909 | 0.4471 |
| big | 10⁷ | 252 МБ, 49 файлів | 909 | 0.4502 |

Задача `dpc/spark/jobs/report.py`: факти `history` з'єднуються з довідником `garages` і групуються за
`(garage_id, name)`; лічильники й суми - `bigint` (гроші - копійки), `avg_minutes = total_minutes / sessions`.
Еталон `dpc/api/app/reference.py` читає ті самі файли `pyarrow` порціями й додає рядки в словник цілих Python;
порівняння - за `garage_id`, цілі точно, середнє в межах 1e-9. Запуск пише новий каталог і лише потім одним
`os.replace` замінює вказівник, тому невдалий запуск не змінює опублікованого звіту. Типово довідник розсилається
(broadcast join, факти не перетасовуються); `--join shuffle` вимикає розсилання для досліду перекосу.

| Пункт | Де реалізовано | Перевірка та свідчення |
|---|---|---|
| О4.1 Дані | `dpc/tools/generator/spec.c09.json`, `columns.c09.py`, сервіс `generator` | таблиця вище; повторна генерація small - ті самі SHA-256 |
| О4.2 Звіт через API | `report.py`, `dpc/api/app/reports.py`, сторінка Report клієнта | refresh 202, повторний - 409 `report-running`; 10 рядків за 28 с |
| О4.3 Еталон | `reference.py`, `GET /v1/reports/main/reference` | small і big: 0 розбіжностей (`test_lr4.py`, `dpc_lr4_compare.py`) |
| О4.4 План і перекіс | `--join shuffle`, `--aqe`, пороги skew join, `plan-*.txt` | частина `mall` - 23 МБ із 54; AQE: стадія з'єднання 17.9 → 8.3 с, найдовша задача 13.5 → 5.0 с, звіт = еталон |
| О4.5 Втрата виконавця | `dpc_lr4.py executor` | kill `spark-worker-1` на 41-й с: 2 задачі `ExecutorLostFailure` повторено на worker-2, `done`, звіт = еталон |
| Д4.3 Атомарна публікація | `report.py` (`publish`) | запуск з неіснуючим шляхом - `failed`, `current` побайтно той самий |

Досліди О4.4-О4.5 виконувались лише з сервісами ЛР4 (PC-28). Докладно: [results/dpc-lr4/README.md](results/dpc-lr4/README.md).

### DPC ЛР5. Потокова обробка подій шлагбаумів

Потік картки: тема `barrier-events` (1 партиція, ключ `garage_id`), подія
`{event_id, garage_id, plate, direction: in|out, event_time}` (`event_time` - ISO 8601 UTC з мс і `Z`, як у
`POST /v1/entries`). Показник - окремі лічильники в'їздів і виїздів кожного паркінгу у фіксованих 5-хвилинних
вікнах від Unix epoch UTC, [початок, кінець). Допустиме запізнення (watermark) - 5 хв: контролер картки запізнюється
до 3 хв, 2 хв - запас.

```mermaid
flowchart LR
    G["generator: events_c09.sh"] -->|"/data/events/*.jsonl"| S["надсилання (dpc_lr5.py / jsonl_to_kafka.py)"]
    S -->|"barrier-events, key garage_id"| K[(Kafka)]
    K --> J["stream.py: withWatermark 5 хв → dropDuplicatesWithinWatermark(event_id) → window 5 хв × garage_id"]
    J -->|"append: фіналізовані вікна; foreachBatch upsert"| P[("panel_window (run_id, garage_id, window_start)")]
    J <-->|"offsets, commits, стан"| C[("/data/checkpoints/<run>")]
    A1["api: GET /v1/panel"] --> P
    A2["api: GET /v1/panel/batch (без Spark)"] -->|"той самий JSONL"| G
```

```bash
docker compose run --rm --entrypoint sh generator /tools/generator/events_c09.sh   # normal, duplicates, late, control
docker compose up -d api stream                                                     # запуск main: barrier-events
uv run experiments/dpc_lr5.py main         # normal.jsonl -> barrier-events, /v1/panel = /v1/panel/batch
uv run dpc/tools/jsonl_to_kafka.py normal.jsonl barrier-events --key garage_id --bootstrap localhost:9094 --pace-ms 2   # те саме засобом комплекту
```

Набори (`dpc/tools/generator/events.c09.json`, seed 1009): 4 паркінги довідника ЛР4 (`mall` 45 %, `center`,
`station`, `airport`), 60 хв від 2026-11-16T07:00Z, 200 подій/хв = 12 000 подій; `duplicates` - +610 точних
повторів (5 %), `late` - 1 222 події (10 %) затримано на 1-6 хв. Останньою йде службова подія `tick` з часом
08:10 (кінець + 10 хв). Саме вона просуває watermark до 08:05 ≥ 08:00, тож останнє вікно [07:55, 08:00)
фіналізується в наступному (порожньому) мікропакеті. `tick` проходить watermark і агрегування окремою групою
й відкидається у `foreachBatch`: фільтр одразу після `withWatermark` оптимізатор Spark 4.2 опускає нижче
`EventTimeWatermark`, і tick не просунув би watermark (`results/dpc-lr5/tick-filter-plans.txt`).

Запис - `foreachBatch`: фіналізовані вікна мікропакета (лише вони, append; кілька рядків, тому `collect()` безпечний)
пишуться однією транзакцією `INSERT … ON CONFLICT (run_id, garage_id, window_start) DO UPDATE`. Spark спершу
записує в checkpoint зміщення мікропакета (`offsets/N`), потім викликає приймач і лише після нього - `commits/N`.
Після аварії між ними перезапуск з того самого checkpoint виконує пакет N повторно з тими самими зміщеннями
й тим самим станом, тож приймач отримує ті самі вікна з тими самими значеннями й перезаписує рядки, а не
додає другі. Незалежні прогони мають власні `RUN_ID`, тему `barrier-events-<run>` і checkpoint
`/data/checkpoints/<run>`; `GET /v1/panel/batch` бере файл і watermark запуску з `panel_run`.

| Пункт | Де реалізовано | Перевірка та свідчення |
|---|---|---|
| О5.1 Сценарії й дублі | `events.c09.json`, `events_c09.sh`, `dropDuplicatesWithinWatermark` у `stream.py`; горизонт = watermark | `dpc_lr5.py dedup`: normal і duplicates (+610 повторів) на окремих темах - ті самі 48 вікон, 12 000 подій |
| О5.2 Агрегування за часом події | `dpc/spark/jobs/stream.py`, сервіс `stream`, `GET /v1/panel` | 48 вікон (12 × 4 паркінги), останнє фіналізовано подією `tick` |
| О5.3 Допустиме запізнення | `WATERMARK_MINUTES`, `TRACK_EVENTS` → `panel_event`, `dpc_lr5.py predict`, `lateness` | `late.jsonl` (1 222 запізнілих на 1-6 хв), одна партиція, пауза 20 мс; очікування до запуску: 938 і 209 відкинутих. Факт: watermark 2 хв - відкинуто 637 з 12 000 (5.31 %), затримка вікна медіана 16.5 с; 5 хв - 65 (0.54 %), 37.7 с. Подій, що запізнились менше за watermark, не відкинуто |
| О5.4 Відновлення | checkpoint `/data/checkpoints/<run>`, upsert у `foreachBatch` | `dpc_lr5.py restart`: половина подій → `docker compose kill stream` (offsets 0-27, commits 0-26) → рестарт повторив пакет 27 → 48 вікон = прогону без відмови; 16 вікон до відмови не змінились |
| О5.5 Пакетне порівняння | `dpc/api/app/panel_batch.py`, `GET /v1/panel/batch` | normal: 48 = 48 вікон, 0 розбіжностей; контрольний приклад комплекту (15 хв) - потік і функція = `expected.json` |

Тести - `dpc/api/tests/test_lr5.py` (межі вікон, контрольний приклад, дублі, фіналізація, повтор UPSERT,
`/v1/panel` = `/v1/panel/batch`). Докладно: [results/dpc-lr5/README.md](results/dpc-lr5/README.md).

### DPC ЛР6. Координація менеджера динамічного тарифу

Роль картки - менеджер динамічного тарифу; захищений запис - поточний тариф паркінгу. Два координатори
(`dpc/coordinator`, лише стандартна бібліотека) змагаються за ключ etcd `/roles/tariff-manager`; власник кожні 3 с
ставить тариф `base · (1 + occupied/spots)` (база `mall` 3000, `center` 4000 коп), округлений до 100 коп: A вгору,
B вниз. Ресурс - api DPC: приймає запис лише з поточним зареєстрованим поколінням.

```mermaid
flowchart LR
    CA["coordinator-a"] & CB["coordinator-b"] -->|"lease TTL 5 с, keepalive 1.5 с;<br>txn IF create_revision == 0 THEN PUT"| E[("etcd: /roles/tariff-manager")]
    E -->|"create_revision = покоління"| CA
    CA -->|"POST /v1/tariff/generations<br>PUT /v1/tariff/{id} {minor, owner, generation}"| R["api DPC: одна транзакція<br>fence FOR UPDATE → перевірка → tariff + tariff_history"]
    R --> PG[("tariff, fence, tariff_history")]
    W["Web: каталог, бронювання"] -->|читає| PG
```

- **Оренда й TTL.** Оренда 5 с, продовження кожні 1.5 с окремим потоком; захоплення - одна транзакція
  `IF create_revision(key) == 0 THEN PUT key=<ім'я> lease=<id>`; без ролі - watch ключа від ревізії невдалої
  транзакції. Втрата (keepalive повернув TTL 0, немає продовження весь TTL, або 409 від ресурсу) - запис припинено
  одразу, `role.lost`. SIGTERM відкликає оренду.
- **Покоління** - `create_revision` ключа ролі: ревізія etcd монотонна, на відміну від часу чи випадкового числа.
  Дані etcd у томі `etcddata`, щоб ревізії не почалися з 1 після перестворення контейнера.
- **Чому перевірка на ресурсі.** Координатор може вважати себе власником довше, ніж є (пауза процесу, збирання сміття,
  мережа): між перевіркою «я власник» і записом минає час. Тому ресурс у тій самій транзакції, що й зміна, порівнює
  покоління із зареєстрованим у `fence` (рядок на паркінг `tariff/<id>`, PC-30): рівне - прийнято; менше - 409 `stale`;
  більше - 409 `unregistered`; відхилений запис теж лишається в `tariff_history`.
- **Історія.** `GET /v1/history` - операції ресурсу; `GET /v1/history/check` одним знімком перевіряє, що немає
  прийнятого запису старого покоління після реєстрації нового і що тариф = останньому прийнятому запису.

```bash
docker compose up -d api etcd coordinator-a coordinator-b
MSYS_NO_PATHCONV=1 python dpc/tools/etcd_watch.py /roles/tariff-manager
uv run experiments/dpc_lr6.py transition   # О6.1: stop і kill власника, 5 + 5 повторень
uv run experiments/dpc_lr6.py pause        # О6.3: pause coordinator-a; sleep 9; unpause
uv run experiments/dpc_lr6.py unfenced     # без захисту: FENCING=off на dpc-race
```

| Пункт | Де реалізовано | Перевірка та свідчення |
|---|---|---|
| О6.1 Роль через оренду | `dpc/coordinator/main.py`, `etcd.py`; `GET /v1/coordinator` (`dpc/api/app/tariff.py`) | перехід ролі від старту команди до ключа з новим власником (= `role.acquired`), 5 повторень: `stop` - медіана 0.98 с (0.65-1.18), `kill` - 5.51 с (4.49-5.63, оренда спливає за TTL); реєстрація покоління - ще +2-4 мс |
| О6.2 Перевірка покоління на ресурсі | міграція 011 (`fence`, `tariff_history`), `POST /v1/tariff/generations`, `PUT /v1/tariff/{garage_id}` | тести: реєструється лише більше покоління; застаріле й незареєстроване - 409, тариф не змінено, рядки історії `stale`, `unregistered` |
| О6.3 Пауза старого власника | `GET /v1/history`, `GET /v1/history/check`, `dpc_lr6.py pause` | A (покоління 70) призупинено на 9 с → B захопив роль, зареєстрував 72; після відновлення A сам записав `role.lost (lease-expired)`, його запис 3100 з поколінням 70 відхилено `stale`; check `ok = true`. Те саме з паузою у випадковий момент (78 → 80) |
| О6.3 Без захисту | `FENCING=off` лише для `dpc-race`, `dpc_lr6.py unfenced` | A (86) записав 3900 після реєстрації 88, B - 3800; обидва прийнято, check `ok = false` (`stale-accepted`, запис 974) |

Клієнт - сторінка **Coordinator** (`?view=coordinator`): власник і покоління (опитування раз на секунду), поточні
тарифи, останні 20 операцій ресурсу з результатом і причиною, результат перевірки історії. Тести -
`dpc/api/tests/test_lr6.py`. Докладно: [results/dpc-lr6/README.md](results/dpc-lr6/README.md).

## 7. Досліди

Сценарії - з кореня: `uv run --no-project --python 3.13 --with httpx --with "psycopg[binary]" python experiments/<файл>.py`.

| Дослід | Команда | Результат |
|---|---|---|
| Останнє місце (Web О2.1) | `web_last_spot.py`; без захисту - `INVARIANT_MODE=unprotected` | `results/web-lr2/last-spot-*` |
| Втрачена відповідь (Web О2.3) | `bash experiments/web_lost_response.sh` | `results/web-lr2/lost-response.txt` |
| Ідемпотентність, скасування (Web О2.2, Д2.5) | `web_idempotency.py`, `web_cancel_twice.py` | `results/web-lr2/` |
| Вхід, доступ, CORS (Web ЛР3) | `web_lr3_checks.py` | `results/web-lr3/checks.txt` |
| Довга операція й відмови (Web ЛР4) | `web_lr4.py e2e\|publisher\|worker\|rejected\|simdown\|dpcdown` | `results/web-lr4/` |
| Квиток, два шлюзи, відновлення (Web ЛР5) | `web_lr5.py auth\|two\|window\|gateway\|parallel\|e2e\|ending` (`--with websockets`) | `results/web-lr5/` |
| Кроки зміни, повернення N, сумісність, SIGTERM, поступове оновлення (Web ЛР6) | `web_lr6.py replay\|nulls\|flag\|n-sees-ev\|drain\|drain-bg\|rolling` (`--with websockets`) | `results/web-lr6/` |
| Черга, гонка, час, зупинка (DPC ЛР1) | `dpc_lr1_overload.py`, `_race`, `_timing`, `_drain` | `results/dpc-lr1/` |
| Точність, режими, прискорення (DPC ЛР2) | `dpc_lr2_compute.py accuracy\|modes\|bench\|health` | `results/dpc-lr2/` |
| Відмова після ефекту, local проти ray, обмеження задач (DPC ЛР3) | `dpc_lr3.py fault\|compare\|inflight`; режими `EXECUTION=local\|ray`, `RECEIVER_DELAY_MS` | `results/dpc-lr3/` |
| Потік = пакет, контрольний приклад, дублі, kill/restart, запізнення 2 і 5 хв (DPC ЛР5) | `uv run experiments/dpc_lr5.py main\|control\|dedup\|restart\|predict\|lateness\|restore` (залежності в самому скрипті) | `results/dpc-lr5/` |
| Перехід ролі, пауза власника, без захисту, тариф у бронюванні (DPC ЛР6) | `uv run experiments/dpc_lr6.py transition\|pause\|unfenced\|booking\|restore` | `results/dpc-lr6/` |
| Звіт = еталон, набори, перекіс, втрата виконавця, вказівник (DPC ЛР4) | `dpc_lr4_compare.py`, `dpc_lr4.py datasets\|skew\|executor\|atomic` (`--python 3.14 --with httpx --with pyarrow`); режими `--join shuffle`, `--aqe off\|on` | `results/dpc-lr4/` |

Умови, прогноз, вимірювання й висновки кожного досліду - у `results/<ЛР>/README.md`.

## 8. Межі гарантій і керовані відмови

Відмови вмикаються файлом-прапорцем (одноразово, `FAULTS=on`); Docker перезапускає процес.

| Відмова | Увімкнення |
|---|---|
| `after_commit_before_response` (Web ЛР2) | `docker compose exec app-a touch /faults/after_commit_before_response` |
| `publisher_before_send` (Web ЛР4) | `docker compose exec publisher touch /faults/publisher_before_send` |
| `after_external_before_commit` (Web ЛР4) | `docker compose exec worker touch /faults/after_external_before_commit` |
| Зупинка шлюзу (Web ЛР5) | `docker compose stop gateway-a`, потім `docker compose start gateway-a` |
| SIGTERM під довгими запитами (Web О6.3) | `?debug_delay_ms=6000` на будь-якому маршруті (`FAULTS=on`), потім `docker compose stop app-a`; журнал - `shutdown.draining`, `shutdown.closing_listener`, `shutdown.done`; `docker compose start app-a` |
| SIGTERM з повною чергою (DPC Д1.4) | `docker compose stop api`, потім `docker compose start api` |
| Аварія потокової задачі (DPC О5.4) | `docker compose kill stream`, потім `docker compose up -d stream` (той самий checkpoint `/data/checkpoints/main`) |
| Втрата виконавця Spark (DPC О4.5) | `docker compose kill spark-worker-1` під час refresh, потім `docker compose up -d spark-worker-1`; журнал - таблиця виконавців Spark UI (:4040 або сервер історії :18080, профіль `extras`) |
| Пауза власника ролі довше TTL (DPC О6.3) | `docker compose pause coordinator-a; sleep 9; docker compose unpause coordinator-a`; журнал - `role.lost`, `tariff.write accepted false reason stale` у `docker compose logs coordinator-a`; стан відновлюється сам |
| `after_effect_before_ack` (DPC ЛР3; у задачі Ray після відповіді приймача) | `docker compose exec api touch /faults/after_effect_before_ack`; журнал - `docker compose logs ray-head ray-worker`; Ray сам повторює задачу |

Перевірка - `fault.hit` у `docker compose logs <сервіс>`; повне скидання - `docker compose down -v`.

Головні межі:
- Ключ ідемпотентності захищає лише повтор з тим самим ключем; живе 24 год.
- Перехоплений токен діє до виходу або 8 год; кількість спроб входу не обмежена.
- Поки симулятор недоступний, обробник чекає на одній події без межі спроб.
- Сповіщення наживо може прийти двічі або не прийти (розрив, зупинка шлюзу); рівно один раз - за позицією в клієнті, пропущене дочитується зі стрічки.
- Web ЛР6: повернення до версії N - лише до кроку 5 (після бронювань EV N повертає їхні години в звичайний пул); запит, довший за 25 с після SIGTERM, скасовується; місця EV не входять у зайнятість DPC.
- Черга DPC у пам'яті: аварія процесу (не SIGTERM) втрачає `queued`-запити (`lost-on-restart`).
- DPC ЛР3: один ефект на ключ перевірено для відмови процесу-виконавця Ray; відмову самого api і втрату вузла Ray не досліджували.
- DPC ЛР4: звіт = еталон на двох наборах; втрату виконавця перевірено на стадії читання; відмову драйвера (`spark-runner`) не досліджували - запуск треба повторити, `current` лишається попереднім.
- DPC ЛР5: повтор мікропакета безпечний лише для upsert за ключем вікна; checkpoint видаляти не можна (інакше потік почне з початку теми, а дублі попередніх подій вже поза горизонтом). Відмову брокера й PostgreSQL під час запису не досліджували.
- DPC ЛР6: між захопленням ролі й реєстрацією покоління (мілісекунди) старий власник ще може записати з чинним
  зареєстрованим поколінням - це не порушення; запис в обхід API перевірка не бачить; після аварії власника тариф не
  оновлюється до ~5.6 с (TTL); etcd - один вузол, його відмову не досліджували.
- Прискорення DPC виміряно у ВМ з 4 логічними CPU (2 ядра × 2 потоки).

Повний перелік - у `results/<ЛР>/README.md`.

## 9. Архітектурні рішення

| Рішення | Причина |
|---|---|
| Web і DPC - окремі API (nginx :8080 і api :8000); спільні лише PostgreSQL і Kafka | кожна частина перевіряється своїм контрактом |
| Жодна частина не пише в таблиці іншої; Web лише читає в'їзди DPC | межа відповідальності видна в SQL |
| Стан `entered` Web обчислює з таблиці в'їздів DPC, у базі бронювання лишається `confirmed` | одне джерело правди про в'їзд |
| Гроші - цілі копійки `bigint`, час - `timestamptz`, зона - `garage.tz`, ID у JSON - рядки | без похибок округлення й зсувів часу |
| Резервування годин: `SELECT ... ORDER BY hour FOR UPDATE`, потім `UPDATE ... free - 1 ... AND free > 0` | інваріант «вільних ≥ 0» без взаємоблокувань |
| Головні POST мають `Idempotency-Key`; ключ і результат фіксуються одним COMMIT | повтор після втраченої відповіді не створює дубля |
| Події йдуть через outbox у транзакції причини; обробники ідемпотентні за id повідомлення | подія не губиться й не діє двічі |
| Зв'язок Web -> DPC: relay читає `entry.opened` і викликає `POST /v1/entries` з тим самим `event_id` | Web не пише в таблиці DPC; повтор безпечний |
| Правило допуску DPC - одна функція в транзакції з `FOR UPDATE` рядка паркінгу; в режимі Ray її викликає приймач ефекту | однакова поведінка в local і ray, ефект рівно раз |
| Покоління координатора = `create_revision` ключа etcd; ресурс приймає запис лише поточного покоління | застарілий власник не перезапише тариф |
| Позиції сповіщень - лічильник під `FOR UPDATE` у транзакції сповіщення | порядок позицій = порядок комітів, клієнт дочитує історію без пропусків |
| Зміни схеми - expand -> код N+1 -> backfill -> constraint; нова поведінка за прапорцем flagd | поступове оновлення без простою, повернення до кроку 5 |
| Небезпечні режими дослідів діють лише на тестові рівень і паркінг (`race-test`, `dpc-race`) | демодані не псуються |

## 10. Внесок учасників

| Учасник | Реалізовані пункти й досліди |
|---|---|
| Дарина | Web ЛР1, ЛР3, ЛР6; DPC ЛР1, ЛР2, ЛР4; екрани клієнта |
| Вадим | Web ЛР2, ЛР4, ЛР5; DPC ЛР3, ЛР5, ЛР6; інфраструктура, зв'язок Web↔DPC |

### Використані бібліотеки

| Бібліотека | Для чого | Де |
|---|---|---|
| FastAPI, psycopg | HTTP і PostgreSQL | `web/server/`, `dpc/api/` |
| aiokafka | публікація й читання подій | `publisher.py`, `worker.py`, `relay.py`, `gateway.py` |
| websockets | клієнт-скрипт дослідів і тестів ЛР5 | `experiments/feed_client.py`, `test_lr5.py` |
| argon2-cffi | хеш пароля | `web/server/app/auth.py` |
| numpy, multiprocessing | обчислення блоками, пул процесів | `dpc/api/app/integrate.py` |
| PySpark, pyarrow | пакетний звіт; еталон і генератор Parquet | `dpc/spark/jobs/report.py`, `dpc/api/app/reference.py`, `dpc/tools/generator/` |
| React, Vite | клієнт | `web/client/` |
| flagd (OFREP) | прапорець функції `ev-booking` (Web ЛР6) | сервіс `flags`, `web/configs/flags/flags.json`, `web/server/app/flags.py` |
| py-spy, matplotlib | профіль і рисунки дослідів | `experiments/` |

Каркаси курсів: `a-kovt/web-interactions-course`, `a-kovt/distributed-parallel-computing-course` (MIT).
