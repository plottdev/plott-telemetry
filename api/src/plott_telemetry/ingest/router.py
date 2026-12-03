import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated, Never

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from plott_telemetry.db.engine import get_session
from plott_telemetry.db.models import IngestBatch, IngestRejection, RawEvent
from plott_telemetry.ingest.schema import RejectionReason, validate_envelope, validate_event

router = APIRouter()
MAX_BODY_BYTES = 16_384


def parse_int(value: str) -> int:
    # Larger integers are outside every accepted range, even if they occur in ignored fields.
    return int(value) if len(value) <= 7 else 1_000_001


def reject_non_json_constant(_: str) -> Never:
    raise ValueError("Non-JSON numeric constant")


async def record_rejections(
    session: AsyncSession, received_hour: datetime, counts_by_reason: Mapping[RejectionReason, int]
) -> None:
    if not counts_by_reason:
        return
    # Acquire conflicting row locks in the same order across concurrent batches.
    statement = pg_insert(IngestRejection).values(
        [
            {"received_hour": received_hour, "reason": reason, "count": count}
            for reason, count in sorted(counts_by_reason.items())
        ]
    )
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[IngestRejection.received_hour, IngestRejection.reason],
            set_={"count": IngestRejection.count + statement.excluded.count},
        )
    )


async def reject_envelope(
    session: AsyncSession, received_hour: datetime, reason: RejectionReason
) -> JSONResponse:
    async with session.begin():
        await record_rejections(session, received_hour, {reason: 1})
    return JSONResponse({"error": reason}, status_code=413 if reason == "too_large" else 400)


@router.post(
    "/v1/events",
    operation_id="ingest_events",
    status_code=204,
    response_class=Response,
    responses={400: {"description": "Invalid envelope"}, 413: {"description": "Payload too large"}},
)
async def ingest_events(
    request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> Response:
    received_hour = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    content_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if content_type != "application/json":
        return await reject_envelope(session, received_hour, "invalid_content_type")

    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY_BYTES:
            return await reject_envelope(session, received_hour, "too_large")
        body.extend(chunk)
    try:
        payload = json.loads(body, parse_int=parse_int, parse_constant=reject_non_json_constant)
    except (ValueError, RecursionError):
        return await reject_envelope(session, received_hour, "malformed_json")

    envelope = validate_envelope(payload)
    if isinstance(envelope, str):
        return await reject_envelope(session, received_hour, envelope)

    fields, delivery, events = envelope
    rows = []
    rejections: Counter[RejectionReason] = Counter()
    for event in events:
        result = validate_event(event)
        if isinstance(result, str):
            rejections[result] += 1
        else:
            rows.append({"received_hour": received_hour, **fields, **asdict(result)})

    async with session.begin():
        if delivery is not None:
            # A concurrent re-send waits here for the first delivery to commit.
            stored = await session.scalar(
                pg_insert(IngestBatch)
                .values(received_hour=received_hour, session_id=fields["session_id"], **delivery)
                .on_conflict_do_nothing()
                .returning(IngestBatch.batch_id)
            )
            if stored is None:
                await record_rejections(session, received_hour, {"duplicate_batch": 1})
                return Response(status_code=204)
        if rows:
            await session.execute(insert(RawEvent), rows, execution_options={"render_nulls": True})
        await record_rejections(session, received_hour, rejections)
    return Response(status_code=204)
