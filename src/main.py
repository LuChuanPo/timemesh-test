"""
TimeMesh FastAPI application entry point.

Endpoints:
  POST /api/timezone/identify   — Module A: timezone resolution
  POST /api/meeting/suggest     — Module B: meeting time recommendation
  GET  /health                  — liveness check
"""

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from timezone_api import (
    TimezoneIdentifyRequest,
    TimezoneIdentifyResponse,
    identify_timezone,
)
from meeting_scheduler import (
    MeetingSuggestRequest,
    MeetingSuggestResponse,
    suggest_meeting_times,
)

app = FastAPI(
    title="TimeMesh API",
    description="Cross-timezone meeting scheduling — core backend services.",
    version="0.1.0",
)


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

@app.get("/health", tags=["system"])
async def health() -> dict:
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Module A: Timezone Identification
# ---------------------------------------------------------------------------

@app.post(
    "/api/timezone/identify",
    response_model=TimezoneIdentifyResponse,
    tags=["timezone"],
    summary="Identify timezone from IP or timezone string",
)
async def timezone_identify(request: TimezoneIdentifyRequest) -> TimezoneIdentifyResponse:
    """
    Resolve an IANA timezone name plus current UTC offset and DST flag.

    Provide **ip**, **timezone_str**, or both.
    If both are provided, `timezone_str` takes priority (no network call).
    """
    try:
        return await identify_timezone(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


# ---------------------------------------------------------------------------
# Module B: Meeting Time Recommendation
# ---------------------------------------------------------------------------

@app.post(
    "/api/meeting/suggest",
    response_model=MeetingSuggestResponse,
    tags=["meeting"],
    summary="Suggest top-5 meeting time slots for cross-timezone participants",
)
async def meeting_suggest(request: MeetingSuggestRequest) -> MeetingSuggestResponse:
    """
    Return the 5 best 1-hour meeting slots in the next 7 days.

    Slots are ranked by `comfort_score`:
    - 0.7 weight: proportion of participants within their working hours
    - 0.3 weight: proportion of participants not in sleep window (23:00–07:00)
    """
    try:
        return suggest_meeting_times(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


# ---------------------------------------------------------------------------
# Global exception handler (unexpected errors)
# ---------------------------------------------------------------------------

@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content={"detail": f"Internal server error: {type(exc).__name__}"},
    )
