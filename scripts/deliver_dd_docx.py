#!/usr/bin/env python3
"""Generate M&A / Investment Due-Diligence Executive Memo & Red-Flag Brief (.docx) for due-diligence-skill."""
from __future__ import annotations

import pathlib
from typing import Any, Dict, List, Mapping, Sequence

import docx
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor

from dd_memo_model import build_dd_dossier_model
from dd_forensics import build_dd_forensics


_NAVY = "0B3768"
_SLATE = "334155"
_MUTED = "64748B"
_LIGHT_BG = "E8F1FA"
_ZEBRA_BG = "F8FBFF"
_RED_BG = "FEE2E2"
_AMBER_BG = "FEF3C7"


def _set_shading(cell, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(old)
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>')
    tc_pr.append(shd)


def _set_margins(cell, *, top: int = 80, bottom: int = 80, left: int = 120, right: int = 120) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:tcMar")):
        tc_pr.remove(old)
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tc_mar.append(node)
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


def _set_borders(table, color: str = "CBD5E1") -> None:
    _insert_tbl_borders(
        table._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="6" w:space="0" w:color="{_NAVY}"/>'
        '<w:left w:val="none"/>'
        f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="{_NAVY}"/>'
        '<w:right w:val="none"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{color}"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{color}"/>'
        '</w:tblBorders>',
    )


def _cant_split(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    tr_pr.append(OxmlElement("w:cantSplit"))


def _repeat_header(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    tr_pr.append(OxmlElement("w:tblHeader"))


def _run_style(run, *, size: float = 9.5, bold: bool = False, color: str = "0F172A") -> None:
    run.font.name = "PingFang SC"
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)


def _add_section_heading(doc: docx.Document, title: str, note: str = "") -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(title)
    _run_style(r, size=11.5, bold=True, color=_NAVY)
    pPr = p._p.get_or_add_pPr()
    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="8" w:space="3" w:color="{_NAVY}"/></w:pBdr>'
    )
    after_bdr = {qn("w:shd"), qn("w:tabs"), qn("w:suppressAutoHyphens"), qn("w:kinsoku"), qn("w:wordWrap"), qn("w:overflowPunct"), qn("w:topLinePunct"), qn("w:autoSpaceDE"), qn("w:autoSpaceDN"), qn("w:bidi"), qn("w:adjustRightInd"), qn("w:snapToGrid"), qn("w:spacing"), qn("w:ind"), qn("w:contextualSpacing"), qn("w:mirrorIndents"), qn("w:suppressOverlap"), qn("w:jc"), qn("w:textDirection"), qn("w:textAlignment"), qn("w:textboxTightWrap"), qn("w:outlineLvl"), qn("w:divId"), qn("w:cnfStyle"), qn("w:rPr")}
    inserted = False
    for idx, child in enumerate(list(pPr)):
        if child.tag in after_bdr:
            pPr.insert(idx, pBdr)
            inserted = True
            break
    if not inserted:
        pPr.append(pBdr)
    if note:
        np = doc.add_paragraph()
        np.paragraph_format.space_before = Pt(0)
        np.paragraph_format.space_after = Pt(4)
        nr = np.add_run(note)
        _run_style(nr, size=8.5, color=_MUTED)


def _add_styled_table(
    doc: docx.Document,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    *,
    col_widths_cm: Sequence[float] | None = None,
    highlight_first_col: bool = False,
) -> None:
    if not rows:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(6)
        r = p.add_run("• 当前维度未返回明细记录（不推定零风险或缺失含义，详见 DDRL 核验清单）。")
        _run_style(r, size=9.0, color=_MUTED)
        return
    tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _set_borders(tbl)

    hdr_row = tbl.rows[0]
    _repeat_header(hdr_row)
    _cant_split(hdr_row)
    for idx, text in enumerate(headers):
        cell = hdr_row.cells[idx]
        if col_widths_cm and idx < len(col_widths_cm):
            cell.width = Cm(col_widths_cm[idx])
        _set_shading(cell, _NAVY)
        _set_margins(cell, top=80, bottom=80, left=100, right=100)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        p = cell.paragraphs[0]
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        r = p.add_run(str(text))
        _run_style(r, size=9.0, bold=True, color="FFFFFF")

    for r_idx, row_vals in enumerate(rows):
        row = tbl.rows[r_idx + 1]
        _cant_split(row)
        bg = _ZEBRA_BG if r_idx % 2 == 1 else "FFFFFF"
        for c_idx, val in enumerate(row_vals):
            cell = row.cells[c_idx]
            if col_widths_cm and c_idx < len(col_widths_cm):
                cell.width = Cm(col_widths_cm[c_idx])
            _set_shading(cell, bg)
            _set_margins(cell, top=65, bottom=65, left=100, right=100)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            if val in (None, "", [], {}):
                txt = "-"
            elif isinstance(val, Mapping):
                if "value" in val and any(k in val for k in ("coinType", "unit")):
                    raw_v = val.get("value")
                    unit = str(val.get("unit") or "").strip()
                    coin = str(val.get("coinType") or "").strip()
                    try:
                        num = float(raw_v)
                        num_txt = f"{int(num):,}" if num.is_integer() else f"{num:,.2f}".rstrip("0").rstrip(".")
                    except (TypeError, ValueError):
                        num_txt = str(raw_v).strip()
                    txt = f"{num_txt}{' ' + unit if unit else ''}{f'（{coin}）' if coin else ''}".strip() or "-"
                else:
                    txt = "；".join(f"{k}: {v}" for k, v in val.items() if v not in (None, "", [], {})) or "-"
            elif isinstance(val, (list, tuple)):
                txt = "、".join(str(x) for x in val if x not in (None, "", [], {})) or "-"
            else:
                txt = str(val)
            r = p.add_run(txt)
            is_bold = highlight_first_col and c_idx == 0
            _run_style(r, size=8.5, bold=is_bold, color="0F172A")

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_before = Pt(0)
    spacer.paragraph_format.space_after = Pt(4)


def build_dd_docx(payload: Mapping[str, Any], output_path: str | pathlib.Path) -> pathlib.Path:
    """Build Due-Diligence Risk Memo & DDRL Word document (.docx)."""
    core = payload.get("core_analysis") or {}
    model = core.get("dd_dossier") or build_dd_dossier_model(
        payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
    )

    doc = docx.Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(1.8)
    sec.bottom_margin = Cm(1.8)
    sec.left_margin = Cm(1.8)
    sec.right_margin = Cm(1.8)

    # Top Navy Banner Table
    banner = doc.add_table(rows=1, cols=1)
    banner.alignment = WD_TABLE_ALIGNMENT.CENTER
    banner.autofit = False
    bcell = banner.rows[0].cells[0]
    bcell.width = Cm(17.4)
    _set_shading(bcell, _NAVY)
    _set_margins(bcell, top=140, bottom=140, left=180, right=180)
    bp1 = bcell.paragraphs[0]
    bp1.paragraph_format.space_after = Pt(3)
    br1 = bp1.add_run(f"投并购 / 合作风险尽调备忘录（DD Risk Memo）· {model.get('subject_name', '-')}")
    _run_style(br1, size=13.5, bold=True, color="FFFFFF")
    bp2 = bcell.add_paragraph()
    bp2.paragraph_format.space_after = Pt(0)
    br2 = bp2.add_run(str(model.get("banner_note") or ""))
    _run_style(br2, size=8.5, color="DCEBFF")

    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(4)

    # Callout Box: Verdict & Red Flags Gate
    has_high_red = any("红旗" in str(r.get("severity") or "") or "阻断" in str(r.get("severity") or "") for r in (model.get("red_flags") or []))
    box_bg = _RED_BG if has_high_red else (_AMBER_BG if not model.get("subject_confirmed") else _LIGHT_BG)
    box_border = "DC2626" if has_high_red else ("D97706" if not model.get("subject_confirmed") else _NAVY)

    callout = doc.add_table(rows=1, cols=1)
    callout.alignment = WD_TABLE_ALIGNMENT.CENTER
    callout.autofit = False
    ccell = callout.rows[0].cells[0]
    ccell.width = Cm(17.4)
    _set_shading(ccell, box_bg)
    _set_margins(ccell, top=100, bottom=100, left=160, right=140)
    _insert_tbl_borders(
        callout._tbl.tblPr,
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="none"/>'
        f'<w:left w:val="single" w:sz="24" w:space="0" w:color="{box_border}"/>'
        '<w:bottom w:val="none"/><w:right w:val="none"/>'
        '</w:tblBorders>',
    )
    cp1 = ccell.paragraphs[0]
    cp1.paragraph_format.space_after = Pt(2)
    _run_style(
        cp1.add_run(f"核查定性：{model.get('verdict_level', '-')}  ｜  建议动作：{model.get('verdict_recommendation', '-')}"),
        size=10.0, bold=True, color="0F172A",
    )
    cp2 = ccell.add_paragraph()
    cp2.paragraph_format.space_after = Pt(2)
    _run_style(cp2.add_run(str(model.get("verdict_summary") or "")), size=9.0, color=_SLATE)
    cp3 = ccell.add_paragraph()
    cp3.paragraph_format.space_after = Pt(0)
    _run_style(cp3.add_run(f"边界与纪律：{model.get('methodology_note', '-')}"), size=8.5, color=_MUTED)

    # Section 1: Red Flags Summary
    _add_section_heading(doc, "一、红旗风险提示与核心核查发现", "区分红线阻断项与中优先级关注项；公开无红线不等于可免除司法及实地核验。")
    rf_rows = [
        [r.get("severity"), r.get("dimension"), r.get("fact"), r.get("action")]
        for r in (model.get("red_flags") or [])
    ]
    _add_styled_table(
        doc,
        ["风险级别", "核查维度", "公开事实/线索", "建议核验动作"],
        rf_rows,
        col_widths_cm=[2.6, 2.8, 5.2, 6.8],
        highlight_first_col=True,
    )

    # Section 2: Identity & Shareholding
    _add_section_heading(doc, "二、标的工商身份确认与股权投资结构", f"主体确认状态：{model.get('confirm_reason', '-')}（比例严格保留上游原始精度）")
    ident = model.get("identity") or {}
    id_items = list(ident.items())
    kv_rows = []
    for i in range(0, len(id_items), 2):
        k1, v1 = id_items[i]
        k2, v2 = id_items[i + 1] if i + 1 < len(id_items) else ("", "")
        kv_rows.append([k1, v1, k2, v2])
    _add_styled_table(doc, ["工商字段", "内容", "工商字段", "内容"], kv_rows, col_widths_cm=[3.2, 5.5, 3.2, 5.5], highlight_first_col=True)

    sh_rows = [
        [r.get("股东名称"), r.get("股东类型"), r.get("持股比例"), r.get("认缴出资"), r.get("实缴出资"), r.get("认缴日期")]
        for r in (model.get("shareholders") or [])[:15]
    ]
    if sh_rows:
        _add_styled_table(
            doc,
            ["股东名称", "股东类型", "持股比例", "认缴出资", "实缴出资", "认缴期限"],
            sh_rows,
            col_widths_cm=[4.8, 2.4, 2.2, 2.8, 2.8, 2.4],
            highlight_first_col=True,
        )

    inv_rows = [
        [r.get("被投资企业"), r.get("注册资本"), r.get("持股比例"), r.get("经营状态"), r.get("成立日期")]
        for r in (model.get("investments") or [])[:15]
    ]
    if inv_rows:
        _add_styled_table(
            doc,
            ["对外投资企业", "注册资本", "持股比例", "经营状态", "成立日期"],
            inv_rows,
            col_widths_cm=[6.2, 3.0, 2.4, 2.6, 3.2],
            highlight_first_col=True,
        )

    # Section 3: 7 Judicial Litigation Categories
    _add_section_heading(
        doc,
        "三、七类司法诉讼维度独立统计",
        "严格遵循上游分类口径分列展示（法院公告/立案/开庭/裁判文书/被执行人/失信/限高），禁止跨类相加为案件总数。",
    )
    lit_rows = [
        [r.get("category"), r.get("field"), r.get("count_display"), r.get("note")]
        for r in (model.get("litigation_categories") or [])
    ]
    _add_styled_table(doc, ["司法分类", "上游字段", "统计数值", "口径说明"], lit_rows, col_widths_cm=[3.2, 3.2, 2.4, 8.6], highlight_first_col=True)

    hearing_rows = [
        [r.get("案号"), r.get("案由"), r.get("法院"), r.get("相关主体"), r.get("开庭/发布日期")]
        for r in (model.get("hearings") or [])[:12]
    ]
    if hearing_rows:
        _add_styled_table(
            doc,
            ["开庭案号", "案由", "法院", "相关主体", "开庭日期"],
            hearing_rows,
            col_widths_cm=[3.4, 3.2, 3.6, 4.8, 2.4],
            highlight_first_col=True,
        )

    # Section 4: Compliance, Tax, Bankruptcy & Asset Encumbrances
    _add_section_heading(doc, "四、行政合规、欠税/破产及资产抵质押线索", "整合严重违法、行政处罚、经营异常、动产抵押、知识产权出质、欠税及破产重整探测记录。")
    comp_rows: List[List[Any]] = []
    def _fmt_comp_v(v: Any) -> str:
        if v in (None, "", [], {}):
            return "-"
        if isinstance(v, Mapping):
            if "value" in v and any(k in v for k in ("coinType", "unit")):
                raw_v = v.get("value")
                unit = str(v.get("unit") or "").strip()
                coin = str(v.get("coinType") or "").strip()
                try:
                    num = float(raw_v)
                    num_txt = f"{int(num):,}" if num.is_integer() else f"{num:,.2f}".rstrip("0").rstrip(".")
                except (TypeError, ValueError):
                    num_txt = str(raw_v).strip()
                return f"{num_txt}{' ' + unit if unit else ''}{f'（{coin}）' if coin else ''}".strip() or "-"
            return "；".join(f"{k}: {_fmt_comp_v(val)}" for k, val in v.items() if val not in (None, "", [], {})) or "-"
        if isinstance(v, (list, tuple)):
            return "、".join(_fmt_comp_v(x) for x in v if x not in (None, "", [], {})) or "-"
        return str(v)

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
                detail = "｜".join(f"{c}: {_fmt_comp_v(item.get(c))}" for c in cols if item.get(c) not in (None, "", "-"))
                if not detail:
                    detail = "｜".join(f"{k}: {_fmt_comp_v(v)}" for k, v in list(item.items())[:4] if v not in (None, "", "-"))
                comp_rows.append([tag, detail or "-"])
    _add_styled_table(doc, ["合规与资产类别", "核查记录详情（原始返回字段）"], comp_rows, col_widths_cm=[3.6, 13.8], highlight_first_col=True)

    # Section 5: DDRL Verification Checklist
    _add_section_heading(doc, "五、尽调资料清单（DDRL）与交割先决条件核验表", "供法律/财务尽调团队现场核验、勾稽原件并追踪整改状态。")
    ddrl_rows = [
        [r.get("id"), r.get("domain"), r.get("item"), r.get("clue"), r.get("priority"), r.get("action"), r.get("status")]
        for r in (model.get("ddrl_items") or [])
    ]
    _add_styled_table(
        doc,
        ["编号", "维度", "尽调索取文件/事项", "公开线索", "优先级", "核验动作", "状态"],
        ddrl_rows,
        col_widths_cm=[1.5, 2.2, 3.2, 3.2, 1.8, 4.0, 1.5],
        highlight_first_col=True,
    )

    # Section 6: Cross-Domain Contradictions & Affiliate Penetration (L3 + L4; hide L4 if disabled)
    core = payload.get("core_analysis") or {}
    forensics = core.get("dd_forensics") or build_dd_forensics(
        model, report=payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
    )
    ds_enabled = (payload.get("data_source") or {}).get("enabled_modules") or {}
    deep_on = bool(
        forensics.get("deep_probe_enabled")
        if "deep_probe_enabled" in forensics
        else ds_enabled.get("deep_probe_enabled", True)
    )
    _add_section_heading(
        doc,
        "六、跨维矛盾核销（Red Flag / CP）与关联方深度穿透" if deep_on else "六、跨维矛盾核销（Red Flag / CP）",
        str(forensics.get("methodology") or "仅基于多源工商、司法、标讯与渠道交叉比对事实，供投委会与律所前置核查。"),
    )
    f_rows = [
        [c.get("rule_id"), c.get("severity"), c.get("title"), f"{c.get('dimension_a')} vs {c.get('dimension_b')}", c.get("disposition")]
        for c in (forensics.get("contradictions") or [])
    ]
    if f_rows:
        _add_styled_table(
            doc,
            ["编号", "分级", "跨维冲突事项", "多维客观背离对照", "建议交易处置"],
            f_rows,
            col_widths_cm=[1.7, 2.5, 3.6, 4.8, 4.8],
            highlight_first_col=True,
        )
    if deep_on:
        sub_rows = [
            [s.get("name"), s.get("ratio"), s.get("risk_score"), s.get("severity"), s.get("risk_flags")]
            for s in (forensics.get("subsidiary_contagion") or [])
        ]
        if sub_rows:
            _add_styled_table(
                doc,
                ["被投子公司（L4风险穿透）", "持股", "风险分", "关注级", "司法/执行暴露明细"],
                sub_rows,
                col_widths_cm=[5.2, 1.8, 1.8, 2.2, 6.4],
                highlight_first_col=True,
            )
        rc_rows = [
            [r.get("counterparty"), r.get("source_role"), r.get("relation_type"), r.get("evidence_chain"), r.get("action")]
            for r in (forensics.get("related_counterparties") or [])
        ]
        if rc_rows:
            _add_styled_table(
                doc,
                ["标讯/渠道对手方", "来源", "关联线索", "穿透证据链", "尽调核验动作"],
                rc_rows,
                col_widths_cm=[4.0, 2.4, 2.8, 4.4, 3.8],
                highlight_first_col=True,
            )

    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out
