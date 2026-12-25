# endgate_wire

L0 byte-stream codec and in-place packet rewriting library. Uses `#![total]` and depends on `@rattle//library/std`.

## Purpose

Provides Bedrock binary readers and writers, raw NBT skipping, bidirectional entity ID remapping, and scan-splice primitives used by the generated protocol layer and control plane.

## Modules

- `reader.rt` / `writer.rt`: little-endian integers, LEB128 variable-length integers (VarInt/ZigZag), byte slices, and strings. `Wire::read` postconditions prove the cursor advances monotonically and stays within the input slice length.
- `scan.rt`: `Scan` and `Skip` primitives (fixed skips, varints, strings, arrays, maps, options, and entity ID fields) that traverse a packet body and record byte spans to rewrite.
- `patch.rt`: `Patch` stores non-overlapping `Edit` records in ascending byte-offset order; `splice` and `splice_into` emit the rewritten frame in one pass.
- `idmap.rt` / `actor_data.rt`: `EntityMap` tracks client and backend `ActorUniqueID` and `ActorRuntimeID` pairs; `is_actor_id_data_key` identifies entity ID keys in actor metadata.
- `nbt.rt` / `bitset.rt` / `bytes.rt`: raw NBT and dynamic value skipping (depth cap `MAX_NBT_DEPTH = 512`), 256-bit `Bitset`, and `Bytes`/`BStr` wrappers.
- `specs/` / `proofs/`: `Core.antt`, `IdMap.antt`, and `Patch.antt` specify reader cursors, map lookups, and spliced output lengths.

## Verification

```shell
bazel test //crates/endgate_wire/tests:wire_tests_test
```
