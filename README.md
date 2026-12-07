# UniFlow — Intelligent University Document Management Assistant

AI-портал, который помогает студентам и абитуриентам разбираться с университетскими документами:
загрузка, автоматическое определение типа, извлечение ключевых полей с проверкой пользователем
и краткое summary (в том числе со сканов и фото через Gemini Vision), поиск нужной университетской формы.
Реализованы user stories **US1–US16** (см. разделы ниже), включая ответ студента на «Needs information»
и привязку сотрудников к отделам.

**Все данные — пользователи, документы, оригиналы файлов, результаты AI, каталог форм, база знаний и история чата — хранятся в PostgreSQL.**
JSON-файлов и папки `uploads/` в проекте больше нет.

## Стек
Flask 3 · PostgreSQL 16 · Flask-SQLAlchemy · Flask-Migrate (Alembic) · psycopg 3 · pdfplumber · python-docx ·
vanilla JS · pytest · Docker Compose · gunicorn. Опционально — Google Gemini API.

## Быстрый старт (Docker, рекомендовано)
```bash
cp .env.example .env          # необязательно для локальной разработки, но лучше сразу
docker compose up --build
```
Открыть http://localhost:5000. При старте контейнер сам выполняет `flask db upgrade` и `flask seed`.

**Код подтверждения email при локальном запуске.** Если `MAIL_SERVER` не задан, письмо не отправляется,
а печатается в лог контейнера. Код видно в терминале с `docker compose up` или командой
`docker compose logs -f web`. Чтобы письма приходили на настоящую почту, заполните `MAIL_*` в `.env`
(см. раздел «Почта»).
Код смонтирован в контейнер, Flask перезапускается при изменениях.

Тесты в Docker:
```bash
docker compose run --rm web pytest
```
База `uniflow_test` создаётся автоматически при первом запуске volume (`docker/init-test-db.sql`).
Если volume был создан раньше: `docker compose exec postgres createdb -U uniflow uniflow_test`.

## Запуск без Docker
Нужны Python 3.11+ и PostgreSQL 16.
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                    # заполнить SECRET_KEY
createdb -U postgres -O uniflow uniflow                 # или через pgAdmin
createdb -U postgres -O uniflow uniflow_test
flask db upgrade
flask seed
flask run
```
`SECRET_KEY` сгенерировать: `python -c "import secrets; print(secrets.token_hex(32))"`.
Только PostgreSQL можно поднять и в Docker: `docker compose up -d postgres`.

Тесты: `pytest` (берёт `TEST_DATABASE_URL`, по умолчанию `localhost:5432/uniflow_test`).
Фикстура создаёт таблицы один раз за сессию и делает `TRUNCATE` перед каждым тестом.
Тесты откажутся запускаться, если `TEST_DATABASE_URL` совпадает с `DATABASE_URL`.

## Конфигурация (`.env`)
| Переменная | Назначение |
|---|---|
| `APP_ENV` | `development` / `testing` / `production` (классы в `config.py`) |
| `SECRET_KEY` | обязателен; без него приложение не стартует. В production ключи `dev-…` и короче 32 символов отклоняются |
| `DATABASE_URL` | `postgresql+psycopg://user:pass@host:5432/db` (формат `postgres://` от Render/Neon конвертируется автоматически) |
| `TEST_DATABASE_URL` | отдельная БД для pytest |
| `SEED_STAFF_EMAIL/PASSWORD`, `SEED_ADMIN_EMAIL/PASSWORD` | аккаунты для `flask seed` (в production пароли обязательны) |
| `GEMINI_API_KEY` | бесплатный ключ Google Gemini (https://aistudio.google.com/apikey); пусто → rule-based AI; задан → Gemini с fallback на правила |
| `GEMINI_MODEL` | модель Gemini (по умолчанию `gemini-2.5-flash`) |
| `AI_CONFIDENCE_THRESHOLD` | порог уверенности классификации (по умолчанию 0.5) |
| `UNIVERSITY_NAME` | название университета в шапке DOCX-шаблонов (по умолчанию `UniFlow University`) |
| `STUDENT_EMAIL_DOMAIN` | домен университетской почты для создания, редактирования и зачисления студентов администратором (по умолчанию `uniflow.edu`); самостоятельную регистрацию не ограничивает |
| `MAIL_SUPPRESS_DOMAINS` | домены, письма на которые только печатаются в лог (по умолчанию `example.com,uniflow.edu`) |

## Регистрация и подтверждение email
- **Студент** и **абитуриент** могут зарегистрироваться с любой корректной почтой, включая Gmail, Mail.ru и Outlook.
  Ограничения на домен при самостоятельной регистрации нет; адрес необходимо подтвердить кодом.
- После регистрации на почту приходит 6-значный код. Пока email не подтверждён, войти нельзя (`403`).
  Код действует 15 минут, даётся 5 попыток, повторная отправка не чаще раза в 60 секунд.
  В БД хранится только HMAC-SHA256 кода (таблица `email_verifications`).
- Если неподтверждённый аккаунт заброшен (код истёк), владелец почты может зарегистрироваться заново.
- После подтверждения пользователь попадает на ознакомительный тур `/welcome`, затем в рабочее пространство `/app`.

## Почта

**Пошаговая инструкция для Windows + Gmail:** [EMAIL_SETUP_RU.md](EMAIL_SETUP_RU.md).
Для проверки реальной отправки до регистрации: `docker compose exec web flask mail-check you@example.com`.
Можно скопировать `.env.gmail.example` в `.env`, заполнить адрес и пароль приложения и перезапустить Docker.

| Переменная | Назначение |
|---|---|
| `MAIL_SERVER`, `MAIL_PORT` | SMTP-сервер; пусто → письма печатаются в лог (только development) |
| `MAIL_USERNAME`, `MAIL_PASSWORD` | логин SMTP; для Gmail нужен App Password (16 символов, требует 2-Step Verification) |
| `MAIL_USE_TLS` / `MAIL_USE_SSL` | STARTTLS на 587 (по умолчанию) или SSL на 465 |
| `MAIL_FROM` | адрес отправителя (по умолчанию `MAIL_USERNAME`) |
| `MAIL_BACKEND` | `smtp` / `console`; в production по умолчанию всегда `smtp` |

Пример для Gmail в `.env`:
```
MAIL_SERVER=smtp.gmail.com
MAIL_PORT=587
MAIL_USERNAME=uniflow.team@gmail.com
MAIL_PASSWORD=YOUR_16_LETTER_APP_PASSWORD
MAIL_BACKEND=smtp
MAIL_FROM="UniFlow <uniflow.team@gmail.com>"
```
`MAIL_PASSWORD` — это App Password (16 букв), а не обычный пароль Gmail: с обычным паролем Gmail
отвечает `535 Username and Password not accepted`, и при регистрации появляется
«We couldn't send the verification email». Причина видна в `docker compose logs web`.

## Страницы
| URL | Что |
|---|---|
| `/` | главная (публичная): что такое UniFlow, как работает, для кого |
| `/register`, `/login`, `/verify` | регистрация, вход, ввод кода |
| `/welcome` | ознакомительный тур для новых пользователей (показывается один раз, потом доступен из сайдбара) |
| `/app` | рабочее пространство: документы |
| `/profile` | профиль: ФИО, Student ID, факультет, программа, курс, телефон (для автозаполнения и сверки ФИО), статистика, пароль, последние запросы |
| `/checklist` | персональный чек-лист документов для выбранной цели |
| `/requests`, `/requests/new?form=CODE` | US8–US11: мои запросы, проверка и отправка формы с документами |
| `/notifications` | US10: уведомления о смене статуса запросов (значок 🔔 в сайдбаре) |
| `/search` | US6 + US15: единый поиск (регламенты, формы, мои документы) и каталог всех форм по категориям; `/forms` перенаправляет сюда |

## US5: краткое summary
- Кнопка **Summarize** доступна только после извлечения текста (документ со статусом `failed` → `422`).
- Summary содержит **3–5 пунктов**, только факты из текста документа, на **языке документа** (кириллица/латиница).
  Ответ LLM, где пунктов меньше трёх, есть выдуманные числа или другой язык, не используется — берётся rule-based summary.
- Текста слишком мало для 3 пунктов → `422` «A summary cannot be generated…».
- AI недоступен полностью → `503` «Summary generation failed. Please try again later.»; ошибка показывается в блоке Summary,
  предыдущее summary не удаляется.
- Summary хранится в таблице `document_summaries` (одно на документ, при повторной генерации заменяется).
  Оригинальный файл (`documents.file_data`) не меняется.

## Миграции
```bash
flask db upgrade                         # применить
flask db migrate -m "add requests table" # после изменения uniflow/models.py
flask db downgrade                       # откатить последнюю
```
Каждую сгенерированную миграцию нужно просмотреть и закоммитить в `migrations/versions/`.

## Seed
`flask seed` (идемпотентно): 12 отделов (`DESK`, `REG`, `ACAD`, `MIL`, `IT`, 4 деканата `DEAN-…`, `ADM`, `FIN`, `DORM`), аккаунты staff/admin,
каталог форм и база знаний US6 (из `uniflow/knowledge_data.py`, см. ниже).
Через регистрацию можно создать только `student` и `applicant`.
Эти аккаунты сразу подтверждены и не проходят тур. Для разработки, если пароли не заданы: `staff@uniflow.edu / Staff-Password-2026`, `admin@uniflow.edu / Admin-Password-2026`.

### Демо-аккаунты (только development)
В development `flask seed` создаёт **11 сотрудников** (по одному на каждый отдел, кроме Advising Desk), **20 студентов**
(по 5 на факультет, профиль заполнен) и **11 абитуриентов**. Вместе с системными `admin@uniflow.edu` и
`staff@uniflow.edu` (Advising Desk, из `SEED_*`) получается **44 аккаунта**. Все сразу подтверждены, тур пропущен,
существующие аккаунты не перезаписываются. Обзор того, что реально лежит в базе: `flask accounts`.

**Домены демо-аккаунтов.** Сотрудники и студенты — `…@uniflow.edu`,
абитуриенты — `…@example.com` (домен зарезервирован для примеров). Письма на
`uniflow.edu` и `example.com` **никогда не отправляются**: они печатаются в лог сервера (`MAIL_SUPPRESS_DOMAINS`),
поэтому даже с настоящим Gmail SMTP ни один реальный ящик не получит письма. Демо-адреса прошлых версий
(старый университетский домен, `student.ens@uniflow.edu` и т. п., список `LEGACY_DEMO_EMAILS` в `uniflow/cli.py`)
`flask seed` переименовывает сам, вместе со всеми документами и заявками.

| Роль | Отдел | Почта | Пароль |
|---|---|---|---|
| admin | — (всё, управление) | `admin@uniflow.edu` | `Admin-Password-2026` |
| staff | Advising Desk (`DESK`) | `staff@uniflow.edu` | `Staff-Password-2026` |
| staff | Registrar's Office (`REG`) | `registrar@uniflow.edu` | `Registrar-Password-2026` |
| staff | Academic Affairs (`ACAD`) | `academic@uniflow.edu` | `Academic-Password-2026` |
| staff | Military Department (`MIL`) | `military@uniflow.edu` | `Military-Password-2026` |
| staff | IT Services (`IT`) | `it@uniflow.edu` | `It-Password-2026` |
| staff | Dean's Office — ENS (`DEAN-ENS`) | `dean.ens@uniflow.edu` | `DeanENS-Password-2026` |
| staff | Dean's Office — Business School (`DEAN-BS`) | `dean.bs@uniflow.edu` | `DeanBS-Password-2026` |
| staff | Dean's Office — LSS (`DEAN-LSS`) | `dean.lss@uniflow.edu` | `DeanLSS-Password-2026` |
| staff | Dean's Office — EH (`DEAN-EH`) | `dean.eh@uniflow.edu` | `DeanEH-Password-2026` |
| staff | Admissions Office (`ADM`) | `admissions@uniflow.edu` | `Admissions-Password-2026` |
| staff | Finance and Accounting (`FIN`) | `finance@uniflow.edu` | `Finance-Password-2026` |
| staff | Student Housing (`DORM`) | `housing@uniflow.edu` | `Housing-Password-2026` |

Студенты (пароль у всех `Student-Password-2026`):

| Студент | Факультет | Программа, курс | Почта |
|---|---|---|---|
| Aruzhan Bekova | ENS | Computer Science, 3 | `aruzhan.bekova@uniflow.edu` |
| Nursultan Amanov | ENS | Computer Science, 1 | `nursultan.amanov@uniflow.edu` |
| Dana Zhaksybek | ENS | Information Systems, 2 | `dana.zhaksybek@uniflow.edu` |
| Timur Ospanov | ENS | Mathematics, 4 | `timur.ospanov@uniflow.edu` |
| Kamila Serikova | ENS | Software Engineering, 3 | `kamila.serikova@uniflow.edu` |
| Daniyar Sadykov | BS | Finance, 2 | `daniyar.sadykov@uniflow.edu` |
| Aliya Mukanova | BS | Accounting and Audit, 1 | `aliya.mukanova@uniflow.edu` |
| Arman Tulegenov | BS | Management, 3 | `arman.tulegenov@uniflow.edu` |
| Saule Ismailova | BS | Marketing, 2 | `saule.ismailova@uniflow.edu` |
| Ruslan Kenzhebayev | BS | Economics, 4 | `ruslan.kenzhebayev@uniflow.edu` |
| Madina Omarova | LSS | International Law, 4 | `madina.omarova@uniflow.edu` |
| Aigul Baimukhamedova | LSS | Jurisprudence, 1 | `aigul.baimukhamedova@uniflow.edu` |
| Askar Zhumabekov | LSS | International Relations, 2 | `askar.zhumabekov@uniflow.edu` |
| Zarina Kassymova | LSS | Journalism, 3 | `zarina.kassymova@uniflow.edu` |
| Bekzat Nurlanuly | LSS | Political Science, 4 | `bekzat.nurlanuly@uniflow.edu` |
| Yerlan Abenov | EH | Foreign Language Teacher Education, 1 | `yerlan.abenov@uniflow.edu` |
| Akbota Yesenova | EH | Pedagogy and Psychology, 2 | `akbota.yesenova@uniflow.edu` |
| Dias Mukhtarov | EH | Translation Studies, 3 | `dias.mukhtarov@uniflow.edu` |
| Gulnaz Alimzhanova | EH | Primary Education, 1 | `gulnaz.alimzhanova@uniflow.edu` |
| Yersultan Karimov | EH | Kazakh Language and Literature, 4 | `yersultan.karimov@uniflow.edu` |

Абитуриенты (пароль у всех `Applicant-Password-2026`, в профиле только телефон): `aigerim.nurlanova@example.com`, `alikhan.saparov@example.com`, `ayana.temirkhanova@example.com`, `miras.dauletov@example.com`, `tomiris.abdrakhmanova@example.com`, `sanzhar.beisenov@example.com`, `aidana.kuanyshbekova@example.com`, `yernar.tokhtarov@example.com`, `inkar.zhanibekova@example.com`, `adil.rakhimov@example.com`, `moldir.sultanova@example.com`.

Списки — `DEMO_STAFF`, `DEMO_STUDENTS`, `DEMO_APPLICANTS` в `uniflow/cli.py`. В production эти аккаунты не создаются.

## US6: поиск форм (страница «Search & forms»)
**Данные** (`uniflow/knowledge_data.py`) — 27 форм в 12 категориях и 15 вопросов-ответов. Это **тестовые данные для демо**:
перед реальным использованием их нужно сверить с офисами своего университета (в UI и в каждом шаблоне есть пометка).
Ключевые слова — на английском, русском и казахском. `flask seed` переносит их в таблицы `university_forms`
и `faq_entries` (по `code`: изменённые строки обновляются, удалённые из файла — деактивируются) и генерирует
для каждой формы DOCX-шаблон, который хранится в БД (`file_data`). Чтобы поменять данные — правим файл и
снова запускаем `flask seed`.

**Поиск** (`ai/search.py`, без API и БД): нормализация текста, стоп-слова (RU/KZ/EN), сравнение слов по
общему префиксу (окончания не мешают: «справку» = «справка», но «transfer» ≠ «transcript»), веса полей:
keywords 4, title 3, category 2, description 1, бонус за точное слово и за фразу целиком. Форма попадает в
выдачу, только если запрос совпал с keyword/title/category. Пустой запрос → 400; запрос из одних
«служебных» слов («I need a form») → просьба уточнить; ничего не найдено → сообщение + категории.

## Деплой: Render + Neon
1. **Neon**: создать проект → скопировать connection string (`postgresql://…?sslmode=require`).
2. **Render** → New → Web Service → репозиторий, Runtime **Docker** (Dockerfile уже есть).
3. Environment: `APP_ENV=production`, `SECRET_KEY` (64 hex-символа), `DATABASE_URL` (строка Neon),
   `SEED_STAFF_PASSWORD`, `SEED_ADMIN_PASSWORD`, при желании `GEMINI_API_KEY`.
4. Deploy. Entrypoint применит миграции и seed, затем gunicorn слушает `$PORT`.
Можно использовать и Render PostgreSQL — достаточно подставить его Internal Database URL.

## AI-архитектура (`ai/`)
| Функция | Возвращает |
|---|---|
| `classify(text)` | `{type, confidence}` (+ `method`) |
| `extract(text, doc_type)` | `{field: {value, state}}` |
| `summarize(text)` | `[bullets]` |

- **rules** (по умолчанию): ключевые слова и regex на RU/KZ/EN. Детерминированно, офлайн, тесты без API-ключа.
- **llm** (если задан `GEMINI_API_KEY`): ответ проверяется; при ошибке API или невалидном ответе — fallback на rules.
  Значения полей, которых нет в тексте документа, отбрасываются; пункты summary с числами, которых нет в тексте, удаляются.
- Уверенность ниже порога → тип `other`. Метод (`rules`/`llm`) сохраняется в БД.

### Gemini Vision: сканы и фото (`ai/vision.py`)
- Документы (US2) и вложения запросов (US8) принимаются в форматах PDF, DOCX, **JPG и PNG**.
- PDF/DOCX с текстовым слоем читаются напрямую (Gemini не вызывается). Фото и PDF-сканы без текста
  отправляются в Gemini, который **дословно** переписывает текст (без перевода и исправлений).
- Этот текст проходит обычный конвейер: классификация (US3), извлечение полей (US4, значения должны
  дословно встречаться в тексте), summary (US5), проверка заполненной формы (US9), маршрутизация (US11), поиск (US15).
- `documents.text_source`: `file` — текстовый слой, `vision` — прочитано Gemini Vision (в UI значок «📷 Read by Gemini Vision»).
- Без `GEMINI_API_KEY` фото сохраняется, но помечается как нечитаемое с понятным сообщением.
- Лимит для Vision — 14 МБ на файл (ограничение Gemini на встроенные файлы в запросе).
- Summary в режиме rules — экстрактивный: каждый пункт — предложение из самого документа.

Типы: `certificate`, `application_form`, `request`, `transcript`, `id_document`, `internal_form`, `other`.
Тип определяется по ключевым словам на трёх языках; слова из заголовка (первые короткие строки) весят вдвое.
Уверенность = перевес над вторым по счёту типом × объём улик, поэтому длинные документы, где упоминается много
тем, не сваливаются в `other`. Ничья между двумя типами → `other`.
Поля по типам — `ai/schema.py` (`FIELD_SCHEMAS`).

## API
Все ответы JSON, ошибки — `{"error": "..."}`. Всё, кроме auth, требует входа (иначе 401);
чужой документ → 404.

| Метод | URL | Описание |
|---|---|---|
| POST | `/api/register` | `{full_name, email, password, role: student\|applicant}` → 201 + код на почту (вход не выполняется); 400 некорректные данные; 409 email занят; 503 письмо не отправлено |
| POST | `/api/verify-email` | `{email, code}` → 200 и вход; 400 неверный/истёкший код; 429 превышены попытки |
| POST | `/api/resend-code` | `{email}` → 200; 429 слишком рано |
| POST | `/api/login` | `{email, password}` → 200 / 401; 403 `verification_required`, если email не подтверждён |
| POST | `/api/logout` | выход |
| GET | `/api/profile` | пользователь, статистика документов, 5 последних документов |
| PATCH | `/api/profile` | `{full_name}` (email и роль не меняются) |
| POST | `/api/profile/password` | `{current_password, new_password}` |
| POST | `/api/onboarding/complete` | отметить тур пройденным |
| GET | `/api/me` | текущий пользователь |
| POST | `/api/documents` | multipart `file` (PDF/DOCX/JPG/PNG ≤ 20 MB, проверка сигнатуры; сканы и фото — Gemini Vision) → 201 + классификация + поля |
| GET | `/api/documents?q=` | мои документы, кратко (без текста); `q` — поиск по имени и тексту |
| GET | `/api/documents/<id>` | детали: текст, классификация, поля, summary |
| DELETE | `/api/documents/<id>` | удалить документ и все результаты |
| GET | `/api/documents/<id>/file` | оригинал из БД; браузер без входа → редирект на `/login` |
| PATCH | `/api/documents/<id>/fields` | `{"fields": {"issue_date": "15.09.2026"}}` → state `corrected` (пустое значение → `missing`) |
| POST | `/api/documents/<id>/review` | «Mark as reviewed» |
| POST | `/api/documents/<id>/summary` | создать/пересоздать summary (422, если нет текста) |
| GET | `/api/documents/<id>/summary` | получить summary (404, если ещё нет) |
| GET | `/api/forms?category=` | каталог форм + категории |
| GET | `/api/forms/search?q=` | US6: формы по описанию (до 5, лучшие первыми); 400 пустой/слишком длинный запрос; `results: []` + `message`, если ничего не найдено |
| GET | `/api/forms/<id>` | одна форма |
| GET | `/api/forms/<id>/file` | DOCX-шаблон формы из БД |

## Схема БД
```
users ──1:1── email_verifications
users ──< documents ──┬── document_classifications (1:1)
                      ├──< extracted_fields
                      └── document_summaries (1:1)
departments ──< university_forms
faq_entries  (form_codes → university_forms.code)
```
- `users`: UUID, `email` UNIQUE + CHECK lower, `role` ENUM(student, applicant, staff, admin), `email_verified_at`, `onboarded_at`.
- `email_verifications`: один активный код на пользователя (UNIQUE user_id), `code_hash`, `expires_at`, `attempts`, `sent_at`.
- `documents`: `file_data` BYTEA (оригинал), `sha256`, `status` ENUM(uploaded, processed, failed), `reviewed_at`; FK ON DELETE CASCADE.
- `document_classifications`: CHECK на допустимые типы и `0 ≤ confidence ≤ 1`.
- `extracted_fields`: UNIQUE(document_id, field_name); CHECK `state <> 'missing' OR value IS NULL` — «missing» не может иметь значение.
- `document_summaries`: `bullets` JSONB.
- `university_forms`: `code` UNIQUE, `keywords` JSONB, DOCX в `file_data` BYTEA; CHECK «есть ссылка или файл»; `is_active`.
- `faq_entries`: `code` UNIQUE, `question`, `answer`, `keywords`/`form_codes` JSONB, `is_active`.
- Индексы: `ix_users_email`, `ix_documents_user_id`.

## Структура
```
├── app.py                 # точка входа (flask / gunicorn)
├── config.py              # Development / Testing / Production
├── uniflow/               # Flask-приложение
│   ├── __init__.py        # create_app()
│   ├── models.py          # SQLAlchemy-модели
│   ├── auth.py            # US1
│   ├── documents.py       # US2–US5 API
│   ├── services.py        # конвейер: текст → классификация → поля; summary
│   ├── files.py           # проверка сигнатуры, извлечение текста (в памяти)
│   ├── verification.py    # коды подтверждения email
│   ├── mailer.py          # отправка почты (smtp / console / memory)
│   ├── profile.py         # профиль и онбординг API
│   ├── forms.py           # US6: поиск и скачивание форм
│   ├── knowledge.py       # US6: seed форм/FAQ, генерация DOCX
│   ├── knowledge_data.py  # US6: подготовленные формы и вопросы-ответы
│   ├── errors.py, pages.py, cli.py (flask seed)
├── ai/                    # schema, rules, llm, service, search, semantic, vision (fallback + валидация)
├── migrations/            # Alembic
├── templates/, static/    # UI в стиле UniFlow
├── tests/                 # pytest: test_us1…test_us6, verification, profile/onboarding, legacy, platform
├── design/                # исходный макет
├── Dockerfile, docker-compose.yml, docker/
└── .env.example
```


## US8 — отправка запроса
| Метод | URL | Описание |
|---|---|---|
| GET | `/api/requests/requirements?form=CODE` | что нужно приложить (слоты) |
| POST | `/api/requests` | multipart: `form_code`, `comment`, `file:form`, `file:<key>`, `file:extra`… или `doc:<slot>` (id из «My documents») → 201 + подтверждение |
| GET | `/api/requests`, `/api/requests/<id>` | мои запросы / детали |
| GET | `/api/requests/<id>/attachments/<n>` | скачать вложение |

Правила: только после входа, только student/applicant; все обязательные документы формы
(`university_forms.required_documents`, данные — `REQUIRED_DOCUMENTS` в `knowledge_data.py`) + сама форма;
PDF/DOCX/JPG/PNG с проверкой сигнатуры; ≤ 20 МБ на файл, ≤ 10 файлов, ≤ 50 МБ на запрос.
Если хоть одна проверка не прошла — ничего не сохраняется. Таблицы `requests` (номер `REQ-000001`, статус,
офис из формы) и `request_attachments` (файлы в BYTEA, один файл на обязательный слот).

## US9 — проверка недостающей информации
Перед отправкой UniFlow читает заполненную форму (DOCX/PDF, а также фото или скан — через Gemini Vision) и проверяет каждую строку шаблона
(`university_forms.fields` + общий заголовок + Date): пустые строки, удалённые строки, неверный формат
(email, телефон, Student ID, дата, число копий), приложен шаблон другой формы. Поля с «(optional)»,
«(if any)», «(if known)» можно не заполнять. Нет подписи / другое имя / скан-фото → только предупреждение.
- `POST /api/requests/check` — тот же multipart, что и отправка: все проблемы сразу (`issues`, `warnings`,
  куда уйдёт запрос), ничего не сохраняется. Кнопка **Check before submitting** на `/requests/new`.
- `POST /api/requests` при проблемах в форме → **422** с тем же списком `issues`.
- Логика: `ai/form_check.py` (чистая функция).

## US10 — уведомления
- Каждая смена статуса пишется в `request_status_changes` и создаёт уведомление (`notifications`):
  в приложении (🔔 со счётчиком, страница `/notifications`) и на почту. Ошибка почты не блокирует смену статуса.
- `needs_info` — «Action required», заметка для студента обязательна. Переходы:
  submitted → in_review / needs_info / approved / rejected; approved и rejected — финальные.
- API: `GET /api/notifications`, `GET /api/notifications/unread-count`, `POST /api/notifications/<id>/read`,
  `POST /api/notifications/read-all`; для staff/admin — `PATCH /api/staff/requests/<id или REQ-номер>/status`
  `{"status", "note"}`.
- Пока нет страниц сотрудника (US13), статус для демо меняется командой:
  ```bash
  docker compose exec web flask request-status REQ-000001 in_review
  docker compose exec web flask request-status REQ-000001 needs_info --note "Attach a clearer ID copy"
  ```

## US11 — автоматическая маршрутизация
- Таблица `routing_rules`: приоритет, условия (код формы, категория, ключевые слова) и отдел. Правила
  проверяются по приоритету, срабатывает первое подходящее; если ничего не подошло — `DEFAULT_ROUTE` (DESK).
  Подробнее об отделах и правилах — раздел «Отделы и маршрутизация» ниже.
- Seed создаёт правило на каждую форму (её офис) + правила по категориям + правила по содержанию для новой
  формы **GENERAL** («General application», свободное заявление): общежитие → Student Housing, оплата →
  Finance, экзамены → Academic Affairs, армия → Military Department, пароль/аккаунт → IT и т. д. (RU/KZ/EN,
  слова сравниваются по основе).
- Текст для маршрутизации: комментарий + ответы в полях самой формы (общий заголовок с email/телефоном
  не учитывается). Решение сохраняется: `requests.routing_rule_id`, `requests.routing_reason`;
  показывается в подтверждении, в деталях запроса и в предпросмотре проверки.
- Логика: `ai/routing.py` (чистая функция). Правила редактирует администратор — US14.

## US13 и US14

После запуска `docker compose up --build` откройте http://localhost:5000.
Для продолжения работы с БД US12 используйте прежнее имя проекта Docker Compose
(`docker compose -p ИМЯ_ПРОЕКТА up --build`) и прежний локальный файл .env,
если он использовался. При другом имени Compose создаёт отдельный том данных.

* Сотрудник: **Incoming requests** (`/staff/requests`). Отфильтруйте заявки по
  отделу или статусу, откройте заявку по номеру, скачайте вложения или измените
  статус. При выборе Needs information укажите сообщение студенту.
* Администратор: **Document workflows** (`/admin/workflows`). Добавьте правило
  либо откройте существующее. Укажите отдел, приоритет и хотя бы одно условие.
  При совпадении нескольких правил срабатывает первое по приоритету (меньшее
  число раньше), затем по ID. Снятие Active отключает правило. Новый маршрут
  применяется при следующей подаче, ранее назначенные отделы сохраняются.
* Проверка обеих историй: `docker compose run --rm web pytest tests/test_us13_us14_workflows.py`.

## Document analytics

Document administrators can open **Analytics** (/admin/analytics) to view reviewed,
processed documents linked to requests with at least one status change. Date filters
use the processing date, and **Export CSV** downloads the visible period's totals.
The dashboard summarizes counts by detected document type, department, request
status and processing period, plus average upload-to-classification time. Department
and status are attributed from the most recently submitted request using the document.
Current backlog counts submitted, in-review and needs-information requests by department.

## Student administration and request status display

Document administrators can open Students (/admin/students) to search student accounts,
review uploaded documents and submitted requests, and create university student
accounts. Deleting a student requires entering the student's email and removes their
account and related documents, requests and notifications.

Student request details show a clear status explanation for waiting, under review,
action needed, approved and rejected requests. The request history shows office notes
and status changes. Staff can continue to process requests in Incoming requests.

## Профиль студента и автозаполнение форм
- Поля профиля: `student_id` (6–12 цифр), `faculty`, `program`, `year_of_study` (1–7), `phone`. `PATCH /api/profile`
  принимает любые из них вместе с `full_name`; пустое значение очищает поле. `GET /api/profile/options` — факультеты университета.
- Профиль заполнен (`profile_complete`), если заполнены все поля; у абитуриента — только телефон.
- **Автозаполнение (US6):** `GET /api/forms/<id>/file?autofill=1` отдаёт тот же DOCX-шаблон, но строки «Full name»,
  «Student ID», «Faculty / program, course (year)», «Phone», «Email» уже заполнены из профиля
  (файл `<code>_filled.docx`). Остальные строки формы студент заполняет сам. Заполненная строка выглядит так же,
  как заполненная вручную, поэтому проверка US9 читает её без изменений. Все ссылки «Download template» ведут на автозаполнение.

## Персональный чек-лист документов (`/checklist`)
Студент выбирает цель — UniFlow показывает, какие документы для неё готовы, с какими есть проблемы и каких нет.
- **Цели** (`uniflow/checklist_data.py`): поступление (ADMISSION), академический отпуск, общежитие, перевод,
  справка для военкомата, скидка. Пункты цели = заполненная форма + `REQUIRED_DOCUMENTS` этой формы (US8).
  Абитуриенту первой показывается цель «Поступление», студенту — студенческие цели.
- **Сопоставление** (`ai/checklist.py`, без Flask и БД): документ подходит пункту по типу из US3 и ключевым словам
  в тексте или имени файла (так аттестат отличается от сертификата ЕНТ и медсправки). Каждый документ — не больше
  чем в одном пункте. Студент может выбрать документ вручную (`PUT /api/checklist/<goal>/items/<item>`).
- **Проверки каждого документа:**
  - читается ли файл (US2, сканы и фото — Gemini Vision);
  - **ФИО совпадает с профилем** — в любом порядке, кириллицей или латиницей («МЫРЗАҒАЛИ АҚСЛУ» = «Myrzagali Akslu»),
    с небольшими различиями в написании;
  - удостоверение не просрочено (`expiry_date`), медсправка не старше 180 дней (`issue_date`);
  - заполненная форма проходит проверку US9.
- Статусы: ✅ Ready / ⚠ Check it (есть проблемы, они перечислены) / ✕ Missing. Прогресс в процентах — на карточке
  цели и в чек-листе. Загрузить документ можно прямо из чек-листа.
- Когда всё готово, «Submit the request» открывает US8 с уже прикреплёнными документами
  (`/requests/new?form=CODE&docs=slot:id,...`).
- API: `GET /api/checklist` (цели с прогрессом), `GET /api/checklist/<goal>`, `PUT /api/checklist/<goal>/items/<item>`
  `{"document_id": "..." | null}`.

## US15 Semantic search (`/search`, `GET /api/search`)

One search box over public regulations (FAQ), forms and the signed-in user's own
documents. Ranking blends keyword match, a multilingual concept thesaurus
(`ai/thesaurus.py`, EN/RU/KZ) and character n-gram TF-IDF (`ai/semantic.py`), so
"how do I extend my study deadline" finds academic leave, retakes and payment
plans. Results show relevance, an excerpt with marked words and why they matched.
Empty query -> 400 message; no hits -> "No results found"; not logged in -> 401 /
redirect to login. Add words to `CONCEPTS` in `ai/thesaurus.py` to teach it more.
Tests: `tests/test_us15_search.py`, `tests/test_us14_routing_rules.py`.

## US16: ответ студента и отделы сотрудников (миграция `0011`)

**Ответ на «Needs information».** Сотрудник возвращает запрос с сообщением → студент видит в *My requests*
блок «The office asks» и отвечает прямо там: текст и/или исправленная форма и/или недостающие документы.
- `POST /api/requests/<id>/reply` (multipart): `message`, `file:form` (исправленная форма — снова проверяется US9,
  при ошибках `422`), `file:extra` / `doc:extra` (до 5 файлов). Нужно сообщение или хотя бы один файл.
- Только владелец запроса и только в статусе `needs_info` (иначе `409`). Исходные вложения не меняются —
  новые файлы добавляются с пометкой «(reply)».
- Запрос автоматически возвращается в `in_review`, в истории появляется событие «Your answer / Student answered»,
  сотрудник, который запросил информацию, и сотрудники отдела получают уведомление (🔔 + email) со ссылкой на заявку.

**Отделы сотрудников.** `users.department_id`:
- сотрудник с отделом видит в *Incoming requests* только заявки своего отдела; чужие заявки, их вложения и смена
  статуса через API → `404`;
- сотрудник отдела **Advising Desk** (`DESK`) видит все заявки и может **переслать** заявку в любой отдел
  (кнопка *Forward*, статус не меняется, студент и новый отдел получают уведомление). Администратор видит всё;
- сотрудник другого отдела может только **вернуть** чужую заявку в Advising Desk с пояснением;
- сотрудник без отдела не видит ни одной заявки, пока администратор не назначит ему отдел;
- назначение: страница администратора **Staff** (`/admin/staff`) или `flask staff-office EMAIL REG`
  (`desk` — Advising Desk, `none` — без отдела).
- В development `flask seed` создаёт по сотруднику на каждый отдел (см. «Демо-аккаунты» в разделе Seed);
  `staff@uniflow.edu` работает в Advising Desk.

Тесты: `pytest tests/test_us16_reply_and_offices.py`.

## Отделы и маршрутизация (миграция `0012`)

**12 отделов** (`uniflow/cli.py`, `DEPARTMENTS`):

| Код | Отдел | Решает | Формы |
|---|---|---|---|
| DESK | Advising Desk | справки с места учёбы (в т.ч. для соцвыплат), дубликат студенческого; разбор спорных заявок | CERT-STUDY, CERT-SOCIAL, ID-DUPLICATE |
| REG | Registrar's Office | транскрипт, ошибки в оценках, учебные записи, регистрация на курсы, отказ от дисциплины, смена фамилии, архивные справки | TRANSCRIPT, COURSE-REG\*, COURSE-WITHDRAW, PERSONAL-UPDATE, ALUMNI-ARCHIVE |
| ACAD | Academic Affairs | пересдача F и FX, летний семестр, медицинские справки, расписание, академическая мобильность | RETAKE, FX-REQUEST\*, EXAM-SUMMER\*, MED-SUBMIT\*, INT-EXCHANGE, INT-AGREEMENT, INT-DOUBLE |
| MIL | Military Department | справка в военкомат, воинский учёт, отсрочка | MIL-CERT |
| IT | IT Services | студенческий портал, почта, Wi-Fi, пароль | — (свободное заявление) |
| DEAN-ENS / DEAN-BS / DEAN-LSS / DEAN-EH | деканаты 4 факультетов | академ. отпуск, выход, перевод, восстановление, отчисление, апелляция оценки — только своих студентов | ACAD-LEAVE, LEAVE-RETURN, TRANSFER, REINSTATE, WITHDRAW, GRADE-APPEAL |
| ADM | Admissions Office | абитуриенты | ADMISSION |
| FIN | Finance and Accounting | рассрочка, скидка, возврат, задолженность | TUITION-INSTALL, DISCOUNT |
| DORM | Student Housing | заселение, переселение, выселение | DORM |

У деканата есть `departments.faculty`. Цель правила `STUDENT_DEAN` (`routing_rules.to_student_dean`) — деканат
факультета из профиля студента (`users.faculty`); факультет сохраняется в заявке (`requests.faculty`), поэтому
смена факультета в профиле не переносит старые заявки.

**Маршрутизация** (`ai/routing.py`, чистая функция):
- правило формы → её отдел, уверенность `high`; форма деканата → деканат студента (`high`), а если факультет
  не заполнен — DESK (`low`);
- свободное заявление (GENERAL) — по словам: сначала прямое совпадение ключевых слов, если его нет — слова того же
  смысла из словаря `ai/thesaurus.py`. Два разных слова — `medium`, одно слово или совпадение по смыслу — `low`;
- слова указывают на **несколько отделов** → DESK (`low`), а не правило с меньшим приоритетом;
- правило по категории — `medium`; ничего не подошло — DESK (`low`).
- В заявке сохраняются отдел, правило, причина (`routing_reason`, понятным языком) и уверенность
  (`routing_confidence`). Студент видит причину, сотрудник — причину, уверенность и факультет.
- В редакторе правил (`/admin/workflows`) у отдела есть вариант «Dean's Office of the student's faculty».

**Миграция данных `0012`:** сотрудники без отдела (старый Advising desk) → DESK; заявки DEAN → деканат факультета
студента (если факультет неизвестен — DESK); сотрудники DEAN → без отдела (назначить в нужный деканат на `/admin/staff`);
правила и формы DEAN → «деканат студента»; справки и студенческий → DESK; правило «General: documents» удаляется
(`flask seed` добавит «General: certificates» и «General: records»).

Тесты: `pytest tests/test_us11_routing.py tests/test_us14_routing_rules.py tests/test_us16_reply_and_offices.py`.

## Расширение каталога форм (миграция `0013`)

**12 новых форм** и 4 категории (Registration, Health, International, Student Services) — таблица отделов выше.
\* — формы, которые подаются **не через UniFlow**: `submission_method` = `university_portal` (FX-REQUEST,
COURSE-REG, EXAM-SUMMER — в студенческом портале университета) или `external_form` (MED-SUBMIT — онлайн-форма университета). Для них нет
шаблона и кнопки «Submit online»: карточка объясняет, где подавать, сервер отвечает `409` на попытку подать.
У формы может быть `deadline` — сроки подачи. У FX-REQUEST, EXAM-SUMMER, COURSE-REG, COURSE-WITHDRAW и GRADE-APPEAL
они взяты из типового академического календаря 2026–2027 — **сверять с календарём своего университета и обновлять каждый год**;
у MED-SUBMIT — 3 рабочих дня после выдачи справки (требует подтверждения).

Отклонение заявки (`rejected`) требует причину — как и запрос информации (`needs_info`).

- RETAKE теперь только для F (повторное прохождение курса); FX — FX-REQUEST, лето — EXAM-SUMMER.
- Правила: «General: international» (обмен, за рубежом, двойной диплом → ACAD); апелляция → деканат студента;
  смена фамилии и отказ от дисциплины → REG; больничный → ACAD; категории-фолбэки для 4 новых категорий.
- Фраза правила сильнее отдельного слова другого правила: «справка в военкомат» → MIL (а не спор с DESK из-за
  «справка»), «grade appeal» → деканат (а не REG из-за «grade»).
- Миграция `0013`: колонки `university_forms.submission_method` (по умолчанию `uniflow`) и `deadline`; формам
  вне UniFlow не нужен файл. После миграции — `flask seed`.

Тесты: `pytest tests/test_us17_form_catalogue.py`.

## Сроки, отзыв заявки и рабочее место сотрудника (миграция `0014`)

Логика сроков — `uniflow/deadlines.py` (чистые функции, рабочие дни Пн–Пт без праздников РК; праздник в выходной
переносится на следующий рабочий день; список праздников — `FIXED_HOLIDAYS`, **сверять каждый год**).

**1. Периоды приёма форм** (`university_forms.windows`). У FX-REQUEST, EXAM-SUMMER, COURSE-REG, COURSE-WITHDRAW и
GRADE-APPEAL — периоды из типового академического календаря 2026–2027. На карточке: «Open … until …», «Not open yet …»
или «Closed …»; за 3 дня до конца — предупреждение. Вне периода форма **не принимается**: нет кнопки подачи,
`/api/requests/requirements` и `POST /api/requests` отвечают `409` с ближайшим периодом.

**2. Срок ответа офиса** (`requests.due_date`). 5 рабочих дней с подачи; 7 — для форм деканата, поступления,
обмена и архивной справки (`LONG_PROCESSING` в `knowledge_data.py`, `university_forms.processing_days`).
- «Needs information» останавливает срок офиса: студент отвечает за 5 рабочих дней (`requests.reply_by`);
  после ответа у офиса 3 рабочих дня. Переслана в другой офис — у него минимум 3 рабочих дня.
- Студент видит срок в «My requests», сотрудник — в списке и на странице заявки (просрочено — красным).
- **`flask deadlines`** — запускать раз в день (cron, например `0 9 * * 1-5 docker compose run --rm web flask deadlines`):
  напоминание студенту за 1 рабочий день до `reply_by`; офису — о просроченных заявках и о студентах, которые не
  ответили. Каждое напоминание отправляется один раз (`requests.reminders_sent`).

**3. Отзыв заявки.** Студент может отозвать заявку в статусе submitted / in review / needs information
(`POST /api/requests/<id>/withdraw`, причина — по желанию). Статус `withdrawn` финальный, офис получает
уведомление, сотрудник не может поставить его сам. Отклонение (`rejected`) требует причину.

**4. Рабочее место сотрудника.** В меню staff/admin нет разделов студента (Documents, My checklist, My requests,
My history, Getting started); эти страницы перенаправляют в «Incoming requests». `/profile` у сотрудника открывает его
собственный профиль (см. «Аккаунты сотрудников и администратора»).
- Список: счётчики Open / Overdue / Waiting for the student / Finished, поиск по номеру, студенту и форме,
  фильтр офиса (Advising Desk), сначала самые срочные, бейдж срока у каждой заявки.
- Страница заявки: карточка студента, причина маршрутизации, **результат проверки формы** (сохраняется при
  подаче: `requests.check_summary`), файлы, история, срок, решения кнопками с подсказками.

Тесты: `pytest tests/test_us18_deadlines.py`.

## Аккаунты сотрудников и администратора (миграция `0015`)

**Профиль** (`/profile` для staff и admin, пункт «My profile» в меню и клик по имени в шапке):
- данные: имя, должность (`users.job_title`), рабочий телефон, email (меняет администратор), отдел, дата последнего входа;
- смена пароля; если пароль задал администратор (`users.must_change_password`), UniFlow сначала открывает профиль;
- «My work»: заявки, которые я веду, мои решения за 30 дней (approved / rejected / asked for info / forwarded);
- блок отдела: open / nobody handles yet / overdue / waiting / finished, коллеги по отделу;
- «What you can do»: возможности роли (офис, Advising Desk с границами, администратор);
- у администратора «System overview»: студенты/абитуриенты/сотрудники, просроченные заявки, **отделы без сотрудников**,
  сотрудники без отдела, аккаунты с временным паролем.

**Работа в офисе:**
- **Take it / Give back** (`requests.assigned_to_id`): кто ведёт заявку; вкладка «Handled by me» во входящих.
  Кто первым меняет статус, тот и ведёт заявку. При пересылке в другой офис ответственный сбрасывается;
- при деактивации сотрудника или переводе в другой отдел его открытые заявки возвращаются в очередь офиса.

**Advising Desk: видит всё, решает своё.**
- решает по заявкам DESK (справки, дубликат студенческого), по заявкам без маршрута и по заявкам офисов, где
  в UniFlow ещё никого нет (как и раньше, уведомления таких офисов приходят в DESK);
- заявки других офисов открываются **только для чтения**: маршрутизация, комментарий, статус, история, срок,
  предупреждения проверки формы. Без файлов, без заполненных полей формы и без телефона студента.
  Менять статус и брать заявку нельзя (`403`), скачивать вложения нельзя (`404`);
- **Forward** в правильный офис, как раньше, и **Remind the office**: уведомление сотрудникам офиса, раз в день на заявку;
- **Student lookup** (`/staff/students`): поиск студента или абитуриента по имени, email или ID; карточка с
  факультетом, программой, курсом и списком заявок (офис, статус, срок, кто ведёт). Документов и телефона в ней нет.

**Администратор:**
- **Team** (`/admin/staff`): сотрудники и администраторы; создать (в том числе второго администратора), сменить отдел,
  изменить имя, email и должность, сбросить пароль (временный), деактивировать/вернуть. Нельзя деактивировать себя
  и последнего администратора. Аккаунты не удаляются: в истории решений остаётся имя;
- **Students & applicants** (`/admin/students`, вкладки): создание студента сразу с факультетом и программой
  (обязательно), ID, курсом и телефоном; редактирование профиля и email, сброс пароля, деактивация;
  **зачисление абитуриента** (новая университетская почта + ID, факультет, программа; документы и заявки сохраняются);
- деактивированный аккаунт не может войти, его текущая сессия завершается, уведомления офиса он не получает.

**CLI:** `flask set-password EMAIL [--temporary]` (если единственный администратор забыл пароль),
`flask accounts [--role staff]` (обзор аккаунтов в базе).

**Проверка email (US1).** Аккаунты из `flask seed`, созданные администратором и демо-аккаунты подтверждены
без кода (они доверенные). Счётчик попыток ввода кода теперь блокирует строку (`SELECT … FOR UPDATE`), поэтому
параллельные запросы не обойдут лимит в 5 попыток.

Тесты: `pytest tests/test_staff_accounts.py tests/test_platform.py tests/test_us16_reply_and_offices.py tests/test_us18_deadlines.py`.

## Языки интерфейса: English, Русский, Қазақша (миграция `0016`)

Переключатель **EN / RU / KZ** есть на каждой странице (шапка, страницы входа и главная). Язык выбирается так:
cookie `lang` (переключатель, `/lang/<code>`) → язык браузера (`Accept-Language`) → английский. Выбор сохраняется
в `users.language`, поэтому при входе с другого устройства язык восстанавливается, а **уведомления и письма
пишутся на языке получателя**, а не того, кто нажал кнопку (`notify()` получает заголовок и текст как функции и
вызывает их внутри `force_locale(user.language)`).

**Как устроено** (Flask-Babel не нужен):
- `l10n/` — без Flask: текущий язык в `contextvars`, `_()`, `ngettext()`, `N_()`, `force_locale()`.
  Ключ перевода — английский текст; каталоги `l10n/catalogs/ru.json` и `kk.json`
  (`{"Save": "Сохранить", "%(num)d file": ["%(num)d файл", "%(num)d файла", "%(num)d файлов"]}`).
  Множественное число: русский — 3 формы, казахский — 1 («2 файл»). Нет перевода → показывается английский.
- Плейсхолдеры везде `%(name)s` (Python, Jinja, JavaScript) — один каталог на всё.
- Шаблоны: `{{ _("Text") }}`, `{{ _("Due %(date)s", date=d) }}` (Jinja i18n, newstyle — значения экранируются).
  Литеральный `%` в шаблонных текстах пишется `%%`. Данные (название отдела, формы, факультета) переводятся через
  `tr(value)`, а не `_()`: `_()` в шаблоне возвращает Markup, `tr()` — обычную строку, которую Jinja экранирует.
- JavaScript: `/i18n/<code>.js` определяет `t('Text', {vars})` и `tn(one, many, n)` только с теми текстами, которые
  есть в `static/*.js` и во встроенных `<script>`; даты форматируются с `window.UF_LOCALE` (`ru-RU`, `kk-KZ`, `en-GB`).
- В базе всё по-прежнему **на английском** (названия отделов и форм, причина маршрутизации, заметки истории,
  ошибки обработки документов, результат проверки формы). Переводится при показе (`uniflow/i18n_text.py`:
  `routing_reason`, `history_note`, `check_message`, `document_error`). Поэтому смена языка не ломает
  маршрутизацию по деканатам (факультет в профиле — всегда каноническое английское название из списка), поиск
  (индекс строится по английскому каталогу, переводится только выдача) и проверку формы.
- Поиск понимает запросы на всех трёх языках независимо от языка интерфейса (`ai/thesaurus.py`).
- Сгенерированные DOCX-шаблоны форм остаются на английском (их строки читает проверка US9).

**Проверка переводов:** `python -m l10n.check` собирает все тексты (Python, шаблоны, JS и данные каталога:
формы, FAQ, отделы, факультеты, цели чек-листа, типы документов, понятия поиска) и сообщает о непереведённых
текстах, расхождении плейсхолдеров, неверном числе форм множественного числа. `python -m l10n.check --missing ru`
печатает недостающие тексты в виде JSON-заготовки. Тест `tests/test_i18n.py` падает, если что-то не переведено.

Добавить новый текст: обернуть в `_()` / `t()` → `python -m l10n.check --missing ru` → вписать переводы в
`ru.json` и `kk.json` → `pytest tests/test_i18n.py`.

## Правила маршрутизации: синхронизация с seed (миграция `0016`)

`routing_rules.is_default` — правило из `knowledge_data.py` (в том числе «Form: CODE» для каждой формы),
`routing_rules.customized` — администратор сохранил его в редакторе. `flask seed` теперь:
- добавляет новые правила из данных;
- **обновляет** правила по умолчанию, которые никто не редактировал (отдел, приоритет, условия; включает снова);
- выключает (не удаляет) правила по умолчанию, которых больше нет в данных;
- **не трогает** правила, отредактированные администратором, и правила, созданные вручную.
Итог печатается: `Routing rules: N added, N brought up to date, N switched off (no longer in the seed), N edited by an administrator kept`.

**Конфликты.** Правило, которое уводит форму в чужой отдел (например, тестовое «rule000» с приоритетом 0) или
никогда не срабатывает, показывается на `/admin/workflows` в блоке «Check these rules» с кнопкой выключения;
у отредактированного правила по умолчанию есть «Reset to default». То же из консоли:
`flask routing-check` (список) и `flask routing-check --deactivate` (выключить все такие правила).
После `flask seed` выводится предупреждение, если конфликты есть.

**`flask staff-office EMAIL OFFICE`** работает как страница Team: при переводе в другой отдел (или `none`)
открытые заявки, которые человек вёл в старом отделе, возвращаются в очередь этого отдела (сами заявки остаются
в своём отделе). Команда сообщает, сколько заявок освобождено.

Миграция `0016` также переименовывает факультет «SDU Business School» → «Business School» (отделы, профили, заявки).

Тесты: `pytest tests/test_i18n.py tests/test_routing_sync.py`.
