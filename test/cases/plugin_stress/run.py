from __future__ import annotations

import asyncio
import os
from pathlib import Path
import resource
import shutil
import struct
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).parents[3]
sys.path.insert(0, str(ROOT / "python"))

from endgate_api import (
    CommandExecuteEvent,
    DisconnectEvent,
    ForwardResult,
    LoginEvent,
    MinecraftChannelIdentifier,
    PluginMessageEvent,
    PostLoginEvent,
    PostOrder,
    PreLoginEvent,
    ProxyInitializeEvent,
    ProxyPingEvent,
    ProxyServer,
    ProxyShutdownEvent,
    ServerConnectedEvent,
    ServerPostConnectEvent,
    ServerPreConnectEvent,
    SimpleCommand,
    SimpleCommandInvocation,
    plugin,
    subscribe,
)
from endgate_bridge import (
    PLUGIN_MESSAGE_PACKET_ID,
    PLUGIN_REGISTER_CHANNEL,
    EndgateBridgePlugin,
    decode_plugin_message,
    encode_plugin_message,
)
from endgate_host import PluginHostRuntime


def read_rss_mib() -> tuple[float, float]:
    rss = 0.0
    hwm = 0.0
    for line in Path("/proc/self/status").read_text(encoding="utf-8").splitlines():
        if line.startswith("VmRSS:"):
            rss = int(line.split()[1]) / 1024.0
        elif line.startswith("VmHWM:"):
            hwm = int(line.split()[1]) / 1024.0
    return rss, hwm


def test_endstone_bridge_library() -> None:
    sent: list[tuple[int, bytes]] = []
    received: list[tuple[str, bytes]] = []

    class FakePlayer:
        def send_packet(self, packet_id: int, payload: bytes) -> None:
            sent.append((packet_id, payload))

    class FakeServer:
        def __init__(self, players: list[FakePlayer]) -> None:
            self.online_players = players

    class FakeJoinEvent:
        def __init__(self, player: FakePlayer) -> None:
            self.player = player

    class FakePacketReceiveEvent:
        def __init__(self, player: FakePlayer, packet_id: int, payload: bytes) -> None:
            self.player = player
            self.packet_id = packet_id
            self.payload = payload
            self.cancelled = False

        def cancel(self) -> None:
            self.cancelled = True

    p = FakePlayer()
    br = EndgateBridgePlugin()
    br.server = FakeServer([p])
    br.on_enable()
    br.register_channel("coop:sync", lambda _pl, ch, data: received.append((ch, data)))

    br.on_player_join(FakeJoinEvent(p))
    assert len(sent) == 1
    assert sent[0][0] == PLUGIN_MESSAGE_PACKET_ID
    assert decode_plugin_message(sent[0][1]) == (PLUGIN_REGISTER_CHANNEL, b"")

    in_ev = FakePacketReceiveEvent(
        p, PLUGIN_MESSAGE_PACKET_ID, encode_plugin_message("coop:sync", b"\x00\xfe\xffbin")
    )
    br.on_packet_receive(in_ev)
    assert in_ev.cancelled is True
    assert received == [("coop:sync", b"\x00\xfe\xffbin")]

    other_ev = FakePacketReceiveEvent(p, 9, b"text")
    br.on_packet_receive(other_ev)
    assert other_ev.cancelled is False

    assert br.send_server_plugin_message("coop:echo", b"hi") is True
    assert sent[-1][0] == PLUGIN_MESSAGE_PACKET_ID
    assert decode_plugin_message(sent[-1][1]) == ("coop:echo", b"hi")


class StressCommand(SimpleCommand):
    async def execute(self, invocation: SimpleCommandInvocation) -> None:
        await invocation.source.send_message("pstress:" + ",".join(invocation.arguments))


async def run_stress() -> int:
    test_endstone_bridge_library()

    tmp = Path(tempfile.mkdtemp(prefix="endgate_plugin_stress_"))
    sock_path = tmp / "control.sock"
    ready_path = tmp / "plugins.ready"
    proxy_ready_path = tmp / "plugins.ready.proxy"

    env = dict(os.environ)
    env["ENDGATE_PLUGIN_SOCKET"] = str(sock_path)
    env["ENDGATE_READY_FILE"] = str(ready_path)

    bin_path = str(ROOT / "test/cases/plugin_stress/plugin_stress_bin")
    proc: subprocess.Popen[bytes] | None = None
    t_all = time.monotonic()

    try:
        proc = subprocess.Popen([bin_path], env=env)
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            if sock_path.exists() and proxy_ready_path.exists():
                break
            if proc.poll() is not None:
                print(f"FAIL plugin_stress_bin exited early ({proc.returncode})", flush=True)
                return 1
            await asyncio.sleep(0.02)
        if not (sock_path.exists() and proxy_ready_path.exists()):
            print("FAIL timed out waiting for control plane", flush=True)
            return 1

        counters = {
            "pre_login": 0,
            "login": 0,
            "post_login": 0,
            "pre_connect": 0,
            "connected": 0,
            "post_connect": 0,
            "disconnect": 0,
            "pings": 0,
            "sync_sent": 0,
            "sync_ack": 0,
            "vanilla_rejected": 0,
            "bg_roundtrips": 0,
            "bg_rpc_queries": 0,
        }
        shutdown_fired = False
        pending_echo: dict[int, asyncio.Future[None]] = {}

        @plugin(id="plugin-stress", name="PluginStress", version="1.0.0")
        class StressCoopPlugin:
            def __init__(self, server: ProxyServer) -> None:
                self.server = server
                self.ready = asyncio.Event()

            @subscribe(PostOrder.NORMAL)
            async def on_init(self, ev: ProxyInitializeEvent) -> None:
                meta = (
                    self.server.command_manager.meta_builder("pstress")
                    .aliases("ps")
                    .plugin(self)
                    .build()
                )
                await self.server.command_manager.register(meta, StressCommand())
                await self.server.channel_registrar.register(
                    MinecraftChannelIdentifier.create("coop", "sync"),
                    MinecraftChannelIdentifier.create("coop", "ack"),
                    MinecraftChannelIdentifier.create("coop", "echo"),
                    MinecraftChannelIdentifier.create("coop", "echo_reply"),
                )
                self.ready.set()

            @subscribe(PostOrder.NORMAL)
            def on_shutdown(self, ev: ProxyShutdownEvent) -> None:
                nonlocal shutdown_fired
                shutdown_fired = True

            @subscribe(PostOrder.NORMAL)
            def on_ping(self, ev: ProxyPingEvent) -> None:
                counters["pings"] += 1
                ev.ping = (
                    ev.ping.as_builder()
                    .description("PluginStressMOTD")
                    .maximum_players(999)
                    .build()
                )

            @subscribe(PostOrder.NORMAL)
            def on_pre_login(self, ev: PreLoginEvent) -> None:
                counters["pre_login"] += 1

            @subscribe(PostOrder.NORMAL)
            def on_login(self, ev: LoginEvent) -> None:
                counters["login"] += 1

            @subscribe(PostOrder.NORMAL)
            def on_post_login(self, ev: PostLoginEvent) -> None:
                counters["post_login"] += 1

            @subscribe(PostOrder.NORMAL)
            def on_pre_connect(self, ev: ServerPreConnectEvent) -> None:
                counters["pre_connect"] += 1

            @subscribe(PostOrder.NORMAL)
            def on_connected(self, ev: ServerConnectedEvent) -> None:
                counters["connected"] += 1

            @subscribe(PostOrder.NORMAL)
            async def on_post_connect(self, ev: ServerPostConnectEvent) -> None:
                counters["post_connect"] += 1
                srv_name = ev.player.current_server_name
                if not srv_name:
                    return
                srv = await self.server.get_server(srv_name)
                if srv is None:
                    return
                ok = await srv.send_plugin_message(
                    "coop:sync",
                    f"join:{ev.player.username}".encode(),
                    player_uuid=ev.player.unique_id,
                )
                if srv_name == "vanilla":
                    if not ok:
                        counters["vanilla_rejected"] += 1
                elif ok:
                    counters["sync_sent"] += 1

            @subscribe(PostOrder.NORMAL)
            def on_disconnect(self, ev: DisconnectEvent) -> None:
                counters["disconnect"] += 1

            @subscribe(PostOrder.NORMAL)
            def on_cmd(self, ev: CommandExecuteEvent) -> None:
                pass

            @subscribe(PostOrder.NORMAL)
            async def on_plugin_msg(self, ev: PluginMessageEvent) -> None:
                ch = ev.identifier.id
                if ch == "coop:ack":
                    counters["sync_ack"] += 1
                    ev.result = ForwardResult.handled_result()
                elif ch == "coop:echo_reply" and len(ev.data) >= 8:
                    ev.result = ForwardResult.handled_result()
                    seq = struct.unpack("<Q", ev.data[:8])[0]
                    fut = pending_echo.pop(seq, None)
                    if fut is not None and not fut.done():
                        fut.set_result(None)

        host = PluginHostRuntime(client_id="plugin-stress-host", managed=True)
        coop = StressCoopPlugin(host.server)
        host.register_plugin_instance(coop)
        await host.connect_unix(str(sock_path))
        await asyncio.wait_for(coop.ready.wait(), timeout=5.0)

        ok_cmd, cmd_lines = await host.server.execute_command(
            host.server.console_command_source, "pstress warm check"
        )
        if not ok_cmd or cmd_lines != ["pstress:warm,check"]:
            print(f"FAIL plugin command check: {ok_cmd} {cmd_lines}", flush=True)
            return 1

        lobby_srv = await host.server.get_server("lobby")
        if lobby_srv is None:
            print("FAIL get_server(lobby) returned None", flush=True)
            return 1
        zero_ok = await lobby_srv.send_plugin_message("coop:echo", b"no-players")
        if zero_ok:
            print("FAIL expected False when 0 players online on lobby", flush=True)
            return 1

        ready_path.write_text("GO\n", encoding="utf-8")

        loop = asyncio.get_running_loop()
        stop_bg = asyncio.Event()
        pad = b"P" * 120

        async def bg_storm() -> None:
            seq = 1
            while not stop_bg.is_set() and host.client.is_connected:
                try:
                    hub_srv = await host.server.get_server("hub")
                    if hub_srv is not None and hub_srv.is_backend_connected:
                        seq += 1
                        fut: asyncio.Future[None] = loop.create_future()
                        pending_echo[seq] = fut
                        ok_send = await hub_srv.send_plugin_message(
                            "coop:echo", struct.pack("<Q", seq) + pad
                        )
                        if ok_send:
                            await asyncio.wait_for(fut, timeout=2.0)
                            counters["bg_roundtrips"] += 1
                        else:
                            pending_echo.pop(seq, None)
                        if seq % 10 == 0:
                            _ = await host.server.get_all_players()
                            counters["bg_rpc_queries"] += 1
                except Exception:
                    pending_echo.pop(seq, None)
                await asyncio.sleep(0.005)

        bg_task = asyncio.create_task(bg_storm())
        while proc.poll() is None:
            await asyncio.sleep(0.05)
        stop_bg.set()
        bg_task.cancel()
        try:
            await bg_task
        except BaseException:
            pass
        await asyncio.sleep(0.05)
        rc = proc.wait(timeout=5.0)
        await host.close()

        wall = max(1e-3, time.monotonic() - t_all)
        ru = resource.getrusage(resource.RUSAGE_SELF)
        cpu_avg = (ru.ru_utime + ru.ru_stime) / wall
        rss, hwm = read_rss_mib()
        print(
            "=== PLUGIN + PLAYER-CHANNEL (1023) SUMMARY ===\n"
            f"  hooks: pings={counters['pings']} pre_login={counters['pre_login']} "
            f"login={counters['login']} post_login={counters['post_login']} "
            f"pre_connect={counters['pre_connect']} connected={counters['connected']} "
            f"post_connect={counters['post_connect']} disconnect={counters['disconnect']} shutdown={shutdown_fired}\n"
            f"  plugin_msg_1023: sync_sent={counters['sync_sent']} sync_ack={counters['sync_ack']} "
            f"vanilla_rejected={counters['vanilla_rejected']} bg_echo_1023={counters['bg_roundtrips']} "
            f"bg_rpc={counters['bg_rpc_queries']}\n"
            f"  python_sidecar: wall={wall:.2f}s avg_cpu={cpu_avg:.3f}c rss={rss:.1f}MiB hwm={hwm:.1f}MiB",
            flush=True,
        )

        ok_all = (
            rc == 0
            and shutdown_fired
            and counters["pings"] >= 50
            and counters["pre_login"] >= 25
            and counters["login"] >= 25
            and counters["post_login"] >= 25
            and counters["connected"] >= 50
            and counters["disconnect"] >= 24
            and counters["sync_ack"] >= 50
            and counters["vanilla_rejected"] >= 1
            and counters["bg_roundtrips"] > 0
        )
        if not ok_all:
            print("PLUGIN_STRESS_FAILED", flush=True)
            return 1
        print("PLUGIN_STRESS_ALL_PASSED", flush=True)
        return 0
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except Exception:
                proc.kill()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(asyncio.run(run_stress()))
