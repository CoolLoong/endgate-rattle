from __future__ import annotations

from dataclasses import dataclass
from typing import Awaitable, Callable


class ChannelIdentifier:
    @property
    def id(self) -> str:
        raise NotImplementedError

    def __str__(self) -> str:
        return self.id

    def __hash__(self) -> int:
        return hash(self.id)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, ChannelIdentifier):
            return self.id == other.id
        if isinstance(other, str):
            return self.id == other
        return False


@dataclass(frozen=True, slots=True)
class MinecraftChannelIdentifier(ChannelIdentifier):
    namespace: str
    name: str

    @classmethod
    def create(cls, namespace: str, name: str) -> MinecraftChannelIdentifier:
        ns = namespace.strip().lower()
        nm = name.strip().lower()
        if not ns or not nm:
            raise ValueError("channel namespace and name must be non-empty")
        return cls(ns, nm)

    @classmethod
    def from_str(cls, raw: str) -> MinecraftChannelIdentifier:
        if ":" not in raw:
            return cls.create("minecraft", raw)
        ns, nm = raw.split(":", 1)
        return cls.create(ns, nm)

    @property
    def id(self) -> str:
        return f"{self.namespace}:{self.name}"


@dataclass(frozen=True, slots=True)
class LegacyChannelIdentifier(ChannelIdentifier):
    name: str

    @property
    def id(self) -> str:
        return self.name


def channel_id_str(identifier: ChannelIdentifier | str) -> str:
    if isinstance(identifier, ChannelIdentifier):
        return identifier.id
    return str(identifier)


class ChannelRegistrar:
    def __init__(
        self,
        on_register: Callable[[list[str]], Awaitable[None]] | None = None,
        on_unregister: Callable[[list[str]], Awaitable[None]] | None = None,
    ) -> None:
        self._channels: set[str] = set()
        self._on_register = on_register
        self._on_unregister = on_unregister

    @property
    def registered_channels(self) -> frozenset[str]:
        return frozenset(self._channels)

    async def register(self, *identifiers: ChannelIdentifier | str) -> None:
        names = [channel_id_str(i) for i in identifiers]
        if not names:
            return
        self._channels.update(names)
        if self._on_register is not None:
            await self._on_register(names)

    async def unregister(self, *identifiers: ChannelIdentifier | str) -> None:
        names = [channel_id_str(i) for i in identifiers]
        if not names:
            return
        for n in names:
            self._channels.discard(n)
        if self._on_unregister is not None:
            await self._on_unregister(names)
