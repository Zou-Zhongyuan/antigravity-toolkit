---
name: docx-builder
description: >-
  Generate publication-grade Word (.docx) documents from Markdown/JSON or fill
  existing .docx templates directly via a reusable CLI script without writing
  one-off Python scripts or leaving .py files in output folders. Use whenever
  the user asks to create, export, format, or fill a Word (.docx) document,
  report, or assignment worksheet.
---

# Docx Builder (`docx-builder`)

Generate or populate `.docx` documents directly through the shared CLI tool at
`~/.gemini/config/skills/docx-builder/scripts/docx_builder.py`.

## Core Rules

1. **Never write throwaway `python-docx` scripts**: Do not author one-off `generate_*.py` files or leave `.py` scripts inside the user's output folder. Feed Markdown or JSON directly via `stdin` (`-`) to `docx_builder.py` so only the clean `.docx` deliverable is produced.
2. **Never overwrite the source template**: When filling an existing `.docx`, keep the original template untouched and write to a new output path (e.g., `<Name>_<ID>.docx`).
3. **Always verify before delivering**: `create` and `fill-template` automatically validate OOXML integrity (`word/*.xml`), word/table counts, and unresolved placeholders (`TODO`, `TBD`, `FIXME`, `[insert`).

---

## Workflow 1: Inspect an Existing `.docx` Template

Always inspect a template first to confirm cover table indices/labels and exact anchor paragraph texts:

```bash
python3 ~/.gemini/config/skills/docx-builder/scripts/docx_builder.py inspect \
  "/path/to/template.docx" --non-empty
```

Use `--max-paragraphs 0` to print all paragraphs if truncated.

---

## Workflow 2: Create a New `.docx` from Scratch

### Option A: From Markdown over `stdin` (Recommended)

Supports optional YAML frontmatter (`title`, `subtitle`, `author`, `date`, `header`, `footer`, `page_size`, `font`, `cjk_font`, `accent_color`), headings (`#`–`####`), `**bold**`, `*italic*`, `` `inline code` ``, bullet/numbered lists, fenced code blocks, blockquotes, horizontal rules, and Markdown pipe tables. Both English (`Arial`) and Simplified Chinese (`PingFang SC`) render cleanly.

```bash
python3 ~/.gemini/config/skills/docx-builder/scripts/docx_builder.py create \
  --output "/path/to/output.docx" \
  --from-markdown - <<'EOF'
---
title: Report Title
subtitle: Optional Subtitle
author: Alex Chen
date: 24 November 2026
page_size: A4
---

## 1. Summary

Body text with **bold**, *italic*, and `inline_code()`.

| Item | Description | Status |
| --- | --- | --- |
| Task A | Completed analysis | Done |
EOF
```

### Option B: From Structured JSON (`--spec -`)

Use `--spec -` when you need a `cover_table` (`[["Student name", "Zou Zhongyuan"], ...]`), custom column widths (`col_widths_dxa`), `highlight_rows`, `caption`, or explicit `page_break` blocks:

```bash
python3 ~/.gemini/config/skills/docx-builder/scripts/docx_builder.py create \
  --output "/path/to/output.docx" \
  --spec - <<'EOF'
{
  "title": "Assignment Report",
  "cover_table": [["Student name", "Alex Chen"], ["Student ID", "S20260001"]],
  "blocks": [
    {"type": "heading", "level": 2, "text": "Overview"},
    {"type": "paragraph", "text": "Detailed findings..."},
    {"type": "table", "headers": ["Col 1", "Col 2"], "rows": [["A", "B"]], "highlight_rows": [0]}
  ]
}
EOF
```

---

## Workflow 3: Fill an Existing `.docx` Template (`fill-template`)

Populates cover metadata, replaces placeholders, and inserts Markdown or structured JSON blocks immediately after matched anchor paragraphs while preserving original layout, code listings, headers/footers, and page breaks:

```bash
python3 ~/.gemini/config/skills/docx-builder/scripts/docx_builder.py fill-template \
  --template "/path/to/template.docx" \
  --output "/path/to/completed.docx" \
  --spec - <<'EOF'
{
  "cover_fills": [
    {"table": 0, "label": "Student name", "value": "Alex Chen"},
    {"table": 0, "label": "Student ID", "value": "S20260001"}
  ],
  "insertions": [
    {
      "anchor_text": "[10 marks]",
      "prev_contains": "(a)",
      "header": "Answer:",
      "indent_in": 0.15,
      "markdown": "### Key Findings\n\n- **Root cause:** `strcpy` on line 5 overflows `buffer[1]`."
    }
  ]
}
EOF
```

### Anchor Matching Rules
- **`anchor_text`** (exact stripped match) or **`anchor_contains`** (substring match).
- **`prev_contains`**: verifies the preceding paragraph contains the expected prompt prefix so repeated anchors (like multiple `[8 marks]`) never misalign.
- **`occurrence`**: optional 1-based match index; when omitted, matching advances sequentially top-to-bottom across the original template paragraphs.
- **`blocks` or `markdown`**: each insertion accepts `markdown` and/or `blocks` (`heading`, `subheading`, `paragraph`, `bullets`, `numbered`, `code`, `callout`, `table`, `page_break`, `markdown`).

---

## Optional Visual Preview (macOS)

To spot-check rendered layout without opening Word or Pages:

```bash
mkdir -p /tmp/docx_preview && qlmanage -t -s 1200 -o /tmp/docx_preview "/path/to/output.docx"
```

Inspect the PNG in `/tmp/docx_preview/` and remove `/tmp/docx_preview` afterward.
