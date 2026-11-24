# Стан проєкту C09 «Паркінги»

## Етап 12 - Web ЛР6: **виконано** (2026-11-24, відповідальна Дарина)

Пункти: О6.1, О6.3 (ядро), О6.2, О6.4. `checks.yaml` → `web.items += О6.2, О6.4`. Міграції 012-015 (expand,
NOT NULL NOT VALID + DEFAULT, VALIDATE, IN), 905 (`mall-1.ev_spots = 6`); прапорець `ev-booking` увімкнено в
`web/configs/flags/flags.json`. Образ `project-web:dev` перезібрано; версія N - `project-web:lr5` з тегу `web-lr5`.
nginx: `resolve` замість reload, `non_idempotent`; команда шлюзів + `--timeout-graceful-shutdown 25`.

| Перевірка | Результат |
|---|---|
| `pytest web/server/tests` | 67 passed (+8 ЛР6: replay клієнта N, нові поля, пул EV за прапорцем, 422 невідомого типу, 409 без місць EV, схема 2 у outbox, подія схеми 1 і 2 через worker). З повним набором разом із сервісом `stream` DPC (брокер ~170 % CPU, затримка публікації до 24 с) - 1-2 нестабільні тести часу, щоразу інші; окремо проходять |
| `pytest dpc/api/tests` (регрес) | 61 passed, 2 skipped |
| `npx @redocly/cli lint web/openapi.yaml`; `asyncapi validate`; `docker compose config --quiet`; `tsc -b`, `eslint` | valid, 12 давніх попереджень; valid; CONFIG_OK; без помилок |
| О6.1 кроки (`step0`-`step5`) | `--list` після кожного кроку; backfill 1417 рядків за 2 порції (1.1 с); SQL «немає NULL» = 0 → прапорець; off → 422, on → 201 EV, 409 другий EV, регулярне без `spot_type` 201 |
| Повернення до N після кроку 4 | клієнт N на N 8/8, рядок N `spot_type = regular`; потім N+1 8/8 |
| N після бронювань EV (`n-sees-ev`) | скасування EV через N → `level_hour` free 2 замість 1, `level_hour_ev` 0 замість 1; 3 звичайні на 2 місцях |
| О6.2 | replay клієнта N на N+1 8/8; подія схеми 1 з фікстури → worker N+1 `succeeded` |
| О6.3 (`drain`, `drain-bg`) | 6 розпочатих на app-a відповіли після SIGTERM, нові → app-b, `shutdown.done` 4.06 с; gateway-a 5 × 1012 по одному на 2 с, 10 клієнтів 3/3; worker дороблює й фіксує; relay не фіксує зсув під час очікування |
| О6.4 (`rolling`, 7 сервісів) | N → N+1: 6056 запитів / 217.6 с, 0 технічних; N+1 → N+1: 5880 / 238.2 с, 0; клієнт сповіщень 502/502 і 488/488; зі `nginx -s reload` - 0.352 % і 0.406 % |

Plan Change: PC-31 (nginx `resolve`, без reload), PC-32 (`DEFAULT 'regular'` у 013 для межі повернення), PC-33
(обробник SIGTERM з lifespan, той самий запуск N і N+1), PC-34 (номери міграцій, `features.ev_booking`, досліди -
`web_lr6.py`, два прогони О6.4). Нові рішення M42-M49. Не зроблено: Д6.1-Д6.4 (не вибрані); зайнятість DPC не
враховує місць EV (таблиці DPC).

## Етап 11 - DPC ЛР6: **виконано** (2026-11-19, відповідальний Вадим)

Пункти: О6.1, О6.2 (ядро), О6.3. `checks.yaml` → `dpc.items += О6.3`, `dpc.coordinators`, `lease_ttl_s: 5`, `dpc.history`.
Міграція 011 (`tariff.generation/owner`, `fence`, `tariff_history`); сервіси `etcd` (новий том `etcddata`),
`coordinator-a`, `coordinator-b`; образи `project-dpc-api`, `project-dpc-coordinator` перезібрано. Клієнт - сторінка
Coordinator.

| Перевірка | Результат |
|---|---|
| `pytest dpc/api/tests` (координатори працюють) | 61 passed, 2 skipped (+6 ЛР6: реєстрація лише більшого покоління, `stale`/`unregistered` → 409, check на підготовлених даних, власник ролі, 401) |
| `pytest web/server/tests` (регрес, тариф змінюється кожні 3 с) | 59 passed |
| Наскрізний шлях Web ЛР4 (`web_lr4.py e2e`) | `succeeded` → `entered`, DPC `done` |
| `npx @redocly/cli lint dpc/openapi.yaml`; `docker compose config --quiet`; `tsc -b`, `eslint` | valid, 5 давніх попереджень; CONFIG_OK; без помилок |
| О6.1 (`dpc_lr6.py transition`, 5 + 5) | від команди до ключа з новим власником: `stop` медіана 0.98 с (0.65-1.18), `kill` 5.51 с (4.49-5.63); реєстрація +2-4 мс |
| О6.3 (`pause`, `pause --gap-ms 0`) | B захопив роль (72 / 80), запис A зі старим поколінням (70 / 78) відхилено `stale`, A сам записав `role.lost (lease-expired)`, check ok |
| Без захисту (`unfenced`) | `FENCING=off` на `dpc-race`: A 3900 (86) після реєстрації 88, B 3800; check ok = false; потім FENCING=on |
| Тариф у бронюванні (`booking`) | DPC 5800 → каталог Web 5800 → бронювання 5800, ціна 11600 за 2 год |

Plan Change: PC-30 (fence на паркінг і `garage_id` у реєстрації; реєстрації в історії; сид 905 не створено - тариф
`dpc-race` створює дослід; том etcd; SIGTERM відкликає оренду, тому О6.1 - `stop` і `kill`; `WRITE_GAP_MS`; досліди -
`dpc_lr6.py`). Нові рішення P40-P45. Не зроблено: Д6.1-Д6.4 (не вибрані); відмову etcd не досліджували.

## Етап 10 - DPC ЛР5: **виконано** (2026-11-18, відповідальний Вадим)

Пункти: О5.2, О5.4, О5.5 (ядро), О5.1, О5.3. `checks.yaml` → `dpc.items += О5.1, О5.3`, `dpc.panel` (`windows`,
ключі `garage_id`, `window_start`, без `batch_id`, `written_at`). Міграція 010 (`panel_run`, `panel_window`,
`panel_event`). Сервіс `stream` - запуск `main` на `barrier-events`; `WATERMARK_MINUTES` 10 → 5 (`compose.yaml`,
`.env.example`). Образ `project-dpc-api` перезібрано (новий модуль панелі).

| Перевірка | Результат |
|---|---|
| `pytest dpc/api/tests` (`--with numpy --with pyarrow`) | 55 passed, 2 skipped (13 ЛР1 + 23 ЛР2 + 6 ЛР3 + 5 ЛР4 + 8 ЛР5: межі 5 хв, контрольний приклад, дублі, фіналізація, повтор UPSERT, `/v1/panel` = `/v1/panel/batch`, 401); перший прогін після перезбирання `api ray-head ray-worker` - 10 failed (клієнт Ray api, PC-28), після `restart api` - зелено |
| `npx @redocly/cli lint dpc/openapi.yaml`; `docker compose config --quiet` | valid, 5 давніх попереджень; CONFIG_OK |
| О5.2, О5.5 (`dpc_lr5.py main`) | `normal.jsonl` → `barrier-events`, запуск `main`: 48 вікон, 12 000 подій, 0 розбіжностей з `/v1/panel/batch` |
| Контрольний приклад (`control`) | потік з вікном 15 хв = `expected.json` комплекту (4 рядки) |
| О5.1 (`dedup`) | normal і duplicates (+610) на окремих темах: однакові 48 вікон |
| О5.4 (`restart`) | kill після 6 000 рядків: offsets 0-27, commits 0-26 → рестарт повторив пакет 27; 48 вікон = прогону без відмови і пакету |
| О5.3 (`predict`, `lateness`) | прогноз 938 / 209; факт 637 (5.31 %, затримка 16.5 с) / 65 (0.54 %, 37.7 с) |
| Фільтр tick (`dpc_lr5_pushdown.py`) | без dedup фільтр опущено нижче `EventTimeWatermark` - тому tick відкидається у `foreachBatch` |

Plan Change: PC-29 (tick відфільтровано у `foreachBatch`, а не до агрегування; `run_id` у ключі, `panel_run`,
`panel_event`; 4 частини стану; досліди - `dpc_lr5.py` через сам сервіс `stream`). Нові рішення P34-P39. Не зроблено:
Д5.1, Д5.2 (не вибрані); сторінки клієнта для панелі немає; відмову брокера й PostgreSQL під час потоку не досліджували.

## Етап 9 - DPC ЛР4: **виконано** (2026-11-18, відповідальна Дарина)

Пункти: О4.2, О4.3 (ядро), О4.1, О4.4, О4.5, Д4.3. `checks.yaml` → `dpc.items += О4.1, О4.4, О4.5, Д4.3`,
`dpc.reports` (`job.state`, `rows`, ключ `garage_id`, допуск 1e-9). Стенд: `docker compose up -d api spark-master
spark-worker-1 spark-worker-2 spark-runner`; дані - `docker compose run --rm generator` (новий сервіс, профіль
`tools`). Образ `project-dpc-api` перезібрано (pyarrow). Міграцій немає.

| Перевірка | Результат |
|---|---|
| `pytest dpc/api/tests` (`--with pyarrow`, `EXECUTION=ray`) | 47 passed, 2 skipped (13 ЛР1 + 23 ЛР2 + 6 ЛР3 + 5 ЛР4); перший прогін після окремого перезапуску `ray-head` - 11 failed (клієнт Ray api не перепідключився, PC-28), після `restart api` - зелено |
| `pytest web/server/tests` (регрес) | 59 passed |
| `npx @redocly/cli lint dpc/openapi.yaml` | valid, 0 помилок, 5 давніх попереджень |
| `tsc -b`, `eslint`, `npm run build`; `docker compose config --quiet` | без помилок; CONFIG_OK |
| О4.1 (`dpc_lr4.py datasets`) | small 10⁵ / 2.7 МБ / `mall` 0.4471, big 10⁷ / 252 МБ / 0.4502, seed 909; повторна генерація small - ті самі SHA-256 |
| О4.2, О4.3 (`dpc_lr4_compare.py --refresh --dataset small`) | 10 рядків, 0 розбіжностей; задача 28 с, еталон 0.7 с |
| О4.4 (`dpc_lr4.py skew`, big, `--join shuffle`, 3 + 3 запуски) | off: стадія з'єднання 17.9 с, найдовша задача 13.5 с, max/med 5.1; AQE skew join: 8.3 с, 5.0 с, 3.1; задача 37.5 → 27.2 с; 6/6 = еталон |
| О4.5 (`dpc_lr4.py executor`) | kill `spark-worker-1` на t+41 с: виконавець 0 removed, 2 × ExecutorLostFailure, `done` на t+73 с, звіт = еталон |
| Д4.3 (`dpc_lr4.py atomic`) | `PATH_NOT_FOUND` → `failed`, `current` побайтно той самий; успішний запуск - новий inode, тимчасових файлів немає |
| Клієнт (Edge, Playwright, `scripts/screenshots/dpc-lr4.py`) | сторінка Report: «Matches the reference»; знімки Spark UI (стадія до й після AQE, мертвий виконавець) через сервер історії |

Plan Change: PC-26 (уточнення: великий набір 10⁷ для О4.4 і О4.5, дані в томі, `job.state none`, досліди на Python,
англійські написи клієнта), PC-27 (`forceOptimizeSkewedJoin` для поділу частини з'єднання), PC-28 (досліди лише з
сервісами ЛР4). Нові рішення P27-P33. Не зроблено: Д4.1, Д4.2, Д4.4 (не вибрані); відмову драйвера Spark не
досліджували.

## Етап 8 - Web ЛР5: **виконано** (2026-11-18, відповідальний Вадим)

Пункти: О5.1, О5.2 (ядро), О5.3, О5.4. `checks.yaml` → `web.items += О5.3, О5.4`, `web.gateways` - :8091, :8092.
Стенд: `docker compose up -d nginx publisher worker relay external-sim gateway-a gateway-b` (+ `api` для e2e),
клієнт Vite :5173. Нова міграція 009 (`ws_ticket`, індекс `booking_ending_idx`); образ `project-web` перезібрано.

| Перевірка | Результат |
|---|---|
| Міграція 009 на наявній базі | applied |
| `pytest web/server/tests` (`--with websockets`) | 59 passed (10 ЛР1 + 11 ЛР2 + 14 ЛР3 + 8 ЛР4 + 7 ЛР5 + 9 правило часу); `test_lr4::test_2, 3` уточнено до `entry.opened` (PC-25) |
| `pytest dpc/api/tests` (регрес, `EXECUTION=ray`) | 42 passed, 2 skipped (ті самі simpson при малих n) |
| `npx @redocly/cli lint web/openapi.yaml` | valid, 0 помилок, 12 попереджень |
| `npx @asyncapi/cli validate web/asyncapi.yaml` | valid (1 info: версія 3.1.0); канал `notifications`, `/v1/ws` |
| `tsc -b`, `eslint`, `npm run build`; `docker compose config --quiet` | без помилок; CONFIG_OK |
| О5.1 (`web_lr5.py auth`) | повторний квиток (обидва шлюзи), прострочений (31 с), чужий / без Origin, без квитка, вигаданий → 403 на рукостискання; вихід → 1008 на gateway-a і gateway-b, інша сесія відкрита й отримала наступне |
| О5.2 (`two`) | :8091 і :8092 одного користувача - ті самі (id, position) через ~80 мс після 201; інший користувач - 0 |
| О5.3 вікно (`window`) | кадр у буфері, `head` 1, застосовано з історії, жива копія пропущена |
| О5.3 зупинка шлюзу (`gateway`) | закриття 1012 → через 2.5 с через nginx на gateway-b, позиції 2-4 з історії, 1-4 по разу |
| 50 паралельних (`parallel`) | позиції 1..50 без пропусків; клієнт: 5 сесій, 50 по одному разу; 15 пар із ранішим `created_at` у більшої позиції |
| Наскрізний шлях ЛР4 (`e2e`) | «Spot confirmed», «Booking ends at 12:00» (worker сам), «Barrier opened» наживо |
| «15 хвилин» (`ending`) | один раз; другий раунд - 0 |
| Тихе з'єднання через nginx (`web_lr5_idle.py`) | 76 с відкрите (ping uvicorn кожні 20 с) |
| Клієнт (Edge, Playwright, `scripts/screenshots/web-lr5.py`) | два вікна user1 на gateway-a / gateway-b з тим самим #22; Reconnecting… при зупинці обох шлюзів; після start - 3 пропущені, Live; знімки `docs/reports/img/web-lr5-*.png` |

Plan Change: PC-22 (відмова до accept - 403, 1008 - для відкритих), PC-23 (`proxy_connect_timeout 2s` для `/v1/ws`),
PC-24 (погашення квитка лише за живої сесії, відкликання до реєстрації, кінець строку сесії), PC-25 (дрібні уточнення).
Нові рішення M35-M41. Не зроблено: Д5.1-Д5.8 (не вибрані); «Місце звільнилося» (немає підписок). Методички
`web-project-guide-2026.pdf` на диску не знайдено: вимоги ЛР5 - з плану етапу, `docs/requirements-web.md` і
коментарів каркаса.

## Етап 7 - DPC ЛР3: **виконано** (2026-11-14, відповідальний Вадим)

Пункти: О3.1, О3.3, О3.4 (ядро), О3.2. `checks.yaml` → `dpc.items += О3.2`. Стенд: `docker compose up -d api ray-head
ray-worker` (`EXECUTION=ray` типово; `+ --profile observability up -d prometheus grafana` для панелі). Після зміни
`dpc/api/app` - `docker compose up -d --build api ray-head ray-worker`. Нова міграція 008 (`effect`).

| Перевірка | Результат |
|---|---|
| Міграція 008 на наявній базі | applied |
| `pytest dpc/api/tests`, `EXECUTION=ray` | 42 passed, 2 skipped (13 ЛР1 + 23 ЛР2 + 6 ЛР3) |
| `pytest test_lr1.py test_lr3.py`, `EXECUTION=local` | 19 passed |
| `pytest web/server/tests` (регрес) | 52 passed |
| `npx @redocly/cli lint dpc/openapi.yaml` | valid, 0 помилок, 5 давніх попереджень |
| `tsc -b`, `eslint`, `npm run build`; `docker compose config --quiet` | без помилок; CONFIG_OK |
| О3.4 (`dpc_lr3.py fault`) | `fault.hit` на ray-head, спроба 0 FAILED WORKER_DIED → 1 FINISHED; прийнятий: `effect` 1, `entry` 1, `occupied` 0 → 1; відхилений: `rejected` 1, `entry` 0, `occupied` 5 → 5; `invariant_ok` true |
| local проти ray (`compare`, 200 запитів, WORKERS=8) | 8.7 / 9.4 с; повне виконання p95 1814.2 / 2066.7 мс; `invariant_ok` true в обох (регрес О1.4 у ray) |
| О3.2 (`inflight`, 60 клієнтів × 30 с) | приймач 0 / 500 мс: 18.65 / 8.80 запиту/с, p95 3393 / 6805 мс, 429 98.6 / 99.4 %, max `in_flight` 8 / 8, задач у Ray ≤ 8, `/health` p95 46.7 / 35.6 мс |
| Наскрізний шлях Web ЛР4 у режимі ray | `entered`, в'їзд 1, повтор `event_id` - той самий запит |
| Клієнт | рядок Execution у картці стану паркінгу; знімки `docs/reports/img/dpc-lr3-*.png` |

Plan Change: PC-20 (корутина на задачу замість `ray.wait`, семафор до запиту, позначка `finished` на коміті приймача,
один `httpx.Client`), PC-21 (холодний старт виконавців Ray, розігрів у дослідах). Нові рішення P21-P26.
Не зроблено: Д3.1-Д3.4 (не вибрані); відмову самого api і втрату вузла Ray не досліджували.

## Етап 6 - Web ЛР4: **виконано** (2026-11-11, відповідальний Вадим)

Пункти: О4.1, О4.2, О4.3 (ядро), О4.4, О4.5, Д4.1. `checks.yaml` → `web.items += О4.4, О4.5, Д4.1`; `web/asyncapi.yaml`
валідний, Д4.2 не заявлено. Стенд: `docker compose up -d nginx publisher worker relay external-sim api`
(+ `--profile observability up -d kafka-ui`), клієнт Vite :5173. Новий сервіс `relay` у `compose.yaml`.

| Перевірка | Результат |
|---|---|
| Міграція 007 (`operation`, `outbox`, `processed_message`, `notification_seq`, `notification`) на наявній базі | applied; образ `project-web` перезібрано |
| `pytest web/server/tests` | 50 passed, 1 skipped (`test_lr2::test_10`: поточна година `center-1` заповнена дослідами ЛР4, охоронна умова тесту) - 10 ЛР1 + 11 ЛР2 + 13 ЛР3 + 8 ЛР4 + 9 правило часу; до дослідів 51 passed |
| `pytest dpc/api/tests` (регрес) | 36 passed, 2 skipped |
| `npx @redocly/cli lint web/openapi.yaml` / `dpc/openapi.yaml` | valid, 0 помилок (13 / 5 давніх попереджень) |
| `npx @asyncapi/cli validate web/asyncapi.yaml` | valid (1 info: версія 3.1.0) |
| `tsc -b`, `eslint`, `npm run build` клієнта; `docker compose config --quiet` | без помилок; CONFIG_OK |
| Наскрізний шлях (`experiments/web_lr4.py e2e`) | 202 → succeeded за 8 с → relay → DPC `done` → `entered`; effects 1, сповіщень 1, в'їздів 1; повтор `event_id` у DPC → той самий запит (`Repeated-Request`) |
| `publisher_before_send` | подія не опублікована до перезапуску (1.15 с), потім опублікована з тим самим id, операція succeeded |
| `after_external_before_commit` | після перезапуску симулятор `repeat`, effects 1, сповіщень 1 |
| Відхилення (`SIM_REJECT_SHARE=1`) | failed «шлагбаум несправний», effects 0, без `entry.opened`, запитів у DPC 0 |
| Симулятор недоступний 20 с | 6 повторів, succeeded через 37.3 с |
| DPC зупинено 20 с | relay 4 повтори, `entered` через 33.5 с, в'їзд 1 |
| Клієнт (Edge, Playwright) | Open barrier → Opened at … → Parked; знімки `docs/reports/img/web-lr4-*.png` |

Plan Change: PC-13 (`status` = `state` у відповіді операції; відкрите питання про засіб перевірки довгої операції),
PC-14 (одночасні запити відкриття, `entry-in-progress`), PC-15 (повтори без межі), PC-16 (`outbox.seq`),
PC-17 (DPC відхилив в'їзд `full` після відкриття; тестові авто випущено). Нові рішення M27-M34.
Не зроблено: Д4.2 (не заявлено), Д4.3, Д4.4, стан `expired` бронювання.

## PC-12 - DPC ЛР2, процес на частину: **виконано** (2026-11-11, тег `dpc-lr2.1`)

Бар'єр `multiprocessing.Barrier(workers)` на старті частини; `test_1_2_4_workers_within_tolerance` 10/10 при стенді Web;
`pytest dpc/api/tests` 36 passed, 2 skipped; контроль О2.3: S₄ 1.73 (було 1.76), таблиця не змінена (деталі - PC-12).

## Етап 5 - Web ЛР3: **виконано** (2026-11-10, відповідальна Дарина)

Пункти: О3.1, О3.2 (ядро), О3.3, О3.4. `checks.yaml` → `web.items += О3.3, О3.4`; `role_names` типові (`user`, `staff`).
Стенд: `docker compose up -d nginx publisher` (+ `api` для регресу DPC), клієнт Vite :5173, сторонній сайт
`python -m http.server 8082 --directory web/tools/evil-origin`. Демо-вхід: user1/user1-pass, user2/user2-pass, staff1/staff1-pass.

| Перевірка | Результат |
|---|---|
| Міграції 006 (`app_user.password_hash`, `session`), 904 (хеші argon2id) на наявній базі | applied; образ `project-web` перезібрано з `argon2-cffi` 25.1.0 |
| `pytest web/server/tests` | 41 passed (10 ЛР1 + 11 ЛР2 + 13 ЛР3 + 7 правило часу) |
| `pytest dpc/api/tests` (регрес) | 34 passed, 2 failed; повтор 35 passed, 1 failed - `test_1_2_4_workers_within_tolerance` `processes 3 == 4` (PC-12, код DPC не змінювався); виправлено 2026-11-11 (бар'єр частин, тег `dpc-lr2.1`): 36 passed, 2 skipped |
| `npx @redocly/cli lint web/openapi.yaml` | valid, 0 помилок, 14 попереджень (службові маршрути й невикористані компоненти) |
| `tsc -b`, `eslint`, `npm run build` клієнта | без помилок |
| `docker compose config --quiet` | CONFIG_OK |
| Вхід/вихід/строк (`experiments/web_lr3_checks.py`) | вхід app-a → `/v1/me` app-b 200; вихід 204 → старий токен 401 на обох; повтор 204; прострочена 401; у `session` лише sha256 |
| Неправильний пароль / невідомий логін | однакове тіло 401; медіана 75.4 / 73.6 мс (правильний 81.2), 15 спроб |
| Лише `X-User-Id` | 401 для GET/POST бронювань і `/v1/me` |
| Чуже бронювання | GET, PATCH, cancel → 404 з тими самими `type`/`title`/`detail`, що й відсутнє |
| Закриття рівня | user 403 (і для неіснуючого), staff 200 двічі, нове бронювання 409 `level-closed`, підтверджене `confirmed`, open → 201 |
| CORS | preflight 5173 → `access-control-allow-origin`; 8082 → 400 без нього; у Edge сторінка :8082 - POST і GET заблоковано, форма → 401; на :5173 обидві відповіді прочитано |
| Клієнт у браузері | «Wrong login or password»; 404 і 403 як Problem Details на «Access check»; staff закриває й відкриває рівень; вихід і 401 → сторінка входу; знімки `docs/reports/img/web-lr3-*.png` |
| Дослід О2.3 повторено | `Empty reply` + `fault.hit` на app-a; app-b 201 з тим самим id і `Idempotent-Replayed`; 1 бронювання; `free` 40 → 39 - як у ЛР2 |
| Досліди ЛР2 після переходу на токен | `web_idempotency.py`, `web_cancel_twice.py`, `web_last_spot.py --rounds 2` - ті самі результати (вивід не зберігався, `results/web-lr2` не перезаписано) |

Plan Change: PC-11 (формат відповіді входу з прикладу комплекту, preflight 200, `LOGIN_CONCURRENCY`, типовий хеш `'!'`,
приклад `race-test`), PC-12 (нестабільний тест DPC ЛР2). Нові рішення M20-M26. Не зроблено: Д3.1-Д3.3 (не вибрані).

## Етап 4 - DPC ЛР2: **виконано** (2026-11-07, відповідальна Дарина)

Пункти: О2.1, О2.3, О2.4 (ядро), О2.2. `checks.yaml` → `dpc`: `items += О2.2`, `compute {tolerance 1e-9,
bench_n 600000000, modes none/lock/local}`. Стенд: `docker compose up -d api` (+ `nginx publisher` для регресу
Web). Клієнт - Vite :5173, сторінка «Compute».

| Перевірка | Результат |
|---|---|
| `pytest dpc/api/tests` (з `--with numpy`) | 36 passed, 2 skipped (13 ЛР1 + 23 ЛР2; пропущено Сімпсон з непарним n) |
| `pytest web/server/tests` (регрес) | 28 passed |
| `npx @redocly/cli lint dpc/openapi.yaml` | valid, 0 помилок, 5 попереджень (ті самі службові маршрути) |
| `tsc -b`, `eslint`, `npm run build` клієнта | без помилок |
| `docker compose config --quiet` | OK |
| О2.1: p = 1, 2, 4, 3 методи, n = 2·10⁷ | rel ≤ 1e-9 (фактично ≤ 3.8e-16); малі n (1-1002) паралельно = послідовно з rel 1e-12 |
| О2.2: n і 2n, n = 100…12800 | [0; 14]: 16.00/16.00/16.00 (O' = 0 на кінцях, PC-8); [0; 10]: 4.00/4.00/16.00; Сімпсон = оцінці |
| О2.4: n = 2·10⁷, block 1000, p = 4 × 5 | none 0/5 (555.2-586.9 замість 604.8), lock 5/5, local 5/5; none p = 2: 0/3; p = 1: 2/2 |
| О2.3: n = 6·10⁸, 5 замірів | блок 10⁶: T 3.776/2.707/2.150 с, S 1.39/1.76, E 0.70/0.44; блок 10⁴: T 1.145/0.702/0.541, S 1.63/2.12, E 0.82/0.53 |
| Профіль py-spy p = 4 | `np.arange` + `np.subtract` (нові масиви 8 МБ) 49 % вибірок проти 5.7-9.3 % у рядків на місці |
| `/health` під розрахунками p = 4 | p95 8.0 мс (спокій 4.9), 217 замірів |
| CPU | хост 8 ядер / 12 потоків; ВМ WSL2 4 CPU (2 ядра × 2 потоки за `lscpu`), cgroup без обмеження |
| Клієнт «Compute» у браузері | Compare 1/2/4 на n = 2·10⁸: три результати в допуску, таблиця S_p, E_p; знімок `docs/reports/img/dpc-lr2-compute.png` |

Plan Change: PC-8 (порядок збіжності на [0; 14] - h⁴ для всіх методів, дослід доповнено [0; 10]),
PC-9 (Omax 81, bench_n 6·10⁸), PC-10 (Pool forkserver, список розрахунків, додаткові поля, nice). Нові
рішення P16-P20. Не зроблено: Д2.1-Д2.6 (не вибрані).

## Етап 3 - DPC ЛР1: **виконано** (2026-11-05, відповідальна Дарина)

Пункти: О1.1-О1.4 (ядро), О1.5, Д1.4. `checks.yaml` → `dpc`: `items [О1.5, Д1.4]`, `resource /v1/garage/center
invariant_ok`, `metrics [queue_length, in_flight, rejected]`. Стенд: `docker compose up -d nginx api`
(+ `--profile observability prometheus grafana` для рисунка). Генератори - хост Windows, Python 3.13.

| Перевірка | Результат |
|---|---|
| Міграції 005 (`garage_state`, `entry_request`, `entry`), 903 (`mall` 81, `center` 20, `dpc-race` 5) на наявній базі | applied |
| `pytest dpc/api/tests` | 13 passed |
| `pytest web/server/tests` (регрес) | 28 passed |
| `npx @redocly/cli lint dpc/openapi.yaml` | valid, 0 помилок, 5 попереджень (4xx службових маршрутів, ліцензія, localhost) |
| `tsc -b`, `eslint`, `npm run build` клієнта | без помилок |
| `docker compose config --quiet` | OK |
| О1.2: QUEUE_CAPACITY=50, WORKERS=4, 60 клієнтів aiohttp × 30 с, `/health` 10/с окремим процесом | 396×202, 42263×429; черга ≥ 48 у 51/60 замірів; `/health` p50 6.4, p95 52.6, p99 78.0 мс (перший прогін до PC-6: p95 121.6) |
| О1.2 засобом комплекту `load.py` (Python 3.14) | 6000 запитів, 60 потоків: 159×202, 5841×429 |
| О1.4: `dpc-race`, 40 авто, 200 запитів, WORKERS=8 | unsafe: occupied 5, inside 27, `invariant_ok=false`, 10 виїздів `failed` (CHECK); locked: 5/5, `true` |
| О1.5: 300 запитів, 20 клієнтів | POST HTTP p50/p95 28.0/132.9 мс; повне виконання 1647.1/2022.7 мс; черга 1305.0/1596.5; оброблення 343.5/529.7; видача 48.7/107.6; порядок позначок 300/300 |
| Д1.4: 80 POST, `docker compose stop api` | 35×503 `Retry-After=5`; `api.draining queued=46 processing=4` → `api.drained count=50 seconds=4.0` → `api.stopped`; 61 прийнятий запит у кінцевому стані до й після `start` |
| Правила на демоданих (бронювання через Web API) | в'їзд за бронюванням done; другий - `already-entered`; виїзд без в'їзду - `not-inside`; повтор `event_id` - той самий `Location`, 1 запит; інший номер - `booking-invalid` |
| Клієнт «Barrier» у браузері | відмова `not-inside` з причиною, список запитів і картка стану оновлюються щосекунди; CORS DPC працює |
| Звіт `docs/reports/dpc-lr1.md` | лінтер ok; `ТРСтПО ІТІНФ-23-2 ЛР1 Титаренко Будник.docx` і `.pdf`, 14 сторінок; переглянуто титулку, сторінку з таблицею й рисунком, лістинг |

Plan Change: PC-4 (в'їзд за бронюванням обмежений фізичними місцями), PC-5 (генератори aiohttp і власні
сценарії; `httpx.AsyncClient` був вузьким місцем), PC-6 (відмова 429 до маршрутизації FastAPI), PC-7
(дрібні відхилення: 400 замість 422, `already-inside`, `lost-on-restart`, список запитів, `http_in_flight`).
Нові рішення P1-P15. Рисунок Grafana знято під час повторного 30-секундного навантаження тієї самої форми
(60 клієнтів, без перестворення api), а не під час прогону з таблиці. Не зроблено: Д1.1-Д1.3 (не вибрані).

## Етап 2 — Web ЛР2: **виконано** (2026-11-05, відповідальний Вадим)

Пункти: О2.1, О2.2 (ядро), О2.3, О2.4, Д2.4, Д2.5. `checks.yaml` → `web.items` += О2.3, О2.4, Д2.4, Д2.5.

| Перевірка | Результат |
|---|---|
| Міграції 004 (`idempotency_key`), 902 (рівень `race-test`) на наявній базі | applied |
| `pytest web/server/tests` (стенд `docker compose up -d nginx publisher`, Python 3.13) | 28 passed (10 ЛР1 + 11 ЛР2 + 7 правило часу) |
| `npx @redocly/cli lint web/openapi.yaml` | valid, 0 помилок, 16 попереджень (службові маршрути каркаса; 2 — навмисний приклад `forbidden` для PATCH) |
| `npx tsc -b`, `npx eslint .` клієнта | без помилок |
| О2.1 «Останнє місце», 10×20 через nginx, `race-test` | protected: 17×201, 183×409, 0 годин понад місця; unprotected: 115×201, 34 години понад місця в 10/10 раундах |
| SQL інваріанта по всій базі | понад місця лише `race-test` (34, з досліду unprotected), демо-рівні — 0 |
| О2.2 дослід | повтор → той самий id; інше тіло 422; без ключа 400; 10 раундів одночасних запитів з одним ключем → 1 бронювання в кожному |
| О2.3 втрачена відповідь | app-a: `Empty reply`, `fault.hit`; app-b: 201, той самий id, `Idempotent-Replayed`; 1 бронювання, free 40 → 39 |
| О2.4 у браузері з відмовою на app-a | мережева помилка → автоматичний повтор із тим самим ключем → 201 від app-b, 1 бронювання |
| Д2.4, Д2.5 у браузері | 412 «The booking has changed» з кнопкою «Refresh the list»; скасування → повідомлення й перехід у «Past» |
| Д2.5 дослід | 1 послідовне + 5 одночасних подвійних скасувань: free +1 рівно один раз |

Plan Change: PC-2 (дослід без захисту на нових годинах — ліниве створення рядків саме серіалізує
запити), PC-3 (самостійні скрипти дослідів замість `web/tools/workload`). Нові рішення M13–M19.
Не зроблено: Д2.1–Д2.3, Д2.6, Д2.7 (не вибрані).

## Етап R — збирач звітів .docx: **виконано** (2026-11-04)

| Перевірка | Результат |
|---|---|
| `uv run scripts/build_report.py docs/reports/web-lr1.md --pdf` | `docs/reports/out/Web ІТІНФ-23-2 ЛР1 Титаренко Будник.docx`, 13 сторінок PDF (через Word) |
| Перегляд сторінок | титулка (опечатку «робіти» виправлено), розділи 1.1–1.3 і «Висновки» на місцях, таблиці, рисунки 1–4, лістинги 1–5 з git |
| `pytest scripts/tests` | 9 passed (розділи, рисунок, лістинг, помилки джерела) |

Відхилення від плану етапу R: знімки клієнта зроблено вбудованим браузером, а не скриптом Playwright
(`scripts/screenshots/` не створено); PDF — через Word (LibreOffice не встановлено), сторінки PNG — через PyMuPDF.

## Етап 1 — Web ЛР1: **виконано** (2026-11-04, відповідальна Дарина)

| Перевірка | Результат |
|---|---|
| Міграції з нуля (порожній том pgdata) | 001, 002, 003 (notx), 900 — applied; 901 (англійські назви) — applied пізніше |
| `npx @redocly/cli lint web/openapi.yaml` | valid, 0 помилок, 16 попереджень (службові маршрути й компоненти каркаса) |
| `pytest web/server/tests` (стенд `docker compose up -d nginx`) | 17 passed (після PC-1 і регресу) |
| Гонка: 20 одночасних запитів на 1 місце через app-a і app-b | 1×201, 19×409, `free = 0` |
| Клієнт у браузері (Vite :5173 → nginx :8080) | 409 як Problem Details, 201, список 7 бронювань за 2 сторінки; знімки `docs/reports/img/web-lr1-*.jpg` |
| Журнал app-a/app-b | JSON з `time`, `instance`, `route`, `status`, `duration_ms`; `X-User-Id` — 0 входжень |
| `npm run build`, `eslint` клієнта | без помилок |

Регрес-перевірка: 3 відповіді 500 і 3 вади клієнта виправлено (звіт `docs/reports/web-lr1.md`).

Не зроблено в етапі 1: механізм ідемпотентності (ЛР2; зараз без `Idempotency-Key` — 201, план ЛР2: 400), вхід (ЛР3).

## Етап 0 — репозиторій і спільний Compose: **виконано** (2026-11-04)

Середовище: Windows 11, Docker Desktop 28.4.0 (WSL2), Compose v2.39.4; для WSL виділено 12 ГБ
(`.wslconfig` `memory=12GB`; з 4 ГБ Docker Desktop зависав — див. нижче), 4 CPU.

### Фактично виконані перевірки

| Перевірка | Результат |
|---|---|
| `docker compose config --quiet` | CONFIG_OK |
| `docker compose config --services` | 26 сервісів у типовому наборі (35 з `observability` + `extras`) |
| Збирання образів | `project-web`, `project-dpc-api`, `project-dpc-coordinator`, `project-dpc-spark`, `external-sim` — зібрано (по одному сервісу на образ) |
| `docker compose up -d` | усі сервіси `Up`; `migrate`, `broker-init` — `Exited (0)`; рестартів і OOM немає |
| `/health` :8080, :8001, :8002, :8000 | 200 на всіх чотирьох |
| Теми Kafka | `barrier-events` (1 партиція), `domain-events`, `domain-events.dlq`, `notifications` |
| Ім'я `kafka` з контейнера `api` | розв'язується в IP брокера |
| `docker compose run --rm migrate` | `no migrations in /migrations`, exit 0 |
| `docker compose --profile observability up -d` | Grafana: дашборди «Web project» (`web-project`) і «DPC project» (`dpc-project`); Prometheus: 7 цілей `up` (app-a, app-b, app-canary, gateway-a, gateway-b, api, ray-head); kafka-ui 200, jaeger 200 |
| `docker stats --no-stream` без навантаження | типовий набір ≈3.9 ГіБ; з `observability` ≈4.8 ГіБ. Найбільші: ray-head 739 МіБ, stream 549, grafana 480, spark-worker ×2 ≈455, kafka-ui 381, broker 335, ray-worker ×2 ≈297 |

### Інцидент із пам'яттю

З лімітом WSL 4 ГБ (3.8 ГіБ для Docker) типовий набір займав ≈2.7 ГіБ, але через кілька хвилин
Docker Desktop зависав (500 на всі запити до API), а після перезапуску не стартував через залишені
сокети в `%LOCALAPPDATA%\Docker\run\`. Виправлено: зупинка Docker Desktop, `wsl --shutdown`,
`memory=12GB` у `.wslconfig` (копія — `.wslconfig.bak`), каталог `run` перейменовано на
`run.stale-*`, запуск Docker Desktop. Перезавантаження комп'ютера не знадобилось.
