"""时间戳工具：集中一点，便于测试与演示保持一致的格式。"""
from __future__ import annotations

from datetime import datetime


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_code() -> str:
    return datetime.now().strftime("%Y%m%d")
