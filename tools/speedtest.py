#!/usr/bin/env python3
"""Measure how fast a Linkind permanent-light controller takes new patterns.

Run from WSL or any machine on the same network as the lights. Turn the AiDot
integration off in Home Assistant first: the controller handles one local
connection at a time.

    python3 -m venv .venv && .venv/bin/pip install python-aidot==0.3.59
    .venv/bin/python tools/speedtest.py --ip 192.168.x.y

It logs in to AiDot once to get the light's local key, then talks to the
controller directly over TCP port 10000. It prints a summary and writes
speedtest-results.json.

What it runs:
  1. Reads the current canvas and light count, to restore at the end.
  2. Stop-and-wait: send a frame, wait for the controller's reply, repeat.
     This is the fastest rate that never outruns the controller.
  3. Fixed rates (5 to 40 frames a second) with a red dot chasing along warm
     white, 5 seconds each. Watch the roofline: note where the dot stops
     moving smoothly.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
from getpass import getpass
import importlib.util
import json
import logging
import os
from pathlib import Path
import statistics
import struct
import sys
import time
from typing import Any

from aidot.aes_utils import aes_decrypt_to_json
from aidot.client import AidotClient
from aidot.const import CONF_AES_KEY, CONF_DEVICE_LIST, CONF_NAME, CONF_TYPE
from aidot.device_client import DeviceClient
import aiohttp

# The library logs every packet, with the light's local password, at WARNING.
logging.getLogger("aidot").setLevel(logging.ERROR)

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "pattern", ROOT / "custom_components" / "aidot_plus" / "pattern.py"
)
pattern = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(pattern)  # type: ignore[union-attr]

RED = (255, 0, 0, 0, 0)
WARM = (0, 0, 0, 0, 60)
RATES = (5, 10, 20, 30, 40)
STOP_AND_WAIT_FRAMES = 60
RATE_SECONDS = 5.0
ACK_TIMEOUT = 2.0


class Probe:
    """Owns the device connection's read side so it can time every reply."""

    def __init__(self, device_client: DeviceClient) -> None:
        self.dc = device_client
        self.sent: dict[str, float] = {}
        self.latencies: list[float] = []
        self.acked: set[str] = set()
        self.codes: dict[int, int] = {}
        self.canvas: str | None = None
        self.strip_count: int | None = None
        self._ack_event = asyncio.Event()
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        # Replace the library's reader with ours. It keeps sending heartbeats.
        if self.dc._receive_task:
            self.dc._receive_task.cancel()
        self._task = asyncio.create_task(self._read())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _read(self) -> None:
        reader = self.dc.reader
        while True:
            header = await reader.readexactly(8)
            _magic, _msgtype, size = struct.unpack(">HHI", header)
            body = await reader.readexactly(size)
            try:
                data = aes_decrypt_to_json(body, self.dc.aes_key)
            except Exception:
                continue
            self.dc.ping_count = 0
            payload = data.get("payload") or {}
            if payload.get("ascNumber"):
                self.dc.ascNumber = payload["ascNumber"]
            attr = payload.get("attr") or {}
            if "colorSync" in attr:
                self.canvas = attr["colorSync"]
            if "stripAdjustCount" in attr:
                self.strip_count = attr["stripAdjustCount"]
            method = data.get("method", "")
            if method.endswith("Resp") and method != "pingresp":
                seq = data.get("seq")
                if not seq:
                    # No seq echoed: credit the oldest open frame.
                    open_seqs = [s for s in self.sent if s not in self.acked]
                    seq = open_seqs[0] if open_seqs else None
                if seq not in self.sent or seq in self.acked:
                    continue  # a reply to something sent before this run
                code = (data.get("ack") or {}).get("code", 0)
                self.codes[code] = self.codes.get(code, 0) + 1
                self.acked.add(seq)
                self.latencies.append(time.perf_counter() - self.sent[seq])
                self._ack_event.set()

    async def send(self, attrs: dict[str, Any], method: str = "setDevAttrReq") -> str:
        seq = "ha93" + str(self.dc.seq_num + 1).zfill(5)
        self.sent[seq] = time.perf_counter()
        self._ack_event.clear()
        await self.dc.send_action(attrs, method)
        return seq

    async def wait_ack(self, seq: str) -> bool:
        deadline = time.perf_counter() + ACK_TIMEOUT
        while seq not in self.acked:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                return False
            self._ack_event.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._ack_event.wait(), remaining)
        return True

    def reset_stats(self) -> None:
        self.sent.clear()
        self.acked.clear()
        self.latencies.clear()
        self.codes.clear()


def frame(bulbs: int, step: int) -> dict[str, Any]:
    pixels = [WARM] * bulbs
    pixels[step % bulbs] = RED
    return {"EffectMode": 65535, "colorSync": pattern.build_canvas(pixels, bulbs)}


def summarize(probe: Probe, frames: int, seconds: float) -> dict[str, Any]:
    lat = sorted(probe.latencies)
    return {
        "frames_sent": frames,
        "replies": len(probe.acked),
        "frames_per_second": round(frames / seconds, 1) if seconds else None,
        "latency_ms_p50": round(statistics.median(lat) * 1000, 1) if lat else None,
        "latency_ms_p95": round(lat[int(len(lat) * 0.95) - 1] * 1000, 1) if lat else None,
        "reply_codes": dict(probe.codes),
    }


async def stop_and_wait(probe: Probe, bulbs: int) -> dict[str, Any]:
    probe.reset_stats()
    timeouts = 0
    start = time.perf_counter()
    for step in range(STOP_AND_WAIT_FRAMES):
        seq = await probe.send(frame(bulbs, step))
        if not await probe.wait_ack(seq):
            timeouts += 1
    elapsed = time.perf_counter() - start
    result = summarize(probe, STOP_AND_WAIT_FRAMES, elapsed)
    result["timeouts"] = timeouts
    return result


async def fixed_rate(probe: Probe, bulbs: int, fps: int) -> dict[str, Any]:
    probe.reset_stats()
    interval = 1 / fps
    frames = int(RATE_SECONDS * fps)
    start = time.perf_counter()
    for step in range(frames):
        await probe.send(frame(bulbs, step))
        next_at = start + (step + 1) * interval
        await asyncio.sleep(max(0, next_at - time.perf_counter()))
    elapsed = time.perf_counter() - start
    await asyncio.sleep(ACK_TIMEOUT)  # let late replies land
    result = summarize(probe, frames, elapsed)
    result["target_fps"] = fps
    return result


async def run(args: argparse.Namespace) -> int:
    email = os.environ.get("AIDOT_EMAIL") or input("AiDot email: ")
    password = os.environ.get("AIDOT_PASSWORD") or getpass("AiDot password: ")

    async with aiohttp.ClientSession() as session:
        client = AidotClient(session=session, country_code="US", username=email, password=password)
        await client.async_post_login()
        if client._discover is not None:  # UDP discovery isn't needed with an IP
            client._discover.close()
            client._discover = None
        devices = (await client.async_get_all_device())[CONF_DEVICE_LIST]
        lights = [
            d
            for d in devices
            if d.get(CONF_TYPE) == "light"
            and d.get(CONF_AES_KEY)
            and d[CONF_AES_KEY][0]
            and args.name.lower() in (d.get(CONF_NAME) or "").lower()
        ]
        if not lights:
            print(f"No AiDot light named like {args.name!r}.")
            return 1
        device = dict(lights[0])
        cloud_ip = (device.get("properties") or {}).get("ipAddress")
        device.pop("properties", None)  # we connect ourselves
        ip = args.ip or cloud_ip
        if not ip:
            print("Pass --ip with the controller's address (the eero app lists it).")
            return 1
        print(f"Light: {device.get(CONF_NAME)} ({device.get('modelId')}) at {ip}")

        dc = DeviceClient(device, client.login_info, client)
        await dc.connect(ip)
        if not dc.status.online:
            print("Couldn't log in to the controller. Is AiDot still enabled in Home Assistant?")
            return 1

        probe = Probe(dc)
        probe.start()
        results: dict[str, Any] = {"ip": ip, "model": device.get("modelId")}
        try:
            await probe.send(["colorSync", "stripAdjustCount", "EffectMode"], "getDevAttrReq")
            await asyncio.sleep(1.5)
            bulbs = args.bulbs or probe.strip_count or 0
            if not bulbs and probe.canvas:
                bulbs = bytes.fromhex(probe.canvas)[1]
            bulbs = bulbs or 72
            results["lights"] = bulbs
            results["controller_reported_count"] = probe.strip_count
            print(f"Lights: {bulbs} (controller says {probe.strip_count})")
            original = probe.canvas

            print(f"\nStop-and-wait, {STOP_AND_WAIT_FRAMES} frames...")
            results["stop_and_wait"] = await stop_and_wait(probe, bulbs)
            print(json.dumps(results["stop_and_wait"]))

            results["fixed_rates"] = []
            for fps in RATES:
                print(f"\n{fps} frames/s for {RATE_SECONDS:.0f}s. Watch the red dot.")
                outcome = await fixed_rate(probe, bulbs, fps)
                results["fixed_rates"].append(outcome)
                print(json.dumps(outcome))

            if original:
                await probe.send({"EffectMode": 65535, "colorSync": original})
                await asyncio.sleep(1)
        finally:
            await probe.stop()
            await dc.close()
            await client.async_cleanup()

    out = Path("speedtest-results.json")
    out.write_text(json.dumps(results, indent=2))
    print(f"\nSaved {out.resolve()}")
    print("Turn the AiDot integration back on in Home Assistant.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ip", help="controller IP address")
    parser.add_argument("--name", default="Eave", help="AiDot light name to match (default: Eave)")
    parser.add_argument("--bulbs", type=int, help="override the light count")
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
