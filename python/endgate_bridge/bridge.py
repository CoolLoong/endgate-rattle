from __future__ import annotations

from typing import Any, Callable

PLUGIN_MESSAGE_PACKET_ID = 1023
PLUGIN_REGISTER_CHANNEL = "endgate:register"
MAX_PLUGIN_CHANNEL_LEN = 256
MAX_PLUGIN_DATA_LEN = 2 * 1024 * 1024

MessageHandler = Callable[[Any, str, bytes], None]


def _encode_uvarint32(value: int) -> bytes:
    if value < 0 or value > 0xFFFFFFFF:
        raise ValueError(f"uvarint32 out of range: {value}")
    out = bytearray()
    while True:
        b = value & 0x7F
        value >>= 7
        if value:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _decode_uvarint32(buf: bytes, offset: int = 0) -> tuple[int, int]:
    val = 0
    shift = 0
    pos = offset
    for _ in range(5):
        if pos >= len(buf):
            raise ValueError("unexpected end while reading uvarint32")
        b = buf[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if b < 0x80:
            if val > 0xFFFFFFFF:
                raise ValueError("uvarint32 overflow")
            return val, pos
        shift += 7
    raise ValueError("uvarint32 exceeds 5 bytes")


def encode_plugin_message(channel: str, data: bytes) -> bytes:
    ch_bytes = channel.encode("utf-8")
    if not ch_bytes or len(ch_bytes) > MAX_PLUGIN_CHANNEL_LEN:
        raise ValueError(f"invalid plugin channel length: {len(ch_bytes)}")
    if len(data) > MAX_PLUGIN_DATA_LEN:
        raise ValueError(f"plugin message payload too large: {len(data)}")
    return _encode_uvarint32(len(ch_bytes)) + ch_bytes + bytes(data)


def decode_plugin_message(payload: bytes) -> tuple[str, bytes]:
    ch_len, off = _decode_uvarint32(payload, 0)
    if ch_len == 0 or ch_len > MAX_PLUGIN_CHANNEL_LEN:
        raise ValueError(f"invalid plugin channel length: {ch_len}")
    end = off + ch_len
    if end > len(payload):
        raise ValueError("truncated plugin channel")
    channel = payload[off:end].decode("utf-8")
    data = payload[end:]
    if len(data) > MAX_PLUGIN_DATA_LEN:
        raise ValueError(f"plugin message payload too large: {len(data)}")
    return channel, data


class EndgateBridge:
    def __init__(self, server: Any = None) -> None:
        self._server = server
        self._handlers: dict[str, list[MessageHandler]] = {}

    def register_channel(self, channel: str, handler: MessageHandler) -> None:
        self._handlers.setdefault(channel.lower(), []).append(handler)

    def unregister_channel(
        self, channel: str, handler: MessageHandler | None = None
    ) -> None:
        key = channel.lower()
        if handler is None:
            self._handlers.pop(key, None)
            return
        bucket = self._handlers.get(key)
        if bucket is not None:
            self._handlers[key] = [h for h in bucket if h is not handler]
            if not self._handlers[key]:
                del self._handlers[key]

    def announce_player(self, player: Any) -> None:
        payload = encode_plugin_message(PLUGIN_REGISTER_CHANNEL, b"")
        player.send_packet(PLUGIN_MESSAGE_PACKET_ID, payload)

    def send_plugin_message(self, player: Any, channel: str, data: bytes) -> None:
        payload = encode_plugin_message(channel, data)
        player.send_packet(PLUGIN_MESSAGE_PACKET_ID, payload)

    def send_server_plugin_message(self, channel: str, data: bytes) -> bool:
        if self._server is None:
            return False
        players = getattr(self._server, "online_players", ())
        for player in players:
            self.send_plugin_message(player, channel, data)
            return True
        return False

    def handle_packet_receive(self, event: Any) -> bool:
        if getattr(event, "packet_id", None) != PLUGIN_MESSAGE_PACKET_ID:
            return False
        if hasattr(event, "cancel"):
            event.cancel()
        else:
            event.is_cancelled = True
        player = getattr(event, "player", None)
        if player is None:
            return True
        raw_payload = getattr(event, "payload", b"")
        if isinstance(raw_payload, memoryview):
            raw_payload = raw_payload.tobytes()
        elif isinstance(raw_payload, str):
            raw_payload = raw_payload.encode("latin-1")
        try:
            channel, data = decode_plugin_message(raw_payload)
        except ValueError:
            return True
        if channel == PLUGIN_REGISTER_CHANNEL:
            return True
        callbacks = list(self._handlers.get(channel.lower(), ()))
        callbacks.extend(self._handlers.get("*", ()))
        for cb in callbacks:
            cb(player, channel, data)
        return True
