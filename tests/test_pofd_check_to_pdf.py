"""Тесты основного скрипта pofd_check_to_pdf.py."""

from __future__ import annotations

from email.message import EmailMessage

import pytest

import pofd_check_to_pdf as main_mod
import pofd_common as pc


# --- вспомогательные объекты --------------------------------------------

def make_receipt_msg(*, course_id: str | None = "120077",
                     date: str = "15.03.2024",
                     total: str = "1 234.56",
                     subject: str = "Кассовый чек") -> EmailMessage:
    """Собирает письмо-чек с HTML-телом, как у Платформы ОФД."""
    if course_id:
        course_line = (
            f"Электронный доступ к курсу {course_id} для пользователя 394359959"
            f" (#{course_id}-394359959-167596167)"
        )
    else:
        course_line = "Электронный доступ к материалам"

    html = (
        "<html><body>"
        f"<p>Кассовый чек от {date}</p>"
        f"<p>{course_line}</p>"
        f"<p>ИТОГ = {total}</p>"
        "</body></html>"
    )
    msg = EmailMessage()
    msg["Subject"] = subject
    msg.set_content("текстовая версия письма")
    msg.add_alternative(html, subtype="html", charset="utf-8")
    return msg


@pytest.fixture
def out_dir(tmp_path, monkeypatch):
    """Подменяет каталог результатов на временный."""
    monkeypatch.setattr(main_mod, "OUT_DIR", tmp_path)
    return tmp_path


# --- build_pdf ------------------------------------------------------------

def test_build_pdf_creates_file(tmp_path):
    pdf = tmp_path / "receipt.pdf"
    main_mod.build_pdf("Кассовый чек\nИТОГ = 100.00\nA & B < C", pdf, "Чек")
    assert pdf.exists()
    assert pdf.stat().st_size > 0
    assert pdf.read_bytes().startswith(b"%PDF")


def test_build_pdf_escapes_xml_special_chars(tmp_path):
    # если бы '<', '&' не экранировались, reportlab упал бы
    pdf = tmp_path / "x.pdf"
    main_mod.build_pdf("<tag> & текст", pdf, "Заголовок <с & символами>")
    assert pdf.exists() and pdf.stat().st_size > 0


def test_build_pdf_empty_text(tmp_path):
    pdf = tmp_path / "empty.pdf"
    main_mod.build_pdf("", pdf, "Чек")
    assert pdf.exists()


# --- save_receipt ---------------------------------------------------------

def test_save_receipt_saves_html_and_pdf(out_dir):
    res = main_mod.save_receipt(make_receipt_msg())
    assert isinstance(res, tuple)
    folder, pdf_name = res
    assert folder == out_dir / "120077"
    assert pdf_name == "check_15.03.2024_1_234.56.pdf"

    assert (folder / pdf_name).exists()
    assert (folder / "check_15.03.2024_1_234.56.html").exists()
    # html сохранён в utf-8 с исходной разметкой
    assert "ИТОГ" in (folder / "check_15.03.2024_1_234.56.html").read_text(encoding="utf-8")


def test_save_receipt_unknown_course(out_dir):
    res = main_mod.save_receipt(make_receipt_msg(course_id=None, total="99.90"))
    assert isinstance(res, tuple)
    folder, pdf_name = res
    assert folder == out_dir / pc.UNKNOWN_DIR
    assert pdf_name == "check_15.03.2024_99.90.pdf"


def test_save_receipt_skips_existing(out_dir):
    msg = make_receipt_msg()
    first = main_mod.save_receipt(msg)
    assert isinstance(first, tuple)

    second = main_mod.save_receipt(msg)
    assert second == "skip"

    folder = out_dir / "120077"
    assert len(list(folder.glob("check_*.pdf"))) == 1
    assert len(list(folder.glob("check_*.html"))) == 1


def test_save_receipt_returns_none_without_html(out_dir):
    msg = EmailMessage()
    msg["Subject"] = "Без HTML"
    msg.set_content("только текст")
    assert main_mod.save_receipt(msg) is None


def test_save_receipt_cp1251_body(out_dir):
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText

    msg = MIMEMultipart()
    msg["Subject"] = "Чек"
    html = "к курсу 555 дата 01.01.2024 ИТОГ = 10,00"
    msg.attach(MIMEText(html, "html", "windows-1251"))

    res = main_mod.save_receipt(msg)
    assert isinstance(res, tuple)
    assert res[0] == out_dir / "555"


# --- main (полный сценарий с подменённым IMAP) ---------------------------

class FakeIMAP:
    """Подменяет connect_mail / search / fetch."""

    def __init__(self, messages: dict[bytes, EmailMessage | None]):
        self._messages = messages
        self.logged_out = False

    def logout(self):
        self.logged_out = True


def test_main_saves_and_skips(monkeypatch, out_dir, capsys):
    messages = {
        b"1": make_receipt_msg(date="01.01.2024", total="100.00"),
        b"2": make_receipt_msg(date="02.01.2024", total="200.00"),
        b"3": None,  # не получено
    }
    fake = FakeIMAP(messages)

    monkeypatch.setattr(main_mod, "OUT_DIR", out_dir)
    monkeypatch.setattr(main_mod, "connect_mail", lambda: fake)
    monkeypatch.setattr(main_mod, "search_pofd_ids", lambda mail: [b"1", b"2", b"3"])
    monkeypatch.setattr(main_mod, "fetch_message", lambda mail, num: messages[num])

    main_mod.main()

    assert fake.logged_out is True
    assert (out_dir / "120077" / "check_01.01.2024_100.00.pdf").exists()
    assert (out_dir / "120077" / "check_02.01.2024_200.00.pdf").exists()

    out = capsys.readouterr().out
    assert "Найдено писем: 3" in out
    assert "Скачано новых: 2, уже было: 0" in out

    # повторный запуск — все уже есть, ничего не скачивается
    main_mod.main()
    out2 = capsys.readouterr().out
    assert "Скачано новых: 0, уже было: 2" in out2


def test_main_no_messages(monkeypatch, out_dir, capsys):
    fake = FakeIMAP({})
    monkeypatch.setattr(main_mod, "connect_mail", lambda: fake)
    monkeypatch.setattr(main_mod, "search_pofd_ids", lambda mail: [])
    main_mod.main()
    assert "Писем нет." in capsys.readouterr().out
    assert fake.logged_out is True


def test_main_continues_after_save_error(monkeypatch, out_dir, capsys):
    """Ошибка при сохранении одного чека не должна прерывать обработку остальных."""
    messages = {
        b"1": make_receipt_msg(date="01.01.2024", total="100.00"),
        b"2": make_receipt_msg(date="02.01.2024", total="200.00"),
    }
    fake = FakeIMAP(messages)
    orig_save = main_mod.save_receipt

    def flaky_save(msg):
        text = main_mod.html_to_text(main_mod.get_html_body(msg))
        if "01.01.2024" in text:
            raise RuntimeError("сбой сохранения")
        return orig_save(msg)

    monkeypatch.setattr(main_mod, "OUT_DIR", out_dir)
    monkeypatch.setattr(main_mod, "connect_mail", lambda: fake)
    monkeypatch.setattr(main_mod, "search_pofd_ids", lambda mail: [b"1", b"2"])
    monkeypatch.setattr(main_mod, "fetch_message", lambda mail, num: messages[num])
    monkeypatch.setattr(main_mod, "save_receipt", flaky_save)

    main_mod.main()
    out = capsys.readouterr().out
    assert "ошибка" in out
    assert "Скачано новых: 1" in out
    assert (out_dir / "120077" / "check_02.01.2024_200.00.pdf").exists()


def test_main_fetch_error_propagates(monkeypatch, out_dir):
    """Известное ограничение: сбой fetch_message в main не перехватывается."""
    messages = {b"1": make_receipt_msg()}
    fake = FakeIMAP(messages)

    def broken_fetch(mail, num):
        raise RuntimeError("сбой сети")

    monkeypatch.setattr(main_mod, "OUT_DIR", out_dir)
    monkeypatch.setattr(main_mod, "connect_mail", lambda: fake)
    monkeypatch.setattr(main_mod, "search_pofd_ids", lambda mail: [b"1"])
    monkeypatch.setattr(main_mod, "fetch_message", broken_fetch)

    with pytest.raises(RuntimeError):
        main_mod.main()
    # соединение всё равно закрывается в finally
    assert fake.logged_out is True


def test_main_logout_error_is_swallowed(monkeypatch, out_dir):
    """Сбой logout() не должен ломать завершение скрипта."""
    fake = FakeIMAP({})

    def broken_logout():
        raise RuntimeError("соединение уже закрыто")

    fake.logout = broken_logout
    monkeypatch.setattr(main_mod, "connect_mail", lambda: fake)
    monkeypatch.setattr(main_mod, "search_pofd_ids", lambda mail: [])
    main_mod.main()  # не должно бросить


def test_main_fetch_returns_none(monkeypatch, out_dir, capsys):
    """Письмо не получено (None) — пропускаем и идём дальше."""
    messages = {
        b"1": None,
        b"2": make_receipt_msg(date="03.01.2024", total="300.00"),
    }
    fake = FakeIMAP(messages)
    monkeypatch.setattr(main_mod, "OUT_DIR", out_dir)
    monkeypatch.setattr(main_mod, "connect_mail", lambda: fake)
    monkeypatch.setattr(main_mod, "search_pofd_ids", lambda mail: [b"1", b"2"])
    monkeypatch.setattr(main_mod, "fetch_message", lambda mail, num: messages[num])

    main_mod.main()
    out = capsys.readouterr().out
    assert "не получено" in out
    assert "Скачано новых: 1" in out


def test_main_skips_message_without_html(monkeypatch, out_dir, capsys):
    no_html = EmailMessage()
    no_html["Subject"] = "Только текст"
    no_html.set_content("text")
    messages = {b"1": no_html}
    fake = FakeIMAP(messages)

    monkeypatch.setattr(main_mod, "OUT_DIR", out_dir)
    monkeypatch.setattr(main_mod, "connect_mail", lambda: fake)
    monkeypatch.setattr(main_mod, "search_pofd_ids", lambda mail: [b"1"])
    monkeypatch.setattr(main_mod, "fetch_message", lambda mail, num: messages[num])

    main_mod.main()
    out = capsys.readouterr().out
    assert "нет HTML-тела" in out
    assert "Скачано новых: 0" in out
