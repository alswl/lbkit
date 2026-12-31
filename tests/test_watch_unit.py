import asyncio
from contextlib import asynccontextmanager
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from test_monitoring_inbox_unit import BINDING, holder, state

from logbook_cli import wait_state
from logbook_cli.adapters import herdr_events, watch
from logbook_cli.services import async_monitoring, monitoring_inbox


def options(mode, **kwargs):
    return watch.policy(
        {"version": 1, "targets": {"a": {"mode": mode, **kwargs}}}, ["a"]
    )["targets"]["a"]


class WatchTests(IsolatedAsyncioTestCase):
    def test_invalid(self):
        for args in (
            dict(mode="auto", initial_s=1),
            dict(mode="wait", wait_timeout_s=True),
            dict(mode="poll", initial_s=31),
            dict(mode="poll", factor=1),
            dict(mode="poll", max_s=float("inf")),
            dict(mode="poll", stable_count=2.5),
        ):
            with self.assertRaises(ValueError):
                options(**args)
        for sessions in ([], ["a", "a"]):
            with self.assertRaises(ValueError):
                watch.policy(
                    {"version": 1, "targets": {"a": {"mode": "auto"}}}, sessions
                )

    async def test_poll_backoff_and_reset(self):
        c = watch.Collector(BINDING, options("poll", max_s=4))
        before = {"state": "idle", "state_change_seq": 1}
        with patch.object(asyncio, "sleep", new_callable=AsyncMock) as sleep:
            for _ in range(7):
                await c.next_sample(before, AsyncMock(return_value=before))
            self.assertEqual(
                [call.args[0] for call in sleep.await_args_list], [2, 2, 2, 3, 3, 3, 4]
            )
            await c.next_sample(
                before, AsyncMock(return_value=before | {"state_change_seq": 2})
            )
            self.assertEqual(c.interval, 2)
            self.assertEqual(c.queries, 8)

    async def test_wait_renews_only_on_real_timeout(self):
        c = watch.Collector(BINDING, options("wait"))
        with (
            patch.object(
                watch.herdr, "invoke_bounded", return_value={"wait_timeout": True}
            ) as invoke,
            patch.object(watch, "time") as clock,
        ):
            clock.monotonic.side_effect = [0, 300, 0, 0]
            await c.wait("working")
            self.assertNotIn("working", invoke.call_args.args)
            self.assertIn("300000", invoke.call_args.args)
            with self.assertRaises(ValueError):
                await c.wait("working")
            self.assertEqual(c.renewals, 1)

    async def test_cancel_infinite_wait(self):
        c = watch.Collector(BINDING, options("wait", wait_timeout_s="infinite"))
        entered = asyncio.Event()

        async def block(*args, **kwargs):
            self.assertNotIn("--timeout", args)
            entered.set()
            await asyncio.Event().wait()

        with patch.object(watch.herdr, "invoke_bounded", side_effect=block):
            task = asyncio.create_task(c.wait("idle"))
            await asyncio.wait_for(entered.wait(), 1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(c.renewals, 0)

    def mixed(self, **changes):
        value = state()
        second = {"binding": BINDING | {"session_id": "b", "pane_id": "w1:p3"}}
        value["targets"].append(second)
        value["cursors"].append(wait_state.initial(second))
        config = {
            "version": 1,
            "targets": {"native-worker": options("auto"), "b": options("poll")},
        }
        value["inbox"] = holder(
            watch_policy=config,
            state="ready" if "watch_modes" in changes else "starting",
            **changes,
        )
        with patch.object(async_monitoring, "snapshot", return_value=(value, "token")):
            return monitoring_inbox.Inbox(Mock(), 4, 7), value

    async def test_auto_selection_and_pin(self):
        @asynccontextmanager
        async def reject(*args, **kwargs):
            raise herdr_events.SubscriptionError("subscription_rejected")
            yield

        inbox, value = self.mixed()
        self.assertNotIn("w1:p3", inbox.panes)
        with patch.object(herdr_events, "subscribe", reject):
            async with inbox.stream() as (reader, _):
                self.assertIsNone(reader)
                self.assertEqual(
                    [x["mode"] for x in inbox.measurements(value)["targets"]],
                    ["wait", "poll"],
                )
            inbox, _ = self.mixed(watch_modes=["subscribe", "poll"])
            with self.assertRaises(herdr_events.SubscriptionError):
                async with inbox.stream():
                    self.fail()
            inbox, _ = self.mixed(watch_modes=["wait", "poll"])
            self.assertFalse(inbox.panes)
            self.assertEqual(inbox.collectors[0].options["wait_timeout_s"], 300)

    async def test_failed_target_isolated(self):
        inbox, value = self.mixed(watch_modes=["wait", "poll"])
        inbox.modify = AsyncMock(
            side_effect=lambda update: update(value, value["inbox"])
        )
        await inbox.fail_target(0)
        rows = inbox.measurements(value)["targets"]
        self.assertEqual([r["open_gaps"] for r in rows], [1, 0])
        self.assertFalse(rows[1]["failed"])
        self.assertFalse(inbox.stopping.is_set())

    async def test_independent_clocks(self):
        for timeout, count in [(60, 14), (300, 2)]:
            c = watch.Collector(BINDING, options("wait", wait_timeout_s=timeout))
            poll = watch.Collector(BINDING, options("poll"))
            times = []
            now = 0
            observation = {"state": "working"}
            with (
                patch.object(
                    watch.herdr, "invoke_bounded", return_value={"wait_timeout": True}
                ),
                patch.object(watch, "time") as clock,
                patch.object(asyncio, "sleep", new_callable=AsyncMock),
            ):
                for iteration in range(8):
                    now += poll.interval
                    times.append(now)
                    updated = (
                        observation | {"state": "idle"}
                        if iteration == 6
                        else observation
                    )
                    observation, _ = await poll.next_sample(
                        observation, AsyncMock(return_value=updated)
                    )
                self.assertEqual(times, [2, 4, 6, 9, 12, 15, 19.5, 21.5])
                for tick in range(timeout, 900, timeout):
                    clock.monotonic.side_effect = [tick - timeout, tick]
                    await c.wait("working")
                self.assertEqual(c.renewals, count)
                self.assertEqual(poll.renewals, 0)

    async def test_same_state_return_refused(self):
        c = watch.Collector(BINDING, options("wait"))
        with (
            patch.object(
                watch.herdr,
                "invoke_bounded",
                return_value={"result": {"agent": {"agent_status": "idle"}}},
            ),
            self.assertRaises(ValueError),
        ):
            await c.wait("idle")

    async def test_mixed_stream_loss_retains_poll(self):
        inbox, value = self.mixed(watch_modes=["subscribe", "poll"])
        inbox.subscription_ready = True
        inbox.modify = AsyncMock(
            side_effect=lambda update: update(value, value["inbox"])
        )
        reader = asyncio.StreamReader()
        reader.feed_eof()
        task = asyncio.create_task(inbox.read_stream(reader, asyncio.Queue()))
        await asyncio.wait_for(inbox.rescan.wait(), 1)
        self.assertFalse(inbox.faulted.is_set())
        self.assertEqual([c.failed for c in inbox.collectors], [True, False])
        self.assertFalse(task.done())
        inbox.request_stop()
        await asyncio.wait_for(task, 1)

    async def control(self, inbox, value, command):
        reader = asyncio.StreamReader()
        reader.feed_data(command + b"\n")
        writer = Mock(drain=AsyncMock())
        with patch.object(async_monitoring, "snapshot", return_value=(value, "token")):
            await inbox.handle(reader, writer)
        writer.write.assert_called_once_with(b"ok\n")

    async def test_resume_failed_poll_without_replaying_gap(self):
        inbox, value = self.mixed(watch_modes=["wait", "poll"])
        inbox.modify = AsyncMock(
            side_effect=lambda update: update(value, value["inbox"])
        )
        inbox.validate_owner = AsyncMock()
        inbox.start_samples[1] = {"state": "working"}
        inbox.sample = AsyncMock(return_value={"state": "idle"})
        c = inbox.collectors[1]
        restarted = asyncio.Event()

        async def cycle(previous, sample):
            if previous["state"] == "working":
                raise ValueError("sample lost")
            restarted.set()
            await asyncio.Event().wait()

        c.next_sample = AsyncMock(side_effect=cycle)
        task = asyncio.create_task(inbox.collect(1, c))
        try:
            await asyncio.wait_for(inbox.rescan.wait(), 1)
            self.assertTrue(c.failed)
            gap = value["events"][0]["id"]
            await self.control(inbox, value, b"rescan")
            inbox.sample.assert_not_called()
            await self.control(inbox, value, b"resume")
            await asyncio.wait_for(restarted.wait(), 0.3)
            self.assertFalse(c.failed)
            inbox.validate_owner.assert_awaited_once()
            self.assertEqual([row["id"] for row in value["events"]], [gap])
            self.assertEqual(value["events"][0]["handling"], "pending")
            self.assertEqual(value["inbox"]["reason"], "listener_ready")
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def test_resume_mixed_subscription_before_baseline(self):
        inbox, value = self.mixed(watch_modes=["subscribe", "poll"])
        inbox.subscription_ready = True
        inbox.modify = AsyncMock(
            side_effect=lambda update: update(value, value["inbox"])
        )
        inbox.validate_owner = AsyncMock()
        sampled = asyncio.Event()
        phases = []

        @asynccontextmanager
        async def subscribe(socket, panes, **kwargs):
            self.assertEqual(socket, value["inbox"]["owner"]["socket"])
            self.assertNotIn("w1:p3", panes)
            phases.append("ack")
            yield asyncio.StreamReader(), []

        async def sample(index):
            self.assertEqual(index, 0)
            phases.append("sample")
            sampled.set()
            return {"state": "idle"}

        inbox.sample = sample
        reader = asyncio.StreamReader()
        reader.feed_eof()
        with patch.object(herdr_events, "subscribe", subscribe):
            tasks = [
                asyncio.create_task(inbox.read_stream(reader, inbox.hints)),
                asyncio.create_task(inbox.pump(inbox.hints)),
            ]
            try:
                await asyncio.wait_for(inbox.rescan.wait(), 1)
                inbox.rescan.clear()
                await self.control(inbox, value, b"status")
                self.assertFalse(phases)
                await self.control(inbox, value, b"resume")
                await asyncio.wait_for(sampled.wait(), 1)
                self.assertEqual(phases, ["ack", "sample"])
                self.assertFalse(inbox.disconnected)
                self.assertNotIn("failed_targets", value["inbox"])
                self.assertEqual(len(async_monitoring.recovery_blockers(value)), 1)
                self.assertEqual(inbox.collectors[1].queries, 0)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    async def test_failed_collector_fenced_even_after_gap_resolution(self):
        from logbook_cli.services import monitoring_wake

        inbox, value = self.mixed(watch_modes=["wait", "poll"])
        inbox.modify = AsyncMock(
            side_effect=lambda update: update(value, value["inbox"])
        )
        await inbox.fail_target(1)
        value["events"][0]["handling"] = "resolved"
        self.assertEqual(
            monitoring_wake.recovery_targets(value), [value["targets"][1]["binding"]]
        )
        inbox.validate_owner = AsyncMock()
        inbox.sample = AsyncMock(return_value={"state": "working"})
        await inbox.recover_target(1)
        self.assertEqual(monitoring_wake.recovery_targets(value), [])
        await inbox.fail_target(1)
        self.assertEqual(len(value["events"]), 2)
        self.assertNotEqual(value["events"][0]["id"], value["events"][1]["id"])

    async def test_renewal_does_not_query(self):
        c = watch.Collector(BINDING, options("wait", wait_timeout_s=60))
        sample = AsyncMock()
        previous = {"state": "idle"}
        with (
            patch.object(
                watch.herdr, "invoke_bounded", return_value={"wait_timeout": True}
            ),
            patch.object(watch, "time") as clock,
        ):
            clock.monotonic.side_effect = [0, 0, 60, 60, 60, 120]
            for _ in range(2):
                self.assertEqual(
                    await c.next_sample(previous, sample), (previous, False)
                )
        self.assertEqual((c.wait_calls, c.renewals, c.queries), (2, 2, 0))
        sample.assert_not_awaited()

    async def test_terminal_binding_never_recovers_in_place(self):
        inbox, value = self.mixed(watch_modes=["wait", "poll"])
        inbox.modify = AsyncMock(
            side_effect=lambda update: update(value, value["inbox"])
        )
        inbox.validate_owner = AsyncMock()
        value["cursors"][1]["reported"] = "identity_changed"
        inbox.target_observation = AsyncMock(
            return_value={"binding": value["targets"][1]["binding"], "state": "working"}
        )
        await inbox.fail_target(1)
        self.assertIsNone(await inbox.recover_target(1))
        self.assertEqual(value["inbox"]["failed_targets"], [1])
        self.assertTrue(inbox.collectors[1].failed)
        self.assertTrue(inbox.measurements(value)["targets"][1]["requires_new_binding"])
        self.assertFalse(inbox.collectors[0].failed)

    async def test_changed_binding_does_not_wait_on_replacement(self):
        inbox, value = self.mixed(watch_modes=["wait", "poll"])
        inbox.start_samples[0] = {"state": "working"}
        inbox.modify = AsyncMock(
            side_effect=lambda update: update(value, value["inbox"])
        )
        inbox.target_observation = AsyncMock(
            return_value={
                "binding": BINDING | {"session_id": "replacement"},
                "state": "idle",
            }
        )
        collector = inbox.collectors[0]
        collector.wait = AsyncMock(return_value=True)
        task = asyncio.create_task(inbox.collect(0, collector))
        try:
            await asyncio.wait_for(inbox.rescan.wait(), 1)
            self.assertEqual(value["cursors"][0]["reported"], "identity_changed")
            self.assertEqual(value["inbox"]["failed_targets"], [0])
            collector.wait.assert_awaited_once()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def test_long_temporary_path_only_shortens_control_socket(self):
        from pathlib import Path

        cases = [
            ("/short", "/run", "/short", "lb-inbox-", "control"),
            ("/" + "é" * 60, "/run", "/run", ".w-", "s"),
            ("/" + "x" * 87, "/run", "/" + "x" * 87, ".w-", "s"),
            ("/" + "x" * 100, "/" + "é" * 60, "/tmp", "lb-inbox-", "control"),
        ]
        for base, root, expected, prefix, name in cases:
            with (
                patch.object(
                    monitoring_inbox.tempfile, "gettempdir", return_value=base
                ),
                patch.object(monitoring_inbox.tempfile, "TemporaryDirectory") as create,
            ):
                create.return_value.__enter__.return_value = str(
                    Path(expected) / (prefix + "12345678")
                )
                with monitoring_inbox.control_endpoint(Path(root)) as endpoint:
                    self.assertEqual(endpoint.name, name)
                create.assert_called_once_with(prefix=prefix, dir=Path(expected))

    async def test_mismatch_fenced_before_any_persistence(self):
        inbox, value = self.mixed(watch_modes=["wait", "poll"])
        binding = value["targets"][1]["binding"]
        inbox.target_observation = AsyncMock(
            return_value={"binding": binding | {"session_id": "other"}, "state": "idle"}
        )

        def before_write(update):
            self.assertEqual(inbox.failed_bindings, [binding])
            update(value, value["inbox"])

        inbox.modify = AsyncMock(side_effect=before_write)
        with self.assertRaises(monitoring_inbox.TerminalBinding):
            await inbox.sample(1)
        await inbox.fail_target(1)
        self.assertEqual(inbox.failed_bindings, [binding])
        self.assertEqual(value["inbox"]["failed_targets"], [1])
        self.assertEqual(value["cursors"][1]["reported"], "identity_changed")

    async def test_cold_resume_skips_only_terminal_binding(self):
        _, value = self.mixed(watch_modes=["subscribe", "poll"])
        value["cursors"][0]["state"] = "exited"
        value["inbox"]["state"] = "starting"
        with patch.object(async_monitoring, "snapshot", return_value=(value, "token")):
            inbox = monitoring_inbox.Inbox(Mock(), 4, 7)
        sample = AsyncMock()
        await inbox.for_targets(sample)
        sample.assert_awaited_once_with(1)
        self.assertFalse(inbox.panes)
        inbox.modify = AsyncMock(
            side_effect=lambda update: update(value, value["inbox"])
        )
        await inbox.transition_ready("/control")
        self.assertEqual(value["inbox"]["failed_targets"], [0])
        self.assertTrue(inbox.measurements(value)["targets"][0]["requires_new_binding"])

    async def test_resume_full_queue_does_not_ack_lost_retry(self):
        inbox, value = self.mixed(watch_modes=["subscribe", "poll"])
        inbox.collectors[0].failed = True
        while not inbox.hints.full():
            inbox.hints.put_nowait("w1:p2")
        self.assertFalse(inbox.resume_collectors())
        inbox.hints.get_nowait()
        self.assertTrue(inbox.resume_collectors())

    async def test_cold_terminal_collectors_do_not_read_missing_baseline(self):
        for mode in ("wait", "poll"):
            _, value = self.mixed(watch_modes=["wait", "poll"])
            if mode == "poll":
                value["inbox"]["watch_policy"]["targets"]["native-worker"] = options(
                    "poll"
                )
                value["inbox"]["watch_modes"][0] = "poll"
            value["cursors"][0]["reported"] = "identity_changed"
            with patch.object(
                async_monitoring, "snapshot", return_value=(value, "token")
            ):
                inbox = monitoring_inbox.Inbox(Mock(), 4, 7)
            await asyncio.wait_for(inbox.collect(0, inbox.collectors[0]), 0.2)
            self.assertEqual(inbox.failed_bindings, [BINDING])

    async def test_full_subscription_queue_leaves_poll_retry_available(self):
        inbox, _ = self.mixed(watch_modes=["subscribe", "poll"])
        inbox.terminal.add(0)
        for collector in inbox.collectors:
            collector.failed = True
        while not inbox.hints.full():
            inbox.hints.put_nowait("w1:p2")
        self.assertTrue(inbox.resume_collectors())
        self.assertTrue(inbox.retry[1].is_set())

    def test_control_endpoint_falls_back_after_directory_creation_fails(self):
        from pathlib import Path

        with (
            patch.object(
                monitoring_inbox.tempfile, "gettempdir", return_value="/short"
            ),
            patch.object(monitoring_inbox.tempfile, "TemporaryDirectory") as create,
        ):
            ctx = create.return_value
            ctx.__enter__.return_value = "/short/.w-12345678"
            create.side_effect = [PermissionError(), ctx]
            with monitoring_inbox.control_endpoint(Path("/run")) as endpoint:
                self.assertEqual(endpoint, Path("/short/.w-12345678/s"))
            self.assertEqual(create.call_count, 2)

    async def test_reconnect_does_not_enqueue_terminal_subscription(self):
        _, value = self.mixed(watch_modes=["subscribe", "poll"])
        value["cursors"][0]["reported"] = "identity_changed"
        third = {"binding": BINDING | {"session_id": "c", "pane_id": "w1:p4"}}
        value["targets"].append(third)
        value["cursors"].append(wait_state.initial(third))
        value["inbox"]["watch_modes"].append("subscribe")
        with patch.object(async_monitoring, "snapshot", return_value=(value, "token")):
            inbox = monitoring_inbox.Inbox(Mock(), 4, 7)
        inbox.subscription_ready = True
        inbox.modify = AsyncMock(
            side_effect=lambda update: update(value, value["inbox"])
        )
        inbox.validate_owner = AsyncMock()
        first = asyncio.StreamReader()
        first.feed_eof()
        reconnected = asyncio.Event()

        @asynccontextmanager
        async def subscribe(*args, **kwargs):
            reconnected.set()
            yield asyncio.StreamReader(), []

        with patch.object(herdr_events, "subscribe", subscribe):
            task = asyncio.create_task(inbox.read_stream(first, inbox.hints))
            try:
                await asyncio.wait_for(inbox.rescan.wait(), 1)
                self.assertTrue(inbox.resume_collectors())
                await asyncio.wait_for(reconnected.wait(), 1)
                self.assertEqual(inbox.hints.get_nowait(), (2,))
                self.assertTrue(inbox.hints.empty())
                self.assertTrue(inbox.collectors[0].failed)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def test_retired_pane_is_filtered_from_replacement_and_frames(self):
        _, value = self.mixed(watch_modes=["subscribe", "poll"])
        third = {"binding": BINDING | {"session_id": "c", "pane_id": "w1:p4"}}
        value["targets"].append(third)
        value["cursors"].append(wait_state.initial(third))
        value["inbox"]["watch_modes"].append("subscribe")
        with patch.object(async_monitoring, "snapshot", return_value=(value, "token")):
            inbox = monitoring_inbox.Inbox(Mock(), 4, 7)
        inbox.terminal.add(0)
        inbox.collectors[0].failed = True
        subscribed = set()

        @asynccontextmanager
        async def subscribe(path, panes, **kwargs):
            subscribed.update(panes)
            reader = asyncio.StreamReader()
            for pane in ("w1:p2", "w1:p4", "w1:p1"):
                reader.feed_data(
                    b'{"event":"pane.agent_status_changed","data":{"pane_id":"'
                    + pane.encode()
                    + b'"}}\n'
                )
            reader.feed_eof()
            yield reader, ["w1:p2", "w1:p4"]

        with patch.object(herdr_events, "subscribe", subscribe):
            async with inbox.stream() as (reader, buffered):
                with self.assertRaises(herdr_events.SubscriptionError):
                    await inbox.consume_frames(reader, inbox.hints)
        self.assertEqual(subscribed, {"w1:p1", "w1:p4"})
        self.assertEqual(buffered, ["w1:p4"])
        self.assertEqual(inbox.hints.get_nowait(), "w1:p4")
        self.assertEqual(inbox.hints.get_nowait(), "w1:p1")
        self.assertTrue(inbox.hints.empty())

    async def test_coordinator_hints_survive_overlapping_target_retirement(self):
        for cold in (False, True):
            for healthy in (False, True):
                with self.subTest(cold=cold, healthy=healthy):
                    await self.check_owner_overlap(cold, healthy)

    async def check_owner_overlap(self, cold, healthy):
        _, value = self.mixed(watch_modes=["subscribe", "poll"])
        pane = BINDING["pane_id"]
        config = value["inbox"]
        config["owner"] = config["owner"] | {"pane_id": pane}
        expected = {pane}
        if healthy:
            third = {"binding": BINDING | {"session_id": "c", "pane_id": "w1:p4"}}
            value["targets"].append(third)
            value["cursors"].append(wait_state.initial(third))
            config["watch_modes"].append("subscribe")
            expected.add("w1:p4")
        if cold:
            value["cursors"][0]["reported"] = "identity_changed"
        with patch.object(async_monitoring, "snapshot", return_value=(value, "token")):
            inbox = monitoring_inbox.Inbox(Mock(), 4, 7)
        if not cold:
            inbox.modify = AsyncMock()
            inbox.target_observation = AsyncMock(
                return_value={"binding": BINDING | {"agent_id": "new"}, "state": "idle"}
            )
            with self.assertRaises(monitoring_inbox.TerminalBinding):
                await inbox.sample(0)
            await inbox.fail_target(0)
        self.assertIn(0, inbox.terminal)
        subscribed = set()

        @asynccontextmanager
        async def subscribe(path, panes, **kwargs):
            subscribed.update(panes)
            reader = asyncio.StreamReader()
            reader.feed_data(
                b'{"event":"pane.agent_status_changed","data":{"pane_id":"w1:p2"}}\n'
            )
            reader.feed_eof()
            yield reader, [pane]

        with patch.object(herdr_events, "subscribe", subscribe):
            async with inbox.stream() as (reader, buffered):
                self.assertEqual(subscribed, expected)
                self.assertEqual(buffered, [pane])
                with self.assertRaises(herdr_events.SubscriptionError):
                    await inbox.consume_frames(reader, inbox.hints)
        self.assertEqual(inbox.hints.qsize(), 1)
        inbox.sample = AsyncMock()
        inbox.validate_owner = AsyncMock()
        inbox.rescan.clear()
        pump = asyncio.create_task(inbox.pump(inbox.hints))
        try:
            await asyncio.wait_for(inbox.rescan.wait(), 1)
            inbox.validate_owner.assert_awaited_once()
            inbox.sample.assert_not_awaited()
            self.assertTrue(inbox.collectors[0].failed)
            self.assertFalse(inbox.collectors[1].failed)
            if healthy:
                inbox.hints.put_nowait("w1:p4")
                inbox.rescan.clear()
                await asyncio.wait_for(inbox.rescan.wait(), 1)
                inbox.sample.assert_awaited_once_with(2)
        finally:
            pump.cancel()
            await asyncio.gather(pump, return_exceptions=True)
