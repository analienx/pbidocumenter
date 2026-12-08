"""Power BI Admin API client with retry and throttling handling."""

import logging
import posixpath
import time
import typing
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, unquote, urlsplit

import requests

logger = logging.getLogger(__name__)
_MAX_RETRY_AFTER_SECONDS = 300.0


def _retry_delay(raw_header: str | None, default: float) -> float:
    if raw_header is not None:
        try:
            return max(0.0, min(float(raw_header.strip()), _MAX_RETRY_AFTER_SECONDS))
        except ValueError:
            pass
    return max(0.0, min(default, _MAX_RETRY_AFTER_SECONDS))


@dataclass
class PagingState:
    """Tracks pagination state for API calls."""

    next_link: str | None = None
    has_more: bool = True


class PowerBIClient:
    """Client for Power BI Admin API with retry and throttling support."""

    BASE_URL = "https://api.powerbi.com/v1.0/myorg/admin"
    DEFAULT_PAGE_SIZE = 5000
    MAX_RETRIES = 3
    BACKOFF_BASE_SECONDS = 2

    def __init__(self: typing.Any, auth: typing.Any, page_size: int = DEFAULT_PAGE_SIZE) -> None:
        self.auth = auth
        self.page_size = page_size

    def _get_headers(self: typing.Any) -> typing.Any:
        """Get request headers with authorization."""
        return {
            "Authorization": f"Bearer {self.auth.get_token()}",
            "Content-Type": "application/json",
        }

    def _handle_throttle(self: typing.Any, response: requests.Response, attempt: int) -> typing.Any:
        """Handle throttling (429). Sleeps and returns True only when retries remain."""
        if response.status_code == 429 and attempt < self.MAX_RETRIES - 1:
            retry_after = _retry_delay(response.headers.get("Retry-After"), self.BACKOFF_BASE_SECONDS * (2**attempt))
            logger.warning(f"Throttled (429). Waiting {retry_after}s before retry {attempt + 1}")
            time.sleep(retry_after)
            return True
        return False

    def _handle_error(self: typing.Any, response: requests.Response, attempt: int) -> typing.Any:
        """Handle 5xx errors with exponential backoff when retries remain."""
        if response.status_code >= 500 and attempt < self.MAX_RETRIES - 1:
            backoff = self.BACKOFF_BASE_SECONDS * (2**attempt)
            logger.warning(f"Server error {response.status_code}. Waiting {backoff}s before retry {attempt + 1}")
            time.sleep(backoff)
            return True
        return False

    def _make_request(
        self: typing.Any,
        url: str,
        params: dict[str, Any] | None = None,
        attempt: int = 0,
    ) -> typing.Any:
        """Make HTTP request with retry logic."""
        try:
            response = requests.get(url, headers=self._get_headers(), params=params or {}, timeout=120)
        except requests.exceptions.RequestException as e:
            if attempt < self.MAX_RETRIES - 1:
                backoff = self.BACKOFF_BASE_SECONDS * (2**attempt)
                logger.warning(f"Request failed: {e}. Retrying in {backoff}s...")
                time.sleep(backoff)
                return self._make_request(url, params, attempt + 1)
            raise

        if response.status_code == 200:
            return response

        if self._handle_throttle(response, attempt) or self._handle_error(response, attempt):
            if attempt < self.MAX_RETRIES - 1:
                return self._make_request(url, params, attempt + 1)

        response.raise_for_status()
        return response

    def _paginate(self: typing.Any, endpoint: str, params: dict[str, Any] | None = None) -> typing.Any:
        """Paginate through API results."""
        results: list[typing.Any] = []
        state = PagingState()

        url = f"{self.BASE_URL}/{endpoint}"
        request_params = params.copy() if params else {}
        if "$top" not in request_params:
            request_params["$top"] = self.page_size

        visited_urls: set[str] = set()
        while state.has_more:
            if url in visited_urls and not request_params:
                raise ValueError("Power BI API continuation link repeated")
            visited_urls.add(url)
            logger.debug(f"Fetching: {url}")
            response = self._make_request(url, request_params)
            data = response.json()

            # Extract values from response
            if isinstance(data, list):
                batch = data
            elif isinstance(data, dict):
                batch = data.get("value", [] if not data else [data])
            else:
                raise ValueError("Power BI API pagination response must be a JSON object or list")
            if not isinstance(batch, list):
                raise ValueError("Power BI API 'value' must be a list")

            results.extend(batch)
            logger.debug(f"Retrieved {len(batch)} items, total: {len(results)}")

            # Check for continuation
            state.next_link = data.get("@odata.nextLink") if isinstance(data, dict) else None
            if state.next_link:
                next_url = urlsplit(state.next_link)
                base = urlsplit(self.BASE_URL)
                decoded_path = unquote(next_url.path)
                normalized_path = posixpath.normpath(decoded_path)
                if (
                    next_url.scheme != "https"
                    or next_url.hostname != base.hostname
                    or next_url.port is not None
                    or next_url.username is not None
                    or next_url.password is not None
                    or ".." in decoded_path.split("/")
                    or not normalized_path.startswith(base.path + "/")
                ):
                    raise ValueError("Untrusted Power BI continuation URL; bearer token not sent")
                url = state.next_link
                request_params = {}  # nextLink contains all params
            else:
                state.has_more = False

        logger.info(f"Completed pagination: {len(results)} total items from {endpoint}")
        return results

    def get_reports(self: typing.Any) -> typing.Any:
        """Get all reports across workspaces (requires Admin rights)."""
        logger.info("Fetching all reports from Power BI")
        return self._paginate("reports")

    def get_groups(self: typing.Any) -> typing.Any:
        """Get all workspaces (groups)."""
        logger.info("Fetching all workspaces from Power BI")
        return self._paginate("groups")

    def get_apps(self: typing.Any) -> typing.Any:
        """Get all apps."""
        logger.info("Fetching all apps from Power BI")
        return self._paginate("apps")

    def get_reports_in_group(self: typing.Any, group_id: str) -> typing.Any:
        """Get reports within a specific workspace (for testing/deep-dive)."""
        clean_id = str(group_id or "").strip()
        if not clean_id or "/" in clean_id or "\\" in clean_id or ".." in clean_id:
            raise ValueError(f"Invalid Power BI group_id: {group_id!r}")
        logger.info(f"Fetching reports in group {clean_id}")
        return self._paginate(f"groups/{quote(clean_id, safe='')}/reports")
