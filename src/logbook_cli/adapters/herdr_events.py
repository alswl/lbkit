"""Read Herdr protocol 22 subscription replies and live observation hints."""

import asyncio
import json
from contextlib import asynccontextmanager, suppress

from logbook_cli.document import EXIT_ISSUES, LbError

LIMIT = 64 * 1024


class SubscriptionError(LbError):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(f"Herdr subscription failed: {reason}", EXIT_ISSUES)


async def frame(reader):
    try:
        line = await reader.readline()
    except OSError as exc:
        raise SubscriptionError("subscription_lost") from exc
    except ValueError as exc:
        raise SubscriptionError("subscription_invalid_frame") from exc
    if not line:
        raise SubscriptionError("subscription_lost")
    try:
        if not line.endswith(b"\n") or len(line) > LIMIT:
            raise ValueError
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError
        return value
    except ValueError as exc:
        raise SubscriptionError("subscription_invalid_frame") from exc


def pane_hint(value, panes):
    data = value.get("data")
    if (
        value.get("event") != "pane.agent_status_changed"
        or not isinstance(data, dict)
        or not isinstance(data.get("pane_id"), str)
        or data["pane_id"] not in panes
    ):
        raise SubscriptionError("subscription_unexpected_pane")
    return data["pane_id"]


async def acknowledge(reader, request_id, panes, count=lambda _: None):
    buffered = []
    for _ in range(129):
        response = await frame(reader)
        count("subscription_startup_frames")
        if "id" in response:
            if response["id"] != request_id:
                raise SubscriptionError("subscription_ack_mismatch")
            if isinstance(response.get("error"), dict):
                raise SubscriptionError("subscription_rejected")
            result = response.get("result")
            if (
                isinstance(result, dict)
                and result.get("type") == "subscription_started"
            ):
                return buffered
            raise SubscriptionError("subscription_invalid_ack")
        buffered.append(pane_hint(response, panes))
    raise SubscriptionError("subscription_startup_overflow")


@asynccontextmanager
async def subscribe(path, panes, *, count=lambda _: None):
    request_id = "lb-monitoring"
    try:
        async with asyncio.timeout(5):
            reader, writer = await asyncio.open_unix_connection(str(path), limit=LIMIT)
    except (OSError, TimeoutError) as exc:
        raise SubscriptionError("subscription_connect_failed") from exc
    try:
        request = {
            "id": request_id,
            "method": "events.subscribe",
            "params": {
                "subscriptions": [
                    {"type": "pane.agent_status_changed", "pane_id": pane}
                    for pane in panes
                ]
            },
        }
        try:
            async with asyncio.timeout(5):
                writer.write(json.dumps(request).encode() + b"\n")
                await writer.drain()
                buffered = await acknowledge(reader, request_id, panes, count)
        except SubscriptionError as exc:
            if exc.reason == "subscription_lost":
                raise SubscriptionError("subscription_ack_eof") from exc
            raise
        except TimeoutError as exc:
            raise SubscriptionError("subscription_ack_timeout") from exc
        except OSError as exc:
            raise SubscriptionError("subscription_write_failed") from exc
        yield reader, buffered
    finally:
        writer.close()
        with suppress(OSError):
            await writer.wait_closed()
