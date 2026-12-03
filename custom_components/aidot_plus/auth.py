"""Keep the core AiDot integration logged in to the AiDot cloud.

The core integration only logs in when it has no token. When AiDot rejects a
token (error 21026, "Please login again") and the refresh doesn't help, every
cloud call fails until someone reloads the integration. Built-in effects go
through the cloud, so they stop working.

This wraps the two request methods on the core integration's AidotClient: on an
auth failure it logs in again with the stored account and retries once.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import contextvars
import logging
import time
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

try:
    from aidot.exceptions import AidotAuthFailed, AidotUserOrPassIncorrect
except ImportError:  # The core aidot integration isn't installed yet.

    class AidotAuthFailed(Exception):  # type: ignore[no-redef]
        """Stand-in so this module imports without python-aidot."""

    class AidotUserOrPassIncorrect(Exception):  # type: ignore[no-redef]
        """Stand-in so this module imports without python-aidot."""


_LOGGER = logging.getLogger(__name__)

PATCH_MARKER = "_aidot_plus_keeper"

# Wait this long between logins unless forced. A retry inside this window just
# reuses the login another call made.
RELOGIN_COOLDOWN = 60.0

# True while a wrapped request runs, so the library's own recursive retry
# doesn't trigger a second login.
_IN_REQUEST: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "aidot_plus_in_request", default=False
)


def is_auth_error(err: BaseException) -> bool:
    """Return True when the AiDot cloud rejected our login."""
    if isinstance(err, AidotAuthFailed):
        return True
    return isinstance(err, aiohttp.ClientResponseError) and err.status == 401


class LoginKeeper:
    """Re-login wrapper for one core AiDot config entry."""

    def __init__(self, hass: HomeAssistant, aidot_entry: ConfigEntry) -> None:
        """Wrap the client for this entry."""
        self.hass = hass
        self.aidot_entry = aidot_entry
        self.coordinator: Any = None
        self._lock = asyncio.Lock()
        self._last_login: float | None = None
        self.relogins = 0

    def attach(self, coordinator: Any) -> None:
        """Wrap ``coordinator.client``. Safe to call again after a reload."""
        client = coordinator.client
        if getattr(client, PATCH_MARKER, None) is self and self.coordinator is coordinator:
            return
        self.coordinator = coordinator
        orig_get = type(client).async_session_get.__get__(client)
        orig_post = type(client).async_session_post.__get__(client)

        async def session_get(params: str, headers: Any = None) -> Any:
            return await self._call(lambda retry: orig_get(params, None if retry else headers))

        async def session_post(params: str, data: Any, headers: Any = None) -> Any:
            return await self._call(
                lambda retry: orig_post(params, data, None if retry else headers)
            )

        client.async_session_get = session_get
        client.async_session_post = session_post
        setattr(client, PATCH_MARKER, self)
        _LOGGER.debug("Watching AiDot login for %s", self.aidot_entry.title)

    async def _call(self, request: Callable[[bool], Awaitable[Any]]) -> Any:
        """Run a request; on an auth failure, log in again and retry once."""
        if _IN_REQUEST.get():
            return await request(False)
        token = _IN_REQUEST.set(True)
        try:
            try:
                return await request(False)
            except Exception as err:
                if not is_auth_error(err):
                    raise
                _LOGGER.info("AiDot rejected the login; logging in again")
            await self.async_relogin()
            # Retry without the caller's headers: they hold the old token.
            return await request(True)
        finally:
            _IN_REQUEST.reset(token)

    async def async_relogin(self, force: bool = False) -> None:
        """Log in with the stored account and save the new token."""
        if self.coordinator is None:
            raise HomeAssistantError("AiDot isn't set up yet.")
        async with self._lock:
            if (
                not force
                and self._last_login is not None
                and time.monotonic() - self._last_login < RELOGIN_COOLDOWN
            ):
                return
            client = self.coordinator.client
            try:
                await client.async_post_login()
            except AidotUserOrPassIncorrect as err:
                self.aidot_entry.async_start_reauth(self.hass)
                raise HomeAssistantError(
                    "AiDot says the password is wrong. Re-enter it under "
                    "Settings > Devices & services > AiDot."
                ) from err
            self._last_login = time.monotonic()
            self.relogins += 1
            # The core integration saves login_info to its config entry here,
            # so the new token survives a restart.
            self.coordinator.token_fresh_cb()
            _LOGGER.info("Logged in to AiDot again (%s)", self.aidot_entry.title)
