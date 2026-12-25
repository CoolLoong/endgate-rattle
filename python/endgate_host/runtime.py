from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any
from uuid import UUID

from endgate_api.command import CommandManager, ConsoleCommandSource, RegisteredCommand
from endgate_api.event import (
    CommandExecuteEvent,
    CommandResult,
    ConnectionHandshakeEvent,
    DisconnectEvent,
    EventManager,
    GameProfile,
    GameProfileRequestEvent,
    IncompatibleReason,
    KickedFromServerEvent,
    ListenerBoundEvent,
    ListenerCloseEvent,
    LoginEvent,
    LoginStatus,
    PermissionsSetupEvent,
    PlayerChatEvent,
    PlayerChooseInitialServerEvent,
    PlayerResourcePacksEvent,
    PlayerSettingsChangedEvent,
    PlayerTransferEvent,
    PluginMessageEvent,
    PostLoginEvent,
    PostOrder,
    PreLoginEvent,
    ProxyInitializeEvent,
    ProxyPingEvent,
    ProxyReloadEvent,
    ProxyShutdownEvent,
    ServerConnectedEvent,
    ServerKickResult,
    ServerPostConnectEvent,
    ServerPreConnectEvent,
    ServerRegisteredEvent,
    ServerResult,
    ServerSwitchIncompatibleEvent,
    ServerUnregisteredEvent,
    SwitchIncompatibleResult,
)
from endgate_api.pack import ResourcePack
from endgate_api.messaging import ChannelRegistrar, MinecraftChannelIdentifier
from endgate_api.permission import Tristate
from endgate_api.plugin import PluginContainer, PluginManager
from endgate_api.proxy import (
    InboundConnection,
    Player,
    ProxyServer,
    RegisteredServer,
    ServerConnection,
    ServerInfo,
    ServerPing,
)
from endgate_api.scheduler import Scheduler
from endgate_egcp.client import EgcpClient
from endgate_egcp.constants import (
    HOOK_COMMAND_EXECUTE,
    HOOK_CONNECTION_HANDSHAKE,
    HOOK_DISCONNECT,
    HOOK_GAME_PROFILE_REQUEST,
    HOOK_KICKED_FROM_SERVER,
    HOOK_LISTENER_BOUND,
    HOOK_LISTENER_CLOSE,
    HOOK_LOGIN,
    HOOK_PERMISSIONS_SETUP,
    HOOK_PLAYER_CHAT,
    HOOK_PLAYER_CHOOSE_INITIAL_SERVER,
    HOOK_PLAYER_RESOURCE_PACKS,
    HOOK_PLAYER_SETTINGS_CHANGED,
    HOOK_PLAYER_TRANSFER,
    HOOK_PLUGIN_MESSAGE,
    HOOK_POST_LOGIN,
    HOOK_PRE_LOGIN,
    HOOK_PROXY_INIT,
    HOOK_PROXY_PING,
    HOOK_PROXY_RELOAD,
    HOOK_PROXY_SHUTDOWN,
    HOOK_SERVER_CONNECTED,
    HOOK_SERVER_POST_CONNECT,
    HOOK_SERVER_PRE_CONNECT,
    HOOK_SERVER_REGISTERED,
    HOOK_SERVER_SWITCH_INCOMPATIBLE,
    HOOK_SERVER_UNREGISTERED,
    MSG_COMMAND_DECISION,
    MSG_DISPATCH_COMMAND,
    MSG_DISPATCH_EVENT,
    MSG_DISPATCH_PING,
    MSG_DISPATCH_PLUGIN_MESSAGE,
    MSG_DISPATCH_SHUTDOWN,
    MSG_EVENT_DECISION,
    MSG_NOTIFY_EVENT,
    MSG_PING_DECISION,
    MSG_PLUGIN_MESSAGE_DECISION,
    MSG_PLUGIN_REGISTER,
    MSG_REGISTER_CHANNELS,
    MSG_REGISTER_COMMAND,
    MSG_SHUTDOWN_ACK,
    MSG_SUBSCRIBE_EVENTS,
    MSG_UNREGISTER_CHANNELS,
    MSG_UNREGISTER_COMMAND,
    ROLE_EXTERNAL_PLUGIN,
    ROLE_MANAGED_HOST,
)
from endgate_egcp.frame import Frame
from endgate_egcp.messages import (
    CommandOverload,
    CommandParam,
    PlayerSnapshot,
    PluginMeta,
    RegisterCommand,
    SubscribeEvents,
    decode_dispatch_command,
    decode_dispatch_event,
    decode_dispatch_ping,
    decode_dispatch_plugin_message,
    decode_notify_event,
    encode_command_decision,
    encode_command_execute_decision,
    encode_kicked_decision,
    encode_player_chat_decision,
    encode_player_transfer_decision,
    encode_plugin_message_decision,
    encode_post_auth_decision,
    encode_pre_login_decision,
    encode_server_pre_connect_decision,
    encode_str_list_payload,
    encode_str_payload,
    encode_switch_incompatible_decision,
)

from .loader import discover_plugins, instantiate_plugin, resolve_load_order

EVENT_BIT_MAP: dict[type, int] = {
    ProxyInitializeEvent: HOOK_PROXY_INIT,
    ProxyShutdownEvent: HOOK_PROXY_SHUTDOWN,
    ProxyReloadEvent: HOOK_PROXY_RELOAD,
    ListenerBoundEvent: HOOK_LISTENER_BOUND,
    ListenerCloseEvent: HOOK_LISTENER_CLOSE,
    ServerRegisteredEvent: HOOK_SERVER_REGISTERED,
    ServerUnregisteredEvent: HOOK_SERVER_UNREGISTERED,
    ProxyPingEvent: HOOK_PROXY_PING,
    ConnectionHandshakeEvent: HOOK_CONNECTION_HANDSHAKE,
    PreLoginEvent: HOOK_PRE_LOGIN,
    GameProfileRequestEvent: HOOK_GAME_PROFILE_REQUEST,
    PermissionsSetupEvent: HOOK_PERMISSIONS_SETUP,
    LoginEvent: HOOK_LOGIN,
    PostLoginEvent: HOOK_POST_LOGIN,
    DisconnectEvent: HOOK_DISCONNECT,
    PlayerChooseInitialServerEvent: HOOK_PLAYER_CHOOSE_INITIAL_SERVER,
    ServerPreConnectEvent: HOOK_SERVER_PRE_CONNECT,
    ServerConnectedEvent: HOOK_SERVER_CONNECTED,
    ServerPostConnectEvent: HOOK_SERVER_POST_CONNECT,
    KickedFromServerEvent: HOOK_KICKED_FROM_SERVER,
    CommandExecuteEvent: HOOK_COMMAND_EXECUTE,
    PluginMessageEvent: HOOK_PLUGIN_MESSAGE,
    PlayerChatEvent: HOOK_PLAYER_CHAT,
    PlayerSettingsChangedEvent: HOOK_PLAYER_SETTINGS_CHANGED,
    PlayerTransferEvent: HOOK_PLAYER_TRANSFER,
    PlayerResourcePacksEvent: HOOK_PLAYER_RESOURCE_PACKS,
    ServerSwitchIncompatibleEvent: HOOK_SERVER_SWITCH_INCOMPATIBLE,
}


class PluginHostRuntime:
    def __init__(
        self,
        secret: bytes | None = None,
        *,
        client_id: str = "endgate-python-host",
        managed: bool = True,
        logger: logging.Logger | None = None,
    ) -> None:
        self._logger = logger or logging.getLogger("endgate.host")
        self._client = EgcpClient(
            role=ROLE_MANAGED_HOST if managed else ROLE_EXTERNAL_PLUGIN,
            client_id=client_id,
            secret=secret,
            on_frame=self._on_frame,
        )
        self._event_manager = EventManager(on_subscriptions_changed=self._sync_subscriptions)
        self._command_manager = CommandManager(
            on_register=self._sync_register_command,
            on_unregister=self._sync_unregister_command,
            on_execute_remote=self._remote_execute_command,
        )
        self._plugin_manager = PluginManager()
        self._channel_registrar = ChannelRegistrar(
            on_register=self._sync_register_channels,
            on_unregister=self._sync_unregister_channels,
        )
        self._scheduler = Scheduler()
        self.server = ProxyServer(
            self._client.call_rpc,
            event_manager=self._event_manager,
            command_manager=self._command_manager,
            plugin_manager=self._plugin_manager,
            channel_registrar=self._channel_registrar,
            scheduler=self._scheduler,
        )
        self._shutdown_event = asyncio.Event()
        self._synced = False

    @property
    def client(self) -> EgcpClient:
        return self._client

    def load_directory(self, plugins_dir: str | Path) -> list[PluginContainer]:
        root = Path(plugins_dir)
        discovered = discover_plugins(root)
        ordered = resolve_load_order(discovered)
        containers: list[PluginContainer] = []
        for item in ordered:
            instance = instantiate_plugin(item, self.server, root)
            container = PluginContainer(description=item.description, instance=instance)
            self._plugin_manager.register_container(container)
            self._event_manager.register(instance, instance)
            containers.append(container)
        return containers

    def register_plugin_instance(self, instance: Any) -> PluginContainer:
        desc = getattr(instance.__class__, "__endgate_plugin__", None)
        if desc is None:
            raise TypeError(f"{instance.__class__.__name__} is missing @plugin(...) decorator")
        container = PluginContainer(description=desc, instance=instance)
        self._plugin_manager.register_container(container)
        self._event_manager.register(instance, instance)
        return container

    async def connect_unix(self, socket_path: str, timeout: float = 5.0) -> None:
        self._shutdown_event.clear()
        await self._client.connect_unix(socket_path, timeout=timeout)
        await self._sync_all()

    async def wait_done(self) -> None:
        closed_task = asyncio.create_task(self._client.wait_closed())
        shut_task = asyncio.create_task(self._shutdown_event.wait())
        done, pending = await asyncio.wait(
            {closed_task, shut_task}, return_when=asyncio.FIRST_COMPLETED
        )
        for p in pending:
            p.cancel()
        for d in done:
            _ = d.result()

    async def close(self) -> None:
        self._synced = False
        self._scheduler.cancel_all()
        await self._client.close()

    async def _sync_all(self) -> None:
        for container in self._plugin_manager.get_plugins():
            d = container.description
            meta = PluginMeta(
                id=d.id,
                name=d.name,
                version=d.version,
                description=d.description,
                url=d.url,
                authors=list(d.authors),
                dependencies=[(dep.id, dep.optional) for dep in d.dependencies],
            )
            await self._client.call_rpc(MSG_PLUGIN_REGISTER, meta.encode())
        for reg in self._command_manager.registered_commands():
            await self._send_register_command(reg)
        channels = sorted(self._channel_registrar.registered_channels)
        if channels:
            await self._client.call_rpc(MSG_REGISTER_CHANNELS, encode_str_list_payload(channels))
        try:
            await self.server._refresh_pack_catalog()
        except Exception:
            self._logger.exception("failed to sync initial resource pack catalog")
        self._synced = True
        await self._sync_subscriptions()

    async def _sync_subscriptions(self) -> None:
        if not self._synced or not self._client.is_connected:
            return
        entries: list[tuple[int, int]] = []
        for ev_type, order in self._event_manager.subscriptions():
            bit = EVENT_BIT_MAP.get(ev_type)
            if bit is not None:
                entries.append((bit, int(order)))
        await self._client.call_rpc(MSG_SUBSCRIBE_EVENTS, SubscribeEvents(entries).encode())

    async def _send_register_command(self, reg: RegisteredCommand) -> None:
        plugin_id = ""
        if reg.meta.plugin is not None:
            container = self._plugin_manager.from_instance(reg.meta.plugin)
            if container is not None:
                plugin_id = container.description.id
        overloads = [
            CommandOverload(
                params=[
                    CommandParam(
                        name=p.name,
                        kind=int(p.kind),
                        optional=p.optional,
                        enum_values=list(p.enum_values),
                    )
                    for p in ov.params
                ]
            )
            for ov in reg.meta.overloads
        ]
        msg = RegisterCommand(
            plugin_id=plugin_id,
            name=reg.meta.name,
            aliases=list(reg.meta.aliases),
            description=reg.meta.description,
            permission=reg.meta.permission,
            overloads=overloads,
        )
        await self._client.call_rpc(MSG_REGISTER_COMMAND, msg.encode())

    async def _sync_register_command(self, reg: RegisteredCommand) -> None:
        if self._synced and self._client.is_connected:
            await self._send_register_command(reg)

    async def _sync_unregister_command(self, name: str) -> None:
        if self._synced and self._client.is_connected:
            await self._client.call_rpc(MSG_UNREGISTER_COMMAND, encode_str_payload(name))

    async def _sync_register_channels(self, channels: list[str]) -> None:
        if self._synced and self._client.is_connected and channels:
            await self._client.call_rpc(MSG_REGISTER_CHANNELS, encode_str_list_payload(channels))

    async def _sync_unregister_channels(self, channels: list[str]) -> None:
        if self._synced and self._client.is_connected and channels:
            await self._client.call_rpc(MSG_UNREGISTER_CHANNELS, encode_str_list_payload(channels))

    async def _remote_execute_command(self, source: Any, cmd_line: str) -> bool:
        ok, lines = await self.server.execute_command(source, cmd_line)
        if isinstance(source, ConsoleCommandSource):
            for line in lines:
                await source.send_message(line)
        return ok

    async def _on_frame(self, frame: Frame) -> None:
        mtype = frame.header.msg_type
        req_id = frame.header.req_id
        try:
            if mtype == MSG_DISPATCH_EVENT:
                await self._handle_dispatch_event(req_id, frame.payload)
            elif mtype == MSG_NOTIFY_EVENT:
                await self._handle_notify_event(frame.payload)
            elif mtype == MSG_DISPATCH_PING:
                await self._handle_dispatch_ping(req_id, frame.payload)
            elif mtype == MSG_DISPATCH_COMMAND:
                await self._handle_dispatch_command(req_id, frame.payload)
            elif mtype == MSG_DISPATCH_PLUGIN_MESSAGE:
                await self._handle_dispatch_plugin_message(req_id, frame.payload)
            elif mtype == MSG_DISPATCH_SHUTDOWN:
                await self._event_manager.fire(ProxyShutdownEvent())
                if self._client.is_connected:
                    await self._client.send_frame(MSG_SHUTDOWN_ACK, b"", req_id=req_id)
                self._shutdown_event.set()
        except Exception:
            self._logger.exception("unhandled exception while handling EGCP frame 0x%04x", mtype)

    def _stub_player(
        self,
        uuid: UUID,
        name: str,
        current_server: str | None = None,
        is_admin: bool = False,
    ) -> Player:
        snap = PlayerSnapshot(
            uuid=uuid,
            username=name,
            xuid="",
            remote_ip="",
            remote_port=0,
            virtual_host="",
            protocol=0,
            current_server=current_server,
            device_os=0,
            device_model="",
            client_version="",
            is_admin=is_admin,
            online_mode=False,
        )
        return self.server.make_player(snap)

    async def _handle_dispatch_event(self, req_id: int, payload: bytes) -> None:
        tag, data = decode_dispatch_event(payload)
        if tag == 1:
            conn = InboundConnection(
                remote_ip=data["remote_ip"],
                remote_port=data["remote_port"],
                virtual_host=data["virtual_host"],
                protocol_version=data["protocol"],
            )
            ev = PreLoginEvent(connection=conn, username=data["username"])
            await self._event_manager.fire(ev)
            out = encode_pre_login_decision(ev.result.action, ev.result.reason)
            await self._client.send_frame(MSG_EVENT_DECISION, out, req_id=req_id)
            return

        if tag == 2:
            conn = InboundConnection(
                remote_ip=data["remote_ip"],
                remote_port=data["remote_port"],
                virtual_host=data["virtual_host"],
                protocol_version=data["protocol"],
            )
            orig_profile = GameProfile(id=data["uuid"], name=data["username"], xuid=data["xuid"])
            effective_name = data["username"]
            if data["want_profile"]:
                gpe = GameProfileRequestEvent(
                    connection=conn,
                    username=data["username"],
                    original_profile=orig_profile,
                    online_mode=data["online_mode"],
                )
                await self._event_manager.fire(gpe)
                effective_name = gpe.effective_profile.name

            snap = PlayerSnapshot(
                uuid=data["uuid"],
                username=effective_name,
                xuid=data["xuid"],
                remote_ip=data["remote_ip"],
                remote_port=data["remote_port"],
                virtual_host=data["virtual_host"],
                protocol=data["protocol"],
                current_server=None,
                device_os=data["device_os"],
                device_model=data["device_model"],
                client_version=data["client_version"],
                is_admin=data["is_admin"],
                online_mode=data["online_mode"],
                locale=data["locale"],
            )
            player = self.server.make_player(snap)
            perms_out: list[tuple[str, int]] = []
            if data["want_permissions"]:
                pse = PermissionsSetupEvent(subject=player)
                await self._event_manager.fire(pse)
                if pse.provider is not None:
                    fn = pse.provider.create_function(player)
                    self.server.set_player_permission_function(snap.uuid, fn)
                    player = self.server.make_player(snap)
                    for node in data["registered_permissions"]:
                        val = fn(node)
                        if val != Tristate.UNDEFINED:
                            perms_out.append((node, int(val)))

            allowed = True
            deny_reason = ""
            if data["want_login"]:
                le = LoginEvent(player=player)
                await self._event_manager.fire(le)
                allowed = le.result.allowed
                deny_reason = le.result.reason

            chosen_server: str | None = data["default_server"]
            if allowed and data["want_initial_server"]:
                default_srv = (
                    RegisteredServer(self.server, ServerInfo(chosen_server, ""))
                    if chosen_server
                    else None
                )
                ice = PlayerChooseInitialServerEvent(player=player, initial_server=default_srv)
                await self._event_manager.fire(ice)
                chosen_server = (
                    ice.initial_server.server_info.name if ice.initial_server is not None else None
                )

            packs_out = None
            effective_server = chosen_server or data["default_server"]
            if allowed and data["want_packs"] and effective_server:
                if effective_server == data["default_server"]:
                    packs_list = [ResourcePack.from_wire(p) for p in data["base_packs"]]
                else:
                    packs_list = self.server._default_packs_for_server(effective_server)
                target_srv = RegisteredServer(self.server, ServerInfo(effective_server, ""))
                rpe = PlayerResourcePacksEvent(player=player, server=target_srv, packs=packs_list)
                await self._event_manager.fire(rpe)
                packs_out = [p.to_wire() for p in rpe.packs]

            modified_name = effective_name if effective_name != data["username"] else None
            out = encode_post_auth_decision(
                allowed=allowed,
                deny_reason=deny_reason,
                modified_name=modified_name,
                permissions=perms_out,
                initial_server=chosen_server,
                packs=packs_out,
            )
            await self._client.send_frame(MSG_EVENT_DECISION, out, req_id=req_id)
            return

        if tag == 3:
            snap: PlayerSnapshot = data["player"]
            player = self.server.make_player(snap)
            orig = RegisteredServer(self.server, ServerInfo(data["target_server"], ""))
            prev = (
                RegisteredServer(self.server, ServerInfo(snap.current_server, ""))
                if snap.current_server
                else None
            )
            ev = ServerPreConnectEvent(
                player=player,
                original_server=orig,
                previous_server=prev,
                result=ServerResult.allowed(orig),
            )
            await self._event_manager.fire(ev)
            target = ev.result.server.server_info.name if ev.result.server is not None else ""
            packs_out = None
            if ev.result.allowed_flag and data["want_packs"]:
                effective_target = target or data["target_server"]
                if effective_target == data["target_server"]:
                    packs_list = [ResourcePack.from_wire(p) for p in data["base_packs"]]
                else:
                    packs_list = self.server._default_packs_for_server(effective_target)
                target_srv = RegisteredServer(self.server, ServerInfo(effective_target, ""))
                rpe = PlayerResourcePacksEvent(player=player, server=target_srv, packs=packs_list)
                await self._event_manager.fire(rpe)
                packs_out = [p.to_wire() for p in rpe.packs]
            out = encode_server_pre_connect_decision(ev.result.allowed_flag, target, packs_out)
            await self._client.send_frame(MSG_EVENT_DECISION, out, req_id=req_id)
            return

        if tag == 4:
            player = self._stub_player(data["player_uuid"], data["player_name"])
            srv = RegisteredServer(self.server, ServerInfo(data["server"], ""))
            if data["fallback_server"]:
                fb = RegisteredServer(self.server, ServerInfo(data["fallback_server"], ""))
                default_res = ServerKickResult.redirect_player(fb)
            else:
                default_res = ServerKickResult.disconnect_player(data["reason"])
            ev = KickedFromServerEvent(
                player=player,
                server=srv,
                server_kick_reason=data["reason"],
                kicked_during_server_connect=data["during_connect"],
                result=default_res,
            )
            await self._event_manager.fire(ev)
            target = ev.result.server.server_info.name if ev.result.server is not None else ""
            out = encode_kicked_decision(ev.result.action, target, ev.result.message)
            await self._client.send_frame(MSG_EVENT_DECISION, out, req_id=req_id)
            return

        if tag == 5:
            if data["source_kind"] == 1 and data["player_uuid"] is not None:
                source: Any = self._stub_player(data["player_uuid"], data["player_name"])
            else:
                source = self.server.console_command_source
            ev = CommandExecuteEvent(
                command_source=source,
                command=data["command_line"],
                is_proxy_command=data["is_proxy_command"],
            )
            await self._event_manager.fire(ev)
            out = encode_command_execute_decision(ev.result.action, ev.result.command_line)
            await self._client.send_frame(MSG_EVENT_DECISION, out, req_id=req_id)
            return

        if tag == 6:
            player = self._stub_player(data["player_uuid"], data["player_name"])
            ev = PlayerTransferEvent(player=player, host=data["host"], port=data["port"])
            await self._event_manager.fire(ev)
            target = ev.result.server.server_info.name if ev.result.server is not None else ""
            out = encode_player_transfer_decision(ev.result.action, target, data["host"], data["port"])
            await self._client.send_frame(MSG_EVENT_DECISION, out, req_id=req_id)
            return

        if tag == 7:
            player = self._stub_player(data["player_uuid"], data["player_name"])
            ev = PlayerChatEvent(player=player, message=data["message"])
            await self._event_manager.fire(ev)
            msg = ev.result.message if ev.result.message is not None else ""
            out = encode_player_chat_decision(ev.result.allowed_flag, msg)
            await self._client.send_frame(MSG_EVENT_DECISION, out, req_id=req_id)
            return

        if tag == 8:
            snap = data["player"]
            player = self.server.make_player(snap)
            target_srv = RegisteredServer(self.server, ServerInfo(data["target_server"], ""))
            prev_srv = (
                RegisteredServer(self.server, ServerInfo(data["previous_server"], ""))
                if data["previous_server"]
                else None
            )
            default_res = (
                SwitchIncompatibleResult.reconnect()
                if data["default_reconnect"]
                else SwitchIncompatibleResult.deny()
            )
            ev = ServerSwitchIncompatibleEvent(
                player=player,
                server=target_srv,
                previous_server=prev_srv,
                reasons=IncompatibleReason(data["reasons"]),
                can_stay=data["can_stay"],
                result=default_res,
            )
            await self._event_manager.fire(ev)
            out = encode_switch_incompatible_decision(
                ev.result.reconnect_flag, ev.result.message
            )
            await self._client.send_frame(MSG_EVENT_DECISION, out, req_id=req_id)

    async def _handle_notify_event(self, payload: bytes) -> None:
        tag, data = decode_notify_event(payload)
        if tag == 1:
            await self._event_manager.fire(ProxyInitializeEvent())
        elif tag == 2:
            try:
                await self.server._refresh_pack_catalog()
            except Exception:
                self._logger.exception("failed to refresh resource pack catalog on reload")
            await self._event_manager.fire(ProxyReloadEvent())
        elif tag == 3:
            await self._event_manager.fire(
                ListenerBoundEvent(address=data["address"], listener_type=data["protocol"])
            )
        elif tag == 4:
            await self._event_manager.fire(
                ListenerCloseEvent(address=data["address"], listener_type=data["protocol"])
            )
        elif tag == 5:
            srv = RegisteredServer(self.server, ServerInfo(data["name"], data["address"]))
            await self._event_manager.fire(ServerRegisteredEvent(registered_server=srv))
        elif tag == 6:
            srv = RegisteredServer(self.server, ServerInfo(data["name"], data["address"]))
            await self._event_manager.fire(ServerUnregisteredEvent(unregistered_server=srv))
        elif tag == 7:
            conn = InboundConnection(
                remote_ip=data["remote_ip"],
                remote_port=data["remote_port"],
                virtual_host=data["virtual_host"],
                protocol_version=data["protocol"],
            )
            await self._event_manager.fire(ConnectionHandshakeEvent(connection=conn))
        elif tag == 8:
            player = self.server.make_player(data["player"])
            await self._event_manager.fire(PostLoginEvent(player=player))
        elif tag == 9:
            self.server.clear_player_permission_function(data["uuid"])
            player = self._stub_player(data["uuid"], data["username"])
            try:
                status = LoginStatus(data["login_status"])
            except ValueError:
                status = LoginStatus.CANCELLED_BY_USER
            await self._event_manager.fire(DisconnectEvent(player=player, login_status=status))
        elif tag == 10:
            player = self._stub_player(data["uuid"], data["username"], current_server=data["server"])
            srv = RegisteredServer(self.server, ServerInfo(data["server"], ""))
            prev = (
                RegisteredServer(self.server, ServerInfo(data["previous_server"], ""))
                if data["previous_server"]
                else None
            )
            await self._event_manager.fire(
                ServerConnectedEvent(player=player, server=srv, previous_server=prev)
            )
        elif tag == 11:
            player = self._stub_player(data["uuid"], data["username"], current_server=data["server"])
            prev = (
                RegisteredServer(self.server, ServerInfo(data["previous_server"], ""))
                if data["previous_server"]
                else None
            )
            await self._event_manager.fire(
                ServerPostConnectEvent(player=player, previous_server=prev)
            )
        elif tag == 12:
            player = self._stub_player(data["uuid"], data["username"])
            await self._event_manager.fire(
                PlayerSettingsChangedEvent(
                    player=player,
                    view_distance=data["view_distance"],
                    locale=data["locale"],
                )
            )

    async def _handle_dispatch_ping(self, req_id: int, payload: bytes) -> None:
        data = decode_dispatch_ping(payload)
        conn = InboundConnection(
            remote_ip=data["remote_ip"],
            remote_port=data["remote_port"],
            virtual_host=data["virtual_host"],
        )
        ev = ProxyPingEvent(connection=conn, ping=ServerPing.from_wire(data["ping"]))
        await self._event_manager.fire(ev)
        await self._client.send_frame(MSG_PING_DECISION, ev.ping.to_wire().encode(), req_id=req_id)

    async def _handle_dispatch_command(self, req_id: int, payload: bytes) -> None:
        data = decode_dispatch_command(payload)
        captured: list[str] = []
        if data["source_kind"] == 1 and data["player_uuid"] is not None:
            source: Any = self._stub_player(
                data["player_uuid"], data["player_name"], is_admin=data["is_admin"]
            )
        else:
            source = ConsoleCommandSource(sink=captured)
        handled = await self._command_manager.dispatch_local(
            source, data["alias"], data["arguments"]
        )
        await self._client.send_frame(
            MSG_COMMAND_DECISION,
            encode_command_decision(handled, captured),
            req_id=req_id,
        )

    async def _handle_dispatch_plugin_message(self, req_id: int, payload: bytes) -> None:
        data = decode_dispatch_plugin_message(payload)
        srv = RegisteredServer(self.server, ServerInfo(data["source_server"], ""))
        if data["player_uuid"] is not None:
            player = await self.server.get_player(data["player_uuid"])
            if player is not None:
                source: Any = ServerConnection(self.server, player, srv)
                target: Any = player
            else:
                source = srv
                target = self.server
        else:
            source = srv
            target = self.server
        ev = PluginMessageEvent(
            source=source,
            target=target,
            identifier=MinecraftChannelIdentifier.from_str(data["channel"]),
            data=data["payload"],
        )
        await self._event_manager.fire(ev)
        await self._client.send_frame(
            MSG_PLUGIN_MESSAGE_DECISION,
            encode_plugin_message_decision(ev.result.handled),
            req_id=req_id,
        )
