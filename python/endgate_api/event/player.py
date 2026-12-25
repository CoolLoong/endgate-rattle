from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ..text import TextComponent, coerce_text
from . import EventResult, ResultedEvent

if TYPE_CHECKING:
    from ..proxy import Player, RegisteredServer


@dataclass(slots=True)
class PlayerChooseInitialServerEvent:
    player: Player
    initial_server: RegisteredServer | None = None


@dataclass(frozen=True, slots=True)
class ServerResult(EventResult):
    allowed_flag: bool
    server: RegisteredServer | None = None

    @property
    def is_allowed(self) -> bool:
        return self.allowed_flag

    @classmethod
    def allowed(cls, server: RegisteredServer) -> ServerResult:
        return cls(True, server)

    @classmethod
    def denied(cls) -> ServerResult:
        return cls(False, None)


@dataclass(slots=True)
class ServerPreConnectEvent(ResultedEvent[ServerResult]):
    player: Player
    original_server: RegisteredServer
    previous_server: RegisteredServer | None
    result: ServerResult


@dataclass(slots=True)
class ServerConnectedEvent:
    player: Player
    server: RegisteredServer
    previous_server: RegisteredServer | None = None


@dataclass(slots=True)
class ServerPostConnectEvent:
    player: Player
    previous_server: RegisteredServer | None = None


@dataclass(frozen=True, slots=True)
class ServerKickResult(EventResult):
    action: int
    server: RegisteredServer | None = None
    message: str = ""

    @property
    def is_allowed(self) -> bool:
        return self.action != 0

    @classmethod
    def disconnect_player(cls, reason: TextComponent | str) -> ServerKickResult:
        return cls(0, None, coerce_text(reason))

    @classmethod
    def redirect_player(
        cls, server: RegisteredServer, message: TextComponent | str = ""
    ) -> ServerKickResult:
        return cls(1, server, coerce_text(message))

    @classmethod
    def notify(cls, message: TextComponent | str) -> ServerKickResult:
        return cls(2, None, coerce_text(message))


@dataclass(slots=True)
class KickedFromServerEvent(ResultedEvent[ServerKickResult]):
    player: Player
    server: RegisteredServer
    server_kick_reason: str
    kicked_during_server_connect: bool
    result: ServerKickResult


@dataclass(slots=True)
class PlayerSettingsChangedEvent:
    player: Player
    view_distance: int
    locale: str = ""


@dataclass(frozen=True, slots=True)
class TransferResult(EventResult):
    action: int
    server: RegisteredServer | None = None

    @property
    def is_allowed(self) -> bool:
        return self.action != 1

    @classmethod
    def allow_external(cls) -> TransferResult:
        return cls(0, None)

    @classmethod
    def deny(cls) -> TransferResult:
        return cls(1, None)

    @classmethod
    def redirect_internal(cls, server: RegisteredServer) -> TransferResult:
        return cls(2, server)


@dataclass(slots=True)
class PlayerTransferEvent(ResultedEvent[TransferResult]):
    player: Player
    host: str
    port: int
    result: TransferResult = field(default_factory=TransferResult.allow_external)


@dataclass(frozen=True, slots=True)
class ChatResult(EventResult):
    allowed_flag: bool
    message: str | None = None

    @property
    def is_allowed(self) -> bool:
        return self.allowed_flag

    @classmethod
    def allowed(cls) -> ChatResult:
        return cls(True, None)

    @classmethod
    def message_result(cls, message: str) -> ChatResult:
        return cls(True, message)

    @classmethod
    def denied(cls) -> ChatResult:
        return cls(False, None)


@dataclass(slots=True)
class PlayerChatEvent(ResultedEvent[ChatResult]):
    player: Player
    message: str
    result: ChatResult = field(default_factory=ChatResult.allowed)
