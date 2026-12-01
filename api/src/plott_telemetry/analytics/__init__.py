from datetime import UTC, date, datetime

from sqlalchemy import Date, cast, literal_column
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.sql.elements import Cast


def utc_today(now: datetime | None) -> date:
    now = datetime.now(UTC) if now is None else now
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    return now.astimezone(UTC).date()


def utc_day(hour: InstrumentedAttribute[datetime]) -> Cast[date]:
    return cast(hour.op("AT TIME ZONE")(literal_column("'UTC'")), Date)
