from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from . import EventResult, ResultedEvent

if TYPE_CHECKING:
    from ..command import CommandSource


@dataclass(frozen=True, slots=True)
class CommandResult(EventResult):
    action: int
    command_line: str = ""

    @property
    def is_allowed(self) -> bool:
        return self.action != 1

    @classmethod
    def allowed(cls) -> CommandResult:
        return cls(0, "")

    @classmethod
    def denied(cls) -> CommandResult:
        return cls(1, "")

    @classmethod
    def command(cls, new_command: str) -> CommandResult:
        return cls(2, new_command)

    @classmethod
    def forward_to_server(cls) -> CommandResult:
        return cls(3, "")


@dataclass(slots=True)
class CommandExecuteEvent(ResultedEvent[CommandResult]):
    command_source: CommandSource
    command: str
    is_proxy_command: bool = False
    result: CommandResult = field(default_factory=CommandResult.allowed)
