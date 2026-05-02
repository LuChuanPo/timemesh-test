"""
Unit tests for Module A: Timezone Identification API
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from unittest.mock import AsyncMock, patch, MagicMock
from datetime import timezone, timedelta

from timezone_api import (
    TimezoneIdentifyRequest,
    TimezoneIdentifyResponse,
    _format_utc_offset,
    _iana_from_timezone_str,
    _iana_from_ip,
    _get_timezone_info,
    identify_timezone,
)


# ---------------------------------------------------------------------------
# _format_utc_offset
# ---------------------------------------------------------------------------

class TestFormatUtcOffset:
    def test_positive_offset(self):
        assert _format_utc_offset(timedelta(hours=8)) == "+08:00"

    def test_negative_offset(self):
        assert _format_utc_offset(timedelta(hours=-5)) == "-05:00"

    def test_zero_offset(self):
        assert _format_utc_offset(timedelta(0)) == "+00:00"

    def test_fractional_offset(self):
        # UTC+5:30 (India)
        assert _format_utc_offset(timedelta(hours=5, minutes=30)) == "+05:30"

    def test_large_positive_offset(self):
        # UTC+14 (Line Islands)
        assert _format_utc_offset(timedelta(hours=14)) == "+14:00"

    def test_large_negative_offset(self):
        # UTC-12 (Baker Island)
        assert _format_utc_offset(timedelta(hours=-12)) == "-12:00"


# ---------------------------------------------------------------------------
# _iana_from_timezone_str
# ---------------------------------------------------------------------------

class TestIanaFromTimezoneStr:
    def test_valid_timezone(self):
        assert _iana_from_timezone_str("Asia/Shanghai") == "Asia/Shanghai"

    def test_valid_utc(self):
        assert _iana_from_timezone_str("UTC") == "UTC"

    def test_valid_us_eastern(self):
        assert _iana_from_timezone_str("America/New_York") == "America/New_York"

    def test_valid_with_whitespace(self):
        assert _iana_from_timezone_str("  Europe/London  ") == "Europe/London"

    def test_invalid_timezone(self):
        with pytest.raises(ValueError, match="Unknown timezone"):
            _iana_from_timezone_str("Invalid/Zone")

    def test_empty_string(self):
        with pytest.raises((ValueError, KeyError)):
            _iana_from_timezone_str("")

    def test_extreme_negative_utc_minus_12(self):
        # Baker Island / Howland Island
        assert _iana_from_timezone_str("Etc/GMT+12") == "Etc/GMT+12"

    def test_extreme_positive_utc_plus_14(self):
        # Line Islands, Kiribati
        assert _iana_from_timezone_str("Pacific/Kiritimati") == "Pacific/Kiritimati"


# ---------------------------------------------------------------------------
# _get_timezone_info
# ---------------------------------------------------------------------------

class TestGetTimezoneInfo:
    def test_utc_timezone(self):
        result = _get_timezone_info("UTC")
        assert result.iana_name == "UTC"
        assert result.utc_offset == "+00:00"
        assert isinstance(result.is_dst, bool)

    def test_shanghai_timezone(self):
        result = _get_timezone_info("Asia/Shanghai")
        assert result.iana_name == "Asia/Shanghai"
        assert result.utc_offset == "+08:00"
        assert result.is_dst is False  # China has no DST

    def test_response_type(self):
        result = _get_timezone_info("America/New_York")
        assert isinstance(result, TimezoneIdentifyResponse)
        assert result.iana_name == "America/New_York"
        # Offset is either -05:00 (EST) or -04:00 (EDT)
        assert result.utc_offset in ("-05:00", "-04:00")

    def test_india_fractional_offset(self):
        result = _get_timezone_info("Asia/Kolkata")
        assert result.utc_offset == "+05:30"
        assert result.is_dst is False  # India has no DST

    def test_pacific_kiritimati(self):
        result = _get_timezone_info("Pacific/Kiritimati")
        assert result.utc_offset == "+14:00"

    def test_etc_gmt_plus_12(self):
        # Etc/GMT+12 is UTC-12 (POSIX sign convention is inverted)
        result = _get_timezone_info("Etc/GMT+12")
        assert result.utc_offset == "-12:00"


# ---------------------------------------------------------------------------
# _iana_from_ip (mocked)
# ---------------------------------------------------------------------------

class TestIanaFromIp:
    @pytest.mark.asyncio
    async def test_successful_ip_lookup(self):
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "status": "success",
            "timezone": "Asia/Shanghai",
        }
        mock_response.raise_for_status = MagicMock()

        with patch("timezone_api.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.get = AsyncMock(return_value=mock_response)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_cls.return_value = mock_client

            result = await _iana_from_ip("1.2.3.4")
            assert result == "Asia/Shanghai"

    @pytest.mark.asyncio
    async def test_ip_lookup_failure_status(self):
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "status": "fail",
            "message": "private range",
        }
        mock_response.raise_for_status = MagicMock()

        with patch("timezone_api.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.get = AsyncMock(return_value=mock_response)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_cls.return_value = mock_client

            with pytest.raises(ValueError, match="Cannot resolve timezone"):
                await _iana_from_ip("192.168.1.1")

    @pytest.mark.asyncio
    async def test_ip_lookup_empty_timezone(self):
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "status": "success",
            "timezone": "",
        }
        mock_response.raise_for_status = MagicMock()

        with patch("timezone_api.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.get = AsyncMock(return_value=mock_response)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_cls.return_value = mock_client

            with pytest.raises(ValueError, match="empty timezone"):
                await _iana_from_ip("8.8.8.8")

    @pytest.mark.asyncio
    async def test_ip_lookup_network_error(self):
        import httpx as _httpx

        with patch("timezone_api.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.get = AsyncMock(
                side_effect=_httpx.ConnectError("connection refused")
            )
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_cls.return_value = mock_client

            with pytest.raises(RuntimeError, match="ip-api.com request failed"):
                await _iana_from_ip("8.8.8.8")


# ---------------------------------------------------------------------------
# TimezoneIdentifyRequest validation
# ---------------------------------------------------------------------------

class TestTimezoneIdentifyRequestValidation:
    def test_both_empty_raises(self):
        with pytest.raises(Exception):
            TimezoneIdentifyRequest(ip=None, timezone_str=None)

    def test_ip_only_valid(self):
        req = TimezoneIdentifyRequest(ip="8.8.8.8")
        assert req.ip == "8.8.8.8"
        assert req.timezone_str is None

    def test_timezone_str_only_valid(self):
        req = TimezoneIdentifyRequest(timezone_str="Asia/Shanghai")
        assert req.timezone_str == "Asia/Shanghai"
        assert req.ip is None

    def test_both_provided(self):
        req = TimezoneIdentifyRequest(ip="8.8.8.8", timezone_str="Asia/Shanghai")
        assert req.ip == "8.8.8.8"
        assert req.timezone_str == "Asia/Shanghai"

    def test_invalid_ip_format(self):
        with pytest.raises(Exception, match="Invalid IP address format"):
            TimezoneIdentifyRequest(ip="not-an-ip", timezone_str=None)

    def test_empty_string_ip_treated_as_none(self):
        # Empty string should be treated as None, requiring timezone_str
        with pytest.raises(Exception):
            TimezoneIdentifyRequest(ip="", timezone_str=None)

    def test_valid_ipv6(self):
        req = TimezoneIdentifyRequest(ip="2001:4860:4860::8888", timezone_str="UTC")
        assert req.ip is not None


# ---------------------------------------------------------------------------
# identify_timezone (integration-level, timezone_str path)
# ---------------------------------------------------------------------------

class TestIdentifyTimezone:
    @pytest.mark.asyncio
    async def test_timezone_str_path(self):
        req = TimezoneIdentifyRequest(timezone_str="Asia/Tokyo")
        result = await identify_timezone(req)
        assert result.iana_name == "Asia/Tokyo"
        assert result.utc_offset == "+09:00"
        assert result.is_dst is False

    @pytest.mark.asyncio
    async def test_timezone_str_takes_priority(self):
        # When both are provided, timezone_str is used — no network call needed
        req = TimezoneIdentifyRequest(ip="8.8.8.8", timezone_str="Asia/Shanghai")
        result = await identify_timezone(req)
        assert result.iana_name == "Asia/Shanghai"

    @pytest.mark.asyncio
    async def test_invalid_timezone_str_raises(self):
        req = TimezoneIdentifyRequest(timezone_str="Fake/Zone")
        with pytest.raises(ValueError, match="Unknown timezone"):
            await identify_timezone(req)

    @pytest.mark.asyncio
    async def test_ip_path_delegates_to_ip_lookup(self):
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "status": "success",
            "timezone": "Europe/Berlin",
        }
        mock_response.raise_for_status = MagicMock()

        with patch("timezone_api.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.get = AsyncMock(return_value=mock_response)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_cls.return_value = mock_client

            req = TimezoneIdentifyRequest(ip="8.8.8.8")
            result = await identify_timezone(req)
            assert result.iana_name == "Europe/Berlin"
