"""Deterministic leave validation (spec 5): no LLM involved."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

CONFIG = Path(__file__).resolve().parents[3] / "config" / "hr.yaml"


@lru_cache
def config() -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load(CONFIG.read_text())
    raw["holidays"] = {date.fromisoformat(str(d)) for d in raw.get("holidays", [])}
    return raw


def working_days(start: date, end: date, holidays: set[date] | None = None) -> list[date]:
    holidays = config()["holidays"] if holidays is None else holidays
    days, current = [], start
    while current <= end:
        if current.weekday() < 5 and current not in holidays:
            days.append(current)
        current += timedelta(days=1)
    return days


@dataclass(frozen=True)
class Existing:
    start: date
    end: date
    status: str


class LeaveRuleError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def validate(
    *,
    type_: str,
    start: date,
    end: date,
    today: date,
    available_days: Decimal,
    existing: list[Existing],
) -> Decimal:
    """Return the number of working days, or raise LeaveRuleError with a stable code."""
    types = config()["leave_types"]
    if type_ not in types:
        raise LeaveRuleError("unknown_type", f"Loại nghỉ không hợp lệ: {type_}")
    if end < start:
        raise LeaveRuleError("end_before_start", "Ngày kết thúc phải sau hoặc bằng ngày bắt đầu.")
    rule = types[type_]
    if (start - today).days < int(rule["notice_days"]):
        raise LeaveRuleError(
            "notice_period", f"Nghỉ {type_} cần báo trước ít nhất {rule['notice_days']} ngày."
        )
    days = working_days(start, end)
    if not days:
        raise LeaveRuleError("no_working_days", "Khoảng ngày này không có ngày làm việc nào.")
    if len(days) > int(rule["max_consecutive_days"]):
        raise LeaveRuleError(
            "too_long",
            f"Nghỉ {type_} tối đa {rule['max_consecutive_days']} ngày làm việc liên tiếp.",
        )
    for other in existing:
        if other.status in ("submitted", "approved", "pending_confirmation") and (
            start <= other.end and other.start <= end
        ):
            raise LeaveRuleError(
                "overlap", f"Trùng với đơn nghỉ {other.start:%d/%m/%Y}–{other.end:%d/%m/%Y}."
            )
    count = Decimal(len(days))
    if count > available_days:
        raise LeaveRuleError(
            "insufficient_balance", f"Không đủ số dư: cần {count} ngày, còn {available_days} ngày."
        )
    return count
