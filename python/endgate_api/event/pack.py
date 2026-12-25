from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntFlag
from typing import TYPE_CHECKING

from ..pack import ResourcePack
from ..text import TextComponent, coerce_text
from . import EventResult, ResultedEvent

if TYPE_CHECKING:
    from ..proxy import Player, RegisteredServer


@dataclass(slots=True)
class PlayerResourcePacksEvent:
    player: Player
    server: RegisteredServer
    packs: list[ResourcePack]


class IncompatibleReason(IntFlag):
    RESOURCE_PACKS = 1
    EXPERIMENTS = 2
    BLOCKS = 4
    BLOCK_BREAKING = 8
    REGISTRIES = 16


@dataclass(frozen=True, slots=True)
class SwitchIncompatibleResult(EventResult):
    reconnect_flag: bool
    message: str | None = None

    @property
    def is_allowed(self) -> bool:
        return self.reconnect_flag

    @classmethod
    def deny(cls, message: TextComponent | str | None = None) -> SwitchIncompatibleResult:
        return cls(False, None if message is None else coerce_text(message))

    @classmethod
    def reconnect(cls) -> SwitchIncompatibleResult:
        return cls(True, None)


@dataclass(slots=True)
class ServerSwitchIncompatibleEvent(ResultedEvent[SwitchIncompatibleResult]):
    player: Player
    server: RegisteredServer
    previous_server: RegisteredServer | None
    reasons: IncompatibleReason
    can_stay: bool
    result: SwitchIncompatibleResult = field(default_factory=SwitchIncompatibleResult.deny)
