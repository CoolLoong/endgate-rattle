from typing import Any

from .types import (
    PRIM_RUST,
    codec_method,
    const_ident,
    enum_rust_underlying,
    field_ident,
    fmt_int_lit,
    hash12,
    min_size_ir,
    read_scalar_expr,
    write_scalar_stmt,
)


def emit_commands_rt(irs: list[dict[str, Any]]) -> str:
    layouts: dict[str, tuple[dict[str, Any], list[int]]] = {}
    ver_to_hash: dict[int, str] = {}
    for ir in irs:
        structs = ir["structs"]
        closure_structs: dict[str, Any] = {}
        closure_enums: dict[str, Any] = {}

        def walk_t(t: dict[str, Any] | None) -> None:
            if t is None:
                return
            k = t["k"]
            if k == "struct":
                ref = t["ref"]
                if ref not in closure_structs:
                    closure_structs[ref] = structs[ref]
                    for f in structs[ref]["fields"]:
                        walk_t(f["type"])
            elif k in ("enum", "enum_name"):
                closure_enums[t["enum"]] = ir["enums"][t["enum"]]
            elif k in ("opt", "list", "array"):
                walk_t(t["elem"])
            elif k == "map":
                walk_t(t["key"])
                walk_t(t["value"])
            elif k == "variant":
                for c in t["cases"]:
                    walk_t(c["type"])

        walk_t({"k": "struct", "ref": "AvailableCommandsPacket"})
        bundle = {"structs": closure_structs, "enums": closure_enums}
        h = hash12(bundle)
        ver_to_hash[ir["protocol"]] = h
        if h not in layouts:
            layouts[h] = (bundle, [])
        layouts[h][1].append(ir["protocol"])

    assert len(layouts) == 1, f"Expected 1 AvailableCommandsPacket layout, got {len(layouts)}"
    _, (bundle, _) = next(iter(layouts.items()))
    cstructs = bundle["structs"]
    cenums = bundle["enums"]

    lines: list[str] = [
        "use crate::ids;",
        "use crate::version::ProtocolVersion;",
        "use endgate_wire::{BStr, Bytes, Error, ErrorKind, Reader, Result, Wire, Writer};",
        "",
    ]

    for qn in sorted(cenums):
        ed = cenums[qn]
        en = ed["name"]
        rty = enum_rust_underlying(ed["underlying"])
        lines.append("#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Default)]")
        lines.append(f"pub struct {en}(pub {rty});")
        lines.append(f"impl {en} {{")
        seen_c: dict[str, int] = {}
        for mn, num in ed["members"].items():
            ci = const_ident(mn)
            if ci in seen_c:
                continue
            seen_c[ci] = num
            lines.append(f"    pub const {ci}: Self = Self({fmt_int_lit(num, rty)});")
        lines.append("    pub fn wire_name(self) -> &'static [u8] {")
        lines.append("        match self.0 {")
        for num, wname in ed["wire_names"]:
            lines.append(f'            {fmt_int_lit(num, rty)} => b"{wname}",')
        lines.append('            _ => b"",')
        lines.append("        }")
        lines.append("    }")
        lines.append("    pub fn from_wire_name(name: &[u8]) -> Option<Self> {")
        for low, num in ed["parse_names"]:
            lines.append(f'        if crate::rt::eq_ascii_ci(name, b"{low}") {{')
            lines.append(f"            return Some(Self({fmt_int_lit(num, rty)}));")
            lines.append("        }")
        lines.append("        None")
        lines.append("    }")
        lines.append("}")

    def cmd_rust_ty(t: dict[str, Any]) -> str:
        k = t["k"]
        if k == "prim":
            return PRIM_RUST[t["name"]]
        if k == "struct":
            return t["ref"]
        if k in ("enum", "enum_name"):
            return cenums[t["enum"]]["name"]
        if k == "list":
            return f"Vec<{cmd_rust_ty(t['elem'])}>"
        raise ValueError(t)

    def cmd_read_expr(t: dict[str, Any]) -> str:
        k = t["k"]
        if k == "prim":
            expr, _ = read_scalar_expr(t)
            return expr
        if k == "struct":
            return f"{t['ref']}::read(r)?"
        if k == "enum_name":
            en = cenums[t["enum"]]["name"]
            return f"{{ let at = r.position(); let raw = r.bytes()?; match {en}::from_wire_name(raw.as_slice()) {{ Some(v) => v, None => return Err(Error::new(ErrorKind::BadEnumName, at)) }} }}"
        if k == "list":
            pc = codec_method(t["prefix"]["name"], t["prefix"]["endian"])
            ms = min_size_ir(t["elem"], cstructs)
            ety = cmd_rust_ty(t["elem"])
            reader_map = {"BStr": "crate::rt::ReadBStr", "u32": "crate::rt::ReadU32", "u8": "crate::rt::ReadU8"}
            rm = reader_map.get(ety, f"Read{ety}")
            return f"{{ let c = r.{pc}()? as u64; let n = r.count(c, {ms})?; crate::rt::read_list_of::<{rm}, {ety}>(r, n)? }}"
        raise ValueError(t)

    def cmd_write_stmts(t: dict[str, Any], place: str, is_ref: bool) -> list[str]:
        k = t["k"]
        if k == "prim":
            if t["name"] in ("str", "bytes"):
                b = place if is_ref else f"&{place}"
                return [f"w.{t['name']}({b});"]
            val = f"*{place}" if is_ref else place
            return [write_scalar_stmt(t, val, PRIM_RUST[t["name"]])]
        if k == "struct":
            return [f"{place}.write(w);"]
        if k == "enum_name":
            return [f"w.str_raw({place}.wire_name());"]
        if k == "list":
            pc = codec_method(t["prefix"]["name"], t["prefix"]["endian"])
            b = place if is_ref else f"&{place}"
            out = [f"w.{pc}(crate::rt::trunc_u32({place}.len()));", f"for e in {b} {{"]
            out.extend("    " + s for s in cmd_write_stmts(t["elem"], "e", True))
            out.append("}")
            return out
        raise ValueError(t)

    for sname in sorted(cstructs):
        s = cstructs[sname]
        lines.append("#[derive(Clone, Drop, PartialEq)]")
        lines.append(f"pub struct {sname} {{")
        for f in s["fields"]:
            lines.append(f"    pub {field_ident(f['name'])}: {cmd_rust_ty(f['type'])},")
        lines.append("}")
        lines.append(f"impl Wire for {sname} {{")
        lines.append("    fn write(&self, w: &mut Writer) {")
        for f in s["fields"]:
            for st in cmd_write_stmts(f["type"], f"self.{field_ident(f['name'])}", False):
                lines.append("        " + st)
        lines.append("    }")
        lines.append("    fn read(r: &mut Reader<'_>) -> Result<Self> {")
        for f in s["fields"]:
            lines.append(f"        let f_{f['name']} = {cmd_read_expr(f['type'])};")
        init = ", ".join(f"{field_ident(f['name'])}: f_{f['name']}" for f in s["fields"])
        lines.append(f"        Ok(Self {{ {init} }})")
        lines.append("    }")
        lines.append("}")
        if sname != "AvailableCommandsPacket":
            lines.append(f"struct Read{sname};")
            lines.append(f"impl crate::rt::ViewRead<{sname}> for Read{sname} {{")
            lines.append(f"    fn read_view_elem(r: &mut Reader<'_>) -> Result<{sname}> {{")
            lines.append(f"        {sname}::read(r)")
            lines.append("    }")
            lines.append("}")

    lines.extend([
        "",
        "#[derive(Clone, Drop, PartialEq)]",
        "pub enum Commands {",
        "    A(AvailableCommandsPacket),",
        "}",
        "",
        "pub fn read_commands(_v: ProtocolVersion, body: &Bytes) -> Result<Commands> {",
        "    let mut r = Reader::new(body);",
        "    let pkt = AvailableCommandsPacket::read(&mut r)?;",
        "    r.finish()?;",
        "    Ok(Commands::A(pkt))",
        "}",
        "",
        "pub fn write_commands(_v: ProtocolVersion, c: &Commands) -> Bytes {",
        "    let mut w = Writer::new();",
        "    w.uvarint32(ids::AVAILABLE_COMMANDS_PACKET);",
        "    match c {",
        "        Commands::A(pkt) => pkt.write(&mut w),",
        "    }",
        "    w.into_bytes()",
        "}",
        "",
    ])
    return "\n".join(lines)
