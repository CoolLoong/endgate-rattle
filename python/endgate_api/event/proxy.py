from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..proxy import InboundConnection, RegisteredServer, ServerPing


@dataclass(slots=True)
class ProxyInitializeEvent:
    pass


@dataclass(slots=True)
class ProxyShutdownEvent:
    pass


@dataclass(slots=True)
class ProxyReloadEvent:
    pass


@dataclass(slots=True)
class ListenerBoundEvent:
    address: str
    listener_type: str = "nethernet"


@dataclass(slots=True)
class ListenerCloseEvent:
    address: str
    listener_type: str = "nethernet"


@dataclass(slots=True)
class ServerRegisteredEvent:
    registered_server: RegisteredServer


@dataclass(slots=True)
class ServerUnregisteredEvent:
    unregistered_server: RegisteredServer


@dataclass(slots=True)
class ProxyPingEvent:
    connection: InboundConnection
    ping: ServerPing
