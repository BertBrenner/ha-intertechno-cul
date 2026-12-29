"""Standard-library tests; the pure core is tested without importing HA."""
import asyncio
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import AsyncMock, patch

package = types.ModuleType("intertechno_test")
package.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components/intertechno_cul")]
sys.modules[package.__name__] = package

from intertechno_test.protocol import Address, parse_frame
from intertechno_test.client import CulClient, probe
from intertechno_test.hub import Hub
from intertechno_test.rx_diagnostics import ReceiveDiagnostics


def v3_wire(address, on, channel=0, group=0, rssi="17"):
    binary = f"{address:026b}{group}{int(on)}{channel:04b}"
    pairs = "".join("10" if bit == "1" else "01" for bit in binary)
    return f"i{int(pairs, 2):016X}{rssi}"


class ProtocolTest(unittest.TestCase):
    def test_v1(self):
        frame = parse_frame("i00001517")
        self.assertEqual(frame.address.code, "000000000F")
        self.assertTrue(frame.on)
        self.assertEqual(frame.address.command(False), "is000000000FF0")
        self.assertFalse(parse_frame("i00001417").on)

    def test_v3(self):
        addr = 12345678
        on = parse_frame(v3_wire(addr, True, 3))
        off = parse_frame(v3_wire(addr, False, 3, rssi="16"))
        self.assertEqual(on.address, off.address)
        self.assertEqual(on.address.code, f"{addr:026b}")
        self.assertEqual(on.address.channel, 3)
        self.assertTrue(on.on)
        self.assertFalse(off.on)
        self.assertEqual(on.rssi, -62.5)
        self.assertEqual(off.rssi, -63)
        self.assertEqual(on.address.command(True), f"is{addr:026b}010011")

    def test_group(self):
        self.assertTrue(parse_frame(v3_wire(10, False, group=1)).group)

    def test_invalid(self):
        for line in ("omD2AB1B", "V 1.26", "i0000", "iAAAAAAAA17",
                     "i00003017", "iZZZZZZ17", "i000000000000000017", "is000000000FFF"):
            with self.subTest(line=line):
                self.assertIsNone(parse_frame(line))

    def test_explicit_no_rssi(self):
        line = v3_wire(123, True)
        self.assertIsNone(parse_frame(line[:-2]))
        self.assertIsNone(parse_frame(line[:-2], has_rssi=False).rssi)

    def test_address_validation(self):
        for args in (("v1", "INVALID"), ("v3", "0" * 25), ("v3", "0" * 26, 16)):
            with self.assertRaises(ValueError):
                Address(*args)

    def test_negative_rssi(self):
        self.assertEqual(parse_frame(v3_wire(123, True, rssi="FE")).rssi, -75)

    def test_hub_discovery_and_group(self):
        a = Address("v3", f"{123:026b}", 1)
        b = Address("v3", f"{123:026b}", 2)
        hub = Hub("localhost", 2323, {a.key: "A", b.key: "B"})
        hub.receive(parse_frame(v3_wire(123, True, 1)))
        self.assertTrue(hub.states[a.key])
        self.assertNotIn(b.key, hub.states)
        hub.receive(parse_frame(v3_wire(123, False, group=1)))
        self.assertEqual(hub.states, {a.key: False, b.key: False})
        hub.receive(parse_frame(v3_wire(124, True)))
        self.assertEqual(len(hub.discovered), 1)
        for i in range(300):
            hub.receive(parse_frame(v3_wire(1000+i, True)))
        self.assertEqual(len(hub.discovered), 250)


class SyncTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.a = Address("v3", f"{123:026b}", 1)
        self.b = Address("v1", "00000FFFF0")
        self.hub = Hub("localhost", 2323, {self.a.key: "A", self.b.key: "B"})
        self.hub.client.connected = True
        self.hub.client.send = AsyncMock()

    async def asyncTearDown(self):
        await self.hub.stop_sync()

    async def test_restored_known_states_are_synchronized(self):
        self.hub.restore_state(self.a.key, True)
        self.hub.restore_state(self.b.key, False)
        self.hub.client.send.assert_not_awaited()
        await self.hub._sync_device(self.a.key, "both")
        await self.hub._sync_device(self.b.key, "both")
        self.assertEqual(self.hub.client.send.await_count, 2)
        self.assertEqual(self.hub.client.send.await_args_list[0].args, (self.a, True))
        self.assertEqual(self.hub.client.send.await_args_list[1].args, (self.b, False))

    async def test_restore_does_not_replace_live_state_or_invent_state(self):
        self.hub.receive(parse_frame(v3_wire(123, False, 1)))
        self.hub.restore_state(self.a.key, True)
        self.hub.restore_state(self.b.key, None)
        self.hub.restore_state(self.b.key, "on")
        self.hub.restore_state("removed", True)
        self.assertEqual(self.hub.states, {self.a.key: False})

    async def test_skip_unknown_and_disconnected(self):
        await self.hub._sync_device(self.a.key, "both")
        self.hub.states[self.a.key] = True
        self.hub.client.connected = False
        await self.hub._sync_device(self.a.key, "both")
        self.hub.client.send.assert_not_awaited()

    async def test_sync_both_protocols_and_filter_modes(self):
        self.hub.states = {self.a.key: True, self.b.key: False}
        await self.hub._sync_device(self.a.key, "off")
        await self.hub._sync_device(self.b.key, "on")
        self.hub.client.send.assert_not_awaited()
        await self.hub._sync_device(self.a.key, "on")
        self.hub.client.send.assert_awaited_once_with(self.a, True)
        await self.hub._sync_device(self.b.key, "both")
        self.assertEqual(self.hub.client.send.await_count, 2)
        self.hub.client.send.assert_awaited_with(self.b, False)

    async def test_sync_uses_latest_remote_state(self):
        self.hub.states[self.a.key] = True
        self.hub.receive(parse_frame(v3_wire(123, False, 1)))
        await self.hub._sync_device(self.a.key, "both")
        self.hub.client.send.assert_awaited_once_with(self.a, False)

    async def test_sync_does_not_overwrite_remote_during_transmission(self):
        self.hub.states[self.a.key] = True
        async def receive_during_send(*args):
            self.hub.receive(parse_frame(v3_wire(123, False, 1)))
        self.hub.client.send.side_effect = receive_during_send
        await self.hub._sync_device(self.a.key, "both")
        self.assertFalse(self.hub.states[self.a.key])

    async def test_failure_is_not_retried_or_state_changed(self):
        self.hub.states[self.a.key] = True
        self.hub.client.send.side_effect = ConnectionError("LOVF")
        await self.hub._sync_device(self.a.key, "both")
        self.hub.client.send.assert_awaited_once_with(self.a, True)
        self.assertTrue(self.hub.states[self.a.key])

    async def test_explicit_command_serialized_with_sync(self):
        self.hub.states[self.a.key] = True
        await self.hub._send_lock.acquire()
        try:
            manual = asyncio.create_task(self.hub.send(self.a.key, False))
            await asyncio.sleep(0)
            sync = asyncio.create_task(self.hub._sync_device(self.a.key, "both"))
            await asyncio.sleep(0)
        finally:
            self.hub._send_lock.release()
        await asyncio.gather(manual, sync)
        self.assertEqual(self.hub.client.send.await_count, 2)
        for call in self.hub.client.send.await_args_list:
            self.assertEqual(call.args, (self.a, False))

    async def test_loop_spreads_commands_and_stops(self):
        self.hub.states = {self.a.key: True, self.b.key: False}
        sleeps = []
        blocked = asyncio.Event()
        async def fake_sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) >= 3:
                await blocked.wait()
        with patch("intertechno_test.hub.asyncio.sleep", side_effect=fake_sleep):
            self.hub.start_sync("disabled", 300)
            self.assertIsNone(self.hub._sync_task)
            self.hub.start_sync("both", 300)
            # Yield without the patched asyncio.sleep.
            for _ in range(3):
                future = asyncio.get_running_loop().create_future()
                asyncio.get_running_loop().call_soon(future.set_result, None)
                await future
            self.assertEqual(sleeps, [300, 150.0, 150.0])
            self.assertEqual(self.hub.client.send.await_count, 2)
            await self.hub.stop_sync()
            self.assertIsNone(self.hub._sync_task)


class TcpTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.commands = []
        self.connections = []
        self.tasks = set()
        self.frames = []
        self.echo = True
        self.reject = False
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        self.client = CulClient("127.0.0.1", self.port, self.frames.append, lambda: None)

    async def handle(self, reader, writer):
        task = asyncio.current_task()
        self.tasks.add(task)
        self.connections.append(writer)
        try:
            while line := await reader.readline():
                self.commands.append(line.decode().strip())
                if line.strip() == b"V":
                    writer.write(b"V 1.26.08 a-culfw simulated\r\n")
                if line.strip() == b"X21":
                    writer.write(v3_wire(42, True).encode() + b"\r\n")
                if line.startswith(b"is") and self.echo:
                    writer.write(b"LOVF\r\n" if self.reject else line.strip() + b"\r\n")
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()
            self.tasks.discard(task)

    async def asyncTearDown(self):
        await self.client.stop()
        for writer in self.connections:
            writer.close()
        if self.tasks:
            await asyncio.gather(*list(self.tasks), return_exceptions=True)
        self.server.close()
        await self.server.wait_closed()

    async def wait_until(self, predicate):
        async with asyncio.timeout(5):
            while not predicate():
                await asyncio.sleep(.01)

    async def test_probe(self):
        self.assertIn("simulated", await probe("127.0.0.1", self.port))

    async def test_send_receive_and_reconnect(self):
        await self.client.start()
        await self.wait_until(lambda: bool(self.frames))
        target = self.frames[0].address
        await self.client.send(target, False)
        self.assertEqual(self.client.last_tx_result, "echo_received")
        self.assertEqual(self.client.last_tx_response, target.command(False))
        await self.wait_until(lambda: target.command(False) in self.commands)
        self.connections[-1].close()
        await self.wait_until(lambda: not self.client.connected)
        await self.wait_until(lambda: self.client.connected)
        self.assertEqual(self.commands.count(target.command(False)), 1)
        await self.client.stop()
        with self.assertRaises(ConnectionError):
            await self.client.send(target, True)


    async def test_diagnostics_do_not_consume_switches_or_tx_echo(self):
        self.client.rx_diagnostics.mode = "metadata"
        await self.client.start()
        await self.wait_until(lambda: bool(self.frames))
        target = self.frames[0].address
        with self.assertLogs("intertechno_test.rx_diagnostics", level="INFO") as logs:
            self.connections[-1].write(b"s1234ABCD\r\n")
            await self.connections[-1].drain()
            await self.wait_until(lambda: self.client.rx_diagnostics.total == 1)
            await self.client.send(target, False)
        self.assertEqual(self.client.last_tx_result, "echo_received")
        self.assertEqual(self.client.rx_diagnostics.counts, {"s": 1})
        self.assertEqual(len(logs.output), 1)
        self.assertEqual(len(self.frames), 1)
        self.assertEqual(self.commands, ["V", "X21", target.command(False)])

    async def test_send_timeout_does_not_confirm(self):
        self.echo = False
        await self.client.start()
        await self.wait_until(lambda: bool(self.frames))
        with patch("intertechno_test.client.TX_TIMEOUT", .1):
            with self.assertRaises(TimeoutError):
                await self.client.send(self.frames[0].address, True)
        self.assertEqual(self.client.last_tx_result, "timeout")
        self.assertIsNone(self.client.last_tx_response)

    async def test_send_rejected(self):
        self.reject = True
        await self.client.start()
        await self.wait_until(lambda: bool(self.frames))
        with self.assertRaises(ConnectionError):
            await self.client.send(self.frames[0].address, True)
        self.assertEqual(self.client.last_tx_result, "error")
        self.assertEqual(self.client.last_tx_response, "LOVF")

class ReceiveDiagnosticsTest(unittest.TestCase):
    def test_disabled_and_metadata_no_payload(self):
        diagnostic = ReceiveDiagnostics()
        diagnostic.record("s1234ABCD")
        self.assertEqual(diagnostic.total, 0)
        diagnostic.mode = "metadata"
        with self.assertLogs("intertechno_test.rx_diagnostics", level="INFO") as logs:
            diagnostic.record("s1234ABCD")
            diagnostic.record("s9876ABCD")
            diagnostic.record("V 1.67 CUL433")
            diagnostic.record("LOVF")
            diagnostic.record("is000000000FFF")
            diagnostic.record("X21")
        self.assertEqual(diagnostic.counts, {"s": 2})
        self.assertEqual(len(logs.output), 2)
        self.assertNotIn("1234ABCD", str(logs.output))
        self.assertNotIn("9876ABCD", str(logs.output))

    def test_raw_controlled_test_only_wire_forms(self):
        diagnostic = ReceiveDiagnostics("raw")
        with self.assertLogs("intertechno_test.rx_diagnostics", level="INFO") as logs:
            diagnostic.record("s1234ABCD")
            diagnostic.record("console text")
        self.assertIn("raw=s1234ABCD", logs.output[0])
        self.assertNotIn("console text", str(logs.output))

    def test_rate_limit_still_counts(self):
        diagnostic = ReceiveDiagnostics("metadata")
        with self.assertLogs("intertechno_test.rx_diagnostics", level="INFO") as logs:
            for _ in range(100):
                diagnostic.record("s1234ABCD")
        self.assertEqual(len(logs.output), 60)
        self.assertEqual(diagnostic.total, 100)
        self.assertEqual(diagnostic._suppressed, 40)
