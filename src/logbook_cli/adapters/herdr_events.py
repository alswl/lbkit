"""Local Herdr subscription transport. Status frames are observation hints."""

import asyncio
import json
from contextlib import asynccontextmanager

from logbook_cli.document import EXIT_ISSUES, LbError

LIMIT = 64 * 1024


async def frame(reader):
    try:
        line = await reader.readline()
        if not line.endswith(b"\n") or len(line) > LIMIT:
            raise ValueError
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError
        return value
    except (OSError, ValueError) as exc:
        raise LbError("Herdr subscription lost or invalid", EXIT_ISSUES) from exc


def pane_hint(value, panes):
    data = value.get("data")
    if (
        value.get("event") != "pane.agent_status_changed"
        or not isinstance(data, dict)
        or not isinstance(data.get("pane_id"), str)
        or data["pane_id"] not in panes
    ):
        raise LbError("Unexpected Herdr subscription frame", EXIT_ISSUES)
    return data["pane_id"]


@asynccontextmanager
async def subscribe(path, panes):
    request_id = "lb-monitoring"
    async with asyncio.timeout(5):
        reader, writer = await asyncio.open_unix_connection(str(path), limit=LIMIT)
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
        writer.write(json.dumps(request).encode() + b"\n")
        buffered = []
        async with asyncio.timeout(5):
            await writer.drain()
            for _ in range(129):
                response = await frame(reader)
                if response.get("id") == request_id:
                    result = response.get("result")
                    if (
                        isinstance(result, dict)
                        and result.get("type") == "subscription_started"
                    ):
                        break
                    raise LbError("Herdr did not acknowledge subscription", EXIT_ISSUES)
                buffered.append(pane_hint(response, panes))
            else:
                raise LbError("Herdr subscription startup buffer overflow", EXIT_ISSUES)
        yield reader, buffered
    finally:
        writer.close()
        await writer.wait_closed()
