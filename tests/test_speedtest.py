"""Run the speed test's local side against a fake controller."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
import struct

from aidot.aes_utils import aes_decrypt, aes_encrypt
from aidot.device_client import DeviceClient
import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("speedtest", ROOT / "tools" / "speedtest.py")
speedtest = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(speedtest)  # type: ignore[union-attr]

pytestmark = pytest.mark.usefixtures("socket_enabled")

KEY_TEXT = "0123456789abcdef"


class FakeController:
    """Answers login, get and set requests like the real controller."""

    def __init__(self, lights: int = 72) -> None:
        self.key = bytearray(KEY_TEXT.encode())
        self.lights = lights
        self.canvas = f"01{lights:02x}00" + "0000000040" * lights
        self.asc = 100
        self.received: list[dict] = []
        self.server: asyncio.base_events.Server | None = None

    async def start(self) -> int:
        self.server = await asyncio.start_server(self._client, "127.0.0.1", 0)
        return self.server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        assert self.server
        self.server.close()
        await self.server.wait_closed()

    async def _reply(self, writer: asyncio.StreamWriter, msgtype: int, data: dict) -> None:
        body = aes_encrypt(json.dumps(data).encode(), self.key)
        writer.write(struct.pack(">HhI", 0x1EED, msgtype, len(body)) + body)
        await writer.drain()

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                header = await reader.readexactly(8)
                _magic, _msgtype, size = struct.unpack(">HHI", header)
                request = json.loads(aes_decrypt(await reader.readexactly(size), self.key))
                self.received.append(request)
                method = request["method"]
                if method == "pingreq":
                    await self._reply(writer, 2, {"service": "test", "method": "pingresp"})
                    continue
                self.asc += 1
                payload: dict = {"ascNumber": self.asc}
                if method == "getDevAttrReq":
                    payload["attr"] = {"colorSync": self.canvas, "stripAdjustCount": self.lights}
                if method == "setDevAttrReq" and "colorSync" in request["payload"]["attr"]:
                    self.canvas = request["payload"]["attr"]["colorSync"]
                await self._reply(
                    writer,
                    1,
                    {
                        "service": "device",
                        "method": method.replace("Req", "Resp"),
                        "seq": request["seq"],
                        "payload": payload,
                        "ack": {"code": 200},
                    },
                )
        except (asyncio.IncompleteReadError, ConnectionResetError):
            pass


@pytest.fixture
async def connected():
    controller = FakeController()
    port = await controller.start()
    device = {
        "id": "dev1",
        "name": "Eave Lights",
        "modelId": "LK.light.A002015",
        "aesKey": [KEY_TEXT],
        "password": "local",
    }
    dc = DeviceClient(device, {"id": "user1"}, client=None)  # type: ignore[arg-type]
    real_open = asyncio.open_connection

    async def open_local(_host, _port):
        return await real_open("127.0.0.1", port)

    speedtest.asyncio.open_connection = open_local  # DeviceClient uses asyncio directly
    try:
        await dc.connect("127.0.0.1")
        assert dc.status.online
        probe = speedtest.Probe(dc)
        probe.start()
        yield controller, probe
        await probe.stop()
        await dc.close()
    finally:
        speedtest.asyncio.open_connection = real_open
        await controller.stop()


async def test_reads_light_count_and_canvas(connected) -> None:
    controller, probe = connected
    seq = await probe.send(["colorSync", "stripAdjustCount"], "getDevAttrReq")
    assert await probe.wait_ack(seq)
    assert probe.strip_count == 72
    assert probe.canvas == controller.canvas


async def test_stop_and_wait_times_every_frame(connected, monkeypatch) -> None:
    controller, probe = connected
    monkeypatch.setattr(speedtest, "STOP_AND_WAIT_FRAMES", 10)

    result = await speedtest.stop_and_wait(probe, 72)

    assert result["frames_sent"] == 10
    assert result["replies"] == 10
    assert result["timeouts"] == 0
    assert result["reply_codes"] == {200: 10}
    # The last frame left the red dot on light 10.
    last = bytes.fromhex(controller.canvas)
    assert last[3 + 9 * 5 : 3 + 10 * 5] == bytes((255, 0, 0, 0, 0))


async def test_fixed_rate_counts_replies(connected, monkeypatch) -> None:
    _, probe = connected
    monkeypatch.setattr(speedtest, "RATE_SECONDS", 0.5)
    monkeypatch.setattr(speedtest, "ACK_TIMEOUT", 0.3)

    result = await speedtest.fixed_rate(probe, 72, 20)

    assert result["frames_sent"] == 10
    assert result["replies"] == 10
    assert 15 <= result["frames_per_second"] <= 21
