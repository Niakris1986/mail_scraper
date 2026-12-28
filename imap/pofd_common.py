"""Общие настройки и утилиты для скриптов работы с чеками «Платформа ОФД».

Используется модулями:
  - pofd_check_to_pdf.py — основной скрипт (HTML + PDF по папкам курсов);
  - parser.py — отдельный, самостоятельный парсер (его не трогаем).
"""

from __future__ import annotations

import email
import html
import imaplib
import re
from dataclasses import dataclass
from email.header import decode_header
from pathlib import Path

from dotenv import dotenv_values

# --- Пути -----------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent          # ...\mail_scraper\imap
PROJECT_DIR = BASE_DIR.parent                       # ...\mail_scraper
ENV_PATH = PROJECT_DIR / ".env"                     # .env проекта
OUT_DIR = BASE_DIR / "pofd_checks"                  # сюда складываются чеки

# --- IMAP -----------------------------------------------------------------

IMAP_HOST = "imap.mail.ru"
IMAP_PORT = 993

# В .env: login — email аккаунта, app_password — пароль приложения (IMAP).
# (login_app — название приложения, для IMAP-входа не используется.)
LOGIN_ENV_VAR = "login"
PASSWORD_ENV_VAR = "app_password"

# --- Письма «Платформа ОФД» ---------------------------------------------

FOLDER = "INBOX/Receipts"          # папка «Чеки» в Mail.ru
SENDER = "noreply@chek.pofd.ru"    # отправитель чеков ОФД

# Папка для чеков без ID курса
UNKNOWN_DIR = "unknown"

# --- Регулярки разбора чека ---------------------------------------------

# ID курса: «...доступ к курсу 120077 для пользователя ...»,
# запасной вариант — «(#120077-394359959-167596167)»
COURSE_ID_RE = re.compile(r"к\s+курсу\s+(\d+)")
COURSE_ID_ALT_RE = re.compile(r"#(\d+)-\d+-\d+")
DATE_RE = re.compile(r"(\d{2}\.\d{2}\.\d{4})")
SUM_RE = re.compile(r"ИТОГ\s*=\s*([\d\s]+[.,]\d{2})")


# --- Утилиты письма ------------------------------------------------------

def decode_header_value(value: str | None) -> str:
    """Декодирует заголовок письма (RFC 2047) в строку."""
    if not value:
        return ""
    parts = []
    for chunk, enc in decode_header(value):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(enc or "utf-8", errors="replace"))
        else:
            parts.append(chunk)
    return "".join(parts)


def get_html_body(msg) -> str | None:
    """Возвращает HTML-тело письма или None."""
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            charset = part.get_content_charset() or "utf-8"
            return part.get_payload(decode=True).decode(charset, errors="replace")
    return None


def html_to_text(html_text: str) -> str:
    """Грубое извлечение текста из HTML-тела письма (для PDF и разбора)."""
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html_text, flags=re.S | re.I)
    text = re.sub(r"<br\s*/?>|</p>|</div>|</tr>|</td>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


# --- Разбор чека ---------------------------------------------------------

@dataclass
class Receipt:
    """Разобранные поля чека из его текста."""

    course_id: str | None
    date: str
    total: str

    @property
    def folder_name(self) -> str:
        return self.course_id or UNKNOWN_DIR

    @property
    def file_base(self) -> str:
        return f"check_{self.date}_{self.total}"


def parse_receipt(text: str) -> Receipt:
    """Извлекает из текста чека ID курса, дату и сумму."""
    m = COURSE_ID_RE.search(text) or COURSE_ID_ALT_RE.search(text)
    course_id = m.group(1) if m else None

    m_date = DATE_RE.search(text)
    date = m_date.group(1) if m_date else "nodate"

    m_sum = SUM_RE.search(text)
    total = safe_filename_part(m_sum.group(1)) if m_sum else "nosum"

    return Receipt(course_id=course_id, date=date, total=total)


def safe_filename_part(s: str) -> str:
    """Заменяет недопустимые в имени файла символы на '_'."""
    return re.sub(r'[\\/*?:"<>|\s]+', "_", s).strip("_")


# --- Файловая логика -----------------------------------------------------

def matching_bases(folder: Path, base: str) -> list[str]:
    """Все уже существующие имена-основы, относящиеся к base: base, base_1, base_2, ...

    Нужно, чтобы дубли «дата+сумма» (несколько чеков одного курса в один день
    на одинаковую сумму) не потерялись при повторном запуске.
    """
    if not folder.exists():
        return []
    found = []
    for p in folder.iterdir():
        if not p.is_file() or p.suffix.lower() not in (".html", ".pdf"):
            continue
        stem = p.stem
        if stem == base or re.fullmatch(re.escape(base) + r"_\d+", stem):
            found.append(stem)
    return sorted(set(found))


def next_free_base(folder: Path, base: str) -> str:
    """Возвращает имя-основу, свободное и для .html, и для .pdf."""
    if not matching_bases(folder, base):
        return base
    i = 1
    while (folder / f"{base}_{i}.html").exists() or (folder / f"{base}_{i}.pdf").exists():
        i += 1
    return f"{base}_{i}"


# --- IMAP ----------------------------------------------------------------

def connect_mail() -> imaplib.IMAP4_SSL:
    """Подключается к imap.mail.ru по логину/паролю приложения из .env."""
    v = dotenv_values(ENV_PATH)
    login = v.get(LOGIN_ENV_VAR)
    password = v.get(PASSWORD_ENV_VAR)
    if not login or not password:
        raise SystemExit(f"Не найдены {LOGIN_ENV_VAR}/{PASSWORD_ENV_VAR} в {ENV_PATH}")

    mail = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
    mail.login(login, password)
    return mail


def search_pofd_ids(mail: imaplib.IMAP4_SSL, folder: str = FOLDER) -> list[bytes]:
    """Открывает папку (readonly) и возвращает номера писем от ОФД."""
    typ, data = mail.select(f'"{folder}"', readonly=True)
    if typ != "OK":
        raise SystemExit(f"Не удалось открыть папку {folder}: {data}")

    typ, data = mail.search(None, "FROM", f'"{SENDER}"')
    if typ != "OK":
        return []
    return data[0].split() if data and data[0] else []


def fetch_message(mail: imaplib.IMAP4_SSL, num: bytes):
    """Загружает письмо по номеру и возвращает email.message.Message."""
    typ, md = mail.fetch(num, "(RFC822)")
    if typ != "OK" or not md or not md[0]:
        return None
    return email.message_from_bytes(md[0][1])
