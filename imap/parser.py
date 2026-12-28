"""Парсер писем Mail.ru через IMAP.

Обходит веб-капчу и VK ID, потому что работает напрямую с почтовым сервером.
Ищет письма в папке «Чеки» (INBOX/Receipts), фильтрует по отправителю,
сохраняет вложения. Сообщения пишет в лог.

Использование:
    python parser.py                       # все письма из INBOX/Receipts
    python parser.py --sender ozon.ru      # только письма от ozon.ru
    python parser.py --folder "INBOX/Receipts" --limit 10
    python parser.py --list-folders        # показать папки ящика
    python parser.py --text                # дополнительно печатать текст письма
"""

from __future__ import annotations

import argparse
import email
import imaplib
import json
import logging
import os
import re
from email.header import decode_header
from email.utils import parseaddr
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
load_dotenv(PROJECT_DIR / ".env")

IMAP_SERVER = "imap.mail.ru"
IMAP_PORT = 993

# Папка «Чеки» в Mail.ru — это INBOX/Receipts
DEFAULT_FOLDER = "INBOX/Receipts"
DEFAULT_SENDER = "noreply@sender.ozon.ru"
ATTACHMENTS_DIR = BASE_DIR / "attachments"
LOG_FILE = BASE_DIR / "parser.log"
STATE_FILE = BASE_DIR / "processed.json"

# Пути в интерфейсе IMAP — в UTF-7 (RFC 2152), поэтому папку передаём как есть.
FOLDER_ALIASES = {
    "чеки": "INBOX/Receipts",
    "receipts": "INBOX/Receipts",
    "входящие": "INBOX",
    "inbox": "INBOX",
    "спам": "&BCEEPwQwBDw-",
    "отправленные": "&BB4EQgQ,BEAEMAQyBDsENQQ9BD0ESwQ1-",
    "корзина": "&BBoEPgRABDcEOAQ9BDA-",
    "черновики": "&BCcENQRABD0EPgQyBDgEOgQ4-",
}


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("imap-parser")


def decode_header_value(value: str | None) -> str:
    """Декодирует значение заголовка (RFC 2047) в строку."""
    if not value:
        return ""
    try:
        parts = decode_header(value)
        result = ""
        for part, encoding in parts:
            if isinstance(part, bytes):
                result += part.decode(encoding or "utf-8", errors="replace")
            else:
                result += part
        return result
    except Exception as exc:  # noqa: BLE001
        log.warning("Не удалось декодировать заголовок %r: %s", value, exc)
        return value


def decode_filename(filename: str | None) -> str | None:
    """Декодирует имя файла (RFC 2047 / RFC 2231)."""
    if filename is None:
        return None
    name = decode_header_value(filename)
    from urllib.parse import unquote

    name = unquote(name)
    return name.strip() or None


def sanitize_filename(name: str) -> str:
    """Убирает опасные символы и path traversal из имени файла."""
    name = os.path.basename(name).replace("\x00", "").replace("\\", "_")
    name = re.sub(r'[<>:"|?*]', "_", name).strip(". ")
    return name or "attachment"


def get_body_text(msg, prefer_html: bool = False) -> str:
    """Возвращает текст письма (plain предпочтительно, иначе html)."""
    plain = html = None
    for part in msg.walk():
        if part.get_content_maintype() == "multipart":
            continue
        if part.get_content_disposition() == "attachment":
            continue
        ctype = part.get_content_type()
        if ctype == "text/plain" and plain is None:
            plain = part.get_payload(decode=True) or b""
        elif ctype == "text/html" and html is None:
            html = part.get_payload(decode=True) or b""

    if prefer_html:
        raw, charset = (html, "utf-8") if html else (plain, "utf-8")
    else:
        raw, charset = (plain, "utf-8") if plain else (html, "utf-8")
    if raw is None:
        return ""

    # Ищем кодировку из самой части
    for part in msg.walk():
        if part.get_content_type() in ("text/plain", "text/html"):
            src = part.get_payload(decode=True)
            if src is not None and src is raw:
                charset = part.get_content_charset() or "utf-8"
                break

    text = raw.decode(charset, errors="replace") if isinstance(raw, bytes) else raw
    if prefer_html is False and html is raw:
        text = strip_html(text)
    return text


def strip_html(html: str) -> str:
    """Грубо вырезает HTML-теги и скрипты."""
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&[a-z]+;", " ", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_attachments(msg, save_dir: Path) -> list[dict]:
    """Обходит MIME и сохраняет вложения. Возвращает список описаний."""
    save_dir.mkdir(parents=True, exist_ok=True)
    saved: list[dict] = []

    for part in msg.walk():
        if part.get_content_maintype() == "multipart":
            continue

        disposition = part.get_content_disposition()
        filename = part.get_filename()

        # Настоящие вложения: Content-Disposition == attachment.
        # Но рассылки часто ставят только Content-Type: ...; name="..." —
        # поэтому добавлено «or filename», при этом inline-картинки с именем
        # тоже попадут (для чеков это обычно нужные изображения).
        if disposition != "attachment" and not filename:
            continue

        filename = decode_filename(filename)
        if not filename:
            ext = part.get_content_subtype()
            filename = f"attachment.{ext}"

        filename = sanitize_filename(filename)
        filepath = save_dir / filename
        base, ext = os.path.splitext(str(filepath))
        counter = 1
        while filepath.exists():
            filepath = Path(f"{base}_{counter}{ext}")
            counter += 1

        payload = part.get_payload(decode=True)
        if not payload:
            log.warning("Пустое вложение %s — пропускаю", filename)
            continue

        with open(filepath, "wb") as fh:
            fh.write(payload)
        saved.append({"path": str(filepath), "size": len(payload),
                      "content_type": part.get_content_type()})
        log.info("  Сохранено вложение: %s (%s байт, %s)",
                 filepath, len(payload), part.get_content_type())

    return saved


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            log.warning("Не удалось прочитать %s — начинаю с нуля", STATE_FILE)
    return {"processed_ids": []}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2),
                          encoding="utf-8")


def connect(login: str, app_password: str) -> imaplib.IMAP4_SSL:
    mail = imaplib.IMAP4_SSL(IMAP_SERVER, IMAP_PORT)
    mail.login(login, app_password)
    log.info("IMAP-вход выполнен: %s@%s", login.split("@")[0], IMAP_SERVER)
    return mail


def quote_mailbox(folder: str) -> str:
    """Заключает имя папки в кавычки (нужно для имён с '/')."""
    return '"%s"' % folder.replace('"', '\\"')


def resolve_folder(folder: str) -> str:
    return FOLDER_ALIASES.get(folder.strip().lower(), folder)


def list_folders(mail) -> None:
    typ, data = mail.list()
    if typ != "OK":
        log.error("Не удалось получить список папок: %s", data)
        return
    print("\nПапки ящика:")
    for line in data:
        if not line:
            continue
        raw = line.decode("utf-8", errors="replace")
        print("  ", raw)


def search_by_sender(mail, sender: str | None) -> list[bytes]:
    """Ищет письма по отправителю.

    Важно: условие поиска передаётся ОТДЕЛЬНЫМИ аргументами, адрес —
    в двойных кавычках, иначе imaplib склеит строку и поиск не сработает
    (вернутся все письма).
    """
    if sender:
        typ, data = mail.search("UTF-8", "FROM", f'"{sender}"')
    else:
        typ, data = mail.search("UTF-8", "ALL")
    if typ != "OK":
        log.error("Ошибка поиска: %s", data)
        return []
    if not data or not data[0]:
        return []
    return data[0].split()


def parse_mailbox(mail, folder: str, sender: str | None,
                  limit: int | None = None, show_text: bool = False,
                  skip_processed: bool = True, mark_seen: bool = False) -> list[dict]:
    folder = resolve_folder(folder)
    typ, data = mail.select(quote_mailbox(folder), readonly=not mark_seen)
    if typ != "OK":
        log.error("Не удалось открыть папку %s: %s", folder, data)
        return []
    log.info("Папка %s открыта, писем в ней: %s", folder,
             data[0].decode() if data and data[0] else "?")

    nums = search_by_sender(mail, sender)
    log.info("Писем%s найдено: %d",
             f" от «{sender}»" if sender else "", len(nums))
    if limit:
        nums = nums[-limit:]

    state = load_state() if skip_processed else {"processed_ids": []}
    processed = set(state.get("processed_ids", []))

    results: list[dict] = []
    for num in nums:
        typ, msg_data = mail.fetch(num, "(RFC822)")
        if typ != "OK" or not msg_data or not msg_data[0]:
            log.warning("Не удалось получить письмо №%s", num)
            continue

        raw_email = msg_data[0][1]
        msg = email.message_from_bytes(raw_email)

        message_id = (msg.get("Message-ID") or "").strip()
        if skip_processed and message_id and message_id in processed:
            log.info("Письмо %s уже обработано — пропускаю", message_id)
            continue

        subject = decode_header_value(msg.get("Subject"))
        sender_email = parseaddr(msg.get("From"))[1]
        date = msg.get("Date")

        log.info("Письмо №%s | от: %s | тема: %s | дата: %s",
                 num.decode(), sender_email, subject, date)

        saved = extract_attachments(msg, ATTACHMENTS_DIR)

        text = ""
        if show_text:
            text = get_body_text(msg)
            preview = text.strip().replace("\n", " ")[:300]
            log.info("  Текст: %s", preview)

        results.append({
            "uid": num.decode(),
            "message_id": message_id,
            "sender": sender_email,
            "subject": subject,
            "date": date,
            "attachments": saved,
            "has_text": bool(text),
        })

        if message_id:
            processed.add(message_id)

    if skip_processed:
        state["processed_ids"] = sorted(processed)
        save_state(state)

    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Парсер писем Mail.ru через IMAP")
    parser.add_argument("--folder", default=DEFAULT_FOLDER,
                        help=f"Папка для чтения (по умолчанию {DEFAULT_FOLDER}; "
                             f"можно «чеки», «inbox» и т.п.)")
    parser.add_argument("--sender", default=DEFAULT_SENDER,
                        help="Фильтр по отправителю (пустая строка — все письма)")
    parser.add_argument("--limit", type=int, default=None,
                        help="Обработать только последние N писем")
    parser.add_argument("--no-skip-processed", action="store_true",
                        help="Не пропускать уже обработанные письма")
    parser.add_argument("--mark-seen", action="store_true",
                        help="Помечать письма как прочитанные после обработки")
    parser.add_argument("--text", action="store_true",
                        help="Печатать превью текста письма")
    parser.add_argument("--list-folders", action="store_true",
                        help="Показать папки ящика и выйти")
    args = parser.parse_args()

    login = os.getenv("login")
    app_password = os.getenv("app_password")

    if not login or not app_password:
        raise SystemExit(
            "В .env должны быть login и app_password (пароль для внешнего приложения)")

    mail = connect(login, app_password)
    try:
        if args.list_folders:
            list_folders(mail)
            return

        results = parse_mailbox(
            mail,
            folder=args.folder,
            sender=args.sender or None,
            limit=args.limit,
            show_text=args.text,
            skip_processed=not args.no_skip_processed,
        )
        log.info("Обработано писем: %d", len(results))
        if results:
            log.info("Вложений сохранено: %d",
                     sum(len(r["attachments"]) for r in results))
    finally:
        mail.logout()


if __name__ == "__main__":
    main()
