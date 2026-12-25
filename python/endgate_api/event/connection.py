from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import TYPE_CHECKING
from uuid import UUID

from ..messaging import ChannelIdentifier
from ..text import TextComponent, coerce_text
from . import ComponentResult, EventResult, ResultedEvent

if TYPE_CHECKING:
    from ..proxy import InboundConnection, Player


@dataclass(slots=True)
class ConnectionHandshakeEvent:
    connection: InboundConnection


@dataclass(frozen=True, slots=True)
class PreLoginComponentResult(EventResult):
    action: int
    reason: str = ""

    @property
    def is_allowed(self) -> bool:
        return self.action != 1

    @classmethod
    def allowed(cls) -> PreLoginComponentResult:
        return cls(0, "")

    @classmethod
    def denied(cls, reason: TextComponent | str) -> PreLoginComponentResult:
        return cls(1, coerce_text(reason))

    @classmethod
    def force_online_mode(cls) -> PreLoginComponentResult:
        return cls(2, "")

    @classmethod
    def force_offline_mode(cls) -> PreLoginComponentResult:
        return cls(3, "")


@dataclass(slots=True)
class PreLoginEvent(ResultedEvent[PreLoginComponentResult]):
    connection: InboundConnection
    username: str
    result: PreLoginComponentResult = field(default_factory=PreLoginComponentResult.allowed)


@dataclass(slots=True)
class GameProfile:
    id: UUID
    name: str
    xuid: str = ""

    def with_name(self, name: str) -> GameProfile:
        return GameProfile(id=self.id, name=name, xuid=self.xuid)


@dataclass(slots=True)
class GameProfileRequestEvent:
    connection: InboundConnection
    username: str
    original_profile: GameProfile
    online_mode: bool
    game_profile: GameProfile | None = None

    @property
    def effective_profile(self) -> GameProfile:
        return self.game_profile if self.game_profile is not None else self.original_profile


@dataclass(slots=True)
class LoginEvent(ResultedEvent[ComponentResult]):
    player: Player
    result: ComponentResult = field(default_factory=ComponentResult.allow)


@dataclass(slots=True)
class PostLoginEvent:
    player: Player


class LoginStatus(IntEnum):
    SUCCESSFUL_LOGIN = 0
    CONFLICTING_LOGIN = 1
    CANCELLED_BY_USER = 2
    CANCELLED_BY_PROXY = 3
    CANCELLED_BY_USER_BEFORE_COMPLETE = 4
    PRE_SERVER_JOIN = 5


@dataclass(slots=True)
class DisconnectEvent:
    player: Player
    login_status: LoginStatus


@dataclass(frozen=True, slots=True)
class ForwardResult(EventResult):
    handled: bool

    @property
    def is_allowed(self) -> bool:
        return not self.handled

    @classmethod
    def forward(cls) -> ForwardResult:
        return cls(False)

    @classmethod
    def handled_result(cls) -> ForwardResult:
        return cls(True)


@dataclass(slots=True)
class PluginMessageEvent(ResultedEvent[ForwardResult]):
    source: object
    target: object
    identifier: ChannelIdentifier
    data: bytes
    result: ForwardResult = field(default_factory=ForwardResult.forward)
