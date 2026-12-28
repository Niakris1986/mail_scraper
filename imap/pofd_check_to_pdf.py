"""Скачивает чеки «Платформа ОФД» по IMAP: для каждого письма сохраняет
HTML-тело письма и PDF чека в подпапку с ID курса:

    pofd_checks\\<id>\\check_<дата>_<сумма>.html
    pofd_checks\\<id>\\check_<дата>_<сумма>.pdf

ID курса берётся из строки в чеке вида:
    Электронный доступ к курсу 120077 для пользователя 394359959 (#120077-394359959-167596167)
→ ID = 120077 (число после «к курсу»).

Если ID курса в чеке нет — файлы кладутся в pofd_checks\\unknown\\.

Повторный запуск безопасен: уже скачанные чеки (совпадает дата+сумма в
папке курса) пропускаются; докачиваются только недостающие.

Запуск:
    C:\\workspace\\mail_scraper\\.venv\\Scripts\\python.exe C:\\workspace\\mail_scraper\\imap\\pofd_check_to_pdf.py
"""

from __future__ import annotations

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from pofd_common import (
    OUT_DIR,
    Receipt,
    connect_mail,
    decode_header_value,
    fetch_message,
    get_html_body,
    html_to_text,
    matching_bases,
    next_free_base,
    parse_receipt,
    search_pofd_ids,
)

# --- Шрифт с кириллицей ---------------------------------------------------

_CYR_FONT_PATH = Path(r"C:\Windows\Fonts\arial.ttf")
CYR_FONT = "Helvetica"
if _CYR_FONT_PATH.exists():
    pdfmetrics.registerFont(TTFont("CyrArial", str(_CYR_FONT_PATH)))
    CYR_FONT = "CyrArial"


# --- PDF ------------------------------------------------------------------

def _escape_xml(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_pdf(text: str, pdf_path: Path, title: str) -> None:
    """Сохраняет текст чека в PDF (A4, кириллица через Arial)."""
    styles = getSampleStyleSheet()
    body_style = ParagraphStyle(
        "ReceiptBody", parent=styles["Normal"],
        fontName=CYR_FONT, fontSize=8.5, leading=11,
    )
    title_style = ParagraphStyle(
        "ReceiptTitle", parent=styles["Heading4"],
        fontName=CYR_FONT, fontSize=11, leading=14,
    )

    doc = SimpleDocTemplate(
        str(pdf_path), pagesize=A4,
        leftMargin=15 * mm, rightMargin=15 * mm,
        topMargin=15 * mm, bottomMargin=15 * mm,
        title=title,
    )

    flow = [Paragraph(_escape_xml(title), title_style), Spacer(1, 6)]
    for line in text.splitlines():
        flow.append(Paragraph(_escape_xml(line), body_style))
        flow.append(Spacer(1, 1))

    doc.build(flow)


# --- Обработка одного письма ---------------------------------------------

def save_receipt(msg) -> tuple[Path, str] | str | None:
    """Обрабатывает одно письмо-чек.

    Возвращает:
      - (папка, имя_pdf) — если чек сохранён;
      - "skip"             — если такой чек уже есть;
      - None               — если у письма нет HTML-тела.
    """
    html_body = get_html_body(msg)
    if not html_body:
        return None

    text = html_to_text(html_body)
    receipt: Receipt = parse_receipt(text)

    folder = OUT_DIR / receipt.folder_name
    base = receipt.file_base

    # Уже есть такой чек (или его дубли _1, _2...) → пропускаем
    if matching_bases(folder, base):
        return "skip"

    folder.mkdir(parents=True, exist_ok=True)
    base = next_free_base(folder, base)

    html_path = folder / f"{base}.html"
    pdf_path = folder / f"{base}.pdf"
    subject = decode_header_value(msg.get("Subject", ""))

    html_path.write_text(html_body, encoding="utf-8")
    build_pdf(text, pdf_path, subject or "Кассовый чек")
    return folder, pdf_path.name


# --- Точка входа ----------------------------------------------------------

def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    mail = connect_mail()
    try:
        ids = search_pofd_ids(mail)
        print("Найдено писем:", len(ids))
        if not ids:
            print("Писем нет.")
            return

        saved = already = 0
        for idx, num in enumerate(ids, 1):
            msg = fetch_message(mail, num)
            if msg is None:
                print(f"  [{idx}/{len(ids)}] письмо #{num.decode()} не получено — пропуск")
                continue

            try:
                res = save_receipt(msg)
            except Exception as e:  # noqa: BLE001
                print(f"  [{idx}/{len(ids)}] ошибка #{num.decode()}: {e}")
                continue

            if res is None:
                print(f"  [{idx}/{len(ids)}] #{num.decode()}: нет HTML-тела — пропуск")
                continue
            if res == "skip":
                already += 1
                continue

            folder, pdf_name = res
            saved += 1
            print(f"  [{idx}/{len(ids)}] скачан: {folder.name}\\{pdf_name}")

        print(f"\nГотово. Скачано новых: {saved}, уже было: {already}")
        print("Папка результатов:", OUT_DIR)
    finally:
        try:
            mail.logout()
        except Exception:
            pass


if __name__ == "__main__":
    main()
