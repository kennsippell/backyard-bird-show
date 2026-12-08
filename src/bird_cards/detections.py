from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, time
from http.cookiejar import CookieJar
from zoneinfo import ZoneInfo


class DetectorError(RuntimeError):
    pass


@dataclass(frozen=True)
class Detection:
    scientific_name: str
    common_name: str
    detected_at: datetime
    confidence: float


def _parse_timestamp(row: dict, timezone: ZoneInfo) -> datetime:
    raw_timestamp = row.get("timestamp")
    if isinstance(raw_timestamp, str) and raw_timestamp:
        parsed = datetime.fromisoformat(raw_timestamp.replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone) if parsed.tzinfo is None else parsed

    date_text = row.get("date")
    time_text = row.get("time")
    if not isinstance(date_text, str) or not isinstance(time_text, str):
        raise DetectorError("Detection is missing timestamp/date/time")
    try:
        return datetime.combine(
            date.fromisoformat(date_text),
            time.fromisoformat(time_text),
            tzinfo=timezone,
        )
    except ValueError as error:
        raise DetectorError(f"Detection has an invalid date/time: {date_text} {time_text}") from error


class BirdNetGoClient:
    def __init__(
        self,
        base_url: str,
        timezone: ZoneInfo,
        page_size: int = 1000,
        username: str = "birdnet-client",
        password: str = "",
        timeout: float = 30,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timezone = timezone
        self._page_size = page_size
        self._username = username
        self._password = password
        self._timeout = timeout
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(CookieJar())
        )

    def _request(self, url: str, data: bytes | None = None) -> tuple[int, bytes]:
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers)
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise DetectorError(f"Could not contact BirdNET-Go at {self._base_url}: {error}") from error

    def _login(self) -> bool:
        login_url = f"{self._base_url}/api/v2/auth/login"
        payload = json.dumps(
            {"username": self._username or "birdnet-client", "password": self._password}
        ).encode("utf-8")
        status, body = self._request(login_url, payload)
        if status != 200:
            return False
        try:
            redirect_url = json.loads(body).get("redirectUrl")
        except (json.JSONDecodeError, AttributeError):
            return False
        if not isinstance(redirect_url, str) or not redirect_url:
            return False
        if redirect_url.startswith("/"):
            redirect_url = self._base_url + redirect_url
        status, _ = self._request(redirect_url)
        return status in (200, 302)

    def list_detections(self, start: date, end: date) -> list[Detection]:
        rows: list[dict] = []
        offset = 0
        total: int | None = None

        while total is None or offset < total:
            query = urllib.parse.urlencode(
                {
                    "start_date": start.isoformat(),
                    "end_date": end.isoformat(),
                    "limit": self._page_size,
                    "offset": offset,
                    "sortBy": "date_asc",
                }
            )
            url = f"{self._base_url}/api/v2/detections?{query}"
            status, body = self._request(url)
            if status == 401 and self._password and self._login():
                status, body = self._request(url)
            if status != 200:
                raise DetectorError(f"BirdNET-Go detections request returned HTTP {status}")
            try:
                response = json.loads(body)
            except json.JSONDecodeError as error:
                raise DetectorError("BirdNET-Go returned invalid JSON") from error

            if isinstance(response, list):
                page = response
            elif isinstance(response, dict):
                page = response.get("data")
            else:
                raise DetectorError("BirdNET-Go returned an unexpected response type")
            if not isinstance(page, list):
                raise DetectorError("BirdNET-Go response has no detections list")
            if not page:
                break
            if isinstance(response, dict) and isinstance(response.get("total"), int):
                total = response["total"]

            for row in page:
                if not isinstance(row, dict):
                    raise DetectorError("BirdNET-Go returned a malformed detection row")
                scientific = row.get("scientificName")
                common = row.get("commonName")
                confidence = row.get("confidence")
                if not isinstance(scientific, str) or not scientific.strip():
                    raise DetectorError("BirdNET-Go detection is missing scientificName")
                if not isinstance(common, str):
                    common = scientific
                try:
                    score = float(confidence)
                except (TypeError, ValueError) as error:
                    raise DetectorError("BirdNET-Go detection has invalid confidence") from error
                if not 0 <= score <= 1:
                    raise DetectorError(f"BirdNET-Go confidence is outside 0..1: {score}")
                rows.append(
                    Detection(
                        scientific_name=scientific.strip(),
                        common_name=common.strip(),
                        detected_at=_parse_timestamp(row, self._timezone),
                        confidence=score,
                    )
                )

            offset += len(page)
            if total is None and len(page) < self._page_size:
                break
            if total is not None and offset >= total:
                break

        return rows
