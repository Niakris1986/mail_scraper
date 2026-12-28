"""Общая настройка тестов: делает пакет `imap` импортируемым."""

from __future__ import annotations

import sys
from pathlib import Path

IMAP_DIR = Path(__file__).resolve().parent.parent / "imap"
if str(IMAP_DIR) not in sys.path:
    sys.path.insert(0, str(IMAP_DIR))
