# IMAP-скрипты для почты Mail.ru (чеки «Платформа ОФД»)

Набор Python-скриптов для работы с почтой Mail.ru **напрямую по IMAP**
(без браузера, Selenium, капчи и VK ID).

Основная задача: собрать все письма-чеки от **«Платформа ОФД»**
(`noreply@chek.pofd.ru`) из папки «Чеки» (`INBOX/Receipts`) и разложить их
по папкам с ID курса:

```
pofd_checks\<id курса>\check_<дата>_<сумма>.html
pofd_checks\<id курса>\check_<дата>_<сумма>.pdf
```

Чеки без ID курса (обычные кассовые чеки, «Чек + подарок» и т.п.)
складываются в `pofd_checks\unknown\`.

---

## Содержание

1. [Структура проекта](#структура-проекта)
2. [Быстрый старт](#быстрый-старт)
3. [Настройка `.env` и пароля приложения](#настройка-env-и-пароля-приложения)
4. [Основной скрипт: `pofd_check_to_pdf.py`](#основной-скрипт-pofd_check_to_pdfpy)
5. [Общий модуль: `pofd_common.py`](#общий-модуль-pofd_commonpy)
6. [Как определяется ID курса, дата и сумма](#как-определяется-id-курса-дата-и-сумма)
7. [Формат результата](#формат-результата)
8. [Повторный запуск и дубли](#повторный-запуск-и-дубли)
9. [Тесты](#тесты)
10. [Отдельный парсер `parser.py`](#отдельный-парсер-parserpy)
11. [Окружение и зависимости](#окружение-и-зависимости)
12. [Частые проблемы](#частые-проблемы)
13. [Что НЕ используется: Selenium](#что-не-используется-selenium)

---

## Структура проекта

```
C:\workspace\mail_scraper\
├── .env                     # секреты: логин, пароль приложения (в .gitignore!)
├── .env_example             # шаблон .env с заглушками (в git)
├── .gitignore
├── pytest.ini               # конфигурация pytest (testpaths = tests)
├── requirements.txt         # зависимости проекта
├── requirements-dev.txt     # + pytest, pytest-cov
├── .venv\                   # виртуальное окружение Python 3.14.6
├── tests\
│   ├── conftest.py               # добавляет imap\ в sys.path
│   ├── test_pofd_common.py       # тесты утилит pofd_common.py
│   └── test_pofd_check_to_pdf.py # тесты основного скрипта
└── imap\
    ├── pofd_common.py       # общие настройки и утилиты (IMAP, разбор чека)
    ├── pofd_check_to_pdf.py # ОСНОВНОЙ скрипт: скачать чеки → HTML + PDF по курсам
    ├── parser.py            # отдельный, самостоятельный парсер почты (другой сценарий)
    ├── instructions.md      # заметки по подходам к IMAP (справочно)
    ├── parser.log           # лог работы parser.py (в .gitignore)
    ├── processed.json       # состояние parser.py (в .gitignore)
    ├── attachments\         # вложения, которые сохраняет parser.py (в .gitignore)
    └── pofd_checks\         # РЕЗУЛЬТАТ: чеки по <id курса>\ и unknown\ (в .gitignore)
```

---

## Быстрый старт

Из корня проекта (`C:\workspace\mail_scraper`):

```powershell
.\.venv\Scripts\python.exe imap\pofd_check_to_pdf.py
```

Скрипт:
1. подключается к `imap.mail.ru:993` (SSL) с логином/паролем приложения из `.env`;
2. открывает папку `INBOX/Receipts` (в веб-интерфейсе — «Чеки»);
3. находит все письма от `noreply@chek.pofd.ru`;
4. для каждого письма сохраняет HTML-тело и PDF-чек в `pofd_checks\<id курса>\`
   (или в `pofd_checks\unknown\`);
5. выводит итог: `Скачано новых: N, уже было: M`.

Пример вывода:

```
Найдено писем: 460
  [1/460] скачан: 234563\check_31.03.2025_468.00.pdf
  ...
Готово. Скачано новых: 16, уже было: 444
Папка результатов: C:\workspace\mail_scraper\imap\pofd_checks
```

---

## Настройка `.env` и пароля приложения

Файл `C:\workspace\mail_scraper\.env`:

```dotenv
login=ваш_ящик@mail.ru        # email аккаунта Mail.ru
app_password=...              # пароль для ВНЕШНЕГО ПРИЛОЖЕНИЯ (IMAP)
# my_password=...             # обычный пароль от почты (для IMAP НЕ подходит)
# login_app=...               # название приложения — для IMAP-входа НЕ используется
```

> ⚠️ Обычный пароль почты для IMAP **не принимается**:
> сервер вернёт `[AUTHENTICATIONFAILED] Application password is REQUIRED`.
> Нужен именно «пароль для внешнего приложения».

Как получить пароль приложения:
1. Войдите в веб-почту Mail.ru (капчу/подтверждение входа проходите вручную один раз).
2. Настройки → Безопасность → **Пароли для внешних приложений** → «Создать».
3. Тип доступа: «Полный доступ к Почте».
4. Скопируйте пароль (показывается один раз) и положите в `.env` → `app_password`.

Подробнее — в `imap\instructions.md` и
<https://help.mail.ru/mail/security/protection/external>.

`.env` добавлен в `.gitignore` проекта — в репозиторий не попадает.
Вместо него в git лежит `.env_example` с заглушками: скопируйте его в `.env`
и подставьте свои значения:

```powershell
Copy-Item .env_example .env
```

---

## Основной скрипт: `pofd_check_to_pdf.py`

**Путь:** `imap\pofd_check_to_pdf.py`

**Запуск:**

```powershell
C:\workspace\mail_scraper\.venv\Scripts\python.exe C:\workspace\mail_scraper\imap\pofd_check_to_pdf.py
```

**Что делает (по шагам):**

| Шаг | Функция | Описание |
|-----|---------|----------|
| 1 | `connect_mail()` | IMAP-подключение по `.env` |
| 2 | `search_pofd_ids(mail)` | `SELECT "INBOX/Receipts"` (readonly) + `SEARCH FROM "noreply@chek.pofd.ru"` |
| 3 | `fetch_message(mail, num)` | `FETCH (RFC822)` — письмо целиком |
| 4 | `save_receipt(msg)` | HTML-тело → текст → `parse_receipt()` → папка курса → HTML + PDF |
| 5 | итог | счётчики: скачано новых / уже было |

**Внутри `save_receipt(msg)`:**

- `get_html_body(msg)` — достаёт `text/html` часть письма (через IMAP — только она и есть);
- `html_to_text(html)` — грубый текст HTML (убирает теги, скрипты, `&nbsp;`, схлопывает пробелы);
- `parse_receipt(text)` — **ID курса**, **дата** (`дд.мм.гггг`) и **сумма** (`ИТОГ = ...`) → объект `Receipt`;
- `matching_bases(folder, base)` — проверка «такой чек уже есть?» (см. ниже);
- `next_free_base(folder, base)` — подбор свободного имени (`base`, `base_1`, `base_2`, …);
- `build_pdf(text, pdf_path, title)` — PDF через `reportlab` (A4, шрифт Arial для кириллицы).

**Возвращаемое значение `save_receipt`:**

- `(папка, имя_pdf)` — чек сохранён;
- `"skip"` — такой чек уже есть (пропуск);
- `None` — у письма нет HTML-тела (пропуск).

---

## Общий модуль: `pofd_common.py`

Содержит всё общее: пути, константы и утилиты.

### Настройки (константы)

| Имя | Значение | Назначение |
|-----|----------|------------|
| `BASE_DIR` | `...\mail_scraper\imap` | папка скриптов |
| `PROJECT_DIR` | `...\mail_scraper` | корень проекта |
| `ENV_PATH` | `...\mail_scraper\.env` | файл секретов |
| `OUT_DIR` | `...\mail_scraper\imap\pofd_checks` | **куда сохранять чеки** |
| `IMAP_HOST`, `IMAP_PORT` | `imap.mail.ru`, `993` | сервер IMAP (SSL) |
| `LOGIN_ENV_VAR` | `login` | переменная `.env` с email |
| `PASSWORD_ENV_VAR` | `app_password` | переменная `.env` с паролем приложения |
| `FOLDER` | `INBOX/Receipts` | папка «Чеки» |
| `SENDER` | `noreply@chek.pofd.ru` | отправитель чеков ОФД |
| `UNKNOWN_DIR` | `unknown` | папка для чеков без ID курса |

### Регулярные выражения

```python
COURSE_ID_RE      # «к курсу 120077»           → 120077
COURSE_ID_ALT_RE  # «(#120077-394359959-...»    → 120077  (запасной вариант)
DATE_RE           # «дд.мм.гггг»
SUM_RE            # «ИТОГ = 531.00»
```

### Функции

| Функция | Что делает |
|---------|------------|
| `decode_header_value(value)` | декодирует заголовок (RFC 2047), например `=?UTF-8?B?...?=` |
| `get_html_body(msg)` | HTML-часть письма (`text/html`) или `None` |
| `html_to_text(html_text)` | текст из HTML (грубо, для PDF и поиска полей) |
| `parse_receipt(text)` | → `Receipt(course_id, date, total)` |
| `safe_filename_part(s)` | убирает из строки опасные для имени файла символы |
| `matching_bases(folder, base)` | существующие основы файлов: `base`, `base_1`, `base_2`, … |
| `next_free_base(folder, base)` | свободная основа для `.html` + `.pdf` |
| `connect_mail()` | `imaplib.IMAP4_SSL` + логин из `.env` (или `SystemExit` с понятным сообщением) |
| `search_pofd_ids(mail)` | список номеров писем от ОФД (`SELECT` + `SEARCH`) |
| `fetch_message(mail, num)` | `email.message.Message` или `None` |

### `Receipt` (dataclass)

```python
Receipt(course_id="120077", date="21.12.2026", total="531.00")

receipt.folder_name   # "120077"   (или "unknown")
receipt.file_base     # "check_21.12.2026_531.00"
```

---

## Как определяется ID курса, дата и сумма

В тексте чека есть строка:

```
Электронный доступ к курсу 120077 для пользователя 394359959 (#120077-394359959-167596167)
```

`parse_receipt()` сначала ищет `к курсу <число>`, если не находит —
запасной вариант `#<число>-<...>-<...>`. Оба дают **120077**.

- **Дата** — первая `дд.мм.гггг` в тексте чека.
- **Сумма** — значение после `ИТОГ = ` (например `531.00`).

Если ID курса не найден → папка `unknown`.
Если не найдена дата/сумма → в имени будет `nodate`/`nosum` (не падает).

---

## Формат результата

```
imap\pofd_checks\
├── 120077\
│   ├── check_21.12.2026_531.00.html
│   └── check_21.12.2026_531.00.pdf
├── 234563\
│   └── check_31.03.2025_468.00.html / .pdf
├── ...
└── unknown\
    ├── check_03.08.2023_21847.00.html / .pdf
    └── check_03.08.2023_21847.00_1.html / .pdf   # дубль по дате+сумме
```

- **`.html`** — тело письма как есть (самодостаточный файл, открывается в браузере).
- **`.pdf`** — текст чека, собранный `reportlab`: ИНН, место расчётов (например `https://stepik.org`),
  № чека, дата/время, позиции, суммы, ФН/ФД/ФПД и т.п.
  (PDF строится из текста, табличная вёрстка исходного HTML не переносится.)

Сейчас в почте **460 писем** от ОФД → ожидаем 460 пар файлов
(плюс возможные `_1`, `_2` при одинаковых дате+сумме).

---

## Повторный запуск и дубли

Запускать скрипт повторно **безопасно**: уже скачанные чеки пропускаются.

Логика пропуска:
- берётся папка курса и основа `check_<дата>_<сумма>`;
- если в папке уже есть файл(ы) с такой основой (включая `_1`, `_2`, …) —
  письмо считается обработанным → `"skip"`;
- иначе создаётся новый файл с ближайшим свободным именем (`next_free_base`).

Итог: докачиваются только недостающие чеки, без дублей.

> Если нужно **перекачать всё заново** — удалите `pofd_checks` и запустите скрипт.

---

## Тесты

Тесты лежат в `tests\` и **не требуют сети и реальной почты**: IMAP
подменяется (`monkeypatch`), каталог результатов — временный (`tmp_path`).

**Запуск из корня проекта:**

```powershell
C:\workspace\mail_scraper\.venv\Scripts\python.exe -m pytest
```

**С покрытием:**

```powershell
C:\workspace\mail_scraper\.venv\Scripts\python.exe -m pytest --cov=pofd_common --cov=pofd_check_to_pdf --cov-report=term-missing
```

Текущий результат:

```
54 passed

Name                        Stmts   Miss  Cover
------------------------------------------------
imap\pofd_check_to_pdf.py      81      1    99%
imap\pofd_common.py           107      0   100%
------------------------------------------------
TOTAL                         188      1    99%
```

**Что покрыто:**

| Файл | Что проверяется |
|------|-----------------|
| `test_pofd_common.py` | `decode_header_value` (None/ASCII/RFC2047/битая кодировка), `get_html_body` (HTML, нет HTML, windows-1251), `html_to_text` (теги, `<script>/<style>`, `<br>`, `&amp;`, пробелы), `safe_filename_part`, `parse_receipt` (ID курса, запасной `#id-…`, приоритет «к курсу», `unknown`, `nodate`/`nosum`, сумма с пробелами/запятой), `matching_bases` / `next_free_base` (`_1`, `_10`, директории, занятость одного расширения), `search_pofd_ids` (ok/пусто/`NO`), `connect_mail` (нет кредов → `SystemExit`, успешный `login`), `fetch_message` (ok/`NO`/пусто) |
| `test_pofd_check_to_pdf.py` | `build_pdf` (создаёт `%PDF`, экранирует `< &`, пустой текст), `save_receipt` (html+pdf в папку курса, `unknown`, `"skip"` при повторе, `None` без HTML, windows-1251), `main` (полный цикл с подменённым IMAP, повторный запуск, «Писем нет», ошибка сохранения не прерывает цикл, `fetch`→`None`, `logout()` в `finally`, сбой `logout()` глотается) |

**Как устроены тесты:**

- `tests\conftest.py` добавляет `imap\` в `sys.path` — модули импортируются
  как `pofd_common` / `pofd_check_to_pdf`;
- `FakeMail` / `FakeIMAP` — минимальные имитации `imaplib.IMAP4_SSL`;
- `OUT_DIR` подменяется на `tmp_path` фикстурой `out_dir`, так что реальная
  папка `imap\pofd_checks\` во время тестов не трогается;
- `make_receipt_msg()` собирает письмо с HTML-телом «как у ОФД».

**Известное ограничение (зафиксировано тестом
`test_main_fetch_error_propagates`):** `main()` ловит исключения только вокруг
`save_receipt`; сбой `fetch_message` прервёт цикл (соединение всё равно
закроется в `finally`).

---

## Отдельный парсер `parser.py`

Это **самостоятельный** скрипт (исторически первый в проекте), не зависит
от `pofd_common.py`. Работает с той же почтой, но решает другую задачу:
искать письма по отправителю и сохранять **вложения**.

```powershell
.\.venv\Scripts\python.exe imap\parser.py --list-folders
.\.venv\Scripts\python.exe imap\parser.py --sender noreply@chek.pofd.ru --limit 10
.\.venv\Scripts\python.exe imap\parser.py --sender ozon.ru --text
```

- папка по умолчанию: `INBOX/Receipts` («Чеки»);
- вложения → `imap\attachments\`;
- обработанные `Message-ID` → `imap\processed.json` (чтобы не качать заново);
- лог → `imap\parser.log`.

Ключевой момент (см. `imap\instructions.md`): условие поиска передавать
**отдельными аргументами**:

```python
mail.search("UTF-8", "FROM", '"noreply@chek.pofd.ru"')   # ✅
# mail.search("UTF-8", '(FROM "...")')                    # ❌
```

> Для чеков ОФД `parser.py` бесполезен как «скачивалка чеков»: в этих письмах
> **вложений нет вообще** — чек приходит только HTML-телом. Поэтому основной
> скрипт — `pofd_check_to_pdf.py`.

---

## Окружение и зависимости

Проект использует **`C:\workspace\mail_scraper\.venv`** (Python 3.14.6).
Глобальный Python не используется.

Установлено в `.venv`:

| Пакет | Зачем |
|-------|-------|
| `python-dotenv` | чтение `.env` |
| `reportlab` | генерация PDF |
| `pillow` | зависимость reportlab |
| `charset-normalizer`, `pip` | прочее |
| `pytest`, `pytest-cov` | тесты и покрытие (только для разработки) |

Зависимости закреплены в файлах:

```powershell
# установить рабочее окружение
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# + инструменты для тестов
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

Зависимости: `imaplib`, `email`, `re`, `html`, `pathlib` — стандартная библиотека.

---

## Частые проблемы

| Симптом | Причина | Решение |
|---------|---------|---------|
| `[AUTHENTICATIONFAILED] ... Application password is REQUIRED` | в `.env` обычный пароль, а не пароль приложения | создать «пароль для внешнего приложения» и положить в `app_password` |
| `Не найдены login/app_password в .env` | нет `.env` или другие имена | проверить путь `C:\workspace\mail_scraper\.env` и имена переменных |
| `Найдено писем: 0` | письма лежат не в `INBOX/Receipts` / другой отправитель | проверить папку в веб-почте; список папок: `parser.py --list-folders` |
| В PDF «квадратики» вместо кириллицы | не найден `C:\Windows\Fonts\arial.ttf` | убедиться, что шрифт есть (или поправить `_CYR_FONT_PATH`) |
| `Не удалось открыть папку ...` | неверное имя папки | имена с «/» должны быть в кавычках (скрипт это делает) |
| В папке курса появились `_1`, `_2` | несколько чеков с одинаковой датой+суммой | это нормально — дубли сохраняются, что не терять чеки |

---

## Что НЕ используется: Selenium

Раньше в проекте был Selenium (портативный Firefox + geckodriver) для
mail.ru с ручным проходом капчи/2FA. От него отказались: IMAP проще, быстрее
и стабильнее. Пакет `selenium` из `.venv` удалён, браузерные папки —
тоже. См. сравнение в `imap\instructions.md`.

---

## Полезное

- Папки в IMAP Mail.ru (в `parser.py` — `FOLDER_ALIASES`):
  «Чеки» = `INBOX/Receipts`, «Входящие» = `INBOX`.
- Большое письмо: `FETCH (RFC822)` грузит письмо целиком в память — для чеков
  ОФД это некритично.
- Генерируемые файлы в `.gitignore`: `.env`, `.venv/`, `__pycache__/`,
  `imap/pofd_checks/`, `imap/attachments/`, `*.log`, `.pytest_cache/`,
  `.coverage`, `htmlcov/`, `coverage.xml`.
