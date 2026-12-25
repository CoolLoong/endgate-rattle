import struct
from typing import Optional
from uuid import UUID


class WireError(ValueError):
    pass


class WireWriter:
    __slots__ = ("_buf",)

    def __init__(self) -> None:
        self._buf = bytearray()

    def to_bytes(self) -> bytes:
        return bytes(self._buf)

    def write_raw(self, data: bytes) -> None:
        self._buf.extend(data)

    def write_u8(self, v: int) -> None:
        self._buf.append(v & 0xFF)

    def write_i8(self, v: int) -> None:
        self._buf.extend(struct.pack("<b", v))

    def write_bool(self, v: bool) -> None:
        self._buf.append(1 if v else 0)

    def write_u16(self, v: int) -> None:
        self._buf.extend(struct.pack("<H", v))

    def write_i16(self, v: int) -> None:
        self._buf.extend(struct.pack("<h", v))

    def write_u32(self, v: int) -> None:
        self._buf.extend(struct.pack("<I", v))

    def write_i32(self, v: int) -> None:
        self._buf.extend(struct.pack("<i", v))

    def write_u64(self, v: int) -> None:
        self._buf.extend(struct.pack("<Q", v))

    def write_i64(self, v: int) -> None:
        self._buf.extend(struct.pack("<q", v))

    def write_str(self, s: str) -> None:
        raw = s.encode("utf-8")
        self.write_u32(len(raw))
        self._buf.extend(raw)

    def write_bytes(self, data: bytes) -> None:
        self.write_u32(len(data))
        self._buf.extend(data)

    def write_opt_str(self, s: Optional[str]) -> None:
        if s is None:
            self.write_u8(0)
        else:
            self.write_u8(1)
            self.write_str(s)

    def write_uuid(self, u: UUID) -> None:
        self._buf.extend(u.bytes)

    def write_opt_uuid(self, u: Optional[UUID]) -> None:
        if u is None:
            self.write_u8(0)
        else:
            self.write_u8(1)
            self.write_uuid(u)

    def write_str_list(self, items: list[str]) -> None:
        self.write_u32(len(items))
        for item in items:
            self.write_str(item)


class WireReader:
    __slots__ = ("_buf", "_pos")

    def __init__(self, data: bytes) -> None:
        self._buf = memoryview(data)
        self._pos = 0

    @property
    def remaining(self) -> int:
        return len(self._buf) - self._pos

    def read_raw(self, n: int) -> bytes:
        if n < 0 or self._pos + n > len(self._buf):
            raise WireError("unexpected end of buffer")
        out = bytes(self._buf[self._pos : self._pos + n])
        self._pos += n
        return out

    def read_u8(self) -> int:
        if self._pos + 1 > len(self._buf):
            raise WireError("unexpected end of buffer")
        v = self._buf[self._pos]
        self._pos += 1
        return v

    def read_i8(self) -> int:
        return struct.unpack("<b", self.read_raw(1))[0]

    def read_bool(self) -> bool:
        return self.read_u8() != 0

    def read_u16(self) -> int:
        return struct.unpack("<H", self.read_raw(2))[0]

    def read_i16(self) -> int:
        return struct.unpack("<h", self.read_raw(2))[0]

    def read_u32(self) -> int:
        return struct.unpack("<I", self.read_raw(4))[0]

    def read_i32(self) -> int:
        return struct.unpack("<i", self.read_raw(4))[0]

    def read_u64(self) -> int:
        return struct.unpack("<Q", self.read_raw(8))[0]

    def read_i64(self) -> int:
        return struct.unpack("<q", self.read_raw(8))[0]

    def read_str(self) -> str:
        n = self.read_u32()
        try:
            return self.read_raw(n).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise WireError("invalid utf-8 string") from exc

    def read_bytes(self) -> bytes:
        n = self.read_u32()
        return self.read_raw(n)

    def read_opt_str(self) -> Optional[str]:
        tag = self.read_u8()
        if tag == 0:
            return None
        if tag == 1:
            return self.read_str()
        raise WireError(f"invalid option tag {tag}")

    def read_uuid(self) -> UUID:
        return UUID(bytes=self.read_raw(16))

    def read_opt_uuid(self) -> Optional[UUID]:
        tag = self.read_u8()
        if tag == 0:
            return None
        if tag == 1:
            return self.read_uuid()
        raise WireError(f"invalid option tag {tag}")

    def read_str_list(self) -> list[str]:
        count = self.read_u32()
        if count > self.remaining // 4:
            raise WireError("string list count exceeds remaining bytes")
        return [self.read_str() for _ in range(count)]
