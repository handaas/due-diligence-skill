#!/usr/bin/env python3
"""Generate 5-Sheet M&A Due-Diligence Checklist & DDRL Excel Workbook (.xlsx) for due-diligence-skill."""
from __future__ import annotations

import math
import pathlib
import unicodedata
from typing import Any, List, Mapping, Sequence

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from dd_memo_model import build_dd_dossier_model
from dd_forensics import build_dd_forensics
from v2_visual_kit import sanitize_scope_copy


def _fmt_nested(val: Any) -> str:
    if val in (None, "", [], {}):
        return "-"
    if isinstance(val, Mapping):
        if "value" in val and any(k in val for k in ("coinType", "unit")):
            raw_v = val.get("value")
            if raw_v in (None, ""):
                return "-"
            unit = str(val.get("unit") or "").strip()
            coin = str(val.get("coinType") or "").strip()
            try:
                num = float(raw_v)
                num_txt = f"{int(num):,}" if num.is_integer() else f"{num:,.2f}".rstrip("0").rstrip(".")
            except (TypeError, ValueError):
                num_txt = str(raw_v).strip()
            return f"{num_txt}{' ' + unit if unit else ''}{f'（{coin}）' if coin else ''}".strip() or "-"
        parts = [f"{k}: {_fmt_nested(v)}" for k, v in val.items() if v not in (None, "", [], {})]
        return "；".join(parts) or "-"
    if isinstance(val, (list, tuple)):
        parts = [_fmt_nested(x) for x in val if x not in (None, "", [], {})]
        return "、".join(p for p in parts if p != "-") or "-"
    return " ".join(str(val).split()) or "-"


def _excel_scalar(val: Any) -> Any:
    if val in (None, "", [], {}):
        return "-"
    if isinstance(val, (Mapping, list, tuple)):
        return sanitize_scope_copy(_fmt_nested(val))
    if isinstance(val, str):
        return val if val.startswith("=") else sanitize_scope_copy(val)
    return val


def _safe_excel(val: Any) -> Any:
    val = _excel_scalar(val)
    if isinstance(val, str) and len(val) > 1 and val[0] in ("=", "+", "-", "@"):
        return "'" + val
    return val


_NAVY_FILL = PatternFill("solid", fgColor="FF0B3768")
_SUB_FILL = PatternFill("solid", fgColor="FFE8F1FA")
_WHITE_FILL = PatternFill("solid", fgColor="FFFFFFFF")
_ZEBRA_FILL = PatternFill("solid", fgColor="FFF8FBFF")
_RED_FILL = PatternFill("solid", fgColor="FFFEE2E2")
_AMBER_FILL = PatternFill("solid", fgColor="FFFEF3C7")
_GOOD_FILL = PatternFill("solid", fgColor="FFDCFCE7")

_HEADER_FONT = Font(name="PingFang SC", size=10, bold=True, color="FFFFFFFF")
_TITLE_FONT = Font(name="PingFang SC", size=13, bold=True, color="FF0B3768")
_SEC_FONT = Font(name="PingFang SC", size=11, bold=True, color="FF0B3768")
_BODY_FONT = Font(name="PingFang SC", size=10, color="FF1E293B")
_BOLD_FONT = Font(name="PingFang SC", size=10, bold=True, color="FF0F172A")
_MUTED_FONT = Font(name="PingFang SC", size=9, color="FF64748B")

_THIN = Side(style="thin", color="FFCBD5E1")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _vw(text: str) -> float:
    return sum(2.05 if unicodedata.east_asian_width(ch) in ("W", "F") else 1.0 for ch in text)


def _lines(text: str, width: float) -> int:
    if not text:
        return 1
    usable = max(8.0, width - 2.5)
    return max(1, sum(max(1, math.ceil((_vw(ln) * 1.08) / usable)) for ln in str(text).split("\n")))


def _banner(ws, max_col: int, title: str, subtitle: str) -> int:
    ws.views.sheetView[0].showGridLines = True
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    c1 = ws.cell(1, 1, title)
    c1.font = _TITLE_FONT
    c1.alignment = Alignment(vertical="center")
    c2 = ws.cell(2, 1, subtitle)
    c2.font = _MUTED_FONT
    c2.alignment = Alignment(vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 24
    return 4


def _prune_dd_cols(
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths: Sequence[float],
    wrap_cols: set[int] | None = None,
    center_cols: set[int] | None = None,
    severity_col: int | None = None,
):
    if len(rows) < 3 or len(headers) <= 3:
        return headers, rows, widths, wrap_cols or set(), center_cols or set(), severity_col
    keep = [0]
    for i in range(1, len(headers)):
        if severity_col == i + 1:
            keep.append(i)
            continue
        emp = sum(1 for r in rows if i >= len(r) or str(r[i] if r[i] is not None else "").strip() in ("", "-", "—", "暂无", "None"))
        if emp / len(rows) < 0.60:
            keep.append(i)
    if len(keep) < 3 or len(keep) == len(headers):
        return headers, rows, widths, wrap_cols or set(), center_cols or set(), severity_col
    m = {o + 1: n + 1 for n, o in enumerate(keep)}
    return (
        [headers[i] for i in keep],
        [[r[i] if i < len(r) else "-" for i in keep] for r in rows],
        [widths[i] for i in keep],
        {m[c] for c in (wrap_cols or set()) if c in m},
        {m[c] for c in (center_cols or set()) if c in m},
        m.get(severity_col) if severity_col else None,
    )


def _write_table(
    ws,
    start_row: int,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths: Sequence[float],
    *,
    wrap_cols: set[int] | None = None,
    center_cols: set[int] | None = None,
    severity_col: int | None = None,
    prune_empty: bool = False,
) -> int:
    wrap_cols = wrap_cols or set()
    center_cols = center_cols or set()
    if prune_empty:
        headers, rows, widths, wrap_cols, center_cols, severity_col = _prune_dd_cols(headers, rows, widths, wrap_cols, center_cols, severity_col)
    ws.row_dimensions[start_row].height = 26
    for idx, (h, w) in enumerate(zip(headers, widths), start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
        c = ws.cell(start_row, idx, h)
        c.fill = _NAVY_FILL
        c.font = _HEADER_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = _BORDER
    if not rows:
        ws.merge_cells(start_row=start_row + 1, start_column=1, end_row=start_row + 1, end_column=len(headers))
        c = ws.cell(start_row + 1, 1, "当前未返回明细记录（不推定零风险，详见 DDRL 核验清单）。")
        c.fill = _ZEBRA_FILL
        c.font = _MUTED_FONT
        c.alignment = Alignment(horizontal="left", vertical="center")
        for idx in range(1, len(headers) + 1):
            ws.cell(start_row + 1, idx).border = _BORDER
        ws.row_dimensions[start_row + 1].height = 24
        return start_row + 3

    cur = start_row + 1
    for r_i, row in enumerate(rows):
        zebra = r_i % 2 == 1
        max_ln = 1
        for c_i, val in enumerate(row, start=1):
            cell_val = _excel_scalar(val)
            cell = ws.cell(cur, c_i, cell_val)
            txt = str(cell.value)
            if severity_col == c_i:
                if any(tag in txt for tag in ("重大风险", "红旗", "阻断", "异常")):
                    cell.fill = _RED_FILL
                    cell.font = _BOLD_FONT
                elif "关注" in txt or "核查" in txt:
                    cell.fill = _AMBER_FILL
                    cell.font = _BOLD_FONT
                else:
                    cell.fill = _GOOD_FILL if "通过" in txt else (_ZEBRA_FILL if zebra else _WHITE_FILL)
                    cell.font = _BODY_FONT
            else:
                cell.fill = _ZEBRA_FILL if zebra else _WHITE_FILL
                cell.font = _BOLD_FONT if c_i == 1 else _BODY_FONT
            horiz = "center" if c_i in center_cols else ("right" if isinstance(val, (int, float)) else "left")
            cell.alignment = Alignment(horizontal=horiz, vertical="top" if c_i in wrap_cols else "center", wrap_text=(c_i in wrap_cols))
            cell.border = _BORDER
            if c_i in wrap_cols:
                max_ln = max(max_ln, _lines(txt, widths[c_i - 1]))
        ws.row_dimensions[cur].height = max(22, min(120, max_ln * 15 + 8))
        cur += 1
    return cur + 1


def build_dd_workbook(payload: Mapping[str, Any], output_path: str | pathlib.Path) -> pathlib.Path:
    """Write 5-Sheet M&A Due-Diligence & DDRL Excel Workbook (.xlsx)."""
    core = payload.get("core_analysis") or {}
    model = core.get("dd_dossier") or build_dd_dossier_model(
        payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
    )
    wb = openpyxl.Workbook()

    # Sheet 1: 尽调风险与核查事项
    ws1 = wb.active
    ws1.title = "尽调风险与核查事项"
    dual = payload.get("risk_dual_track") or model.get("risk_dual_track") or {}
    forensics_pre = core.get("dd_forensics") or {}
    gate = forensics_pre.get("gate_decision") or model.get("gate_decision") or {}
    dev = forensics_pre.get("score_reality_deviation") or gate.get("score_reality_deviation") or {}
    ddrl_count = len(model.get("ddrl_items") or [])
    ddrl_end = max(5, 4 + ddrl_count)
    r = _banner(ws1, 4, f"{model['subject_name']} · 并购尽调风险与核查事项", model["banner_note"])
    ws1.cell(r, 1, "一、交易推进建议、评分核对与核验进度").font = _SEC_FONT
    r += 1
    summary_rows = [
        ["交易推进建议", gate.get("gate_label") or model.get("verdict_level"), "建议核验动作", gate.get("recommendation") or model.get("verdict_recommendation")],
        ["风险时效切分点", f"{dual.get('cutoff_date', '-')}（近12个月）", "时效双轨研判", dual.get("verdict", "-")],
        ["评分-现实背离核验", f"{dev.get('severity', '无显著背离')}：{dev.get('headline', '-')}", "主体确认状态", model.get("confirm_reason")],
        ["历史记录处置原则", gate.get("historical_note") or "-", "核查方法与边界", model.get("methodology_note")],
        ["DDRL 总条目数", f"=COUNTA('DDRL核验请求清单'!A5:A{ddrl_end})", "待核验数", f"=COUNTIF('DDRL核验请求清单'!G5:G{ddrl_end},\"待核验\")"],
        ["核验通过数", f"=COUNTIF('DDRL核验请求清单'!G5:G{ddrl_end},\"核验通过\")", "发现异常数", f"=COUNTIF('DDRL核验请求清单'!G5:G{ddrl_end},\"发现异常\")"],
    ]
    r = _write_table(ws1, r, ["指标/字段", "值/公式", "指标/字段", "值/公式"], summary_rows, [22, 44, 22, 54], wrap_cols={2, 4})

    ws1.cell(r, 1, "二、重点风险核查清单（按优先级排序）").font = _SEC_FONT
    r += 1
    rf_rows = [[x.get("severity"), x.get("dimension"), x.get("fact"), x.get("action")] for x in (model.get("red_flags") or [])]
    _write_table(ws1, r, ["风险级别", "核查维度", "公开事实与时效分层", "交割前核验要求"], rf_rows, [22, 24, 44, 52], wrap_cols={3, 4}, center_cols={1}, severity_col=1)
    ws1.freeze_panes = "A6"

    # Sheet 2: 主体身份与股权投资
    ws2 = wb.create_sheet("主体身份与股权投资")
    r = _banner(ws2, 6, f"{model['subject_name']} · 工商身份与股权/投资台账", "比例字段严格保留上游原始精度（未人为四舍五入）。")
    ws2.cell(r, 1, "一、工商基础画像").font = _SEC_FONT
    r += 1
    id_rows = [[k, v] for k, v in (model.get("identity") or {}).items()]
    r = _write_table(ws2, r, ["工商字段", "内容"], id_rows, [26, 62], wrap_cols={2})
    ws2.cell(r, 1, "二、主要股东结构").font = _SEC_FONT
    r += 1
    sh_rows = [
        [
            x.get("股东名称"),
            x.get("股东类型"),
            x.get("持股比例"),
            x.get("认缴金额") or x.get("认缴出资") or "-",
            x.get("实缴金额") or x.get("实缴出资") or "-",
            x.get("认缴日期") or "-",
        ]
        for x in (model.get("shareholders") or [])
    ]
    r = _write_table(ws2, r, ["股东名称", "股东类型", "持股比例(原始)", "认缴出资", "实缴出资", "认缴日期"], sh_rows, [32, 16, 16, 18, 18, 16], wrap_cols={1}, center_cols={2, 3, 6}, prune_empty=True)
    ws2.cell(r, 1, "三、对外投资明细").font = _SEC_FONT
    r += 1
    iv_rows = [
        [x.get("被投资企业"), x.get("注册资本"), x.get("持股比例"), x.get("经营状态"), x.get("成立日期")]
        for x in (model.get("investments") or [])
    ]
    _write_table(ws2, r, ["被投资企业", "注册资本", "持股比例(原始)", "经营状态", "成立日期"], iv_rows, [36, 20, 16, 16, 16], wrap_cols={1}, center_cols={3, 4, 5}, severity_col=4, prune_empty=True)
    ws2.freeze_panes = "A5"

    # Sheet 3: 7类司法诉讼独立统计
    ws3 = wb.create_sheet("7类司法诉讼独立统计")
    r = _banner(ws3, 5, f"{model['subject_name']} · 7 类司法诉讼独立口径统计与开庭/限高明细", "重要规范：法院公告/立案/开庭/裁判/被执行人/失信/限高不得跨类求和！")
    ws3.cell(r, 1, "一、7 类司法维度独立统计（禁止求和）").font = _SEC_FONT
    r += 1
    lit_rows = [
        [x.get("category"), x.get("field"), x.get("count") if x.get("count") is not None else x.get("count_display"), x.get("note")]
        for x in (model.get("litigation_categories") or [])
    ]
    r = _write_table(ws3, r, ["司法维度", "统计口径标识", "独立统计数", "统计口径与核验要求"], lit_rows, [22, 22, 16, 56], wrap_cols={4}, center_cols={2, 3})
    ws3.cell(r, 1, "二、开庭公告明细").font = _SEC_FONT
    r += 1
    hr_rows = [[x.get("案号"), x.get("案由"), x.get("法院"), x.get("相关主体"), x.get("开庭/发布日期"), x.get("时效分层") or "-"] for x in (model.get("hearings") or [])]
    r = _write_table(ws3, r, ["案号", "案由", "审理法院", "相关主体", "开庭/发布日期", "时效分层"], hr_rows, [24, 22, 22, 32, 16, 16], wrap_cols={1, 2, 4}, center_cols={5, 6})
    ws3.cell(r, 1, "三、限制高消费明细").font = _SEC_FONT
    r += 1
    rs_rows = [[x.get("案号"), x.get("执行法院"), x.get("申请执行人"), x.get("被限制人"), x.get("发布日期")] for x in (model.get("restrictions") or [])]
    _write_table(ws3, r, ["案号", "执行法院", "申请执行人", "被限制人", "发布日期"], rs_rows, [24, 24, 28, 22, 18], wrap_cols={1, 3}, center_cols={5})
    ws3.freeze_panes = "A5"

    # Sheet 3B: 风险时效双轨与执行明细
    ws_dt = wb.create_sheet("风险时效双轨与执行明细")
    r = _banner(
        ws_dt,
        6,
        f"{model['subject_name']} · 风险时效双轨分层（当前存续/近12月 vs 历史已结）",
        f"时间切分点：{dual.get('cutoff_date', '-')} ｜ 综合研判：{dual.get('verdict', '-')}",
    )
    ws_dt.cell(r, 1, "一、分维度时效双轨对照（当前存续/近12个月 vs 12个月前/已移出历史）").font = _SEC_FONT
    r += 1
    dims = dual.get("dimensions") or {}
    sc_cnt = dual.get("summary_counts") or {}
    dt_rows: List[List[Any]] = [
        ["失信被执行人（当前存续）", sc_cnt.get("dishonest_active", 0), sc_cnt.get("dishonest_active", 0), 0, "当前存续红线", "-"],
        ["限制高消费（当前/样本）", sc_cnt.get("restricted_active", 0), sc_cnt.get("restricted_current_12m", 0), sc_cnt.get("restricted_historical", 0), (dims.get("consumption_restrictions") or {}).get("latest_current") or "-", "-"],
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
        dinfo = dims.get(d_key)
        if isinstance(dinfo, Mapping):
            dt_rows.append([
                d_lbl,
                dinfo.get("total", 0),
                dinfo.get("current", 0),
                dinfo.get("historical", 0),
                dinfo.get("latest_current") or "-",
                dinfo.get("latest_historical") or "-",
            ])
    r = _write_table(
        ws_dt,
        r,
        ["风险维度", "累计披露/总量", "当前存续/近12月", "历史(>12月)/已移出", "最新当前日期", "最新历史日期"],
        dt_rows,
        [24, 16, 18, 20, 18, 18],
        center_cols={2, 3, 4, 5, 6},
    )
    ws_dt.cell(r, 1, "二、被执行人按时效分层明细（近12个月新增 vs 12个月前历史）").font = _SEC_FONT
    r += 1
    enf_rows = [
        [_safe_excel(x.get("案号")), _safe_excel(x.get("立案日期")), _safe_excel(x.get("时效分层"))]
        for x in (model.get("enforcements") or [])
    ]
    _write_table(ws_dt, r, ["执行案号", "立案日期", "时效分层"], enf_rows, [36, 20, 24], center_cols={2, 3}, severity_col=3)
    ws_dt.freeze_panes = "A5"

    # Sheet 4: 合规风险与资产抵质押
    ws4 = wb.create_sheet("合规风险与资产抵质押")
    r = _banner(ws4, 5, f"{model['subject_name']} · 行政处罚 / 经营异常 / 欠税 / 破产 / 抵质押台账", "整合全部非诉讼风险与资产权利受限公开记录。")
    ws4.cell(r, 1, "一、风险维度分项计次").font = _SEC_FONT
    r += 1
    rd_rows = [[x.get("风险维度"), x.get("记录数")] for x in (model.get("risk_dims") or [])]
    r = _write_table(ws4, r, ["风险维度", "公开记录数"], rd_rows, [26, 18], center_cols={2})
    ws4.cell(r, 1, "二、行政合规、欠税破产及抵质押明细汇集").font = _SEC_FONT
    r += 1
    merged_rows: List[List[Any]] = []
    for tag, items in (
        ("欠税公告", model.get("tax_arrears")),
        ("破产重整", model.get("bankruptcy")),
        ("严重违法", model.get("serious_violations")),
        ("行政处罚", model.get("penalties")),
        ("经营异常", model.get("anomalies")),
        ("动产抵押", model.get("mortgages")),
        ("知产出质", model.get("ip_pledges")),
    ):
        for item in (items or []):
            if isinstance(item, Mapping):
                kv_pairs = [(k, _fmt_nested(v)) for k, v in item.items() if v not in (None, "", [], {})]
                merged_rows.append([
                    tag,
                    kv_pairs[0][1] if len(kv_pairs) > 0 else "-",
                    kv_pairs[1][1] if len(kv_pairs) > 1 else "-",
                    kv_pairs[2][1] if len(kv_pairs) > 2 else "-",
                    "｜".join(f"{k}: {v}" for k, v in kv_pairs[3:6]) or "-",
                ])
    _write_table(ws4, r, ["类别", "主标识/类型", "事实/内容", "机关/权利人", "日期/补充字段"], merged_rows, [18, 24, 34, 24, 34], wrap_cols={2, 3, 5}, severity_col=1)
    ws4.freeze_panes = "A5"

    # Sheet 5: DDRL核验请求清单
    ws5 = wb.create_sheet("DDRL核验请求清单")
    r = _banner(ws5, 9, f"{model['subject_name']} · 投并购 DDRL（Due Diligence Request List）可追踪台账", "可在 G 列下拉切换核验状态；Sheet1 将通过 COUNTIF 自动汇总进度。")
    ddrl_rows = [
        [x.get("id"), x.get("domain"), x.get("item"), x.get("clue"), x.get("priority"), x.get("action"), x.get("status"), "", ""]
        for x in (model.get("ddrl_items") or [])
    ]
    end_r = _write_table(
        ws5,
        r,
        ["编号", "维度", "索取资料 / 核验事项", "公开线索摘要", "优先级", "现场核验动作", "核验状态", "负责人/机构", "复核备注"],
        ddrl_rows,
        [12, 18, 28, 30, 14, 34, 14, 16, 26],
        wrap_cols={3, 4, 6, 9},
        center_cols={1, 5, 7},
        severity_col=5,
    )
    if ddrl_count > 0:
        dv = DataValidation(type="list", formula1='"待核验,核验通过,发现异常,不适用"', allow_blank=True)
        ws5.add_data_validation(dv)
        dv.add(f"G5:G{4 + ddrl_count}")
    ws5.freeze_panes = "A5"
    _ = end_r

    # Sheet 6: 交易疑点与关联方核查（L4 关闭时彻底隐藏子公司传导与对手方关联子表）
    core = payload.get("core_analysis") or {}
    ds_enabled = (payload.get("data_source") or {}).get("enabled_modules") or {}
    forensics = core.get("dd_forensics")
    deep_on = bool(
        forensics.get("deep_probe_enabled")
        if isinstance(forensics, Mapping) and "deep_probe_enabled" in forensics
        else ds_enabled.get("deep_probe_enabled", True)
    )
    if not isinstance(forensics, Mapping):
        forensics = build_dd_forensics(
            model, report=payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run")), deep_probe_enabled=deep_on
        )
    fkpis = forensics.get("summary_kpis") or {}
    ws6 = wb.create_sheet("交易疑点与关联方核查" if deep_on else "交易疑点与交割先决条件")
    r = _banner(
        ws6,
        6,
        f"{model['subject_name']} · 交易疑点与交割先决条件" + ("与关联方核查" if deep_on else ""),
        sanitize_scope_copy(forensics.get("methodology") or ""),
    )
    ws6.cell(r, 1, "一、交易疑点、核验材料与处置建议").font = _SEC_FONT
    r += 1
    c_rows = [
        [
            _safe_excel(c.get("rule_id")),
            _safe_excel(c.get("severity")),
            _safe_excel(c.get("title")),
            _safe_excel(c.get("dimension_a")),
            _safe_excel(c.get("dimension_b")),
            _safe_excel(c.get("disposition")),
        ]
        for c in (forensics.get("contradictions") or [])
    ]
    r = _write_table(ws6, r, ["规则编号", "处置分级", "核查事项", "记录或判断依据", "待核实的记录或差异", "交易处置建议"], c_rows, [12, 18, 28, 28, 30, 42], wrap_cols={3, 4, 5, 6}, center_cols={1, 2}, severity_col=2)

    if deep_on:
        ws6.cell(r, 1, f"二、重要子公司风险传导（按注册资本优先穿透 {fkpis.get('probed_subsidiaries', 0)} 家 / 活跃传导 {fkpis.get('contagion_alerts', 0)} 家 / P0高危 {fkpis.get('p0_subsidiaries', 0)} 家）").font = _SEC_FONT
        r += 1
        sub_rows = [
            [
                _safe_excel(s.get("name")),
                _safe_excel(s.get("ratio")),
                _safe_excel(s.get("capital", "-")),
                _safe_excel(f"{s.get('risk_score', '-')} / {s.get('risk_level', '-')}"),
                _safe_excel(s.get("contagion_tier") or s.get("severity")),
                _safe_excel(s.get("risk_flags")),
            ]
            for s in (forensics.get("subsidiary_contagion") or [])
        ]
        r = _write_table(ws6, r, ["核心子公司（按资本优先）", "持股比例", "认缴/注册资本", "模型评分/等级", "传导分层", "司法/执行时效暴露明细"], sub_rows, [32, 14, 18, 18, 16, 48], wrap_cols={1, 6}, center_cols={2, 3, 4, 5}, severity_col=5)

        ws6.cell(r, 1, f"三、标讯及上下游对手方隐性关联线索（命中 {fkpis.get('related_counterparties', 0)} 家）").font = _SEC_FONT
        r += 1
        rc_rows = [
            [
                _safe_excel(x.get("counterparty")),
                _safe_excel(x.get("source_role")),
                _safe_excel(x.get("relation_type")),
                _safe_excel(x.get("severity")),
                _safe_excel(x.get("evidence_chain")),
                _safe_excel(x.get("action")),
            ]
            for x in (forensics.get("related_counterparties") or [])
        ]
        _write_table(ws6, r, ["交易对手/客户/供应商", "发现渠道", "关联识别类型", "关注级", "股权/高管/同址同电证据链", "建议尽调核验动作"], rc_rows, [30, 20, 22, 14, 40, 36], wrap_cols={1, 5, 6}, center_cols={2, 4}, severity_col=4)
    ws6.freeze_panes = "A5"

    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    return out
