import collections
import pathlib
import sys
from typing import Any

from .types import BUILTIN_MIN, ENUM_ENCODINGS, UNIQUE_ID_ENCODINGS


def lower_version(bpc_root: pathlib.Path, pkg: Any, schema: Any, protocol: int, names: list[str]) -> dict[str, Any]:
    from bedrock_protocol_compiler.descriptor import (
        AliasRef,
        Array,
        Binary,
        Bitset,
        BuiltinRef,
        Color,
        Enum,
        EnumName,
        EnumRef,
        FieldRef,
        Int,
        List,
        Literal,
        Map,
        MemberRef,
        Not,
        Optional,
        Primitive,
        StructRef,
        Variant,
    )
    from bedrock_protocol_compiler.schema import qualified

    release_nums = {r.number for r in pkg.releases}
    if protocol not in release_nums:
        sys.stderr.write(f"schema error: protocol {protocol} not in bpc releases\n")
        sys.exit(1)
    eff_candidates = [sv for sv in schema.versions if sv <= protocol]
    if not eff_candidates:
        sys.stderr.write(f"schema error: no schema version <= {protocol}\n")
        sys.exit(1)
    eff_ver = max(eff_candidates)
    pkts = schema.packets(eff_ver)
    if not pkts:
        sys.stderr.write(f"schema error: schema.packets({eff_ver}) is empty for protocol {protocol}\n")
        sys.exit(1)

    def sname(fam: Any) -> str:
        return qualified(fam).replace(".", "")

    structs_ir: dict[str, dict[str, Any]] = {}
    enums_ir: dict[str, dict[str, Any]] = {}
    seen_enc: set[Any] = set()

    def reg_enum(e: Enum) -> str:
        qn = qualified(e)
        if qn in enums_ir:
            return qn
        shape = schema.live[e, eff_ver]
        nums = schema.numbers_at(e, eff_ver)
        members = {m.name: nums[m.name] for m in shape.members}
        canonical_order = sorted(
            shape.members,
            key=lambda m: (not isinstance(m.value, (MemberRef, Binary)), m.synonym),
        )
        wire_names = []
        seen_num: set[int] = set()
        for m in canonical_order:
            num = nums[m.name]
            if num not in seen_num:
                seen_num.add(num)
                wire_names.append([num, m.encoded_name])
        parse_names = []
        seen_low: set[str] = set()
        for m in shape.members:
            low = m.encoded_name.lower()
            if low not in seen_low:
                seen_low.add(low)
                parse_names.append([low, nums[m.name]])
        enums_ir[qn] = {
            "name": sname(e),
            "underlying": shape.underlying.name,
            "members": members,
            "wire_names": wire_names,
            "parse_names": parse_names,
        }
        return qn

    def lower_expr(expr: Any, enc: Any, field_index: dict[str, int]) -> dict[str, Any] | None:
        if expr is None:
            return None
        if isinstance(expr, FieldRef):
            if expr.name not in field_index:
                sys.stderr.write(f"schema error: v{protocol} when references unknown field {expr.name}\n")
                sys.exit(1)
            return {"k": "field", "index": field_index[expr.name]}
        if isinstance(expr, MemberRef):
            reg_enum(expr.enum)
            return {"k": "int", "value": schema.numbers_at(expr.enum, eff_ver)[expr.name]}
        if isinstance(expr, Int):
            return {"k": "int", "value": expr.value}
        if isinstance(expr, Not):
            return {"k": "not", "e": lower_expr(expr.operand, enc, field_index)}
        if isinstance(expr, Binary):
            return {
                "k": "bin",
                "op": expr.operator,
                "l": lower_expr(expr.left, enc, field_index),
                "r": lower_expr(expr.right, enc, field_index),
            }
        sys.stderr.write(f"schema error: v{protocol} unsupported expr {expr}\n")
        sys.exit(1)

    def case_names_for(var: Variant) -> list[str]:
        res = []
        used: collections.Counter[str] = collections.Counter()
        for idx, c in enumerate(var.cases):
            if c is None:
                nm = "None"
            elif isinstance(c, StructRef):
                nm = c.struct.name
            else:
                nm = f"Case{idx}"
            used[nm] += 1
            res.append(nm if used[nm] == 1 else f"{nm}{used[nm]}")
        return res

    def lower_type(t: Any, enc: Any, path: str) -> dict[str, Any] | None:
        if t is None:
            return None
        if isinstance(t, Primitive):
            return {"k": "prim", "name": t.name, "enc": t.encoded, "endian": t.endian}
        if isinstance(t, AliasRef):
            eff_enc = t.encoded or t.alias.primitive.name
            if t.alias.name == "ActorRuntimeID" and eff_enc != "uvarint64":
                sys.stderr.write(f"gate error: v{protocol} {path} ActorRuntimeID has encoding {eff_enc}\n")
                sys.exit(3)
            if t.alias.name == "ActorUniqueID" and eff_enc not in UNIQUE_ID_ENCODINGS:
                sys.stderr.write(f"gate error: v{protocol} {path} ActorUniqueID has unsupported encoding {eff_enc}\n")
                sys.exit(3)
            return {"k": "alias", "name": t.alias.name, "prim": t.alias.primitive.name, "enc": t.encoded}
        if isinstance(t, BuiltinRef):
            if t.builtin.name not in BUILTIN_MIN:
                sys.stderr.write(f"schema error: v{protocol} {path} unknown builtin {t.builtin.name}\n")
                sys.exit(1)
            return {"k": "builtin", "name": t.builtin.name}
        if isinstance(t, Color):
            if t.encoded != "int32":
                sys.stderr.write(f"schema error: v{protocol} {path} unsupported color enc {t.encoded}\n")
                sys.exit(1)
            return {"k": "color", "enc": t.encoded}
        if isinstance(t, StructRef):
            if t.excluded is not None or t.args is not None or t.encoded is not None:
                sys.stderr.write(f"schema error: v{protocol} {path} unsupported StructRef\n")
                sys.exit(1)
            ch = enc.reached[t]
            nm = lower_struct(ch)
            return {"k": "struct", "ref": nm}
        if isinstance(t, EnumRef):
            qn = reg_enum(t.enum)
            u = schema.live[t.enum, eff_ver].underlying.name
            return {"k": "enum", "enum": qn, "underlying": u, "enc": t.encoded, "endian": t.endian}
        if isinstance(t, EnumName):
            qn = reg_enum(t.enum)
            return {"k": "enum_name", "enum": qn}
        if isinstance(t, Optional):
            return {"k": "opt", "elem": lower_type(t.element, enc, path + "?")}
        if isinstance(t, List):
            if t.count is not None or t.prefix is None:
                sys.stderr.write(f"schema error: v{protocol} {path} unsupported List\n")
                sys.exit(1)
            return {
                "k": "list",
                "prefix": {"name": t.prefix.name, "endian": t.prefix.endian},
                "elem": lower_type(t.element, enc, path + "[]"),
            }
        if isinstance(t, Array):
            return {"k": "array", "size": t.size, "elem": lower_type(t.element, enc, path + f"[{t.size}]")}
        if isinstance(t, Map):
            return {
                "k": "map",
                "key": lower_type(t.key, enc, path + ".key"),
                "value": lower_type(t.value, enc, path + ".val"),
            }
        if isinstance(t, Variant):
            cnames = case_names_for(t)
            cases = []
            for cn, c in zip(cnames, t.cases):
                cases.append({"name": cn, "type": lower_type(c, enc, f"{path}#{cn}")})
            return {"k": "variant", "cases": cases}
        if isinstance(t, Literal):
            val = t.value
            if isinstance(val, bool):
                return {"k": "literal", "value": {"bool": val}}
            if isinstance(val, str):
                return {"k": "literal", "value": {"str": val}}
            if isinstance(val, MemberRef):
                reg_enum(val.enum)
                u = schema.live[val.enum, eff_ver].underlying.name
                return {"k": "literal", "value": {"int": schema.number(enc, val), "enc": ENUM_ENCODINGS[u]}}
            sys.stderr.write(f"schema error: v{protocol} {path} unsupported literal {val}\n")
            sys.exit(1)
        if isinstance(t, Bitset):
            reg_enum(t.width.enum)
            return {"k": "bitset", "width": schema.number(enc, t.width)}
        sys.stderr.write(f"schema error: v{protocol} {path} unsupported type {t}\n")
        sys.exit(1)

    def lower_struct(enc: Any) -> str:
        nm = sname(enc.model.family)
        if enc in seen_enc:
            return nm
        seen_enc.add(enc)
        fidx: dict[str, int] = {}
        fields = []
        for idx, f in enumerate(enc.fields):
            copies = 1
            if f.duplicate is not None:
                if not isinstance(f.duplicate, Int):
                    sys.stderr.write(f"schema error: v{protocol} {nm}.{f.name} non-int duplicate\n")
                    sys.exit(1)
                copies = f.duplicate.value
            when_ir = lower_expr(f.when, enc, fidx)
            ft = lower_type(f.type, enc, f"{nm}.{f.name}")
            fields.append({"name": f.name, "type": ft, "when": when_ir, "copies": copies})
            fidx[f.name] = idx
        structs_ir[nm] = {"name": nm, "fields": fields}
        return nm

    packets_ir: dict[str, dict[str, Any]] = {}
    for pid in sorted(pkts):
        if pid >= 1024:
            sys.stderr.write(f"gate error: v{protocol} packet id {pid} >= 1024\n")
            sys.exit(3)
        enc = pkts[pid]
        nm = lower_struct(enc)
        packets_ir[nm] = {"id": pid, "struct": nm}

    for extra_enum in (
        "ActorDataIDs",
        "PacketCompressionAlgorithm",
        "PlayerRespawnState",
        "BossEventUpdateType",
        "PlayerActionType",
        "ActorLinkType",
        "MobEffectPacket.Event",
        "SpawnPositionType",
        "PlayStatus",
        "DisconnectFailReason",
        "GameType",
        "ContainerType",
        "SctpRecoveryProfile",
        "TextPacketType",
        "ServerboundLoadingScreenPacketType",
        "ActorEvent",
        "HudVisibility",
        "SetTitlePacket.TitleType",
        "PlayerListPacketType",
    ):
        for fam in schema.order:
            if isinstance(fam, Enum) and qualified(fam) == extra_enum and (fam, eff_ver) in schema.live:
                reg_enum(fam)

    return {
        "protocol": protocol,
        "schema_version": eff_ver,
        "names": names,
        "packets": packets_ir,
        "structs": structs_ir,
        "enums": enums_ir,
    }
