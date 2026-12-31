#!/usr/bin/env python3
"""Generate M&A / Investment Due-Diligence Executive Memo & Red-Flag Brief (.docx) for due-diligence-skill.

Features:
  - Single-page full-bleed dark-navy hardcover book cover (behind-text wp:anchor A4 artwork
    with >= 6.5 cm bottom safety margin so Page 1 never spills onto Page 2).
  - Page 2 Executive Summary (4-KPI Strip + 2x2 Core Verdict Cards + Chapter Directory).
  - All offline ECharts SVG charts extracted directly from deliver_dd_archive.py and
    batch-rasterized with the cover artwork into 2x Retina PNGs in ONE Playwright Chromium pass,
    embedded cleanly in bordered figure frames alongside their thematic sections.
  - Strict 7-class semantic highlighting, formal caliber & data hygiene disclosures, and glossary.
"""
from __future__ import annotations

import html as _html
import io
import pathlib
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import docx
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor

from dd_forensics import build_dd_forensics
from dd_memo_model import build_dd_dossier_model
from deliver_dd_archive import render_dd_archive_html
from v2_visual_kit import (
    DOMAIN_GLOSSARY,
    _extract_caliber,
    _extract_exec_cards,
    _extract_hygiene_summary,
    get_domain_glossary,
    sanitize_scope_copy,
)

_NAVY = "0B3768"
_COVER_GOLD = "D4AF6A"
_COVER_GOLD_LIGHT = "E2C17A"
_ACCENT = "0369A1"
_SLATE = "334155"
_MUTED = "64748B"
_INK = "0F172A"
_RISK = "B91C1C"
_WARN = "B45309"
_UP = "047857"

_LIGHT_BG = "E8F1FA"
_ZEBRA_BG = "F8FBFF"
_AMBER_BG = "FEF3C7"
_RED_BG = "FEE2E2"
_GREEN_BG = "ECFDF5"
_PANEL_BG = "F8FAFC"

_CN_NUMS = ["一", "二", "三", "四", "五", "六", "七", "八", "九", "十"]

_TONE_STYLE: Dict[str, Tuple[str, str]] = {
    "navy": (_NAVY, _LIGHT_BG),
    "accent": (_ACCENT, _LIGHT_BG),
    "warn": (_WARN, _AMBER_BG),
    "risk": (_RISK, _RED_BG),
    "ok": (_UP, _GREEN_BG),
}

_HL_TOKEN_RE = re.compile(
    r"(?P<tag>【[^】]{1,42}】)"
    r"|(?P<warn>补充核验后推进|交割先决条件\(CP\)|中优先级关注|中关注|需人工复核|审慎核查|公开性边界|统计口径分层|持续监控项|定向提示)"
    r"|(?P<risk>暂缓交易|评分-现实严重背离|评分-现实背离|严重背离|重大风险|P0\s*主体阻断|P0\s*高危传导|Red Flag|失信被执行人?|限制高消费|破产重整|欠税公告|严重违法|高关注|高风险|阻断|异常背离)"
    r"|(?P<up>可推进尽调|当前清洁|高置信(?:（[^）]{1,18}）|\([^)]{1,18}\))?|已确认|已核查处理|未见高优先级|公开记录为\s*0|合规有效)"
    r"|(?P<act>原件核验|现场核验|完税证明|专项赔偿|解押证明|剥离清单|独立审计|签署CP|补充核查)"
    r"|(?P<kw>「[^」]{1,42}」)"
    r"|(?P<num>(?:约\s*)?\d[\d,]*(?:\.\d+)?(?:\s*(?:亿元|万元|万|%|项|条|家|次|件|笔|个年度|天|个月|年))|P[012](?:/P[12])?|\b20\d{2}-\d{2}-\d{2}\b)"
)

_HL_STYLE_MAP: Dict[str, Tuple[str, bool]] = {
    "tag": (_NAVY, True),
    "warn": (_WARN, True),
    "risk": (_RISK, True),
    "up": (_UP, True),
    "act": (_ACCENT, True),
    "kw": (_NAVY, True),
    "num": (_ACCENT, True),
}


def _fmt_nested(val: Any) -> str:
    if val in (None, "", [], {}):
        return "-"
    if isinstance(val, Mapping):
        if "value" in val and any(k in val for k in ("coinType", "unit")):
            raw_v = val.get("value")
            unit = str(val.get("unit") or "").strip()
            coin = str(val.get("coinType") or "").strip()
            try:
                num = float(raw_v)
                num_txt = f"{int(num):,}" if num.is_integer() else f"{num:,.2f}".rstrip("0").rstrip(".")
            except (TypeError, ValueError):
                num_txt = str(raw_v).strip()
            return f"{num_txt}{' ' + unit if unit else ''}{f'（{coin}）' if coin else ''}".strip() or "-"
        return "；".join(f"{k}: {_fmt_nested(v)}" for k, v in val.items() if v not in (None, "", [], {})) or "-"
    if isinstance(val, (list, tuple)):
        parts = [_fmt_nested(x) for x in val if x not in (None, "", [], {})]
        return "、".join(p for p in parts if p != "-") or "-"
    return str(val)


def _clean_text(val: Any, default: str = "-") -> str:
    if val in (None, "", [], {}):
        return default
    raw = _fmt_nested(val)
    txt = sanitize_scope_copy(raw)
    txt = re.sub(r"\*\*([^*]+?)\*\*", r"\1", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt or default


def _set_shading(cell, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(old)
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>')
    after_shd = {qn("w:noWrap"), qn("w:tcMar"), qn("w:textDirection"), qn("w:tcFitText"), qn("w:vAlign"), qn("w:hideMark")}
    for idx, child in enumerate(list(tc_pr)):
        if child.tag in after_shd:
            tc_pr.insert(idx, shd)
            return
    tc_pr.append(shd)


def _set_cell_borders(
    cell,
    *,
    top: Optional[Tuple[str, int]] = None,
    bottom: Optional[Tuple[str, int]] = None,
    left: Optional[Tuple[str, int]] = None,
    right: Optional[Tuple[str, int]] = None,
) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:tcBorders")):
        tc_pr.remove(old)
    parts: List[str] = []
    for side, spec in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        if spec is None:
            parts.append(f'<w:{side} w:val="none"/>')
        else:
            col, sz = spec
            parts.append(f'<w:{side} w:val="single" w:sz="{sz}" w:space="0" w:color="{col}"/>')
    bdr = parse_xml(f'<w:tcBorders {nsdecls("w")}>{"".join(parts)}</w:tcBorders>')
    after_bdr = {qn("w:shd"), qn("w:noWrap"), qn("w:tcMar"), qn("w:textDirection"), qn("w:tcFitText"), qn("w:vAlign"), qn("w:hideMark")}
    for idx, child in enumerate(list(tc_pr)):
        if child.tag in after_bdr:
            tc_pr.insert(idx, bdr)
            return
    tc_pr.append(bdr)


def _set_margins(cell, *, top: int = 70, bottom: int = 70, left: int = 100, right: int = 100) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:tcMar")):
        tc_pr.remove(old)
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tc_mar.append(node)
    after_mar = {qn("w:textDirection"), qn("w:tcFitText"), qn("w:vAlign"), qn("w:hideMark")}
    for idx, child in enumerate(list(tc_pr)):
        if child.tag in after_mar:
            tc_pr.insert(idx, tc_mar)
            return
    tc_pr.append(tc_mar)


def _insert_tbl_borders(tbl_pr, xml_str: str) -> None:
    for old in tbl_pr.findall(qn("w:tblBorders")):
        tbl_pr.remove(old)
    borders = parse_xml(xml_str)
    for idx, child in enumerate(list(tbl_pr)):
        if child.tag in (qn("w:shd"), qn("w:tblLayout"), qn("w:tblCellMar"), qn("w:tblLook")):
            tbl_pr.insert(idx, borders)
            return
    tbl_pr.append(borders)


def _set_table_borders(table, inner_color: str = "CBD5E1") -> None:
    _insert_tbl_borders(
        table._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="6" w:space="0" w:color="{_NAVY}"/>'
        '<w:left w:val="none"/>'
        f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="{_NAVY}"/>'
        '<w:right w:val="none"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{inner_color}"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{inner_color}"/>'
        '</w:tblBorders>',
    )


def _set_box_borders(table, border_color: str = "CBD5E1", sz: int = 6) -> None:
    _insert_tbl_borders(
        table._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="{sz}" w:space="0" w:color="{border_color}"/>'
        f'<w:left w:val="single" w:sz="{sz}" w:space="0" w:color="{border_color}"/>'
        f'<w:bottom w:val="single" w:sz="{sz}" w:space="0" w:color="{border_color}"/>'
        f'<w:right w:val="single" w:sz="{sz}" w:space="0" w:color="{border_color}"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{border_color}"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{border_color}"/>'
        '</w:tblBorders>',
    )


def _set_table_exact_width(table, total_dxa: int, col_widths_dxa: Sequence[int]) -> None:
    tbl_pr = table._tbl.tblPr
    tbl_w = tbl_pr.find(qn("w:tblW"))
    if tbl_w is None:
        tbl_w = OxmlElement("w:tblW")
        tbl_pr.insert(0, tbl_w)
    tbl_w.set(qn("w:w"), str(total_dxa))
    tbl_w.set(qn("w:type"), "dxa")
    tbl_grid = table._tbl.tblGrid
    if tbl_grid is not None:
        for gc, w_dxa in zip(tbl_grid.findall(qn("w:gridCol")), col_widths_dxa):
            gc.set(qn("w:w"), str(w_dxa))


def _set_east_asia_font(run, font_name: str = "PingFang SC") -> None:
    run.font.name = font_name
    r_pr = run._r.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    r_fonts.set(qn("w:ascii"), font_name)
    r_fonts.set(qn("w:hAnsi"), font_name)
    r_fonts.set(qn("w:eastAsia"), font_name)


def _style_run(run, *, size: float = 9.0, bold: bool = False, color: str = _INK) -> None:
    _set_east_asia_font(run, "PingFang SC")
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)


def _add_highlighted_runs(
    paragraph,
    text: Any,
    *,
    base_size: float = 8.8,
    base_color: str = _INK,
    base_bold: bool = False,
) -> None:
    clean = _clean_text(text, default="-")
    if clean == "-":
        _style_run(paragraph.add_run("-"), size=base_size, bold=base_bold, color=_MUTED)
        return
    pos = 0
    for m in _HL_TOKEN_RE.finditer(clean):
        if m.start() > pos:
            _style_run(
                paragraph.add_run(clean[pos:m.start()]),
                size=base_size,
                bold=base_bold,
                color=base_color,
            )
        grp = m.lastgroup or "num"
        hl_color, hl_bold = _HL_STYLE_MAP.get(grp, (_ACCENT, True))
        _style_run(paragraph.add_run(m.group(0)), size=base_size, bold=hl_bold, color=hl_color)
        pos = m.end()
    if pos < len(clean):
        _style_run(
            paragraph.add_run(clean[pos:]),
            size=base_size,
            bold=base_bold,
            color=base_color,
        )


def _add_section_heading(doc: docx.Document, title: str, subtitle: str = "") -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(11)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    _style_run(p.add_run(_clean_text(title, title)), size=11.5, bold=True, color=_NAVY)
    p_pr = p._p.get_or_add_pPr()
    p_bdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="8" w:space="3" w:color="{_NAVY}"/></w:pBdr>'
    )
    after_bdr = {
        qn("w:shd"), qn("w:tabs"), qn("w:suppressAutoHyphens"), qn("w:kinsoku"),
        qn("w:wordWrap"), qn("w:overflowPunct"), qn("w:topLinePunct"), qn("w:autoSpaceDE"),
        qn("w:autoSpaceDN"), qn("w:bidi"), qn("w:adjustRightInd"), qn("w:snapToGrid"),
        qn("w:spacing"), qn("w:ind"), qn("w:contextualSpacing"), qn("w:mirrorIndents"),
        qn("w:suppressOverlap"), qn("w:jc"), qn("w:textDirection"), qn("w:textAlignment"),
        qn("w:textboxTightWrap"), qn("w:outlineLvl"), qn("w:divId"), qn("w:cnfStyle"), qn("w:rPr"),
    }
    for idx, child in enumerate(list(p_pr)):
        if child.tag in after_bdr:
            p_pr.insert(idx, p_bdr)
            break
    else:
        p_pr.append(p_bdr)
    if subtitle:
        sp = doc.add_paragraph()
        sp.paragraph_format.space_before = Pt(0)
        sp.paragraph_format.space_after = Pt(4)
        sp.paragraph_format.keep_with_next = True
        _style_run(sp.add_run(_clean_text(subtitle, "")), size=8.5, color=_MUTED)


def _add_sub_heading(doc: docx.Document, title: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(7)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    _style_run(p.add_run(_clean_text(title, title)), size=10.0, bold=True, color=_ACCENT)


def _add_callout(
    doc: docx.Document,
    title: str,
    body_lines: Sequence[str],
    *,
    bg_hex: str = _LIGHT_BG,
    border_hex: str = _NAVY,
) -> None:
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _insert_tbl_borders(
        tbl._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="none"/>'
        f'<w:left w:val="single" w:sz="24" w:space="0" w:color="{border_hex}"/>'
        '<w:bottom w:val="none"/>'
        '<w:right w:val="none"/>'
        '</w:tblBorders>',
    )
    row = tbl.rows[0]
    row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    cell = row.cells[0]
    cell.width = Cm(17.4)
    _set_shading(cell, bg_hex)
    _set_margins(cell, top=80, bottom=80, left=140, right=120)
    p0 = cell.paragraphs[0]
    p0.paragraph_format.space_before = Pt(0)
    p0.paragraph_format.space_after = Pt(3 if body_lines else 0)
    _style_run(p0.add_run(_clean_text(title, "")), size=9.5, bold=True, color=border_hex)
    for idx, line in enumerate(body_lines):
        if not str(line or "").strip():
            continue
        p = cell.add_paragraph()
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0 if idx == len(body_lines) - 1 else 3)
        _add_highlighted_runs(p, line, base_size=8.6, base_color=_SLATE)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)


def _add_styled_table(
    doc: docx.Document,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths_cm: Sequence[float],
    *,
    bold_first_col: bool = True,
    highlight_cols: set[int] | None = None,
    empty_note: str = "",
    cell_pad_v: int = 58,
) -> None:
    if not rows:
        if empty_note:
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(5)
            _style_run(p.add_run(f"• {_clean_text(empty_note, '')}"), size=8.8, color=_MUTED)
        return

    hl_cols = highlight_cols or set()
    tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _set_table_borders(tbl)

    hdr_row = tbl.rows[0]
    hdr_tr_pr = hdr_row._tr.get_or_add_trPr()
    hdr_tr_pr.append(OxmlElement("w:tblHeader"))
    hdr_tr_pr.append(OxmlElement("w:cantSplit"))
    for i, h in enumerate(headers):
        c = hdr_row.cells[i]
        c.width = Cm(widths_cm[i])
        _set_shading(c, _NAVY)
        _set_margins(c, top=72, bottom=72, left=92, right=92)
        c.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        p = c.paragraphs[0]
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        _style_run(p.add_run(_clean_text(h, str(h))), size=8.8, bold=True, color="FFFFFF")

    for r_i, r_vals in enumerate(rows):
        row = tbl.rows[r_i + 1]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        bg = _ZEBRA_BG if r_i % 2 == 1 else "FFFFFF"
        for c_i, val in enumerate(r_vals):
            c = row.cells[c_i]
            c.width = Cm(widths_cm[c_i])
            _set_shading(c, bg)
            _set_margins(c, top=cell_pad_v, bottom=cell_pad_v, left=92, right=92)
            c.vertical_alignment = WD_ALIGN_VERTICAL.TOP
            p = c.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            txt = _clean_text(val, default="-")
            if c_i in hl_cols:
                _add_highlighted_runs(
                    p,
                    txt,
                    base_size=8.4,
                    base_color=_INK,
                    base_bold=(bold_first_col and c_i == 0),
                )
            else:
                _style_run(
                    p.add_run(txt),
                    size=8.4,
                    bold=(bold_first_col and c_i == 0),
                    color=_INK if txt != "-" else _MUTED,
                )

    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)


# --------------------------------------------------------------------------- #
# Chart Extraction & Single-Batch 2x Retina PNG Rasterizer (Playwright)
# --------------------------------------------------------------------------- #

def _extract_labeled_svgs(archive_html: str) -> List[Tuple[str, str, str, int]]:
    """Extract all pre-rendered static ECharts SVGs and their titles from archive_html."""
    charts: List[Tuple[str, str, str, int]] = []
    if not archive_html or "<svg" not in archive_html:
        return charts
    for idx, m in enumerate(
        re.finditer(
            r'<div class="chart-card">[\s\S]*?<div class="panel-title">([\s\S]*?)</div>[\s\S]*?(<svg[\s\S]*?</svg>)',
            archive_html,
        ),
        start=1,
    ):
        raw_title = re.sub(r"<[^>]+>", "", m.group(1))
        title = _clean_text(_html.unescape(raw_title), f"可视化图表 {idx}")
        svg = m.group(2)
        charts.append((f"chart_{idx}", title, svg, 920))
    return charts


def _build_cover_bg_svg() -> str:
    """Build full-bleed A4 (840x1188 = 210x297mm) dark-navy hardcover background SVG (zero text)."""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 840 1188" width="840" height="1188">'
        '<defs>'
        '<linearGradient id="bgTop" x1="0" y1="0" x2="0.85" y2="1">'
        '<stop offset="0%" stop-color="#102F57"/>'
        '<stop offset="52%" stop-color="#0B2444"/>'
        '<stop offset="100%" stop-color="#081B35"/>'
        '</linearGradient>'
        '<linearGradient id="bgBot" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0%" stop-color="#071931"/>'
        '<stop offset="100%" stop-color="#051123"/>'
        '</linearGradient>'
        '<linearGradient id="spineShadow" x1="0" y1="0" x2="1" y2="0">'
        '<stop offset="0%" stop-color="#030B17" stop-opacity="0.48"/>'
        '<stop offset="100%" stop-color="#030B17" stop-opacity="0"/>'
        '</linearGradient>'
        '</defs>'
        '<rect x="0" y="0" width="840" height="656" fill="url(#bgTop)"/>'
        '<circle cx="760" cy="180" r="330" fill="none" stroke="#60A5FA" stroke-opacity="0.08" stroke-width="1.5"/>'
        '<circle cx="760" cy="180" r="240" fill="none" stroke="#D4AF6A" stroke-opacity="0.10" stroke-width="1.2"/>'
        '<circle cx="760" cy="180" r="150" fill="none" stroke="#93C5FD" stroke-opacity="0.08" stroke-width="1"/>'
        '<line x1="500" y1="0" x2="840" y2="340" stroke="#93C5FD" stroke-opacity="0.06" stroke-width="1"/>'
        '<line x1="580" y1="0" x2="840" y2="260" stroke="#D4AF6A" stroke-opacity="0.08" stroke-width="1"/>'
        '<rect x="0" y="656" width="840" height="532" fill="url(#bgBot)"/>'
        '<rect x="0" y="655" width="840" height="2.2" fill="#D4AF6A"/>'
        '<rect x="0" y="0" width="26" height="1188" fill="url(#spineShadow)"/>'
        '<rect x="0" y="0" width="216" height="22" fill="#D4AF6A"/>'
        '<rect x="216" y="0" width="624" height="22" fill="#1A6FD1"/>'
        '<rect x="0" y="1170" width="216" height="18" fill="#D4AF6A"/>'
        '<rect x="216" y="1170" width="624" height="18" fill="#1A6FD1"/>'
        '</svg>'
    )


from chart_evidence import bind_chart_sources, launch_chart_browser


@bind_chart_sources
def _rasterize_svgs_to_png_bytes(items: Sequence[Tuple[str, str, int]]) -> Dict[str, bytes]:
    """Batch-render (key, svg_str, css_width_px) into 2x Retina PNG bytes in ONE Playwright pass."""
    if not items:
        return {}
    blocks: List[str] = []
    for idx, (key, svg, width_px) in enumerate(items):
        is_bleed = key == "_cover_bg"
        wrap_style = (
            f"display:inline-block;background:transparent;padding:0;width:{int(width_px)}px;box-sizing:border-box;"
            if is_bleed
            else f"display:inline-block;background:#ffffff;padding:8px 10px;width:{int(width_px)}px;box-sizing:border-box;"
        )
        blocks.append(
            f'<div class="svg-wrap" id="svg_{idx}" data-key="{_html.escape(key, quote=True)}" style="{wrap_style}">'
            f'{svg}</div>'
        )
    doc_html = (
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        "body{margin:0;padding:12px;background:#ffffff;"
        "font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Hiragino Sans GB','Microsoft YaHei','Noto Sans CJK SC','Noto Sans SC','Source Han Sans SC','WenQuanYi Micro Hei',sans-serif;}"
        ".svg-wrap{margin-bottom:16px;}"
        ".svg-wrap svg{display:block;width:100%;height:auto;}"
        "</style></head><body>" + "".join(blocks) + "</body></html>"
    )
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        raise RuntimeError(f"Word 图表栅格化需要 Playwright + Chromium：{exc}") from exc

    png_map: Dict[str, bytes] = {}
    with sync_playwright() as p:
        browser = launch_chart_browser(p)
        try:
            ctx = browser.new_context(viewport={"width": 1080, "height": 1400}, device_scale_factor=2)
            page = ctx.new_page()
            page.set_content(doc_html, wait_until="load")
            for idx, (key, _, _) in enumerate(items):
                png_bytes = page.locator(f"#svg_{idx}").screenshot(type="png")
                if not png_bytes:
                    raise RuntimeError(f"图表 {key} 栅格化返回空图片")
                png_map[key] = png_bytes
        finally:
            browser.close()
    return png_map


def _add_figure_block(
    doc: docx.Document,
    title: str,
    png_bytes: bytes,
    *,
    width_cm: float = 16.4,
    caption_note: str = "",
) -> None:
    """Embed a crisp 2x Retina chart PNG inside a bordered, page-break-safe figure frame."""
    tbl = doc.add_table(rows=2, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _set_box_borders(tbl, border_color="CBD5E1", sz=6)

    r0 = tbl.rows[0]
    r0._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    c0 = r0.cells[0]
    c0.width = Cm(17.4)
    _set_shading(c0, _PANEL_BG)
    _set_margins(c0, top=65, bottom=65, left=120, right=120)
    p0 = c0.paragraphs[0]
    p0.paragraph_format.space_before = Pt(0)
    p0.paragraph_format.space_after = Pt(0)
    p0.paragraph_format.keep_with_next = True
    _style_run(p0.add_run(_clean_text(title, "可视化图谱")), size=9.0, bold=True, color=_NAVY)

    r1 = tbl.rows[1]
    r1._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    c1 = r1.cells[0]
    c1.width = Cm(17.4)
    _set_shading(c1, "FFFFFF")
    _set_margins(c1, top=80, bottom=80, left=80, right=80)
    p1 = c1.paragraphs[0]
    p1.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p1.paragraph_format.space_before = Pt(0)
    p1.paragraph_format.space_after = Pt(3 if caption_note else 0)
    p1.add_run().add_picture(io.BytesIO(png_bytes), width=Cm(width_cm))

    if caption_note:
        pn = c1.add_paragraph()
        pn.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pn.paragraph_format.space_before = Pt(0)
        pn.paragraph_format.space_after = Pt(0)
        _style_run(pn.add_run(_clean_text(caption_note, "")), size=7.8, color=_MUTED)

    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(5)


def _attach_full_bleed_page_bg(paragraph, bg_png_bytes: bytes) -> None:
    """Attach behind-text full-bleed A4 (21.0x29.7cm) floating background consuming zero flow height."""
    run = paragraph.add_run()
    run.add_picture(io.BytesIO(bg_png_bytes), width=Cm(21.0), height=Cm(29.7))
    drawing = run._r.find(qn("w:drawing"))
    if drawing is None:
        return
    inline = drawing.find(qn("wp:inline"))
    if inline is None:
        return

    extent = inline.find(qn("wp:extent"))
    doc_pr = inline.find(qn("wp:docPr"))
    c_nv = inline.find(qn("wp:cNvGraphicFramePr"))
    graphic = inline.find(qn("a:graphic"))

    anchor = parse_xml(
        f'<wp:anchor {nsdecls("wp")} '
        'distT="0" distB="0" distL="0" distR="0" '
        'simplePos="0" relativeHeight="0" '
        'behindDoc="1" locked="0" layoutInCell="0" allowOverlap="1">'
        '<wp:simplePos x="0" y="0"/>'
        '<wp:positionH relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionH>'
        '<wp:positionV relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionV>'
        '</wp:anchor>'
    )
    if extent is not None:
        extent.set("cx", "7560000")
        extent.set("cy", "10692000")
        anchor.append(extent)
    anchor.append(parse_xml(f'<wp:effectExtent {nsdecls("wp")} l="0" t="0" r="0" b="0"/>'))
    anchor.append(parse_xml(f'<wp:wrapNone {nsdecls("wp")}/>'))
    if doc_pr is not None:
        doc_pr.set("name", "BookCoverBackground")
        anchor.append(doc_pr)
    if c_nv is not None:
        anchor.append(c_nv)
    if graphic is not None:
        anchor.append(graphic)

    drawing.remove(inline)
    drawing.append(anchor)


def _add_cover_page(
    doc: docx.Document,
    *,
    subject_name: str,
    verdict_level: str,
    confirm_reason: str,
    dry_run: bool,
    gen_date: str,
    deep_on: bool,
    cover_bg_png: Optional[bytes] = None,
) -> None:
    """Render single-page full-bleed dark-navy book cover with >= 6.5 cm bottom safety margin."""
    p_en = doc.add_paragraph()
    p_en.paragraph_format.space_before = Pt(4)
    p_en.paragraph_format.space_after = Pt(4)
    if cover_bg_png:
        _attach_full_bleed_page_bg(p_en, cover_bg_png)
    _style_run(p_en.add_run("DUE DILIGENCE & RISK REVIEW  ·  EXECUTIVE MEMO"), size=8.6, color="86A9D2")

    p_cat = doc.add_paragraph()
    p_cat.paragraph_format.space_before = Pt(0)
    p_cat.paragraph_format.space_after = Pt(0)
    _style_run(p_cat.add_run("投并购与合作风险尽调 · 专项决策报告"), size=11.5, bold=True, color=_COVER_GOLD_LIGHT)

    p_rule = doc.add_paragraph()
    p_rule.paragraph_format.space_before = Pt(92)
    p_rule.paragraph_format.space_after = Pt(12)
    _style_run(p_rule.add_run("━━━━━━━━"), size=10.5, bold=True, color=_COVER_GOLD)

    p_main = doc.add_paragraph()
    p_main.paragraph_format.space_before = Pt(0)
    p_main.paragraph_format.space_after = Pt(10)
    p_main.paragraph_format.line_spacing = 1.18
    title_sz = 26.5 if len(subject_name) <= 15 else (22.5 if len(subject_name) <= 22 else 19.0)
    _style_run(p_main.add_run(subject_name), size=title_sz, bold=True, color="FFFFFF")

    p_sub = doc.add_paragraph()
    p_sub.paragraph_format.space_before = Pt(0)
    p_sub.paragraph_format.space_after = Pt(14)
    _style_run(p_sub.add_run("尽调风险备忘录与交易核验清单"), size=15.5, bold=True, color="D6E7FA")

    pillars = ["工商身份与股权结构", "七类司法独立统计", "DDRL 现场核验底稿"]
    if deep_on:
        pillars.append("子公司风险传导穿透")
    p_pil = doc.add_paragraph()
    p_pil.paragraph_format.space_before = Pt(0)
    p_pil.paragraph_format.space_after = Pt(8)
    _style_run(p_pil.add_run("   ｜   ".join(pillars)), size=10.0, bold=True, color=_COVER_GOLD_LIGHT)

    p_role = doc.add_paragraph()
    p_role.paragraph_format.space_before = Pt(0)
    p_role.paragraph_format.space_after = Pt(0)
    _style_run(p_role.add_run(f"核查定性：{_clean_text(verdict_level, '-')}"), size=9.8, color="94B6DA")

    # Compact breathing gap placing colophon cleanly below y=16.5cm gold rule, ending around y=21.0cm
    # (>= 6.5 cm bottom safety margin inside 26.1cm printable box -> mathematically impossible to spill)
    gap_pt = 128 if len(subject_name) <= 15 else (98 if len(subject_name) <= 26 else 74)
    p_gap = doc.add_paragraph()
    p_gap.paragraph_format.space_before = Pt(gap_pt)
    p_gap.paragraph_format.space_after = Pt(0)
    p_gap.paragraph_format.line_spacing = Pt(1)
    p_gap.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY

    status_lbl = "离线样例演练数据" if dry_run else "多域公开工商、司法及监管信息实采"
    colophon_rows = [
        ("尽调标的", subject_name),
        ("主体确认", _clean_text(confirm_reason, "-")),
        ("数据形态", status_lbl),
        ("报告日期", gen_date),
    ]
    ftbl = doc.add_table(rows=len(colophon_rows), cols=2)
    ftbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    ftbl.autofit = False
    _set_table_exact_width(ftbl, 9185, (1701, 7484))
    _insert_tbl_borders(
        ftbl._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="single" w:sz="4" w:space="0" w:color="1C385E"/>'
        '<w:left w:val="none"/>'
        '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="1C385E"/>'
        '<w:right w:val="none"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="1C385E"/>'
        '<w:insideV w:val="none"/>'
        '</w:tblBorders>',
    )
    for idx, (lk, lv) in enumerate(colophon_rows):
        row = ftbl.rows[idx]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        c0, c1 = row.cells[0], row.cells[1]
        c0.width = Cm(3.0)
        c1.width = Cm(13.2)
        _set_margins(c0, top=62, bottom=62, left=0, right=60)
        _set_margins(c1, top=62, bottom=62, left=40, right=0)
        c0.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        c1.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        p0 = c0.paragraphs[0]
        p0.paragraph_format.space_before = Pt(0)
        p0.paragraph_format.space_after = Pt(0)
        _style_run(p0.add_run(lk), size=9.2, bold=True, color="8FB2D9")
        p1 = c1.paragraphs[0]
        p1.paragraph_format.space_before = Pt(0)
        p1.paragraph_format.space_after = Pt(0)
        _style_run(
            p1.add_run(_clean_text(lv, "-")),
            size=9.5 if idx == 0 else 9.0,
            bold=(idx == 0),
            color="FFFFFF" if idx == 0 else "DCE8F6",
        )

    p_foot = doc.add_paragraph()
    p_foot.paragraph_format.space_before = Pt(10)
    p_foot.paragraph_format.space_after = Pt(0)
    _style_run(
        p_foot.add_run("本备忘录基于公开工商、司法及监管信息整理研判，供投委会、法务及财务尽调团队结合原件核验参考。"),
        size=8.0,
        color="6D8FB8",
    )


def _add_data_insights_block(doc: docx.Document, payload: Optional[Mapping[str, Any]]) -> bool:
    """Render unified executive-grade 2-tier 「数据洞察」 cards."""
    if not isinstance(payload, Mapping):
        return False
    try:
        from data_insights_engine import build_data_insights, tokenize_insight_sentence
        from report_layout_flow import render_docx_data_insights_section
    except Exception:
        return False
    items = build_data_insights(payload)
    if not items:
        return False
    created = render_docx_data_insights_section(
        doc,
        items,
        tokenizer=tokenize_insight_sentence,
        compact=True,
        heading_space_before_pt=5.0,
    )
    return bool(created)


def _add_executive_summary_page(
    doc: docx.Document,
    *,
    subject_name: str,
    kpi_tiles: Sequence[Tuple[str, str, str]],
    exec_cards: Sequence[Mapping[str, str]],
    toc_titles: Sequence[str],
    verdict_level: str,
    payload: Optional[Mapping[str, Any]] = None,
    verdict_callout: Optional[Tuple[str, Sequence[str], str, str]] = None,
) -> None:
    """Render Page 2 Executive Summary: 4-KPI Strip + Verdict Banner + One-Sentence Data Insights + Chapter Directory."""
    _add_section_heading(
        doc,
        "报告总览与导览",
        "提炼尽调量化基线、一句式数据洞察与全报告章节导览，便于投委会快速把握风险全貌。",
    )

    ktbl = doc.add_table(rows=1, cols=4)
    ktbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    ktbl.autofit = False
    _set_box_borders(ktbl, border_color="CBD5E1", sz=6)
    krow = ktbl.rows[0]
    krow._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    for idx, (lbl, val, hint) in enumerate(kpi_tiles[:4]):
        c = krow.cells[idx]
        c.width = Cm(4.35)
        _set_shading(c, _PANEL_BG)
        _set_margins(c, top=80, bottom=80, left=88, right=82)
        pl = c.paragraphs[0]
        pl.paragraph_format.space_before = Pt(0)
        pl.paragraph_format.space_after = Pt(2)
        _style_run(pl.add_run(_clean_text(lbl, "-")), size=8.0, bold=True, color=_MUTED)
        pv = c.add_paragraph()
        pv.paragraph_format.space_before = Pt(0)
        pv.paragraph_format.space_after = Pt(2)
        _style_run(pv.add_run(_clean_text(val, "-")), size=11.0, bold=True, color=_NAVY)
        ph = c.add_paragraph()
        ph.paragraph_format.space_before = Pt(0)
        ph.paragraph_format.space_after = Pt(0)
        _style_run(ph.add_run(_clean_text(hint, "")), size=7.4, color=_MUTED)

    sp2 = doc.add_paragraph()
    sp2.paragraph_format.space_before = Pt(0)
    sp2.paragraph_format.space_after = Pt(5)

    if verdict_callout:
        vc_title, vc_lines, vc_bg, vc_bdr = verdict_callout
        _add_callout(doc, vc_title, vc_lines, bg_hex=vc_bg, border_hex=vc_bdr)

    _add_data_insights_block(doc, payload)

    sp3 = doc.add_paragraph()
    sp3.paragraph_format.space_before = Pt(0)
    sp3.paragraph_format.space_after = Pt(6)

    p_toc = doc.add_paragraph()
    p_toc.paragraph_format.space_before = Pt(2)
    p_toc.paragraph_format.space_after = Pt(5)
    p_toc.paragraph_format.keep_with_next = True
    _style_run(p_toc.add_run("报告章节目录"), size=10.5, bold=True, color=_NAVY)

    labeled_toc: List[str] = []
    chap_i = 0
    for t in toc_titles[:12]:
        if str(t).startswith("附录"):
            labeled_toc.append(str(t))
        else:
            lbl_num = _CN_NUMS[chap_i] if chap_i < len(_CN_NUMS) else str(chap_i + 1)
            labeled_toc.append(f"{lbl_num}、{t}")
            chap_i += 1
    half = (len(labeled_toc) + 1) // 2
    toc_tbl = doc.add_table(rows=half, cols=2)
    toc_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    toc_tbl.autofit = False
    _set_table_borders(toc_tbl, inner_color="E2E8F0")
    for r_i in range(half):
        row = toc_tbl.rows[r_i]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        bg = _PANEL_BG if r_i % 2 == 0 else "FFFFFF"
        for col_i, item_idx in enumerate((r_i, r_i + half)):
            c = row.cells[col_i]
            c.width = Cm(8.7)
            _set_shading(c, bg)
            _set_margins(c, top=62, bottom=62, left=100, right=92)
            p = c.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            if item_idx < len(labeled_toc):
                _style_run(p.add_run(labeled_toc[item_idx]), size=8.8, bold=True, color=_NAVY)
            else:
                _style_run(p.add_run(""), size=8.8, color=_MUTED)

    sp4 = doc.add_paragraph()
    sp4.paragraph_format.space_before = Pt(6)
    sp4.paragraph_format.space_after = Pt(0)
    _style_run(sp4.add_run("阅读提示："), size=8.3, bold=True, color=_NAVY)
    _style_run(
        sp4.add_run(
            f"本尽调备忘录针对「{subject_name}」（定性：{_clean_text(verdict_level, '-')}）编撰，内嵌全部高清核查图谱与 DDRL 交割先决清单，供投委会审议与现场原件勾稽使用。"
        ),
        size=8.3,
        color=_MUTED,
    )
    doc.add_page_break()


def build_dd_docx(
    payload: Mapping[str, Any],
    output_path: str | pathlib.Path,
    *,
    cockpit_html: Optional[str] = None,
) -> pathlib.Path:
    """Build Due-Diligence Risk Memo & DDRL Word document (.docx) with Cover & 2x Retina Charts."""
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    dry_run = bool(ds.get("dry_run"))
    model = core.get("dd_dossier") or build_dd_dossier_model(payload, dry_run=dry_run)
    ds_enabled = ds.get("enabled_modules") or {}
    forensics = core.get("dd_forensics")
    deep_on = bool(
        forensics.get("deep_probe_enabled")
        if isinstance(forensics, Mapping) and "deep_probe_enabled" in forensics
        else ds_enabled.get("deep_probe_enabled", True)
    )
    if not isinstance(forensics, Mapping):
        forensics = build_dd_forensics(model, report=payload, dry_run=dry_run, deep_probe_enabled=deep_on)

    subject_name = _clean_text(model.get("subject_name") or (payload.get("subject") or {}).get("enterprise"), "目标企业")
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    verdict_level = _clean_text(model.get("verdict_level"), "-")
    confirm_reason = _clean_text(model.get("confirm_reason"), "-")
    fk = forensics.get("summary_kpis") or {}

    # 1. Extract all pre-rendered static SVGs from HTML & batch-rasterize with cover bg in ONE Playwright call
    html_src = cockpit_html if cockpit_html is not None else render_dd_archive_html(payload)
    extracted_charts = _extract_labeled_svgs(html_src)
    raster_jobs: List[Tuple[str, str, int]] = [("_cover_bg", _build_cover_bg_svg(), 840)]
    for key, _, svg, width_px in extracted_charts:
        raster_jobs.append((key, svg, width_px))
    png_by_key = _rasterize_svgs_to_png_bytes(raster_jobs)

    # Classify charts to place them alongside their matching chapters
    placed_chart_keys: set[str] = set()

    def _find_chart(keywords: Sequence[str]) -> Optional[Tuple[str, str]]:
        for key, title, _, _ in extracted_charts:
            if key in placed_chart_keys:
                continue
            if any(kw in title for kw in keywords):
                placed_chart_keys.add(key)
                return key, title
        return None

    caliber_obj = _extract_caliber(payload)
    hyg_obj = _extract_hygiene_summary(payload)
    exec_cards = _extract_exec_cards(payload)

    red_flags = list(model.get("red_flags") or [])
    high_rf_n = sum(1 for r in red_flags
                    if any(tag in str(r.get("severity") or "") for tag in ("重大风险", "高", "P0", "阻断")))
    ddrl_items = list(model.get("ddrl_items") or [])
    qr = ds.get("quality_report") or {}
    dual = payload.get("risk_dual_track") or model.get("risk_dual_track") or {}
    sc_cnt = dict((dual or {}).get("summary_counts") or {})
    gate = forensics.get("gate_decision") or model.get("gate_decision") or {}
    deviation = forensics.get("score_reality_deviation") or gate.get("score_reality_deviation") or {}

    kpi_tiles = [
        ("交易推进建议", _clean_text(gate.get("gate_label") or verdict_level, "-"), f"切分点 {dual.get('cutoff_date', '-')}"),
        ("近12月/历史被执行", f"{int(sc_cnt.get('enforcement_current') or 0)} / {int(sc_cnt.get('enforcement_historical') or 0)} 条", f"失信 {int(sc_cnt.get('dishonest_active') or 0)} · 限高 {int(sc_cnt.get('restricted_active') or 0)}"),
        (
            ("子公司活跃传导", f"{fk.get('contagion_alerts', 0)} / {fk.get('probed_subsidiaries', 0)} 家", f"P0高危 {fk.get('p0_subsidiaries', 0)} 家 · 关联对手 {fk.get('related_counterparties', 0)} 家")
            if deep_on
            else ("待核疑点 / CP 条件", f"{fk.get('contradiction_count', 0)} 项", f"交割先决条件 {fk.get('cp_conditions', 0)} 项 · 持续监控 {fk.get('post_closing_items', 0)} 项")
        ),
        ("重大风险 / 待核验事项", f"{high_rf_n} 项 / {len(ddrl_items)} 项", f"维度覆盖 {qr.get('coverage_pct', '-')}%（{qr.get('populated_sections', '-')}/{qr.get('total_sections', '-')}）"),
    ]

    toc_titles = [
        "风险时效分层（近12月 vs 历史）与评分背离核查",
        "重点风险与核查发现",
        "标的工商身份确认与股权投资结构",
        "七类司法诉讼维度独立统计",
        "行政合规、欠税破产及资产抵质押线索",
        "尽调资料清单（DDRL）与交割先决条件",
        "交易疑点核实与关联方调查" if deep_on else "交易疑点与交割先决条件",
        "附录一：口径与边界",
        "附录二：指标口径与专业术语注释",
    ]

    doc = docx.Document()
    sec_cover = doc.sections[0]
    sec_cover.page_width = Cm(21.0)
    sec_cover.page_height = Cm(29.7)
    sec_cover.top_margin = Cm(1.8)
    sec_cover.bottom_margin = Cm(1.8)
    sec_cover.left_margin = Cm(2.4)
    sec_cover.right_margin = Cm(2.4)
    sec_cover.header_distance = Cm(0.8)
    sec_cover.footer_distance = Cm(0.8)

    _add_cover_page(
        doc,
        subject_name=subject_name,
        verdict_level=verdict_level,
        confirm_reason=confirm_reason,
        dry_run=dry_run,
        gen_date=gen_date,
        deep_on=deep_on,
        cover_bg_png=png_by_key.get("_cover_bg"),
    )

    sec_body = doc.add_section(WD_SECTION.NEW_PAGE)
    sec_break_p = doc.paragraphs[-1]
    sec_break_p.paragraph_format.space_before = Pt(0)
    sec_break_p.paragraph_format.space_after = Pt(0)
    sec_break_p.paragraph_format.line_spacing = Pt(1)
    sec_break_p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY

    sec_body.page_width = Cm(21.0)
    sec_body.page_height = Cm(29.7)
    sec_body.top_margin = Cm(1.8)
    sec_body.bottom_margin = Cm(1.8)
    sec_body.left_margin = Cm(1.8)
    sec_body.right_margin = Cm(1.8)
    sec_body.header_distance = Cm(0.9)
    sec_body.footer_distance = Cm(0.9)
    sec_body.different_first_page_header_footer = False
    sec_body.header.is_linked_to_previous = False
    sec_body.footer.is_linked_to_previous = False

    hdr_p = sec_body.header.paragraphs[0]
    hdr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _style_run(hdr_p.add_run(f"投并购与合作风险尽调备忘录 · {subject_name}"), size=8.0, color=_MUTED)

    ftr_p = sec_body.footer.paragraphs[0]
    ftr_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _style_run(ftr_p.add_run(f"企业尽职调查与风险核查报告 ｜ {subject_name} ｜ 生成日期：{gen_date}"), size=7.8, color=_MUTED)

    has_high_red = high_rf_n > 0
    box_bg = _RED_BG if has_high_red else (_AMBER_BG if not model.get("subject_confirmed") else _LIGHT_BG)
    box_border = "DC2626" if has_high_red else ("D97706" if not model.get("subject_confirmed") else _NAVY)
    _add_executive_summary_page(
        doc,
        subject_name=subject_name,
        kpi_tiles=kpi_tiles,
        exec_cards=exec_cards,
        toc_titles=toc_titles,
        verdict_level=verdict_level,
        payload=payload,
        verdict_callout=(
            f"核查定性：{verdict_level}  ｜  建议动作：{_clean_text(model.get('verdict_recommendation'), '-')}",
            [
                _clean_text(model.get("verdict_summary"), ""),
                f"边界与纪律：{_clean_text(model.get('methodology_note'), '-')}",
            ],
            box_bg,
            box_border,
        ),
    )

    sec_idx = 0
    fig_idx = 0

    def _sec(title: str, subtitle: str = "") -> None:
        nonlocal sec_idx
        num = _CN_NUMS[sec_idx] if sec_idx < len(_CN_NUMS) else str(sec_idx + 1)
        sec_idx += 1
        _add_section_heading(doc, f"{num}、{title}", subtitle)

    def _embed_chart(match: Optional[Tuple[str, str]], caption_note: str = "") -> None:
        nonlocal fig_idx
        if not match:
            return
        k, t = match
        if k not in png_by_key:
            return
        fig_idx += 1
        _add_figure_block(doc, f"图 {fig_idx}：{t}", png_by_key[k], width_cm=16.2, caption_note=caption_note)

    # Section 1: 风险时效分层（当前存续/近12个月 vs 历史已结）与评分背离核查
    _sec(
        "风险时效分层（近12个月 vs 历史已结）与评分背离核查",
        f"时间切分点：{dual.get('cutoff_date', '-')}；严格区分当前存续/近12个月新增实质风险与12个月前已结历史背景，并主动检验评分-现实背离。",
    )
    if deviation.get("triggered"):
        is_sev_dev = deviation.get("severity") == "严重背离"
        _add_callout(
            doc,
            f"【评分-现实{deviation.get('severity', '背离')}预警】{_clean_text(deviation.get('headline'), '-')}",
            [_clean_text(deviation.get("detail"), "-")],
            bg_hex=_RED_BG if is_sev_dev else _AMBER_BG,
            border_hex="DC2626" if is_sev_dev else "D97706",
        )
    _embed_chart(
        _find_chart(["时效双轨", "近12个月"]),
        f"说明：红色代表当前存续或近12个月（{dual.get('cutoff_date', '-')} 起）新增风险；灰蓝代表12个月前历史或已移出背景记录。",
    )
    dims_map = dual.get("dimensions") or {}
    dual_tbl_rows: List[List[Any]] = [
        ["失信被执行人（当前存续）", sc_cnt.get("dishonest_active", 0), sc_cnt.get("dishonest_active", 0), 0, "当前存续红线"],
        ["限制高消费（当前/样本）", sc_cnt.get("restricted_active", 0), sc_cnt.get("restricted_current_12m", 0), sc_cnt.get("restricted_historical", 0), (dims_map.get("consumption_restrictions") or {}).get("latest_current") or "-"],
    ]
    for d_lbl, d_key in (
        ("被执行人", "enforcement"),
        ("裁判文书（样本）", "judgments"),
        ("开庭公告（样本）", "court_hearings"),
        ("法院公告（样本）", "court_announcements"),
        ("行政处罚", "penalties"),
        ("经营异常", "anomalies"),
        ("严重违法", "serious_violations"),
        ("欠税公告", "tax_arrears"),
        ("破产重整", "bankruptcy"),
    ):
        dinfo = dims_map.get(d_key)
        if isinstance(dinfo, Mapping):
            lat_txt = f"当前:{dinfo.get('latest_current') or '-'} / 历史:{dinfo.get('latest_historical') or '-'}"
            dual_tbl_rows.append([d_lbl, dinfo.get("total", 0), dinfo.get("current", 0), dinfo.get("historical", 0), lat_txt])
    _add_styled_table(
        doc,
        ["风险维度", "累计总量", "当前存续/近12月", "历史(>12月)/已移出", "最新日期分布"],
        dual_tbl_rows,
        [3.8, 2.2, 3.0, 3.2, 5.2],
        highlight_cols={2, 4},
    )
    enf_sample_rows = [
        [r.get("案号"), r.get("立案日期"), r.get("时效分层")]
        for r in (model.get("enforcements") or [])[:15]
    ]
    if enf_sample_rows:
        _add_sub_heading(doc, f"被执行人按时效分层抽样明细（展示前 {len(enf_sample_rows)} 条）")
        _add_styled_table(
            doc,
            ["执行案号", "立案日期", "时效分层"],
            enf_sample_rows,
            [8.8, 3.8, 4.8],
            highlight_cols={2},
        )

    # Section 3: 重点风险与核查发现
    _sec("重点风险与核查发现", "分列当前重大风险、需进一步核验的事项和历史背景。对涉及交割的重点事项，应查验司法文书及原件。")
    rf_rows = [[r.get("severity"), r.get("dimension"), r.get("fact"), r.get("action")] for r in red_flags]
    _add_styled_table(
        doc,
        ["风险级别", "核查维度", "公开事实与线索", "建议核验动作"],
        rf_rows,
        [2.6, 2.8, 5.2, 6.8],
        highlight_cols={0, 2, 3},
        empty_note="在已核查的公开记录中未发现重大风险线索。交割前仍需逐项核验本报告所列事项。",
    )

    # Section 3: 标的工商身份确认与股权投资结构
    _sec("标的工商身份确认与股权投资结构", f"主体确认状态：{confirm_reason}（持股比例严格保留原始登记精度）。")
    ident = model.get("identity") or {}
    id_items = list(ident.items())
    kv_rows = []
    for i in range(0, len(id_items), 2):
        k1, v1 = id_items[i]
        k2, v2 = id_items[i + 1] if i + 1 < len(id_items) else ("", "")
        kv_rows.append([k1, v1, k2, v2])
    _add_styled_table(doc, ["工商字段", "内容", "工商字段", "内容"], kv_rows, [3.2, 5.5, 3.2, 5.5], highlight_cols={1, 3})

    operation_notes = {"融资轮次": "该标的历次已披露的融资事件轮次", "上榜记录": "该标的被公开榜单收录的次数"}
    operation_rows = [
        [m["label"], m.get("value"), operation_notes[m["label"]]]
        for m in (payload.get("metrics") or [])
        if m.get("label") in operation_notes
    ]
    if operation_rows:
        _add_sub_heading(doc, "标的融资与榜单记录")
        _add_styled_table(doc, ["指标", "数量", "统计范围"], operation_rows, [4.4, 2.4, 10.6], highlight_cols={1})

    _embed_chart(_find_chart(["股东", "持股"]), "说明：图表仅用于结构比例直观展示，精确持股比例以登记表原始精度为准。")

    sh_rows = [
        [r.get("股东名称"), r.get("股东类型"), r.get("持股比例"), r.get("认缴出资") or r.get("认缴金额"), r.get("实缴出资") or r.get("实缴金额"), r.get("认缴日期") or "-"]
        for r in (model.get("shareholders") or [])[:15]
    ]
    if sh_rows:
        _add_sub_heading(doc, f"主要股东名录（展示前 {len(sh_rows)} 项）")
        _add_styled_table(
            doc,
            ["股东名称", "股东类型", "持股比例", "认缴出资", "实缴出资", "认缴期限"],
            sh_rows,
            [4.8, 2.4, 2.4, 2.7, 2.7, 2.4],
            highlight_cols={2},
        )

    inv_rows = [
        [r.get("被投资企业"), r.get("注册资本"), r.get("持股比例"), r.get("经营状态"), r.get("成立日期")]
        for r in (model.get("investments") or [])[:15]
    ]
    if inv_rows:
        _add_sub_heading(doc, f"对外投资企业（展示前 {len(inv_rows)} 家）")
        _add_styled_table(
            doc,
            ["对外投资企业", "注册资本", "持股比例", "经营状态", "成立日期"],
            inv_rows,
            [6.2, 3.0, 2.4, 2.6, 3.2],
            highlight_cols={2, 3},
        )

    # Section 4: 七类司法诉讼维度独立统计
    _sec("七类司法诉讼维度独立统计", "严格按分类口径分列展示（法院公告/立案/开庭/裁判文书/被执行人/失信/限高），禁止跨类累加。")
    _embed_chart(_find_chart(["司法", "计次"]), "说明：七类司法统计项分别对应独立公示口径，不可跨类求和。")
    lit_rows = [
        [r.get("category"), r.get("field"), r.get("count_display"), r.get("note")]
        for r in (model.get("litigation_categories") or [])
    ]
    _add_styled_table(doc, ["司法分类", "统计口径标识", "统计数值", "口径说明"], lit_rows, [3.2, 3.2, 2.4, 8.6], highlight_cols={2})

    raw_hearings = [r for r in (model.get("hearings") or []) if isinstance(r, Mapping)]
    dedup_hearings: Dict[Tuple[str, ...], Dict[str, Any]] = {}
    hearing_order: List[Tuple[str, ...]] = []
    for r in raw_hearings:
        c_no = _clean_text(r.get("案号"))
        cause = _clean_text(r.get("案由"))
        court = _clean_text(r.get("法院"))
        parties_s = _clean_text(r.get("相关主体"))
        hdate = _clean_text(r.get("开庭/发布日期"))
        key = (c_no, hdate, cause, court) if c_no != "-" else (c_no, hdate, cause, court, parties_s)
        party_list = [p.strip() for p in re.split(r"[、,，;；]+", parties_s) if p.strip() and p.strip() != "-"]
        if key not in dedup_hearings:
            hearing_order.append(key)
            dedup_hearings[key] = {
                "case_no": c_no,
                "cause": cause,
                "court": court,
                "parties": list(dict.fromkeys(party_list)),
                "date": hdate,
                "count": 1,
            }
        else:
            entry = dedup_hearings[key]
            entry["count"] += 1
            for p_item in party_list:
                if p_item not in entry["parties"]:
                    entry["parties"].append(p_item)
    hearing_rows: List[List[str]] = []
    seen_hr_tup = set()
    for key in hearing_order:
        ent = dedup_hearings[key]
        parties_merged = "、".join(ent["parties"]) if ent["parties"] else "-"
        row_h = [ent["case_no"], ent["cause"], ent["court"], parties_merged, ent["date"]]
        tup_h = tuple(row_h)
        if tup_h in seen_hr_tup:
            continue
        seen_hr_tup.add(tup_h)
        hearing_rows.append(row_h)
        if len(hearing_rows) >= 12:
            break
    if hearing_rows:
        _add_sub_heading(doc, f"近期开庭公告抽样（去重后展示前 {len(hearing_rows)} 条）")
        _add_styled_table(
            doc,
            ["开庭案号", "案由", "法院", "相关主体", "开庭日期"],
            hearing_rows,
            [3.4, 3.2, 3.6, 4.8, 2.4],
        )

    # Section 5: 行政合规、欠税破产及资产抵质押线索
    _sec("行政合规、欠税破产及资产抵质押线索", "整合严重违法、行政处罚、经营异常、动产抵押、知识产权出质、欠税及破产重整公开记录。")
    _embed_chart(_find_chart(["合规", "抵质押", "风险维度"]), "说明：分项观察计数按公开登记分类展示，具体以核查明细及原件为准。")
    comp_rows: List[List[Any]] = []
    for tag, items, cols in (
        ("欠税公告", model.get("tax_arrears"), ("税种", "欠税余额", "当期新发生欠税", "主管税务机关", "发布日期")),
        ("破产重整", model.get("bankruptcy"), ("案号", "法院", "状态", "发布日期")),
        ("严重违法", model.get("serious_violations"), ("列入原因", "决定机关", "状态", "列入日期")),
        ("行政处罚", model.get("penalties"), ("处罚类型", "处罚内容", "决定机关", "决定日期")),
        ("经营异常", model.get("anomalies"), ("列入原因", "决定机关", "状态", "列入日期")),
        ("动产抵押", model.get("mortgages"), ("登记编号", "抵押权人", "金额", "登记日期")),
        ("知产出质", model.get("ip_pledges"), ("出质登记号", "质权人", "状态", "登记日期")),
        ("限制高消费", model.get("restrictions"), ("案号", "执行法院", "被限制人", "发布日期")),
    ):
        for item in (items or [])[:8]:
            if isinstance(item, Mapping):
                detail = "｜".join(f"{c}: {_clean_text(item.get(c))}" for c in cols if item.get(c) not in (None, "", "-"))
                if not detail:
                    detail = "｜".join(f"{k}: {_clean_text(v)}" for k, v in list(item.items())[:4] if v not in (None, "", "-"))
                comp_rows.append([tag, detail or "-"])
    _add_styled_table(
        doc,
        ["合规与资产类别", "公开核查记录详情"],
        comp_rows,
        [3.6, 13.8],
        highlight_cols={0},
        empty_note="当前合规及抵质押明细维暂未检出记录，仍须在 DDRL 阶段核验完税与资产无负担证明。",
    )

    # Section 6: DDRL 核验清单
    _sec("尽调资料清单（DDRL）与交割先决条件", "供法律与财务尽调团队现场索取原件、交叉勾稽并追踪整改状态。")
    _embed_chart(_find_chart(["DDRL", "覆盖度"]), "说明：展示本次尽调资料核验清单的领域分布或维度覆盖情况。")
    # Embed any remaining unplaced charts cleanly so zero extracted charts are dropped
    for key, title, _, _ in extracted_charts:
        if key not in placed_chart_keys:
            placed_chart_keys.add(key)
            _embed_chart((key, title))

    ddrl_rows = [
        [r.get("id"), r.get("domain"), r.get("item"), r.get("clue"), r.get("priority"), r.get("action"), r.get("status")]
        for r in ddrl_items
    ]
    _add_styled_table(
        doc,
        ["编号", "维度", "尽调索取文件/事项", "公开线索", "优先级", "核验动作", "状态"],
        ddrl_rows,
        [1.5, 2.2, 3.2, 3.2, 1.8, 4.0, 1.5],
        highlight_cols={4, 5},
    )

    # Section 7: 跨维矛盾核销与关联方穿透
    _sec(
        "交易疑点核实与关联方调查" if deep_on else "交易疑点与交割先决条件",
        _clean_text(forensics.get("methodology"), "基于多源工商、司法、标讯与渠道交叉比对事实，供投委会与律所前置核查。"),
    )
    f_rows = [
        [c.get("rule_id"), c.get("severity"), c.get("title"), f"{c.get('dimension_a')} vs {c.get('dimension_b')}", c.get("disposition")]
        for c in (forensics.get("contradictions") or [])
    ]
    _add_styled_table(
        doc,
        ["编号", "分级", "跨维冲突事项", "多维客观背离对照", "建议交易处置"],
        f_rows,
        [1.7, 2.5, 3.6, 4.8, 4.8],
        highlight_cols={1, 4},
        empty_note="当前样本暂未检出跨维度矛盾冲突条目。",
    )
    if deep_on:
        sub_rows = [
            [
                s.get("name"),
                s.get("ratio"),
                s.get("capital", "-"),
                f"{s.get('risk_score', '-')} / {s.get('risk_level', '-')}",
                s.get("contagion_tier") or s.get("severity"),
                s.get("risk_flags"),
            ]
            for s in (forensics.get("subsidiary_contagion") or [])
        ]
        if sub_rows:
            _add_sub_heading(doc, f"核心子公司风险传导核查（按注册资本优先穿透 {fk.get('probed_subsidiaries', len(sub_rows))} 家 · P0高危 {fk.get('p0_subsidiaries', 0)} 家）")
            _add_styled_table(
                doc,
                ["核心被投子公司", "持股", "注册/认缴资本", "评分/等级", "传导分层", "司法/执行时效暴露明细"],
                sub_rows,
                [4.2, 1.5, 2.3, 2.1, 2.1, 5.2],
                highlight_cols={4, 5},
            )
        rc_rows = [
            [r.get("counterparty"), r.get("source_role"), r.get("relation_type"), r.get("evidence_chain"), r.get("action")]
            for r in (forensics.get("related_counterparties") or [])
        ]
        if rc_rows:
            _add_sub_heading(doc, f"上下游及招投标对手方隐性关联排查（检出 {len(rc_rows)} 家）")
            _add_styled_table(
                doc,
                ["标讯/渠道对手方", "来源", "关联线索", "穿透证据链", "尽调核验动作"],
                rc_rows,
                [4.0, 2.4, 2.8, 4.4, 3.8],
                highlight_cols={2, 4},
            )

    # Bottom Appendices: ONLY 口径与边界 + 指标口径与专业术语注释
    _add_section_heading(doc, "附录一：口径与边界", "界定本次尽调核查的数据范围、公开参考依据与阅读使用边界。")
    _add_styled_table(
        doc,
        ["口径与边界维度", "说明"],
        [
            ["数据范围", caliber_obj.get("data_scope", "-")],
            ["参考依据", caliber_obj.get("reference_basis", "-")],
            ["需要注意的点", caliber_obj.get("attention_text", "-")],
        ],
        [3.4, 14.0],
        highlight_cols={1},
    )

    _add_section_heading(doc, "附录二：指标口径与专业术语注释", "对本备忘录涉及的尽调口径、风险分类与核验机制做统一解释。")
    _add_styled_table(
        doc,
        ["专业术语", "口径定义与业务解读"],
        [[term, defn] for term, defn in get_domain_glossary(payload)],
        [4.2, 13.2],
        highlight_cols={1},
        cell_pad_v=40,
    )

    out = pathlib.Path(output_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out
