import collections
import sys
from typing import Any

from .layouts import ShapePool
from .types import (
    canonical_skip,
    codec_method,
    field_ident,
    hash12,
    mem_rust_type,
    min_size_ir,
    read_scalar_expr,
)

SCALAR_LIST_READERS = {
    "BStr": "crate::rt::ReadBStr",
    "u32": "crate::rt::ReadU32",
    "u8": "crate::rt::ReadU8",
}


def parse_path_tokens(spec: str) -> tuple[list[tuple[str, str | None, bool]], str]:
    mod = "val"
    if "@" in spec:
        spec, mod = spec.rsplit("@", 1)
        if mod not in ("span", "raw", "present", "tag", "val_span"):
            sys.stderr.write(f"config error: unknown modifier @{mod} in {spec}\n")
            sys.exit(2)
    tokens = []
    for part in spec.split("."):
        is_list = False
        case_name = None
        if "#" in part:
            part, case_name = part.split("#", 1)
        if part.endswith("[]"):
            is_list = True
            part = part[:-2]
        tokens.append((part, case_name, is_list))
    return tokens, mod


def field_path_ident(spec: str) -> str:
    clean = spec.split("@", 1)[0]
    clean = clean.replace("[]", "").replace("#", "_").replace(".", "_")
    return field_ident(clean)


def view_leaf_rust_type(t: dict[str, Any], structs: dict[str, Any], mod: str) -> str:
    if mod == "span":
        return "(usize, usize)"
    if mod == "val_span":
        return f"({mem_rust_type(t)}, (usize, usize))"
    if mod == "present":
        assert t["k"] == "opt"
        return "bool"
    if mod == "tag":
        assert t["k"] == "variant"
        return "u32"
    if mod == "raw":
        if t["k"] == "opt":
            return "Option<Bytes>"
        return "Bytes"
    if t["k"] == "list":
        elem_ty = mem_rust_type(t["elem"])
        if elem_ty not in SCALAR_LIST_READERS:
            sys.stderr.write(f"config error: unsupported scalar list leaf elem type {elem_ty}\n")
            sys.exit(2)
        return f"Vec<{elem_ty}>"
    if t["k"] == "struct":
        s = structs[t["ref"]]
        elem_tys = [mem_rust_type(f["type"]) for f in s["fields"] if f["type"]["k"] != "literal"]
        return "(" + ", ".join(elem_tys) + ")"
    return mem_rust_type(t)


def is_copy_rust_ty(rty: str) -> bool:
    if rty in ("bool", "u8", "i8", "u16", "i16", "u32", "i32", "u64", "i64", "f32", "f64", "usize", "Uuid"):
        return True
    if rty.startswith("(") and rty.endswith(")"):
        parts = [p.strip() for p in rty[1:-1].split(",")]
        return all(is_copy_rust_ty(p) for p in parts)
    if rty.startswith("Option<") and rty.endswith(">"):
        return is_copy_rust_ty(rty[7:-1])
    return False


def build_view_for_version(
    ir: dict[str, Any],
    pkt_name: str,
    mode: str,
    field_specs: list[str],
    pool: ShapePool,
    elem_defs: dict[str, str],
) -> tuple[str, list[tuple[str, str]], list[str]]:
    structs = ir["structs"]
    if pkt_name not in ir["packets"]:
        sys.stderr.write(f"config error: view packet {pkt_name} missing in v{ir['protocol']}\n")
        sys.exit(2)
    root_s = structs[ir["packets"][pkt_name]["struct"]]

    parsed: list[tuple[str, list[tuple[str, str | None, bool]], str]] = []
    for sp in field_specs:
        toks, mod = parse_path_tokens(sp)
        parsed.append((sp, toks, mod))

    def validate_and_build_tree(
        t: dict[str, Any],
        paths: list[tuple[str, list[tuple[str, str | None, bool]], str]],
        in_opt: bool,
    ) -> tuple[dict[str, Any], list[tuple[str, str]]]:
        if not paths:
            return {"op": "skip", "canon": canonical_skip(t, structs)}, []
        if len(paths) == 1 and len(paths[0][1]) == 0 and not (t["k"] == "variant" and paths[0][2] == "tag"):
            sp, _, mod = paths[0]
            fnm = field_path_ident(sp)
            rty_raw = view_leaf_rust_type(t, structs, mod)
            rty = rty_raw
            if in_opt and not rty.startswith("Option<"):
                rty = f"Option<{rty}>"
            return {
                "op": "leaf",
                "mod": mod,
                "field": fnm,
                "type": t,
                "rty": rty,
                "rty_raw": rty_raw,
                "canon": canonical_skip(t, structs),
            }, [(fnm, rty)]

        k = t["k"]
        if k == "opt":
            sub_node, sub_fields = validate_and_build_tree(t["elem"], paths, True)
            return {"op": "opt", "inner": sub_node, "fields": sub_fields}, sub_fields

        if k == "struct":
            s = structs[t["ref"]]
            fmap = {f["name"]: i for i, f in enumerate(s["fields"])}
            by_field: dict[int, list[tuple[str, list[tuple[str, str | None, bool]], str]]] = collections.defaultdict(list)
            for sp, toks, mod in paths:
                head_name, head_case, head_list = toks[0]
                if head_name not in fmap:
                    sys.stderr.write(f"config error: v{ir['protocol']} {pkt_name} path {sp}: no field '{head_name}' in {t['ref']}\n")
                    sys.exit(2)
                idx = fmap[head_name]
                rest = toks[1:]
                if head_list:
                    by_field[idx].append((sp, [("", head_case, True)] + rest, mod))
                elif head_case is not None:
                    by_field[idx].append((sp, [("", head_case, False)] + rest, mod))
                else:
                    by_field[idx].append((sp, rest, mod))
            children = []
            all_fields: list[tuple[str, str]] = []
            for idx, f in enumerate(s["fields"]):
                if idx in by_field:
                    cnode, cfields = validate_and_build_tree(f["type"], by_field[idx], in_opt)
                    children.append((idx, f, cnode))
                    all_fields.extend(cfields)
                else:
                    children.append((idx, f, {"op": "skip", "canon": canonical_skip(f["type"], structs)}))
            return {"op": "struct", "name": t["ref"], "children": children}, all_fields

        if k == "variant":
            cmap = {c["name"]: i for i, c in enumerate(t["cases"])}
            by_case: dict[int, list[tuple[str, list[tuple[str, str | None, bool]], str]]] = collections.defaultdict(list)
            tag_field: str | None = None
            tag_rty: str | None = None
            for sp, toks, mod in paths:
                if len(toks) == 0 and mod == "tag":
                    tag_field = field_path_ident(sp)
                    tag_rty = "Option<u32>" if in_opt else "u32"
                    continue
                _, cname, is_list = toks[0]
                if cname is None or is_list or cname not in cmap:
                    sys.stderr.write(f"config error: v{ir['protocol']} {pkt_name} path {sp}: invalid variant case '{cname}'\n")
                    sys.exit(2)
                by_case[cmap[cname]].append((sp, toks[1:], mod))
            case_nodes = []
            all_fields = []
            if tag_field is not None and tag_rty is not None:
                all_fields.append((tag_field, tag_rty))
            for ci, c in enumerate(t["cases"]):
                if ci in by_case:
                    if c["type"] is None:
                        sys.stderr.write(f"config error: v{ir['protocol']} {pkt_name}: case {c['name']} is empty\n")
                        sys.exit(2)
                    cnode, cfields = validate_and_build_tree(c["type"], by_case[ci], True)
                    case_nodes.append((ci, c["name"], cnode, cfields))
                    all_fields.extend(cfields)
                else:
                    case_nodes.append((ci, c["name"], {"op": "skip", "canon": canonical_skip(c["type"], structs)}, []))
            return {
                "op": "variant",
                "tag_field": tag_field,
                "cases": case_nodes,
                "fields": all_fields,
            }, all_fields

        if k == "list":
            sub_paths = []
            for sp, toks, mod in paths:
                _, cname, is_list = toks[0]
                assert is_list
                if cname is not None:
                    sub_paths.append((sp, [("", cname, False)] + toks[1:], mod))
                else:
                    sub_paths.append((sp, toks[1:], mod))
            el = t["elem"]
            list_field_name = field_path_ident(paths[0][0].split("[]", 1)[0])
            elem_node, elem_fields = validate_and_build_tree(el, sub_paths, False)
            out_h = hash12(elem_fields)
            sname = f"ViewElem{out_h}"
            if sname not in elem_defs:
                copy_ok = all(is_copy_rust_ty(rty) for _, rty in elem_fields)
                der = "#[derive(Clone, Copy, PartialEq)]" if copy_ok else "#[derive(Clone, Drop, PartialEq)]"
                slines = [der, f"pub struct {sname} {{"]
                for fnm, rty in elem_fields:
                    slines.append(f"    pub {fnm}: {rty},")
                slines.append("}")
                elem_defs[sname] = "\n".join(slines)
            elem_canon = {
                "elem_shape": canonical_skip(el, structs),
                "fields": [(sp, mod) for sp, _, mod in paths],
            }
            rh = hash12(elem_canon)
            rname = f"ReadViewElem{rh}"
            if rname not in elem_defs:
                elem_defs[rname] = emit_view_elem_reader(rname, sname, elem_node, elem_fields)
            return {
                "op": "list",
                "prefix": t["prefix"],
                "min_size": min_size_ir(el, structs),
                "elem_name": sname,
                "reader_name": rname,
                "field": list_field_name,
                "elem_hash": rh,
            }, [(list_field_name, f"Vec<{sname}>")]

        sys.stderr.write(f"config error: v{ir['protocol']} {pkt_name}: cannot descend into {k} for {paths}\n")
        sys.exit(2)

    def emit_read_leaf(node: dict[str, Any], body_var: str) -> list[str]:
        t = node["type"]
        mod = node["mod"]
        fnm = node["field"]
        if mod == "span":
            lines = [f"let {fnm}_at = r.position();"]
            lines.extend(pool.emit_stmts(node["canon"], False))
            lines.append(f"let {fnm} = ({fnm}_at, r.position() - {fnm}_at);")
            return lines
        if mod == "present":
            el_c = canonical_skip(t["elem"], structs)
            lines = [f"let {fnm} = r.bool()?;", f"if {fnm} {{"]
            lines.extend("    " + s for s in pool.emit_stmts(el_c, False))
            lines.append("}")
            return lines
        if mod == "val_span":
            expr, _ = read_scalar_expr(t)
            return [
                f"let {fnm}_at = r.position();",
                f"let {fnm}_v = {expr};",
                f"let {fnm} = ({fnm}_v, ({fnm}_at, r.position() - {fnm}_at));",
            ]
        if mod == "raw":
            if t["k"] == "opt":
                el_c = canonical_skip(t["elem"], structs)
                lines = [f"let {fnm} = if r.bool()? {{", f"    let {fnm}_at = r.position();"]
                lines.extend("    " + s for s in pool.emit_stmts(el_c, False))
                lines.append(f"    Some({body_var}.slice({fnm}_at, r.position()))")
                lines.append("} else { None };")
                return lines
            lines = [f"let {fnm}_at = r.position();"]
            lines.extend(pool.emit_stmts(node["canon"], False))
            lines.append(f"let {fnm} = {body_var}.slice({fnm}_at, r.position());")
            return lines
        if t["k"] == "list":
            pc = codec_method(t["prefix"]["name"], t["prefix"]["endian"])
            ms = min_size_ir(t["elem"], structs)
            ety = mem_rust_type(t["elem"])
            reader_cls = SCALAR_LIST_READERS[ety]
            return [
                f"let {fnm}_c = r.{pc}()? as u64;",
                f"let {fnm}_n = r.count({fnm}_c, {ms})?;",
                f"let {fnm} = crate::rt::read_list_of::<{reader_cls}, {ety}>(r, {fnm}_n)?;",
            ]
        if t["k"] == "struct":
            s = structs[t["ref"]]
            parts = []
            lines = []
            for fi, sf in enumerate(s["fields"]):
                if sf["type"]["k"] == "literal":
                    lines.extend(pool.emit_stmts(canonical_skip(sf["type"], structs), False))
                else:
                    expr, _ = read_scalar_expr(sf["type"])
                    lines.append(f"let {fnm}_{fi} = {expr};")
                    parts.append(f"{fnm}_{fi}")
            lines.append(f"let {fnm} = ({', '.join(parts)});")
            return lines
        expr, _ = read_scalar_expr(t)
        return [f"let {fnm} = {expr};"]

    def leaf_is_already_opt(node: dict[str, Any], target_fnm: str) -> bool:
        op = node["op"]
        if op == "leaf":
            return node["field"] == target_fnm and node["rty_raw"].startswith("Option<")
        if op == "opt":
            return True
        if op == "variant":
            if node.get("tag_field") == target_fnm:
                return False
            return True
        if op == "struct":
            for _, _, cn in node["children"]:
                if leaf_is_already_opt(cn, target_fnm):
                    return True
            return False
        return False

    def emit_node(node: dict[str, Any], body_var: str, is_root_prefix: bool = False) -> list[str]:
        op = node["op"]
        if op == "skip":
            return pool.emit_stmts(node["canon"], False)
        if op == "leaf":
            return emit_read_leaf(node, body_var)
        if op == "list":
            pc = codec_method(node["prefix"]["name"], node["prefix"]["endian"])
            return [
                f"let {node['field']}_c = r.{pc}()? as u64;",
                f"let {node['field']}_n = r.count({node['field']}_c, {node['min_size']})?;",
                f"let {node['field']} = crate::rt::read_list_of::<{node['reader_name']}, {node['elem_name']}>(r, {node['field']}_n)?;",
            ]
        if op == "struct":
            children = node["children"]
            if is_root_prefix:
                last_used = -1
                for i, (_, _, cn) in enumerate(children):
                    if cn["op"] != "skip":
                        last_used = i
                children = children[: last_used + 1]
            lines: list[str] = []
            pending_fixed = 0

            def flush_fix() -> None:
                nonlocal pending_fixed
                if pending_fixed > 0:
                    lines.append(f"r.skip({pending_fixed})?;")
                    pending_fixed = 0

            for _, _, cn in children:
                if cn["op"] == "skip" and cn["canon"][0] == "fixed":
                    pending_fixed += cn["canon"][1]
                    continue
                flush_fix()
                lines.extend(emit_node(cn, body_var, False))
            flush_fix()
            return lines
        if op == "opt":
            flds = node["fields"]
            sub = emit_node(node["inner"], body_var, False)
            fixed: list[str] = []
            for fnm, rty in flds:
                fixed.append(f"let mut out_{fnm}: {rty} = None;")
            fixed.append("if r.bool()? {")
            for s in sub:
                fixed.append("    " + s)
            for fnm, _ in flds:
                if leaf_is_already_opt(node["inner"], fnm):
                    fixed.append(f"    out_{fnm} = {fnm};")
                else:
                    fixed.append(f"    out_{fnm} = Some({fnm});")
            fixed.append("}")
            for fnm, _ in flds:
                fixed.append(f"let {fnm} = out_{fnm};")
            return fixed
        if op == "variant":
            tag_field = node.get("tag_field")
            flds = [(fnm, rty) for fnm, rty in node["fields"] if fnm != tag_field]
            lines = []
            for fnm, rty in flds:
                lines.append(f"let mut out_{fnm}: {rty} = None;")
            if tag_field is not None:
                lines.append(f"let {tag_field} = r.uvarint32()?;")
                lines.append(f"match {tag_field} {{")
            else:
                lines.append("match r.uvarint32()? {")
            for ci, cname, cnode, cfields in node["cases"]:
                lines.append(f"    {ci} => {{")
                sub = emit_node(cnode, body_var, False)
                for s in sub:
                    lines.append("        " + s)
                for fnm, _ in cfields:
                    if leaf_is_already_opt(cnode, fnm):
                        lines.append(f"        out_{fnm} = {fnm};")
                    else:
                        lines.append(f"        out_{fnm} = Some({fnm});")
                lines.append("    }")
            lines.append("    _ => return Err(r.error(ErrorKind::BadVariant)),")
            lines.append("}")
            for fnm, _ in flds:
                lines.append(f"let {fnm} = out_{fnm};")
            return lines
        raise ValueError(op)

    def emit_view_elem_reader(
        rname: str,
        sname: str,
        enode: dict[str, Any],
        efields: list[tuple[str, str]],
    ) -> str:
        lines = [
            f"struct {rname};",
            f"impl crate::rt::ViewRead<{sname}> for {rname} {{",
            f"    fn read_view_elem(r: &mut Reader<'_>) -> Result<{sname}> {{",
        ]
        body_stmts = emit_node(enode, "_body", False)
        for s in body_stmts:
            lines.append("        " + s)
        init = ", ".join(fnm for fnm, _ in efields)
        lines.append(f"        Ok({sname} {{ {init} }})")
        lines.append("    }")
        lines.append("}")
        return "\n".join(lines)

    if mode == "prefix" and not field_specs:
        vh = hash12({"packet": pkt_name, "mode": "prefix", "fields": []})
        return vh, [], []

    root_node, root_fields = validate_and_build_tree({"k": "struct", "ref": root_s["name"]}, parsed, False)
    body_stmts = emit_node(root_node, "raw_body", is_root_prefix=(mode == "prefix"))
    if mode == "full":
        body_stmts.append("r.finish()?;")

    view_key = {
        "packet": pkt_name,
        "mode": mode,
        "fields": root_fields,
        "stmts": body_stmts,
    }
    vh = hash12(view_key)
    return vh, root_fields, body_stmts
