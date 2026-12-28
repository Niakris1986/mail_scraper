"""Тесты утилит из pofd_common.py."""

from __future__ import annotations

from email.header import Header
from email.message import EmailMessage

import pytest

import pofd_common as pc


# --- decode_header_value --------------------------------------------------

def test_decode_header_value_none_and_empty():
    assert pc.decode_header_value(None) == ""
    assert pc.decode_header_value("") == ""


def test_decode_header_value_plain_ascii():
    assert pc.decode_header_value("Receipt #42") == "Receipt #42"


def test_decode_header_value_rfc2047_cyrillic():
    encoded = Header("Кассовый чек", "utf-8").encode()
    assert pc.decode_header_value(encoded) == "Кассовый чек"


def test_decode_header_value_invalid_bytes_replaced():
    # битая кодировка не должна ронять декодирование
    value = "=?utf-8?b?0JrQsNGB0YHQsA==?="
    assert pc.decode_header_value(value) == "Касса"


# --- get_html_body --------------------------------------------------------

def _make_msg(html_text: str | None = None, *, charset: str = "utf-8") -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = "Чек"
    msg.set_content("plain text fallback")
    if html_text is not None:
        msg.add_alternative(html_text, subtype="html", charset=charset)
    return msg


def test_get_html_body_returns_html():
    msg = _make_msg("<html><body>ИТОГ = 100.00</body></html>")
    body = pc.get_html_body(msg)
    assert body is not None
    assert "ИТОГ = 100.00" in body


def test_get_html_body_none_when_no_html():
    msg = _make_msg(None)
    assert pc.get_html_body(msg) is None


def test_get_html_body_cp1251():
    msg = _make_msg("<p>Кассовый чек</p>", charset="windows-1251")
    assert "Кассовый чек" in pc.get_html_body(msg)


# --- html_to_text ---------------------------------------------------------

def test_html_to_text_strips_tags_and_unescapes():
    html_text = (
        "<html><head><style>body{color:red}</style>"
        "<script>var x = 1;</script></head>"
        "<body><p>Электронный доступ к курсу 120077</p>"
        "<p>ИТОГ = 1 234.56 &amp; НДС</p></body></html>"
    )
    text = pc.html_to_text(html_text)
    assert "Электронный доступ к курсу 120077" in text
    assert "ИТОГ = 1 234.56 & НДС" in text
    assert "color:red" not in text
    assert "var x" not in text


def test_html_to_text_br_becomes_newline():
    text = pc.html_to_text("строка1<br>строка2<br/>строка3")
    assert text.splitlines() == ["строка1", "строка2", "строка3"]


def test_html_to_text_collapses_spaces_and_drops_empty_lines():
    text = pc.html_to_text("<div>   много    пробелов   </div><div></div><div>ок</div>")
    assert text.splitlines() == ["много пробелов", "ок"]


# --- safe_filename_part ---------------------------------------------------

@pytest.mark.parametrize(
    "raw, expected",
    [
        ("1234.56", "1234.56"),
        ("1 234.56", "1_234.56"),
        ("1 234,56", "1_234,56"),
        ('a\\b/c*d?e"f<g>h|i', "a_b_c_d_e_f_g_h_i"),
        ("  trim  ", "trim"),
        ("", ""),
    ],
)
def test_safe_filename_part(raw, expected):
    assert pc.safe_filename_part(raw) == expected


# --- parse_receipt --------------------------------------------------------

CLEAN_TEXT = """\
Кассовый чек от 15.03.2024
Электронный доступ к курсу 120077 для пользователя 394359959 (#120077-394359959-167596167)
ИТОГ = 1 234.56
"""


def test_parse_receipt_full():
    r = pc.parse_receipt(CLEAN_TEXT)
    assert r.course_id == "120077"
    assert r.date == "15.03.2024"
    assert r.total == "1_234.56"
    assert r.folder_name == "120077"
    assert r.file_base == "check_15.03.2024_1_234.56"


def test_parse_receipt_alt_course_id():
    text = "Номер документа #120077-394359959-167596167, дата 01.02.2024, ИТОГ = 500.00"
    r = pc.parse_receipt(text)
    assert r.course_id == "120077"
    assert r.folder_name == "120077"


def test_parse_receipt_prefers_primary_course_id():
    text = "к курсу 999 для ... (#120077-1-2) 01.01.2024 ИТОГ = 10.00"
    assert pc.parse_receipt(text).course_id == "999"


def test_parse_receipt_no_course_id_goes_to_unknown():
    r = pc.parse_receipt("дата 05.05.2024 ИТОГ = 99,90")
    assert r.course_id is None
    assert r.folder_name == pc.UNKNOWN_DIR
    assert r.total == "99,90"


def test_parse_receipt_missing_date_and_sum():
    r = pc.parse_receipt("вообще без полей")
    assert r.date == "nodate"
    assert r.total == "nosum"
    assert r.folder_name == "unknown"
    assert r.file_base == "check_nodate_nosum"


def test_parse_receipt_sum_with_spaces_and_comma():
    r = pc.parse_receipt("ИТОГ = 12 345,67")
    assert r.total == "12_345,67"


def test_parse_receipt_ignores_sum_without_decimals():
    # «ИТОГ = 100» — не сумма чека, должен сработать fallback
    r = pc.parse_receipt("ИТОГ = 100")
    assert r.total == "nosum"


# --- matching_bases / next_free_base --------------------------------------

def test_matching_bases_missing_folder(tmp_path):
    assert pc.matching_bases(tmp_path / "nope", "check") == []


def test_matching_bases_finds_exact_and_numbered(tmp_path):
    for name in ("check_a.html", "check_a.pdf", "check_a_1.html", "check_a_2.pdf",
                 "check_a_10.html", "check_ab.html", "check_a_1.txt", "other.pdf"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    assert pc.matching_bases(tmp_path, "check_a") == [
        "check_a", "check_a_1", "check_a_10", "check_a_2",
    ]


def test_matching_bases_ignores_dirs(tmp_path):
    (tmp_path / "check_a.pdf").mkdir()
    assert pc.matching_bases(tmp_path, "check_a") == []


def test_next_free_base_when_free(tmp_path):
    assert pc.next_free_base(tmp_path, "check_a") == "check_a"


def test_next_free_base_skips_taken(tmp_path):
    (tmp_path / "check_a.html").write_text("x", encoding="utf-8")
    assert pc.next_free_base(tmp_path, "check_a") == "check_a_1"
    (tmp_path / "check_a_1.pdf").write_text("x", encoding="utf-8")
    assert pc.next_free_base(tmp_path, "check_a") == "check_a_2"


def test_next_free_base_checks_both_extensions(tmp_path):
    # занят только .pdf — .html тоже нельзя использовать
    (tmp_path / "check_a.pdf").write_text("x", encoding="utf-8")
    assert pc.next_free_base(tmp_path, "check_a") == "check_a_1"


# --- IMAP-обёртки (с имитацией imaplib) ----------------------------------

class FakeMail:
    """Минимальная имитация imaplib.IMAP4_SSL."""

    def __init__(self, typ="OK", data=None, search_result=None):
        self._typ = typ
        self._data = data if data is not None else [b"ok"]
        self._search_result = search_result
        self.calls = []
        self.logged_out = False

    def select(self, mailbox, readonly=False):
        self.calls.append(("select", mailbox, readonly))
        return self._typ, self._data

    def search(self, charset, *criteria):
        self.calls.append(("search", charset, criteria))
        return self._typ, self._search_result

    def fetch(self, num, spec):
        self.calls.append(("fetch", num, spec))
        return self._typ, self._data

    def logout(self):
        self.logged_out = True


def test_search_pofd_ids_ok():
    mail = FakeMail(search_result=[b"1 2 3"])
    ids = pc.search_pofd_ids(mail)
    assert ids == [b"1", b"2", b"3"]
    assert mail.calls[0] == ("select", f'"{pc.FOLDER}"', True)
    assert mail.calls[1][0] == "search"
    assert pc.SENDER in " ".join(mail.calls[1][2])


def test_search_pofd_ids_empty():
    assert pc.search_pofd_ids(FakeMail(search_result=[b""])) == []
    assert pc.search_pofd_ids(FakeMail(search_result=None)) == []


def test_search_pofd_ids_search_status_not_ok():
    # select() и search() используют один и тот же typ, поэтому
    # отдельно проверяем ветку поиска через почтовый объект с нужным ответом
    class SearchFails(FakeMail):
        def search(self, charset, *criteria):
            return "NO", [b"error"]

    assert pc.search_pofd_ids(SearchFails(search_result=[b"1"])) == []


def test_search_pofd_ids_select_failure_exits():
    mail = FakeMail(typ="NO", data=[b"no such folder"])
    with pytest.raises(SystemExit):
        pc.search_pofd_ids(mail)


def test_search_pofd_ids_custom_folder():
    mail = FakeMail(search_result=[b"7"])
    assert pc.search_pofd_ids(mail, folder="INBOX/Other") == [b"7"]
    assert mail.calls[0][1] == '"INBOX/Other"'


def test_connect_mail_missing_creds(monkeypatch, tmp_path):
    monkeypatch.setattr(pc, "ENV_PATH", tmp_path / "no.env")
    with pytest.raises(SystemExit) as exc:
        pc.connect_mail()
    assert "login" in str(exc.value)


def test_connect_mail_logs_in(monkeypatch, tmp_path):
    env = tmp_path / ".env"
    env.write_text("login=user@example.com\napp_password=secret\n", encoding="utf-8")
    monkeypatch.setattr(pc, "ENV_PATH", env)

    fake = FakeMail()
    fake.login = lambda login, password: fake.calls.append(("login", login, password))
    monkeypatch.setattr(pc.imaplib, "IMAP4_SSL", lambda host, port: fake)

    assert pc.connect_mail() is fake
    assert fake.calls == [("login", "user@example.com", "secret")]


def test_fetch_message_returns_message():
    raw = (
        "From: noreply@chek.pofd.ru\r\n"
        "Subject: Кассовый чек\r\n"
        "MIME-Version: 1.0\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n"
        "\r\n"
        "ИТОГ = 10.00\r\n"
    ).encode("utf-8")

    class M:
        def fetch(self, num, spec):
            return "OK", [(b"1 (RFC822)", raw), b")"]

    msg = pc.fetch_message(M(), b"1")
    assert msg is not None
    assert msg["From"] == "noreply@chek.pofd.ru"


def test_fetch_message_failure_returns_none():
    class M:
        def fetch(self, num, spec):
            return "NO", [None]

    assert pc.fetch_message(M(), b"1") is None


def test_fetch_message_empty_data_returns_none():
    class M:
        def fetch(self, num, spec):
            return "OK", []

    assert pc.fetch_message(M(), b"1") is None
