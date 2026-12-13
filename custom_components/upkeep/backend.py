"""Talk to a local database or an authenticated standalone Upkeep server."""

import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

from aiohttp import ClientError, ClientTimeout
from yarl import URL

from .maintenance import Invalid, Store
from .operations import dispatch


class BackendError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def server_url(value):
    url = URL(value.strip())
    if (url.scheme not in ("http", "https") or not url.host or url.user is not None
            or url.path not in ("", "/") or url.query_string or url.fragment):
        raise ValueError("Expected a base HTTP or HTTPS address.")
    # Access the port here so invalid syntax is rejected during configuration.
    if url.port is None or not 1 <= url.port <= 65535:
        raise ValueError("Invalid server port.")
    return str(url.origin())


class LocalBackend:
    def __init__(self, hass):
        self.hass = hass
        self.store = Store(hass.config.path("upkeep", "upkeep.sqlite3"))

    async def request(self, method, path, data=None):
        now = datetime.now(ZoneInfo(self.hass.config.time_zone)).date()
        try:
            return await self.hass.async_add_executor_job(dispatch, self.store, now, method, path, data)
        except Invalid as exc:
            raise BackendError("invalid", str(exc)) from exc
        except LookupError as exc:
            raise BackendError("not_found", str(exc)) from exc
        except sqlite3.Error as exc:
            raise BackendError("unavailable", "Could not access the Upkeep database.") from exc


class ConnectedBackend:
    def __init__(self, session, url, token):
        self.session = session
        self.url = server_url(url)
        self.token = token

    async def request(self, method, path, data=None):
        headers = {"Authorization": "Bearer " + self.token}
        try:
            async with self.session.request(
                method, self.url + "/ha-api" + path, headers=headers, json=data,
                timeout=ClientTimeout(total=8), allow_redirects=False,
            ) as response:
                if response.status == 401:
                    raise BackendError("invalid_auth", "The Upkeep server rejected the connection token.")
                if response.status == 404 and method == "GET":
                    raise BackendError("unavailable", "The Upkeep connection is disabled or needs a server update.")
                if response.status not in (200, 400, 404):
                    raise BackendError("unavailable", "The Upkeep server is unavailable.")
                try:
                    body = await response.json()
                except ValueError as exc:
                    raise BackendError("unavailable", "The Upkeep server returned an invalid response.") from exc
                if response.status != 200:
                    code = "invalid" if response.status == 400 else "not_found"
                    message = body.get("error", "The request could not be completed.") if isinstance(body, dict) else "The request could not be completed."
                    raise BackendError(code, str(message)[:500])
                return body
        except (ClientError, TimeoutError) as exc:
            raise BackendError("unavailable", "Could not reach the Upkeep server.") from exc
