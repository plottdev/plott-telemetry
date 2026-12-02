from datetime import UTC, date, datetime

from sqlalchemy import Date, cast, func, literal_column
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.sql.elements import Cast


def utc_now(now: datetime | None) -> datetime:
    now = datetime.now(UTC) if now is None else now
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    return now.astimezone(UTC)


def utc_today(now: datetime | None) -> date:
    return utc_now(now).date()


def utc_day(hour: InstrumentedAttribute[datetime]) -> Cast[date]:
    return cast(hour.op("AT TIME ZONE")(literal_column("'UTC'")), Date)


def utc_month(hour: InstrumentedAttribute[datetime]) -> Cast[date]:
    utc_hour = hour.op("AT TIME ZONE")(literal_column("'UTC'"))
    return cast(func.date_trunc(literal_column("'month'"), utc_hour), Date)
