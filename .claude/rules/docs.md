---
paths:
  - "docs/**"
  - "crates/**"
  - "python/**"
  - "test/**"
  - "bazel/**"
---

# Docs

- Keep architecture docs in sync with code: when adding or removing crates, changing module wiring, data-plane or control-plane flows, or build entrypoints, update `docs/architecture.md` and the corresponding Excalidraw and SVG diagrams in `docs/assets/`.
- Directory layout: keep `docs/architecture.md` as the single markdown document in `docs/`, and place diagram assets (`*.excalidraw` and `*.svg`) in `docs/assets/`. Keep diagrams high level, focusing on modules and data flows.
- Language and quality: write all repository documentation, diagrams, rules, skills, and test fixtures in English. After editing diagrams, render PNGs with `rsvg-convert` and inspect them visually for overlapping shapes or clipped labels. Write prose directly in the present tense and check it against the `humanizer` skill (no em/en dashes, no architecture jargon, no inline bolding).
