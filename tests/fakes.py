"""Stand-ins for the core AiDot integration's objects."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from aidot.exceptions import AidotAuthFailed
import aiohttp


def unauthorized() -> aiohttp.ClientResponseError:
    """The error AiDot's cloud raises with code 21026."""
    return aiohttp.ClientResponseError(
        request_info=None,  # type: ignore[arg-type]
        history=(),
        status=401,
        message="",
    )


class FakeClient:
    """AidotClient with scripted cloud responses."""

    def __init__(self, failures: int = 0, error: Exception | None = None) -> None:
        self.failures = failures
        self.error = error or unauthorized()
        self.calls: list[tuple[str, Any]] = []
        self.logins = 0
        self.login_info = {"accessToken": "old"}

    async def async_session_get(self, params: str, headers: Any = None) -> Any:
        self.calls.append(("get", params, headers))
        if self.failures:
            self.failures -= 1
            raise self.error
        return {"ok": params}

    async def async_session_post(self, params: str, data: Any, headers: Any = None) -> Any:
        self.calls.append(("post", params, headers))
        if self.failures:
            self.failures -= 1
            raise self.error
        return {"ok": params}

    async def async_post_login(self) -> dict:
        self.logins += 1
        self.login_info = {"accessToken": f"new{self.logins}"}
        return self.login_info


class LibraryRetryClient(FakeClient):
    """Mimics python-aidot: on a 401 it retries itself once through self."""

    async def async_session_get(self, params: str, headers: Any = None) -> Any:
        self.calls.append(("get", params, headers))
        if self.failures:
            self.failures -= 1
            if headers is None:
                return await self.async_session_get(params, headers="inner")
            raise AidotAuthFailed()
        return {"ok": params}


@dataclass
class FakeStatus:
    online: bool = True
    on: bool = False
    dimming: int = 255
    effect: str = "Christmas"


class FakeDeviceClient:
    def __init__(self, online: bool = True) -> None:
        self.status = FakeStatus(online=online)
        self.sent: list[dict[str, Any]] = []

    async def send_dev_attr(self, attrs: dict[str, Any]) -> None:
        self.sent.append(dict(attrs))


class FakeDeviceCoordinator:
    def __init__(self, device_client: FakeDeviceClient) -> None:
        self.device_client = device_client
        self.pushed: list[Any] = []

    def async_set_updated_data(self, data: Any) -> None:
        self.pushed.append(data)


@dataclass
class FakeManager:
    """AidotDeviceManagerCoordinator."""

    client: FakeClient
    device_coordinators: dict[str, FakeDeviceCoordinator] = field(default_factory=dict)
    token_saves: int = 0

    def token_fresh_cb(self) -> None:
        self.token_saves += 1
