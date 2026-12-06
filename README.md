# C09 «Паркінги»

Спільний проєкт курсів «Обмін даними у Web-застосунках» (Web) і «Розподілені та паралельні обчислення» (DPC).
Команда: Вадим Титаренко, Дарина Будник (ІТІНФ-23-2).

## Що це за система

Водій бронює місце на рівні паркінгу на кілька годин і відкриває шлагбаум за бронюванням. Web веде бронювання,
довгу операцію відкриття шлагбаума і сповіщення. DPC приймає в'їзди й виїзди, рахує, звітує і призначає тариф.

```mermaid
flowchart LR
    C["клієнт React :5173"] -->|HTTP| N["nginx :8080"] --> A["app-a, app-b"]
    A -->|транзакція + outbox| PG[("PostgreSQL")]
    PG -->|publisher| K[["Kafka"]]
    K --> W["worker"] -->|відкрити| S["симулятор шлагбаума"]
    K --> R["relay"] -->|в'їзд| D["DPC api :8000"]
    K --> G["gateway-a, gateway-b"] -->|WebSocket| C
    D -->|задачі| RAY["Ray"]
    D -->|звіт| SP["Spark"]
    K -->|події шлагбаумів| ST["потік Spark"] --> PG
    CO["координатори"] -->|оренда| E[("etcd")]
    CO -->|тариф + покоління| D
    D --> PG
```

Спільні лише PostgreSQL і Kafka. Кожну таблицю змінює одна частина; Web показує бронювання як `entered` за
таблицею в'їздів DPC.

## Запуск

Потрібно: Docker Compose v2 (10 ГБ пам'яті для Docker), `uv` з Python 3.14 для тестів і засобів, Node.js 22 для
клієнта.

```bash
docker compose up -d --build
```

Одна команда збирає образи, застосовує міграції й демодані і при першому запуску генерує малі дані DPC: історію
ЛР4 на 10⁵ рядків і події ЛР5 (сервіс `datasets`, секунди). Базовий набір подій ЛР5 `normal.jsonl` одноразовий
сервіс `events-feed` надсилає в порожній топік `barrier-events`, тож панель основного запуску потоку (`main`)
заповнюється сама приблизно за хвилину після старту. Останнє вікно фіналізує службова подія `tick` наприкінці
набору: її час на 10 хвилин пізніший за останню подію, і вона просуває watermark за кінець останнього вікна.
Налаштування за замовчуванням; змінити їх можна у `.env` (`cp .env.example .env`). Великий набір 10⁷ рядків
для О4.4 і О4.5 (близько хвилини; досліди ЛР4 роблять його самі, якщо його немає):

```bash
docker compose run --rm generator --out /data/c09/big --rows 10000000 --jobs 4
```

У Git Bash на Windows перед командою з `/data/...` додайте `MSYS_NO_PATHCONV=1`.

```bash
cd client && cp .env.example .env.local && npm install && npm run dev    # http://localhost:5173
```

Входи: `user1` / `user1-pass`, `user2` / `user2-pass` (водії), `staff1` / `staff1-pass` (персонал).
Адреси: Web :8080, DPC :8000, Ray Dashboard :8265, Spark :8280, симулятор :8090.

## Як показати роботу в клієнті

```text
Book a spot | My bookings | Access check | Barrier | Compute | Report | Panel | Coordinator    🔔 сповіщення
└──────────── Web ────────────────────┘ └──────────────────── DPC ─────────────────┘
```

| ЛР | Сторінка | Що зробити | Що видно |
|---|---|---|---|
| Web 1 | Book a spot, My bookings | забронювати 2 години на рівні | бронювання з ціною; список гортається сторінками |
| Web 2 | Book a spot у двох вкладках | забронювати останнє місце одночасно | одна вкладка отримує «No free spots» |
| Web 2 | My bookings | змінити номер у двох вкладках, скасувати | друга зміна: «The booking has changed»; скасування двічі звільняє години раз |
| Web 3 | Access check | `user1` вводить id бронювання `user2`; `staff1` закриває рівень | чуже = «Booking not found»; водій не бачить функції персоналу |
| Web 3 (О3.3) | клієнт :5173 і сторінка іншого сайту | `python -m http.server 8082 --bind 127.0.0.1 --directory tools/evil-origin`, відкрити http://localhost:8082 | запит із клієнта проходить; той самий запит зі сторінки :8082 браузер блокує (немає `Access-Control-Allow-Origin`), токена ця сторінка не має |
| Web 4 | My bookings | бронювання поточної години, «Open barrier» | стан операції `pending` -> `succeeded`, бронювання `entered` |
| Web 5 | 🔔 у двох вкладках | забронювати; `docker compose restart gateway-a` | сповіщення в обох вкладках, після перезапуску пропущене дочитується |
| Web 6 | Book a spot | `"defaultVariant": "on"` у `infra/flags/flags.json` | з'являється вибір місця EV; вимкнути - вибір зникає |
| DPC 1 | Barrier | в'їзд і виїзд номера | стан паркінгу, причина відмови для повного паркінгу |
| DPC 2 | Compute | інтеграл для p = 1, 2, 4 | значення, похибка, час кожного p |
| DPC 3 | Barrier, Ray Dashboard :8265 | кілька в'їздів | задачі `process_entry` у Ray, ефект один |
| DPC 4 | Report | «Refresh report» | рядки звіту Spark поруч з еталоном, усі збігаються |
| DPC 5 | Panel | вибрати запуск потоку (`main` або запуск досліду) | вікна потоку поруч із пакетним розрахунком, позначка «Matches the batch calculation» |
| DPC 6 | Coordinator | `docker compose stop coordinator-a` | власник ролі й покоління змінюються, історія без порушень |

## Перевірка

```bash
tools/check.sh              # тести й швидкі досліди всіх ЛР: «пункт ok/FAIL», близько 15 хв
tools/check.sh dpc-lr6      # одна ЛР
experiments/run.sh list     # досліди; experiments/run.sh <дослід> друкує підсумок
```

`check.sh` нічого не пише в репозиторій: журнал і сирі виводи йдуть у тимчасову теку. Досліди лишено лише ті,
що без засобу не показати; кожен викликає засіб каркаса через публічні API.

```text
experiments/run.sh <дослід>
  готує режим        змінні середовища, увімкнена відмова, зупинений сервіс
  викликає засіб     tools/workload, tools/load.py, tools/ws-fleet.mjs, tools/rolling-update.sh, ...
  друкує підсумок    у термінал і в runs/
```

| Що | Дослід | Результат |
|---|---|---|
| гонка за останнє місце (Web 2) | `web-lr2-last-spot` | 10 раундів по 20 одночасних: із захистом 0 годин понад місця, без захисту 38 з 38 |
| один ключ з 5 потоків (Web 2) | `web-lr2-concurrent` | 1×201, 4×409 «в обробці»; 5 скасувань звільняють години раз |
| втрачена відповідь (Web 2) | `web-lr2-lost-response` | app-a падає після COMMIT, повтор на app-b - той самий 201 |
| відмови шляху шлагбаума (Web 4) | `web-lr4-publisher`, `-worker`, `-simdown`, `-dpcdown` | операція завершується, ефект симулятора і в'їзд DPC по одному |
| відхилена операція (Web 4) | `web-lr4-rejected` | `SIM_REJECT_SHARE=1`: операція `failed`, 0 ефектів, бронювання не стає `entered` |
| з'єднання під перезапуском (Web 5) | `web-lr5-fleet`, `web-lr5-feed` | 20 з'єднань пережили перезапуск шлюзу; 50 сповіщень застосовано рівно раз |
| оновлення під навантаженням (Web 6) | `web-lr6-rolling`, `web-lr6-drain`, `web-lr6-steps` | 7 сервісів N+1 -> N -> N+1: 0 технічних помилок; SIGTERM доробляє 6 з 6 запитів |
| перевантаження черги (DPC 1) | `dpc-lr1-overload` | 6000 запитів: решта 429, `/health` p95 8-26 мс за працюючого стенда |
| гонка за ресурс (DPC 1) | `dpc-lr1-race` | без блокування 14 авто на 5 місць, з блокуванням 5 |
| прискорення (DPC 2) | `dpc-lr2-bench`, `-bench-block`, `-profile` | n = 6·10⁸: S₄ 1.80, після зміни блоку 10⁶ -> 10⁴ S₄ 2.22; 96 % часу в numpy над блоком |
| спільна сума (DPC 2) | `dpc-lr2-modes` | без синхронізації 0 з 5 у допуску, з блокуванням і локальними сумами 5 з 5 |
| відмова задачі Ray (DPC 3) | `dpc-lr3-fault`, `-compare`, `-inflight` | задача повторюється після ефекту, ефект один; в обробці не більше 8 задач |
| великі дані (DPC 4) | `dpc-lr4-report`, `-skew`, `-executor` | 10⁷ рядків = еталон; AQE skew join 200 -> 13 задач; втрата виконавця не ламає звіт |
| потік (DPC 5) | `dpc-lr5-main`, `-dedup`, `-restart`, `-lateness`, `-control` | панель = пакет; дублі не рахуються; після `kill` продовжує з checkpoint; watermark 2 хв відкинув 487 з 12000 |
| перехід ролі (DPC 6) | `dpc-lr6-transition`, `-pause`, `-unfenced` | новий власник за 3.1 с (stop) і 6.9 с (kill); запис старого власника відхилено |

Керовані відмови вмикає `fault("<місце>")` з `FAULTS=on`: `docker compose exec <сервіс> touch /faults/<місце>`.

## Структура

```text
compose.yaml          стенд обох частин; compose.rollback.yaml - команди версії N для повернення (Web 6)
contracts/            web.openapi.yaml, web.asyncapi.yaml, dpc.openapi.yaml, client-v1.json
db/migrations/        схема 001-015 і демодані 9xx, спільна нумерація
infra/                nginx, kafka, flags, prometheus, grafana
services/
├── common/           parking_common: db, faults, журнал, помилки, middleware, метрики, /health
├── web/              parking_web: api -> application -> domain, repo; messaging, gateway
├── dpc/              parking_dpc: api -> application -> domain, repo; queue, ray_tasks, compute, reports, tariff
├── coordinator/      роль менеджера тарифу в etcd
├── analytics/        задачі Spark: звіт і потік
└── external-sim/     симулятор шлагбаума
client/               React + TypeScript
experiments/          run.sh і сценарії засобу tools/workload
tools/                засоби каркасів, check.sh
```

Шари перевіряє `services/*/tests/test_layers.py`: `domain` без залежностей, `repo` лише SQL, `api` не звертається
до `repo`.

## Внесок учасників

| Учасник | ЛР | Також |
|---|---|---|
| Дарина Будник | Web ЛР1, ЛР3, ЛР6; DPC ЛР1, ЛР2, ЛР4 | екрани клієнта всіх ЛР |
| Вадим Титаренко | Web ЛР2, ЛР4, ЛР5; DPC ЛР3, ЛР5, ЛР6 | стенд, міграції, Kafka, зв'язок Web -> DPC, спільний пакет і шари, досліди, `check.sh`, README |

## Що взято з каркасів

Каркаси `a-kovt/web-interactions-course` і `a-kovt/distributed-parallel-computing-course` (MIT, `LICENSE`).

| Що | Звідки | Що змінено |
|---|---|---|
| `parking_common` | `app/` обох каркасів | дві копії зведено в одну |
| `messaging/broker.py`, `background.py`, `retrying.py`, `shutdown.py` | Web | перенесено в шари |
| `gateway/app.py`, `publisher.py`, `worker.py` | заглушки Web | реалізовано ЛР4-ЛР6 |
| `services/coordinator` | DPC | роль менеджера тарифу, покоління, запис із fencing |
| `services/analytics` | DPC `spark/` | звіт C09 і потокова панель |
| `services/external-sim`, `tools/ws-fleet.mjs`, `rolling-update.sh` | Web | без змін |
| `tools/workload`, `load.py`, `generator/`, `jsonl_to_kafka.py`, `bench_table.py`, `spark_stages.py`, `etcd_watch.py` | DPC | описи C09 для генератора |
| `db/migrate.sh`, `infra/` | обидва | nginx: два екземпляри, canary, повтор лише безпечних запитів |

## Інструменти

Docker Compose, PostgreSQL 17, Kafka, nginx, flagd, etcd, Ray, Apache Spark, Python 3.14 (FastAPI, psycopg,
numpy, uv), React 19 + TypeScript + Vite, Node.js 22, Prometheus і Grafana.
Частину коду, досліджень і документації написано з Claude Code (Anthropic) за планами, які переглядала команда.
