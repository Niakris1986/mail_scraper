Парсер писем Mail.ru через IMAP (обход капчи и VK ID)
Суть подхода
Вместо автоматизации веб-интерфейса через Selenium (где мешают капча и подтверждение через MAX / VK ID), подключаемся напрямую к почтовому серверу Mail.ru по протоколу IMAP. Веб-капча и проверка VK ID при этом полностью обходятся, потому что веб-интерфейс не используется вообще.

Логика: сгенерировать «пароль для внешнего приложения» в настройках безопасности Mail.ru → подключиться через Python imaplib к imap.mail.ru:993 → отфильтровать письма по отправителю.

Шаг 1. Получить пароль для внешнего приложения
Обычный пароль от почты для IMAP-входа не подойдёт — нужен специальный пароль.

Войдите в веб-версию почты Mail.ru (капчу на этом этапе проходите вручную один раз).

Перейдите в: Настройки → Все настройки → Безопасность → Пароли для внешних приложений.

Нажмите «Создать», дайте паролю название (например, mail-parser). mail_scraper дала название

При выборе типа протокола выберите «Полный доступ к Почте» (Full access to Mail).

Система сгенерирует пароль — скопируйте и сохраните его, он показывается только один раз.
мой пароль в .env
Предварительное условие: к почтовому ящику должен быть привязан номер телефона.

Указать данные серверов
Перейдите в настройки почтовой программы и укажите данные серверов.

Для настройки по IMAP
Сервер входящей почты (IMAP-сервер)	imap.mail.ru
Сервер исходящей почты (SMTP-сервер)	smtp.mail.ru
Порт	IMAP — 993 (протокол шифрования SSL/TLS)
SMTP — 465 (протокол шифрования SSL/TLS)

Шаг 2. Параметры подключения IMAP
Параметр	Значение
IMAP-сервер	imap.mail.ru
Порт	993
Шифрование	SSL/TLS
Логин	ваш полный адрес почты Mail.ru
Пароль	пароль для внешнего приложения (из шага 1)
Шаг 3. Пример кода на Python
python
import imaplib
import email
from email.header import decode_header

IMAP_SERVER = "imap.mail.ru"
EMAIL = "ваш_ящик@mail.ru"
APP_PASSWORD = "сгенерированный_пароль_приложения"
TARGET_SENDER = "отправитель@example.com"

# Подключение и вход
mail = imaplib.IMAP4_SSL(IMAP_SERVER, 993)
mail.login(EMAIL, APP_PASSWORD)
mail.select("INBOX")

# Поиск писем от указанного отправителя
# Важно: условие поиска передавать отдельными параметрами,
# адрес отправителя заключить в двойные кавычки
status, data = mail.search("UTF-8", "FROM", f'"{TARGET_SENDER}"')

if status == "OK":
    for num in data[0].split():
        status, msg_data = mail.fetch(num, "(RFC822)")
        raw_email = msg_data[0][1]
        msg = email.message_from_bytes(raw_email)

        subject, encoding = decode_header(msg["Subject"])[0]
        if isinstance(subject, bytes):
            subject = subject.decode(encoding or "utf-8")

        print(f"Тема: {subject}")
        # Здесь можно продолжить извлечение текста письма или вложений

mail.logout()
Ключевые моменты
1. Формат условия поиска очень важен

Частая проблема — «фильтр по отправителю не работает, возвращаются все письма». Причина обычно в неправильном вызове imaplib.search():

❌ Неправильно: mail.search("UTF-8", '(FROM "xxx@xx.com")') — всё условие собрано в одну строку.

✅ Правильно: mail.search("UTF-8", "FROM", '"xxx@xx.com"') — условие разбито на отдельные параметры, адрес отправителя заключён в двойные кавычки.

2. Некоторые серверы не поддерживают комбинированный поиск

Если нужно искать одновременно «от указанного отправителя» и «непрочитанные», некоторые IMAP-серверы могут не поддерживать комбинацию FROM + UNSEEN. В этом случае можно сначала получить все письма, а затем отфильтровать их локально в Python.

3. Пароль для внешнего приложения — это не пароль от почты

Обязательно используйте сгенерированный пароль для внешнего приложения, а не пароль для входа в веб-версию. Обычный пароль будет отклонён при IMAP-входе.

4. Не коммитьте пароль в git

Если используете git для управления кодом, сохраните пароль в файле .env и добавьте .env в .gitignore.

Сравнение с подходом на Selenium
Selenium	IMAP
Капча	Нужно обходить	Полностью обходится
VK ID / проверка устройства	Сложно обойти	Полностью обходится
Стабильность	Зависит от изменений веб-страницы	Протокол стабилен
Скорость	Медленно (загрузка браузера)	Быстро
Сложность поддержки	Высокая	Низкая
Вывод: если цель — только «получать письма от указанного отправителя», IMAP — более простой и надёжный выбор.


Извлечение вложений из писем Mail.ru через IMAP
Дополнение к парсеру: после получения письма нужно пройти по его MIME-структуре, найти части с вложениями и сохранить их локально.

Как устроены вложения в MIME
Письмо с вложениями — это многочастное сообщение (multipart/mixed). Каждое вложение — отдельная часть (part) с:

Content-Disposition: attachment; filename="..." — признак вложения и имя файла

Content-Type — тип файла (например, application/pdf)

Content-Transfer-Encoding — кодировка (обычно base64)

Задача: обойти все части письма, отобрать те, у которых есть Content-Disposition: attachment (или есть имя файла), декодировать полезную нагрузку и записать на диск.

Полный пример с сохранением вложений
python
import imaplib
import email
import os
from email.header import decode_header
from email.utils import parseaddr

IMAP_SERVER = "imap.mail.ru"
EMAIL = "ваш_ящик@mail.ru"
APP_PASSWORD = "сгенерированный_пароль_приложения"
TARGET_SENDER = "отправитель@example.com"
SAVE_DIR = "attachments"

os.makedirs(SAVE_DIR, exist_ok=True)


def decode_filename(filename):
    """Декодирует имя файла, если оно закодировано (RFC 2047)."""
    if filename is None:
        return None
    parts = decode_header(filename)
    result = ""
    for part, encoding in parts:
        if isinstance(part, bytes):
            result += part.decode(encoding or "utf-8", errors="replace")
        else:
            result += part
    return result


def sanitize_filename(name):
    """Убирает опасные символы из имени файла."""
    return os.path.basename(name).replace("\x00", "")


def extract_attachments(msg, save_dir):
    """Обходит MIME-структуру и сохраняет вложения. Возвращает список путей."""
    saved = []
    for part in msg.walk():
        # Пропускаем контейнеры (multipart/*)
        if part.get_content_maintype() == "multipart":
            continue

        # Признак вложения: Content-Disposition == attachment
        disposition = part.get_content_disposition()
        filename = part.get_filename()

        if disposition == "attachment" or filename:
            filename = decode_filename(filename)
            if not filename:
                # Если имени нет — генерируем
                ext = part.get_content_subtype()
                filename = f"attachment.{ext}"

            filename = sanitize_filename(filename)
            filepath = os.path.join(save_dir, filename)

            # Защита от перезаписи: добавляем суффикс, если файл существует
            base, ext = os.path.splitext(filepath)
            counter = 1
            while os.path.exists(filepath):
                filepath = f"{base}_{counter}{ext}"
                counter += 1

            payload = part.get_payload(decode=True)  # декодирует base64/quoted-printable
            if payload:
                with open(filepath, "wb") as f:
                    f.write(payload)
                saved.append(filepath)
                print(f"  Сохранено: {filepath} ({len(payload)} байт)")

    return saved


# Подключение
mail = imaplib.IMAP4_SSL(IMAP_SERVER, 993)
mail.login(EMAIL, APP_PASSWORD)
mail.select("INBOX")

status, data = mail.search("UTF-8", "FROM", f'"{TARGET_SENDER}"')

if status == "OK":
    for num in data[0].split():
        status, msg_data = mail.fetch(num, "(RFC822)")
        raw_email = msg_data[0][1]
        msg = email.message_from_bytes(raw_email)

        subject, encoding = decode_header(msg["Subject"])[0]
        if isinstance(subject, bytes):
            subject = subject.decode(encoding or "utf-8")
        sender = parseaddr(msg["From"])[1]

        print(f"\nПисьмо от {sender}")
        print(f"Тема: {subject}")

        saved_files = extract_attachments(msg, SAVE_DIR)
        if not saved_files:
            print("  Вложений нет")

mail.logout()
Ключевые моменты
1. msg.walk() — обход всех частей
walk() рекурсивно обходит MIME-дерево, включая вложения внутри multipart/alternative, multipart/related и т.д. Не используйте msg.get_payload() верхнего уровня — для многочастных писем он вернёт список частей, а не байты.

2. get_payload(decode=True) — декодирование
Без decode=True вернётся строка в base64 — бесполезно.

С decode=True вернутся исходные байты файла — то, что нужно записать.

3. Отбор вложений: Content-Disposition vs get_filename()
Надёжный критерий — part.get_content_disposition() == "attachment". Но некоторые отправители (особенно рассылки) не ставят Content-Disposition, а только Content-Type: application/pdf; name="...". Поэтому в коде стоит проверка или filename — это ловит такие случаи.

⚠️ Осторожно: get_filename() может вернуть имя и у inline-картинок (логотипы в подписи). Если нужно только настоящие вложения, уберите or filename и оставьте только disposition == "attachment".

4. Кодировка имени файла
Имена вложений часто закодированы по RFC 2047 (=?UTF-8?B?...?=) или в параметре filename* (RFC 2231). decode_header() обрабатывает первый случай. Для второго get_filename() обычно уже возвращает декодированное значение, но стоит проверить на реальных письмах.

5. Безопасность имени файла
os.path.basename() — отсекает попытки path traversal (../../etc/passwd).

Замена \x00 — защита от обрезания строки.

Проверка на существование файла — чтобы не перезаписать вложение с тем же именем из другого письма.

6. Большие вложения
mail.fetch(num, "(RFC822)") загружает письмо целиком в память. Для писем с большими вложениями (десятки МБ) это может быть тяжело. Альтернатива — загружать части по отдельности через BODY.PEEK[], но для типичных задач хватает RFC822.

Что можно добавить дальше
Задача	Как решить
Сохранять вложения по папкам писем (по теме/дате)	Создавать подпапку SAVE_DIR/<дата_письма>/
Фильтровать по типу файла	Проверять part.get_content_type() (например, только application/pdf)
Ограничить размер	Пропускать части больше N МБ через len(payload)
Не скачивать повторно	Хранить Message-ID обработанных писем в JSON/SQLite
Помечать письмо как прочитанное	mail.store(num, "+FLAGS", "\\Seen") после обработки
Логировать	Писать в файл: отправитель, тема, список сохранённых файлов
Итоговая структура проекта
text
mail-parser/
├── .env                  # EMAIL, APP_PASSWORD (в .gitignore!)
├── .gitignore
├── parser.py             # код выше
├── attachments/          # сюда сохраняются вложения
└── README.md
Файл .env:

text
EMAIL=ваш_ящик@mail.ru
APP_PASSWORD=пароль_приложения
TARGET_SENDER=отправитель@example.com
Чтение через python-dotenv:

python
from dotenv import load_dotenv
import os
load_dotenv()
EMAIL = os.getenv("EMAIL")
APP_PASSWORD = os.getenv("APP_PASSWORD")
TARGET_SENDER = os.getenv("TARGET_SENDER")