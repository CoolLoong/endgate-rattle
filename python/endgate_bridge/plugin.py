from __future__ import annotations

from typing import Any

from .bridge import EndgateBridge, MessageHandler

try:
    from endstone.event import EventPriority, PacketReceiveEvent, PlayerJoinEvent, event_handler
    from endstone.plugin import Plugin as _EndstonePluginBase
except ImportError:
    class _EndstonePluginBase:
        def __init__(self) -> None:
            self.server: Any = None
            self.logger: Any = None

        def register_events(self, listener: Any) -> None:
            pass

    class EventPriority:
        HIGHEST = 4

    class PacketReceiveEvent:
        pass

    class PlayerJoinEvent:
        pass

    def event_handler(*_args: Any, **_kwargs: Any):
        def _dec(fn: Any) -> Any:
            return fn

        return _dec


class EndgateBridgePlugin(_EndstonePluginBase):
    api_version = "0.10"
    name = "endgate_bridge"
    version = "0.0.1"
    description = "Endgate player-channel plugin messaging bridge for Endstone"

    def __init__(self) -> None:
        super().__init__()
        self._bridge = EndgateBridge()

    @property
    def bridge(self) -> EndgateBridge:
        return self._bridge

    def on_enable(self) -> None:
        self._bridge = EndgateBridge(self.server)
        self.register_events(self)

    def on_disable(self) -> None:
        self._bridge = EndgateBridge()

    @event_handler(priority=EventPriority.HIGHEST)
    def on_player_join(self, event: PlayerJoinEvent) -> None:
        player = getattr(event, "player", None)
        if player is not None:
            self._bridge.announce_player(player)

    @event_handler(priority=EventPriority.HIGHEST)
    def on_packet_receive(self, event: PacketReceiveEvent) -> None:
        self._bridge.handle_packet_receive(event)

    def register_channel(self, channel: str, callback: MessageHandler) -> None:
        self._bridge.register_channel(channel, callback)

    def unregister_channel(
        self, channel: str, callback: MessageHandler | None = None
    ) -> None:
        self._bridge.unregister_channel(channel, callback)

    def send_plugin_message(self, player: Any, channel: str, data: bytes) -> None:
        self._bridge.send_plugin_message(player, channel, data)

    def send_server_plugin_message(self, channel: str, data: bytes) -> bool:
        return self._bridge.send_server_plugin_message(channel, data)
