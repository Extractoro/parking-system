# C09 «Паркінги»

Спільний проєкт курсів «Обмін даними у Web-застосунках» (Web) і «Розподілені та паралельні обчислення» (DPC).
Команда: Вадим Титаренко, Дарина Будник (ІТІНФ-23-2).

## Що робить система

Водій бронює місце на рівні паркінгу на кілька годин і відкриває шлагбаум за бронюванням. Частина Web приймає
бронювання (усі години або жодної, без перевищення місць), веде довгу операцію відкриття шлагбаума через зовнішній
симулятор і надсилає сповіщення через WebSocket. Частина DPC приймає в'їзди й виїзди з обмеженою чергою, виконує
їх задачами Ray, рахує виручку паралельним інтегралом, будує пакетний звіт і потокову панель у Spark та призначає
динамічний тариф через координатор з орендою в etcd. Частини пов'язані подією `entry.opened`: relay Web передає
в'їзд у DPC, а Web показує бронювання як `entered` за таблицею в'їздів DPC. Зміна ЛР6 - місця із зарядкою для
електромобілів за прапорцем.

Ролі: `user` (водій, бачить лише свої бронювання) і `staff` (закриває рівень). Гроші - цілі копійки, час -
`timestamptz` у зоні паркінгу, неповна година рахується як повна.

## Архітектура

```mermaid
flowchart LR
    C["client (React, :5173)"] -->|HTTP, Bearer| N["nginx :8080"]
    N --> A["app-a, app-b"]
    A -->|транзакція + outbox| PG[("PostgreSQL")]
    P["publisher"] -->|outbox| K[["Kafka"]]
    K -->|domain-events| W["worker"] -->|POST /open| S["external-sim"]
    K -->|entry.opened| R["relay"] -->|POST /v1/entries| D["DPC api :8000"]
    K -->|notifications| G["gateway-a, gateway-b"] -->|WebSocket| C
    D -->|process_entry| RAY["ray-head, ray-worker x2"] -->|POST /internal/effects| D
    D -->|POST /jobs| SR["spark-runner + 2 workers"]
    K -->|barrier-events| ST["stream (Spark)"] -->|panel_window| PG
    CO["coordinator-a, -b"] -->|оренда| E[("etcd")]
    CO -->|PUT /v1/tariff + покоління| D
    D --> PG
```

```mermaid
sequenceDiagram
    participant C as client
    participant W as Web (app, publisher, worker, relay, gateway)
    participant X as external-sim
    participant D as DPC api
    C->>W: POST /v1/bookings (Idempotency-Key) -> 201
    C->>W: POST /v1/bookings/{id}/entries -> 202 + Location
    W->>X: worker: POST /open (key = id операції)
    W->>D: relay: POST /v1/entries (event_id = id операції)
    D-->>D: черга -> задача Ray -> приймач: в'їзд у таблиці entry
    W-->>C: gateway: «Barrier opened»; GET /v1/bookings/{id} -> entered
```

Спільні лише PostgreSQL (одна база, спільна нумерація міграцій) і Kafka. Кожну таблицю змінює одна частина:
каталог, бронювання, операції, outbox і сповіщення - Web; зайнятість, в'їзди, ефекти, тариф і панель - DPC.
Web лише читає `entry`, DPC лише читає `booking` і `level`.

## Структура репозиторію

| Тека | Що всередині |
|---|---|
| `compose.yaml`, `compose.rollback.yaml`, `.env.example` | стенд обох частин; команди процесів версії N для повернення (ЛР6) |
| `contracts/` | `web.openapi.yaml`, `web.asyncapi.yaml`, `dpc.openapi.yaml`, `client-v1.json` (запити клієнта N) |
| `db/` | `migrations/` (001-015 схема, 9xx демодані), `migrate.sh` |
| `infra/` | `nginx/`, `kafka/`, `flags/`, `prometheus/`, `grafana/` |
| `services/common/parking_common` | спільне для Web і DPC: config, db, faults, jsonlog, problems, middleware, metrics, lifecycle, `/health` |
| `services/web/parking_web` | `api/` маршрути, `application/` операції, `domain/` правила, `repo/` SQL, `messaging/` outbox, publisher, worker, relay, `gateway/` |
| `services/dpc/parking_dpc` | `api/`, `application/`, `domain/` (правило допуску, інтеграл, покоління), `repo/`, `queue/`, `ray_tasks/`, `compute/`, `reports/`, `panel/`, `tariff/` |
| `services/coordinator`, `services/analytics`, `services/external-sim` | координатор тарифу, задачі Spark і запускач, симулятор шлагбаума |
| `client/` | клієнт React + TypeScript (поза Compose) |
| `tools/` | засоби каркасів, `check.sh`, `report/` (збирач звітів) |
| `experiments/` | `run.sh` (одна команда на дослід), сценарії для `tools/workload`, `sql/` |
| `results/` | підсумок кожного досліду: `results/<частина>-lrN/<дослід>.txt` |

Правило залежностей шарів: `domain` не залежить ні від чого, крім стандартної бібліотеки (DPC - ще numpy);
`repo` - лише від psycopg і `parking_common`; `api` не звертається до `repo`; `api` імпортують лише `main.py` і
`gateway/app.py`. Правило перевіряє `services/*/tests/test_layers.py`.

## Запуск

Потрібно: Docker Compose v2 і 10 ГБ пам'яті для Docker (повний набір займає близько 4 ГіБ), `uv` з Python 3.14
(`uv python install 3.14`) для тестів і засобів, Node.js 22 для клієнта і `tools/ws-fleet.mjs`.

```bash
cp .env.example .env
docker compose up -d --build          # образи збираються з кореня; migrate застосовує міграції сам
docker compose run --rm generator     # дані DPC ЛР4 у томі: small, 10⁵ рядків (потрібні тестам ЛР4)
docker compose run --rm generator --out /data/c09/big --rows 10000000 --jobs 4   # big, 10⁷ (досліди ЛР4, 1 хв)
docker compose run --rm --entrypoint sh generator /tools/generator/events_c09.sh  # події DPC ЛР5 (досліди ЛР5)
```

У Git Bash на Windows шляхи `/data/...` в аргументах треба захистити від перетворення: `MSYS_NO_PATHCONV=1 docker compose ...`.

Міграції окремо: `docker compose run --rm migrate` (до версії: `MIGRATE_TO=011 docker compose run --rm migrate`).
Клієнт: `cd client && cp .env.example .env.local && npm install && npm run dev` -> http://localhost:5173.
Демо-входи: `user1` / `user1-pass`, `user2` / `user2-pass` (user), `staff1` / `staff1-pass` (staff).
Адреси: Web http://localhost:8080 (app-a :8001, app-b :8002, шлюзи :8091, :8092), DPC http://localhost:8000,
Ray Dashboard :8265, симулятор :8090, Spark history :18080 (`docker compose --profile extras up -d spark-history`).

```bash
tools/check.sh                        # тести й швидкі досліди всіх ЛР: «пункт - ok/fail» (15 хв)
tools/check.sh web-lr4                # одна ЛР
uv run --only-group test pytest services/web/tests services/dpc/tests
experiments/run.sh list               # усі досліди; experiments/run.sh <дослід> пише results/<ЛР>/<дослід>.txt
```

## Web

### ЛР1. Контракт, модель і перша операція

Бронювання займає всі години інтервалу на рівні або жодної в одній транзакції; 201 відповідає після COMMIT.
Список власних бронювань іде за непрозорим курсором `(created_at, id)`. Правило часу (минула година - 422) і
правило інтервалу в'їзду - чисті функції `domain/rules.py`.

| Пункт | Де | Команда | Результат |
|---|---|---|---|
| О1.1-О1.3 модель, схема, контракт | `db/migrations/001-003`, `contracts/web.openapi.yaml` | `npx @redocly/cli lint contracts/web.openapi.yaml` | valid, 0 помилок |
| О1.4 головна операція | `application/bookings.py`, `repo/bookings.py` | `experiments/run.sh web-lr1` | normal 201, неіснуючий рівень 404, `hours: 0` 422 |
| О1.5 список за курсором | `domain/cursor.py` | те саме | 31 сторінка по 2 без повторів, зіпсований курсор 400 |
| О1.6 `/health`, журнал | `parking_common` | те саме | X-Request-ID повернено на app-a, app-b, nginx |

### ЛР2. Конкуренція та повторення запитів

Години рядками `level_hour` блокуються `SELECT ... ORDER BY hour FOR UPDATE` в одному порядку, тож перетинні
бронювання не перевищують місць і не блокують одне одного навхрест. Ключ ідемпотентності і результат
фіксуються одним COMMIT; стан «в обробці» - advisory lock транзакції.

| Пункт | Де | Команда | Результат |
|---|---|---|---|
| О2.1 інваріант | `application/bookings.py` (`_reserve_hours`) | `experiments/run.sh web-lr2-last-spot` | 10 раундів по 20 одночасних: protected 0 з 34 годин понад місця, `INVARIANT_MODE=unprotected` 38 з 38, до 12 бронювань на 1 місце |
| О2.1 нові години | те саме | `web-lr2-last-spot-new-hours` | 0 порушень в обох режимах: вставка нових рядків годин чекає на унікальному індексі |
| О2.2 ідемпотентність | `application/idempotency.py` | `web-lr2-idempotency`, `web-lr2-concurrent` | повтор на app-b - той самий id, `Idempotent-Replayed`; інше тіло 422, без ключа 400; 5 одночасних з одним ключем - 1×201, 4×409 in-progress |
| О2.3 втрачена відповідь | `fault("after_commit_before_response")` | `web-lr2-lost-response` | app-a без відповіді, повтор на app-b 201 replayed, години зайнято один раз |
| Д2.4, Д2.5 версія, скасування | `PATCH` + `If-Match`, `POST .../cancel` | `web-lr2-idempotency`, `web-lr2-concurrent` | 428, 200, 412 з поточним ETag; 5 одночасних скасувань - години звільнено один раз |

### ЛР3. Вхід і доступ

Вхід видає непрозорий токен (у базі лише sha256), пароль - argon2id. Власник - частина кожного SQL, тож чуже
бронювання відповідає тим самим 404, що й неіснуюче. CORS дозволяє рівно `CLIENT_ORIGIN`.

| Пункт | Де | Команда | Результат |
|---|---|---|---|
| О3.1 вхід | `application/auth.py`, `api/deps.py` | `experiments/run.sh web-lr3` | токен з app-a діє на app-b; після виходу 401 `invalid_token` на обох |
| О3.2 доступ | `repo/bookings.py`, `api/catalog.py` | те саме | чуже = відсутнє (404); закриття рівня: user 403, staff 200 двічі |
| О3.3 браузерні запити | CORS у `main.py`, `tools/evil-origin` | те саме | preflight з :5173 - 200, з :8082 - 400 без `allow-origin`; браузер блокує (`docs/img/web-lr3-cors.png`) |

### ЛР4. Довгі операції, події й зовнішня система

`POST /v1/bookings/{id}/entries` записує операцію й подію в outbox однією транзакцією і відповідає 202 з
`Location` і `Retry-After`. Publisher надсилає outbox у Kafka, worker викликає симулятор з ключем операції,
relay передає відкритий шлагбаум у DPC. Обробники ідемпотентні за id події.

| Пункт | Де | Команда | Результат |
|---|---|---|---|
| О4.1-О4.3 операція, outbox, обробник | `application/operations.py`, `messaging/` | `experiments/run.sh web-lr4` | 202 -> `succeeded` -> `entered`; 1 ефект симулятора на ключ; повтор ключа - та сама операція |
| О4.4 відмови | `fault("publisher_before_send")`, `fault("after_external_before_commit")` | `web-lr4-publisher`, `web-lr4-worker` | після перезапуску операція завершується, ефектів по одному на ключ, дублів 0 |
| О4.4 зовнішня система | `messaging/worker.py`, `messaging/relay.py` | `web-lr4-rejected`, `-simdown`, `-dpcdown` | відмова -> `failed`, 0 ефектів; симулятор 20 с недоступний - 6 повторів worker; DPC зупинено - 4 повтори relay, в'їзд один |
| Д4.1 CloudEvents | `domain/events.py`, `contracts/web.asyncapi.yaml` | `npx @asyncapi/cli validate contracts/web.asyncapi.yaml` | valid |

### ЛР5. Сповіщення через WebSocket

Сповіщення пишеться в транзакції причини з позицією від лічильника під `FOR UPDATE` і йде в outbox; обидва
шлюзи читають тему й надсилають кадри своїм з'єднанням. Клієнт буферизує живі кадри, читає `head`, дочитує
історію за позицією й пропускає вже застосоване.

| Пункт | Де | Команда | Результат |
|---|---|---|---|
| О5.1 квиток | `application/tickets.py`, `gateway/app.py` | `experiments/run.sh web-lr5-fleet` | чужий Origin - 0 з 4 з'єднань |
| О5.2 два шлюзи | `gateway/app.py` | те саме, `web-lr5-idle` | 20 з'єднань пережили перезапуск свого шлюзу; 4 тихі з'єднання прожили 80 с |
| О5.3 стрічка й відновлення | `application/notifications.py`, `experiments/web/feed_client.py` | `web-lr5-feed` | 50 одночасних сповіщень, gateway-a зупинено на 10 с: обидва клієнти застосували позиції 1..1152 рівно раз |
| О5.3 «закінчується за 15 хв» | `messaging/worker.py` | `web-lr5-ending` | два раунди перевірки додали сповіщення один раз |

### ЛР6. Зміна системи та поступове оновлення

Місця EV додано кроками expand -> код N+1 -> backfill -> обмеження -> дані й прапорець `ev-booking` (flagd).
Версія N (тег `web-lr5`) працює на новій схемі до кроку 5; після появи EV-бронювань повертатися не можна,
лише вимкнути прапорець. SIGTERM: `/ready` 503, нові запити 503, розпочаті доробляються.

| Пункт | Де | Команда | Результат |
|---|---|---|---|
| О6.1 кроки зміни | `db/migrations/012-015, 905`, `tools/backfill_spot_type.py` | `experiments/run.sh web-lr6-steps` (окрема чиста база) | N на схемі 011 + expand 012: 30 бронювань без `spot_type`; N+1: `regular`, EV при вимкненому прапорці 422; backfill 3 порції по 10, NULL 0; 013-015: обидва обмеження valid; 905 + прапорець: EV 201 |
| О6.1 повернення до N | `compose.rollback.yaml`, `tools/rolling-update.sh` | `web-lr6-rolling` | 7 сервісів N+1 -> N -> N+1 під навантаженням 8 користувачів/с: 1028 і 1044 спроби, технічних помилок 0 |
| О6.1 прапорець | `application/flags.py`, `infra/flags/flags.json` | `web-lr6-flag` | вимкнено - EV 422, увімкнено - 201 |
| О6.2 сумісність | `contracts/client-v1.json`, `domain/events.py` (схема 2) | `web-lr6-compat` | клієнт N на сервері N+1 і події схеми 1: тести пройшли |
| О6.3 завершення | `shutdown.py`, `middleware.py` | `web-lr6-drain` | 6 довгих запитів у мить SIGTERM: 6×200, `in_flight 6 -> 0` |

## DPC

### ЛР1. Сервіс із чергою та модель виконання

`POST /v1/entries` зберігає запит і ставить його в `asyncio.Queue(QUEUE_CAPACITY)`; повна черга відповідає 429
ще до маршрутизації FastAPI. Правило допуску (`domain/admission.py`) і зміна зайнятості виконуються в
транзакції з `FOR UPDATE` рядка паркінгу.

| Пункт | Де | Команда | Результат |
|---|---|---|---|
| О1.2 обмежена черга | `queue/admission.py` | `experiments/run.sh dpc-lr1-overload` | 6000 запитів від 60 відправників (`tools/load.py` у мережі Compose, сервіс `load` з `cpus: 1`; увесь стенд піднято, потік ЛР5 працює), 3 прогони: 65-195×202, решта 429; `/health` одночасно по 1500 запитів, усі 200, p95 8, 8 і 26 мс. Під конкуренцією за CPU `api` має `cpu_shares: 2048`, Spark і Ray - 256 (без цього p95 109 мс) |
| О1.4 захист ресурсу | `application/entries.py` (`admit`) | `dpc-lr1-race` | 200 в'їздів/виїздів 40 авто на 5 місць: `RESOURCE_MODE=unsafe` - `occupied` 5, усередині 14, `invariant_ok: false`; `locked` - 5 / 5, `true` |
| О1.5 час і метрики | `queue/state.py`, `GET /metrics` | `dpc-lr1-timing` | `EXECUTION=local`, 4 обробники, 20 авто одночасно: очікування в черзі p50 977 мс, оброблення 347 мс, повне виконання p50 1325 мс, p95 1771 мс |
| Д1.4 завершення | `queue/lifecycle.py` | `dpc-lr1-drain` | SIGTERM з повною чергою: `api.draining queued 50`, `api.drained count 58` за кілька секунд, кожен прийнятий запит дійшов до кінцевого стану |

### ЛР2. Паралельний чисельний розрахунок

Інтеграл заповненості `O(t)` на робочому дні рахується блоками numpy у `p` процесах (`domain/integral.py`,
пул `compute/pool.py`); еталон - первісна в точних дробах. Режими спільної суми: `none`, `lock`, `local`.

| Пункт | Де | Команда | Результат |
|---|---|---|---|
| О2.1, О2.2 інтеграл, точність | `domain/integral.py` | `experiments/run.sh dpc-lr2-accuracy` | [0; 14]: E(n)/E(2n) = 16 для всіх трьох методів; [0; 10]: 4 (midpoint, trapezoid) і 16 (simpson), як за теорією (`results/dpc-lr2/accuracy.png`) |
| О2.3 прискорення | `compute/pool.py`, `tools/bench_table.py` | `dpc-lr2-bench`, `dpc-lr2-bench-block` | n = 6·10⁸, медіани 5 запусків на 4 CPU Docker: блок 10⁶ T₁ 5.99 с, S₂ 1.59, S₄ 1.80; блок 10⁴ T₁ 1.86 с, S₂ 1.92, S₄ 2.22 (`speedup.png`) |
| О2.3 профіль | py-spy | `dpc-lr2-profile` | 6 розрахунків p = 4: 96.3 % вибірок процесів частин - у `block_sum`, numpy над блоком 10⁶ (8 МБ, більше за кеш); звідси гіпотеза й зміна одного параметра `block` 10⁶ -> 10⁴ (рядок вище, `profile-p4.svg`) |
| О2.4 спільна сума | `compute/pool.py` (`part_sum`) | `dpc-lr2-modes` | p = 4, 5 запусків: `none` 0 з 5 у допуску 1e-9 (значення 537-586 замість 604.8, втрачені оновлення), `lock` і `local` 5 з 5 |
| `/health` під розрахунком | `queue/`, пул у потоці | `dpc-lr2-health` | 6000 запитів під 10 розрахунками p = 4: p95 9 мс, усі 200 |

Рисунки: `results/dpc-lr2/speedup.png`, `accuracy.png` (`experiments/run.sh dpc-lr2-plots`).

### ЛР3. Розподілена обробка в Ray і відновлення

Обробник черги подає задачу `ray_tasks/entry.py` (не більше `IN_FLIGHT_LIMIT` = 8 незавершених). Задача
розпізнає номер і надсилає ефект приймачу `POST /internal/effects`; приймач у транзакції вставляє ключ ефекту
(`ON CONFLICT DO NOTHING`) і застосовує те саме правило, що й у ЛР1.

| Пункт | Де | Команда | Результат |
|---|---|---|---|
| О3.1, О3.3 задачі й приймач | `queue/dispatcher.py`, `application/entries.py` | `experiments/run.sh dpc-lr3-compare` | 200 в'їздів/виїздів на 5 місць: local і ray - `invariant_ok: true`, 5 / 5; повне виконання p50 2218 і 5700 мс (Ray додає подання задачі й приймач) |
| О3.2 обмеження задач | `queue/dispatcher.py` | `dpc-lr3-inflight` | 20000 запитів від 60 відправників: `in_flight_max` 8 і без затримки приймача, і з затримкою 500 мс; решта чекає в черзі (429) |
| О3.4 відмова після ефекту | `fault("after_effect_before_ack")` | `dpc-lr3-fault` | порожній паркінг і повний: спроба 0 `WORKER_DIED`, повтор, `effect.repeated`; ефект один, `invariant_ok: true` (1/1 і 5/5) |

### ЛР4. Пакетний звіт у Spark

Генератор каркаса пише Parquet (`small` 10⁵, `big` 10⁷ рядків); `report.py` рахує сесії, хвилини й виручку за
паркінгом і публікує запуск заміною вказівника. Еталон без Spark (`reports/reference.py`, pyarrow) читає той
самий набір.

| Пункт | Де | Команда | Результат |
|---|---|---|---|
| О4.1-О4.3 дані, звіт, еталон | `services/analytics/jobs/report.py`, `reports/` | `experiments/run.sh dpc-lr4-report` | small (10⁵) і big (10⁷): refresh -> вказівник на новий запуск; звіт = еталон (лічильники й суми точно, середні до 1e-9) |
| О4.4 план і перекіс | `--join shuffle`, `--aqe`, `tools/spark_stages.py` | `dpc-lr4-skew` | `--join shuffle` на 10⁷ рядків: без AQE 200 задач, max/median 196; AQE skew join - 13 задач, max/median 2.7 |
| О4.5 втрата виконавця | `docker compose kill spark-worker-1` | `dpc-lr4-executor` | `spark-worker-1` знищено на 15-й с: запуск завершився на одному виконавці, звіт = еталон |

### ЛР5. Потокова обробка подій шлагбаумів

`stream.py` агрегує в'їзди й виїзди у вікна 5 хв за часом події з watermark і відкиданням дублів, пише фіналізовані
вікна upsert-ом у `foreachBatch` мікропакетами раз на 5 с на одному ядрі Spark (`STREAM_TRIGGER_SECONDS`). `GET /v1/panel/batch` рахує ті самі вікна без Spark (`domain/panel.py`).

| Пункт | Де | Команда | Результат |
|---|---|---|---|
| О5.1, О5.5 дублі, панель = пакет | `stream.py`, `domain/panel.py` | `experiments/run.sh dpc-lr5-main`, `dpc-lr5-dedup` | 12000 подій normal і 12610 з дублями: панель = пакетний розрахунок (48 вікон), панелі обох наборів однакові |
| контрольний приклад каркаса | `tools/generator/control` | `dpc-lr5-control` | контрольний приклад (вікна 15 хв): 4 вікна = `expected.json` каркаса і = пакетний розрахунок |
| О5.3 запізнення | `STREAM_WATERMARK_MINUTES` | `dpc-lr5-lateness` | watermark 2 хв: потік врахував 11982 з 12000 (відкинуто 18); 5 хв: 12000; пакетний розрахунок - 12000 в обох; затримка результату від першої події після кінця вікна - медіана 14.1 і 18.3 с. Година часу подій відтворюється за хвилину, тож мікропакет охоплює хвилини часу подій, і запізніла подія в одному мікропакеті з новішими ще не відкидається: кількість відкинутих залежить від тривалості мікропакета |
| О5.4 відновлення | checkpoint, upsert | `dpc-lr5-restart` | половина подій, `docker compose kill stream`, запуск з тим самим checkpoint, решта: панель = пакетний розрахунок |

### ЛР6. Координація менеджера динамічного тарифу

Координатори змагаються за ключ `/roles/tariff-manager` з орендою 5 с; покоління - `create_revision` ключа.
Ресурс тарифу в одній транзакції з `FOR UPDATE` рядка `fence` приймає запис лише поточного зареєстрованого
покоління (`domain/generation.py`).

| Пункт | Де | Команда | Результат |
|---|---|---|---|
| О6.1 роль через оренду | `services/coordinator`, `GET /v1/coordinator` | `experiments/run.sh dpc-lr6-transition` | `stop` власника: новий власник за 3.1 с (без власника 0.13 с, оренду відкликано); `kill`: за 6.9 с (сплив оренди 5 с) |
| О6.2, О6.3 покоління, пауза | `tariff/service.py` | `dpc-lr6-pause` | пауза власника 9 с: роль перейшла, пізній запис старого власника - 409 `stale`; `/v1/history/check` ok |
| О6.3 без захисту | `FENCING=off` лише для `dpc-race` | `dpc-lr6-unfenced` | `FENCING=off` лише для `dpc-race`: застарілий запис прийнято, `/v1/history/check` знаходить порушення (ok = false) |

### Спільний сценарій

`experiments/run.sh joint-e2e` (той самий сценарій - розділ `scenario` у `checks.yaml`): бронювання ->
відкриття шлагбаума -> у DPC рівно один запит із `event_id` = id операції -> `invariant_ok` -> `entered`;
повтор ключа дає ту саму операцію.

## Керовані відмови

Усі - через `fault("<місце>")` з `FAULTS=on`: файл `/faults/<місце>` у спільному томі, процес видаляє файл,
пише `fault.hit` і завершується; Docker його перезапускає.

| Відмова | Місце | Увімкнення | Рядок журналу | Відновлення |
|---|---|---|---|---|
| `after_commit_before_response` | `application/idempotency.py`, після COMMIT | `docker compose exec app-a touch /faults/after_commit_before_response` | `fault.hit`, `app.started` | повтор із тим самим ключем повертає збережений 201 |
| `publisher_before_send` | `messaging/publisher.py`, порцію вибрано, нічого не надіслано | `docker compose exec publisher touch /faults/publisher_before_send` | `fault.hit`, далі `outbox.published` | порцію надіслано після перезапуску з тими самими id |
| `after_external_before_commit` | `messaging/worker.py`, симулятор відповів, результат не зафіксовано | `docker compose exec worker touch /faults/after_external_before_commit` | `fault.hit`, `worker.done` | симулятор повертає результат за ключем, ефект один |
| `after_effect_before_ack` | `ray_tasks/entry.py`, приймач відповів, задачу не підтверджено | `docker compose exec api touch /faults/after_effect_before_ack` | `fault.hit` (ray-head або ray-worker), `effect.repeated` | Ray повторює задачу, приймач повертає збережене рішення |
| SIGTERM із довгими запитами | `shutdown.py` | `?debug_delay_ms=6000`, `docker compose stop app-a` | `shutdown.draining`, `shutdown.done` | розпочаті запити доробляються, нові йдуть на app-b |
| SIGTERM із повною чергою | `queue/lifecycle.py` | `docker compose stop api` | `api.draining`, `api.drained` | прийняті запити доводяться до кінцевого стану |
| аварія потокової задачі | checkpoint `/data/checkpoints/<run>` | `docker compose kill stream` | - | `docker compose up -d stream` продовжує з checkpoint |
| пауза власника ролі | оренда etcd 5 с | `docker compose pause coordinator-a` на 9 с | `role.lost`, `tariff.write ... reason stale` | роль переходить до іншого координатора |
| тайм-аут запису тарифу | `statement_timeout` 5 с, `tariff/service.py` | рядок `fence` утримується довше 5 с (`test_lr6.py`) | `tariff.timeout`, у координатора `tariff.retry` | 503 `tariff-busy` з `Retry-After: 1`, нічого не записано; координатор повторює той самий запис із тим самим поколінням |

## Що взято з каркасів

Каркаси: `a-kovt/web-interactions-course`, `a-kovt/distributed-parallel-computing-course` (MIT, `LICENSE`).

| Модуль або засіб | Звідки | Що змінено |
|---|---|---|
| `parking_common`: db, faults, jsonlog, problems, middleware, metrics, lifecycle, `/health` | `app/` обох каркасів | дві копії зведено в одну; код помилки валідації і тайм-аут запиту - параметри частини; middleware з хуками; метрики двох видів в одному модулі |
| `messaging/broker.py`, `background.py`, `retrying.py`, `shutdown.py` | Web `app/` | без змін логіки, перенесено в шари |
| `gateway/app.py`, `messaging/publisher.py`, `worker.py` | заглушки Web | реалізовано ЛР4-ЛР6 |
| `services/coordinator` (оренда etcd) | DPC `coordinator/` | роль менеджера тарифу, покоління, запис із fencing |
| `services/analytics` (`runner.py`, `report.py`, `stream.py`) | DPC `spark/` | звіт C09 і потокова панель |
| `services/external-sim` | Web `tools/` | без змін |
| `db/migrate.sh`, `infra/nginx`, `infra/kafka/topics.sh`, `infra/flags` | обидва каркаси | nginx: два екземпляри, canary, повтор лише безпечних запитів, перерезолв імен |
| `tools/workload`, `load.py`, `generator/`, `jsonl_to_kafka.py`, `bench_table.py`, `spark_stages.py`, `etcd_watch.py` | DPC `tools/` | описи C09 для генератора (`*.c09.*`) |
| `tools/ws-fleet.mjs`, `rolling-update.sh`, `evil-origin/` | Web `tools/` | без змін |

Що лишилося власним:

| Файл | Чому немає засобу каркаса |
|---|---|
| `experiments/web/feed_client.py`, `lr5_feed.py` | `ws-fleet` лише відкриває з'єднання; алгоритм О5.3 (буфер, head, історія, пропуск застосованого) потребує клієнта стрічки |
| `experiments/report.py` | форматує JSON відповідей API в рядки результату, нічого не надсилає |
| `experiments/dpc/lr2_plots.py` | рисунки прискорення й точності для звіту з `results/dpc-lr2/*.json` |
| `experiments/sql/invariant_day.sql` | підсумкова перевірка О2.1 «бронювань у годину не більше місць», якої немає в API |
| `experiments/sql/dpc_race.sql`, `dpc_race_tariff.sql` | тестовий паркінг `dpc-race`: жоден API не обнуляє зайнятість (режим unsafe О1.4 ламає її навмисно) і не створює тариф для О6.3 без захисту |
| `experiments/web/steps.compose.yaml` | окрема чиста база для кроків зміни ЛР6 |

## Архітектурні рішення

| Рішення | Причина |
|---|---|
| Web і DPC - окремі API; спільні лише PostgreSQL і Kafka | кожна частина перевіряється своїм контрактом |
| Жодна частина не пише в таблиці іншої; `entered` Web обчислює з `entry` DPC | одне джерело правди про в'їзд |
| Шари `api` -> `application` -> `repo`/`domain`, спільний пакет `parking_common` | правила тестуються без бази, одна реалізація інфраструктури |
| Години блокуються `FOR UPDATE` в порядку годин, зміна умовна `free > 0` | інваріант без взаємоблокувань |
| Ключ ідемпотентності і результат - один COMMIT, стан «в обробці» - advisory lock | повтор після втраченої відповіді не створює дубля |
| Події через outbox у транзакції причини, обробники ідемпотентні за id | подія не губиться і не діє двічі |
| Web -> DPC: relay з `event_id` = id операції | Web не пише в таблиці DPC, повтор безпечний |
| Правило допуску DPC - одна функція в транзакції; у режимі Ray її викликає приймач ефекту | однакова поведінка local і ray, ефект рівно раз |
| Позиції сповіщень - лічильник під `FOR UPDATE` | порядок позицій = порядок комітів |
| Покоління = `create_revision` ключа etcd, перевірка на ресурсі | застарілий власник не перезапише тариф |
| Зміна схеми кроками за прапорцем; повернення до N лише до кроку 5 | оновлення без простою |
| Небезпечні режими дослідів лише для `race-test` і `dpc-race` | демодані не псуються |

## Внесок учасників

| Учасник | ЛР і досліди | Також |
|---|---|---|
| Дарина Будник | Web ЛР1, ЛР3, ЛР6; DPC ЛР1, ЛР2, ЛР4 | екрани клієнта всіх ЛР |
| Вадим Титаренко | Web ЛР2, ЛР4, ЛР5; DPC ЛР3, ЛР5, ЛР6 | стенд і міграції, Kafka, зв'язок Web -> DPC, спільний пакет і шари, `experiments/run.sh`, `tools/check.sh`, README |
