#!/usr/bin/env python3
"""Offline interactive Due-Diligence Evidence Archive & DDRL Workbench HTML generator."""
from __future__ import annotations

import html
import json
import pathlib
from typing import Any, Dict, List, Mapping

from dd_memo_model import build_dd_dossier_model
from dd_forensics import build_dd_forensics
from static_charts import embed_static_charts
from v2_visual_kit import sanitize_scope_copy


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


def render_dd_archive_html(payload: Mapping[str, Any]) -> str:
    """Render standalone offline HTML due-diligence risk & evidence archive (zero external CDNs)."""
    core = payload.get("core_analysis") or {}
    model = core.get("dd_dossier") or build_dd_dossier_model(
        payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
    )
    forensics = core.get("dd_forensics") or build_dd_forensics(
        model, report=payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
    )
    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""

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
            sh_pairs.append((snm[:14] + ("…" if len(snm) > 14 else ""), round(pct, 2)))

    ddrl_items = list(model.get("ddrl_items") or [])
    ddrl_dom_counts: Dict[str, int] = {}
    for x in ddrl_items:
        dom = str(x.get("domain") or "其他").strip()
        ddrl_dom_counts[dom] = ddrl_dom_counts.get(dom, 0) + 1

    chart_blocks: List[str] = []
    if lit_pairs:
        chart_blocks.append(
            _chart_block(
                "7 类司法维度独立计次（严格分列，不作总数合并）",
                "bar",
                {"type": "bar", "orient": "h", "names": [p[0] for p in lit_pairs][::-1], "values": [p[1] for p in lit_pairs][::-1]},
            )
        )
    if dim_pairs:
        chart_blocks.append(
            _chart_block(
                "合规、经营异常与抵质押分项观察记录数",
                "bar",
                {"type": "bar", "orient": "v", "names": [p[0] for p in dim_pairs], "values": [p[1] for p in dim_pairs]},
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

    rf_html = "".join(
        f'<div class="rf-item {"rf-high" if ("红旗" in str(r.get("severity")) or "阻断" in str(r.get("severity"))) else "rf-mid"}">'
        f'<div class="rf-top"><span class="badge">{_esc(r.get("severity"))}</span><strong>{_esc(r.get("dimension"))}</strong></div>'
        f'<div class="rf-fact">{_esc(r.get("fact"))}</div>'
        f'<div class="rf-act">建议动作：{_esc(r.get("action"))}</div></div>'
        for r in (model.get("red_flags") or [])
    ) or '<div class="empty-tip">当前未见高优先级公开红旗线索，仍须完成下方 DDRL 核验清单。</div>'

    id_cards = "".join(
        f'<div class="kv"><div class="k">{_esc(k)}</div><div class="v">{_esc(v)}</div></div>'
        for k, v in (model.get("identity") or {}).items()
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
        f'<td><strong>{_esc(c.get("title"))}</strong></td><td>{_esc(c.get("dimension_a"))} vs {_esc(c.get("dimension_b"))}</td>'
        f'<td>{_esc(c.get("disposition"))}</td></tr>'
        for c in (forensics.get("contradictions") or [])
    ) or '<tr><td colspan="5" style="color:#64748b;">当前未检出跨维矛盾冲突条目。</td></tr>'
    if deep_on:
        sub_rows_html = "".join(
            f'<tr><td><strong>{_esc(s.get("name"))}</strong></td><td>{_esc(s.get("ratio"))}</td><td>{_esc(s.get("status"))}</td>'
            f'<td>{_esc(s.get("risk_score"))}</td><td><span class="badge">{_esc(s.get("severity"))}</span></td><td>{_esc(s.get("risk_flags"))}</td></tr>'
            for s in (forensics.get("subsidiary_contagion") or [])
        ) or '<tr><td colspan="6" style="color:#64748b;">已穿透子公司范围内暂未检出司法红线暴露。</td></tr>'
        rc_rows_html = "".join(
            f'<tr><td><strong>{_esc(r.get("counterparty"))}</strong></td><td>{_esc(r.get("source_role"))}</td>'
            f'<td><span class="badge">{_esc(r.get("relation_type"))}</span></td><td>{_esc(r.get("evidence_chain"))}</td><td>{_esc(r.get("action"))}</td></tr>'
            for r in (forensics.get("related_counterparties") or [])
        ) or '<tr><td colspan="5" style="color:#64748b;">在已探测的标讯及上下游对手方中，暂未发现隐性股权或高管交叉。</td></tr>'
        l4_kv_html = (
            f'<div class="kv"><div class="k">子公司深度穿透</div><div class="v">已探 {fkpis.get("probed_subsidiaries", 0)} 家｜传导预警 {fkpis.get("contagion_alerts", 0)} 家</div></div>'
            f'<div class="kv"><div class="k">对手方隐性关联</div><div class="v">{fkpis.get("related_counterparties", 0)} 家</div></div>'
            f'<div class="kv"><div class="k">标讯/上下游生态样本</div><div class="v">标讯 {ch_snap.get("bidding_count", 0)} / 客户 {ch_snap.get("customer_samples", 0)} / 供应商 {ch_snap.get("supplier_samples", 0)}</div></div>'
        )
        l4_tables_html = (
            f'<div style="overflow-x:auto;margin-bottom:12px;"><table><thead><tr><th>被投子公司</th><th>比例</th><th>状态</th><th>风险分</th><th>关注级</th><th>司法/执行暴露明细</th></tr></thead><tbody>{sub_rows_html}</tbody></table></div>'
            f'<div style="overflow-x:auto;"><table><thead><tr><th>对手方/客户/供应商</th><th>发现渠道</th><th>识别类型</th><th>交叉证据链</th><th>核验动作</th></tr></thead><tbody>{rc_rows_html}</tbody></table></div>'
        )
    else:
        l4_kv_html = ""
        l4_tables_html = ""
    f_title = (
        "深度尽调穿透：跨维矛盾核销（Red Flag / CP）· 子公司传导 · 对手方关联"
        if deep_on
        else "深度尽调核验：跨维矛盾核销（Red Flag / CP）"
    )
    forensic_section_html = f"""
  <section class="card">
    <div class="panel-title">{f_title}</div>
    <div class="kv-grid" style="margin-bottom:12px;">
      <div class="kv"><div class="k">跨维矛盾总计</div><div class="v">{fkpis.get('contradiction_count', 0)} 项（Red Flag {fkpis.get('red_flags', 0)} / CP {fkpis.get('cp_conditions', 0)} / 监控 {fkpis.get('post_closing_items', 0)}）</div></div>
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
        f'<td>{_esc(x.get("clue"))}</td>'
        f'<td><strong>{_esc(x.get("priority"))}</strong></td>'
        f'<td>{_esc(x.get("action"))}</td>'
        f'<td><select class="ddrl-st" data-id="{_esc(x.get("id"))}">'
        '<option value="待核验">待核验</option><option value="核验通过">核验通过</option>'
        '<option value="发现异常">发现异常</option><option value="不适用">不适用</option></select></td></tr>'
        for x in ddrl_items
    )

    model_json = json.dumps({"subject": model.get("subject_name"), "ddrl": ddrl_items}, ensure_ascii=False).replace("</", "<\\/")

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(model.get('subject_name'))} · 尽调风险核验档案</title>
<style>
:root{{--bg:#f4f7fb;--card:#fff;--ink:#0f172a;--muted:#475569;--navy:#0b3768;--accent:#0284c7;--border:#dbe3ef;--red-bg:#fee2e2;--red-fg:#991b1b;--amber-bg:#fef3c7;--amber-fg:#92400e;--badge:#e8f1fa;--badge-fg:#0b3768;}}
body.theme-dark{{--bg:#0b1220;--card:#111a2e;--ink:#e2e8f0;--muted:#94a3b8;--navy:#1e3a5f;--accent:#38bdf8;--border:#24324d;--red-bg:#3b1820;--red-fg:#fca5a5;--amber-bg:#3b2d12;--amber-fg:#fcd34d;--badge:#1b2c48;--badge-fg:#93c5fd;}}
*{{box-sizing:border-box;}}body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;line-height:1.55;}}
.topbar{{background:var(--navy);color:#fff;padding:18px 28px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;}}
.topbar h1{{margin:0;font-size:20px;}} .topbar .sub{{font-size:12px;opacity:.85;margin-top:4px;}}
.actions{{display:flex;gap:8px;flex-wrap:wrap;}}
.btn{{border:1px solid rgba(255,255,255,.3);background:rgba(255,255,255,.12);color:#fff;padding:6px 12px;border-radius:6px;cursor:pointer;font-size:12px;}}
.wrap{{max-width:1280px;margin:0 auto;padding:20px;display:flex;flex-direction:column;gap:16px;}}
.notice{{background:var(--amber-bg);color:var(--amber-fg);border-left:4px solid #d97706;padding:10px 14px;border-radius:8px;font-size:12.5px;}}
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
.rf-top{{display:flex;gap:8px;align-items:center;margin-bottom:4px;}} .rf-fact{{font-size:12.5px;font-weight:600;}} .rf-act{{font-size:12px;margin-top:3px;opacity:.9;}}
.kv-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:8px;}}
.kv{{border:1px solid var(--border);border-radius:6px;padding:8px 10px;}} .kv .k{{font-size:11px;color:var(--muted);}} .kv .v{{font-size:12.5px;font-weight:600;margin-top:2px;}}
.filter-bar{{display:flex;gap:12px;flex-wrap:wrap;align-items:end;margin-bottom:10px;}}
.fgroup{{display:flex;flex-direction:column;gap:4px;min-width:150px;}} .fgroup label{{font-size:11.5px;color:var(--muted);}}
select,input{{padding:6px 9px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--ink);font-size:12px;}}
table{{width:100%;border-collapse:collapse;font-size:12px;}} th{{background:var(--navy);color:#fff;text-align:left;padding:8px 10px;}}
td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11px;font-weight:600;}}
@media print{{.actions,.filter-bar{{display:none !important;}}}}
</style>
</head>
<body>
<header class="topbar">
  <div>
    <h1>{_esc(model.get('subject_name'))} · 投并购尽调风险与核验档案</h1>
    <div class="sub">定性：{_esc(model.get('verdict_level'))} ｜ 确认状态：{_esc(model.get('confirm_reason'))} ｜ DDRL 进度：<span id="progStat">0/{len(ddrl_items)} 已处理</span></div>
  </div>
  <div class="actions">
    <button class="btn" id="btnTheme" type="button">切换暗夜/晴空</button>
    <button class="btn" id="btnCsv" type="button">导出 DDRL 清单 CSV</button>
    <button class="btn" onclick="window.print()" type="button">打印 / 存PDF</button>
  </div>
</header>
<main class="wrap">
  <div class="notice"><strong>合规与边界声明：</strong>{_esc(model.get('banner_note'))} {_esc(model.get('methodology_note'))}</div>
  {charts_html}
  <section class="card"><div class="panel-title">红旗风险与核心核查提示</div><div class="rf-grid">{rf_html}</div></section>
  {forensic_section_html}
  <section class="card"><div class="panel-title">工商身份核验快照</div><div class="kv-grid">{id_cards}</div></section>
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
    try{{var spec=JSON.parse(el.getAttribute('data-spec')||'{{}}');var opt=handaasChartOption(spec);if(!opt)return;var ch=echarts.init(el,null,{{renderer:'svg'}});ch.setOption(opt);frame.setAttribute('data-chart-state','interactive');var st=frame.querySelector('.chart-status');if(st)st.textContent='交互视图已就绪';}}catch(e){{}}
  }});
}})();
</script>
</body>
</html>"""
    return embed_static_charts(html_doc, vendor_path)
