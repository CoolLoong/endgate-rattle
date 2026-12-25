from dataclasses import dataclass, field
from typing import Optional
from uuid import UUID

from .wire import WireError, WireReader, WireWriter


@dataclass(slots=True)
class ErrorPayload:
    code: int
    message: str

    def encode(self) -> bytes:
        w = WireWriter()
        w.write_u16(self.code)
        w.write_str(self.message)
        return w.to_bytes()

    @classmethod
    def decode(cls, payload: bytes) -> "ErrorPayload":
        r = WireReader(payload)
        return cls(r.read_u16(), r.read_str())


@dataclass(slots=True)
class ServerHello:
    version: int
    server_nonce: bytes
    auth_methods: int
    proxy_version: str

    @classmethod
    def decode(cls, payload: bytes) -> "ServerHello":
        r = WireReader(payload)
        return cls(r.read_u8(), r.read_raw(32), r.read_u8(), r.read_str())


@dataclass(slots=True)
class ClientAuth:
    role: int
    client_id: str
    client_nonce: bytes
    auth_method: int
    proof: bytes

    def encode(self) -> bytes:
        w = WireWriter()
        w.write_u8(self.role)
        w.write_str(self.client_id)
        w.write_raw(self.client_nonce)
        w.write_u8(self.auth_method)
        w.write_bytes(self.proof)
        return w.to_bytes()


@dataclass(slots=True)
class AuthOk:
    session_id: int
    server_proof: bytes
    capabilities: int

    @classmethod
    def decode(cls, payload: bytes) -> "AuthOk":
        r = WireReader(payload)
        return cls(r.read_u64(), r.read_raw(32), r.read_u64())


@dataclass(slots=True)
class PluginMeta:
    id: str
    name: str = ""
    version: str = ""
    description: str = ""
    url: str = ""
    authors: list[str] = field(default_factory=list)
    dependencies: list[tuple[str, bool]] = field(default_factory=list)

    def write_to(self, w: WireWriter) -> None:
        w.write_str(self.id)
        w.write_str(self.name)
        w.write_str(self.version)
        w.write_str(self.description)
        w.write_str(self.url)
        w.write_str_list(self.authors)
        w.write_u32(len(self.dependencies))
        for dep_id, optional in self.dependencies:
            w.write_str(dep_id)
            w.write_bool(optional)

    def encode(self) -> bytes:
        w = WireWriter()
        self.write_to(w)
        return w.to_bytes()

    @classmethod
    def read_from(cls, r: WireReader) -> "PluginMeta":
        pid = r.read_str()
        name = r.read_str()
        version = r.read_str()
        description = r.read_str()
        url = r.read_str()
        authors = r.read_str_list()
        dep_count = r.read_u32()
        deps: list[tuple[str, bool]] = []
        for _ in range(dep_count):
            deps.append((r.read_str(), r.read_bool()))
        return cls(pid, name, version, description, url, authors, deps)


def decode_plugin_meta_list(payload: bytes) -> list[PluginMeta]:
    r = WireReader(payload)
    n = r.read_u32()
    return [PluginMeta.read_from(r) for _ in range(n)]


@dataclass(slots=True)
class SubscribeEvents:
    entries: list[tuple[int, int]]

    def encode(self) -> bytes:
        w = WireWriter()
        w.write_u32(len(self.entries))
        for bit, order in self.entries:
            w.write_u64(bit)
            w.write_u8(order)
        return w.to_bytes()


@dataclass(slots=True)
class CommandParam:
    name: str
    kind: int = 0
    optional: bool = False
    enum_values: list[str] = field(default_factory=list)


@dataclass(slots=True)
class CommandOverload:
    params: list[CommandParam] = field(default_factory=list)


@dataclass(slots=True)
class RegisterCommand:
    plugin_id: str
    name: str
    aliases: list[str] = field(default_factory=list)
    description: str = ""
    permission: Optional[str] = None
    overloads: list[CommandOverload] = field(default_factory=list)

    def encode(self) -> bytes:
        w = WireWriter()
        w.write_str(self.plugin_id)
        w.write_str(self.name)
        w.write_str_list(self.aliases)
        w.write_str(self.description)
        w.write_opt_str(self.permission)
        w.write_u32(len(self.overloads))
        for ov in self.overloads:
            w.write_u32(len(ov.params))
            for p in ov.params:
                w.write_str(p.name)
                w.write_u8(p.kind)
                w.write_bool(p.optional)
                w.write_str_list(p.enum_values)
        return w.to_bytes()


def encode_str_payload(value: str) -> bytes:
    w = WireWriter()
    w.write_str(value)
    return w.to_bytes()


def encode_str_list_payload(values: list[str]) -> bytes:
    w = WireWriter()
    w.write_str_list(values)
    return w.to_bytes()


@dataclass(slots=True)
class ServerPingData:
    description: str
    online_players: int
    max_players: int
    version_name: str
    protocol: int
    level_name: str
    game_mode: str

    def write_to(self, w: WireWriter) -> None:
        w.write_str(self.description)
        w.write_i32(self.online_players)
        w.write_i32(self.max_players)
        w.write_str(self.version_name)
        w.write_i32(self.protocol)
        w.write_str(self.level_name)
        w.write_str(self.game_mode)

    def encode(self) -> bytes:
        w = WireWriter()
        self.write_to(w)
        return w.to_bytes()

    @classmethod
    def read_from(cls, r: WireReader) -> "ServerPingData":
        return cls(
            r.read_str(),
            r.read_i32(),
            r.read_i32(),
            r.read_str(),
            r.read_i32(),
            r.read_str(),
            r.read_str(),
        )

    @classmethod
    def decode(cls, payload: bytes) -> "ServerPingData":
        return cls.read_from(WireReader(payload))


@dataclass(slots=True)
class PackEntryData:
    uuid: UUID
    version: str
    size: int
    cdn_url: Optional[str]
    subpack: str
    content_key: str
    content_identity: str
    raytracing: bool
    name: str
    sha256: Optional[bytes]
    subpacks: list[str]

    def write_to(self, w: WireWriter) -> None:
        w.write_uuid(self.uuid)
        w.write_str(self.version)
        w.write_u64(self.size)
        w.write_opt_str(self.cdn_url)
        w.write_str(self.subpack)
        w.write_str(self.content_key)
        w.write_str(self.content_identity)
        w.write_bool(self.raytracing)
        w.write_str(self.name)
        if self.sha256 is None:
            w.write_u8(0)
        else:
            if len(self.sha256) != 32:
                raise WireError("sha256 must be 32 bytes")
            w.write_u8(1)
            w.write_raw(self.sha256)
        w.write_str_list(self.subpacks)

    @classmethod
    def read_from(cls, r: WireReader) -> "PackEntryData":
        uid = r.read_uuid()
        version = r.read_str()
        size = r.read_u64()
        cdn_url = r.read_opt_str()
        subpack = r.read_str()
        content_key = r.read_str()
        content_identity = r.read_str()
        raytracing = r.read_bool()
        name = r.read_str()
        sha_tag = r.read_u8()
        if sha_tag == 0:
            sha256: Optional[bytes] = None
        elif sha_tag == 1:
            sha256 = r.read_raw(32)
        else:
            raise WireError(f"invalid sha256 tag {sha_tag}")
        subpacks = r.read_str_list()
        return cls(
            uid,
            version,
            size,
            cdn_url,
            subpack,
            content_key,
            content_identity,
            raytracing,
            name,
            sha256,
            subpacks,
        )


def write_pack_list(w: WireWriter, packs: list[PackEntryData]) -> None:
    w.write_u32(len(packs))
    for p in packs:
        p.write_to(w)


def read_pack_list(r: WireReader) -> list[PackEntryData]:
    n = r.read_u32()
    return [PackEntryData.read_from(r) for _ in range(n)]


def write_opt_pack_list(w: WireWriter, packs: Optional[list[PackEntryData]]) -> None:
    if packs is None:
        w.write_u8(0)
    else:
        w.write_u8(1)
        write_pack_list(w, packs)


@dataclass(slots=True)
class PackCatalogData:
    enabled: bool
    local_packs: list[PackEntryData]
    default_packs: list[PackEntryData]
    server_packs: dict[str, list[PackEntryData]]

    @classmethod
    def decode(cls, payload: bytes) -> "PackCatalogData":
        r = WireReader(payload)
        enabled = r.read_bool()
        local_packs = read_pack_list(r)
        default_packs = read_pack_list(r)
        sn = r.read_u32()
        server_packs: dict[str, list[PackEntryData]] = {}
        for _ in range(sn):
            srv_name = r.read_str()
            server_packs[srv_name] = read_pack_list(r)
        return cls(enabled, local_packs, default_packs, server_packs)


@dataclass(slots=True)
class PlayerSnapshot:
    uuid: UUID
    username: str
    xuid: str
    remote_ip: str
    remote_port: int
    virtual_host: str
    protocol: int
    current_server: Optional[str]
    device_os: int
    device_model: str
    client_version: str
    is_admin: bool
    online_mode: bool
    locale: str = ""
    applied_packs: list[PackEntryData] = None  # type: ignore[assignment]
    experiments: list[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.applied_packs is None:
            self.applied_packs = []
        if self.experiments is None:
            self.experiments = []

    @classmethod
    def read_from(cls, r: WireReader) -> "PlayerSnapshot":
        return cls(
            r.read_uuid(),
            r.read_str(),
            r.read_str(),
            r.read_str(),
            r.read_u16(),
            r.read_str(),
            r.read_i32(),
            r.read_opt_str(),
            r.read_i32(),
            r.read_str(),
            r.read_str(),
            r.read_bool(),
            r.read_bool(),
            r.read_str(),
            read_pack_list(r),
            r.read_str_list(),
        )


def decode_player_list(payload: bytes) -> list[PlayerSnapshot]:
    r = WireReader(payload)
    n = r.read_u32()
    return [PlayerSnapshot.read_from(r) for _ in range(n)]


def decode_opt_player(payload: bytes) -> Optional[PlayerSnapshot]:
    r = WireReader(payload)
    tag = r.read_u8()
    if tag == 0:
        return None
    return PlayerSnapshot.read_from(r)


@dataclass(slots=True)
class ServerSnapshot:
    name: str
    address: str
    players: list[UUID]
    backend_connected: bool

    @classmethod
    def read_from(cls, r: WireReader) -> "ServerSnapshot":
        name = r.read_str()
        address = r.read_str()
        count = r.read_u32()
        players = [r.read_uuid() for _ in range(count)]
        backend_connected = r.read_bool()
        return cls(name, address, players, backend_connected)


def decode_server_list(payload: bytes) -> list[ServerSnapshot]:
    r = WireReader(payload)
    n = r.read_u32()
    return [ServerSnapshot.read_from(r) for _ in range(n)]


def decode_opt_server(payload: bytes) -> Optional[ServerSnapshot]:
    r = WireReader(payload)
    tag = r.read_u8()
    if tag == 0:
        return None
    return ServerSnapshot.read_from(r)


def decode_opt_ping(payload: bytes) -> Optional[ServerPingData]:
    r = WireReader(payload)
    tag = r.read_u8()
    if tag == 0:
        return None
    return ServerPingData.read_from(r)


@dataclass(slots=True)
class ProxyInfo:
    version: str
    motd: str
    show_max_players: int
    online_mode: bool
    player_count: int
    server_count: int
    bind_address: str

    @classmethod
    def decode(cls, payload: bytes) -> "ProxyInfo":
        r = WireReader(payload)
        return cls(
            r.read_str(),
            r.read_str(),
            r.read_i32(),
            r.read_bool(),
            r.read_u32(),
            r.read_u32(),
            r.read_str(),
        )


def decode_dispatch_event(payload: bytes) -> tuple[int, dict]:
    r = WireReader(payload)
    tag = r.read_u8()
    if tag == 1:
        return tag, {
            "remote_ip": r.read_str(),
            "remote_port": r.read_u16(),
            "username": r.read_str(),
            "protocol": r.read_i32(),
            "virtual_host": r.read_str(),
        }
    if tag == 2:
        return tag, {
            "remote_ip": r.read_str(),
            "remote_port": r.read_u16(),
            "virtual_host": r.read_str(),
            "protocol": r.read_i32(),
            "uuid": r.read_uuid(),
            "username": r.read_str(),
            "xuid": r.read_str(),
            "device_os": r.read_i32(),
            "device_model": r.read_str(),
            "client_version": r.read_str(),
            "online_mode": r.read_bool(),
            "is_admin": r.read_bool(),
            "default_server": r.read_opt_str(),
            "want_profile": r.read_bool(),
            "want_permissions": r.read_bool(),
            "want_login": r.read_bool(),
            "want_initial_server": r.read_bool(),
            "registered_permissions": r.read_str_list(),
            "locale": r.read_str(),
            "want_packs": r.read_bool(),
            "base_packs": read_pack_list(r),
        }
    if tag == 3:
        return tag, {
            "player": PlayerSnapshot.read_from(r),
            "target_server": r.read_str(),
            "is_initial": r.read_bool(),
            "want_packs": r.read_bool(),
            "base_packs": read_pack_list(r),
        }
    if tag == 4:
        return tag, {
            "player_uuid": r.read_uuid(),
            "player_name": r.read_str(),
            "server": r.read_str(),
            "reason": r.read_str(),
            "during_connect": r.read_bool(),
            "fallback_server": r.read_opt_str(),
        }
    if tag == 5:
        return tag, {
            "source_kind": r.read_u8(),
            "player_uuid": r.read_opt_uuid(),
            "player_name": r.read_str(),
            "command_line": r.read_str(),
            "is_proxy_command": r.read_bool(),
        }
    if tag == 6:
        return tag, {
            "player_uuid": r.read_uuid(),
            "player_name": r.read_str(),
            "host": r.read_str(),
            "port": r.read_u16(),
        }
    if tag == 7:
        return tag, {
            "player_uuid": r.read_uuid(),
            "player_name": r.read_str(),
            "message": r.read_str(),
        }
    if tag == 8:
        return tag, {
            "player": PlayerSnapshot.read_from(r),
            "target_server": r.read_str(),
            "previous_server": r.read_opt_str(),
            "reasons": r.read_u8(),
            "can_stay": r.read_bool(),
            "default_reconnect": r.read_bool(),
        }
    raise WireError(f"unknown dispatch event tag {tag}")


def encode_pre_login_decision(action: int, reason: str = "") -> bytes:
    w = WireWriter()
    w.write_u8(1)
    w.write_u8(action)
    w.write_str(reason)
    return w.to_bytes()


def encode_post_auth_decision(
    allowed: bool,
    deny_reason: str,
    modified_name: Optional[str],
    permissions: list[tuple[str, int]],
    initial_server: Optional[str],
    packs: Optional[list[PackEntryData]] = None,
) -> bytes:
    w = WireWriter()
    w.write_u8(2)
    w.write_bool(allowed)
    w.write_str(deny_reason)
    w.write_opt_str(modified_name)
    w.write_u32(len(permissions))
    for node, val in permissions:
        w.write_str(node)
        w.write_i8(val)
    w.write_opt_str(initial_server)
    write_opt_pack_list(w, packs)
    return w.to_bytes()


def encode_server_pre_connect_decision(
    allowed: bool,
    target_server: str = "",
    packs: Optional[list[PackEntryData]] = None,
) -> bytes:
    w = WireWriter()
    w.write_u8(3)
    w.write_bool(allowed)
    w.write_str(target_server)
    write_opt_pack_list(w, packs)
    return w.to_bytes()


def encode_kicked_decision(action: int, target_server: str = "", message: str = "") -> bytes:
    w = WireWriter()
    w.write_u8(4)
    w.write_u8(action)
    w.write_str(target_server)
    w.write_str(message)
    return w.to_bytes()


def encode_command_execute_decision(action: int, command_line: str = "") -> bytes:
    w = WireWriter()
    w.write_u8(5)
    w.write_u8(action)
    w.write_str(command_line)
    return w.to_bytes()


def encode_player_transfer_decision(
    action: int, target_server: str = "", host: str = "", port: int = 0
) -> bytes:
    w = WireWriter()
    w.write_u8(6)
    w.write_u8(action)
    w.write_str(target_server)
    w.write_str(host)
    w.write_u16(port)
    return w.to_bytes()


def encode_player_chat_decision(allowed: bool, message: str = "") -> bytes:
    w = WireWriter()
    w.write_u8(7)
    w.write_bool(allowed)
    w.write_str(message)
    return w.to_bytes()


def encode_switch_incompatible_decision(
    reconnect: bool, message: Optional[str] = None
) -> bytes:
    w = WireWriter()
    w.write_u8(8)
    w.write_bool(reconnect)
    w.write_opt_str(message)
    return w.to_bytes()


def decode_notify_event(payload: bytes) -> tuple[int, dict]:
    r = WireReader(payload)
    tag = r.read_u8()
    if tag in (1, 2):
        return tag, {}
    if tag in (3, 4):
        return tag, {"address": r.read_str(), "protocol": r.read_str()}
    if tag in (5, 6):
        return tag, {"name": r.read_str(), "address": r.read_str()}
    if tag == 7:
        return tag, {
            "remote_ip": r.read_str(),
            "remote_port": r.read_u16(),
            "virtual_host": r.read_str(),
            "protocol": r.read_i32(),
        }
    if tag == 8:
        return tag, {"player": PlayerSnapshot.read_from(r)}
    if tag == 9:
        return tag, {
            "uuid": r.read_uuid(),
            "username": r.read_str(),
            "login_status": r.read_u8(),
        }
    if tag in (10, 11):
        return tag, {
            "uuid": r.read_uuid(),
            "username": r.read_str(),
            "server": r.read_str(),
            "previous_server": r.read_opt_str(),
        }
    if tag == 12:
        return tag, {
            "uuid": r.read_uuid(),
            "username": r.read_str(),
            "view_distance": r.read_i32(),
            "locale": r.read_str(),
        }
    raise WireError(f"unknown notify event tag {tag}")


def decode_dispatch_ping(payload: bytes) -> dict:
    r = WireReader(payload)
    return {
        "remote_ip": r.read_str(),
        "remote_port": r.read_u16(),
        "virtual_host": r.read_str(),
        "ping": ServerPingData.read_from(r),
    }


def decode_dispatch_command(payload: bytes) -> dict:
    r = WireReader(payload)
    return {
        "source_kind": r.read_u8(),
        "player_uuid": r.read_opt_uuid(),
        "player_name": r.read_str(),
        "is_admin": r.read_bool(),
        "alias": r.read_str(),
        "arguments": r.read_str(),
    }


def encode_command_decision(handled: bool, output_lines: list[str]) -> bytes:
    w = WireWriter()
    w.write_bool(handled)
    w.write_str_list(output_lines)
    return w.to_bytes()


def decode_dispatch_plugin_message(payload: bytes) -> dict:
    r = WireReader(payload)
    return {
        "source_server": r.read_str(),
        "player_uuid": r.read_opt_uuid(),
        "channel": r.read_str(),
        "payload": r.read_bytes(),
    }


def encode_plugin_message_decision(handled: bool) -> bytes:
    w = WireWriter()
    w.write_bool(handled)
    return w.to_bytes()
