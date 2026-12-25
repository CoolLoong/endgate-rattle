#!/usr/bin/env python3
import argparse
import json
import pathlib
import struct
import sys
from typing import Any

ACTOR_ID_DATA_KEYS = {5, 6, 37, 49, 50, 51, 68, 85, 88}

ENUM_ENCODINGS = {
    "bool": "bool",
    "int8": "int8",
    "uint8": "uint8",
    "int16": "varint32",
    "uint16": "uvarint32",
    "int32": "varint32",
    "uint32": "uvarint32",
}

FIXED_WIDTH = {
    "bool": 1,
    "int8": 1,
    "uint8": 1,
    "int16": 2,
    "uint16": 2,
    "int32": 4,
    "uint32": 4,
    "float": 4,
    "int64": 8,
    "uint64": 8,
    "double": 8,
}


class OracleError(Exception):
    pass


class Cursor:
    def __init__(self, buf: bytes) -> None:
        self.buf = buf
        self.pos = 0

    def remaining(self) -> int:
        return len(self.buf) - self.pos

    def take(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.buf):
            raise OracleError("UnexpectedEnd")
        out = self.buf[self.pos : self.pos + n]
        self.pos += n
        return out

    def u8(self) -> int:
        return self.take(1)[0]

    def i8(self) -> int:
        return struct.unpack("<b", self.take(1))[0]

    def bool(self) -> bool:
        return self.u8() != 0

    def u16(self, big: bool = False) -> int:
        return struct.unpack(">H" if big else "<H", self.take(2))[0]

    def i16(self, big: bool = False) -> int:
        return struct.unpack(">h" if big else "<h", self.take(2))[0]

    def u32(self, big: bool = False) -> int:
        return struct.unpack(">I" if big else "<I", self.take(4))[0]

    def i32(self, big: bool = False) -> int:
        return struct.unpack(">i" if big else "<i", self.take(4))[0]

    def u64(self, big: bool = False) -> int:
        return struct.unpack(">Q" if big else "<Q", self.take(8))[0]

    def i64(self, big: bool = False) -> int:
        return struct.unpack(">q" if big else "<q", self.take(8))[0]

    def f32(self) -> float:
        return struct.unpack("<f", self.take(4))[0]

    def f64(self) -> float:
        return struct.unpack("<d", self.take(8))[0]

    def uvarint32(self) -> int:
        v = 0
        for step in range(5):
            b = self.u8()
            if b < 128:
                val = (b % 16) if step == 4 else b
                return v + (val << (7 * step))
            if step == 4:
                raise OracleError("VarIntTooBig")
            v += (b & 0x7F) << (7 * step)
        raise OracleError("VarIntTooBig")

    def varint32(self) -> int:
        raw = self.uvarint32()
        return (raw >> 1) ^ -(raw & 1)

    def uvarint64(self) -> int:
        v = 0
        for step in range(10):
            b = self.u8()
            if b < 128:
                val = (b % 2) if step == 9 else b
                return v + (val << (7 * step))
            if step == 9:
                raise OracleError("VarIntTooBig")
            v += (b & 0x7F) << (7 * step)
        raise OracleError("VarIntTooBig")

    def varint64(self) -> int:
        raw = self.uvarint64()
        return (raw >> 1) ^ -(raw & 1)

    def bytes(self) -> bytes:
        n = self.uvarint32()
        return self.take(n)

    def skip_bitset(self, width: int) -> None:
        group = 0
        while self.remaining() > 0:
            b = self.u8()
            for off in range(7):
                if b & (1 << off):
                    if group >= 37 or group * 7 + off >= width:
                        raise OracleError("BitsetOverflow")
            if (b & 0x80) == 0:
                return
            group += 1
        raise OracleError("UnexpectedEnd")

    def skip_nbt_payload(self, tag: int, depth: int = 512) -> None:
        if depth == 0:
            raise OracleError("BadNbt")
        if tag == 0:
            return
        if tag == 1:
            self.take(1)
        elif tag == 2:
            self.take(2)
        elif tag == 3:
            self.varint32()
        elif tag == 4:
            self.varint64()
        elif tag == 5:
            self.take(4)
        elif tag == 6:
            self.take(8)
        elif tag == 7:
            n = self.varint32()
            if n < 0:
                raise OracleError("BadNbt")
            self.take(n)
        elif tag == 8:
            self.bytes()
        elif tag == 9:
            elem_tag = self.u8()
            n = self.varint32()
            if n < 0:
                raise OracleError("BadNbt")
            for _ in range(n):
                self.skip_nbt_payload(elem_tag, depth - 1)
        elif tag == 10:
            while True:
                t = self.u8()
                if t == 0:
                    return
                self.bytes()
                self.skip_nbt_payload(t, depth - 1)
        elif tag == 11:
            n = self.varint32()
            if n < 0:
                raise OracleError("BadNbt")
            for _ in range(n):
                self.varint32()
        elif tag == 12:
            n = self.varint32()
            if n < 0:
                raise OracleError("BadNbt")
            for _ in range(n):
                self.varint64()
        else:
            raise OracleError("BadNbt")

    def skip_nbt(self) -> None:
        tag = self.u8()
        if tag == 0:
            return
        self.bytes()
        self.skip_nbt_payload(tag)

    def skip_nbt_data(self) -> None:
        self.skip_nbt_payload(10)

    def skip_dynamic(self, depth: int = 512) -> None:
        if depth == 0:
            raise OracleError("BadDynamicValue")
        tag = self.u32()
        if tag == 0:
            return
        if tag == 1:
            self.bool()
        elif tag == 2:
            self.i64()
        elif tag == 3:
            self.f64()
        elif tag == 4:
            self.bytes()
        elif tag == 5:
            n = self.uvarint32()
            for _ in range(n):
                self.skip_dynamic(depth - 1)
        elif tag == 6:
            n = self.uvarint32()
            for _ in range(n):
                self.bytes()
                self.skip_dynamic(depth - 1)
        else:
            raise OracleError("BadDynamicValue")


def encode_uvarint32(v: int) -> bytes:
    v &= 0xFFFFFFFF
    out = bytearray()
    while v >= 0x80:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    out.append(v)
    return bytes(out)


def encode_uvarint64(v: int) -> bytes:
    v &= 0xFFFFFFFFFFFFFFFF
    out = bytearray()
    while v >= 0x80:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    out.append(v)
    return bytes(out)


def zigzag32(v: int) -> int:
    return ((v << 1) ^ (v >> 31)) & 0xFFFFFFFF


def zigzag64(v: int) -> int:
    return (v * 2) if v >= 0 else ((-1 - v) * 2 + 1)


class OracleWriter:
    def __init__(self) -> None:
        self.buf = bytearray()

    def raw(self, b: bytes) -> None:
        self.buf.extend(b)

    def bool(self, v: bool) -> None:
        self.buf.append(1 if v else 0)

    def u8(self, v: int) -> None:
        self.buf.append(v & 0xFF)

    def i8(self, v: int) -> None:
        self.buf.extend(struct.pack("<b", v - 256 if v >= 128 else v))

    def u16(self, v: int, big: bool = False) -> None:
        self.buf.extend(struct.pack(">H" if big else "<H", v & 0xFFFF))

    def i16(self, v: int, big: bool = False) -> None:
        self.buf.extend(struct.pack(">h" if big else "<h", v))

    def u32(self, v: int, big: bool = False) -> None:
        self.buf.extend(struct.pack(">I" if big else "<I", v & 0xFFFFFFFF))

    def i32(self, v: int, big: bool = False) -> None:
        self.buf.extend(struct.pack(">i" if big else "<i", v))

    def u64(self, v: int, big: bool = False) -> None:
        self.buf.extend(struct.pack(">Q" if big else "<Q", v & 0xFFFFFFFFFFFFFFFF))

    def i64(self, v: int, big: bool = False) -> None:
        self.buf.extend(struct.pack(">q" if big else "<q", v))

    def f32(self, v: float) -> None:
        self.buf.extend(struct.pack("<f", v))

    def f64(self, v: float) -> None:
        self.buf.extend(struct.pack("<d", v))

    def uvarint32(self, v: int) -> None:
        self.buf.extend(encode_uvarint32(v))

    def varint32(self, v: int) -> None:
        self.buf.extend(encode_uvarint32(zigzag32(v)))

    def uvarint64(self, v: int) -> None:
        self.buf.extend(encode_uvarint64(v))

    def varint64(self, v: int) -> None:
        self.buf.extend(encode_uvarint64(zigzag64(v)))

    def bytes(self, b: bytes) -> None:
        self.uvarint32(len(b))
        self.buf.extend(b)

    def str(self, s: str) -> None:
        self.bytes(s.encode("utf-8"))

    def uuid(self, msb: int, lsb: int) -> None:
        self.u64(msb)
        self.u64(lsb)


def write_scalar_val(w: OracleWriter, enc: str, endian: str | None, val: Any) -> None:
    big = endian == "big"
    if enc == "bool":
        w.bool(bool(val))
    elif enc == "int8":
        w.i8(int(val))
    elif enc == "uint8":
        w.u8(int(val))
    elif enc == "int16":
        w.i16(int(val), big)
    elif enc == "uint16":
        w.u16(int(val), big)
    elif enc == "int32":
        w.i32(int(val), big)
    elif enc == "uint32":
        w.u32(int(val), big)
    elif enc == "int64":
        w.i64(int(val), big)
    elif enc == "uint64":
        w.u64(int(val), big)
    elif enc == "varint32":
        w.varint32(int(val))
    elif enc == "uvarint32":
        w.uvarint32(int(val))
    elif enc == "varint64":
        w.varint64(int(val))
    elif enc == "uvarint64":
        w.uvarint64(int(val))
    elif enc == "float":
        w.f32(float(val))
    elif enc == "double":
        w.f64(float(val))
    elif enc == "str":
        w.str(val if isinstance(val, str) else val.decode("utf-8"))
    elif enc == "bytes":
        w.bytes(val if isinstance(val, bytes) else val.encode("utf-8"))
    else:
        raise OracleError(f"bad write enc {enc}")


def oracle_fixture_for_param(enc_name: str, pname: str, ptype: str) -> Any:
    if (enc_name, pname) == ("network_settings", "algorithm"):
        return 0
    if (enc_name, pname) == ("game_rules_changed", "raw"):
        return b"\x00"
    if (enc_name, pname) == ("rp_stack_prefix", "tail"):
        return b"\x00\x00\x00\x00\x00\x00\x00"
    if (enc_name, pname) == ("command_request_prefix", "tail"):
        return b"\x06player" + (b"\x00" * 16) + b"\x00" + (b"\x00" * 8) + b"\x00\x00"
    if ptype == "i32":
        return 42
    if ptype == "i64":
        return -123456
    if ptype == "u8":
        return 7
    if ptype == "u16":
        return 19132
    if ptype == "u32":
        return 65536
    if ptype == "u64":
        return 0x0102030405060708
    if ptype == "bool":
        return True
    if ptype == "f32":
        return 1.5
    if ptype == "str":
        return "eg_test"
    if ptype == "bytes":
        return b"\x01\x02\x03"
    if ptype == "opt_bytes":
        return None
    if ptype == "vec3":
        return (1.5, 64.0, -2.5)
    if ptype == "blockpos":
        return (10, 64, -20)
    if ptype == "list:Uuid":
        return [(0x0102030405060708, 0x090A0B0C0D0E0F10)]
    if ptype == "list:u64":
        return [11, 22]
    if ptype == "list:i32":
        return [1, 2]
    if ptype == "list:(i64,BStr)":
        return [(-10, "obj")]
    if ptype == "list:(u32,i64)":
        return [(37, -100)]
    if ptype == "list:PackInfoWire":
        return [
            {
                "uuid": (0x0102030405060708, 0x090A0B0C0D0E0F10),
                "version": "1.0.0",
                "size": 4096,
                "content_key": "k",
                "subpack_name": "s",
                "content_identity": "cid",
                "raytracing": True,
                "cdn_url": "https://cdn.example/p.zip",
            }
        ]
    if ptype == "list:PackInstanceWire":
        return [{"pack_id": "uuid-1", "version": "1.0.0", "subpack_name": "s"}]
    raise OracleError(f"no fixture for {enc_name}.{pname} ({ptype})")


def oracle_encode_packet(
    ir: dict[str, Any],
    enc_name: str,
    cfg: dict[str, Any],
) -> bytes:
    structs = ir["structs"]
    enums = ir["enums"]
    pkt_name = cfg["packet"]
    pkt = ir["packets"][pkt_name]
    mode = cfg.get("mode", "full")
    bind = dict(cfg.get("bind", {}))
    bind_if = dict(cfg.get("bind_if_present", {}))
    param_vals = {
        p["name"]: oracle_fixture_for_param(enc_name, p["name"], p["type"])
        for p in cfg["params"]
    }

    def lookup(path: str) -> str | None:
        if path in bind:
            return bind[path]
        if path in bind_if:
            return bind_if[path]
        return None

    def resolve_const(s: str) -> Any:
        if s == "true":
            return True
        if s == "false":
            return False
        if s.startswith('"') and s.endswith('"'):
            return s[1:-1]
        if "." in s:
            try:
                return float(s)
            except ValueError:
                ename, member = s.rsplit(".", 1)
                return enums[ename]["members"][member]
        return int(s)

    def resolve_val(b: str, elem: Any) -> Any:
        if b.startswith("param:"):
            return param_vals[b[6:]]
        if b.startswith("const:"):
            return resolve_const(b[6:])
        if b == "elem":
            return elem
        if b.startswith("elem:"):
            return elem[int(b[5:])]
        if b.startswith("elem."):
            return elem[b[5:]]
        raise OracleError(f"bad bind {b}")

    def wire_enc(t: dict[str, Any]) -> tuple[str, str | None]:
        k = t["k"]
        if k == "prim":
            return (t["enc"] or t["name"], t["endian"])
        if k == "alias":
            return (t["enc"] or t["prim"], None)
        if k == "enum":
            return (t["enc"] or ENUM_ENCODINGS[t["underlying"]], t["endian"])
        if k == "color":
            return ("uint32", None)
        raise OracleError(f"not scalar {t}")

    w = OracleWriter()
    w.uvarint32(pkt["id"])

    def emit(t: dict[str, Any], path: str, elem: Any) -> None:
        b = lookup(path)
        k = t["k"]
        if b is not None and b.startswith("raw:"):
            w.raw(param_vals[b[4:]])
            return
        if b is not None and b.startswith("rawopt:"):
            v = param_vals[b[7:]]
            w.bool(v is not None)
            if v is not None:
                w.raw(v)
            return
        if k == "literal":
            v = t["value"]
            if "bool" in v:
                w.bool(v["bool"])
            elif "str" in v:
                w.str(v["str"])
            else:
                write_scalar_val(w, v["enc"], None, v["int"])
            return
        if k == "opt":
            if b is None:
                w.bool(False)
            elif b == "some":
                w.bool(True)
                emit(t["elem"], path, elem)
            elif b.startswith("some:"):
                w.bool(True)
                v = resolve_val(b[5:], elem)
                enc, end = wire_enc(t["elem"])
                write_scalar_val(w, enc, end, v)
            else:
                raise OracleError(f"bad opt bind {b}")
            return
        if k == "list":
            p_enc, p_end = t["prefix"]["name"], t["prefix"]["endian"]
            if b is None:
                write_scalar_val(w, p_enc, p_end, 0)
            elif b.startswith("listof:"):
                items = param_vals[b[7:]]
                write_scalar_val(w, p_enc, p_end, len(items))
                for it in items:
                    emit(t["elem"], path + "[]", it)
            else:
                raise OracleError(f"bad list bind {b}")
            return
        if k == "map":
            w.uvarint32(0)
            return
        if k == "variant":
            if b is None or not b.startswith("case:"):
                raise OracleError(f"unbound variant {path}")
            cname = b[5:]
            ci, case = next((i, c) for i, c in enumerate(t["cases"]) if c["name"] == cname)
            w.uvarint32(ci)
            if case["type"] is not None:
                emit(case["type"], f"{path}#{cname}", elem)
            return
        if k == "struct":
            s = structs[t["ref"]]
            if b is not None and b.startswith("param:"):
                tup = param_vals[b[6:]]
                for fi, sf in enumerate(s["fields"]):
                    enc, end = wire_enc(sf["type"])
                    write_scalar_val(w, enc, end, tup[fi])
                return
            fields = s["fields"]
            if path == "" and mode == "prefix":
                last = -1
                for idx, sf in enumerate(fields):
                    fn = sf["name"]
                    if fn in bind or any(
                        bk.startswith(fn + ".") or bk.startswith(fn + "[") or bk.startswith(fn + "#")
                        for bk in bind
                    ):
                        last = idx
                fields = fields[: last + 1]
            for sf in fields:
                sp = f"{path}.{sf['name']}" if path else sf["name"]
                for _ in range(sf["copies"]):
                    emit(sf["type"], sp, elem)
            return
        if k == "array":
            for _ in range(t["size"]):
                emit(t["elem"], path + "[]", elem)
            return
        if k == "builtin" and t["name"] == "UUID":
            if b is not None:
                msb, lsb = resolve_val(b, elem)
                w.uuid(msb, lsb)
            else:
                w.uuid(0, 0)
            return
        if k == "builtin" and t["name"] == "CompoundTag":
            w.u8(0)
            return
        if k == "enum_name":
            w.str("" if b is None else str(resolve_val(b, elem)))
            return
        enc, end = wire_enc(t)
        if b is not None:
            write_scalar_val(w, enc, end, resolve_val(b, elem))
        elif enc == "bool":
            w.bool(False)
        elif enc in ("float", "double"):
            write_scalar_val(w, enc, end, 0.0)
        elif enc == "str":
            w.str("")
        elif enc == "bytes":
            w.bytes(b"")
        else:
            write_scalar_val(w, enc, end, 0)

    emit({"k": "struct", "ref": pkt["struct"]}, "", None)
    if mode == "prefix" and "tail" in param_vals:
        w.raw(param_vals["tail"])
    return bytes(w.buf)


def edit_bytes(kind: str, val: int) -> bytes:
    if kind == "RuntimeUvar64":
        return encode_uvarint64(val)
    if kind == "UniqueVar64":
        return encode_uvarint64(zigzag64(val))
    if kind == "UniqueI64Le":
        return struct.pack("<q", val)
    if kind == "UniqueUvar64":
        return encode_uvarint64(val & 0xFFFFFFFFFFFFFFFF)
    if kind == "UniqueU64Le":
        return struct.pack("<Q", val & 0xFFFFFFFFFFFFFFFF)
    raise ValueError(kind)


def swap_runtime(cmap: dict[str, int], v: int) -> int | None:
    cr, sr = cmap["cr"], cmap["sr"]
    if cr == sr:
        return None
    if v == cr:
        return sr
    if v == sr:
        return cr
    return None


def swap_unique(cmap: dict[str, int], v: int) -> int | None:
    cu, su = cmap["cu"], cmap["su"]
    if cu == su:
        return None
    if v == cu:
        return su
    if v == su:
        return cu
    return None


def read_scalar_val(cur: Cursor, enc: str, endian: str | None) -> Any:
    big = endian == "big"
    if enc == "bool":
        return cur.bool()
    if enc == "int8":
        return cur.i8()
    if enc == "uint8":
        return cur.u8()
    if enc == "int16":
        return cur.i16(big)
    if enc == "uint16":
        return cur.u16(big)
    if enc == "int32":
        return cur.i32(big)
    if enc == "uint32":
        return cur.u32(big)
    if enc == "int64":
        return cur.i64(big)
    if enc == "uint64":
        return cur.u64(big)
    if enc == "varint32":
        return cur.varint32()
    if enc == "uvarint32":
        return cur.uvarint32()
    if enc == "varint64":
        return cur.varint64()
    if enc == "uvarint64":
        return cur.uvarint64()
    if enc == "float":
        return cur.f32()
    if enc == "double":
        return cur.f64()
    if enc in ("str", "bytes"):
        return cur.bytes()
    raise OracleError(f"bad enc {enc}")


def eval_when(expr: dict[str, Any] | None, locals_map: dict[int, int]) -> bool:
    if expr is None:
        return True
    k = expr["k"]
    if k == "field":
        return locals_map[expr["index"]]
    if k == "int":
        return expr["value"]
    if k == "not":
        return not eval_when(expr["e"], locals_map)
    if k == "bin":
        op = expr["op"]
        l = eval_when(expr["l"], locals_map)
        r = eval_when(expr["r"], locals_map)
        if op == "or":
            return bool(l) or bool(r)
        if op == "and":
            return bool(l) and bool(r)
        if op == "==":
            return l == r
        if op == "!=":
            return l != r
    raise OracleError(f"bad when {expr}")


def scan_type(
    ir: dict[str, Any],
    t: dict[str, Any] | None,
    cur: Cursor,
    cmap: dict[str, int],
    patches: list[tuple[int, int, str, int]],
) -> None:
    if t is None:
        return
    k = t["k"]
    if k == "prim":
        enc = t["enc"] or t["name"]
        read_scalar_val(cur, enc, t["endian"])
        return
    if k == "alias":
        enc = t["enc"] or t["prim"]
        if t["name"] == "ActorRuntimeID":
            at = cur.pos
            v = cur.uvarint64()
            sw = swap_runtime(cmap, v)
            if sw is not None:
                patches.append((at, cur.pos - at, "RuntimeUvar64", sw))
            return
        if t["name"] == "ActorUniqueID":
            at = cur.pos
            if enc == "varint64":
                v = cur.varint64()
                sw = swap_unique(cmap, v)
                if sw is not None:
                    patches.append((at, cur.pos - at, "UniqueVar64", sw))
            elif enc == "int64":
                v = cur.i64()
                sw = swap_unique(cmap, v)
                if sw is not None:
                    patches.append((at, cur.pos - at, "UniqueI64Le", sw))
            elif enc == "uvarint64":
                raw = cur.uvarint64()
                sv = raw - (1 << 64) if raw >= (1 << 63) else raw
                sw = swap_unique(cmap, sv)
                if sw is not None:
                    patches.append((at, cur.pos - at, "UniqueUvar64", sw & 0xFFFFFFFFFFFFFFFF))
            elif enc == "uint64":
                raw = cur.u64()
                sv = raw - (1 << 64) if raw >= (1 << 63) else raw
                sw = swap_unique(cmap, sv)
                if sw is not None:
                    patches.append((at, cur.pos - at, "UniqueU64Le", sw & 0xFFFFFFFFFFFFFFFF))
            else:
                raise OracleError(f"unsupported unique enc {enc}")
            return
        read_scalar_val(cur, enc, None)
        return
    if k == "builtin":
        nm = t["name"]
        if nm == "UUID":
            cur.take(16)
        elif nm == "CompoundTag":
            cur.skip_nbt()
        elif nm == "CompoundTagData":
            cur.skip_nbt_data()
        elif nm == "DynamicValue":
            cur.skip_dynamic()
        else:
            raise OracleError(f"bad builtin {nm}")
        return
    if k == "color":
        cur.take(4)
        return
    if k == "enum":
        enc = t["enc"] or ENUM_ENCODINGS[t["underlying"]]
        read_scalar_val(cur, enc, t["endian"])
        return
    if k == "enum_name":
        cur.bytes()
        return
    if k == "bitset":
        cur.skip_bitset(t["width"])
        return
    if k == "literal":
        v = t["value"]
        if "bool" in v:
            if cur.bool() != v["bool"]:
                raise OracleError("BadLiteral")
        elif "str" in v:
            if cur.bytes() != v["str"].encode("utf-8"):
                raise OracleError("BadLiteral")
        else:
            if read_scalar_val(cur, v["enc"], None) != v["int"]:
                raise OracleError("BadLiteral")
        return
    if k == "opt":
        if cur.bool():
            scan_type(ir, t["elem"], cur, cmap, patches)
        return
    if k == "list":
        n = read_scalar_val(cur, t["prefix"]["name"], t["prefix"]["endian"])
        if n > 1000000:
            raise OracleError("TooMany")
        for _ in range(n):
            scan_type(ir, t["elem"], cur, cmap, patches)
        return
    if k == "array":
        for _ in range(t["size"]):
            scan_type(ir, t["elem"], cur, cmap, patches)
        return
    if k == "map":
        n = cur.uvarint32()
        if n > 1000000:
            raise OracleError("TooMany")
        for _ in range(n):
            scan_type(ir, t["key"], cur, cmap, patches)
            scan_type(ir, t["value"], cur, cmap, patches)
        return
    if k == "variant":
        idx = cur.uvarint32()
        if idx >= len(t["cases"]):
            raise OracleError("BadVariant")
        scan_type(ir, t["cases"][idx]["type"], cur, cmap, patches)
        return
    if k == "struct":
        ref = t["ref"]
        if ref == "DataItemEntry":
            key = cur.uvarint32()
            var_t = ir["structs"][ref]["fields"][1]["type"]
            idx = cur.uvarint32()
            if idx >= len(var_t["cases"]):
                raise OracleError("BadVariant")
            ct = var_t["cases"][idx]["type"]
            if ct["ref"] == "DataItemInt64Payload":
                cfields = ir["structs"]["DataItemInt64Payload"]["fields"]
                scan_type(ir, cfields[0]["type"], cur, cmap, patches)
                at = cur.pos
                val = cur.varint64()
                if key in ACTOR_ID_DATA_KEYS:
                    sw = swap_unique(cmap, val)
                    if sw is not None:
                        patches.append((at, cur.pos - at, "UniqueVar64", sw))
            else:
                scan_type(ir, ct, cur, cmap, patches)
            return
        s = ir["structs"][ref]
        locals_map: dict[int, int] = {}
        for idx, f in enumerate(s["fields"]):
            if not eval_when(f["when"], locals_map):
                continue
            for _ in range(f["copies"]):
                ft = f["type"]
                if ft["k"] in ("prim", "enum") and any(
                    of["when"] is not None for of in s["fields"][idx + 1 :]
                ):
                    enc = ft["enc"] or (ENUM_ENCODINGS[ft["underlying"]] if ft["k"] == "enum" else ft["name"])
                    locals_map[idx] = read_scalar_val(cur, enc, ft.get("endian"))
                else:
                    scan_type(ir, ft, cur, cmap, patches)
        return
    raise OracleError(f"bad kind {k}")


def scan(ir: dict[str, Any], packet_name: str, body: bytes, cmap: dict[str, int]) -> list[tuple[int, int, str, int]]:
    cur = Cursor(body)
    patches: list[tuple[int, int, str, int]] = []
    pstruct = ir["packets"][packet_name]["struct"]
    scan_type(ir, {"k": "struct", "ref": pstruct}, cur, cmap, patches)
    return patches


def splice(body: bytes, patches: list[tuple[int, int, str, int]]) -> bytes:
    out = bytearray()
    cur = 0
    for at, ln, kind, val in patches:
        assert cur <= at and ln > 0 and at + ln <= len(body)
        out.extend(body[cur:at])
        out.extend(edit_bytes(kind, val))
        cur = at + ln
    out.extend(body[cur:])
    return bytes(out)


def collect_ids_type(
    ir: dict[str, Any],
    t: dict[str, Any] | None,
    cur: Cursor,
    runtimes: list[int],
    uniques: list[int],
) -> None:
    if t is None:
        return
    k = t["k"]
    if k == "prim":
        read_scalar_val(cur, t["enc"] or t["name"], t["endian"])
        return
    if k == "alias":
        enc = t["enc"] or t["prim"]
        if t["name"] == "ActorRuntimeID":
            runtimes.append(cur.uvarint64())
            return
        if t["name"] == "ActorUniqueID":
            if enc == "varint64":
                uniques.append(cur.varint64())
            elif enc == "int64":
                uniques.append(cur.i64())
            elif enc == "uvarint64":
                raw = cur.uvarint64()
                uniques.append(raw - (1 << 64) if raw >= (1 << 63) else raw)
            elif enc == "uint64":
                raw = cur.u64()
                uniques.append(raw - (1 << 64) if raw >= (1 << 63) else raw)
            else:
                raise OracleError(f"unsupported unique enc {enc}")
            return
        read_scalar_val(cur, enc, None)
        return
    if k == "builtin":
        nm = t["name"]
        if nm == "UUID":
            cur.take(16)
        elif nm == "CompoundTag":
            cur.skip_nbt()
        elif nm == "CompoundTagData":
            cur.skip_nbt_data()
        elif nm == "DynamicValue":
            cur.skip_dynamic()
        return
    if k == "color":
        cur.take(4)
        return
    if k == "enum":
        read_scalar_val(cur, t["enc"] or ENUM_ENCODINGS[t["underlying"]], t["endian"])
        return
    if k == "enum_name":
        cur.bytes()
        return
    if k == "bitset":
        cur.skip_bitset(t["width"])
        return
    if k == "literal":
        v = t["value"]
        if "bool" in v:
            cur.bool()
        elif "str" in v:
            cur.bytes()
        else:
            read_scalar_val(cur, v["enc"], None)
        return
    if k == "opt":
        if cur.bool():
            collect_ids_type(ir, t["elem"], cur, runtimes, uniques)
        return
    if k == "list":
        n = read_scalar_val(cur, t["prefix"]["name"], t["prefix"]["endian"])
        for _ in range(n):
            collect_ids_type(ir, t["elem"], cur, runtimes, uniques)
        return
    if k == "array":
        for _ in range(t["size"]):
            collect_ids_type(ir, t["elem"], cur, runtimes, uniques)
        return
    if k == "map":
        n = cur.uvarint32()
        for _ in range(n):
            collect_ids_type(ir, t["key"], cur, runtimes, uniques)
            collect_ids_type(ir, t["value"], cur, runtimes, uniques)
        return
    if k == "variant":
        idx = cur.uvarint32()
        collect_ids_type(ir, t["cases"][idx]["type"], cur, runtimes, uniques)
        return
    if k == "struct":
        ref = t["ref"]
        if ref == "DataItemEntry":
            key = cur.uvarint32()
            var_t = ir["structs"][ref]["fields"][1]["type"]
            idx = cur.uvarint32()
            ct = var_t["cases"][idx]["type"]
            if ct["ref"] == "DataItemInt64Payload":
                cfields = ir["structs"]["DataItemInt64Payload"]["fields"]
                collect_ids_type(ir, cfields[0]["type"], cur, runtimes, uniques)
                val = cur.varint64()
                if key in ACTOR_ID_DATA_KEYS:
                    uniques.append(val)
            else:
                collect_ids_type(ir, ct, cur, runtimes, uniques)
            return
        s = ir["structs"][ref]
        locals_map: dict[int, int] = {}
        for idx, f in enumerate(s["fields"]):
            if not eval_when(f["when"], locals_map):
                continue
            for _ in range(f["copies"]):
                ft = f["type"]
                if ft["k"] in ("prim", "enum") and any(
                    of["when"] is not None for of in s["fields"][idx + 1 :]
                ):
                    enc = ft["enc"] or (ENUM_ENCODINGS[ft["underlying"]] if ft["k"] == "enum" else ft["name"])
                    locals_map[idx] = read_scalar_val(cur, enc, ft.get("endian"))
                else:
                    collect_ids_type(ir, ft, cur, runtimes, uniques)


def load_bpc_goldens_for_version(goldens_root: pathlib.Path, eff_ver: int) -> dict[int, list[bytes]]:
    cascade = [2168, 2193, 2225, 2259]
    per_id: dict[int, list[bytes]] = {}
    for sv in cascade:
        if sv > eff_ver:
            break
        vdir = goldens_root / f"v{sv}"
        if not vdir.exists():
            continue
        for jf in sorted(vdir.glob("*.json")):
            pid = int(jf.name.split("_", 1)[0])
            cases = json.loads(jf.read_text())
            per_id[pid] = [bytes.fromhex(c["bytes"]) for c in cases]
    return per_id


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    mg = sub.add_parser("make-golden")
    mg.add_argument("--ir", type=pathlib.Path, required=True)
    mg.add_argument("--bpc-goldens", type=pathlib.Path, required=True)
    mg.add_argument("--views", type=pathlib.Path, default=pathlib.Path("scripts/protocol_views.toml"))
    mg.add_argument("--encoders", type=pathlib.Path, default=pathlib.Path("scripts/protocol_encoders.toml"))
    mg.add_argument("--out", type=pathlib.Path, required=True)
    args = ap.parse_args()

    if args.cmd == "make-golden":
        import tomllib
        views_cfg = tomllib.loads(args.views.read_text())["packet"]
        enc_cfg = tomllib.loads(args.encoders.read_text())["encoder"]
        enc_names = sorted(enc_cfg.keys())
        id_records: list[tuple[int, int, bytes, int, int, int, int, int, bytes]] = []
        ctrl_records: list[tuple[int, int, bytes, int]] = []
        enc_records: list[tuple[int, int, bytes]] = []
        # 1=clientbound, 2=serverbound, 3=commands, 4=preversion, 5=text_view
        sb_pkts = {
            "LoginPacket", "ClientToServerHandshakePacket", "RequestChunkRadiusPacket",
            "ClientCacheStatusPacket", "RespawnPacket", "PlayerActionPacket",
            "CommandRequestPacket", "PlayerAuthInputPacket",
            "ResourcePackClientResponsePacket", "ResourcePackChunkRequestPacket",
            "ResourcePacksReadyForValidationPacket",
        }
        cb_pkts = (
            set(views_cfg.keys())
            - sb_pkts
            - {"RequestNetworkSettingsPacket", "TextPacket"}
            | {"RespawnPacket"}
        )

        for ir_path in sorted(args.ir.glob("*.json")):
            ir = json.loads(ir_path.read_text())
            proto = ir["protocol"]
            eff = ir["schema_version"]
            goldens = load_bpc_goldens_for_version(args.bpc_goldens, eff)
            by_id = {p["id"]: name for name, p in ir["packets"].items()}

            for pid, bodies in sorted(goldens.items()):
                if pid not in by_id:
                    continue
                pname = by_id[pid]
                for body in bodies:
                    cur = Cursor(body)
                    rts: list[int] = []
                    uqs: list[int] = []
                    try:
                        collect_ids_type(ir, {"k": "struct", "ref": ir["packets"][pname]["struct"]}, cur, rts, uqs)
                    except OracleError as e:
                        sys.stderr.write(f"ORACLE_PARSE_ERR v{proto} {pname} ({pid}): {e}\n")
                        sys.exit(1)
                    if cur.remaining() != 0:
                        sys.stderr.write(f"ORACLE_TRAILING v{proto} {pname} ({pid}): rem={cur.remaining()}\n")
                        sys.exit(1)

                    if rts or uqs:
                        cr = rts[0] if rts else 11
                        sr = 987654 if cr != 987654 else 123456
                        cu = uqs[0] if uqs else 11
                        su = -987654 if cu != -987654 else -123456
                        cmap = {"cr": cr, "cu": cu, "sr": sr, "su": su}
                        ps = scan(ir, pname, body, cmap)
                        assert ps, f"Expected patches for v{proto} {pname}"
                        spliced = splice(body, ps)
                        exp = encode_uvarint64(pid) + spliced
                        if proto != 2169 or pid <= 30:
                            id_records.append((proto, pid, body, cr, cu, sr, su, 1, exp))
                    if proto != 2169 or pid in (1, 11, 143, 193):
                        if pname == "RequestNetworkSettingsPacket":
                            ctrl_records.append((proto, pid, body, 4))
                        elif pname == "AvailableCommandsPacket":
                            ctrl_records.append((proto, pid, body, 3))
                        elif pname == "TextPacket":
                            ctrl_records.append((proto, pid, body, 5))
                        else:
                            if pname in cb_pkts:
                                ctrl_records.append((proto, pid, body, 1))
                            if pname in sb_pkts:
                                ctrl_records.append((proto, pid, body, 2))

            dummy_cmap = {"cr": 0, "cu": 0, "sr": 0, "su": 0}
            for enc_idx, ename in enumerate(enc_names):
                spec = enc_cfg[ename]
                frame = oracle_encode_packet(ir, ename, spec)
                cur = Cursor(frame)
                hdr = cur.uvarint32()
                pkt_name = spec["packet"]
                exp_pid = ir["packets"][pkt_name]["id"]
                if hdr != exp_pid:
                    sys.stderr.write(f"ENC_ORACLE_HDR v{proto} {ename}: got {hdr} != {exp_pid}\n")
                    sys.exit(1)
                try:
                    scan_type(ir, {"k": "struct", "ref": ir["packets"][pkt_name]["struct"]}, cur, dummy_cmap, [])
                except OracleError as e:
                    sys.stderr.write(f"ENC_ORACLE_PARSE_ERR v{proto} {ename} ({pkt_name}): {e}\n")
                    sys.exit(1)
                if cur.remaining() != 0:
                    sys.stderr.write(f"ENC_ORACLE_TRAILING v{proto} {ename} ({pkt_name}): rem={cur.remaining()}\n")
                    sys.exit(1)
                enc_records.append((proto, enc_idx, frame))

            if 85 in goldens:
                tr_bpc_body = goldens[85][0]
                tr_cfg = dict(enc_cfg["transfer"])
                tr_cfg["params"] = []
                tr_cfg["bind"] = {
                    "destination": 'const:"play.example.com"',
                    "destination_port": "const:19132",
                    "reload_world": "const:true",
                }
                tr_frame = oracle_encode_packet(ir, "transfer_bpc_check", tr_cfg)
                tr_cur = Cursor(tr_frame)
                assert tr_cur.uvarint32() == 85
                tr_body = tr_frame[tr_cur.pos :]
                if tr_body != tr_bpc_body:
                    sys.stderr.write(
                        f"TRANSFER_BPC_MISMATCH v{proto}: oracle={tr_body.hex()} bpc={tr_bpc_body.hex()}\n"
                    )
                    sys.exit(1)

        args.out.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            "// @generated by scripts/protocol_oracle.py (CODEGEN: DO NOT EDIT)",
            "use endgate_protocol::ProtocolVersion;",
            "",
            "pub struct IdGolden {",
            "    pub version: ProtocolVersion,",
            "    pub id: u32,",
            "    pub body: &'static [u8],",
            "    pub cr: u64,",
            "    pub cu: i64,",
            "    pub sr: u64,",
            "    pub su: i64,",
            "    pub expected: &'static [u8],",
            "}",
            "",
            "pub struct CtrlGolden {",
            "    pub version: ProtocolVersion,",
            "    pub id: u32,",
            "    pub body: &'static [u8],",
            "    pub dir: u8,",
            "}",
            "",
            "pub struct EncGolden {",
            "    pub version: ProtocolVersion,",
            "    pub enc_id: u16,",
            "    pub expected: &'static [u8],",
            "}",
            "",
            f"pub const ENC_COUNT: usize = {len(enc_names)};",
        ]
        for enc_idx, ename in enumerate(enc_names):
            lines.append(f"pub const ENC_{ename.upper()}: u16 = {enc_idx};")
        lines.extend([
            "",
            f"pub const ID_GOLDENS: [IdGolden; {len(id_records)}] = [",
        ])
        for proto, pid, body, cr, cu, sr, su, _, exp in id_records:
            b_arr = ", ".join(str(b) for b in body)
            e_arr = ", ".join(str(b) for b in exp)
            lines.append(
                f"    IdGolden {{ version: ProtocolVersion::V{proto}, id: {pid}, "
                f"body: &[{b_arr}], cr: {cr}u64, cu: {cu}i64, sr: {sr}u64, su: {su}i64, "
                f"expected: &[{e_arr}] }},"
            )
        lines.append("];")
        lines.append("")
        lines.append(f"pub const CTRL_GOLDENS: [CtrlGolden; {len(ctrl_records)}] = [")
        for proto, pid, body, dr in ctrl_records:
            b_arr = ", ".join(str(b) for b in body)
            lines.append(
                f"    CtrlGolden {{ version: ProtocolVersion::V{proto}, id: {pid}, "
                f"body: &[{b_arr}], dir: {dr} }},"
            )
        lines.append("];")
        lines.append("")
        lines.append(f"pub const ENC_GOLDENS: [EncGolden; {len(enc_records)}] = [")
        for proto, enc_idx, exp in enc_records:
            e_arr = ", ".join(str(b) for b in exp)
            lines.append(
                f"    EncGolden {{ version: ProtocolVersion::V{proto}, enc_id: {enc_idx}, "
                f"expected: &[{e_arr}] }},"
            )
        lines.append("];")
        lines.append("")
        args.out.write_text("\n".join(lines))
        print(
            f"Wrote {len(id_records)} ID goldens, {len(ctrl_records)} CTRL goldens, "
            f"and {len(enc_records)} ENC goldens to {args.out}"
        )


if __name__ == "__main__":
    main()
