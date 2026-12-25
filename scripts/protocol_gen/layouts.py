import collections
from typing import Any

from .types import UNIQUE_ID_ENCODINGS, canon_carries_ids, codec_method, fmt_int_lit, hash12


class ShapePool:
    def __init__(self) -> None:
        self.shapes: dict[str, Any] = {}
        self.need_skip: set[str] = set()
        self.need_scan: set[str] = set()
        self.bitsets: set[int] = set()
        self.data_items: dict[str, Any] = {}
        self.shape_users: dict[str, set[str]] = collections.defaultdict(set)

    def marker_for(self, c: Any, for_scan: bool) -> str:
        tag = c[0]
        if for_scan and canon_carries_ids(c):
            if tag == "id_rt_uv64":
                return "ScRuntimeUvar64"
            if tag == "id_uq":
                return UNIQUE_ID_ENCODINGS[c[1]]
            if tag == "DataItemEntry":
                h = hash12(c)
                self.data_items[h] = c
                self.need_scan.add(h)
                return f"ScDataItemEntry_{h}"
            h = hash12(c)
            self.shapes[h] = c
            self.need_scan.add(h)
            return f"L{h}"
        if tag == "fixed":
            w = c[1]
            if w in (1, 2, 4, 8, 16):
                return f"Sk{w}"
        if tag == "uv32":
            return "SkUvar32"
        if tag == "uv64" or tag == "id_rt_uv64":
            return "SkUvar64"
        if tag == "id_uq":
            enc = c[1]
            if enc in ("varint64", "uvarint64"):
                return "SkUvar64"
            return "Sk8"
        if tag == "bytes":
            return "SkBytes"
        if tag == "nbt":
            return "SkNbt"
        if tag == "nbt_data":
            return "SkNbtData"
        if tag == "dynamic":
            return "SkDynamic"
        if tag == "bitset":
            self.bitsets.add(c[1])
            return f"SkBitset{c[1]}"
        if tag == "DataItemEntry":
            h = hash12(c)
            self.data_items[h] = c
            self.need_skip.add(h)
            return f"ScDataItemEntry_{h}"
        h = hash12(c)
        self.shapes[h] = c
        self.need_skip.add(h)
        return f"L{h}"

    def emit_when_expr(self, expr: dict[str, Any]) -> str:
        k = expr["k"]
        if k == "field":
            return f"f_{expr['index']}"
        if k == "int":
            return str(expr["value"])
        if k == "not":
            return f"!({self.emit_when_expr(expr['e'])})"
        if k == "bin":
            op = {"or": "||", "and": "&&", "==": "==", "!=": "!="}[expr["op"]]
            return f"({self.emit_when_expr(expr['l'])} {op} {self.emit_when_expr(expr['r'])})"
        raise ValueError(k)

    def emit_stmts(self, c: Any, scanning: bool) -> list[str]:
        tag = c[0]
        if tag == "none":
            return []
        if tag == "fixed":
            return [f"r.skip({c[1]})?;"]
        if tag == "uv32":
            return ["let _ = r.uvarint32()?;"]
        if tag == "uv64":
            return ["let _ = r.uvarint64()?;"]
        if tag == "bytes":
            return ["r.skip_bytes()?;"]
        if tag == "nbt":
            return ["skip_raw_nbt(r)?;"]
        if tag == "nbt_data":
            return ["skip_raw_nbt_data(r)?;"]
        if tag == "dynamic":
            return ["skip_raw_dynamic(r)?;"]
        if tag == "bitset":
            return [f"skip_bitset(r, {c[1]})?;"]
        if tag == "lit":
            v = c[1]
            if "bool" in v:
                return [f"lit_bool(r, {'true' if v['bool'] else 'false'})?;"]
            if "str" in v:
                return [f'lit_str(r, b"{v["str"]}")?;']
            enc = v["enc"]
            num = v["int"]
            if enc == "uint8":
                return [f"lit_u8(r, {num}u8)?;"]
            if enc == "int8":
                return [f"lit_i8(r, {num}i8)?;"]
            if enc == "varint32":
                return [f"lit_var32(r, {fmt_int_lit(num, 'i32')})?;"]
            if enc == "uvarint32":
                return [f"lit_uvar32(r, {num}u32)?;"]
            raise ValueError(f"unsupported literal enc {enc}")
        if tag == "keep":
            idx, enc, endian = c[1], c[2], c[3]
            cm = codec_method(enc, endian)
            return [f"let f_{idx} = r.{cm}()?;"]
        if tag == "id_rt_uv64":
            if scanning:
                return ["ScRuntimeUvar64::scan(r, map, out)?;"]
            return ["let _ = r.uvarint64()?;"]
        if tag == "id_uq":
            enc = c[1]
            if scanning:
                return [f"{UNIQUE_ID_ENCODINGS[enc]}::scan(r, map, out)?;"]
            if enc in ("varint64", "uvarint64"):
                return ["let _ = r.uvarint64()?;"]
            return ["r.skip(8)?;"]
        if tag == "DataItemEntry":
            m = self.marker_for(c, scanning)
            if scanning:
                return [f"{m}::scan(r, map, out)?;"]
            return [f"{m}::skip(r)?;"]
        if tag == "opt":
            el = c[1]
            if scanning and canon_carries_ids(el):
                m = self.marker_for(el, True)
                return [f"scan_opt::<{m}>(r, map, out)?;"]
            m = self.marker_for(el, False)
            return [f"skip_opt::<{m}>(r)?;"]
        if tag == "list":
            pname, pendian, ms, el = c[1], c[2], c[3], c[4]
            pc = codec_method(pname, pendian)
            if scanning and canon_carries_ids(el):
                m = self.marker_for(el, True)
                return [f"let c = r.{pc}()? as u64;", f"let n = r.count(c, {ms})?;", f"scan_n::<{m}>(r, n, map, out)?;"]
            m = self.marker_for(el, False)
            return [f"let c = r.{pc}()? as u64;", f"let n = r.count(c, {ms})?;", f"skip_n::<{m}>(r, n)?;"]
        if tag == "array":
            sz, el = c[1], c[2]
            if scanning and canon_carries_ids(el):
                m = self.marker_for(el, True)
                return [f"scan_n::<{m}>(r, {sz}, map, out)?;"]
            m = self.marker_for(el, False)
            return [f"skip_n::<{m}>(r, {sz})?;"]
        if tag == "map":
            ms, kt, vt = c[1], c[2], c[3]
            if scanning and canon_carries_ids(kt):
                raise ValueError("Map key carries IDs")
            km = self.marker_for(kt, False)
            if scanning and canon_carries_ids(vt):
                vm = self.marker_for(vt, True)
                return ["let c = r.uvarint32()? as u64;", f"let n = r.count(c, {ms})?;", f"scan_map::<{km}, {vm}>(r, n, map, out)?;"]
            vm = self.marker_for(vt, False)
            return ["let c = r.uvarint32()? as u64;", f"let n = r.count(c, {ms})?;", f"skip_map::<{km}, {vm}>(r, n)?;"]
        if tag == "variant":
            lines = ["match r.uvarint32()? {"]
            for idx, ct in enumerate(c[1]):
                sub = self.emit_stmts(ct, scanning)
                if not sub:
                    lines.append(f"    {idx} => {{}}")
                else:
                    lines.append(f"    {idx} => {{")
                    for s in sub:
                        lines.append("        " + s)
                    lines.append("    }")
            lines.append("    _ => return Err(r.error(ErrorKind::BadVariant)),")
            lines.append("}")
            return lines
        if tag == "struct":
            m = self.marker_for(c, scanning and canon_carries_ids(c))
            if scanning and canon_carries_ids(c):
                return [f"{m}::scan(r, map, out)?;"]
            return [f"{m}::skip(r)?;"]
        raise ValueError(tag)

    def emit_struct_body(self, fields_c: list[Any], scanning: bool) -> list[str]:
        out: list[str] = []
        pending_fixed = 0

        def flush_fixed() -> None:
            nonlocal pending_fixed
            if pending_fixed > 0:
                out.append(f"r.skip({pending_fixed})?;")
                pending_fixed = 0

        for when_e, ft in fields_c:
            if when_e is None and ft[0] == "fixed":
                pending_fixed += ft[1]
                continue
            flush_fixed()
            sub = self.emit_stmts(ft, scanning)
            if when_e is not None:
                out.append(f"if {self.emit_when_expr(when_e)} {{")
                for s in sub:
                    out.append("    " + s)
                out.append("}")
            else:
                out.extend(sub)
        flush_fixed()
        return out

    def emit_data_item_body(self, c: Any, scanning: bool) -> list[str]:
        fields_c = c[1]
        var_c = fields_c[1][1]
        assert var_c[0] == "variant"
        lines: list[str] = []
        if scanning:
            lines.append("let key = r.uvarint32()?;")
        else:
            lines.append("let _ = r.uvarint32()?;")
        lines.append("match r.uvarint32()? {")
        for idx, ct in enumerate(var_c[1]):
            assert ct[0] == "struct"
            cfields = ct[1]
            if scanning and idx == 7:
                lines.append("    7 => {")
                for s in self.emit_stmts(cfields[0][1], False):
                    lines.append("        " + s)
                lines.append("        if is_actor_id_data_key(key) {")
                lines.append("            ScUniqueVar64::scan(r, map, out)?;")
                lines.append("        } else {")
                lines.append("            let _ = r.uvarint64()?;")
                lines.append("        }")
                lines.append("    }")
            else:
                body = self.emit_struct_body(cfields, False)
                lines.append(f"    {idx} => {{")
                for s in body:
                    lines.append("        " + s)
                lines.append("    }")
        lines.append("    _ => return Err(r.error(ErrorKind::BadVariant)),")
        lines.append("}")
        return lines

    def emit_layouts_rt(self) -> str:
        emitted_skip: set[str] = set()
        emitted_scan: set[str] = set()
        blocks: list[str] = []

        while True:
            pending_sk = sorted(self.need_skip - emitted_skip)
            pending_sc = sorted(self.need_scan - emitted_scan)
            if not pending_sk and not pending_sc:
                break
            all_h = sorted(set(pending_sk) | set(pending_sc))
            for h in all_h:
                if h in self.data_items:
                    c = self.data_items[h]
                    nm = f"ScDataItemEntry_{h}"
                    if h not in emitted_skip and h not in emitted_scan:
                        blocks.append(f"pub struct {nm};")
                    if h in self.need_skip and h not in emitted_skip:
                        emitted_skip.add(h)
                        body = self.emit_data_item_body(c, False)
                        b = [f"impl Skip for {nm} {{", "    fn skip(r: &mut Reader<'_>) -> Result<()> {"]
                        b.extend("        " + s for s in body)
                        b.append("        Ok(())")
                        b.append("    }")
                        b.append("}")
                        blocks.append("\n".join(b))
                    if h in self.need_scan and h not in emitted_scan:
                        emitted_scan.add(h)
                        body = self.emit_data_item_body(c, True)
                        b = [f"impl Scan for {nm} {{", "    fn scan(r: &mut Reader<'_>, map: &EntityMap, out: &mut Vec<Patch>) -> Result<()> {"]
                        b.extend("        " + s for s in body)
                        b.append("        Ok(())")
                        b.append("    }")
                        b.append("}")
                        blocks.append("\n".join(b))
                    continue

                c = self.shapes[h]
                nm = f"L{h}"
                if h not in emitted_skip and h not in emitted_scan:
                    blocks.append(f"pub struct {nm};")
                if h in self.need_skip and h not in emitted_skip:
                    emitted_skip.add(h)
                    body = self.emit_struct_body(c[1], False) if c[0] == "struct" else self.emit_stmts(c, False)
                    rparam = "r" if body else "_r"
                    b = [f"impl Skip for {nm} {{", f"    fn skip({rparam}: &mut Reader<'_>) -> Result<()> {{"]
                    b.extend("        " + s for s in body)
                    b.append("        Ok(())")
                    b.append("    }")
                    b.append("}")
                    blocks.append("\n".join(b))
                if h in self.need_scan and h not in emitted_scan:
                    emitted_scan.add(h)
                    body = self.emit_struct_body(c[1], True) if c[0] == "struct" else self.emit_stmts(c, True)
                    rparam = "r" if body else "_r"
                    uses_map = any("map" in s for s in body)
                    mparam = "map" if uses_map else "_map"
                    oparam = "out" if uses_map else "_out"
                    b = [f"impl Scan for {nm} {{", f"    fn scan({rparam}: &mut Reader<'_>, {mparam}: &EntityMap, {oparam}: &mut Vec<Patch>) -> Result<()> {{"]
                    b.extend("        " + s for s in body)
                    b.append("        Ok(())")
                    b.append("    }")
                    b.append("}")
                    blocks.append("\n".join(b))

        header = [
            "use endgate_wire::{",
            "    EntityMap, ErrorKind, Patch, Reader, Result, ScRuntimeUvar64, ScUniqueI64Le,",
            "    ScUniqueU64Le, ScUniqueUvar64, ScUniqueVar64, Scan, Sk1, Sk2, Sk4, Sk8, Sk16,",
            "    SkBytes, SkDynamic, SkNbt, SkNbtData, SkUvar32, SkUvar64, Skip, is_actor_id_data_key,",
            "    lit_bool, lit_i8, lit_str, lit_u8, lit_uvar32, lit_var32, scan_map, scan_n,",
            "    scan_opt, skip_bitset, skip_map, skip_n, skip_opt, skip_raw_dynamic, skip_raw_nbt,",
            "    skip_raw_nbt_data,",
            "};",
            "",
        ]
        for w in sorted(self.bitsets):
            header.append(f"pub struct SkBitset{w};")
            header.append(f"impl Skip for SkBitset{w} {{")
            header.append("    fn skip(r: &mut Reader<'_>) -> Result<()> {")
            header.append(f"        skip_bitset(r, {w})")
            header.append("    }")
            header.append("}")
        if self.bitsets:
            header.append("")
        return "\n".join(header) + "\n\n".join(blocks) + "\n"
