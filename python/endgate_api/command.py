from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import IntEnum
import inspect
from typing import Awaitable, Callable

from .permission import PermissionSubject, Tristate
from .text import TextComponent, coerce_text


class ArgType(IntEnum):
    STRING = 0
    INT = 1
    FLOAT = 2
    TARGET = 3
    RAW_TEXT = 4
    ENUM = 5


@dataclass(slots=True)
class CommandArg:
    name: str
    kind: ArgType = ArgType.STRING
    optional: bool = False
    enum_values: list[str] = field(default_factory=list)


@dataclass(slots=True)
class CommandOverloadSpec:
    params: list[CommandArg] = field(default_factory=list)


@dataclass(slots=True)
class CommandMeta:
    name: str
    aliases: tuple[str, ...] = ()
    plugin: object | None = None
    description: str = ""
    permission: str | None = None
    overloads: tuple[CommandOverloadSpec, ...] = ()


class CommandMetaBuilder:
    def __init__(self, name: str) -> None:
        self._name = name.strip().lower()
        self._aliases: list[str] = []
        self._plugin: object | None = None
        self._description = ""
        self._permission: str | None = None
        self._overloads: list[CommandOverloadSpec] = []

    def aliases(self, *aliases: str) -> CommandMetaBuilder:
        for alias in aliases:
            a = alias.strip().lower()
            if a and a != self._name and a not in self._aliases:
                self._aliases.append(a)
        return self

    def plugin(self, plugin: object) -> CommandMetaBuilder:
        self._plugin = plugin
        return self

    def description(self, text: str) -> CommandMetaBuilder:
        self._description = text
        return self

    def permission(self, node: str | None) -> CommandMetaBuilder:
        self._permission = node
        return self

    def overload(self, *params: CommandArg) -> CommandMetaBuilder:
        self._overloads.append(CommandOverloadSpec(list(params)))
        return self

    def build(self) -> CommandMeta:
        return CommandMeta(
            name=self._name,
            aliases=tuple(self._aliases),
            plugin=self._plugin,
            description=self._description,
            permission=self._permission,
            overloads=tuple(self._overloads),
        )


class CommandSource(PermissionSubject, ABC):
    @abstractmethod
    async def send_message(self, message: TextComponent | str) -> None:
        raise NotImplementedError


class ConsoleCommandSource(CommandSource):
    def __init__(self, sink: list[str] | None = None) -> None:
        self._sink = sink if sink is not None else []

    @property
    def output_lines(self) -> list[str]:
        return list(self._sink)

    def get_permission_value(self, permission: str) -> Tristate:
        return Tristate.TRUE

    async def send_message(self, message: TextComponent | str) -> None:
        self._sink.append(coerce_text(message))


@dataclass(slots=True)
class SimpleCommandInvocation:
    source: CommandSource
    alias: str
    arguments: tuple[str, ...]


@dataclass(slots=True)
class RawCommandInvocation:
    source: CommandSource
    alias: str
    arguments: str


class Command(ABC):
    def has_permission(self, invocation: object) -> bool:
        return True


class SimpleCommand(Command, ABC):
    @abstractmethod
    def execute(self, invocation: SimpleCommandInvocation) -> Awaitable[None] | None:
        raise NotImplementedError

    def suggest(self, invocation: SimpleCommandInvocation) -> list[str]:
        return []


class RawCommand(Command, ABC):
    @abstractmethod
    def execute(self, invocation: RawCommandInvocation) -> Awaitable[None] | None:
        raise NotImplementedError

    def suggest(self, invocation: RawCommandInvocation) -> list[str]:
        return []


class BrigadierCommand(Command):
    def __init__(
        self,
        name: str,
        handler: Callable[[SimpleCommandInvocation], Awaitable[None] | None],
        overloads: list[CommandOverloadSpec] | None = None,
        permission: str | None = None,
        description: str = "",
    ) -> None:
        self.name = name
        self._handler = handler
        self.overloads = list(overloads or [])
        self.permission = permission
        self.description = description

    def has_permission(self, invocation: object) -> bool:
        if self.permission is None:
            return True
        source = getattr(invocation, "source", None)
        if isinstance(source, CommandSource):
            return source.has_permission(self.permission)
        return True

    def execute(self, invocation: SimpleCommandInvocation) -> Awaitable[None] | None:
        return self._handler(invocation)


class CommandBuilder:
    def __init__(self, name: str) -> None:
        self._name = name.strip().lower()
        self._overloads: list[CommandOverloadSpec] = []
        self._current_params: list[CommandArg] = []
        self._permission: str | None = None
        self._description = ""
        self._handler: Callable[[SimpleCommandInvocation], Awaitable[None] | None] | None = None

    def description(self, text: str) -> CommandBuilder:
        self._description = text
        return self

    def requires_permission(self, permission: str) -> CommandBuilder:
        self._permission = permission
        return self

    def arg(
        self,
        name: str,
        kind: ArgType = ArgType.STRING,
        *,
        optional: bool = False,
        enum_values: list[str] | None = None,
    ) -> CommandBuilder:
        self._current_params.append(
            CommandArg(
                name=name,
                kind=kind,
                optional=optional,
                enum_values=list(enum_values or []),
            )
        )
        return self

    def next_overload(self) -> CommandBuilder:
        self._overloads.append(CommandOverloadSpec(list(self._current_params)))
        self._current_params.clear()
        return self

    def executes(
        self, handler: Callable[[SimpleCommandInvocation], Awaitable[None] | None]
    ) -> CommandBuilder:
        self._handler = handler
        return self

    def build(self) -> BrigadierCommand:
        if self._handler is None:
            raise ValueError("command builder requires an executes() handler")
        overloads = list(self._overloads)
        if self._current_params:
            overloads.append(CommandOverloadSpec(list(self._current_params)))
        return BrigadierCommand(
            name=self._name,
            handler=self._handler,
            overloads=overloads,
            permission=self._permission,
            description=self._description,
        )


@dataclass(slots=True)
class RegisteredCommand:
    meta: CommandMeta
    command: Command


class CommandManager:
    def __init__(
        self,
        on_register: Callable[[RegisteredCommand], Awaitable[None]] | None = None,
        on_unregister: Callable[[str], Awaitable[None]] | None = None,
        on_execute_remote: Callable[[CommandSource, str], Awaitable[bool]] | None = None,
    ) -> None:
        self._by_alias: dict[str, RegisteredCommand] = {}
        self._by_name: dict[str, RegisteredCommand] = {}
        self._on_register = on_register
        self._on_unregister = on_unregister
        self._on_execute_remote = on_execute_remote

    def meta_builder(self, alias: str) -> CommandMetaBuilder:
        return CommandMetaBuilder(alias)

    async def register(self, meta: CommandMeta | str, command: Command) -> None:
        if isinstance(meta, str):
            meta = CommandMeta(name=meta.strip().lower())
        if isinstance(command, BrigadierCommand):
            overloads = meta.overloads or tuple(command.overloads)
            permission = meta.permission if meta.permission is not None else command.permission
            description = meta.description or command.description
            meta = CommandMeta(
                name=meta.name or command.name,
                aliases=meta.aliases,
                plugin=meta.plugin,
                description=description,
                permission=permission,
                overloads=overloads,
            )
        reg = RegisteredCommand(meta=meta, command=command)
        self._by_name[meta.name] = reg
        self._by_alias[meta.name] = reg
        for alias in meta.aliases:
            self._by_alias[alias.lower()] = reg
        if self._on_register is not None:
            await self._on_register(reg)

    async def unregister(self, alias: str) -> None:
        key = alias.strip().lower()
        reg = self._by_alias.get(key)
        if reg is not None:
            self._by_name.pop(reg.meta.name, None)
            self._by_alias.pop(reg.meta.name, None)
            for a in reg.meta.aliases:
                self._by_alias.pop(a.lower(), None)
        if self._on_unregister is not None:
            await self._on_unregister(key)

    def has_command(self, alias: str) -> bool:
        return alias.strip().lower() in self._by_alias

    def get_aliases(self) -> frozenset[str]:
        return frozenset(self._by_alias.keys())

    def registered_commands(self) -> list[RegisteredCommand]:
        return list(self._by_name.values())

    async def execute_async(self, source: CommandSource, cmd_line: str) -> bool:
        if self._on_execute_remote is not None:
            return await self._on_execute_remote(source, cmd_line)
        parts = cmd_line.strip().split(None, 1)
        if not parts:
            return False
        alias = parts[0]
        raw_args = parts[1] if len(parts) > 1 else ""
        return await self.dispatch_local(source, alias, raw_args)

    async def dispatch_local(self, source: CommandSource, alias: str, raw_args: str) -> bool:
        reg = self._by_alias.get(alias.lower())
        if reg is None:
            return False
        cmd = reg.command
        if isinstance(cmd, RawCommand):
            inv: object = RawCommandInvocation(source=source, alias=alias, arguments=raw_args)
            if not cmd.has_permission(inv):
                return False
            res = cmd.execute(inv)
        else:
            args = tuple(raw_args.split()) if raw_args.strip() else ()
            inv = SimpleCommandInvocation(source=source, alias=alias, arguments=args)
            if reg.meta.permission and not source.has_permission(reg.meta.permission):
                return False
            if not cmd.has_permission(inv):
                return False
            res = cmd.execute(inv)
        if inspect.isawaitable(res):
            await res
        return True
