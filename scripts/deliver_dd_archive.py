#!/usr/bin/env python3
"""Offline interactive Due-Diligence Evidence Archive & DDRL Workbench HTML generator (Dual-Track Current vs Historical)."""
from __future__ import annotations

import html
import json
import pathlib
from typing import Any, Dict, List, Mapping

from dd_memo_model import build_dd_dossier_model
from dd_forensics import build_dd_forensics
from static_charts import embed_static_charts
from v2_visual_kit import highlight_conclusion_html, sanitize_scope_copy


def _esc(val: Any) -> str:
    return html.escape("" if val is None else sanitize_scope_copy(val), quote=True)


def _num_val(val: Any) -> float | None:
    if val in (None, "", "-", "—") or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "").rstrip("%")
    try:
        return float(s)
    except ValueError:
        return None


def _chart_block(title: str, chart_type: str, spec: Dict[str, Any]) -> str:
    spec_json = html.escape(json.dumps(spec, ensure_ascii=False), quote=True)
    return (
        '<div class="chart-card">'
        f'<div class="panel-title">{_esc(title)}</div>'
        f'<div class="chart-canvas" data-chart="{_esc(chart_type)}" data-spec="{spec_json}"></div>'
        '</div>'
    )


def _gate_badge_html(gate_code: str, label: str) -> str:
    if gate_code == "red":
        cls = "gate-pill gate-red"
    elif gate_code == "yellow":
        cls = "gate-pill gate-yellow"
    elif gate_code == "green":
        cls = "gate-pill gate-green"
    else:
        cls = "gate-pill gate-yellow"
    return f'<span class="{cls}">{_esc(label)}</span>'


def render_dd_archive_html(payload: Mapping[str, Any]) -> str:
    """Render standalone offline HTML due-diligence risk & evidence archive (zero external CDNs)."""
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    ds_enabled = ds.get("enabled_modules") or {}
    dry_run = bool(ds.get("dry_run"))
    model = core.get("dd_dossier") or build_dd_dossier_model(payload, dry_run=dry_run)
    forensics = core.get("dd_forensics")
    deep_on_pre = bool(
        forensics.get("deep_probe_enabled")
        if isinstance(forensics, Mapping) and "deep_probe_enabled" in forensics
        else ds_enabled.get("deep_probe_enabled", True)
    )
    if not isinstance(forensics, Mapping):
        forensics = build_dd_forensics(model, report=payload, dry_run=dry_run, deep_probe_enabled=deep_on_pre)
    dual = payload.get("risk_dual_track") or model.get("risk_dual_track") or {}
    gate = forensics.get("gate_decision") or model.get("gate_decision") or {}
    deviation = forensics.get("score_reality_deviation") or gate.get("score_reality_deviation") or {}

    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""

    # Chart 1: Current-12m vs Historical Dual-Track Risk Grouped Bar
    sc = dict((dual or {}).get("summary_counts") or {})
    dual_cats: List[str] = []
    dual_cur_vals: List[float] = []
    dual_hist_vals: List[float] = []
    for lbl, ck, hk in (
        ("被执行人", "enforcement_current", "enforcement_historical"),
        ("开庭公告(样本)", "hearings_current", "hearings_historical"),
        ("法院公告(样本)", "announcements_current", "announcements_historical"),
        ("裁判文书(样本)", "judgments_current", "judgments_historical"),
        ("行政处罚", "penalties_current", "penalties_historical"),
        ("经营异常", "anomalies_active", "anomalies_historical"),
        ("限制高消费(样本)", "restricted_current_12m", "restricted_historical"),
    ):
        cv = int(sc.get(ck) or 0)
        hv = int(sc.get(hk) or 0)
        if cv > 0 or hv > 0:
            dual_cats.append(lbl)
            dual_cur_vals.append(float(cv))
            dual_hist_vals.append(float(hv))

    lit_cats = list(model.get("litigation_categories") or [])
    lit_pairs = [
        (r["category"], float(nv))
        for r in lit_cats
        if (nv := _num_val(r.get("count"))) is not None
    ]
    risk_dims = list(model.get("risk_dims") or [])
    dim_pairs = [
        (str(r.get("风险维度") or ""), float(nv))
        for r in risk_dims
        if str(r.get("风险维度") or "").strip() and (nv := _num_val(r.get("记录数"))) is not None
    ]
    sh_pairs: List[tuple[str, float]] = []
    for sh in (model.get("shareholders") or [])[:8]:
        if not isinstance(sh, Mapping):
            continue
        snm = str(sh.get("股东名称") or "").strip()
        pct = _num_val(sh.get("持股比例"))
        if snm and pct is not None and pct > 0:
            sh_pairs.append((snm[:14] + ("…" if len(snm) > 14 else ""), pct))

    ddrl_items = list(model.get("ddrl_items") or [])
    ddrl_dom_counts: Dict[str, int] = {}
    for x in ddrl_items:
        dom = str(x.get("domain") or "其他").strip()
        ddrl_dom_counts[dom] = ddrl_dom_counts.get(dom, 0) + 1

    chart_blocks: List[str] = []
    if dual_cats:
        chart_blocks.append(
            _chart_block(
                f"风险时效双轨对比：当前存续/近12个月 vs 历史已结（切分点 {dual.get('cutoff_date', '-')}）",
                "bar",
                {
                    "type": "bar",
                    "orient": "v",
                    "names": dual_cats,
                    "series": [
                        {"name": "当前存续 / 近12月新增", "data": dual_cur_vals, "color": "#dc2626"},
                        {"name": "历史已结 / 12个月前", "data": dual_hist_vals, "color": "#64748b"},
                    ],
                },
            )
        )
    if lit_pairs:
        chart_blocks.append(
            _chart_block(
                "7 类司法维度独立计次（严格分列，不作总数合并）",
                "bar",
                {"type": "bar", "orient": "h", "names": [p[0] for p in lit_pairs][::-1], "values": [p[1] for p in lit_pairs][::-1]},
            )
        )
    if sh_pairs:
        chart_blocks.append(
            _chart_block(
                "核心股东持股结构 Top 8（%）",
                "bar",
                {"type": "bar", "orient": "h", "names": [p[0] for p in sh_pairs][::-1], "values": [p[1] for p in sh_pairs][::-1]},
            )
        )
    if ddrl_dom_counts and len(chart_blocks) < 4:
        dom_sorted = sorted(ddrl_dom_counts.items(), key=lambda x: -x[1])
        chart_blocks.append(
            _chart_block(
                "尽调核查清单（DDRL）按风险领域分布",
                "bar",
                {"type": "bar", "orient": "h", "names": [p[0] for p in dom_sorted][::-1], "values": [float(p[1]) for p in dom_sorted][::-1]},
            )
        )
    elif dim_pairs and len(chart_blocks) < 4:
        chart_blocks.append(
            _chart_block(
                "合规、经营异常与抵质押分项观察记录数",
                "bar",
                {"type": "bar", "orient": "v", "names": [p[0] for p in dim_pairs], "values": [p[1] for p in dim_pairs]},
            )
        )
    if len(chart_blocks) < 2:
        qr = (payload.get("data_source") or {}).get("quality_report") or {}
        cov = int(qr.get("coverage_pct") or 0)
        pop, tot = qr.get("populated_sections", 0), qr.get("total_sections", 0)
        chart_blocks.append(
            _chart_block(
                "尽调核查维度证据覆盖度（缺项仍需线下核验）",
                "gauge",
                {"type": "gauge", "value": cov, "max": 100, "level": f"覆盖 {cov}%（{pop}/{tot} 节）"},
            )
        )
    charts_html = f'<div class="chart-grid">{"".join(chart_blocks)}</div>'

    # Score-Reality Deviation Callout
    dev_html = ""
    if deviation.get("triggered"):
        is_sev = deviation.get("severity") == "严重背离"
        dev_cls = "dev-alert dev-severe" if is_sev else "dev-alert dev-warn"
        dev_html = (
            f'<section class="{dev_cls}">'
            f'<div class="dev-head"><span class="badge-red">{"评分-现实严重背离预警" if is_sev else "评分-明细局部背离提示"}</span>'
            f'<strong>{highlight_conclusion_html(deviation.get("headline"))}</strong></div>'
            f'<div class="dev-body">{highlight_conclusion_html(deviation.get("detail"))}</div>'
            '</section>'
        )

    def _rf_cls(sev: str) -> str:
        if any(tag in sev for tag in ("重大风险", "红旗", "阻断")):
            return "rf-high"
        if "历史" in sev:
            return "rf-hist"
        return "rf-mid"

    rf_html = "".join(
        f'<div class="rf-item {_rf_cls(str(r.get("severity") or ""))}">'
        f'<div class="rf-top"><span class="badge">{_esc(r.get("severity"))}</span><strong>{_esc(r.get("dimension"))}</strong></div>'
        f'<div class="rf-fact">{highlight_conclusion_html(r.get("fact"))}</div>'
        f'<div class="rf-act">建议动作：{highlight_conclusion_html(r.get("action"))}</div></div>'
        for r in (model.get("red_flags") or [])
    ) or '<div class="empty-tip">在已核查的公开记录中未发现重大风险线索。交割前仍需逐项核验。</div>'

    id_cards = "".join(
        f'<div class="kv"><div class="k">{_esc(k)}</div><div class="v">{_esc(v)}</div></div>'
        for k, v in (model.get("identity") or {}).items()
    )

    # Enforcements dated table (when present)
    enforcements = list(model.get("enforcements") or [])
    enf_section_html = ""
    if enforcements:
        enf_rows_html = "".join(
            f'<tr><td><code>{_esc(r.get("案号"))}</code></td><td>{_esc(r.get("立案日期"))}</td>'
            f'<td><span class="{"tag-cur" if "近12月" in str(r.get("时效分层")) else "tag-hist"}">{_esc(r.get("时效分层"))}</span></td></tr>'
            for r in enforcements[:30]
        )
        enf_section_html = (
            '<section class="card">'
            f'<div class="panel-title">被执行人按时效分层明细（展示前 {min(len(enforcements), 30)} 条 · 近12月新增 {int(sc.get("enforcement_current") or 0)} 条 / 12个月前历史 {int(sc.get("enforcement_historical") or 0)} 条）</div>'
            '<div style="overflow-x:auto;"><table><thead><tr><th>执行案号</th><th>立案日期</th><th>时效分层</th></tr></thead>'
            f'<tbody>{enf_rows_html}</tbody></table></div>'
            '</section>'
        )

    fkpis = forensics.get("summary_kpis") or {}
    ds_enabled = (payload.get("data_source") or {}).get("enabled_modules") or {}
    deep_on = bool(
        forensics.get("deep_probe_enabled")
        if "deep_probe_enabled" in forensics
        else ds_enabled.get("deep_probe_enabled", True)
    )
    ch_snap = forensics.get("channel_snapshot") or {}
    contra_rows_html = "".join(
        f'<tr><td><code>{_esc(c.get("rule_id"))}</code></td><td><span class="badge">{_esc(c.get("severity"))}</span></td>'
        f'<td><strong>{_esc(c.get("title"))}</strong></td><td>{highlight_conclusion_html(str(c.get("dimension_a")) + " vs " + str(c.get("dimension_b")))}</td>'
        f'<td>{highlight_conclusion_html(c.get("disposition"))}</td></tr>'
        for c in (forensics.get("contradictions") or [])
    ) or '<tr><td colspan="5" style="color:#64748b;">本次未发现需核对的记录差异。</td></tr>'
    if deep_on:
        sub_rows_html = "".join(
            f'<tr><td><strong>{_esc(s.get("name"))}</strong></td><td>{_esc(s.get("ratio"))}</td><td>{_esc(s.get("capital", "-"))}</td>'
            f'<td>{_esc(s.get("risk_score"))} / {_esc(s.get("risk_level", "-"))}</td>'
            f'<td><span class="{"tag-cur" if str(s.get("contagion_tier") or "").startswith("P0") else ("tag-warn" if str(s.get("contagion_tier") or "").startswith("P1") else "tag-hist")}">{_esc(s.get("contagion_tier") or s.get("severity"))}</span></td>'
            f'<td>{highlight_conclusion_html(s.get("risk_flags"))}</td></tr>'
            for s in (forensics.get("subsidiary_contagion") or [])
        ) or '<tr><td colspan="6" style="color:#64748b;">已穿透子公司范围内暂未检出司法红线暴露。</td></tr>'
        rc_rows_html = "".join(
            f'<tr><td><strong>{_esc(r.get("counterparty"))}</strong></td><td>{_esc(r.get("source_role"))}</td>'
            f'<td><span class="badge">{_esc(r.get("relation_type"))}</span></td><td>{_esc(r.get("evidence_chain"))}</td><td>{_esc(r.get("action"))}</td></tr>'
            for r in (forensics.get("related_counterparties") or [])
        ) or '<tr><td colspan="5" style="color:#64748b;">在已探测的标讯及上下游对手方中，暂未发现隐性股权或高管交叉。</td></tr>'
        l4_kv_html = (
            f'<div class="kv"><div class="k">核心子公司穿透（按资本优先）</div><div class="v">已探 {fkpis.get("probed_subsidiaries", 0)} 家｜活跃传导 {fkpis.get("contagion_alerts", 0)} 家（P0 高危 {fkpis.get("p0_subsidiaries", 0)} 家）</div></div>'
            f'<div class="kv"><div class="k">对手方隐性关联</div><div class="v">{fkpis.get("related_counterparties", 0)} 家</div></div>'
            f'<div class="kv"><div class="k">标讯/上下游生态样本</div><div class="v">标讯 {ch_snap.get("bidding_count", 0)} / 客户 {ch_snap.get("customer_samples", 0)} / 供应商 {ch_snap.get("supplier_samples", 0)}</div></div>'
        )
        l4_tables_html = (
            f'<div style="overflow-x:auto;margin-bottom:12px;"><table><thead><tr><th>核心被投子公司</th><th>持股比例</th><th>认缴/注册资本</th><th>模型评分/等级</th><th>传导分层</th><th>司法/执行时效暴露明细</th></tr></thead><tbody>{sub_rows_html}</tbody></table></div>'
            f'<div style="overflow-x:auto;"><table><thead><tr><th>对手方/客户/供应商</th><th>发现渠道</th><th>识别类型</th><th>交叉证据链</th><th>核验动作</th></tr></thead><tbody>{rc_rows_html}</tbody></table></div>'
        )
    else:
        l4_kv_html = ""
        l4_tables_html = ""
    f_title = (
        "交易疑点、子公司风险与关联方"
        if deep_on
        else "交易疑点与交割先决条件"
    )
    forensic_section_html = f"""
  <section class="card">
    <div class="panel-title">{f_title}</div>
    <div class="kv-grid" style="margin-bottom:12px;">
      <div class="kv"><div class="k">待核验事项</div><div class="v">{fkpis.get('contradiction_count', 0)} 项（重大风险 {fkpis.get('red_flags', 0)} / 交割先决条件 {fkpis.get('cp_conditions', 0)} / 监控 {fkpis.get('post_closing_items', 0)}）</div></div>
      {l4_kv_html}
    </div>
    <div style="overflow-x:auto;margin-bottom:12px;"><table><thead><tr><th>规则</th><th>级别</th><th>跨维冲突事项</th><th>多维客观背离对照</th><th>交易处置建议</th></tr></thead><tbody>{contra_rows_html}</tbody></table></div>
    {l4_tables_html}
  </section>"""

    domains = sorted({str(x.get("domain") or "") for x in ddrl_items if x.get("domain")})
    priorities = sorted({str(x.get("priority") or "") for x in ddrl_items if x.get("priority")})
    init_ddrl = "".join(
        f'<tr><td><strong>{_esc(x.get("id"))}</strong></td>'
        f'<td><span class="badge">{_esc(x.get("domain"))}</span></td>'
        f'<td>{_esc(x.get("item"))}</td>'
        f'<td>{highlight_conclusion_html(x.get("clue"))}</td>'
        f'<td><strong>{_esc(x.get("priority"))}</strong></td>'
        f'<td>{_esc(x.get("action"))}</td>'
        f'<td><select class="ddrl-st" data-id="{_esc(x.get("id"))}">'
        '<option value="待核验">待核验</option><option value="核验通过">核验通过</option>'
        '<option value="发现异常">发现异常</option><option value="不适用">不适用</option></select></td></tr>'
        for x in ddrl_items
    ) or '<tr><td colspan="7" style="color:#64748b;">暂无待核验 DDRL 清单条目。</td></tr>'

    gate_pill = _gate_badge_html(str(gate.get("gate_code") or ""), str(gate.get("gate_label") or model.get("verdict_level") or "待核验"))
    model_json = json.dumps({"subject": model.get("subject_name"), "ddrl": ddrl_items}, ensure_ascii=False).replace("</", "<\\/")

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(model.get('subject_name'))} · 尽调风险核验档案</title>
<style>
:root{{--bg:#f4f7fb;--card:#fff;--ink:#0f172a;--muted:#475569;--navy:#0b3768;--accent:#0284c7;--border:#dbe3ef;--red-bg:#fee2e2;--red-fg:#991b1b;--amber-bg:#fef3c7;--amber-fg:#92400e;--green-bg:#dcfce7;--green-fg:#166534;--badge:#e8f1fa;--badge-fg:#0b3768;}}
body.theme-dark{{--bg:#0b1220;--card:#111a2e;--ink:#e2e8f0;--muted:#94a3b8;--navy:#1e3a5f;--accent:#38bdf8;--border:#24324d;--red-bg:#3b1820;--red-fg:#fca5a5;--amber-bg:#3b2d12;--amber-fg:#fcd34d;--green-bg:#143625;--green-fg:#86efac;--badge:#1b2c48;--badge-fg:#93c5fd;}}
*{{box-sizing:border-box;}}body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;line-height:1.55;}}
.topbar{{background:var(--navy);color:#fff;padding:18px 28px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;}}
.topbar h1{{margin:0;font-size:20px;display:flex;align-items:center;gap:10px;flex-wrap:wrap;}} .topbar .sub{{font-size:12px;opacity:.88;margin-top:5px;}}
.gate-pill{{display:inline-block;padding:3px 11px;border-radius:999px;font-size:12px;font-weight:800;letter-spacing:.2px;}}
.gate-red{{background:#dc2626;color:#fff;}} .gate-yellow{{background:#f59e0b;color:#1e293b;}} .gate-green{{background:#16a34a;color:#fff;}}
.actions{{display:flex;gap:8px;flex-wrap:wrap;}}
.btn{{border:1px solid rgba(255,255,255,.3);background:rgba(255,255,255,.12);color:#fff;padding:6px 12px;border-radius:6px;cursor:pointer;font-size:12px;}}
.wrap{{max-width:1280px;margin:0 auto;padding:20px;display:flex;flex-direction:column;gap:16px;}}
.notice{{background:var(--amber-bg);color:var(--amber-fg);border-left:4px solid #d97706;padding:10px 14px;border-radius:8px;font-size:12.5px;}}
.dev-alert{{border-radius:10px;padding:13px 16px;border:1px solid #fecaca;background:#fff5f5;color:#7f1d1d;border-left:5px solid #dc2626;}}
.dev-alert.dev-warn{{border-color:#fde68a;background:#fffbeb;color:#78350f;border-left-color:#d97706;}}
.dev-head{{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:5px;font-size:13px;}}
.dev-body{{font-size:12px;line-height:1.6;}}
.badge-red{{display:inline-block;padding:2px 9px;border-radius:999px;background:#dc2626;color:#fff;font-size:11px;font-weight:800;}}
.card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:16px;}}
.panel-title{{font-weight:700;color:var(--navy);font-size:14px;margin-bottom:10px;border-bottom:2px solid var(--border);padding-bottom:6px;}}
body.theme-dark .panel-title{{color:var(--accent);}}
.chart-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:16px;}}
.chart-card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;}}
.chart-canvas{{width:100%;height:300px;}}
.rf-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:10px;}}
.rf-item{{border:1px solid var(--border);border-radius:8px;padding:10px 12px;}}
.rf-high{{border-left:4px solid #dc2626;background:var(--red-bg);color:var(--red-fg);}}
.rf-mid{{border-left:4px solid #d97706;background:var(--amber-bg);color:var(--amber-fg);}}
.rf-hist{{border-left:4px solid #64748b;background:#f1f5f9;color:#334155;}}
body.theme-dark .rf-hist{{background:#1e293b;color:#cbd5e1;}}
.rf-top{{display:flex;gap:8px;align-items:center;margin-bottom:4px;}} .rf-fact{{font-size:12.5px;font-weight:600;}} .rf-act{{font-size:12px;margin-top:3px;opacity:.9;}}
.kv-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:8px;}}
.kv{{border:1px solid var(--border);border-radius:6px;padding:8px 10px;}} .kv .k{{font-size:11px;color:var(--muted);}} .kv .v{{font-size:12.5px;font-weight:600;margin-top:2px;}}
.filter-bar{{display:flex;gap:12px;flex-wrap:wrap;align-items:end;margin-bottom:10px;}}
.fgroup{{display:flex;flex-direction:column;gap:4px;min-width:150px;}} .fgroup label{{font-size:11.5px;color:var(--muted);}}
select,input{{padding:6px 9px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--ink);font-size:12px;}}
table{{width:100%;border-collapse:collapse;font-size:12px;}} th{{background:var(--navy);color:#fff;text-align:left;padding:8px 10px;}}
td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11px;font-weight:600;}}
.tag-cur{{display:inline-block;padding:2px 8px;border-radius:999px;background:#fee2e2;color:#b91c1c;font-size:11px;font-weight:700;}}
.tag-warn{{display:inline-block;padding:2px 8px;border-radius:999px;background:#fef3c7;color:#92400e;font-size:11px;font-weight:700;}}
.tag-hist{{display:inline-block;padding:2px 8px;border-radius:999px;background:#e2e8f0;color:#475569;font-size:11px;font-weight:600;}}
@media print{{.actions,.filter-bar{{display:none !important;}}}}
</style>
</head>
<body>
<header class="topbar">
  <div>
    <h1>{_esc(model.get('subject_name'))} · 投并购尽调风险与核验档案 {gate_pill}</h1>
    <div class="sub">建议动作：{_esc(model.get('verdict_recommendation'))} ｜ 确认状态：{_esc(model.get('confirm_reason'))} ｜ DDRL 进度：<span id="progStat">0/{len(ddrl_items)} 已处理</span></div>
  </div>
  <div class="actions">
    <button class="btn" id="btnTheme" type="button">切换暗夜/晴空</button>
    <button class="btn" id="btnCsv" type="button">导出 DDRL 清单 CSV</button>
    <button class="btn" onclick="window.print()" type="button">打印 / 存PDF</button>
  </div>
</header>
<main class="wrap">
  <div class="notice"><strong>合规与边界声明：</strong>{_esc(model.get('banner_note'))} {_esc(model.get('methodology_note'))}</div>
  {dev_html}
  {charts_html}
  <section class="card"><div class="panel-title">重点风险与核查事项</div><div class="rf-grid">{rf_html}</div></section>
  {enf_section_html}
  {forensic_section_html}
  <section class="card"><div class="panel-title">工商登记与公司治理</div><div class="kv-grid">{id_cards}</div></section>
  <section class="card">
    <div class="panel-title">尽调资料与现场核验清单（DDRL · <span id="tblCnt">{len(ddrl_items)}</span> 项）</div>
    <div class="filter-bar">
      <div class="fgroup"><label>核查维度</label><select id="fDom"><option value="">全部维度</option>{"".join(f"<option value='{_esc(d)}'>{_esc(d)}</option>" for d in domains)}</select></div>
      <div class="fgroup"><label>优先级</label><select id="fPri"><option value="">全部优先级</option>{"".join(f"<option value='{_esc(p)}'>{_esc(p)}</option>" for p in priorities)}</select></div>
      <div class="fgroup" style="flex:1;"><label>关键词搜索</label><input id="fKw" type="text" placeholder="搜索事项、线索、核验动作..."></div>
    </div>
    <div style="overflow-x:auto;">
      <table>
        <thead><tr><th>编号</th><th>维度</th><th>核验事项</th><th>公开线索</th><th>优先级</th><th>核验动作</th><th>人工状态</th></tr></thead>
        <tbody id="ddrlBody">{init_ddrl}</tbody>
      </table>
    </div>
  </section>
</main>
<script>
const DD_DATA = {model_json};
(function(){{
  const state = {{}}; DD_DATA.ddrl.forEach(x=>{{state[x.id]=x.status||'待核验';}});
  const fDom=document.getElementById('fDom'), fPri=document.getElementById('fPri'), fKw=document.getElementById('fKw'), tbody=document.getElementById('ddrlBody');
  function esc(s){{return String(s??'').replace(/[&<>"]/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[c]));}}
  function refreshProg(){{
    const vals=Object.values(state);
    const done=vals.filter(v=>v!=='待核验').length;
    document.getElementById('progStat').textContent=done+'/'+vals.length+' 已处理';
  }}
  function render(){{
    const dom=fDom.value, pri=fPri.value, kw=fKw.value.trim().toLowerCase();
    const rows=DD_DATA.ddrl.filter(x=>{{
      if(dom && x.domain!==dom) return false;
      if(pri && x.priority!==pri) return false;
      if(kw && !(x.item+' '+x.clue+' '+x.action).toLowerCase().includes(kw)) return false;
      return true;
    }});
    document.getElementById('tblCnt').textContent=rows.length;
    if(!rows.length){{
      tbody.innerHTML='<tr><td colspan="7" style="color:#64748b;">当前筛选条件下无匹配 DDRL 条目。</td></tr>';
      return;
    }}
    tbody.innerHTML=rows.map(x=>{{
      const st=state[x.id]||'待核验';
      return '<tr><td><strong>'+esc(x.id)+'</strong></td><td><span class="badge">'+esc(x.domain)+'</span></td><td>'+esc(x.item)+'</td><td>'+esc(x.clue)+'</td><td><strong>'+esc(x.priority)+'</strong></td><td>'+esc(x.action)+'</td><td><select class="ddrl-st" data-id="'+esc(x.id)+'">'+['待核验','核验通过','发现异常','不适用'].map(o=>'<option value="'+o+'"'+(st===o?' selected':'')+'>'+o+'</option>').join('')+'</select></td></tr>';
    }}).join('');
    tbody.querySelectorAll('.ddrl-st').forEach(sel=>sel.addEventListener('change',e=>{{state[e.target.dataset.id]=e.target.value;refreshProg();}}));
  }}
  fDom.addEventListener('input',render); fPri.addEventListener('input',render); fKw.addEventListener('input',render);
  tbody.querySelectorAll('.ddrl-st').forEach(sel=>sel.addEventListener('change',e=>{{state[e.target.dataset.id]=e.target.value;refreshProg();}}));
  refreshProg();
  document.getElementById('btnTheme').onclick=()=>document.body.classList.toggle('theme-dark');
  document.getElementById('btnCsv').onclick=()=>{{
    const head=['编号','维度','核验事项','公开线索','优先级','核验动作','人工状态'];
    const lines=[head.join(',')].concat(DD_DATA.ddrl.map(x=>[x.id,x.domain,x.item,x.clue,x.priority,x.action,state[x.id]||x.status].map(v=>'"'+String(v??'').replace(/"/g,'""')+'"').join(',')));
    const blob=new Blob(['\\uFEFF'+lines.join('\\n')],{{type:'text/csv;charset=utf-8;'}});
    const a=document.createElement('a'); a.href=URL.createObjectURL(blob); a.download=(DD_DATA.subject||'尽调标的')+'_DDRL核验清单.csv'; a.click();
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
