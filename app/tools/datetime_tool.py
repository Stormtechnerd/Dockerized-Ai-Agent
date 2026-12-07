"""Date and time utilities: current time, differences, offsets and weekdays."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.tools.base import BaseTool, ToolContext, ToolResult

_FORMATS = (
    "%Y-%m-%d", "%Y/%m/%d", "%d %B %Y", "%d %b %Y", "%B %d %Y", "%b %d %Y",
    "%B %d, %Y", "%b %d, %Y", "%d-%m-%Y", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M",
)


def _tz(name: str | None) -> ZoneInfo | timezone:
    if not name or name.upper() in {"UTC", "GMT", "Z"}:
        return timezone.utc
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"Unknown timezone '{name}'. Use an IANA name such as 'Asia/Kolkata'.") from exc


class DateTimeTool(BaseTool):
    name = "datetime"
    label = "Date & Time"
    description = (
        "Date/time calculations. Actions: 'now' (current date & time in a timezone), "
        "'difference' (time between two dates), 'add' (add/subtract days/weeks/hours/minutes "
        "to a date), 'weekday' (day of week for a date). Dates accept ISO (2026-12-25), "
        "'25 December 2026', 'today', 'tomorrow', 'yesterday'. Use for any scheduling question."
    )
    parameters = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["now", "difference", "add", "weekday"]},
            "timezone": {"type": "string", "description": "IANA timezone, default UTC."},
            "start": {"type": "string", "description": "Start date (difference)."},
            "end": {"type": "string", "description": "End date (difference)."},
            "date": {"type": "string", "description": "Base date (add / weekday)."},
            "days": {"type": "number"}, "weeks": {"type": "number"},
            "hours": {"type": "number"}, "minutes": {"type": "number"},
        },
        "required": ["action"],
        "additionalProperties": False,
    }

    def __init__(self, now_fn: Callable[[], datetime] | None = None) -> None:
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))

    def _now(self, tz: ZoneInfo | timezone) -> datetime:
        return self._now_fn().astimezone(tz)

    def parse(self, value: str, tz: ZoneInfo | timezone) -> datetime:
        raw = str(value or "").strip()
        if not raw:
            raise ValueError("A date value is required.")
        low = raw.lower()
        today = self._now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
        if low in {"today", "now"}:
            return self._now(tz) if low == "now" else today
        if low == "tomorrow":
            return today + timedelta(days=1)
        if low == "yesterday":
            return today - timedelta(days=1)
        cleaned = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", raw)
        try:
            parsed = datetime.fromisoformat(cleaned)
        except ValueError:
            parsed = None
            for fmt in _FORMATS:
                try:
                    parsed = datetime.strptime(cleaned, fmt)
                    break
                except ValueError:
                    continue
        if parsed is None:
            raise ValueError(f"Could not understand the date '{raw}'. Use YYYY-MM-DD.")
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=tz)

    @staticmethod
    def _describe(dt: datetime) -> dict[str, Any]:
        return {
            "iso": dt.isoformat(timespec="seconds"),
            "date": dt.date().isoformat(),
            "time": dt.strftime("%H:%M:%S"),
            "weekday": dt.strftime("%A"),
            "human": dt.strftime("%A, %d %B %Y, %H:%M %Z").strip(),
        }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:  # noqa: ARG002
        action = str(args.get("action", "")).strip().lower()
        try:
            tz = _tz(args.get("timezone"))
            if action == "now":
                now = self._now(tz)
                return ToolResult.success(action="now", timezone=str(tz), **self._describe(now))
            if action == "difference":
                start = self.parse(args.get("start") or "today", tz)
                end = self.parse(args.get("end", ""), tz)
                delta = end - start
                seconds = delta.total_seconds()
                days = seconds / 86400
                return ToolResult.success(
                    action="difference",
                    start=start.date().isoformat(), end=end.date().isoformat(),
                    days=round(days, 4) if not float(days).is_integer() else int(days),
                    weeks=round(days / 7, 2), hours=round(seconds / 3600, 2),
                    business_days=_business_days(start.date(), end.date()),
                    direction="future" if seconds >= 0 else "past",
                )
            if action == "add":
                base = self.parse(args.get("date") or "today", tz)
                offset = timedelta(
                    days=float(args.get("days") or 0), weeks=float(args.get("weeks") or 0),
                    hours=float(args.get("hours") or 0), minutes=float(args.get("minutes") or 0),
                )
                if abs(offset.days) > 365 * 1000:
                    raise ValueError("Offset is too large.")
                return ToolResult.success(action="add", base=base.date().isoformat(), **self._describe(base + offset))
            if action == "weekday":
                d = self.parse(args.get("date") or "today", tz)
                return ToolResult.success(action="weekday", date=d.date().isoformat(), weekday=d.strftime("%A"))
        except (ValueError, OverflowError) as exc:
            return ToolResult.failure(str(exc))
        return ToolResult.failure("action must be one of: now, difference, add, weekday.")

    def summarize(self, result: ToolResult) -> str:
        if not result.ok:
            return result.error or "failed"
        d = result.data
        return {
            "now": lambda: d["human"],
            "difference": lambda: f"{d['start']} → {d['end']}: {d['days']} days",
            "add": lambda: f"{d['base']} → {d['date']}",
            "weekday": lambda: f"{d['date']} is a {d['weekday']}",
        }[d["action"]]()


def _business_days(start: date, end: date) -> int:
    sign = 1 if end >= start else -1
    lo, hi = (start, end) if sign == 1 else (end, start)
    span = (hi - lo).days
    if span > 365 * 200:
        return sign * round(span * 5 / 7)
    full_weeks, rem = divmod(span, 7)
    count = full_weeks * 5
    for i in range(rem):
        if (lo + timedelta(days=full_weeks * 7 + i)).weekday() < 5:
            count += 1
    return sign * count
