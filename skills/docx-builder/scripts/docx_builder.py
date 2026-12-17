#!/usr/bin/env python3
"""Reusable CLI engine for inspecting, creating, and filling Word (.docx) files.

Supports:
  - inspect: summarize layout, tables, and numbered paragraphs of a .docx file
  - create: build a formatted .docx from Markdown (with optional frontmatter) or JSON
  - fill-template: populate cover tables, replace placeholders, and insert Markdown/JSON
    content after anchored paragraphs in an existing .docx template without modifying
    original layout, headers, footers, or page breaks.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

import docx
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor

DEFAULT_FONT = "Arial"
DEFAULT_CJK_FONT = "PingFang SC"
CODE_FONT = "Consolas"
DEFAULT_ACCENT_HEX = "1F4E79"
TEXT_RGB = RGBColor(0x1A, 0x1A, 0x1A)
MUTED_RGB = RGBColor(0x55, 0x55, 0x55)
WHITE_RGB = RGBColor(0xFF, 0xFF, 0xFF)
ALT_ROW_HEX = "F4F7FA"
HIGHLIGHT_ROW_HEX = "EBF2F8"
CODE_BG_HEX = "F6F8FA"
CODE_BORDER_HEX = "D0D7DE"
BORDER_HEX = "BFBFBF"

# Inline Markdown spans: `code`, **bold**, or *italic* (avoid matching spaced math '*')
INLINE_TOKEN_RE = re.compile(
    r"(`[^`\n]+`|\*\*(?:(?!\*\*).)+\*\*|\*(?!\s)(?:[^*\n]*?\S)?\*)"
)
ORDERED_ITEM_RE = re.compile(r"^(\d+)\.\s+(.*)$")
HEADING_RE = re.compile(r"^(#{1,4})\s+(.*)$")
UNORDERED_ITEM_RE = re.compile(r"^(?:[-*•])\s+(.*)$")
PLACEHOLDER_TOKENS = ("TODO", "TBD", "FIXME", "[insert")


@dataclass
class DocStyleConfig:
    latin_font: str = DEFAULT_FONT
    cjk_font: str = DEFAULT_CJK_FONT
    accent_hex: str = DEFAULT_ACCENT_HEX
    body_size_pt: float = 10.5

    @property
    def accent_rgb(self) -> RGBColor:
        return hex_to_rgb(self.accent_hex)


def hex_to_rgb(hex_str: str) -> RGBColor:
    cleaned = hex_str.strip().lstrip("#")
    if len(cleaned) != 6:
        raise ValueError(f"Invalid 6-char hex color: {hex_str!r}")
    return RGBColor(
        int(cleaned[0:2], 16),
        int(cleaned[2:4], 16),
        int(cleaned[4:6], 16),
    )


def set_run_font(
    run,
    latin_font: str = DEFAULT_FONT,
    cjk_font: str = DEFAULT_CJK_FONT,
    size_pt: float = 10.5,
    bold: bool = False,
    italic: bool = False,
    color: RGBColor = TEXT_RGB,
) -> None:
    """Apply consistent Latin, CJK (EastAsia), size, weight, and color to a run."""
    run.font.name = latin_font
    run.font.size = Pt(size_pt)
    run.bold = bold
    run.italic = italic
    run.font.color.rgb = color
    r_pr = run._r.get_or_add_rPr()
    r_fonts = r_pr.rFonts
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    for attr in ("ascii", "hAnsi", "cs"):
        r_fonts.set(qn(f"w:{attr}"), latin_font)
    r_fonts.set(qn("w:eastAsia"), cjk_font)


def add_formatted_runs(
    paragraph,
    text: str,
    cfg: DocStyleConfig,
    base_size: float = 10.5,
    base_bold: bool = False,
    base_italic: bool = False,
    base_color: RGBColor = TEXT_RGB,
) -> None:
    """Parse **bold**, *italic*, and `inline code` spans into styled Word runs."""
    parts = INLINE_TOKEN_RE.split(text)
    for part in parts:
        if not part:
            continue
        if part.startswith("`") and part.endswith("`") and len(part) >= 2:
            run = paragraph.add_run(part[1:-1])
            set_run_font(
                run,
                latin_font=CODE_FONT,
                cjk_font=cfg.cjk_font,
                size_pt=max(base_size - 1.0, 8.5),
                bold=base_bold,
                italic=base_italic,
                color=base_color,
            )
        elif part.startswith("**") and part.endswith("**") and len(part) > 4:
            add_formatted_runs(
                paragraph,
                part[2:-2],
                cfg,
                base_size=base_size,
                base_bold=True,
                base_italic=base_italic,
                base_color=base_color,
            )
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            add_formatted_runs(
                paragraph,
                part[1:-1],
                cfg,
                base_size=base_size,
                base_bold=base_bold,
                base_italic=True,
                base_color=base_color,
            )
        else:
            run = paragraph.add_run(part)
            set_run_font(
                run,
                latin_font=cfg.latin_font,
                cjk_font=cfg.cjk_font,
                size_pt=base_size,
                bold=base_bold,
                italic=base_italic,
                color=base_color,
            )


def set_paragraph_border(
    paragraph,
    side: str,
    color_hex: str,
    sz: int = 6,
    space: int = 2,
) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    p_bdr = p_pr.find(qn("w:pBdr"))
    if p_bdr is None:
        p_bdr = OxmlElement("w:pBdr")
        p_pr.append(p_bdr)
    for existing in p_bdr.findall(qn(f"w:{side}")):
        p_bdr.remove(existing)
    edge = OxmlElement(f"w:{side}")
    edge.set(qn("w:val"), "single")
    edge.set(qn("w:sz"), str(sz))
    edge.set(qn("w:space"), str(space))
    edge.set(qn("w:color"), color_hex)
    p_bdr.append(edge)


def set_paragraph_shading(paragraph, fill_hex: str) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    for existing in p_pr.findall(qn("w:shd")):
        p_pr.remove(existing)
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}" w:val="clear"/>')
    p_pr.append(shd)


def set_cell_shading(cell, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for existing in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(existing)
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}" w:val="clear"/>')
    tc_pr.append(shd)


def set_cell_margins(
    cell, top: int = 70, bottom: int = 70, left: int = 100, right: int = 100
) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for existing in tc_pr.findall(qn("w:tcMar")):
        tc_pr.remove(existing)
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tc_mar.append(node)
    tc_pr.append(tc_mar)


def set_cell_width(cell, width_dxa: int) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for existing in tc_pr.findall(qn("w:tcW")):
        tc_pr.remove(existing)
    tc_w = OxmlElement("w:tcW")
    tc_w.set(qn("w:w"), str(width_dxa))
    tc_w.set(qn("w:type"), "dxa")
    tc_pr.append(tc_w)


def style_table_borders(table, border_hex: str = BORDER_HEX, sz: int = 4) -> None:
    tbl_pr = table._tbl.tblPr
    for existing in tbl_pr.findall(qn("w:tblBorders")):
        tbl_pr.remove(existing)
    borders_xml = (
        f'<w:tblBorders {nsdecls("w")}>'
        f'  <w:top w:val="single" w:sz="{sz}" w:space="0" w:color="{border_hex}"/>'
        f'  <w:left w:val="single" w:sz="{sz}" w:space="0" w:color="{border_hex}"/>'
        f'  <w:bottom w:val="single" w:sz="{sz}" w:space="0" w:color="{border_hex}"/>'
        f'  <w:right w:val="single" w:sz="{sz}" w:space="0" w:color="{border_hex}"/>'
        f'  <w:insideH w:val="single" w:sz="{sz}" w:space="0" w:color="{border_hex}"/>'
        f'  <w:insideV w:val="single" w:sz="{sz}" w:space="0" w:color="{border_hex}"/>'
        f"</w:tblBorders>"
    )
    tbl_pr.append(parse_xml(borders_xml))


def set_table_width_and_indent(
    table, col_widths_dxa: Sequence[int], indent_dxa: int = 0
) -> None:
    total_w = sum(col_widths_dxa)
    tbl_pr = table._tbl.tblPr
    for tag in ("w:tblW", "w:tblInd", "w:tblLayout"):
        for existing in tbl_pr.findall(qn(tag)):
            tbl_pr.remove(existing)

    tbl_w = OxmlElement("w:tblW")
    tbl_w.set(qn("w:w"), str(total_w))
    tbl_w.set(qn("w:type"), "dxa")
    tbl_pr.append(tbl_w)

    if indent_dxa > 0:
        tbl_ind = OxmlElement("w:tblInd")
        tbl_ind.set(qn("w:w"), str(indent_dxa))
        tbl_ind.set(qn("w:type"), "dxa")
        tbl_pr.append(tbl_ind)

    tbl_layout = OxmlElement("w:tblLayout")
    tbl_layout.set(qn("w:type"), "fixed")
    tbl_pr.append(tbl_layout)

    tbl_grid = table._tbl.tblGrid
    for child in list(tbl_grid):
        tbl_grid.remove(child)
    for w_dxa in col_widths_dxa:
        grid_col = OxmlElement("w:gridCol")
        grid_col.set(qn("w:w"), str(w_dxa))
        tbl_grid.append(grid_col)


def usable_width_dxa(doc: docx.Document) -> int:
    """Compute available page content width in dxa (twips) from section 0."""
    sec = doc.sections[0]
    width = sec.page_width.twips if sec.page_width else int(8.27 * 1440)
    left = sec.left_margin.twips if sec.left_margin else 1440
    right = sec.right_margin.twips if sec.right_margin else 1440
    return max(width - left - right, 4320)


def compute_col_widths_dxa(
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    available_dxa: int,
) -> list[int]:
    """Compute proportional column widths in dxa with a protective per-column floor."""
    ncols = max(len(headers), 1)
    weights: list[float] = []
    for ci in range(ncols):
        lengths = [len(headers[ci])] if ci < len(headers) else [6]
        for r in rows:
            if ci < len(r):
                # Cap extreme outliers so one paragraph cell doesn't starve sibling columns
                lengths.append(min(max(len(r[ci]), 4), 70))
        avg_len = sum(lengths) / max(len(lengths), 1)
        max_len = max(lengths)
        weights.append(max(0.6 * avg_len + 0.4 * max_len, 8.0))

    min_floor = min(1000, max(available_dxa // (ncols * 2), 600))
    remaining = max(available_dxa - min_floor * ncols, 0)
    total_weight = sum(weights) or 1.0
    widths = [min_floor + int(remaining * (w / total_weight)) for w in weights]
    diff = available_dxa - sum(widths)
    if diff != 0:
        widths[-1] += diff
    return widths


def append_field_run(paragraph, field_name: str, cfg: DocStyleConfig, size_pt: float = 9.0) -> None:
    """Append a native Word XML field (e.g., PAGE, NUMPAGES) into a paragraph."""
    for instr in ("begin", f" {field_name} ", "separate", "end"):
        r = paragraph.add_run()
        set_run_font(r, latin_font=cfg.latin_font, cjk_font=cfg.cjk_font, size_pt=size_pt, color=MUTED_RGB)
        if instr in ("begin", "separate", "end"):
            fld_char = OxmlElement("w:fldChar")
            fld_char.set(qn("w:fldCharType"), instr)
            r._r.append(fld_char)
        else:
            instr_text = OxmlElement("w:instrText")
            instr_text.set(qn("xml:space"), "preserve")
            instr_text.text = instr
            r._r.append(instr_text)


# ---------------------------------------------------------------------------
# Markdown parser -> normalized block dicts
# ---------------------------------------------------------------------------


def _split_pipe_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _is_pipe_separator(line: str) -> bool:
    cells = _split_pipe_row(line)
    if not cells:
        return False
    return all(bool(re.fullmatch(r":?-{2,}:?", c.replace(" ", ""))) for c in cells)


def parse_markdown_document(text: str) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Parse optional leading frontmatter plus Markdown body into structured blocks."""
    lines = text.splitlines()
    meta: dict[str, str] = {}
    idx = 0

    if len(lines) >= 3 and lines[0].strip() == "---":
        end_idx = None
        for probe in range(1, min(len(lines), 40)):
            if lines[probe].strip() == "---":
                end_idx = probe
                break
        if end_idx is not None:
            candidate_meta: dict[str, str] = {}
            valid = True
            for mline in lines[1:end_idx]:
                s = mline.strip()
                if not s:
                    continue
                if ":" not in s:
                    valid = False
                    break
                k, v = s.split(":", 1)
                candidate_meta[k.strip().lower()] = v.strip().strip('"').strip("'")
            if valid:
                meta = candidate_meta
                idx = end_idx + 1

    blocks = parse_markdown_blocks("\n".join(lines[idx:]))
    return meta, blocks


def parse_markdown_blocks(text: str) -> list[dict[str, Any]]:
    """Convert Markdown text into normalized block dictionaries."""
    lines = text.splitlines()
    blocks: list[dict[str, Any]] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            code_lines: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            blocks.append({"type": "code", "language": lang, "text": "\n".join(code_lines)})
            continue

        # Page break marker (optional explicit comment or formfeed)
        if stripped in ("<!-- pagebreak -->", "\\pagebreak"):
            blocks.append({"type": "page_break"})
            i += 1
            continue

        # Horizontal rule
        if re.fullmatch(r"(?:-{3,}|\*{3,}|_{3,})", stripped):
            blocks.append({"type": "hr"})
            i += 1
            continue

        # Heading
        hm = HEADING_RE.match(stripped)
        if hm:
            blocks.append({"type": "heading", "level": len(hm.group(1)), "text": hm.group(2).strip()})
            i += 1
            continue

        # Blockquote
        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                q = lines[i].strip()[1:].strip()
                quote_lines.append(q)
                i += 1
            blocks.append({"type": "callout", "text": " ".join(x for x in quote_lines if x)})
            continue

        # Markdown pipe table
        if "|" in stripped and i + 1 < n and _is_pipe_separator(lines[i + 1]):
            headers = _split_pipe_row(stripped)
            i += 2
            rows: list[list[str]] = []
            while i < n and "|" in lines[i].strip() and lines[i].strip():
                row_cells = _split_pipe_row(lines[i])
                if len(row_cells) < len(headers):
                    row_cells.extend([""] * (len(headers) - len(row_cells)))
                elif len(row_cells) > len(headers):
                    row_cells = row_cells[: len(headers)]
                rows.append(row_cells)
                i += 1
            blocks.append({"type": "table", "headers": headers, "rows": rows})
            continue

        # Unordered list
        if UNORDERED_ITEM_RE.match(stripped):
            items: list[str] = []
            while i < n:
                cur = lines[i].strip()
                um = UNORDERED_ITEM_RE.match(cur)
                if um:
                    items.append(um.group(1).strip())
                    i += 1
                elif cur and not cur.startswith(("#", ">", "```")) and not ORDERED_ITEM_RE.match(cur) and items and lines[i].startswith(("  ", "\t")):
                    items[-1] += " " + cur
                    i += 1
                else:
                    break
            blocks.append({"type": "bullets", "items": items})
            continue

        # Ordered list
        if ORDERED_ITEM_RE.match(stripped):
            items = []
            while i < n:
                cur = lines[i].strip()
                om = ORDERED_ITEM_RE.match(cur)
                if om:
                    items.append(om.group(2).strip())
                    i += 1
                elif cur and not cur.startswith(("#", ">", "```")) and not UNORDERED_ITEM_RE.match(cur) and items and lines[i].startswith(("  ", "\t")):
                    items[-1] += " " + cur
                    i += 1
                else:
                    break
            blocks.append({"type": "numbered", "items": items})
            continue

        # Prose paragraph (consume consecutive non-special lines)
        para_lines: list[str] = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if (
                not nxt
                or nxt.startswith(("```", ">"))
                or HEADING_RE.match(nxt)
                or UNORDERED_ITEM_RE.match(nxt)
                or ORDERED_ITEM_RE.match(nxt)
                or re.fullmatch(r"(?:-{3,}|\*{3,}|_{3,})", nxt)
                or ("|" in nxt and i + 1 < n and _is_pipe_separator(lines[i + 1]))
            ):
                break
            para_lines.append(nxt)
            i += 1
        blocks.append({"type": "paragraph", "text": " ".join(para_lines)})

    return blocks


# ---------------------------------------------------------------------------
# Unified Word Renderer (works both in append mode and cursor-insert mode)
# ---------------------------------------------------------------------------


class BlockRenderer:
    """Renders structured blocks either at document end or right after an anchor."""

    def __init__(
        self,
        doc: docx.Document,
        cfg: DocStyleConfig,
        indent_in: float = 0.0,
        anchor_paragraph=None,
    ) -> None:
        self.doc = doc
        self.cfg = cfg
        self.indent_in = indent_in
        self.indent_dxa = int(round(indent_in * 1440))
        self.cursor = anchor_paragraph._p if anchor_paragraph is not None else None
        self.avail_table_dxa = max(usable_width_dxa(doc) - self.indent_dxa, 4320)

    def _place(self, element) -> None:
        if self.cursor is not None:
            self.cursor.addnext(element)
            self.cursor = element

    def _new_paragraph(self):
        p = self.doc.add_paragraph()
        self._place(p._p)
        return p

    def render_banner_header(self, label: str) -> None:
        p = self._new_paragraph()
        p.paragraph_format.left_indent = Inches(self.indent_in)
        p.paragraph_format.space_before = Pt(3)
        p.paragraph_format.space_after = Pt(4)
        p.paragraph_format.keep_with_next = True
        set_paragraph_border(p, "bottom", self.cfg.accent_hex, sz=6, space=2)
        run = p.add_run(label)
        set_run_font(
            run,
            latin_font=self.cfg.latin_font,
            cjk_font=self.cfg.cjk_font,
            size_pt=11.0,
            bold=True,
            color=self.cfg.accent_rgb,
        )

    def render_heading(self, level: int, text: str) -> None:
        p = self._new_paragraph()
        p.paragraph_format.left_indent = Inches(self.indent_in)
        size_map = {1: 14.5, 2: 12.5, 3: 11.0, 4: 10.5}
        size_pt = size_map.get(level, 10.5)
        p.paragraph_format.space_before = Pt(10 if level == 1 else (7 if level == 2 else 5))
        p.paragraph_format.space_after = Pt(3 if level <= 2 else 2)
        p.paragraph_format.keep_with_next = True
        if level == 1:
            set_paragraph_border(p, "bottom", self.cfg.accent_hex, sz=6, space=2)
        add_formatted_runs(
            p,
            text,
            self.cfg,
            base_size=size_pt,
            base_bold=True,
            base_color=self.cfg.accent_rgb,
        )

    def render_paragraph(self, text: str, space_after: float = 4.5) -> None:
        p = self._new_paragraph()
        p.paragraph_format.left_indent = Inches(self.indent_in)
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(space_after)
        p.paragraph_format.line_spacing = 1.15
        add_formatted_runs(p, text, self.cfg, base_size=self.cfg.body_size_pt)

    def render_list(self, items: Sequence[str], numbered: bool = False) -> None:
        for idx, item in enumerate(items, start=1):
            p = self._new_paragraph()
            p.paragraph_format.left_indent = Inches(self.indent_in + 0.22)
            p.paragraph_format.first_line_indent = Inches(-0.16)
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(3)
            p.paragraph_format.line_spacing = 1.15
            prefix = f"{idx}. " if numbered else "• "
            lead = p.add_run(prefix)
            set_run_font(
                lead,
                latin_font=self.cfg.latin_font,
                cjk_font=self.cfg.cjk_font,
                size_pt=self.cfg.body_size_pt,
                bold=True,
                color=self.cfg.accent_rgb,
            )
            add_formatted_runs(p, item, self.cfg, base_size=self.cfg.body_size_pt)

    def render_code(self, code_text: str, language: str = "") -> None:
        table = self.doc.add_table(rows=1, cols=1)
        table.alignment = WD_TABLE_ALIGNMENT.LEFT
        table.autofit = False
        set_table_width_and_indent(table, [self.avail_table_dxa], indent_dxa=self.indent_dxa)
        style_table_borders(table, border_hex=CODE_BORDER_HEX, sz=4)

        row = table.rows[0]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        cell = row.cells[0]
        set_cell_width(cell, self.avail_table_dxa)
        set_cell_shading(cell, CODE_BG_HEX)
        set_cell_margins(cell, top=80, bottom=80, left=120, right=120)

        lines = code_text.splitlines() or [""]
        first_p = cell.paragraphs[0]
        if language:
            first_p.paragraph_format.space_before = Pt(0)
            first_p.paragraph_format.space_after = Pt(2)
            lang_run = first_p.add_run(language)
            set_run_font(
                lang_run,
                latin_font=self.cfg.latin_font,
                cjk_font=self.cfg.cjk_font,
                size_pt=8.0,
                bold=True,
                color=MUTED_RGB,
            )
            p = cell.add_paragraph()
        else:
            p = first_p

        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.08
        for li, code_line in enumerate(lines):
            if li > 0:
                p = cell.add_paragraph()
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(0)
                p.paragraph_format.line_spacing = 1.08
            r = p.add_run(code_line)
            set_run_font(
                r,
                latin_font=CODE_FONT,
                cjk_font=self.cfg.cjk_font,
                size_pt=9.0,
                color=TEXT_RGB,
            )

        self._place(table._tbl)
        spacer = self._new_paragraph()
        spacer.paragraph_format.space_before = Pt(0)
        spacer.paragraph_format.space_after = Pt(3)

    def render_callout(self, text: str, title: str = "") -> None:
        p = self._new_paragraph()
        p.paragraph_format.left_indent = Inches(self.indent_in + 0.12)
        p.paragraph_format.right_indent = Inches(0.10)
        p.paragraph_format.space_before = Pt(3)
        p.paragraph_format.space_after = Pt(5)
        p.paragraph_format.line_spacing = 1.15
        set_paragraph_border(p, "left", self.cfg.accent_hex, sz=18, space=8)
        set_paragraph_shading(p, ALT_ROW_HEX)
        if title:
            tr = p.add_run(f"{title}: ")
            set_run_font(
                tr,
                latin_font=self.cfg.latin_font,
                cjk_font=self.cfg.cjk_font,
                size_pt=self.cfg.body_size_pt,
                bold=True,
                color=self.cfg.accent_rgb,
            )
        add_formatted_runs(p, text, self.cfg, base_size=self.cfg.body_size_pt)

    def render_hr(self) -> None:
        p = self._new_paragraph()
        p.paragraph_format.left_indent = Inches(self.indent_in)
        p.paragraph_format.space_before = Pt(2)
        p.paragraph_format.space_after = Pt(4)
        set_paragraph_border(p, "bottom", BORDER_HEX, sz=4, space=1)

    def render_page_break(self) -> None:
        p = self._new_paragraph()
        p_pr = p._p.get_or_add_pPr()
        p_pr.append(OxmlElement("w:pageBreakBefore"))

    def render_table(
        self,
        headers: Sequence[str],
        rows: Sequence[Sequence[str]],
        col_widths_dxa: Sequence[int] | None = None,
        highlight_rows: Iterable[int] = (),
        caption: str | None = None,
    ) -> None:
        if caption:
            cap = self._new_paragraph()
            cap.paragraph_format.left_indent = Inches(self.indent_in)
            cap.paragraph_format.space_before = Pt(4)
            cap.paragraph_format.space_after = Pt(2)
            cap.paragraph_format.keep_with_next = True
            add_formatted_runs(cap, caption, self.cfg, base_size=9.5, base_bold=True, base_color=MUTED_RGB)

        widths = (
            list(col_widths_dxa)
            if col_widths_dxa and len(col_widths_dxa) == len(headers)
            else compute_col_widths_dxa(headers, rows, self.avail_table_dxa)
        )
        highlight_set = set(highlight_rows)
        table = self.doc.add_table(rows=1 + len(rows), cols=len(headers))
        table.alignment = WD_TABLE_ALIGNMENT.LEFT
        table.autofit = False
        set_table_width_and_indent(table, widths, indent_dxa=self.indent_dxa)
        style_table_borders(table, border_hex=BORDER_HEX, sz=4)

        hdr_row = table.rows[0]
        hdr_tr_pr = hdr_row._tr.get_or_add_trPr()
        hdr_tr_pr.append(OxmlElement("w:tblHeader"))
        hdr_tr_pr.append(OxmlElement("w:cantSplit"))
        for ci, heading in enumerate(headers):
            cell = hdr_row.cells[ci]
            set_cell_width(cell, widths[ci])
            set_cell_shading(cell, self.cfg.accent_hex)
            set_cell_margins(cell, top=75, bottom=75, left=95, right=95)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.1
            add_formatted_runs(p, str(heading), self.cfg, base_size=9.5, base_bold=True, base_color=WHITE_RGB)

        for ri, row_data in enumerate(rows):
            row = table.rows[ri + 1]
            row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            fill_hex = (
                HIGHLIGHT_ROW_HEX
                if ri in highlight_set
                else (ALT_ROW_HEX if ri % 2 == 1 else "FFFFFF")
            )
            for ci in range(len(headers)):
                val = str(row_data[ci]) if ci < len(row_data) else ""
                cell = row.cells[ci]
                set_cell_width(cell, widths[ci])
                set_cell_shading(cell, fill_hex)
                set_cell_margins(cell, top=65, bottom=65, left=95, right=95)
                cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
                p = cell.paragraphs[0]
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(0)
                p.paragraph_format.line_spacing = 1.12
                add_formatted_runs(p, val, self.cfg, base_size=9.5, base_bold=False, base_color=TEXT_RGB)

        self._place(table._tbl)
        spacer = self._new_paragraph()
        spacer.paragraph_format.space_before = Pt(0)
        spacer.paragraph_format.space_after = Pt(3)

    def render_spacer(self, space_after: float = 6.0) -> None:
        p = self._new_paragraph()
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(space_after)

    def render_blocks(self, blocks: Sequence[dict[str, Any]]) -> None:
        for blk in blocks:
            btype = blk.get("type")
            if btype == "heading":
                self.render_heading(int(blk.get("level", 2)), str(blk.get("text", "")))
            elif btype == "subheading":
                self.render_heading(3, str(blk.get("text", "")))
            elif btype == "paragraph":
                self.render_paragraph(str(blk.get("text", "")))
            elif btype == "bullets":
                self.render_list([str(x) for x in blk.get("items", [])], numbered=False)
            elif btype == "numbered":
                self.render_list([str(x) for x in blk.get("items", [])], numbered=True)
            elif btype == "code":
                self.render_code(str(blk.get("text", "")), str(blk.get("language", "")))
            elif btype == "callout":
                self.render_callout(str(blk.get("text", "")), str(blk.get("title", "")))
            elif btype == "hr":
                self.render_hr()
            elif btype == "page_break":
                self.render_page_break()
            elif btype == "table":
                self.render_table(
                    headers=[str(h) for h in blk.get("headers", [])],
                    rows=blk.get("rows", []),
                    col_widths_dxa=blk.get("col_widths_dxa"),
                    highlight_rows=blk.get("highlight_rows", ()),
                    caption=blk.get("caption"),
                )
            elif btype == "markdown":
                self.render_blocks(parse_markdown_blocks(str(blk.get("text", ""))))
            else:
                raise ValueError(f"Unsupported block type: {btype!r}")


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------


def verify_docx(output_path: str, strict_placeholders: bool = True) -> str:
    """Validate OOXML zip integrity, XML parsing, and document statistics."""
    if not os.path.isfile(output_path):
        raise RuntimeError(f"Output file does not exist: {output_path}")

    with zipfile.ZipFile(output_path, "r") as zf:
        for name in zf.namelist():
            if name.startswith("word/") and name.endswith(".xml"):
                ET.fromstring(zf.read(name))

    doc = docx.Document(output_path)
    para_count = len(doc.paragraphs)
    table_count = len(doc.tables)

    all_chunks = [p.text for p in doc.paragraphs]
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                all_chunks.append(cell.text)
    full_text = "\n".join(all_chunks)

    if "\x00" in full_text:
        raise RuntimeError("Invalid NUL byte found in generated document text.")

    if strict_placeholders:
        for token in PLACEHOLDER_TOKENS:
            if token in full_text:
                raise RuntimeError(f"Unresolved placeholder token {token!r} found in output.")

    words = len(full_text.split())
    size_bytes = os.path.getsize(output_path)
    return (
        f"{size_bytes} bytes, {para_count} paragraphs, "
        f"{table_count} tables, {words} words, OOXML verified"
    )


def save_document(doc, output: str, *, verify: bool, strict_placeholders: bool) -> None:
    """Publish only a complete document. Keep the previous file on any failure."""
    target = os.path.abspath(output)
    parent = os.path.dirname(target)
    os.makedirs(parent, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".docx-builder-", dir=parent) as scratch:
        staged = os.path.join(scratch, "document.docx")
        doc.save(staged)
        if verify:
            summary = verify_docx(staged, strict_placeholders=strict_placeholders)
        if os.path.isfile(target):
            os.chmod(staged, os.stat(target).st_mode & 0o777)
        os.replace(staged, target)
    if verify:
        print(f"OK: {output} ({summary})")


# ---------------------------------------------------------------------------
# Subcommand: inspect
# ---------------------------------------------------------------------------


def cmd_inspect(args: argparse.Namespace) -> int:
    doc = docx.Document(args.input)
    sec = doc.sections[0]
    w_in = sec.page_width.inches if sec.page_width else 0.0
    h_in = sec.page_height.inches if sec.page_height else 0.0
    print(f"File: {args.input}")
    print(f"Page: {w_in:.2f} x {h_in:.2f} in | Tables: {len(doc.tables)} | Paragraphs: {len(doc.paragraphs)}")

    hdrs = [p.text.strip() for p in sec.header.paragraphs if p.text.strip()]
    ftrs = [p.text.strip() for p in sec.footer.paragraphs if p.text.strip()]
    if hdrs:
        print(f"Header: {hdrs}")
    if ftrs:
        print(f"Footer: {ftrs}")

    if doc.tables:
        print("\n=== TABLES ===")
        for ti, tbl in enumerate(doc.tables):
            r0 = [c.text.strip().replace("\n", " | ")[:40] for c in tbl.rows[0].cells] if tbl.rows else []
            print(f"T{ti}: {len(tbl.rows)}x{len(tbl.columns)} row0={r0}")

    print("\n=== PARAGRAPHS ===")
    shown = 0
    for pi, p in enumerate(doc.paragraphs):
        txt = p.text.strip()
        if args.non_empty and not txt:
            continue
        print(f"P{pi:03d}: {p.text!r}")
        shown += 1
        if args.max_paragraphs and shown >= args.max_paragraphs:
            if pi + 1 < len(doc.paragraphs):
                print(f"... (truncated at {args.max_paragraphs} paragraphs; use --max-paragraphs 0 for all)")
            break
    return 0


# ---------------------------------------------------------------------------
# Subcommand: create
# ---------------------------------------------------------------------------


def _read_input_source(path_or_dash: str) -> str:
    if path_or_dash == "-":
        return sys.stdin.read()
    with open(path_or_dash, "r", encoding="utf-8") as fh:
        return fh.read()


def _configure_new_doc(
    page_size: str,
    header_text: str,
    show_footer_pages: bool,
    cfg: DocStyleConfig,
) -> docx.Document:
    doc = docx.Document()
    sec = doc.sections[0]
    if page_size.lower() == "letter":
        sec.page_width = Inches(8.5)
        sec.page_height = Inches(11.0)
    else:
        sec.page_width = Inches(8.27)
        sec.page_height = Inches(11.69)
    for attr in ("top_margin", "bottom_margin", "left_margin", "right_margin"):
        setattr(sec, attr, Inches(1.0))

    if header_text:
        hp = sec.header.paragraphs[0]
        hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        hr = hp.add_run(header_text)
        set_run_font(hr, latin_font=cfg.latin_font, cjk_font=cfg.cjk_font, size_pt=9.0, color=MUTED_RGB)

    if show_footer_pages:
        fp = sec.footer.paragraphs[0]
        fp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        r1 = fp.add_run("Page ")
        set_run_font(r1, latin_font=cfg.latin_font, cjk_font=cfg.cjk_font, size_pt=9.0, color=MUTED_RGB)
        append_field_run(fp, "PAGE", cfg, size_pt=9.0)
        r2 = fp.add_run(" of ")
        set_run_font(r2, latin_font=cfg.latin_font, cjk_font=cfg.cjk_font, size_pt=9.0, color=MUTED_RGB)
        append_field_run(fp, "NUMPAGES", cfg, size_pt=9.0)

    return doc


def _render_title_block(
    doc: docx.Document,
    cfg: DocStyleConfig,
    title: str,
    subtitle: str,
    meta_pairs: Sequence[tuple[str, str]],
) -> None:
    if title:
        tp = doc.add_paragraph()
        tp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        tp.paragraph_format.space_before = Pt(0)
        tp.paragraph_format.space_after = Pt(4 if subtitle else 10)
        tr = tp.add_run(title)
        set_run_font(
            tr,
            latin_font=cfg.latin_font,
            cjk_font=cfg.cjk_font,
            size_pt=16.0,
            bold=True,
            color=cfg.accent_rgb,
        )
    if subtitle:
        sp = doc.add_paragraph()
        sp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        sp.paragraph_format.space_before = Pt(0)
        sp.paragraph_format.space_after = Pt(8)
        sr = sp.add_run(subtitle)
        set_run_font(
            sr,
            latin_font=cfg.latin_font,
            cjk_font=cfg.cjk_font,
            size_pt=11.5,
            italic=True,
            color=MUTED_RGB,
        )
    if meta_pairs:
        mp = doc.add_paragraph()
        mp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        mp.paragraph_format.space_before = Pt(0)
        mp.paragraph_format.space_after = Pt(12)
        set_paragraph_border(mp, "bottom", BORDER_HEX, sz=4, space=6)
        meta_text = "  |  ".join(f"{k}: {v}" for k, v in meta_pairs if v)
        mr = mp.add_run(meta_text)
        set_run_font(mr, latin_font=cfg.latin_font, cjk_font=cfg.cjk_font, size_pt=9.5, color=MUTED_RGB)


def cmd_create(args: argparse.Namespace) -> int:
    import json

    meta: dict[str, str] = {}
    cover_table_rows: list[tuple[str, str]] = []
    blocks: list[dict[str, Any]] = []
    page_size = args.page_size
    accent = args.accent
    font = args.font
    cjk_font = DEFAULT_CJK_FONT
    header_text = ""
    footer_pages = True

    if args.from_markdown is not None:
        raw_md = _read_input_source(args.from_markdown)
        meta, blocks = parse_markdown_document(raw_md)
        page_size = meta.get("page_size", page_size)
        accent = meta.get("accent_color", accent)
        font = meta.get("font", font)
        cjk_font = meta.get("cjk_font", cjk_font)
        header_text = meta.get("header", "")
        if meta.get("footer", "").lower() in ("false", "none", "off", "0"):
            footer_pages = False
    else:
        spec = json.loads(_read_input_source(args.spec))
        page_size = spec.get("page_size", page_size)
        accent = spec.get("accent_color", accent)
        font = spec.get("font", font)
        cjk_font = spec.get("cjk_font", cjk_font)
        header_text = spec.get("header", "")
        footer_pages = spec.get("footer_pages", True)
        for key in ("title", "subtitle", "author", "date"):
            if key in spec and spec[key]:
                meta[key] = str(spec[key])
        if "cover_table" in spec and isinstance(spec["cover_table"], list):
            for entry in spec["cover_table"]:
                if isinstance(entry, dict):
                    cover_table_rows.append((str(entry.get("label", "")), str(entry.get("value", ""))))
                elif isinstance(entry, (list, tuple)) and len(entry) >= 2:
                    cover_table_rows.append((str(entry[0]), str(entry[1])))
        if "blocks" in spec:
            blocks = list(spec["blocks"])
        elif "markdown" in spec:
            blocks = parse_markdown_blocks(str(spec["markdown"]))

    title = args.title if args.title is not None else meta.get("title", "")
    subtitle = args.subtitle if args.subtitle is not None else meta.get("subtitle", "")
    header_text = header_text or title

    cfg = DocStyleConfig(latin_font=font, cjk_font=cjk_font, accent_hex=accent.lstrip("#"))
    doc = _configure_new_doc(page_size, header_text, footer_pages, cfg)

    meta_pairs = [
        ("Author", meta.get("author", "")),
        ("Date", meta.get("date", "")),
    ]
    meta_pairs = [(k, v) for k, v in meta_pairs if v]
    _render_title_block(doc, cfg, title, subtitle, meta_pairs)

    renderer = BlockRenderer(doc, cfg, indent_in=0.0)
    if cover_table_rows:
        avail = usable_width_dxa(doc)
        w1 = int(avail * 0.28)
        w2 = avail - w1
        tbl = doc.add_table(rows=len(cover_table_rows), cols=2)
        tbl.alignment = WD_TABLE_ALIGNMENT.LEFT
        tbl.autofit = False
        set_table_width_and_indent(tbl, [w1, w2], indent_dxa=0)
        style_table_borders(tbl, border_hex=BORDER_HEX, sz=4)
        for ri, (lbl, val) in enumerate(cover_table_rows):
            row = tbl.rows[ri]
            row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            c0, c1 = row.cells[0], row.cells[1]
            set_cell_width(c0, w1)
            set_cell_width(c1, w2)
            set_cell_shading(c0, ALT_ROW_HEX)
            set_cell_margins(c0, top=70, bottom=70, left=100, right=100)
            set_cell_margins(c1, top=70, bottom=70, left=100, right=100)
            p0, p1 = c0.paragraphs[0], c1.paragraphs[0]
            p0.paragraph_format.space_after = Pt(0)
            p1.paragraph_format.space_after = Pt(0)
            add_formatted_runs(p0, lbl, cfg, base_size=10.0, base_bold=True, base_color=cfg.accent_rgb)
            add_formatted_runs(p1, val, cfg, base_size=10.0, base_bold=False, base_color=TEXT_RGB)
        renderer.render_spacer(space_after=8.0)

    renderer.render_blocks(blocks)

    save_document(doc, args.output, verify=not args.no_verify, strict_placeholders=True)
    return 0


# ---------------------------------------------------------------------------
# Subcommand: fill-template
# ---------------------------------------------------------------------------


def _apply_cover_fills(doc: docx.Document, cover_fills: Sequence[dict[str, Any]], cfg: DocStyleConfig) -> None:
    for item in cover_fills:
        tbl_idx = int(item.get("table", 0))
        if tbl_idx < 0 or tbl_idx >= len(doc.tables):
            raise IndexError(f"Cover table index {tbl_idx} out of range (tables={len(doc.tables)})")
        tbl = doc.tables[tbl_idx]

        if "label" in item:
            target_label = str(item["label"]).strip().lower()
            matched_row = None
            for r in tbl.rows:
                if r.cells and r.cells[0].text.strip().lower() == target_label:
                    matched_row = r
                    break
            if matched_row is None:
                raise ValueError(f"Cover table {tbl_idx}: label {item['label']!r} not found")
            col_idx = int(item.get("col", 1))
            cell = matched_row.cells[col_idx]
        else:
            row_idx = int(item["row"])
            col_idx = int(item.get("col", 1))
            cell = tbl.rows[row_idx].cells[col_idx]

        p = cell.paragraphs[0]
        # Preserve original font size / face when present
        orig_font_name = cfg.latin_font
        orig_size_pt = 11.0
        if p.runs:
            r0 = p.runs[0]
            if r0.font.name:
                orig_font_name = r0.font.name
            if r0.font.size:
                orig_size_pt = r0.font.size.pt
        p.text = ""
        run = p.add_run(str(item.get("value", "")))
        set_run_font(
            run,
            latin_font=orig_font_name,
            cjk_font=cfg.cjk_font,
            size_pt=orig_size_pt,
            bold=False,
            color=TEXT_RGB,
        )


def _replace_in_paragraph(p, replacements: dict[str, str], cfg: DocStyleConfig) -> None:
    full = p.text
    if not any(k in full for k in replacements):
        return
    # Try per-run replacement first so multi-style runs stay intact
    for run in p.runs:
        txt = run.text
        for old, new in replacements.items():
            if old in txt:
                txt = txt.replace(old, new)
        run.text = txt
    # Fallback if a placeholder spanned multiple runs
    if any(k in p.text for k in replacements):
        new_full = p.text
        for old, new in replacements.items():
            new_full = new_full.replace(old, new)
        orig_font = p.runs[0].font.name if (p.runs and p.runs[0].font.name) else cfg.latin_font
        orig_sz = p.runs[0].font.size.pt if (p.runs and p.runs[0].font.size) else cfg.body_size_pt
        p.text = ""
        r = p.add_run(new_full)
        set_run_font(r, latin_font=orig_font, cjk_font=cfg.cjk_font, size_pt=orig_sz, color=TEXT_RGB)


def _apply_replacements(doc: docx.Document, replacements: dict[str, str], cfg: DocStyleConfig) -> None:
    if not replacements:
        return
    for p in doc.paragraphs:
        _replace_in_paragraph(p, replacements, cfg)
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    _replace_in_paragraph(p, replacements, cfg)


def _resolve_insertion_anchors(
    doc: docx.Document, insertions: Sequence[dict[str, Any]]
) -> list[Any]:
    """Resolve all anchor paragraphs on the original template BEFORE mutating the XML body."""
    paragraphs = list(doc.paragraphs)
    resolved: list[Any] = []
    seq_cursor = 0

    for idx, ins in enumerate(insertions):
        anchor_text = ins.get("anchor_text")
        anchor_contains = ins.get("anchor_contains")
        if not anchor_text and not anchor_contains:
            raise ValueError(f"Insertion {idx}: must provide 'anchor_text' or 'anchor_contains'")

        prev_contains = ins.get("prev_contains")
        occurrence = ins.get("occurrence")

        def _matches(pi: int) -> bool:
            txt = paragraphs[pi].text.strip()
            if anchor_text is not None and txt != anchor_text.strip():
                return False
            if anchor_contains is not None and anchor_contains not in paragraphs[pi].text:
                return False
            if prev_contains is not None:
                # Check immediately preceding paragraph or nearest preceding non-empty paragraph
                prev_texts = [paragraphs[pi - 1].text] if pi > 0 else [""]
                for back in range(pi - 1, -1, -1):
                    if paragraphs[back].text.strip():
                        prev_texts.append(paragraphs[back].text)
                        break
                if not any(prev_contains in pt for pt in prev_texts):
                    return False
            return True

        matched_idx = None
        if occurrence is not None:
            occ_target = int(occurrence)
            seen = 0
            for pi in range(len(paragraphs)):
                if _matches(pi):
                    seen += 1
                    if seen == occ_target:
                        matched_idx = pi
                        break
        else:
            for pi in range(seq_cursor, len(paragraphs)):
                if _matches(pi):
                    matched_idx = pi
                    seq_cursor = pi + 1
                    break

        if matched_idx is None:
            desc = anchor_text or anchor_contains
            raise ValueError(
                f"Insertion {idx}: failed to match anchor {desc!r} "
                f"(prev_contains={prev_contains!r}, occurrence={occurrence!r})"
            )
        resolved.append(paragraphs[matched_idx])

    return resolved


def _collect_spec_strings(spec: dict[str, Any]) -> str:
    """Gather newly provided user strings for targeted placeholder safety check."""
    buf: list[str] = []
    for cf in spec.get("cover_fills", []):
        buf.append(str(cf.get("value", "")))
    for v in spec.get("replacements", {}).values():
        buf.append(str(v))
    for ins in spec.get("insertions", []):
        buf.append(str(ins.get("header", "")))
        buf.append(str(ins.get("markdown", "")))
        for blk in ins.get("blocks", []):
            buf.append(str(blk))
    return "\n".join(buf)


def cmd_fill_template(args: argparse.Namespace) -> int:
    import json

    tpl_abs = os.path.abspath(args.template)
    out_abs = os.path.abspath(args.output)
    same_file = tpl_abs == out_abs or (os.path.exists(out_abs) and os.path.samefile(tpl_abs, out_abs))
    if same_file and not args.overwrite_template:
        print(
            f"ERROR: Refusing to overwrite template file {args.template!r} without --overwrite-template.",
            file=sys.stderr,
        )
        return 1

    spec = json.loads(_read_input_source(args.spec))
    cfg = DocStyleConfig(
        latin_font=spec.get("font", DEFAULT_FONT),
        cjk_font=spec.get("cjk_font", DEFAULT_CJK_FONT),
        accent_hex=str(spec.get("accent_color", DEFAULT_ACCENT_HEX)).lstrip("#"),
        body_size_pt=float(spec.get("body_size_pt", 10.5)),
    )

    doc = docx.Document(args.template)

    if "cover_fills" in spec:
        _apply_cover_fills(doc, spec["cover_fills"], cfg)

    if "replacements" in spec:
        _apply_replacements(doc, spec["replacements"], cfg)

    insertions = spec.get("insertions", [])
    anchors = _resolve_insertion_anchors(doc, insertions)

    for ins, anchor_p in zip(insertions, anchors):
        indent_in = float(ins.get("indent_in", 0.15))
        renderer = BlockRenderer(doc, cfg, indent_in=indent_in, anchor_paragraph=anchor_p)
        if ins.get("header"):
            renderer.render_banner_header(str(ins["header"]))
        if ins.get("markdown"):
            renderer.render_blocks(parse_markdown_blocks(str(ins["markdown"])))
        if ins.get("blocks"):
            renderer.render_blocks(ins["blocks"])
        if ins.get("end_spacer", True):
            renderer.render_spacer(space_after=6.0)

    if not args.no_verify:
        spec_text = _collect_spec_strings(spec)
        for token in PLACEHOLDER_TOKENS:
            if token in spec_text:
                raise RuntimeError(f"Unresolved placeholder token {token!r} found in spec content.")
    save_document(doc, args.output, verify=not args.no_verify, strict_placeholders=False)
    return 0


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="docx_builder.py",
        description="Inspect, create, or fill Word (.docx) documents cleanly without ad-hoc scripts.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inspect = sub.add_parser("inspect", help="Inspect tables and paragraphs of a .docx file.")
    p_inspect.add_argument("input", help="Path to the .docx file to inspect.")
    p_inspect.add_argument("--max-paragraphs", type=int, default=200, help="Max paragraphs to print (0 = all).")
    p_inspect.add_argument("--non-empty", action="store_true", help="Only print non-empty paragraphs.")
    p_inspect.set_defaults(func=cmd_inspect)

    p_create = sub.add_parser("create", help="Create a new formatted .docx from Markdown or JSON.")
    p_create.add_argument("--output", required=True, help="Output .docx path.")
    src_group = p_create.add_mutually_exclusive_group(required=True)
    src_group.add_argument("--from-markdown", help="Markdown file path or '-' for stdin.")
    src_group.add_argument("--spec", help="JSON spec file path or '-' for stdin.")
    p_create.add_argument("--title", default=None, help="Override document title.")
    p_create.add_argument("--subtitle", default=None, help="Override document subtitle.")
    p_create.add_argument("--page-size", choices=["A4", "Letter"], default="A4", help="Page size (default: A4).")
    p_create.add_argument("--font", default=DEFAULT_FONT, help=f"Primary font (default: {DEFAULT_FONT}).")
    p_create.add_argument("--accent", default=DEFAULT_ACCENT_HEX, help=f"Accent hex color (default: {DEFAULT_ACCENT_HEX}).")
    p_create.add_argument("--no-verify", action="store_true", help="Skip automatic OOXML verification.")
    p_create.set_defaults(func=cmd_create)

    p_fill = sub.add_parser("fill-template", help="Fill and insert answers into an existing .docx template.")
    p_fill.add_argument("--template", required=True, help="Read-only source template .docx path.")
    p_fill.add_argument("--output", required=True, help="Destination .docx path.")
    p_fill.add_argument("--spec", required=True, help="JSON spec file path or '-' for stdin.")
    p_fill.add_argument("--overwrite-template", action="store_true", help="Allow overwriting --template if paths match.")
    p_fill.add_argument("--no-verify", action="store_true", help="Skip automatic OOXML verification.")
    p_fill.set_defaults(func=cmd_fill_template)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
