from dataclasses import dataclass
import struct
from typing import Optional

from .constants import EGCP_VERSION, FRAME_HEADER_LEN, MAX_FRAME_PAYLOAD

_HDR_STRUCT = struct.Struct("<IHBBQ")


class FrameError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class FrameHeader:
    payload_len: int
    msg_type: int
    flags: int
    version: int
    req_id: int


@dataclass(frozen=True, slots=True)
class Frame:
    header: FrameHeader
    payload: bytes


def encode_frame_header(hdr: FrameHeader) -> bytes:
    return _HDR_STRUCT.pack(
        hdr.payload_len,
        hdr.msg_type,
        hdr.flags,
        hdr.version,
        hdr.req_id,
    )


def decode_frame_header(raw: bytes) -> FrameHeader:
    if len(raw) != FRAME_HEADER_LEN:
        raise FrameError("invalid header length")
    payload_len, msg_type, flags, version, req_id = _HDR_STRUCT.unpack(raw)
    if version != EGCP_VERSION:
        raise FrameError(f"unsupported EGCP version {version}")
    if payload_len > MAX_FRAME_PAYLOAD:
        raise FrameError(f"payload length {payload_len} exceeds limit")
    return FrameHeader(payload_len, msg_type, flags, version, req_id)


def encode_frame(msg_type: int, flags: int, req_id: int, payload: bytes) -> bytes:
    if len(payload) > MAX_FRAME_PAYLOAD:
        raise FrameError("payload exceeds max frame size")
    hdr = FrameHeader(len(payload), msg_type, flags, EGCP_VERSION, req_id)
    return encode_frame_header(hdr) + payload


class FrameReader:
    def __init__(self) -> None:
        self._buf = bytearray()
        self._head = 0

    def push_bytes(self, data: bytes) -> None:
        if self._head > 0 and self._head == len(self._buf):
            self._buf.clear()
            self._head = 0
        elif self._head >= 65536:
            del self._buf[: self._head]
            self._head = 0
        self._buf.extend(data)

    def next_frame(self) -> Optional[Frame]:
        avail = len(self._buf) - self._head
        if avail < FRAME_HEADER_LEN:
            return None
        hdr = decode_frame_header(bytes(self._buf[self._head : self._head + FRAME_HEADER_LEN]))
        need = FRAME_HEADER_LEN + hdr.payload_len
        if avail < need:
            return None
        start = self._head + FRAME_HEADER_LEN
        end = self._head + need
        payload = bytes(self._buf[start:end])
        self._head = end
        if self._head == len(self._buf):
            self._buf.clear()
            self._head = 0
        return Frame(hdr, payload)
