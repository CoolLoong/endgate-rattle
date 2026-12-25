from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
import struct
from typing import Awaitable, Callable
from uuid import UUID

from endgate_egcp.constants import (
    MSG_RPC_BROADCAST_MESSAGE,
    MSG_RPC_EXECUTE_COMMAND,
    MSG_RPC_GET_ALL_PLAYERS,
    MSG_RPC_GET_ALL_SERVERS,
    MSG_RPC_GET_PACKS,
    MSG_RPC_GET_PLAYER,
    MSG_RPC_GET_PLUGINS,
    MSG_RPC_GET_PROXY_INFO,
    MSG_RPC_GET_SERVER,
    MSG_RPC_PING_SERVER,
    MSG_RPC_PLAYER_CONNECT_SERVER,
    MSG_RPC_PLAYER_DISCONNECT,
    MSG_RPC_PLAYER_RECONNECT,
    MSG_RPC_PLAYER_SEND_ACTION_BAR,
    MSG_RPC_PLAYER_SEND_MESSAGE,
    MSG_RPC_PLAYER_SEND_TITLE,
    MSG_RPC_PLAYER_TRANSFER_HOST,
    MSG_RPC_REGISTER_SERVER,
    MSG_RPC_RELOAD_PACKS,
    MSG_RPC_SEND_PLUGIN_MESSAGE,
    MSG_RPC_SHUTDOWN_PROXY,
    MSG_RPC_UNREGISTER_SERVER,
)
from endgate_egcp.messages import (
    PackCatalogData,
    PlayerSnapshot,
    PluginMeta,
    ProxyInfo,
    ServerPingData,
    ServerSnapshot,
    decode_opt_ping,
    decode_opt_player,
    decode_opt_server,
    decode_player_list,
    decode_plugin_meta_list,
    decode_server_list,
    encode_str_payload,
)
from endgate_egcp.wire import WireReader, WireWriter

from .command import CommandManager, CommandSource, ConsoleCommandSource
from .event import EventManager
from .messaging import ChannelIdentifier, ChannelRegistrar, channel_id_str
from .pack import ResourcePack
from .permission import PermissionFunction, Tristate
from .plugin import Dependency, PluginContainer, PluginDescription, PluginManager
from .scheduler import Scheduler
from .text import TextComponent, coerce_text


@dataclass(frozen=True, slots=True)
class ServerInfo:
    name: str
    address: str


@dataclass(slots=True)
class ServerPing:
    description: str
    online_players: int
    max_players: int
    version_name: str
    protocol: int
    level_name: str = "Endgate"
    game_mode: str = "Survival"

    @classmethod
    def from_wire(cls, data: ServerPingData) -> ServerPing:
        return cls(
            description=data.description,
            online_players=data.online_players,
            max_players=data.max_players,
            version_name=data.version_name,
            protocol=data.protocol,
            level_name=data.level_name,
            game_mode=data.game_mode,
        )

    def to_wire(self) -> ServerPingData:
        return ServerPingData(
            description=self.description,
            online_players=self.online_players,
            max_players=self.max_players,
            version_name=self.version_name,
            protocol=self.protocol,
            level_name=self.level_name,
            game_mode=self.game_mode,
        )

    def as_builder(self) -> ServerPingBuilder:
        return ServerPingBuilder(self)


class ServerPingBuilder:
    def __init__(self, base: ServerPing) -> None:
        self._description = base.description
        self._online = base.online_players
        self._max = base.max_players
        self._version_name = base.version_name
        self._protocol = base.protocol
        self._level_name = base.level_name
        self._game_mode = base.game_mode

    def description(self, text: TextComponent | str) -> ServerPingBuilder:
        self._description = coerce_text(text)
        return self

    def online_players(self, count: int) -> ServerPingBuilder:
        self._online = int(count)
        return self

    def maximum_players(self, count: int) -> ServerPingBuilder:
        self._max = int(count)
        return self

    def version(self, protocol: int, name: str) -> ServerPingBuilder:
        self._protocol = int(protocol)
        self._version_name = name
        return self

    def level_name(self, name: str) -> ServerPingBuilder:
        self._level_name = name
        return self

    def game_mode(self, mode: str) -> ServerPingBuilder:
        self._game_mode = mode
        return self

    def build(self) -> ServerPing:
        return ServerPing(
            description=self._description,
            online_players=self._online,
            max_players=self._max,
            version_name=self._version_name,
            protocol=self._protocol,
            level_name=self._level_name,
            game_mode=self._game_mode,
        )


@dataclass(frozen=True, slots=True)
class InboundConnection:
    remote_ip: str
    remote_port: int
    virtual_host: str = ""
    protocol_version: int = 0
    active: bool = True

    @property
    def remote_address(self) -> tuple[str, int]:
        return (self.remote_ip, self.remote_port)


class ConnectionStatus(IntEnum):
    SUCCESS = 0
    ALREADY_CONNECTED = 1
    CONNECTION_IN_PROGRESS = 2
    CONNECTION_CANCELLED = 3
    SERVER_DISCONNECTED = 4


@dataclass(frozen=True, slots=True)
class ConnectionResult:
    status: ConnectionStatus
    attempted_connection: RegisteredServer
    reason: str = ""

    @property
    def is_successful(self) -> bool:
        return self.status == ConnectionStatus.SUCCESS


class ConnectionRequestBuilder:
    def __init__(self, player: Player, server: RegisteredServer) -> None:
        self._player = player
        self._server = server

    @property
    def player(self) -> Player:
        return self._player

    @property
    def server(self) -> RegisteredServer:
        return self._server

    async def connect(self) -> ConnectionResult:
        return await self._player._proxy._connect_player(self._player.unique_id, self._server)

    async def connect_with_indication(self) -> bool:
        res = await self.connect()
        return res.is_successful

    def fire_and_forget(self) -> None:
        import asyncio

        asyncio.create_task(self.connect())


class ServerConnection:
    def __init__(self, proxy: ProxyServer, player: Player, server: RegisteredServer) -> None:
        self._proxy = proxy
        self._player = player
        self._server = server

    @property
    def player(self) -> Player:
        return self._player

    @property
    def server(self) -> RegisteredServer:
        return self._server

    @property
    def server_info(self) -> ServerInfo:
        return self._server.server_info

    async def send_plugin_message(
        self, identifier: ChannelIdentifier | str, data: bytes
    ) -> bool:
        return await self._proxy._send_plugin_message(
            target_kind=1,
            server_name=self._server.server_info.name,
            player_uuid=self._player.unique_id,
            channel=channel_id_str(identifier),
            data=data,
        )


class RegisteredServer:
    def __init__(
        self,
        proxy: ProxyServer,
        info: ServerInfo,
        player_uuids: list[UUID] | None = None,
        backend_connected: bool = False,
    ) -> None:
        self._proxy = proxy
        self._info = info
        self._player_uuids = list(player_uuids or [])
        self._backend_connected = backend_connected

    @property
    def server_info(self) -> ServerInfo:
        return self._info

    @property
    def is_backend_connected(self) -> bool:
        return self._backend_connected

    @property
    def player_uuids(self) -> list[UUID]:
        return list(self._player_uuids)

    async def get_players_connected(self) -> list[Player]:
        all_players = await self._proxy.get_all_players()
        target = self._info.name.lower()
        return [
            p
            for p in all_players
            if p.current_server_name is not None and p.current_server_name.lower() == target
        ]

    async def ping(self) -> ServerPing | None:
        return await self._proxy._ping_server(self._info.name)

    async def send_plugin_message(
        self,
        identifier: ChannelIdentifier | str,
        data: bytes,
        player_uuid: UUID | None = None,
    ) -> bool:
        return await self._proxy._send_plugin_message(
            target_kind=0,
            server_name=self._info.name,
            player_uuid=player_uuid,
            channel=channel_id_str(identifier),
            data=data,
        )


class Player(CommandSource):
    def __init__(
        self,
        proxy: ProxyServer,
        snapshot: PlayerSnapshot,
        permission_fn: PermissionFunction | None = None,
    ) -> None:
        self._proxy = proxy
        self._snap = snapshot
        self._perm_fn = permission_fn

    @property
    def unique_id(self) -> UUID:
        return self._snap.uuid

    @property
    def username(self) -> str:
        return self._snap.username

    @property
    def xuid(self) -> str:
        return self._snap.xuid

    @property
    def remote_address(self) -> tuple[str, int]:
        return (self._snap.remote_ip, self._snap.remote_port)

    @property
    def virtual_host(self) -> str:
        return self._snap.virtual_host

    @property
    def protocol_version(self) -> int:
        return self._snap.protocol

    @property
    def current_server_name(self) -> str | None:
        return self._snap.current_server

    @property
    def device_os(self) -> int:
        return self._snap.device_os

    @property
    def device_model(self) -> str:
        return self._snap.device_model

    @property
    def client_version(self) -> str:
        return self._snap.client_version

    @property
    def is_admin(self) -> bool:
        return self._snap.is_admin

    @property
    def is_online_mode(self) -> bool:
        return self._snap.online_mode

    @property
    def locale(self) -> str:
        return self._snap.locale

    @property
    def applied_packs(self) -> tuple[ResourcePack, ...]:
        return tuple(ResourcePack.from_wire(p) for p in self._snap.applied_packs)

    @property
    def experiments(self) -> frozenset[str]:
        return frozenset(self._snap.experiments)

    def get_current_server(self) -> ServerConnection | None:
        if self._snap.current_server is None:
            return None
        srv = RegisteredServer(self._proxy, ServerInfo(self._snap.current_server, ""))
        return ServerConnection(self._proxy, self, srv)

    def get_permission_value(self, permission: str) -> Tristate:
        if self._perm_fn is not None:
            val = self._perm_fn(permission)
            if val != Tristate.UNDEFINED:
                return val
        if self._snap.is_admin:
            return Tristate.TRUE
        return Tristate.UNDEFINED

    async def send_message(self, message: TextComponent | str) -> None:
        w = WireWriter()
        w.write_uuid(self._snap.uuid)
        w.write_str(coerce_text(message))
        await self._proxy._call_rpc(MSG_RPC_PLAYER_SEND_MESSAGE, w.to_bytes())

    async def send_title(
        self,
        title: TextComponent | str,
        subtitle: TextComponent | str = "",
        *,
        fade_in: int = 10,
        stay: int = 70,
        fade_out: int = 20,
    ) -> None:
        w = WireWriter()
        w.write_uuid(self._snap.uuid)
        w.write_str(coerce_text(title))
        w.write_str(coerce_text(subtitle))
        w.write_i32(fade_in)
        w.write_i32(stay)
        w.write_i32(fade_out)
        await self._proxy._call_rpc(MSG_RPC_PLAYER_SEND_TITLE, w.to_bytes())

    async def send_action_bar(self, message: TextComponent | str) -> None:
        w = WireWriter()
        w.write_uuid(self._snap.uuid)
        w.write_str(coerce_text(message))
        await self._proxy._call_rpc(MSG_RPC_PLAYER_SEND_ACTION_BAR, w.to_bytes())

    async def disconnect(self, reason: TextComponent | str) -> None:
        w = WireWriter()
        w.write_uuid(self._snap.uuid)
        w.write_str(coerce_text(reason))
        await self._proxy._call_rpc(MSG_RPC_PLAYER_DISCONNECT, w.to_bytes())

    def create_connection_request(self, server: RegisteredServer) -> ConnectionRequestBuilder:
        return ConnectionRequestBuilder(self, server)

    async def transfer_to_host(
        self, host: str, port: int, *, reload_world: bool = False
    ) -> bool:
        w = WireWriter()
        w.write_uuid(self._snap.uuid)
        w.write_str(host)
        w.write_u16(port)
        w.write_bool(reload_world)
        resp = await self._proxy._call_rpc(MSG_RPC_PLAYER_TRANSFER_HOST, w.to_bytes())
        return WireReader(resp).read_bool()

    async def reconnect(self, server: RegisteredServer | str | None = None) -> bool:
        target: str | None
        if isinstance(server, RegisteredServer):
            target = server.server_info.name
        else:
            target = server
        w = WireWriter()
        w.write_uuid(self._snap.uuid)
        w.write_opt_str(target)
        resp = await self._proxy._call_rpc(MSG_RPC_PLAYER_RECONNECT, w.to_bytes())
        return WireReader(resp).read_bool()

    async def send_plugin_message(
        self, identifier: ChannelIdentifier | str, data: bytes
    ) -> bool:
        return await self._proxy._send_plugin_message(
            target_kind=1,
            server_name=self._snap.current_server or "",
            player_uuid=self._snap.uuid,
            channel=channel_id_str(identifier),
            data=data,
        )


RpcCaller = Callable[[int, bytes], Awaitable[bytes]]


class ProxyServer:
    def __init__(
        self,
        rpc_caller: RpcCaller,
        *,
        event_manager: EventManager | None = None,
        command_manager: CommandManager | None = None,
        plugin_manager: PluginManager | None = None,
        channel_registrar: ChannelRegistrar | None = None,
        scheduler: Scheduler | None = None,
    ) -> None:
        self._call_rpc = rpc_caller
        self._event_manager = event_manager if event_manager is not None else EventManager()
        self._command_manager = command_manager if command_manager is not None else CommandManager()
        self._plugin_manager = plugin_manager if plugin_manager is not None else PluginManager()
        self._channel_registrar = (
            channel_registrar if channel_registrar is not None else ChannelRegistrar()
        )
        self._scheduler = scheduler if scheduler is not None else Scheduler()
        self._console = ConsoleCommandSource()
        self._player_perms: dict[UUID, PermissionFunction] = {}
        self._packs_enabled: bool = False
        self._resource_packs: tuple[ResourcePack, ...] = ()
        self._default_packs: tuple[ResourcePack, ...] = ()
        self._server_packs: dict[str, tuple[ResourcePack, ...]] = {}

    @property
    def event_manager(self) -> EventManager:
        return self._event_manager

    @property
    def command_manager(self) -> CommandManager:
        return self._command_manager

    @property
    def plugin_manager(self) -> PluginManager:
        return self._plugin_manager

    @property
    def channel_registrar(self) -> ChannelRegistrar:
        return self._channel_registrar

    @property
    def scheduler(self) -> Scheduler:
        return self._scheduler

    @property
    def console_command_source(self) -> ConsoleCommandSource:
        return self._console

    @property
    def resource_packs(self) -> tuple[ResourcePack, ...]:
        return self._resource_packs

    def get_resource_pack(self, key: UUID | str) -> ResourcePack | None:
        if isinstance(key, UUID):
            matches = [p for p in self._resource_packs if p.uuid == key]
            if not matches:
                return None
            return max(matches, key=lambda p: _semver_key(p.version))
        if "@" in key:
            uid_s, ver_s = key.split("@", 1)
            try:
                uid = UUID(uid_s)
            except ValueError:
                uid = None
            if uid is not None:
                for p in self._resource_packs:
                    if p.uuid == uid and p.version == ver_s:
                        return p
        try:
            uid = UUID(key)
        except ValueError:
            uid = None
        if uid is not None:
            found = self.get_resource_pack(uid)
            if found is not None:
                return found
        key_lower = key.lower()
        for p in self._resource_packs:
            if p.name.lower() == key_lower:
                return p
        return None

    async def reload_resource_packs(self) -> tuple[ResourcePack, ...]:
        resp = await self._call_rpc(MSG_RPC_RELOAD_PACKS, b"")
        self._apply_pack_catalog(PackCatalogData.decode(resp))
        return self._resource_packs

    async def _refresh_pack_catalog(self) -> None:
        resp = await self._call_rpc(MSG_RPC_GET_PACKS, b"")
        self._apply_pack_catalog(PackCatalogData.decode(resp))

    def _apply_pack_catalog(self, cat: PackCatalogData) -> None:
        self._packs_enabled = cat.enabled
        self._resource_packs = tuple(ResourcePack.from_wire(p) for p in cat.local_packs)
        self._default_packs = tuple(ResourcePack.from_wire(p) for p in cat.default_packs)
        self._server_packs = {
            srv.lower(): tuple(ResourcePack.from_wire(p) for p in plist)
            for srv, plist in cat.server_packs.items()
        }

    def _default_packs_for_server(self, server_name: str) -> list[ResourcePack]:
        out: list[ResourcePack] = []
        seen: set[UUID] = set()
        for p in self._default_packs:
            if p.uuid not in seen:
                seen.add(p.uuid)
                out.append(p)
        for p in self._server_packs.get(server_name.lower(), ()):
            if p.uuid not in seen:
                seen.add(p.uuid)
                out.append(p)
        return out

    def set_player_permission_function(self, player_uuid: UUID, fn: PermissionFunction) -> None:
        self._player_perms[player_uuid] = fn

    def clear_player_permission_function(self, player_uuid: UUID) -> None:
        self._player_perms.pop(player_uuid, None)

    def make_player(self, snapshot: PlayerSnapshot) -> Player:
        return Player(self, snapshot, self._player_perms.get(snapshot.uuid))

    async def get_proxy_info(self) -> ProxyInfo:
        resp = await self._call_rpc(MSG_RPC_GET_PROXY_INFO, b"")
        return ProxyInfo.decode(resp)

    async def get_version(self) -> str:
        return (await self.get_proxy_info()).version

    async def get_all_players(self) -> list[Player]:
        resp = await self._call_rpc(MSG_RPC_GET_ALL_PLAYERS, b"")
        return [self.make_player(s) for s in decode_player_list(resp)]

    async def get_player_count(self) -> int:
        return (await self.get_proxy_info()).player_count

    async def get_player(self, identifier: UUID | str) -> Player | None:
        w = WireWriter()
        if isinstance(identifier, UUID):
            w.write_opt_uuid(identifier)
            w.write_opt_str(None)
        else:
            w.write_opt_uuid(None)
            w.write_opt_str(identifier)
        resp = await self._call_rpc(MSG_RPC_GET_PLAYER, w.to_bytes())
        snap = decode_opt_player(resp)
        return self.make_player(snap) if snap is not None else None

    async def get_all_servers(self) -> list[RegisteredServer]:
        resp = await self._call_rpc(MSG_RPC_GET_ALL_SERVERS, b"")
        return [self._wrap_server(s) for s in decode_server_list(resp)]

    async def get_server(self, name: str) -> RegisteredServer | None:
        resp = await self._call_rpc(MSG_RPC_GET_SERVER, encode_str_payload(name))
        snap = decode_opt_server(resp)
        return self._wrap_server(snap) if snap is not None else None

    async def register_server(self, server_info: ServerInfo) -> RegisteredServer:
        w = WireWriter()
        w.write_str(server_info.name)
        w.write_str(server_info.address)
        await self._call_rpc(MSG_RPC_REGISTER_SERVER, w.to_bytes())
        return RegisteredServer(self, server_info)

    async def unregister_server(self, server_info: ServerInfo | str) -> bool:
        name = server_info.name if isinstance(server_info, ServerInfo) else server_info
        resp = await self._call_rpc(MSG_RPC_UNREGISTER_SERVER, encode_str_payload(name))
        return WireReader(resp).read_bool()

    async def get_remote_plugins(self) -> list[PluginDescription]:
        resp = await self._call_rpc(MSG_RPC_GET_PLUGINS, b"")
        metas: list[PluginMeta] = decode_plugin_meta_list(resp)
        return [
            PluginDescription(
                id=m.id,
                name=m.name,
                version=m.version,
                description=m.description,
                url=m.url,
                authors=tuple(m.authors),
                dependencies=tuple(Dependency(d, opt) for d, opt in m.dependencies),
            )
            for m in metas
        ]

    async def broadcast_message(self, message: TextComponent | str) -> int:
        resp = await self._call_rpc(
            MSG_RPC_BROADCAST_MESSAGE, encode_str_payload(coerce_text(message))
        )
        return struct.unpack("<I", resp[:4])[0]

    async def broadcast_plugin_message(
        self,
        identifier: ChannelIdentifier | str,
        data: bytes,
        player_uuid: UUID | None = None,
    ) -> bool:
        return await self._send_plugin_message(
            target_kind=0,
            server_name="*",
            player_uuid=player_uuid,
            channel=channel_id_str(identifier),
            data=data,
        )

    async def execute_command(
        self, source: CommandSource, command_line: str
    ) -> tuple[bool, list[str]]:
        w = WireWriter()
        if isinstance(source, Player):
            w.write_u8(1)
            w.write_opt_uuid(source.unique_id)
        else:
            w.write_u8(0)
            w.write_opt_uuid(None)
        w.write_str(command_line)
        resp = await self._call_rpc(MSG_RPC_EXECUTE_COMMAND, w.to_bytes())
        r = WireReader(resp)
        ok = r.read_bool()
        lines = r.read_str_list()
        return ok, lines

    async def shutdown(self, reason: TextComponent | str = "") -> None:
        await self._call_rpc(MSG_RPC_SHUTDOWN_PROXY, encode_str_payload(coerce_text(reason)))

    def _wrap_server(self, snap: ServerSnapshot) -> RegisteredServer:
        return RegisteredServer(
            self,
            ServerInfo(snap.name, snap.address),
            player_uuids=snap.players,
            backend_connected=snap.backend_connected,
        )

    async def _ping_server(self, name: str) -> ServerPing | None:
        resp = await self._call_rpc(MSG_RPC_PING_SERVER, encode_str_payload(name))
        data = decode_opt_ping(resp)
        return ServerPing.from_wire(data) if data is not None else None

    async def _connect_player(
        self, player_uuid: UUID, server: RegisteredServer
    ) -> ConnectionResult:
        w = WireWriter()
        w.write_uuid(player_uuid)
        w.write_str(server.server_info.name)
        resp = await self._call_rpc(MSG_RPC_PLAYER_CONNECT_SERVER, w.to_bytes())
        r = WireReader(resp)
        status_code = r.read_u8()
        reason = r.read_str()
        try:
            st = ConnectionStatus(status_code)
        except ValueError:
            st = ConnectionStatus.SERVER_DISCONNECTED
        return ConnectionResult(status=st, attempted_connection=server, reason=reason)

    async def _send_plugin_message(
        self,
        *,
        target_kind: int,
        server_name: str,
        player_uuid: UUID | None,
        channel: str,
        data: bytes,
    ) -> bool:
        w = WireWriter()
        w.write_u8(target_kind)
        w.write_str(server_name)
        w.write_opt_uuid(player_uuid)
        w.write_str(channel)
        w.write_bytes(data)
        resp = await self._call_rpc(MSG_RPC_SEND_PLUGIN_MESSAGE, w.to_bytes())
        return WireReader(resp).read_bool()


def _semver_key(ver: str) -> tuple[tuple[int, int, int], str]:
    parts: list[int] = []
    for seg in ver.split(".")[:3]:
        digits = ""
        for ch in seg:
            if ch.isdigit():
                digits += ch
            else:
                break
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return ((parts[0], parts[1], parts[2]), ver)
