#!/usr/bin/env python3
"""V3 Step 2 — Compile data.json (+ optional ai_insights.json) into final V3 deliverables.

Final V3 deliverables for ALL scenarios (`standard` and `ma_compare`) of `due-diligence-skill`:
  1. Editable Institutional Word Report (`.docx`) with dark-navy cover, colored one-sentence
     `数据洞察`, 2x Retina embedded charts (rasterized from in-memory SVG), clean tables, and
     bottom appendices (`口径与边界` + `指标口径与专业术语注释` only).
  2. Clean structured `data.json`.

Retired formats (`.html`, `.xlsx`, `.md`, `.pdf`, `.pptx`) are never emitted and any stale
retired files in `output_dir` are purged on compile. CLI `--pdf` is accepted as a harmless no-op
for caller compatibility. Automatically executes `verify_gate.py` at completion.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import pathlib
import re
import sys
from typing import Any, Dict, List, Mapping, Optional

from common import json_dumps, print_json
from dd_scenarios import get_scenario_meta, normalize_ma_bidding_payload, resolve_scenario_mode
from deliver_dd_scenarios import (
    build_ma_compare_docx,
    render_ma_compare_html,
)
from v2_visual_kit import sanitize_scope_copy
from verify_gate import verify_directory

_RETIRED_SUFFIXES = (".html", ".htm", ".xlsx", ".md", ".pdf", ".pptx")

_LEGACY_DD_COPY = {
    "【P0红线｜高置信(多维交叉核验)】": "【优先核查】",
    "[P0红线]": "[优先核查]",
    "核心子公司风险传导穿透": "重点子公司风险及对母公司的影响",
    "启动一票否决评估；未全部履行撤销前暂缓交割放款": "核实义务是否已全部履行、相关限制是否已撤销。在取得证明前，建议暂缓放款和交割",
    "列为交割先决条件（CP）要求标的方提供该案执行完毕/和解撤销证明，不构成一票否决": "建议将提供执行完毕或和解撤销证明列为交割先决条件。该案本身不足以否决交易",
    "；不作为低风险背书）": "）",
    "定向核销，非一票否决项": "逐项核实，暂不据此否决交易",
    "（存在司法暴露，需人工核验；不作低风险背书）；不作为低风险背书": "，另有司法记录需要核实",
    "（存在司法暴露，需人工核验；不作低风险背书）": "，另有司法记录需要核实",
    "暂缓交割 / 启动一票否决与专项红旗核销": "暂缓放款和交割，核实重大风险及处置进展",
    "附条件推进（定向 CP 核销近12月新增事项）": "核实近12个月新增事项，并列入交割先决条件",
    "启动律所/会计师专项红旗核销，在未取得完税、结案与解押证明前暂缓交割放款": "请律师和会计师复核完税、结案和解除抵押证明，取得相关证明前暂缓放款和交割",
    "列为交易重大红旗与一票否决核查项：未取得全部清偿结案、撤销限高及完税证明前暂缓交割放款": "取得清偿结案、撤销限高及完税证明前，建议暂缓放款和交割",
    "当前存续与近12月硬红旗汇总": "重大风险事项（当前存续及近12个月）",
    "最高优先级尽调红旗": "需优先核查的重大风险",
    "高优先级尽调红旗": "需优先核查的重大风险",
    "高优先级红旗": "重大风险",
    "绿灯 / 黄灯 / 红灯": "可推进尽调 / 补充核验 / 暂缓交易",
    "红灯一票否决": "暂缓交易",
    "黄灯附条件尽调": "补充核验后推进",
    "绿灯通过": "可推进尽调",
    "红灯阻断标的": "建议暂缓交易的标的",
    "黄灯附条件标的": "需补充核验的标的",
    "绿灯通过标的": "可推进尽调的标的",
    "红黄绿灯准入初筛": "交易推进条件初筛",
    "投并购红黄绿灯分层初筛": "并购候选标的推进建议",
    "准入闸口结论": "交易推进建议",
    "双轨风险准入闸口": "交易推进建议",
    "尽调准入闸口": "交易推进建议",
    "双轨准入闸口": "交易推进建议",
    "·准入闸口": "的交易推进建议",
    "（一票否决硬红线）": "",
    "硬红线触发一票否决核查": "重大风险",
    "暂缓交割 / 启动一票否决与专项风险核销": "暂缓放款和交割，核实重大风险及处置进展",
    "跨维矛盾核销": "交易记录差异核查",
    "司法暴露达到人工核验门禁，不予综合评级；需按案由、时间、标的金额和主体相关性复核。": "司法记录需按案由、时间、标的金额及主体关联逐项核验，暂缓综合评级。",
    "存在扩张活动线索，但司法暴露触发人工核验门禁，不能解释为稳健扩张或风险可控。": "已发现业务扩张线索。评估经营稳定性前，需核验相关司法记录。",
    "司法暴露触发人工核验门禁；展示数量不代表案件去重后数量，需核验日期、案号、案由、标的和主体关联。": "本节按记录计数。需核验日期、案号、案由、标的金额及主体关联，并识别同一案件的多条记录。",
    "避免历史陈案误杀当前清洁主体": "按日期及移出状态区分历史记录与当前风险",
    "候选池分化清晰：": "",
    "（当前清洁，仅存历史陈案）": "（仅有历史被执行记录）",
    "（须定向 CP 核销近12月新增事项）": "（需核实近12个月新增事项）",
    "（须定向 CP 核销）": "（需核实交割先决条件）",
    "（当前清洁）": "",
    "剔除历史陈案误杀 · 捕获近12月局部背离": "模型评分与近12个月被执行记录对照",
    "未误杀降级": "按历史记录列示",
    "当前清洁·仅存历史": "仅有历史记录",
    "研发专利护城河": "研发与专利",
    "双轨风控洁净度": "司法及信用风险评分",
    "风控洁净优先推荐关注": "建议优先考虑",
    "研发与招采护城河": "专利与中标情况",
    "Red Flag": "重大风险",
    "P3 正常清洁": "P3 未发现相关记录",
    "P2 历史残留": "P2 仅有历史记录",
    "P1 近期预警": "P1 需补充核验",
    "P0 高危传导": "P0 需优先核查",
    "P0 高危": "需优先核查",
    "P0 限高/高频执行传导": "限高或多次被执行事项，需优先核查",
    "暂无司法红线命中": "已核查的公开司法记录中未发现相关事项",
}
_LEGACY_DD_DISPLAY_KEYS = {
    "关键记录",
    "abstract", "action", "attention_points", "attention_text", "body", "clue", "conclusion",
    "contagion_tier", "detail", "dimension", "disposition", "evidence", "executive_summary", "fact",
    "feature", "gate_label", "headline", "hint", "interpretation", "label", "layer",
    "level", "limit", "match_type", "methodology", "methodology_note", "recommendation", "sentence", "severity",
    "status", "summary", "summary_line", "summary_verdict", "tag", "title", "topic", "value", "verdict",
    "verdict_level", "verdict_recommendation",
}


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", str(name or "").strip()).strip("_")
    return (cleaned or "企业分析")[:40]


def _purge_retired_files(out_dir: pathlib.Path) -> None:
    for item in out_dir.iterdir():
        if item.is_file() and item.suffix.lower() in _RETIRED_SUFFIXES:
            item.unlink()


def _merge_ai_insights(payload: Dict[str, Any], insights: Mapping[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(payload)
    if isinstance(insights.get("data_insights"), list) and insights.get("data_insights"):
        out["data_insights"] = list(insights["data_insights"])
        out["data_insights_source"] = "ai_override"
    ds = out.setdefault("data_source", {})
    exec_hl = insights.get("executive_highlights")
    if isinstance(exec_hl, list) and exec_hl:
        out["executive_highlights"] = [dict(c) for c in exec_hl if isinstance(c, Mapping) and c.get("body")][:4]
    if isinstance(insights.get("executive_summary"), list) and insights["executive_summary"]:
        out["executive_summary"] = [str(x) for x in insights["executive_summary"] if str(x).strip()]
    if isinstance(insights.get("insights"), list) and insights["insights"]:
        out["insights"] = [dict(x) for x in insights["insights"] if isinstance(x, Mapping)]
    if insights.get("summary"):
        out["summary"] = str(insights["summary"])
    ds["ai_insights_applied"] = True
    ds["ai_insights_at"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    return out


def _scrub_user_copy(obj: Any, *, key: str = "") -> Any:
    if key in (
        "mcp_server", "mcp_servers", "server", "server_name", "server_dir",
        "tool", "tools", "analysis_mode", "keywordType", "schema_version",
        "report_type", "domain", "kind", "path", "url", "scenario_mode",
        "subject", "raw", "raw_records", "raw_calls",
    ):
        return obj
    if key == "products" and isinstance(obj, list):
        return [_scrub_user_copy(x) for x in obj]
    if isinstance(obj, str):
        if key in _LEGACY_DD_DISPLAY_KEYS:
            for old, new in _LEGACY_DD_COPY.items():
                obj = obj.replace(old, new)
        return sanitize_scope_copy(obj)
    if isinstance(obj, list):
        return [_scrub_user_copy(x, key=key) for x in obj]
    if isinstance(obj, dict):
        return {k: _scrub_user_copy(v, key=str(k)) for k, v in obj.items()}
    return obj


def _clean_v2_bundle(payload: Mapping[str, Any]) -> Dict[str, Any]:
    out = _scrub_user_copy(copy.deepcopy(dict(payload)))
    out["schema_version"] = "v2"
    ds = out.setdefault("data_source", {})
    ds.pop("semantic_review", None)
    core = out.get("core_analysis") if isinstance(out.get("core_analysis"), dict) else {}
    en = ds.get("enabled_modules") if isinstance(ds.get("enabled_modules"), Mapping) else {}
    df = core.get("dd_forensics") if isinstance(core.get("dd_forensics"), dict) else None
    deep_on = bool(
        en.get("deep_probe_enabled")
        if "deep_probe_enabled" in en
        else (df.get("deep_probe_enabled", True) if df is not None else True)
    )
    if not deep_on:
        if df is not None:
            df["deep_probe_enabled"] = False
            df["subsidiary_contagion"] = []
            df["related_counterparties"] = []
            df["channel_snapshot"] = {}
            df["probe_errors"] = []
            df["methodology"] = "严格区分当前存续/近12个月新增风险与12个月前历史记录，结合评分与实际记录核验，聚焦目标主体工商、股权、司法与合规核查。"
            if isinstance(df.get("contradictions"), list):
                df["contradictions"] = [
                    c for c in df["contradictions"]
                    if not (isinstance(c, Mapping) and str(c.get("rule_id") or "") in ("DD-R06", "DD-R07"))
                ]
            if isinstance(df.get("summary_kpis"), dict):
                df["summary_kpis"]["probed_subsidiaries"] = 0
                df["summary_kpis"]["contagion_alerts"] = 0
                df["summary_kpis"]["p0_subsidiaries"] = 0
                df["summary_kpis"]["related_counterparties"] = 0
            if isinstance(df.get("synthesized_conclusions"), list):
                df["synthesized_conclusions"] = [
                    c for c in df["synthesized_conclusions"]
                    if not any(kw in str(c) for kw in ("子公司风险传导", "重点子公司风险", "隐性关联客商", "隐性关联对手方", "对手方隐性关联"))
                ]
        dos = core.get("dd_dossier") if isinstance(core.get("dd_dossier"), dict) else None
        if dos is not None and isinstance(dos.get("ddrl_items"), list):
            for item in dos["ddrl_items"]:
                if isinstance(item, dict) and any(k in str(item.get("domain") or "") + str(item.get("item") or "") for k in ("子公司", "关联方风险隔离")):
                    item["domain"] = "对外投资核查"
                    item["item"] = "注销被投企业清理及母公司对外担保核查"
                    item["clue"] = re.sub(r"[；;]\s*穿透\s*P0\s*高危子公司\s*\d+\s*家", "", str(item.get("clue") or ""))
                    item["action"] = "核实注销被投企业税务/债务清零及母公司对外连带担保敞口"
        if isinstance(out.get("executive_summary"), list):
            out["executive_summary"] = [
                x for x in out["executive_summary"]
                if not any(kw in str(x) for kw in ("子公司风险传导", "重点子公司风险", "隐性关联客商", "隐性关联对手方", "对手方隐性关联"))
            ]
        if isinstance(out.get("insights"), list):
            out["insights"] = [
                x for x in out["insights"]
                if not any(kw in str(x) for kw in ("子公司风险传导", "重点子公司风险", "隐性关联客商", "隐性关联对手方", "对手方隐性关联"))
            ]
    for k in ("abstract", "summary"):
        if out.get(k):
            out[k] = sanitize_scope_copy(out[k])
    if isinstance(out.get("executive_summary"), list):
        out["executive_summary"] = [sanitize_scope_copy(x) for x in out["executive_summary"]]
    if isinstance(out.get("caliber"), dict) and out["caliber"].get("limit"):
        out["caliber"]["limit"] = sanitize_scope_copy(out["caliber"]["limit"])
    return out


def compile_deliverables(
    payload: Mapping[str, Any],
    output_dir: pathlib.Path,
    *,
    ai_insights: Optional[Mapping[str, Any]] = None,
    emit_pdf: bool = False,
) -> Dict[str, Any]:
    _ = emit_pdf  # V3 compatibility no-op: never emit standalone PDF
    _ndg_dir = str(pathlib.Path(__file__).resolve().parent)
    if _ndg_dir not in sys.path:
        sys.path.insert(0, _ndg_dir)
    from no_data_guard import abort_if_no_data as _abort_if_no_data
    _abort_if_no_data(payload, domain_slug="due-diligence-skill", domain_label="投资与合规尽职调查")
    out_dir = pathlib.Path(output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    _purge_retired_files(out_dir)

    bundle = _clean_v2_bundle(payload)
    normalize_ma_bidding_payload(bundle)
    if isinstance(ai_insights, Mapping) and ai_insights:
        bundle = _merge_ai_insights(bundle, _scrub_user_copy(ai_insights))

    from report_evidence import enrich_report
    enrich_report(bundle, "due-diligence")

    from data_insights_engine import build_data_insights as _build_di
    bundle["data_insights"] = _build_di(bundle)

    scen_mode = resolve_scenario_mode(bundle)
    meta = get_scenario_meta(scen_mode)
    subj = bundle.get("subject") or {}
    safe_name = _safe_filename(str(subj.get("enterprise") or subj.get("keywords") or subj.get("matchKeyword") or subj.get("match_raw") or "企业分析"))

    deliverables: List[Dict[str, str]] = []
    if scen_mode == "ma_compare":
        docx_path = out_dir / f"{meta['docx_prefix']}_{safe_name}.docx"
        # Render HTML strictly in memory to extract pre-rendered ECharts SVGs for 2x Retina Word charts
        cockpit_html = render_ma_compare_html(bundle)
        build_ma_compare_docx(bundle, docx_path, cockpit_html=cockpit_html)
        deliverables = [
            {"kind": "docx", "title": f"{meta['docx_prefix']}（Word可编辑）", "path": str(docx_path)},
        ]
    else:
        import compose_fusion_report as _domain_entry
        raw_delivs = list(_domain_entry.generate_deliverables(bundle, out_dir) or [])
        deliverables = [
            d for d in raw_delivs
            if str(d.get("kind") or "") == "docx" or str(d.get("path") or "").lower().endswith(".docx")
        ]

    _purge_retired_files(out_dir)

    data_path = out_dir / "data.json"
    deliverables.append({"kind": "data_json", "title": "结构化分析数据包", "path": str(data_path)})
    bundle["deliverables"] = deliverables
    data_path.write_text(json_dumps(bundle, pretty=True), encoding="utf-8")

    from report_layout_flow import apply_institutional_docx_flow as _apply_docx_flow
    for _dx_p in out_dir.glob("*.docx"):
        if _dx_p.is_file() and not _dx_p.name.startswith("~$"):
            _apply_docx_flow(_dx_p, bundle)

    gate = verify_directory(out_dir)
    return {
        "ok": gate["ok"],
        "output_dir": str(out_dir),
        "scenario_mode": scen_mode,
        "ai_insights_applied": bool((bundle.get("data_source") or {}).get("ai_insights_applied")),
        "deliverables": deliverables,
        "verify_gate": gate,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="V3 Step 2: Compile data.json (+ optional ai_insights.json) into Word (.docx) + data.json deliverables.")
    parser.add_argument("--input", required=True, help="Input data.json path")
    parser.add_argument("--insights", help="Optional ai_insights.json from host AI agent")
    parser.add_argument("--output-dir", required=True, help="Output directory")
    parser.add_argument("--pdf", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    payload = json.loads(pathlib.Path(args.input).expanduser().resolve().read_text(encoding="utf-8"))
    ai_ins = json.loads(pathlib.Path(args.insights).expanduser().resolve().read_text(encoding="utf-8")) if args.insights else None
    res = compile_deliverables(payload, pathlib.Path(args.output_dir), ai_insights=ai_ins, emit_pdf=args.pdf)
    print_json(res)
    if not res["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
