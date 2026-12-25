import collections
import re
import sys
from typing import Any

from .types import (
    PRIM_RUST,
    codec_method,
    fmt_int_lit,
    hash12,
    mem_rust_type,
    screaming,
    write_scalar_stmt,
)


def parse_param_type(ty: str) -> tuple[str, str]:
    if ty == "str":
        return ("&BStr", "str")
    if ty == "bytes":
        return ("&Bytes", "bytes")
    if ty == "slice":
        return ("&[u8]", "slice")
    if ty == "opt_bytes":
        return ("Option<&Bytes>", "opt_bytes")
    if ty == "vec3":
        return ("(f32, f32, f32)", "vec3")
    if ty == "blockpos":
        return ("(i32, i32, i32)", "blockpos")
    if ty.startswith("list:"):
        inner = ty[5:]
        return (f"&[{inner}]", ty)
    return (ty, ty)


def build_encoder_for_version(
    ir: dict[str, Any],
    enc_name: str,
    cfg: dict[str, Any],
    enc_structs: dict[str, dict[str, str]],
) -> tuple[str, list[str]]:
    structs = ir["structs"]
    enums = ir["enums"]
    pkt_name = cfg["packet"]
    mode = cfg.get("mode", "full")
    if pkt_name not in ir["packets"]:
        sys.stderr.write(f"config error: encoder {enc_name} packet {pkt_name} missing in v{ir['protocol']}\n")
        sys.exit(2)
    root_s = structs[ir["packets"][pkt_name]["struct"]]
    params_map = {p["name"]: parse_param_type(p["type"]) for p in cfg["params"]}
    bind: dict[str, str] = dict(cfg.get("bind", {}))
    bind_if_present: dict[str, str] = dict(cfg.get("bind_if_present", {}))
    used_binds: set[str] = set()

    def lookup_bind(path: str) -> str | None:
        if path in bind:
            used_binds.add(path)
            return bind[path]
        if path in bind_if_present:
            return bind_if_present[path]
        return None

    def resolve_const_expr(val_str: str, t: dict[str, Any]) -> tuple[str, str]:
        if val_str == "true":
            return ("true", "bool")
        if val_str == "false":
            return ("false", "bool")
        if val_str.startswith('"') and val_str.endswith('"'):
            return (f"b{val_str}", "str_lit")
        if re.fullmatch(r"-?\d+\.\d+", val_str):
            return (f"{val_str}f32", "f32")
        if re.fullmatch(r"-?\d+", val_str):
            mty = mem_rust_type(t)
            return (fmt_int_lit(int(val_str), mty), mty)
        if "." in val_str:
            ename, member = val_str.rsplit(".", 1)
            if ename not in enums or member not in enums[ename]["members"]:
                sys.stderr.write(f"config error: encoder {enc_name} v{ir['protocol']} unknown enum const {val_str}\n")
                sys.exit(2)
            num = enums[ename]["members"][member]
            mty = mem_rust_type(t)
            return (fmt_int_lit(num, mty), mty)
        sys.stderr.write(f"config error: encoder {enc_name} bad const '{val_str}'\n")
        sys.exit(2)

    def emit_value(t: dict[str, Any], path: str, elem_var: str | None, elem_ty: str | None) -> list[str]:
        b = lookup_bind(path)
        k = t["k"]

        if b is not None and b.startswith("raw:"):
            pname = b[4:]
            return [f"w.put_slice({pname}.as_slice());"]

        if b is not None and b.startswith("rawopt:"):
            pname = b[7:]
            return [
                f"w.bool({pname}.is_some());",
                f"if let Some(raw_b) = {pname} {{ w.put_slice(raw_b.as_slice()); }}",
            ]

        if k == "literal":
            v = t["value"]
            if "bool" in v:
                return [f"w.bool({'true' if v['bool'] else 'false'});"]
            if "str" in v:
                return [f'w.str_raw(b"{v["str"]}");']
            enc = v["enc"]
            return [f"w.{codec_method(enc, None)}({fmt_int_lit(v['int'], PRIM_RUST[enc])});"]

        if k == "opt":
            if b is None:
                return ["w.bool(false);"]
            if b == "some":
                lines = ["w.bool(true);"]
                lines.extend(emit_value(t["elem"], path, elem_var, elem_ty))
                return lines
            if b.startswith("some:"):
                sub_b = b[5:]
                lines = ["w.bool(true);"]
                lines.extend(emit_bound_scalar_or_val(t["elem"], sub_b, elem_var, elem_ty))
                return lines
            sys.stderr.write(f"config error: encoder {enc_name} bad opt bind '{b}' at {path}\n")
            sys.exit(2)

        if k == "list":
            pc = codec_method(t["prefix"]["name"], t["prefix"]["endian"])
            if b is None:
                return [f"w.{pc}(0);"]
            if b.startswith("listof:"):
                pname = b[7:]
                _, ptag = params_map[pname]
                assert ptag.startswith("list:")
                inner_ty = ptag[5:]
                lines = [
                    f"w.{pc}(crate::rt::trunc_u32({pname}.len()));",
                    f"for item in {pname} {{",
                ]
                sub = emit_value(t["elem"], path + "[]", "item", inner_ty)
                lines.extend("    " + s for s in sub)
                lines.append("}")
                return lines
            sys.stderr.write(f"config error: encoder {enc_name} bad list bind '{b}' at {path}\n")
            sys.exit(2)

        if k == "map":
            if b is None:
                return ["w.uvarint32(0);"]
            sys.stderr.write(f"config error: encoder {enc_name} unsupported map bind '{b}' at {path}\n")
            sys.exit(2)

        if k == "variant":
            if b is None or not b.startswith("case:"):
                sys.stderr.write(f"config error: encoder {enc_name} v{ir['protocol']} unbound variant at '{path}'\n")
                sys.exit(2)
            cname = b[5:]
            matches = [(i, c) for i, c in enumerate(t["cases"]) if c["name"] == cname]
            if not matches:
                sys.stderr.write(f"config error: encoder {enc_name} v{ir['protocol']} unknown case '{cname}' at '{path}'\n")
                sys.exit(2)
            ci, c = matches[0]
            lines = [f"w.uvarint32({ci});"]
            if c["type"] is not None:
                lines.extend(emit_value(c["type"], f"{path}#{cname}", elem_var, elem_ty))
            return lines

        if k == "struct":
            s = structs[t["ref"]]
            if b is not None and b.startswith("param:"):
                pname = b[6:]
                _, ptag = params_map[pname]
                if ptag in ("vec3", "blockpos"):
                    lines = []
                    for fi, sf in enumerate(s["fields"]):
                        ft_ty = mem_rust_type(sf["type"])
                        lines.append(write_scalar_stmt(sf["type"], f"{pname}.{fi}", ft_ty))
                    return lines
                sys.stderr.write(f"config error: encoder {enc_name} struct param '{pname}' type {ptag} at {path}\n")
                sys.exit(2)
            fields_to_emit = s["fields"]
            if path == "" and mode == "prefix":
                last_bound = -1
                for idx, sf in enumerate(fields_to_emit):
                    fn = sf["name"]
                    if fn in bind or any(
                        bk.startswith(fn + ".") or bk.startswith(fn + "[") or bk.startswith(fn + "#")
                        for bk in bind
                    ):
                        last_bound = idx
                fields_to_emit = fields_to_emit[: last_bound + 1]
            lines = []
            for sf in fields_to_emit:
                sub_path = f"{path}.{sf['name']}" if path else sf["name"]
                for _ in range(sf["copies"]):
                    lines.extend(emit_value(sf["type"], sub_path, elem_var, elem_ty))
            return lines

        if k == "array":
            if b is not None:
                sys.stderr.write(f"config error: encoder {enc_name} array bind not supported at {path}\n")
                sys.exit(2)
            sub = emit_value(t["elem"], path + "[]", elem_var, elem_ty)
            return sub * t["size"]

        if b is not None:
            return emit_bound_scalar_or_val(t, b, elem_var, elem_ty)

        if k == "prim":
            if t["name"] == "bool":
                return ["w.bool(false);"]
            if t["name"] == "float":
                return ["w.f32(0.0f32);"]
            if t["name"] == "double":
                return ["w.f64(0.0f64);"]
            if t["name"] == "str":
                return ['w.str_raw(b"");']
            if t["name"] == "bytes":
                return ["w.uvarint32(0);"]
            enc, endian = t["enc"] or t["name"], t["endian"]
            return [f"w.{codec_method(enc, endian)}(0);"]
        if k in ("alias", "enum", "color"):
            from .types import wire_enc_of
            enc, endian = wire_enc_of(t)
            return [f"w.{codec_method(enc, endian)}(0);"]
        if k == "builtin" and t["name"] == "UUID":
            return ["w.u64(0);", "w.u64(0);"]
        if k == "builtin" and t["name"] == "CompoundTag":
            return ["w.u8(0);"]
        if k == "enum_name":
            return ['w.str_raw(b"");']
        sys.stderr.write(f"config error: encoder {enc_name} cannot default {t} at {path}\n")
        sys.exit(2)

    def emit_bound_scalar_or_val(t: dict[str, Any], b: str, elem_var: str | None, elem_ty: str | None) -> list[str]:
        if b.startswith("param:"):
            pname = b[6:]
            _, ptag = params_map[pname]
            if ptag == "str":
                return [write_scalar_stmt(t, pname, "str")]
            if ptag == "bytes":
                return [write_scalar_stmt(t, pname, "bytes_raw")]
            return [write_scalar_stmt(t, pname, ptag)]
        if b.startswith("const:"):
            expr, ety = resolve_const_expr(b[6:], t)
            return [write_scalar_stmt(t, expr, ety)]
        if b == "elem":
            assert elem_var is not None and elem_ty is not None
            if elem_ty == "Uuid":
                return [f"{elem_var}.write(w);"]
            if elem_ty == "BStr":
                return [write_scalar_stmt(t, elem_var, "str")]
            return [write_scalar_stmt(t, f"*{elem_var}", elem_ty)]
        if b.startswith("elem:"):
            idx = int(b[5:])
            assert elem_var is not None and elem_ty is not None
            assert elem_ty.startswith("(") and elem_ty.endswith(")")
            parts = [p.strip() for p in elem_ty[1:-1].split(",")]
            pt = parts[idx]
            if pt == "Uuid":
                return [f"{elem_var}.{idx}.write(w);"]
            if pt == "BStr":
                return [write_scalar_stmt(t, f"&{elem_var}.{idx}", "str")]
            return [write_scalar_stmt(t, f"{elem_var}.{idx}", pt)]
        if b.startswith("elem."):
            fname = b[5:]
            assert elem_var is not None and elem_ty is not None
            if elem_ty not in enc_structs or fname not in enc_structs[elem_ty]:
                sys.stderr.write(f"config error: encoder {enc_name} unknown field '{fname}' on {elem_ty}\n")
                sys.exit(2)
            ft = enc_structs[elem_ty][fname]
            if ft == "Uuid":
                return [f"{elem_var}.{fname}.write(w);"]
            if ft == "BStr":
                return [write_scalar_stmt(t, f"&{elem_var}.{fname}", "str")]
            if ft == "Bytes":
                return [write_scalar_stmt(t, f"&{elem_var}.{fname}", "bytes_raw")]
            return [write_scalar_stmt(t, f"{elem_var}.{fname}", ft)]
        sys.stderr.write(f"config error: encoder {enc_name} bad binding '{b}'\n")
        sys.exit(2)

    stmts = emit_value({"k": "struct", "ref": root_s["name"]}, "", None, None)
    if mode == "prefix" and "tail" in params_map:
        stmts.append("w.put_slice(tail);")
    missing = set(bind.keys()) - used_binds
    if missing:
        sys.stderr.write(f"config error: encoder {enc_name} v{ir['protocol']} unused bind keys: {sorted(missing)}\n")
        sys.exit(2)
    eh = hash12({"params": cfg["params"], "mode": mode, "stmts": stmts})
    return eh, stmts


def emit_encode_rt(
    irs: list[dict[str, Any]],
    enc_structs_cfg: dict[str, Any],
    enc_impls: dict[str, tuple[dict[str, Any], dict[str, list[str]], dict[int, str]]],
) -> str:
    e_lines = [
        "use crate::ids;",
        "use crate::version::ProtocolVersion;",
        "use endgate_wire::{BStr, Bytes, Uuid, Wire, Writer};",
        "",
    ]
    for sname in sorted(enc_structs_cfg):
        scfg = enc_structs_cfg[sname]
        e_lines.append("#[derive(Clone, Drop, PartialEq, Eq)]")
        e_lines.append(f"pub struct {sname} {{")
        for f in scfg["fields"]:
            e_lines.append(f"    pub {f['name']}: {f['type']},")
        e_lines.append("}")
        e_lines.append("")

    for ename in sorted(enc_impls):
        ecfg, bodies, vmap = enc_impls[ename]
        pkt_const = screaming(ecfg["packet"])
        custom_header = ecfg.get("header") == "param"
        sig_params = []
        call_args = []
        if custom_header:
            sig_params.append("header: u32")
            call_args.append("header")
        body_sig_params = []
        body_call_args = []
        for p in ecfg["params"]:
            rty, _ = parse_param_type(p["type"])
            sig_params.append(f"{p['name']}: {rty}")
            call_args.append(p["name"])
            body_sig_params.append(f"{p['name']}: {rty}")
            body_call_args.append(p["name"])
        hdr_stmt = "    w.uvarint32(header);" if custom_header else f"    w.uvarint32(ids::{pkt_const});"
        all_sig = ", ".join(["v: ProtocolVersion"] + sig_params)
        if len(bodies) == 1:
            stmts = next(iter(bodies.values()))
            v_param = "_v: ProtocolVersion"
            sig_s = ", ".join([v_param] + sig_params)
            e_lines.append(f"pub fn encode_{ename}({sig_s}) -> Bytes {{")
            e_lines.append("    let mut buf = Writer::new();")
            e_lines.append("    let w = &mut buf;")
            e_lines.append(hdr_stmt)
            for s in stmts:
                e_lines.append("    " + s)
            e_lines.append("    buf.into_bytes()")
            e_lines.append("}")
            e_lines.append("")
        else:
            for eh, stmts in sorted(bodies.items()):
                esig = ", ".join(["w: &mut Writer"] + body_sig_params)
                e_lines.append(f"fn enc_{eh}({esig}) {{")
                for s in stmts:
                    e_lines.append("    " + s)
                e_lines.append("}")
                e_lines.append("")
            e_lines.append(f"pub fn encode_{ename}({all_sig}) -> Bytes {{")
            e_lines.append("    let mut w = Writer::new();")
            e_lines.append(hdr_stmt)
            e_lines.append("    match v {")
            grouped: dict[str, list[int]] = collections.defaultdict(list)
            for ir in irs:
                grouped[vmap[ir["protocol"]]].append(ir["protocol"])
            cargs = ", ".join(["&mut w"] + body_call_args)
            for eh, ps in sorted(grouped.items()):
                pat = " | ".join(f"ProtocolVersion::V{p}" for p in ps)
                e_lines.append(f"        {pat} => enc_{eh}({cargs}),")
            e_lines.append("    }")
            e_lines.append("    w.into_bytes()")
            e_lines.append("}")
            e_lines.append("")
    return "\n".join(e_lines)
