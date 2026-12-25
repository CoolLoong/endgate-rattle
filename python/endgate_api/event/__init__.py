from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
import inspect
import logging
from typing import Any, Awaitable, Callable, Generic, TypeVar, get_type_hints

_logger = logging.getLogger("endgate.event")

TEvent = TypeVar("TEvent")
TResult = TypeVar("TResult")


class PostOrder(IntEnum):
    FIRST = 0
    EARLY = 1
    NORMAL = 2
    LATE = 3
    LAST = 4


class EventResult:
    @property
    def is_allowed(self) -> bool:
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class GenericResult(EventResult):
    allowed: bool

    @property
    def is_allowed(self) -> bool:
        return self.allowed

    @classmethod
    def allow(cls) -> GenericResult:
        return cls(True)

    @classmethod
    def deny(cls) -> GenericResult:
        return cls(False)


@dataclass(frozen=True, slots=True)
class ComponentResult(EventResult):
    allowed: bool
    reason: str = ""

    @property
    def is_allowed(self) -> bool:
        return self.allowed

    @classmethod
    def allow(cls) -> ComponentResult:
        return cls(True, "")

    @classmethod
    def deny(cls, reason: object) -> ComponentResult:
        from ..text import coerce_text

        return cls(False, coerce_text(reason))


class ResultedEvent(Generic[TResult]):
    result: TResult


def subscribe(order: PostOrder = PostOrder.NORMAL, event_type: type | None = None):
    def _decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        setattr(fn, "__endgate_subscribe__", (order, event_type))
        return fn

    return _decorator


@dataclass(slots=True)
class _RegisteredListener:
    plugin: object
    event_type: type
    order: PostOrder
    callback: Callable[[Any], Any]
    owner: object


class EventManager:
    def __init__(
        self,
        on_subscriptions_changed: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._listeners: dict[type, list[_RegisteredListener]] = {}
        self._on_changed = on_subscriptions_changed

    def _resolve_event_type(
        self, fn: Callable[..., Any], explicit: type | None
    ) -> type | None:
        if explicit is not None:
            return explicit
        try:
            hints = get_type_hints(fn)
        except Exception:
            hints = getattr(fn, "__annotations__", {})
        sig = inspect.signature(fn)
        params = [
            p
            for p in sig.parameters.values()
            if p.name != "self"
            and p.kind
            in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        if not params:
            return None
        ann = hints.get(params[0].name)
        return ann if isinstance(ann, type) else None

    def register(self, plugin: object, listener: object) -> None:
        added = False
        for attr_name in dir(listener):
            if attr_name.startswith("__"):
                continue
            attr = getattr(listener, attr_name, None)
            meta = getattr(attr, "__endgate_subscribe__", None)
            if meta is None:
                continue
            order, explicit_type = meta
            ev_type = self._resolve_event_type(attr, explicit_type)
            if ev_type is None:
                raise TypeError(
                    f"@subscribe handler {attr!r} must annotate its event parameter or pass event_type="
                )
            bucket = self._listeners.setdefault(ev_type, [])
            bucket.append(
                _RegisteredListener(
                    plugin=plugin,
                    event_type=ev_type,
                    order=order,
                    callback=attr,
                    owner=listener,
                )
            )
            bucket.sort(key=lambda item: int(item.order))
            added = True
        if added and self._on_changed is not None:
            import asyncio

            try:
                loop = asyncio.get_running_loop()
                loop.create_task(self._on_changed())
            except RuntimeError:
                pass

    def register_handler(
        self,
        plugin: object,
        event_type: type[TEvent],
        handler: Callable[[TEvent], Any],
        order: PostOrder = PostOrder.NORMAL,
    ) -> None:
        bucket = self._listeners.setdefault(event_type, [])
        bucket.append(
            _RegisteredListener(
                plugin=plugin,
                event_type=event_type,
                order=order,
                callback=handler,
                owner=handler,
            )
        )
        bucket.sort(key=lambda item: int(item.order))

    def unregister_listener(self, plugin: object, listener: object) -> None:
        for ev_type, bucket in list(self._listeners.items()):
            self._listeners[ev_type] = [
                item for item in bucket if not (item.plugin is plugin and item.owner is listener)
            ]
            if not self._listeners[ev_type]:
                del self._listeners[ev_type]

    def unregister_listeners(self, plugin: object) -> None:
        for ev_type, bucket in list(self._listeners.items()):
            self._listeners[ev_type] = [item for item in bucket if item.plugin is not plugin]
            if not self._listeners[ev_type]:
                del self._listeners[ev_type]

    def subscriptions(self) -> list[tuple[type, PostOrder]]:
        out: list[tuple[type, PostOrder]] = []
        for ev_type, bucket in self._listeners.items():
            if bucket:
                out.append((ev_type, bucket[0].order))
        return out

    async def fire(self, event: TEvent) -> TEvent:
        bucket = list(self._listeners.get(type(event), ()))
        for item in bucket:
            try:
                res = item.callback(event)
                if inspect.isawaitable(res):
                    await res
            except Exception:
                _logger.exception(
                    "unhandled exception in event listener %r for %s",
                    item.callback,
                    type(event).__name__,
                )
        return event

    def fire_and_forget(self, event: TEvent) -> None:
        import asyncio

        asyncio.create_task(self.fire(event))


from .command import CommandExecuteEvent, CommandResult
from .connection import (
    ConnectionHandshakeEvent,
    DisconnectEvent,
    ForwardResult,
    GameProfile,
    GameProfileRequestEvent,
    LoginEvent,
    LoginStatus,
    PluginMessageEvent,
    PostLoginEvent,
    PreLoginComponentResult,
    PreLoginEvent,
)
from .pack import (
    IncompatibleReason,
    PlayerResourcePacksEvent,
    ServerSwitchIncompatibleEvent,
    SwitchIncompatibleResult,
)
from .permission import PermissionsSetupEvent
from .player import (
    ChatResult,
    KickedFromServerEvent,
    PlayerChatEvent,
    PlayerChooseInitialServerEvent,
    PlayerSettingsChangedEvent,
    PlayerTransferEvent,
    ServerConnectedEvent,
    ServerKickResult,
    ServerPostConnectEvent,
    ServerPreConnectEvent,
    ServerResult,
    TransferResult,
)
from .proxy import (
    ListenerBoundEvent,
    ListenerCloseEvent,
    ProxyInitializeEvent,
    ProxyPingEvent,
    ProxyReloadEvent,
    ProxyShutdownEvent,
    ServerRegisteredEvent,
    ServerUnregisteredEvent,
)

__all__ = [
    "ChatResult",
    "CommandExecuteEvent",
    "CommandResult",
    "ComponentResult",
    "ConnectionHandshakeEvent",
    "DisconnectEvent",
    "EventManager",
    "EventResult",
    "ForwardResult",
    "GameProfile",
    "GameProfileRequestEvent",
    "GenericResult",
    "IncompatibleReason",
    "KickedFromServerEvent",
    "ListenerBoundEvent",
    "ListenerCloseEvent",
    "LoginEvent",
    "LoginStatus",
    "PermissionsSetupEvent",
    "PlayerChatEvent",
    "PlayerChooseInitialServerEvent",
    "PlayerResourcePacksEvent",
    "PlayerSettingsChangedEvent",
    "PlayerTransferEvent",
    "PluginMessageEvent",
    "PostLoginEvent",
    "PostOrder",
    "PreLoginComponentResult",
    "PreLoginEvent",
    "ProxyInitializeEvent",
    "ProxyPingEvent",
    "ProxyReloadEvent",
    "ProxyShutdownEvent",
    "ResultedEvent",
    "ServerConnectedEvent",
    "ServerKickResult",
    "ServerPostConnectEvent",
    "ServerPreConnectEvent",
    "ServerRegisteredEvent",
    "ServerResult",
    "ServerSwitchIncompatibleEvent",
    "ServerUnregisteredEvent",
    "SwitchIncompatibleResult",
    "TransferResult",
    "subscribe",
]
