#!/usr/bin/env python3
"""Bespoke V2 multi-format deliverables for `ma_compare` (M&A / Investment Multi-Target Due-Diligence Screening).

Produces four synchronized institutional outputs:
  1. Single Flagship Dual-Mode HTML (Interactive Board + 4 offline pre-rendered ECharts SVGs + @media print A4)
  2. 6-Sheet Styled Excel Workbook (.xlsx) with dynamic DDRL formulas & dropdown validation
  3. Editable Word Report (.docx) with full-bleed Navy cover, Page 2 Executive Summary & 2x Retina figures
  4. Executive IM Markdown Brief (.md)
"""
from __future__ import annotations

import html
import json
import pathlib
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import docx
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.shared import Cm, Pt
import openpyxl
from openpyxl.worksheet.datavalidation import DataValidation

from dd_scenarios import BIDDING_CALIBER, format_bid_count, format_bid_years
from deliver_dd_docx import (
    _AMBER_BG,
    _CN_NUMS,
    _GREEN_BG,
    _LIGHT_BG,
    _MUTED,
    _NAVY,
    _RED_BG,
    _add_callout,
    _add_cover_page,
    _add_executive_summary_page,
    _add_figure_block,
    _add_section_heading,
    _add_styled_table,
    _add_sub_heading,
    _build_cover_bg_svg,
    _clean_text,
    _extract_labeled_svgs,
    _rasterize_svgs_to_png_bytes,
    _style_run,
)
from deliver_dd_workbook import (
    _SEC_FONT,
    _banner,
    _safe_excel,
    _write_table,
)
from static_charts import embed_static_charts
from v2_visual_kit import (
    DOMAIN_GLOSSARY,
    _extract_caliber,
    _extract_exec_cards,
    _extract_hygiene_summary,
    get_domain_glossary,
    highlight_conclusion_html,
    highlight_conclusion_markdown,
    sanitize_scope_copy,
)


def _esc(val: Any) -> str:
    return html.escape("" if val is None else sanitize_scope_copy(val), quote=True)


def _chart_block(title: str, chart_type: str, spec: Dict[str, Any]) -> str:
    spec_json = html.escape(json.dumps(spec, ensure_ascii=False), quote=True)
    return (
        '<div class="chart-card">'
        f'<div class="panel-title">{_esc(title)}</div>'
        f'<div class="chart-canvas" data-chart="{_esc(chart_type)}" data-spec="{spec_json}"></div>'
        '</div>'
    )


def _gate_cls(code: str) -> str:
    if code == "red":
        return "gate-pill gate-red"
    if code == "green":
        return "gate-pill gate-green"
    return "gate-pill gate-yellow"


# --------------------------------------------------------------------------- #
# 1. Flagship Dual-Mode HTML (4 Offline ECharts SVGs + Interactive DDRL)
# --------------------------------------------------------------------------- #

BIDDING_ROWS = (
    ("累计中标次数（统计年份）",
     lambda t: f"{format_bid_count(t['bid_win_total'], ' 次')}（{format_bid_years(t)}）"
     if t.get("bid_win_total") is not None else "-"),
    ("公开金额中标次数", lambda t: format_bid_count(t.get("bid_amount_disclosed_count"), " 次")),
    ("500万元及以上中标次数", lambda t: format_bid_count(t.get("bid_big_ticket_count"), " 次")),
    ("500万元及以上占公开金额中标（推算）", lambda t: t.get("bid_big_ticket_pct_approx") or "-"),
)


def _score_value(t: Mapping[str, Any], dimension: str = "综合初筛分") -> float | str:
    value = (t.get("screening_scores") or {}).get(dimension)
    return value if value is not None else "-"


def render_ma_compare_html(payload: Mapping[str, Any]) -> str:
    ma = (payload.get("core_analysis") or {}).get("ma_compare") or {}
    targets: List[Dict[str, Any]] = list(ma.get("targets") or [])
    all_ddrl: List[Dict[str, Any]] = list(ma.get("all_ddrl") or [])
    all_subs: List[Dict[str, Any]] = list(ma.get("all_subsidiaries") or [])
    cutoff = str(ma.get("cutoff_date") or (payload.get("risk_dual_track") or {}).get("cutoff_date") or "-")
    shorts = [str(t.get("short_name") or t.get("enterprise") or "标的") for t in targets]
    title_str = " vs ".join(shorts) or "多标的对比"
    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""

    palette = ["#0b5ca8", "#059669", "#d97706", "#7c3aed", "#dc2626"]

    # 4 Offline ECharts SVGs
    # Chart 1: 5-Dimension M&A Screening Radar (推算)
    radar_dims = ["股权治理清晰度", "规模与权威背书", "研发专利护城河", "招采与扩张活力", "双轨风控洁净度"]
    radar_labels = {
        "股权治理清晰度": "股权与治理",
        "规模与权威背书": "经营规模与公开资质",
        "研发专利护城河": "研发与专利",
        "招采与扩张活力": "中标与招聘",
        "双轨风控洁净度": "司法及信用风险",
    }
    if any((t.get("screening_scores") or {}).get("招采与扩张活力") is None for t in targets):
        radar_dims.remove("招采与扩张活力")
    radar_spec = {
        "type": "radar",
        "indicators": [{"name": radar_labels[d], "max": 100} for d in radar_dims],
        "series": [
            {
                "name": t["short_name"],
                "value": [float(t["screening_scores"][d]) for d in radar_dims],
            }
            for t in targets
        ],
    }

    # Chart 2: Current-12m vs Historical Dual-Track Risk Comparison
    dual_cats = ["被执行(近12月)", "被执行(历史)", "开庭样本(近12月)", "法院公告(近12月)", "裁判文书(近12月)"]
    dual_series = []
    for idx, t in enumerate(targets):
        sc_t = (t.get("risk_dual_track") or {}).get("summary_counts") or {}
        dual_series.append({
            "name": t["short_name"],
            "color": palette[idx % len(palette)],
            "data": [
                int(sc_t.get("enforcement_current") or 0),
                int(sc_t.get("enforcement_historical") or 0),
                int(sc_t.get("hearings_current") or 0),
                int(sc_t.get("announcements_current") or 0),
                int(sc_t.get("judgments_current") or 0),
            ],
        })
    dual_bar_spec = {"type": "bar", "orient": "v", "names": dual_cats, "series": dual_series}

    # Chart 3: Patent & R&D Moat Comparison
    pat_cats = ["专利总数", "发明申请", "发明授权", "实用新型", "外观设计"]
    pat_series = [
        {
            "name": t["short_name"],
            "color": palette[idx % len(palette)],
            "data": [
                int(t.get("patent_total") or 0),
                int(t.get("patent_invention_app") or 0),
                int(t.get("patent_invention_lic") or 0),
                int(t.get("patent_utility") or 0),
                int(t.get("patent_design") or 0),
            ],
        }
        for idx, t in enumerate(targets)
    ]
    pat_bar_spec = {"type": "bar", "orient": "v", "names": pat_cats, "series": pat_series}

    # Chart 4: Bidding & Talent Expansion Vitality Comparison
    vit_cats = ["累计中标次数", "500万元及以上中标数", "当前在招岗位", "权威榜单数", "对外投资数"]
    vit_series = [
        {
            "name": t["short_name"],
            "color": palette[idx % len(palette)],
            "data": [
                t.get("bid_win_total"),
                t.get("bid_big_ticket_count"),
                int(t.get("recruitment_current") or 0),
                int(t.get("rankings_total") or 0),
                int(t.get("investments_total") or 0),
            ],
        }
        for idx, t in enumerate(targets)
    ]
    vit_bar_spec = {"type": "bar", "orient": "v", "names": vit_cats, "series": vit_series}

    charts_html = (
        '<div class="chart-grid">'
        + _chart_block("并购候选标的初筛评分（推算，0–100分）", "radar", radar_spec)
        + _chart_block(f"风险时效双轨横向对比（切分点 {cutoff}：近12月新增 vs 历史）", "bar", dual_bar_spec)
        + _chart_block("专利类型与数量对比（件）", "bar", pat_bar_spec)
        + _chart_block("中标记录、招聘岗位与薪酬对比", "bar", vit_bar_spec)
        + '</div>'
    )

    # Target Traffic-Light Gate Cards
    cards_html_parts: List[str] = []
    for t in targets:
        g = t.get("gate_decision") or {}
        dev = t.get("score_reality_deviation") or {}
        sc_t = (t.get("risk_dual_track") or {}).get("summary_counts") or {}
        gc = str(g.get("gate_code") or "yellow")
        border_cls = "tcard-green" if gc == "green" else ("tcard-red" if gc == "red" else "tcard-yellow")
        dev_badge = (
            f'<span class="tag-cur">评分背离：{dev.get("severity")}</span>'
            if dev.get("triggered")
            else '<span class="tag-ok">评分与明细一致</span>'
        )
        cards_html_parts.append(
            f'<article class="tcard {border_cls}">'
            f'<div class="tcard-head"><div><div class="tcard-name">{_esc(t["enterprise"])}</div>'
            f'<div class="tcard-sub">实控人：{_esc(t.get("actual_controller"))} ｜ 成立：{_esc(t.get("found_time"))} ｜ 注册资本：{_esc(t.get("reg_capital"))}</div></div>'
            f'<div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;"><span class="{_gate_cls(gc)}">{_esc(g.get("gate_label"))}</span>{dev_badge}</div></div>'
            '<div class="tcard-kpis">'
            f'<div class="tk"><span>综合初筛分(推算)</span><strong>{_score_value(t)}</strong></div>'
            f'<div class="tk"><span>近12月/历史被执行</span><strong>{sc_t.get("enforcement_current", 0)} / {sc_t.get("enforcement_historical", 0)} 条</strong></div>'
            f'<div class="tk"><span>专利总量/发明授权</span><strong>{t.get("patent_total", 0):,} / {t.get("patent_invention_lic", 0):,}</strong></div>'
            f'<div class="tk"><span>中标次数/当前在招</span><strong>{format_bid_count(t.get("bid_win_total"))} / {t.get("recruitment_current", 0):,}</strong></div>'
            '</div>'
            f'<div class="tcard-summary"><strong>推进依据：</strong>{highlight_conclusion_html(g.get("summary"))}</div>'
            f'<div class="tcard-act"><strong>建议推进策略：</strong>{highlight_conclusion_html(g.get("recommendation"))}</div>'
            '</article>'
        )
    target_cards_html = f'<section class="tcard-grid">{"".join(cards_html_parts)}</section>'

    # Table 1: Equity, Controller, Financing & Rankings Side-by-Side
    th_targets = "".join(f"<th>{_esc(t['short_name'])}</th>" for t in targets)
    def _matrix_rows(rows_spec: Sequence[Tuple[str, Any]]) -> str:
        out_r = []
        for label, fn in rows_spec:
            tds = "".join(f"<td>{highlight_conclusion_html(fn(t))}</td>" for t in targets)
            out_r.append(f"<tr><td><strong>{_esc(label)}</strong></td>{tds}</tr>")
        return "".join(out_r)

    eq_rows_html = _matrix_rows([
        ("主体全称 / 信用代码", lambda t: f"{t.get('enterprise')}（{t.get('credit_code')}）"),
        ("法定代表人 / 经营状态", lambda t: f"{t.get('legal_rep')} ｜ {t.get('oper_status')}"),
        ("实际控制人", lambda t: t.get("actual_controller")),
        ("股东口径 / 第一大股东", lambda t: f"{t.get('holder_source')}：{t.get('top1_holder')}"),
        ("前三大股东合计（推算）", lambda t: t.get("top3_concentration_approx")),
        ("对外投资（含注销线索）", lambda t: f"{t.get('investments_total')} 家（已注销/异常 {t.get('cancelled_investments')} 家）"),
        ("人员规模 / 年营业额", lambda t: f"{t.get('staff_scale')} ｜ {t.get('annual_turnover')}"),
        ("历史融资轮次 / 最新轮次", lambda t: f"{t.get('financing_count')} 轮 ｜ {t.get('latest_financing')}"),
        ("权威榜单数量 / 代表荣誉", lambda t: f"{t.get('rankings_total')} 项 ｜ {'、'.join(t.get('top_rankings') or []) or '-'}"),
    ])

    # Table 2: R&D Patents & Bidding / Recruitment Vitality
    rd_rows_html = _matrix_rows([
        ("专利总量", lambda t: f"{int(t.get('patent_total') or 0):,} 件"),
        ("发明专利（申请 / 授权）", lambda t: f"申请 {int(t.get('patent_invention_app') or 0):,} 件 / 授权 {int(t.get('patent_invention_lic') or 0):,} 件"),
        ("实用新型 / 外观设计", lambda t: f"实用新型 {int(t.get('patent_utility') or 0):,} 件 / 外观 {int(t.get('patent_design') or 0):,} 件"),
        *BIDDING_ROWS,
        ("当前在招 / 近三月岗位", lambda t: f"{int(t.get('recruitment_current') or 0):,} 个 / {int(t.get('recruitment_3m') or 0):,} 个"),
        ("公开招聘平均薪酬", lambda t: t.get("avg_salary")),
        ("公开渠道客户 / 供应商样本", lambda t: f"客户 {int(t.get('customer_samples') or 0)} 家 / 供应商 {int(t.get('supplier_samples') or 0)} 家"),
        ("研发与专利评分（推算）", lambda t: f"{(t.get('screening_scores') or {}).get('研发专利护城河', '-')} / 100"),
        ("招采与扩张活力（推算）", lambda t: _score_value(t, "招采与扩张活力")),
    ])

    # Table 3: Dual-Track Risk & 7-Class Independent Litigation Matrix
    risk_rows_html = _matrix_rows([
        ("交易推进建议", lambda t: (t.get("gate_decision") or {}).get("gate_label")),
        ("上游风险评分 / 等级", lambda t: f"{t.get('upstream_risk_score', '-')}（{t.get('upstream_risk_level', '-')}）"),
        ("评分-现实背离核验", lambda t: f"{(t.get('score_reality_deviation') or {}).get('severity', '-')}：{(t.get('score_reality_deviation') or {}).get('headline', '-')}"),
        ("当前失信 / 限制高消费", lambda t: f"失信 {(t.get('litigation_totals') or {}).get('失信被执行人', 0)} 条 ｜ 限高 {(t.get('litigation_totals') or {}).get('限制高消费', 0)} 条"),
        ("被执行人（近12月 vs 历史）", lambda t: f"近12月新增 {((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('enforcement_current', 0)} 条 ｜ 12月前历史 {((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('enforcement_historical', 0)} 条（累计 {(t.get('litigation_totals') or {}).get('被执行人', 0)} 条）"),
        ("开庭公告（累计 / 近12月样本）", lambda t: f"累计 {(t.get('litigation_totals') or {}).get('开庭公告', 0)} 条（近12月样本 {((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('hearings_current', 0)} 条）"),
        ("法院公告 / 裁判文书（累计）", lambda t: f"法院公告 {(t.get('litigation_totals') or {}).get('法院公告', 0)} 条 ｜ 裁判文书 {(t.get('litigation_totals') or {}).get('裁判文书', 0)} 份"),
        ("行政处罚 / 经营异常（近12月）", lambda t: f"近12月处罚 {((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('penalties_current', 0)} 条 ｜ 在列异常 {((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('anomalies_active', 0)} 条"),
        ("核心子公司活跃传导（P0/P1）", lambda t: f"P0 高危 {((t.get('gate_decision') or {}).get('subsidiary_tiers') or {}).get('p0_high', 0)} 家 / P1 预警 {((t.get('gate_decision') or {}).get('subsidiary_tiers') or {}).get('p1_recent', 0)} 家（共穿透 {len(t.get('subsidiary_contagion') or [])} 家）"),
        ("司法及信用风险评分（推算）", lambda t: f"{(t.get('screening_scores') or {}).get('双轨风控洁净度', '-')} / 100"),
    ])

    # Table 4: Subsidiary Contagion across targets
    sub_rows_html = "".join(
        f'<tr><td><span class="badge">{_esc(s.get("parent"))}</span></td>'
        f'<td><strong>{_esc(s.get("name"))}</strong></td>'
        f'<td>{_esc(s.get("ratio"))}</td><td>{_esc(s.get("capital"))}</td>'
        f'<td>{_esc(s.get("risk_score"))} / {_esc(s.get("risk_level"))}</td>'
        f'<td><span class="{"tag-cur" if str(s.get("contagion_tier") or "").startswith("P0") else ("tag-warn" if str(s.get("contagion_tier") or "").startswith("P1") else "tag-hist")}">{_esc(s.get("contagion_tier"))}</span></td>'
        f'<td>{highlight_conclusion_html(s.get("risk_flags"))}</td></tr>'
        for s in all_subs
    ) or '<tr><td colspan="7" style="color:#64748b;">本次穿透范围内未检出子公司记录。</td></tr>'

    # Table 5: Interactive Tailored DDRL & CP Checklist
    ddrl_targets = sorted({str(x.get("target") or "") for x in all_ddrl if x.get("target")})
    ddrl_priorities = sorted({str(x.get("priority") or "") for x in all_ddrl if x.get("priority")})
    init_ddrl = "".join(
        f'<tr><td><strong>{_esc(x.get("id"))}</strong></td>'
        f'<td><span class="badge">{_esc(x.get("target"))}</span></td>'
        f'<td>{_esc(x.get("domain"))}</td>'
        f'<td>{_esc(x.get("item"))}</td>'
        f'<td>{highlight_conclusion_html(x.get("clue"))}</td>'
        f'<td><strong>{_esc(x.get("priority"))}</strong></td>'
        f'<td>{_esc(x.get("action"))}</td>'
        f'<td><select class="ddrl-st" data-id="{_esc(x.get("id"))}">'
        '<option value="待核验">待核验</option><option value="核验通过">核验通过</option>'
        '<option value="发现异常">发现异常</option><option value="不适用">不适用</option></select></td></tr>'
        for x in all_ddrl
    ) or '<tr><td colspan="8" style="color:#64748b;">暂无定制化 DDRL 核验条目。</td></tr>'

    model_json = json.dumps({"title": title_str, "ddrl": all_ddrl}, ensure_ascii=False).replace("</", "<\\/")

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>投并购对比尽调看板 · {_esc(title_str)}</title>
<style>
:root{{--bg:#f4f7fb;--card:#fff;--ink:#0f172a;--muted:#475569;--navy:#0b3768;--accent:#0284c7;--border:#dbe3ef;--badge:#e8f1fa;--badge-fg:#0b3768;}}
body.theme-dark{{--bg:#0b1220;--card:#111a2e;--ink:#e2e8f0;--muted:#94a3b8;--navy:#1e3a5f;--accent:#38bdf8;--border:#24324d;--badge:#1b2c48;--badge-fg:#93c5fd;}}
*{{box-sizing:border-box;}}body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;line-height:1.55;}}
.topbar{{background:var(--navy);color:#fff;padding:18px 28px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;}}
.topbar h1{{margin:0;font-size:20px;}} .topbar .sub{{font-size:12px;opacity:.88;margin-top:4px;}}
.actions{{display:flex;gap:8px;flex-wrap:wrap;}}
.btn{{border:1px solid rgba(255,255,255,.3);background:rgba(255,255,255,.12);color:#fff;padding:6px 12px;border-radius:6px;cursor:pointer;font-size:12px;}}
.wrap{{max-width:1320px;margin:0 auto;padding:20px;display:flex;flex-direction:column;gap:16px;}}
.card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:16px;}}
.panel-title{{font-weight:700;color:var(--navy);font-size:14.5px;margin-bottom:10px;border-bottom:2px solid var(--border);padding-bottom:6px;}}
body.theme-dark .panel-title{{color:var(--accent);}}
.tcard-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(460px,1fr));gap:14px;}}
.tcard{{background:var(--card);border:1px solid var(--border);border-radius:11px;padding:15px 17px;border-top:4px solid #0b3768;display:flex;flex-direction:column;gap:10px;}}
.tcard-green{{border-top-color:#16a34a;}} .tcard-yellow{{border-top-color:#d97706;}} .tcard-red{{border-top-color:#dc2626;}}
.tcard-head{{display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap;}}
.tcard-name{{font-size:15.5px;font-weight:800;color:var(--ink);}}
.tcard-sub{{font-size:11.5px;color:var(--muted);margin-top:2px;}}
.tcard-kpis{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;}}
.tk{{background:var(--bg);border:1px solid var(--border);border-radius:7px;padding:7px 9px;display:flex;flex-direction:column;gap:2px;}}
.tk span{{font-size:10.5px;color:var(--muted);}} .tk strong{{font-size:13px;color:var(--ink);}}
.tcard-summary,.tcard-act{{font-size:12px;line-height:1.58;}}
.gate-pill{{display:inline-block;padding:3px 10px;border-radius:999px;font-size:11.5px;font-weight:800;}}
.gate-red{{background:#dc2626;color:#fff;}} .gate-yellow{{background:#f59e0b;color:#1e293b;}} .gate-green{{background:#16a34a;color:#fff;}}
.chart-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(460px,1fr));gap:16px;}}
.chart-card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;}}
.chart-canvas{{width:100%;height:300px;}}
table{{width:100%;border-collapse:collapse;font-size:12px;}} th{{background:var(--navy);color:#fff;text-align:left;padding:8px 10px;}}
td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11px;font-weight:600;}}
.tag-cur{{display:inline-block;padding:2px 8px;border-radius:999px;background:#fee2e2;color:#b91c1c;font-size:11px;font-weight:700;}}
.tag-warn{{display:inline-block;padding:2px 8px;border-radius:999px;background:#fef3c7;color:#92400e;font-size:11px;font-weight:700;}}
.tag-ok{{display:inline-block;padding:2px 8px;border-radius:999px;background:#dcfce7;color:#166534;font-size:11px;font-weight:700;}}
.tag-hist{{display:inline-block;padding:2px 8px;border-radius:999px;background:#e2e8f0;color:#475569;font-size:11px;font-weight:600;}}
.filter-bar{{display:flex;gap:12px;flex-wrap:wrap;align-items:end;margin-bottom:10px;}}
.fgroup{{display:flex;flex-direction:column;gap:4px;min-width:150px;}} .fgroup label{{font-size:11.5px;color:var(--muted);}}
select,input{{padding:6px 9px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--ink);font-size:12px;}}
@media (max-width:760px){{.tcard-grid,.chart-grid{{grid-template-columns:1fr;}} .tcard-kpis{{grid-template-columns:repeat(2,1fr);}}}}
@media print{{.actions,.filter-bar{{display:none !important;}}}}
</style>
</head>
<body>
<header class="topbar">
  <div>
    <h1>投并购多标的对比尽调与准入初筛看板 · {_esc(title_str)}</h1>
    <div class="sub">对比标的：{len(targets)} 家 ｜ 时效切分点：{_esc(cutoff)} ｜ 定制 DDRL 进度：<span id="progStat">0/{len(all_ddrl)} 已处理</span></div>
  </div>
  <div class="actions">
    <button class="btn" id="btnTheme" type="button">切换暗夜/晴空</button>
    <button class="btn" id="btnCsv" type="button">导出分标的 DDRL CSV</button>
    <button class="btn" onclick="window.print()" type="button">打印 / 存PDF</button>
  </div>
</header>
<main class="wrap">
  {target_cards_html}
  {charts_html}
  <section class="card">
    <div class="panel-title">一、股权实控清晰度、经营规模、融资与权威榜单横向对比</div>
    <div style="overflow-x:auto;"><table><thead><tr><th style="width:210px;">对比维度</th>{th_targets}</tr></thead><tbody>{eq_rows_html}</tbody></table></div>
  </section>
  <section class="card">
    <div class="panel-title">二、专利、招聘与中标情况</div>
    <p>{_esc(BIDDING_CALIBER)}</p>
    <div style="overflow-x:auto;"><table><thead><tr><th style="width:210px;">对比维度</th>{th_targets}</tr></thead><tbody>{rd_rows_html}</tbody></table></div>
  </section>
  <section class="card">
    <div class="panel-title">三、风险时效双轨分层（近12个月新增 vs 历史已结）与 7 类独立司法对照</div>
    <div style="overflow-x:auto;"><table><thead><tr><th style="width:210px;">风控与司法维度</th>{th_targets}</tr></thead><tbody>{risk_rows_html}</tbody></table></div>
  </section>
  <section class="card">
    <div class="panel-title">四、核心子公司按注册资本优先穿透与风险传导对照（共穿透 {len(all_subs)} 家）</div>
    <div style="overflow-x:auto;"><table><thead><tr><th>所属标的</th><th>核心子公司</th><th>持股比例</th><th>认缴/注册资本</th><th>模型评分/等级</th><th>传导分层</th><th>司法/执行时效暴露明细</th></tr></thead><tbody>{sub_rows_html}</tbody></table></div>
  </section>
  <section class="card">
    <div class="panel-title">五、分标的定制化 DDRL 与交割先决条件（CP）核查台账（<span id="tblCnt">{len(all_ddrl)}</span> 项）</div>
    <div class="filter-bar">
      <div class="fgroup"><label>候选标的</label><select id="fTgt"><option value="">全部标的</option>{"".join(f"<option value='{_esc(d)}'>{_esc(d)}</option>" for d in ddrl_targets)}</select></div>
      <div class="fgroup"><label>优先级</label><select id="fPri"><option value="">全部优先级</option>{"".join(f"<option value='{_esc(p)}'>{_esc(p)}</option>" for p in ddrl_priorities)}</select></div>
      <div class="fgroup" style="flex:1;"><label>关键词搜索</label><input id="fKw" type="text" placeholder="搜索标的、案号、核验动作..."></div>
    </div>
    <div style="overflow-x:auto;">
      <table>
        <thead><tr><th>编号</th><th>标的</th><th>维度</th><th>核验事项</th><th>公开线索</th><th>优先级</th><th>核验动作</th><th>人工状态</th></tr></thead>
        <tbody id="ddrlBody">{init_ddrl}</tbody>
      </table>
    </div>
  </section>
</main>
<script>
const MA_DATA = {model_json};
(function(){{
  const state = {{}}; MA_DATA.ddrl.forEach(x=>{{state[x.id]=x.status||'待核验';}});
  const fTgt=document.getElementById('fTgt'), fPri=document.getElementById('fPri'), fKw=document.getElementById('fKw'), tbody=document.getElementById('ddrlBody');
  function esc(s){{return String(s??'').replace(/[&<>"]/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[c]));}}
  function refreshProg(){{
    const vals=Object.values(state);
    const done=vals.filter(v=>v!=='待核验').length;
    document.getElementById('progStat').textContent=done+'/'+vals.length+' 已处理';
  }}
  function render(){{
    const tg=fTgt.value, pri=fPri.value, kw=fKw.value.trim().toLowerCase();
    const rows=MA_DATA.ddrl.filter(x=>{{
      if(tg && x.target!==tg) return false;
      if(pri && x.priority!==pri) return false;
      if(kw && !(x.target+' '+x.domain+' '+x.item+' '+x.clue+' '+x.action).toLowerCase().includes(kw)) return false;
      return true;
    }});
    document.getElementById('tblCnt').textContent=rows.length;
    if(!rows.length){{
      tbody.innerHTML='<tr><td colspan="8" style="color:#64748b;">当前筛选条件下无匹配 DDRL 条目。</td></tr>';
      return;
    }}
    tbody.innerHTML=rows.map(x=>{{
      const st=state[x.id]||'待核验';
      return '<tr><td><strong>'+esc(x.id)+'</strong></td><td><span class="badge">'+esc(x.target)+'</span></td><td>'+esc(x.domain)+'</td><td>'+esc(x.item)+'</td><td>'+esc(x.clue)+'</td><td><strong>'+esc(x.priority)+'</strong></td><td>'+esc(x.action)+'</td><td><select class="ddrl-st" data-id="'+esc(x.id)+'">'+['待核验','核验通过','发现异常','不适用'].map(o=>'<option value="'+o+'"'+(st===o?' selected':'')+'>'+o+'</option>').join('')+'</select></td></tr>';
    }}).join('');
    tbody.querySelectorAll('.ddrl-st').forEach(sel=>sel.addEventListener('change',e=>{{state[e.target.dataset.id]=e.target.value;refreshProg();}}));
  }}
  fTgt.addEventListener('input',render); fPri.addEventListener('input',render); fKw.addEventListener('input',render);
  tbody.querySelectorAll('.ddrl-st').forEach(sel=>sel.addEventListener('change',e=>{{state[e.target.dataset.id]=e.target.value;refreshProg();}}));
  refreshProg();
  document.getElementById('btnTheme').onclick=()=>document.body.classList.toggle('theme-dark');
  document.getElementById('btnCsv').onclick=()=>{{
    const head=['编号','标的','维度','核验事项','公开线索','优先级','核验动作','人工状态'];
    const lines=[head.join(',')].concat(MA_DATA.ddrl.map(x=>[x.id,x.target,x.domain,x.item,x.clue,x.priority,x.action,state[x.id]||x.status].map(v=>'"'+String(v??'').replace(/"/g,'""')+'"').join(',')));
    const blob=new Blob(['\\uFEFF'+lines.join('\\n')],{{type:'text/csv;charset=utf-8;'}});
    const a=document.createElement('a'); a.href=URL.createObjectURL(blob); a.download='并购对比尽调_DDRL核验台账.csv'; a.click();
  }};
}})();
</script>
<script>{vendor_js}</script>
<script>
(function(){{
  if(typeof echarts==='undefined'||typeof handaasChartOption!=='function') return;
  document.querySelectorAll('.chart-frame').forEach(function(frame){{
    var el=frame.querySelector('.chart-canvas'); if(!el) return;
    try{{var spec=JSON.parse(el.getAttribute('data-spec')||'{{}}');var opt=handaasChartOption(spec);if(!opt)return;var ch=echarts.init(el,null,{{renderer:'svg'}});ch.setOption(opt);frame.setAttribute('data-chart-state','ready');var st=frame.querySelector('.chart-status');if(st)st.textContent='交互视图已就绪';}}catch(e){{}}
  }});
}})();
</script>
</body>
</html>"""
    return embed_static_charts(html_doc, vendor_path)


# --------------------------------------------------------------------------- #
# 2. 6-Sheet Styled Excel Workbook (.xlsx)
# --------------------------------------------------------------------------- #

def build_ma_compare_workbook(payload: Mapping[str, Any], output_path: str | pathlib.Path) -> pathlib.Path:
    ma = (payload.get("core_analysis") or {}).get("ma_compare") or {}
    targets: List[Dict[str, Any]] = list(ma.get("targets") or [])
    all_ddrl: List[Dict[str, Any]] = list(ma.get("all_ddrl") or [])
    all_subs: List[Dict[str, Any]] = list(ma.get("all_subsidiaries") or [])
    cutoff = str(ma.get("cutoff_date") or "-")
    title_str = " vs ".join(t["short_name"] for t in targets) or "多标的对比"
    ddrl_end = max(5, 4 + len(all_ddrl))

    wb = openpyxl.Workbook()

    # Sheet 1: 投并购推进建议总览
    ws1 = wb.active
    ws1.title = "投并购推进建议总览"
    r = _banner(ws1, 8, f"投并购多标的对比尽调准入总览 · {title_str}", f"时效切分点：{cutoff} ｜ {ma.get('summary_verdict', '')}")
    ws1.cell(r, 1, "一、候选标的准入结果与相对初筛指标（推算 0–100）").font = _SEC_FONT
    r += 1
    ov_rows = []
    for t in targets:
        g = t.get("gate_decision") or {}
        sc_t = (t.get("risk_dual_track") or {}).get("summary_counts") or {}
        dev = t.get("score_reality_deviation") or {}
        ov_rows.append([
            _safe_excel(t.get("enterprise")),
            _safe_excel(g.get("gate_label")),
            _score_value(t),
            f"{sc_t.get('enforcement_current', 0)} / {sc_t.get('enforcement_historical', 0)}",
            f"{t.get('upstream_risk_score', '-')} ({dev.get('severity', '-')})",
            _score_value(t, "研发专利护城河"),
            _score_value(t, "双轨风控洁净度"),
            _safe_excel(g.get("recommendation")),
        ])
    r = _write_table(
        ws1,
        r,
        ["候选企业全称", "交易推进建议", "综合初筛(推算)", "近12月/历史被执行", "模型评分/背离", "研发及专利评分（推算）", "司法及信用风险评分（推算）", "投委会建议动作"],
        ov_rows,
        [34, 18, 15, 18, 20, 16, 16, 36],
        wrap_cols={1, 8},
        center_cols={2, 3, 4, 5, 6, 7},
        severity_col=2,
    )
    ws1.cell(r, 1, "二、分标的定制 DDRL 核验进度（动态汇总 Sheet6 状态列）").font = _SEC_FONT
    r += 1
    prog_rows = [
        ["DDRL 总条目数", f"=COUNTA('分标的DDRL与CP台账'!A5:A{ddrl_end})", "待核验数", f"=COUNTIF('分标的DDRL与CP台账'!H5:H{ddrl_end},\"待核验\")"],
        ["核验通过数", f"=COUNTIF('分标的DDRL与CP台账'!H5:H{ddrl_end},\"核验通过\")", "发现异常数", f"=COUNTIF('分标的DDRL与CP台账'!H5:H{ddrl_end},\"发现异常\")"],
    ]
    _write_table(ws1, r, ["统计项", "动态公式", "统计项", "动态公式"], prog_rows, [22, 24, 22, 24], center_cols={2, 4})
    ws1.freeze_panes = "A6"

    # Sheet 2: 股权实控与经营规模对比
    ws2 = wb.create_sheet("股权实控与经营规模对比")
    r = _banner(ws2, max(4, 1 + len(targets)), f"股权实控清晰度、经营规模与权威榜单对比 · {title_str}", "持股比例严格保留原始披露精度，前三大股东集中度标注为推算值。")
    ws2.cell(r, 1, "一、治理、规模与资本运作横向矩阵").font = _SEC_FONT
    r += 1
    eq_headers = ["对比指标"] + [t["short_name"] for t in targets]
    eq_widths = [24] + [40] * len(targets)
    eq_matrix = [
        ["统一社会信用代码"] + [t.get("credit_code") for t in targets],
        ["法定代表人 / 成立日期"] + [f"{t.get('legal_rep')} / {t.get('found_time')}" for t in targets],
        ["实际控制人"] + [t.get("actual_controller") for t in targets],
        ["注册资本 / 经营状态"] + [f"{t.get('reg_capital')} / {t.get('oper_status')}" for t in targets],
        ["股东口径 / 第一大股东"] + [f"{t.get('holder_source')}：{t.get('top1_holder')}" for t in targets],
        ["前三大股东合计(推算)"] + [t.get("top3_concentration_approx") for t in targets],
        ["对外投资(含注销线索)"] + [f"{t.get('investments_total')} 家（注销/异常 {t.get('cancelled_investments')} 家）" for t in targets],
        ["人员规模 / 年营业额"] + [f"{t.get('staff_scale')} / {t.get('annual_turnover')}" for t in targets],
        ["融资轮次 / 最新融资"] + [f"{t.get('financing_count')} 轮｜{t.get('latest_financing')}" for t in targets],
        ["权威榜单总数 / 代表榜单"] + [f"{t.get('rankings_total')} 项｜{'、'.join(t.get('top_rankings') or []) or '-'}" for t in targets],
    ]
    r = _write_table(ws2, r, eq_headers, eq_matrix, eq_widths, wrap_cols=set(range(2, 2 + len(targets))))
    ws2.cell(r, 1, "二、各标的 Top 5 主要股东原精度持股台账").font = _SEC_FONT
    r += 1
    sh_all = [
        [_safe_excel(t["short_name"]), _safe_excel(t["holder_source"]), _safe_excel(sh.get("股东名称")), _safe_excel(sh.get("持股比例")), _safe_excel(sh.get("股东类型"))]
        for t in targets
        for sh in (t.get("shareholders") or [])[:5]
    ]
    _write_table(ws2, r, ["标的简称", "股东口径", "股东名称", "持股比例(原始)", "股份/股东类型"], sh_all, [18, 18, 36, 16, 22], wrap_cols={3}, center_cols={2, 4})
    ws2.freeze_panes = "A5"

    # Sheet 3: 研发专利与招采生态对比
    ws3 = wb.create_sheet("研发专利与招采生态对比")
    r = _banner(ws3, 1 + len(targets), f"专利、招聘薪酬与中标情况 · {title_str}", BIDDING_CALIBER)
    rd_matrix = [
        ["专利总数（件）"] + [t.get("patent_total", 0) for t in targets],
        ["发明申请（件）"] + [t.get("patent_invention_app", 0) for t in targets],
        ["发明授权（件）"] + [t.get("patent_invention_lic", 0) for t in targets],
        ["实用新型（件）"] + [t.get("patent_utility", 0) for t in targets],
        ["外观设计（件）"] + [t.get("patent_design", 0) for t in targets],
        ["累计中标次数"] + [t.get("bid_win_total") for t in targets],
        ["年度中标统计年份"] + [format_bid_years(t) for t in targets],
        ["公开金额中标次数"] + [t.get("bid_amount_disclosed_count") for t in targets],
        ["500万元及以上中标次数"] + [t.get("bid_big_ticket_count") for t in targets],
        ["500万元及以上占公开金额中标（推算）"] + [t.get("bid_big_ticket_pct_approx") or "-" for t in targets],
        ["当前在招岗位数"] + [t.get("recruitment_current", 0) for t in targets],
        ["近三月招聘岗位数"] + [t.get("recruitment_3m", 0) for t in targets],
        ["公开平均薪酬"] + [t.get("avg_salary") for t in targets],
        ["渠道客户 / 供应商样本"] + [f"{t.get('customer_samples', 0)} / {t.get('supplier_samples', 0)}" for t in targets],
    ]
    _write_table(ws3, r, eq_headers, rd_matrix, [26] + [34] * len(targets), center_cols=set(range(2, 2 + len(targets))))
    ws3.freeze_panes = "A5"

    # Sheet 4: 风险时效双轨与7类司法对比
    ws4 = wb.create_sheet("风险时效双轨与7类司法对比")
    r = _banner(ws4, 1 + len(targets), f"风险时效双轨（近12月 vs 历史）与 7 类独立司法对照 · {title_str}", f"切分点：{cutoff}；7类司法维度严格分列，禁止跨类求和。")
    rk_matrix = [
        ["交易推进建议"] + [(t.get("gate_decision") or {}).get("gate_label") for t in targets],
        ["上游模型评分 / 等级"] + [f"{t.get('upstream_risk_score', '-')} / {t.get('upstream_risk_level', '-')}" for t in targets],
        ["评分-现实背离核验"] + [f"{(t.get('score_reality_deviation') or {}).get('severity', '-')}：{(t.get('score_reality_deviation') or {}).get('headline', '-')}" for t in targets],
        ["当前失信被执行人(edTotal)"] + [(t.get("litigation_totals") or {}).get("失信被执行人", 0) for t in targets],
        ["当前限制高消费(limitedTotal)"] + [(t.get("litigation_totals") or {}).get("限制高消费", 0) for t in targets],
        ["被执行人-近12月新增"] + [((t.get("risk_dual_track") or {}).get("summary_counts") or {}).get("enforcement_current", 0) for t in targets],
        ["被执行人-12个月前历史"] + [((t.get("risk_dual_track") or {}).get("summary_counts") or {}).get("enforcement_historical", 0) for t in targets],
        ["被执行人-累计总量"] + [(t.get("litigation_totals") or {}).get("被执行人", 0) for t in targets],
        ["开庭公告-累计 / 近12月样本"] + [f"{(t.get('litigation_totals') or {}).get('开庭公告', 0)} / {((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('hearings_current', 0)}" for t in targets],
        ["法院公告-累计 / 近12月样本"] + [f"{(t.get('litigation_totals') or {}).get('法院公告', 0)} / {((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('announcements_current', 0)}" for t in targets],
        ["裁判文书-累计 / 近12月样本"] + [f"{(t.get('litigation_totals') or {}).get('裁判文书', 0)} / {((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('judgments_current', 0)}" for t in targets],
        ["立案公告-累计"] + [(t.get("litigation_totals") or {}).get("立案公告", 0) for t in targets],
        ["近12月行政处罚 / 在列异常"] + [f"{((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('penalties_current', 0)} / {((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('anomalies_active', 0)}" for t in targets],
        ["历史记录处置原则"] + [(t.get("gate_decision") or {}).get("historical_note") for t in targets],
    ]
    _write_table(ws4, r, eq_headers, rk_matrix, [28] + [42] * len(targets), wrap_cols=set(range(2, 2 + len(targets))))
    ws4.freeze_panes = "A5"

    # Sheet 5: 核心子公司风险传导抽查
    ws5 = wb.create_sheet("核心子公司风险传导抽查")
    r = _banner(ws5, 7, f"核心子公司按注册资本优先穿透台账 · {title_str}", "划分 P0 高危传导 / P1 近期预警 / P2 历史残留 / P3 正常清洁四级。")
    s_rows = [
        [
            _safe_excel(s.get("parent")),
            _safe_excel(s.get("name")),
            _safe_excel(s.get("ratio")),
            _safe_excel(s.get("capital")),
            _safe_excel(f"{s.get('risk_score', '-')} / {s.get('risk_level', '-')}"),
            _safe_excel(s.get("contagion_tier")),
            _safe_excel(s.get("risk_flags")),
        ]
        for s in all_subs
    ]
    _write_table(ws5, r, ["所属标的", "核心子公司", "持股比例", "认缴/注册资本", "模型评分/等级", "传导分层", "司法/执行时效暴露明细"], s_rows, [18, 34, 14, 18, 18, 16, 46], wrap_cols={2, 7}, center_cols={1, 3, 4, 5, 6}, severity_col=6)
    ws5.freeze_panes = "A5"

    # Sheet 6: 分标的DDRL与CP台账
    ws6 = wb.create_sheet("分标的DDRL与CP台账")
    r = _banner(ws6, 9, f"分标的定制化 DDRL 与交割先决条件（CP）台账 · {title_str}", "可在 H 列切换核验状态；Sheet1 将自动通过 COUNTIF 汇总核验进度。")
    d_rows = [
        [x.get("id"), x.get("target"), x.get("domain"), x.get("item"), x.get("clue"), x.get("priority"), x.get("action"), x.get("status"), ""]
        for x in all_ddrl
    ]
    _write_table(
        ws6,
        r,
        ["编号", "候选标的", "核查维度", "索取资料 / 核验事项", "公开线索摘要", "优先级", "现场核验动作", "核验状态", "复核备注"],
        d_rows,
        [12, 16, 18, 28, 32, 14, 34, 14, 24],
        wrap_cols={4, 5, 7, 9},
        center_cols={1, 2, 6, 8},
        severity_col=6,
    )
    if all_ddrl:
        dv = DataValidation(type="list", formula1='"待核验,核验通过,发现异常,不适用"', allow_blank=True)
        ws6.add_data_validation(dv)
        dv.add(f"H5:H{4 + len(all_ddrl)}")
    ws6.freeze_panes = "A5"

    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    return out


# --------------------------------------------------------------------------- #
# 3. Editable Word Report (.docx) with Navy Hardcover Cover & 2x Retina Charts
# --------------------------------------------------------------------------- #

def build_ma_compare_docx(
    payload: Mapping[str, Any],
    output_path: str | pathlib.Path,
    *,
    cockpit_html: Optional[str] = None,
) -> pathlib.Path:
    ma = (payload.get("core_analysis") or {}).get("ma_compare") or {}
    targets: List[Dict[str, Any]] = list(ma.get("targets") or [])
    all_ddrl: List[Dict[str, Any]] = list(ma.get("all_ddrl") or [])
    all_subs: List[Dict[str, Any]] = list(ma.get("all_subsidiaries") or [])
    ds = payload.get("data_source") or {}
    dry_run = bool(ds.get("dry_run"))
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    cutoff = str(ma.get("cutoff_date") or "-")
    title_names = " vs ".join(t["short_name"] for t in targets) or "并购对比标的"

    html_src = cockpit_html if cockpit_html is not None else render_ma_compare_html(payload)
    extracted_charts = _extract_labeled_svgs(html_src)
    raster_jobs: List[Tuple[str, str, int]] = [("_cover_bg", _build_cover_bg_svg(), 840)]
    for key, _, svg, width_px in extracted_charts:
        raster_jobs.append((key, svg, width_px))
    png_by_key = _rasterize_svgs_to_png_bytes(raster_jobs)

    placed: set[str] = set()
    def _find_chart(kws: Sequence[str]) -> Optional[Tuple[str, str]]:
        for k, t, _, _ in extracted_charts:
            if k in placed:
                continue
            if any(w in t for w in kws):
                placed.add(k)
                return k, t
        return None

    caliber_obj = _extract_caliber(payload)
    hyg_obj = _extract_hygiene_summary(payload)
    exec_cards = _extract_exec_cards(payload)

    green_n = sum(1 for t in targets if (t.get("gate_decision") or {}).get("gate_code") == "green")
    yellow_n = sum(1 for t in targets if (t.get("gate_decision") or {}).get("gate_code") == "yellow")
    red_n = sum(1 for t in targets if (t.get("gate_decision") or {}).get("gate_code") == "red")
    dev_n = sum(1 for t in targets if (t.get("score_reality_deviation") or {}).get("triggered"))

    kpi_tiles = [
        ("比选候选标的", f"{len(targets)} 家", title_names[:24]),
        ("交易推进建议", f"可推进 {green_n} 家、待核验 {yellow_n} 家、暂缓 {red_n} 家", f"风险记录分界日期 {cutoff}"),
        ("评分背离 / 子公司穿透", f"{dev_n} 家提示 · {len(all_subs)} 子公司", "近12月vs历史双轨核验"),
        ("定制 DDRL / CP 项", f"{len(all_ddrl)} 项", "覆盖全部候选标的"),
    ]
    toc_titles = [
        "准入结果与可比指标总览",
        "股权实控清晰度、规模融资与权威榜单对比",
        "专利、中标与招聘情况",
        "风险时效双轨（近12月 vs 历史）与 7 类司法对照",
        "核心子公司风险传导穿透与定制 DDRL 清单",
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

    _add_cover_page(
        doc,
        subject_name=title_names,
        verdict_level=f"投并购对比初筛（绿{green_n}/黄{yellow_n}/红{red_n}）",
        confirm_reason=f"已完成 {len(targets)} 家候选标的工商身份及多维公开穿透核验",
        dry_run=dry_run,
        gen_date=gen_date,
        deep_on=True,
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
    sec_body.different_first_page_header_footer = False
    sec_body.header.is_linked_to_previous = False
    sec_body.footer.is_linked_to_previous = False

    hdr_p = sec_body.header.paragraphs[0]
    hdr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _style_run(hdr_p.add_run(f"投并购多标的对比尽调备忘录 · {title_names}"), size=8.0, color=_MUTED)
    ftr_p = sec_body.footer.paragraphs[0]
    ftr_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _style_run(ftr_p.add_run(f"投并购多标的对比尽调专报 ｜ {title_names} ｜ 生成日期：{gen_date}"), size=7.8, color=_MUTED)

    _add_executive_summary_page(
        doc,
        subject_name=title_names,
        kpi_tiles=kpi_tiles,
        exec_cards=exec_cards,
        toc_titles=toc_titles,
        verdict_level=str(ma.get("summary_verdict") or "-"),
        payload=payload,
        verdict_callout=(
            f"多标的准入总览：{ma.get('summary_verdict', '-')}",
            [f"风险时效切分点：{cutoff}；分列当前存续及近12个月新增风险，以及12个月前的历史记录。"],
            _GREEN_BG if red_n == 0 and green_n > 0 else (_RED_BG if red_n > 0 else _AMBER_BG),
            "16A34A" if red_n == 0 and green_n > 0 else ("DC2626" if red_n > 0 else "D97706"),
        ),
    )

    sec_idx = 0
    fig_idx = 0
    def _sec(title: str, subtitle: str = "") -> None:
        nonlocal sec_idx
        num = _CN_NUMS[sec_idx] if sec_idx < len(_CN_NUMS) else str(sec_idx + 1)
        sec_idx += 1
        _add_section_heading(doc, f"{num}、{title}", subtitle)

    def _embed(match: Optional[Tuple[str, str]], note: str = "") -> None:
        nonlocal fig_idx
        if not match or match[0] not in png_by_key:
            return
        fig_idx += 1
        _add_figure_block(doc, f"图 {fig_idx}：{match[1]}", png_by_key[match[0]], width_cm=16.2, caption_note=note)

    # 1. Traffic-light & Radar
    missing_bids = any(_score_value(t, "招采与扩张活力") == "-" for t in targets)
    explanation = (
        "招采统计不完整，相关标的的招采活力分和综合初筛分暂不计算。准入结果按风险记录单独判断。"
        if missing_bids else "相对初筛分用于比较候选标的。准入结果按风险记录单独判断。"
    )
    _sec("准入结果与可比指标总览", explanation)
    _embed(_find_chart(["雷达", "初筛"]), "相对初筛画像（推算 0–100）展示各标的共有评分维度。")
    gate_rows = [
        [
            t["enterprise"],
            (t.get("gate_decision") or {}).get("gate_label"),
            _score_value(t),
            f"近12月 {((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('enforcement_current', 0)} / 历史 {((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('enforcement_historical', 0)}",
            (t.get("gate_decision") or {}).get("recommendation"),
        ]
        for t in targets
    ]
    _add_styled_table(doc, ["候选标的", "交易推进建议", "初筛分(推算)", "近12月/历史被执行", "建议推进策略"], gate_rows, [4.6, 2.8, 2.2, 3.0, 4.8], highlight_cols={1, 3, 4})

    # 3. Equity & Scale
    col_w = round(13.6 / max(1, len(targets)), 2)
    m_widths = [3.8] + [col_w] * len(targets)
    m_headers = ["对比维度"] + [t["short_name"] for t in targets]
    _sec("股权实控清晰度、规模融资与权威榜单对比", "持股比例严格保留原始披露精度，上市公司优先采信十大股东披露口径。")
    eq_rows = [
        ["实际控制人"] + [t.get("actual_controller") for t in targets],
        ["注册资本 / 成立日期"] + [f"{t.get('reg_capital')} / {t.get('found_time')}" for t in targets],
        ["第一大股东(原精度)"] + [f"{t.get('holder_source')}：{t.get('top1_holder')}" for t in targets],
        ["前三大股东合计(推算)"] + [t.get("top3_concentration_approx") for t in targets],
        ["对外投资 / 注销线索"] + [f"{t.get('investments_total')} 家（注销/异常 {t.get('cancelled_investments')} 家）" for t in targets],
        ["人员规模 / 年营业额"] + [f"{t.get('staff_scale')} / {t.get('annual_turnover')}" for t in targets],
        ["融资轮次 / 权威榜单"] + [f"融资 {t.get('financing_count')} 轮 ｜ 榜单 {t.get('rankings_total')} 项" for t in targets],
    ]
    _add_styled_table(doc, m_headers, eq_rows, m_widths, highlight_cols=set(range(1, 1 + len(targets))))

    # 4. R&D Patents & Bidding / Recruitment
    _sec("专利、中标与招聘情况", BIDDING_CALIBER)
    _embed(_find_chart(["专利", "研发"]), "说明：对比发明申请、发明授权、实用新型与外观设计结构。")
    _embed(_find_chart(["中标记录", "招采"]), "图中留空表示缺少中标统计。年度范围及公开金额分母见下表。")
    rd_rows = [
        ["专利总量 / 发明授权"] + [f"{t.get('patent_total', 0):,} 件（发明授权 {t.get('patent_invention_lic', 0):,} 件）" for t in targets],
        ["发明申请 / 实用新型 / 外观"] + [f"{t.get('patent_invention_app', 0):,} / {t.get('patent_utility', 0):,} / {t.get('patent_design', 0):,}" for t in targets],
        *([label] + [value(t) for t in targets] for label, value in BIDDING_ROWS),
        ["在招岗位 / 公开均薪"] + [f"当前 {t.get('recruitment_current', 0):,} 岗 ｜ 均薪 {t.get('avg_salary')}" for t in targets],
        ["公开客户 / 供应商样本"] + [f"客户 {t.get('customer_samples', 0)} / 供应商 {t.get('supplier_samples', 0)}" for t in targets],
    ]
    _add_styled_table(doc, m_headers, rd_rows, m_widths, highlight_cols=set(range(1, 1 + len(targets))))

    # 5. Dual-Track Risk & 7-Class Litigation
    _sec("风险时效双轨（近12月 vs 历史）与 7 类司法对照", f"切分点 {cutoff}；分列近12个月新增与历史记录，并核对模型评分与近期司法记录。")
    _embed(_find_chart(["时效双轨", "近12月"]), "说明：对比各候选标的近12个月新增执行/涉诉与历史记录分布。")
    for k, t_lbl, _, _ in extracted_charts:
        if k not in placed:
            placed.add(k)
            _embed((k, t_lbl))
    rk_rows = [
        ["上游模型评分 / 背离核验"] + [f"{t.get('upstream_risk_score', '-')}({t.get('upstream_risk_level', '-')}) · {(t.get('score_reality_deviation') or {}).get('severity', '-')}" for t in targets],
        ["失信 / 限制高消费(当前)"] + [f"失信 {(t.get('litigation_totals') or {}).get('失信被执行人', 0)} / 限高 {(t.get('litigation_totals') or {}).get('限制高消费', 0)}" for t in targets],
        ["被执行人(近12月 / 历史)"] + [f"近12月 {((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('enforcement_current', 0)} / 历史 {((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('enforcement_historical', 0)}（总 {(t.get('litigation_totals') or {}).get('被执行人', 0)}）" for t in targets],
        ["开庭公告(累计 / 近12月样本)"] + [f"{(t.get('litigation_totals') or {}).get('开庭公告', 0)} / {((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('hearings_current', 0)}" for t in targets],
        ["法院公告 / 裁判文书(累计)"] + [f"{(t.get('litigation_totals') or {}).get('法院公告', 0)} / {(t.get('litigation_totals') or {}).get('裁判文书', 0)}" for t in targets],
        ["历史记录处置原则"] + [(t.get("gate_decision") or {}).get("historical_note") for t in targets],
    ]
    _add_styled_table(doc, m_headers, rk_rows, m_widths, highlight_cols=set(range(1, 1 + len(targets))))

    # 6. Subsidiary Contagion & DDRL
    _sec("核心子公司风险传导穿透与定制 DDRL 清单", f"按注册资本优先穿透 {len(all_subs)} 家核心子公司，并输出 {len(all_ddrl)} 项分标的差异化核验清单。")
    sub_tbl = [
        [s.get("parent"), s.get("name"), s.get("ratio"), s.get("capital"), s.get("contagion_tier"), s.get("risk_flags")]
        for s in all_subs[:16]
    ]
    _add_styled_table(doc, ["标的", "核心子公司", "持股", "注册资本", "传导分层", "司法/执行暴露明细"], sub_tbl, [2.2, 4.4, 1.5, 2.3, 2.2, 4.8], highlight_cols={4, 5})
    _add_sub_heading(doc, f"分标的定制化 DDRL 与交割先决条件（CP）清单（共 {len(all_ddrl)} 项）")
    ddrl_tbl = [
        [x.get("id"), x.get("target"), x.get("item"), x.get("clue"), x.get("priority"), x.get("action")]
        for x in all_ddrl
    ]
    _add_styled_table(doc, ["编号", "标的", "核验事项", "公开线索", "优先级", "核验动作"], ddrl_tbl, [1.8, 2.0, 3.4, 3.8, 2.0, 4.4], highlight_cols={4, 5})

    # Bottom Appendices: ONLY 口径与边界 + 指标口径与专业术语注释
    _add_section_heading(doc, "附录一：口径与边界", "界定本次多标的并购对比的数据范围、公开参考依据与阅读使用边界。")
    _add_styled_table(
        doc,
        ["口径维度", "说明"],
        [
            ["数据范围", caliber_obj.get("data_scope", "-")],
            ["参考依据", caliber_obj.get("reference_basis", "-")],
            ["需要注意的点", caliber_obj.get("attention_text", "-")],
        ],
        [3.4, 14.0],
        highlight_cols={1},
    )

    _add_section_heading(doc, "附录二：指标口径与专业术语注释", "说明交易推进条件、风险记录时间范围和各项评分的计算方法。")
    _add_styled_table(doc, ["专业术语", "口径定义与业务解读"], [[a, b] for a, b in get_domain_glossary(payload)], [4.2, 13.2], highlight_cols={1}, cell_pad_v=40)

    out = pathlib.Path(output_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out


# --------------------------------------------------------------------------- #
# 4. Executive IM Decision Brief Markdown (.md)
# --------------------------------------------------------------------------- #

def render_ma_compare_brief_md(payload: Mapping[str, Any]) -> str:
    ma = (payload.get("core_analysis") or {}).get("ma_compare") or {}
    targets: List[Dict[str, Any]] = list(ma.get("targets") or [])
    all_ddrl: List[Dict[str, Any]] = list(ma.get("all_ddrl") or [])
    ds = payload.get("data_source") or {}
    cal = _extract_caliber(payload)
    hyg = _extract_hygiene_summary(payload)
    cards = _extract_exec_cards(payload)
    cutoff = str(ma.get("cutoff_date") or "-")
    title_names = " vs ".join(t["short_name"] for t in targets) or "多标的对比"

    lines: List[str] = [
        f"# 并购对比尽调速报 · {title_names}",
        "",
        "## 一、核心决策研判",
        "",
    ]
    for c in cards:
        lines.append(f"- **【{c['tag']}】{c['title']}**：{highlight_conclusion_markdown(c['body'])}")

    lines.extend([
        "",
        "## 二、候选标的推进建议与核心量化对照",
        "",
        "| 候选标的 | 交易推进建议 | 初筛分(推算) | 近12月/历史被执行 | 评分背离核验 | 专利总量(发明授权) | 累计中标 / 公开金额中标 / 500万元及以上 / 占公开金额 | 当前在招/均薪 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ])
    for t in targets:
        g = t.get("gate_decision") or {}
        sc_t = (t.get("risk_dual_track") or {}).get("summary_counts") or {}
        dev = t.get("score_reality_deviation") or {}
        lines.append(
            f"| **{t['short_name']}** | `{g.get('gate_label', '-')}` | `{_score_value(t)}` | "
            f"`{sc_t.get('enforcement_current', 0)} / {sc_t.get('enforcement_historical', 0)}` | "
            f"{dev.get('severity', '-')} | `{t.get('patent_total', 0):,} ({t.get('patent_invention_lic', 0):,})` | "
            f"{' / '.join(value(t) for _, value in BIDDING_ROWS)} | "
            f"`{t.get('recruitment_current', 0):,}` / {t.get('avg_salary', '-')} |"
        )

    lines.extend(["", BIDDING_CALIBER])

    # Also surface top-level metrics for cross-file verification consistency
    metrics = [m for m in (payload.get("metrics") or []) if isinstance(m, Mapping)]
    if metrics:
        lines.extend(["", "### 核心量化指标核对", "", "| 指标 | 数值 | 口径说明 |", "| --- | --- | --- |"])
        for m in metrics[:12]:
            lines.append(f"| **{m.get('label')}** | `{m.get('value')}` | {sanitize_scope_copy(m.get('hint'))} |")

    lines.extend([
        "",
        f"## 三、风险时效双轨分层（当前存续/近12月 vs 历史已结 · 切分点 {cutoff}）",
        "",
        f"- **组合研判**：{ma.get('summary_verdict', '-')}",
    ])
    for t in targets:
        g = t.get("gate_decision") or {}
        dt_t = t.get("risk_dual_track") or {}
        cur_txt = "；".join(str(x.get("label") or "") for x in (dt_t.get("current_items") or [])[:4]) or "近12个月无新增实质风险"
        hist_txt = "；".join(str(x.get("label") or "") for x in (dt_t.get("historical_items") or [])[:4]) or "无12个月前历史风险记录"
        lines.append(f"- **「{t['short_name']}」（{g.get('gate_label', '-')}）**：")
        lines.append(f"  - 当前/近12月：{highlight_conclusion_markdown(cur_txt)}")
        lines.append(f"  - 历史(>12月)：{hist_txt}")
        lines.append(f"  - 处置建议：{highlight_conclusion_markdown(g.get('recommendation', '-'))}")

    lines.extend([
        "",
        "## 四、口径与边界",
        "",
        f"- **数据范围**：{highlight_conclusion_markdown(cal['data_scope'])}",
        f"- **参考依据**：{cal['reference_basis']}",
        f"- **需要注意的点**：{cal['attention_text']}",
        "",
        "## 五、数据问题发现以及处理方式",
        "",
        f"- **核查总览**：{highlight_conclusion_markdown(hyg['summary_text'])}",
    ])
    for it in hyg["findings"]:
        lines.append(f"- **{it.get('问题类型', '-')}**：{highlight_conclusion_markdown(it.get('发现情况', '-'))} → 处理方式：{highlight_conclusion_markdown(it.get('处理方式', '-'))}")

    lines.extend(["", "## 六、指标口径与专业术语注释", ""])
    for term, defn in get_domain_glossary(payload):
        lines.append(f"- **{term}**：{defn}")
    lines.extend([
        "",
        "---",
        f"注：完整交互式对比看板、4 张离线矢量图、6-Sheet Excel 台账与可编辑 Word 备忘录（共 {len(all_ddrl)} 项定制 DDRL）请查看同目录 `.html`/`.pdf`/`.xlsx`/`.docx` 文件（生成日期：{str(ds.get('generated_at') or '')[:10] or '-'}）。",
    ])
    return "\n".join(lines).rstrip() + "\n"
