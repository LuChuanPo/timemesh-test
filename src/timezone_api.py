"""
Module A: Timezone Identification API

POST /api/timezone/identify
Input:  { "ip": "...", "timezone_str": "..." }  (at least one required)
Output: { "iana_name": "Asia/Shanghai", "utc_offset": "+08:00", "is_dst": false }
"""

from __future__ import annotations

import re
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Optional

import httpx
from pydantic import BaseModel, model_validator, field_validator


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

class TimezoneIdentifyRequest(BaseModel):
    ip: Optional[str] = None
    timezone_str: Optional[str] = None

    @model_validator(mode="after")
    def at_least_one_field(self) -> "TimezoneIdentifyRequest":
        if not self.ip and not self.timezone_str:
            raise ValueError("At least one of 'ip' or 'timezone_str' must be provided.")
        return self

    @field_validator("ip", mode="before")
    @classmethod
    def validate_ip(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if not v:
            return None
        # Basic IP format check (IPv4 and IPv6 allowed)
        ipv4_pattern = re.compile(
            r"^(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d\d?)$"
        )
        ipv6_pattern = re.compile(r"^[0-9a-fA-F:]+$")
        if not (ipv4_pattern.match(v) or ipv6_pattern.match(v)):
            raise ValueError(f"Invalid IP address format: {v!r}")
        return v


class TimezoneIdentifyResponse(BaseModel):
    iana_name: str
    utc_offset: str
    is_dst: bool


# ---------------------------------------------------------------------------
# Core logic
# ---------------------------------------------------------------------------

def _format_utc_offset(offset: timedelta) -> str:
    """Convert timedelta to '+HH:MM' / '-HH:MM' string."""
    total_seconds = int(offset.total_seconds())
    sign = "+" if total_seconds >= 0 else "-"
    abs_seconds = abs(total_seconds)
    hours, remainder = divmod(abs_seconds, 3600)
    minutes = remainder // 60
    return f"{sign}{hours:02d}:{minutes:02d}"


def _iana_from_timezone_str(tz_str: str) -> str:
    """Validate and normalise a timezone string to its IANA name."""
    tz_str = tz_str.strip()
    try:
        ZoneInfo(tz_str)
        return tz_str
    except (ZoneInfoNotFoundError, KeyError):
        raise ValueError(f"Unknown timezone: {tz_str!r}")


async def _iana_from_ip(ip: str) -> str:
    """Resolve an IP address to an IANA timezone via ip-api.com (free tier)."""
    url = f"http://ip-api.com/json/{ip}?fields=status,message,timezone"
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPError as exc:
        raise RuntimeError(f"ip-api.com request failed: {exc}") from exc

    if data.get("status") != "success":
        msg = data.get("message", "unknown error")
        raise ValueError(f"Cannot resolve timezone for IP {ip!r}: {msg}")

    iana = data.get("timezone", "")
    if not iana:
        raise ValueError(f"ip-api.com returned empty timezone for IP {ip!r}")
    return iana


def _get_timezone_info(iana_name: str) -> TimezoneIdentifyResponse:
    """Build the response object for a validated IANA timezone name."""
    now_utc = datetime.now(tz=timezone.utc)
    zi = ZoneInfo(iana_name)
    now_local = now_utc.astimezone(zi)

    utc_offset = now_local.utcoffset()
    if utc_offset is None:
        raise RuntimeError(f"ZoneInfo({iana_name!r}) returned None utcoffset — unexpected")

    # DST detection: use min(Jan-1, Jul-1) offset as the standard (non-DST) reference.
    # Jan-1 alone is wrong for Southern Hemisphere zones (e.g. Australia/Sydney,
    # Pacific/Auckland) where January is summer (DST active).
    jan_1 = datetime(now_utc.year, 1, 1, tzinfo=timezone.utc).astimezone(zi)
    jul_1 = datetime(now_utc.year, 7, 1, tzinfo=timezone.utc).astimezone(zi)
    jan_off = jan_1.utcoffset()
    jul_off = jul_1.utcoffset()
    # std_offset is whichever of the two is the smaller UTC offset (standard time)
    std_offset = min(jan_off, jul_off, key=lambda td: td.total_seconds())  # type: ignore[arg-type]
    is_dst = utc_offset != std_offset

    return TimezoneIdentifyResponse(
        iana_name=iana_name,
        utc_offset=_format_utc_offset(utc_offset),
        is_dst=is_dst,
    )


# ---------------------------------------------------------------------------
# Public API handler
# ---------------------------------------------------------------------------

async def identify_timezone(request: TimezoneIdentifyRequest) -> TimezoneIdentifyResponse:
    """
    Entry point for POST /api/timezone/identify.

    Resolution order:
    1. If timezone_str is provided, validate it directly.
    2. If only ip is provided, look up timezone via ip-api.com.
    3. If both are provided, timezone_str takes priority (faster, no network call).
    """
    if request.timezone_str:
        iana_name = _iana_from_timezone_str(request.timezone_str)
        return _get_timezone_info(iana_name)

    # Only ip remains (validated by model_validator that at least one exists)
    if request.ip is None:
        raise ValueError("ip must be provided when timezone_str is absent")
    iana_name = await _iana_from_ip(request.ip)
    return _get_timezone_info(iana_name)
