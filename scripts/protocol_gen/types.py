import hashlib
import json
import re
import sys
from typing import Any

KEYWORDS = set(
    "as break const continue crate else enum extern false fn for if impl in let loop match mod move mut pub ref "
    "return self Self static struct super trait true type unsafe use where while async await dyn abstract become "
    "box do final macro override priv typeof unsized virtual yield try gen".split()
)
UNRAWABLE = {"self", "Self", "super", "crate"}

PRIM_RUST = {
    "bool": "bool",
    "int8": "i8",
    "uint8": "u8",
    "int16": "i16",
    "uint16": "u16",
    "int32": "i32",
    "uint32": "u32",
    "int64": "i64",
    "uint64": "u64",
    "varint32": "i32",
    "uvarint32": "u32",
    "varint64": "i64",
    "uvarint64": "u64",
    "float": "f32",
    "double": "f64",
    "str": "BStr",
    "bytes": "Bytes",
}

CODEC_METHOD = {
    "bool": "bool",
    "int8": "i8",
    "uint8": "u8",
    "int16": "i16",
    "uint16": "u16",
    "int32": "i32",
    "uint32": "u32",
    "int64": "i64",
    "uint64": "u64",
    "varint32": "varint32",
    "uvarint32": "uvarint32",
    "varint64": "varint64",
    "uvarint64": "uvarint64",
    "float": "f32",
    "double": "f64",
    "str": "str",
    "bytes": "bytes",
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

MIN_SIZE = {
    "bool": 1,
    "int8": 1,
    "uint8": 1,
    "int16": 2,
    "uint16": 2,
    "int32": 4,
    "uint32": 4,
    "int64": 8,
    "uint64": 8,
    "varint32": 1,
    "uvarint32": 1,
    "varint64": 1,
    "uvarint64": 1,
    "float": 4,
    "double": 8,
    "str": 1,
    "bytes": 1,
}

ENUM_ENCODINGS = {
    "bool": "bool",
    "int8": "int8",
    "uint8": "uint8",
    "int16": "varint32",
    "uint16": "uvarint32",
    "int32": "varint32",
    "uint32": "uvarint32",
}

BUILTIN_MIN = {
    "UUID": 16,
    "CompoundTag": 3,
    "CompoundTagData": 1,
    "DynamicValue": 1,
}

BITS = {"i8": 8, "i16": 16, "i32": 32, "i64": 64, "u8": 8, "u16": 16, "u32": 32, "u64": 64}
SAME_WIDTH_SWAP = {
    ("u8", "i8"): "cast_signed",
    ("i8", "u8"): "cast_unsigned",
    ("u16", "i16"): "cast_signed",
    ("i16", "u16"): "cast_unsigned",
    ("u32", "i32"): "cast_signed",
    ("i32", "u32"): "cast_unsigned",
    ("u64", "i64"): "cast_signed",
    ("i64", "u64"): "cast_unsigned",
}

UNIQUE_ID_ENCODINGS = {
    "varint64": "ScUniqueVar64",
    "int64": "ScUniqueI64Le",
    "uvarint64": "ScUniqueUvar64",
    "uint64": "ScUniqueU64Le",
}


def field_ident(name: str) -> str:
    if name in UNRAWABLE:
        return name + "_"
    return f"r#{name}" if name in KEYWORDS else name


def screaming(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z][a-z])|(?<=[a-z0-9])(?=[A-Z])", "_", name).upper()


def const_ident(member: str) -> str:
    if not re.fullmatch(r"[A-Z0-9_]+", member):
        member = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", member).upper()
    return "_" + member if member[:1].isdigit() else member


def pascal(name: str) -> str:
    return "".join(p[:1].upper() + p[1:] for p in name.strip("_").split("_"))


def hash12(obj: Any) -> str:
    blob = json.dumps(obj, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:12]


def codec_method(encoding: str, endian: str | None) -> str:
    base = CODEC_METHOD[encoding]
    if endian == "big" and base not in ("u8", "i8", "bool", "str", "bytes") and "var" not in base:
        return base + "_be"
    return base


def enum_rust_underlying(u: str) -> str:
    return "u8" if u == "bool" else PRIM_RUST[u]


def fmt_int_lit(val: int, ty: str) -> str:
    if ty == "i32" and val == -2147483648:
        return "i32::MIN"
    if ty == "i64" and val == -9223372036854775808:
        return "i64::MIN"
    return f"{val}{ty}"


def lossless_widen(src: str, dst: str) -> bool:
    if src == dst:
        return True
    if src not in BITS or dst not in BITS:
        return False
    ss, ds = src.startswith("i"), dst.startswith("i")
    if ss and not ds:
        return False
    if ss == ds:
        return BITS[dst] >= BITS[src]
    return BITS[dst] > BITS[src]


def cast_expr(expr: str, src_ty: str, dst_ty: str) -> str:
    if src_ty == dst_ty:
        return expr
    if src_ty == "bool" and dst_ty == "u8":
        return f"(if {expr} {{ 1u8 }} else {{ 0u8 }})"
    if src_ty == "u8" and dst_ty == "bool":
        return f"(({expr}) != 0)"
    if (src_ty, dst_ty) in SAME_WIDTH_SWAP:
        return f"({expr}).{SAME_WIDTH_SWAP[(src_ty, dst_ty)]}()"
    if lossless_widen(src_ty, dst_ty):
        return f"(({expr}) as {dst_ty})"
    if src_ty == "i32" and dst_ty == "u8":
        return f"((({expr}).cast_unsigned() & 0xFF) as u8)"
    if src_ty == "i32" and dst_ty == "i8":
        return f"(((({expr}).cast_unsigned() & 0xFF) as u8).cast_signed())"
    if src_ty == "u32" and dst_ty == "u8":
        return f"((({expr}) & 0xFF) as u8)"
    if src_ty == "i32" and dst_ty == "u16":
        return f"((({expr}).cast_unsigned() & 0xFFFF) as u16)"
    if src_ty == "i32" and dst_ty == "u32":
        return f"({expr}).cast_unsigned()"
    raise ValueError(f"Unsupported cast {src_ty} -> {dst_ty}")


def min_size_ir(t: dict[str, Any] | None, structs: dict[str, Any], stack: frozenset[str] = frozenset()) -> int:
    if t is None:
        return 0
    k = t["k"]
    if k == "prim":
        return MIN_SIZE[t["enc"] or t["name"]]
    if k == "alias":
        return MIN_SIZE[t["enc"] or t["prim"]]
    if k == "builtin":
        return BUILTIN_MIN[t["name"]]
    if k == "color":
        return MIN_SIZE[t["enc"]]
    if k == "enum":
        return MIN_SIZE[t["enc"] or ENUM_ENCODINGS[t["underlying"]]]
    if k in ("enum_name", "bitset", "opt", "map", "variant"):
        return 1
    if k == "list":
        return MIN_SIZE[t["prefix"]["name"]]
    if k == "array":
        return t["size"] * min_size_ir(t["elem"], structs, stack)
    if k == "literal":
        v = t["value"]
        if "int" in v:
            return MIN_SIZE[v["enc"]]
        return 1
    if k == "struct":
        ref = t["ref"]
        if ref in stack:
            return 1
        s = structs[ref]
        return sum(
            min_size_ir(f["type"], structs, stack | {ref}) * f["copies"]
            for f in s["fields"]
            if f["when"] is None
        )
    raise ValueError(k)


def wire_enc_of(t: dict[str, Any]) -> tuple[str, str | None]:
    k = t["k"]
    if k == "prim":
        return (t["enc"] or t["name"], t["endian"])
    if k == "alias":
        return (t["enc"] or t["prim"], None)
    if k == "enum":
        return (t["enc"] or ENUM_ENCODINGS[t["underlying"]], t["endian"])
    if k == "color":
        return (t["enc"], None)
    raise ValueError(f"not scalar wire type: {t}")


def mem_rust_type(t: dict[str, Any]) -> str:
    k = t["k"]
    if k == "prim":
        return PRIM_RUST[t["name"]]
    if k == "alias":
        return PRIM_RUST[t["prim"]]
    if k == "enum":
        return enum_rust_underlying(t["underlying"])
    if k == "color":
        return "i32"
    if k == "builtin":
        if t["name"] == "UUID":
            return "Uuid"
        if t["name"] == "CompoundTag":
            return "RawNbt"
        return "RawNbtData"
    raise ValueError(f"no scalar rust type for {t}")


def read_scalar_expr(t: dict[str, Any]) -> tuple[str, str]:
    k = t["k"]
    if k == "builtin" and t["name"] == "UUID":
        return ("Uuid::read(r)?", "Uuid")
    if k == "prim" and t["name"] in ("str", "bytes"):
        return (f"r.{t['name']}()?", PRIM_RUST[t["name"]])
    enc, endian = wire_enc_of(t)
    c = codec_method(enc, endian)
    wty = PRIM_RUST[enc]
    mty = mem_rust_type(t)
    if wty == mty:
        return (f"r.{c}()?", mty)
    return (cast_expr(f"r.{c}()?", wty, mty), mty)


def write_scalar_stmt(t: dict[str, Any], expr: str, expr_ty: str) -> str:
    k = t["k"]
    if k == "builtin" and t["name"] == "UUID":
        return f"({expr}).write(w);"
    if k == "prim" and t["name"] in ("str", "bytes"):
        if expr_ty == "str_lit":
            return f"w.str_raw({expr});"
        if expr_ty == "bytes_raw":
            return f"w.bytes({expr});"
        return f"w.{t['name']}({expr});"
    enc, endian = wire_enc_of(t)
    c = codec_method(enc, endian)
    wty = PRIM_RUST[enc]
    return f"w.{c}({cast_expr(expr, expr_ty, wty)});"


def canonical_skip(t: dict[str, Any] | None, structs: dict[str, Any], stack: frozenset[str] = frozenset()) -> Any:
    if t is None:
        return ["none"]
    k = t["k"]
    if k == "prim":
        enc = t["enc"] or t["name"]
        if enc in FIXED_WIDTH:
            return ["fixed", FIXED_WIDTH[enc]]
        if enc in ("varint32", "uvarint32"):
            return ["uv32"]
        if enc in ("varint64", "uvarint64"):
            return ["uv64"]
        if enc in ("str", "bytes"):
            return ["bytes"]
        raise ValueError(enc)
    if k == "alias":
        if t["name"] == "ActorRuntimeID":
            return ["id_rt_uv64"]
        if t["name"] == "ActorUniqueID":
            enc = t["enc"] or t["prim"]
            return ["id_uq", enc]
        return canonical_skip({"k": "prim", "name": t["prim"], "enc": t["enc"], "endian": None}, structs, stack)
    if k == "builtin":
        if t["name"] == "UUID":
            return ["fixed", 16]
        if t["name"] == "CompoundTag":
            return ["nbt"]
        if t["name"] == "CompoundTagData":
            return ["nbt_data"]
        if t["name"] == "DynamicValue":
            return ["dynamic"]
        raise ValueError(t["name"])
    if k == "color":
        return ["fixed", 4]
    if k == "enum":
        enc = t["enc"] or ENUM_ENCODINGS[t["underlying"]]
        return canonical_skip({"k": "prim", "name": enc, "enc": None, "endian": t["endian"]}, structs, stack)
    if k == "enum_name":
        return ["bytes"]
    if k == "bitset":
        return ["bitset", t["width"]]
    if k == "literal":
        return ["lit", t["value"]]
    if k == "opt":
        return ["opt", canonical_skip(t["elem"], structs, stack)]
    if k == "list":
        return ["list", t["prefix"]["name"], t["prefix"]["endian"], min_size_ir(t["elem"], structs, stack), canonical_skip(t["elem"], structs, stack)]
    if k == "array":
        return ["array", t["size"], canonical_skip(t["elem"], structs, stack)]
    if k == "map":
        ms = min_size_ir(t["key"], structs, stack) + min_size_ir(t["value"], structs, stack)
        return ["map", ms, canonical_skip(t["key"], structs, stack), canonical_skip(t["value"], structs, stack)]
    if k == "variant":
        return ["variant", [canonical_skip(c["type"], structs, stack) for c in t["cases"]]]
    if k == "struct":
        ref = t["ref"]
        if ref in stack:
            return ["rec", ref]
        s = structs[ref]
        if ref == "DataItemEntry":
            return ["DataItemEntry", canonical_struct_fields(s, structs, stack | {ref})]
        fields_c = canonical_struct_fields(s, structs, stack | {ref})
        if all(fc[0] is None and fc[1][0] == "fixed" for fc in fields_c):
            return ["fixed", sum(fc[1][1] for fc in fields_c)]
        return ["struct", fields_c]
    raise ValueError(k)


def collect_when_refs(expr: dict[str, Any] | None, out: set[int]) -> None:
    if expr is None:
        return
    if expr["k"] == "field":
        out.add(expr["index"])
    elif expr["k"] == "not":
        collect_when_refs(expr["e"], out)
    elif expr["k"] == "bin":
        collect_when_refs(expr["l"], out)
        collect_when_refs(expr["r"], out)


def canonical_struct_fields(s: dict[str, Any], structs: dict[str, Any], stack: frozenset[str]) -> list[Any]:
    referenced: set[int] = set()
    for f in s["fields"]:
        collect_when_refs(f["when"], referenced)
    items = []
    for idx, f in enumerate(s["fields"]):
        if idx in referenced:
            enc, endian = wire_enc_of(f["type"])
            ft_c = ["keep", idx, enc, endian]
        else:
            ft_c = canonical_skip(f["type"], structs, stack)
        for _ in range(f["copies"]):
            items.append([f["when"], ft_c])
    return items


def canon_carries_ids(c: Any) -> bool:
    tag = c[0]
    if tag in ("id_rt_uv64", "id_uq", "DataItemEntry"):
        return True
    if tag in ("none", "fixed", "uv32", "uv64", "bytes", "nbt", "nbt_data", "dynamic", "bitset", "lit", "keep", "rec"):
        return False
    if tag == "opt":
        return canon_carries_ids(c[1])
    if tag == "list":
        return canon_carries_ids(c[4])
    if tag == "array":
        return canon_carries_ids(c[2])
    if tag == "map":
        return canon_carries_ids(c[2]) or canon_carries_ids(c[3])
    if tag == "variant":
        return any(canon_carries_ids(x) for x in c[1])
    if tag == "struct":
        return any(canon_carries_ids(fc[1]) for fc in c[1])
    raise ValueError(tag)


def trim_trailing_non_id(canon: Any) -> Any:
    if canon[0] != "struct":
        return canon
    fields = canon[1]
    last_id = -1
    for idx, (_when_e, ft) in enumerate(fields):
        if canon_carries_ids(ft):
            last_id = idx
    if last_id < 0 or last_id + 1 >= len(fields):
        return canon
    return ("struct", fields[: last_id + 1])


def check_data_item_entry(ir: dict[str, Any]) -> str:
    proto = ir["protocol"]
    structs = ir["structs"]
    if "DataItemEntry" not in structs:
        sys.stderr.write(f"gate error: v{proto} missing DataItemEntry\n")
        sys.exit(3)
    die = structs["DataItemEntry"]
    if len(die["fields"]) < 2:
        sys.stderr.write(f"gate error: v{proto} DataItemEntry has < 2 fields\n")
        sys.exit(3)
    f0 = die["fields"][0]["type"]
    if f0["k"] != "prim" or (f0["enc"] or f0["name"]) != "uvarint32":
        sys.stderr.write(f"gate error: v{proto} DataItemEntry first field is not uvarint32\n")
        sys.exit(3)
    f1 = die["fields"][1]["type"]
    if f1["k"] != "variant":
        sys.stderr.write(f"gate error: v{proto} DataItemEntry second field is not variant\n")
        sys.exit(3)
    int64_cases = [
        (i, c)
        for i, c in enumerate(f1["cases"])
        if c["type"] is not None and c["type"]["k"] == "struct" and c["type"]["ref"] == "DataItemInt64Payload"
    ]
    if len(int64_cases) != 1:
        sys.stderr.write(f"gate error: v{proto} DataItemEntry has {len(int64_cases)} DataItemInt64Payload cases\n")
        sys.exit(3)
    pstruct = structs["DataItemInt64Payload"]
    val_fields = [f for f in pstruct["fields"] if f["type"]["k"] != "literal"]
    if len(val_fields) != 1 or val_fields[0]["type"]["k"] != "prim" or (val_fields[0]["type"]["enc"] or val_fields[0]["type"]["name"]) != "varint64":
        sys.stderr.write(f"gate error: v{proto} DataItemInt64Payload value is not varint64\n")
        sys.exit(3)
    return hash12(canonical_skip({"k": "struct", "ref": "DataItemEntry"}, structs))
