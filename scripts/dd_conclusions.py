#!/usr/bin/env python3
"""Executive Conclusion Synthesis Engine for due-diligence-skill (Severity x Confidence ranked, sample-gated)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

_SEV_WEIGHT = {
    "P0红线": 100.0,
    "P0阻断": 100.0,
    "高关注": 86.0,
    "合规核查(控股/管理)": 82.0,
    "合规核查(集团关联)": 74.0,
    "合规核查": 74.0,
    "中关注": 66.0,
    "核心发现": 58.0,
    "样本观察": 48.0,
    "提示参考": 42.0,
}

_PROTECTED_PHRASES = (
    "未提供当事人角色",
    "未按事件去重",
    "跨产品数量不可相加",
    "不代表独立案件数",
    "负面舆情提示",
    "主体未确认",
    "未返回下游行业",
    "不作违法定性",
    "采购侧统计为空，不能据此宣称该企业存在采购需求",
)

_PROTECTED_FEATURES = (
    "司法记录核验",
    "关联投资与司法暴露",
    "扩张活动与司法暴露",
    "扩张活动交叉线索",
    "采购与中标角色区分",
    "负面舆情提示",
)

_GAP_PREFIXES = ("主体解析受阻", "数据缺口", "数据状态", "输入未唯一")

_HEDGE_ONLY_RE = re.compile(
    r"(仅描述|仅表示|仅为|仅说明|仅按|不能据此|不代表|不等同|不直接|不作|不推断|不足以)"
)
_ACTION_RE = re.compile(r"(建议|优先|应当|核查|核验|跟进|重点|立即|纳入|锁定|预警|排查|切入|拓展)")


def _s(v: Any, default: str = "-") -> str:
    if v in (None, "", [], {}):
        return default
    return " ".join(str(v).split()) or default


def _num(v: Any) -> Optional[float]:
    if v in (None, "", "-", "—") or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"-?\d+(?:\.\d+)?", str(v).replace(",", ""))
    return float(m.group(0)) if m else None


def _is_blocked_or_empty(report: Mapping[str, Any]) -> bool:
    subj = report.get("subject") or {}
    ds = report.get("data_source") or {}
    qr = ds.get("quality_report") or {}
    if subj.get("blocked_reason") or subj.get("requires_confirmation") or ds.get("blocked_reason"):
        return True
    if subj.get("resolved") is False:
        return True
    if "populated_sections" in qr and int(qr.get("populated_sections") or 0) == 0:
        return True
    return False


def _pagination_gate(report: Mapping[str, Any]) -> Dict[str, Any]:
    """Compute sample-size gate and truncation status from pagination + data_hygiene."""
    ds = report.get("data_source") or {}
    pag = ds.get("pagination") or {}
    hyg = ds.get("data_hygiene") or {}
    truncated: List[Tuple[str, int, int]] = []
    max_total = 0
    total_fetched = 0
    items = pag.items() if isinstance(pag, Mapping) else []
    for lbl, info in items:
        if not isinstance(info, Mapping):
            continue
        f = int(info.get("fetched") or info.get("count") or 0)
        t = int(info.get("total") or 0)
        total_fetched += f
        max_total = max(max_total, t)
        if t > f and f > 0:
            truncated.append((str(lbl), f, t))
    clean_n = int(hyg.get("clean_records") or hyg.get("clean_rows") or hyg.get("raw_records") or hyg.get("raw_total") or total_fetched or 0)
    small_truncated = any(f < 30 and t > f for _, f, t in truncated)
    return {
        "clean_n": clean_n,
        "max_total": max_total,
        "truncated": truncated,
        "small_truncated": small_truncated,
    }


def _detail_conf(sample_n: int, gate: Mapping[str, Any], *, is_stats: bool = False, is_l4: bool = False) -> Tuple[str, float]:
    if is_l4:
        return "高置信(多维交叉核验)", 1.0
    if is_stats:
        return "高置信(全量统计)", 0.95
    trunc = gate.get("truncated") or []
    if sample_n >= 30:
        return f"中置信(样本{sample_n}条)", 0.85
    if trunc and sample_n > 0:
        lbl, f, t = trunc[0]
        return f"样本观察({f}/{t}条，可扩样复核)", 0.68
    if sample_n > 0:
        return f"样本观察(样本{sample_n}条)", 0.72
    return "线索观察(待补采)", 0.60


def _mk(
    severity: str,
    confidence: str,
    conf_score: float,
    layer: str,
    headline: str,
    evidence: str,
    action: str,
) -> Dict[str, Any]:
    sev = severity.strip() or "核心发现"
    w = _SEV_WEIGHT.get(sev, 52.0) * max(0.5, min(1.0, conf_score))
    act = action.strip().rstrip("。")
    if not act.startswith("建议"):
        act = "建议" + act
    hl = headline.strip().rstrip("。")
    ev = evidence.strip().rstrip("。")
    return {
        "severity": sev,
        "confidence": confidence,
        "score": round(w, 1),
        "layer": layer,
        "headline": hl,
        "evidence": ev,
        "action": act + "。",
        "summary_line": f"【{sev}｜{confidence}】{hl}；{act}。",
    }


def _apply_conclusions(
    report: Dict[str, Any],
    forensics_key: str,
    findings: List[Dict[str, Any]],
    *,
    consolidated_limit_note: str = "",
) -> Dict[str, Any]:
    if not findings:
        return report

    # Deduplicate by headline prefix and rank by severity * confidence
    seen: set[str] = set()
    uniq: List[Dict[str, Any]] = []
    for item in sorted(findings, key=lambda x: (-float(x.get("score") or 0), x.get("headline", ""))):
        key = re.sub(r"\s+", "", item.get("headline", ""))[:26]
        if not key or key in seen:
            continue
        seen.add(key)
        uniq.append(item)

    top = uniq[:6]
    for idx, item in enumerate(top, 1):
        item["rank"] = idx

    # Store structured conclusions under forensics (never affects quality_report section count)
    core = report.setdefault("core_analysis", {})
    fobj = core.get(forensics_key)
    if isinstance(fobj, dict):
        fobj["synthesized_conclusions"] = top
    else:
        report["synthesized_conclusions"] = top

    # 1. Wire executive_summary: preserve leading gap lines, then Top 5 ranked conclusions
    existing_exec = list(report.get("executive_summary") or [])
    gap_lines = [str(x) for x in existing_exec if any(str(x).startswith(p) for p in _GAP_PREFIXES)]
    new_exec = gap_lines + [c["summary_line"] for c in top[:5]]
    report["executive_summary"] = list(dict.fromkeys(new_exec))

    # 2. Wire insights: prepend actionable forensic insights + retain protected compliance insights
    old_insights = [x for x in (report.get("insights") or []) if isinstance(x, Mapping)]
    protected: List[Dict[str, Any]] = []
    other_informative: List[Dict[str, Any]] = []
    for ins in old_insights:
        feat = str(ins.get("feature") or "")
        blob = f"{feat} {ins.get('evidence', '')} {ins.get('interpretation', '')}"
        if feat in _PROTECTED_FEATURES or any(p in blob for p in _PROTECTED_PHRASES):
            protected.append(dict(ins))
        elif _ACTION_RE.search(str(ins.get("interpretation") or "")) and not _HEDGE_ONLY_RE.search(str(ins.get("interpretation") or "")):
            other_informative.append(dict(ins))

    synth_insights: List[Dict[str, Any]] = [
        {
            "feature": f"[{c['severity']}] {c['layer']}",
            "evidence": f"{c['evidence']}（{c['confidence']}）。",
            "interpretation": f"{c['headline']}；{c['action']}",
        }
        for c in top[:5]
    ]
    report["insights"] = synth_insights + protected + other_informative[:2]

    # 3. Consolidate boundary disclaimer once in caliber.limit
    caliber = report.get("caliber")
    if isinstance(caliber, dict):
        gate = _pagination_gate(report)
        extra_bits: List[str] = []
        if consolidated_limit_note and consolidated_limit_note not in str(caliber.get("limit") or ""):
            extra_bits.append(consolidated_limit_note)
        if gate["small_truncated"]:
            lbl, f, t = gate["truncated"][0]
            gate_txt = f"采样边界提示：{lbl}当前仅采集 {f}/{t} 条，明细级规律标注为「样本观察」，如需全量统计可扩大记录采集范围复核。"
            if "采样边界提示" not in str(caliber.get("limit") or ""):
                extra_bits.append(gate_txt)
        if extra_bits:
            caliber["limit"] = (str(caliber.get("limit") or "").rstrip("；。") + "；" + "；".join(extra_bits)).lstrip("；")

    return report


def _extract_findings(report: Mapping[str, Any]) -> List[Dict[str, Any]]:
    core = report.get("core_analysis") or {}
    f = core.get("dd_forensics") or {}
    dos = core.get("dd_dossier") or {}
    dual = report.get("risk_dual_track") or dos.get("risk_dual_track") or {}
    gate_dec = f.get("gate_decision") or dos.get("gate_decision") or {}
    dev = f.get("score_reality_deviation") or gate_dec.get("score_reality_deviation") or {}
    gate = _pagination_gate(report)
    out: List[Dict[str, Any]] = []

    # 0. Dual-Track Gate Decision & Score-Reality Deviation (Top Priority)
    if gate_dec.get("gate_label"):
        gc = str(gate_dec.get("gate_code") or "")
        sev = "P0红线" if gc == "red" else ("高关注" if gc == "yellow" else "核心发现")
        conf, cs = _detail_conf(0, gate, is_stats=True)
        sc = dual.get("summary_counts") or {}
        cur_txt = (
            f"近12月新增被执行 {sc.get('enforcement_current', 0)} 条 / 失信 {sc.get('dishonest_active', 0)} 条 / 限高 {sc.get('restricted_active', 0)} 条；"
            f"12个月前历史被执行 {sc.get('enforcement_historical', 0)} 条"
            if sc else str(dual.get("verdict") or "双轨分层核查")
        )
        out.append(_mk(
            sev, conf, cs, f"交易推进建议：{gate_dec.get('gate_label')}",
            str(gate_dec.get("summary") or f"交易推进建议：{gate_dec.get('gate_label')}"),
            f"时间切分点 {dual.get('cutoff_date', '-')}：{cur_txt}",
            str(gate_dec.get("recommendation") or "逐项核对交割前核验清单"),
        ))

    ds_en = (report.get("data_source") or {}).get("enabled_modules") or {}
    deep_on = bool(
        f.get("deep_probe_enabled")
        if "deep_probe_enabled" in f
        else ds_en.get("deep_probe_enabled", True)
    )
    if dev.get("triggered"):
        sev = "P0红线" if dev.get("severity") == "严重背离" else "高关注"
        conf, cs = _detail_conf(0, gate, is_stats=True)
        out.append(_mk(
            sev, conf, cs, f"评分-现实背离核验（{dev.get('severity', '背离')}）",
            str(dev.get("headline") or "上游高评分与近12个月底层执行记录背离"),
            str(dev.get("detail") or ("以近12个月底层司法及子公司穿透记录为基准" if deep_on else "以近12个月底层司法记录为基准")),
            "禁止以模型高分替代底层核验，逐案核实近12个月执行及并表子公司或有负债" if deep_on else "禁止以模型高分替代底层核验，逐案核实近12个月执行案件或有负债",
        ))

    # 1. Cross-domain contradictions (Red Flag / CP)
    contras = list(f.get("contradictions") or [])
    for c in contras[:2]:
        sev = "P0红线" if any(tag in str(c.get("severity") or "") for tag in ("重大风险", "红旗", "Red")) else "高关注"
        conf, cs = _detail_conf(0, gate, is_stats=True)
        out.append(_mk(
            sev, conf, cs, str(c.get("title") or "需复核的记录"),
            f"{c.get('dimension_a')}；{c.get('dimension_b')}",
            f"事项优先级：{c.get('severity', '-')}",
            str(c.get("disposition") or "列入交割先决条件并核实"),
        ))

    # 2. High-priority Red Flags from DD dossier
    rfs = [r for r in (dos.get("red_flags") or [])
           if any(tag in str(r.get("severity") or "") for tag in ("重大风险", "高", "P0"))]
    if rfs:
        conf, cs = _detail_conf(0, gate, is_stats=True)
        facts = "；".join(f"{r.get('dimension')}({r.get('fact')})" for r in rfs[:4])
        out.append(_mk(
            "P0红线", conf, cs, "重大风险事项（当前存续及近12个月）",
            f"发现 {len(rfs)} 项需优先核查的重大风险：{facts}",
            f"DDRL 核验请求清单已自动生成 {len(dos.get('ddrl_items') or [])} 项交割前核验动作",
            "请律师和会计师复核完税、结案及解除抵押证明。取得相关证明前建议暂缓放款和交割",
        ))

    # 3. Subsidiary risk contagion (active P0/P1 only)
    subs = [s for s in (f.get("subsidiary_contagion") or []) if isinstance(s, Mapping) and s.get("has_contagion")] if deep_on else []
    if deep_on and subs:
        conf, cs = _detail_conf(len(subs), gate, is_l4=True)
        p0_n = sum(1 for s in subs if str(s.get("contagion_tier") or "").startswith("P0"))
        sev = "P0红线" if p0_n > 0 else "高关注"
        out.append(_mk(
            sev, conf, cs, "核心子公司风险传导穿透",
            f"按注册资本优先穿透 {len(f.get('subsidiary_contagion') or [])} 家子公司，检出 {len(subs)} 家存在当前/近12月活跃传导（P0 高危 {p0_n} 家；首家：{subs[0].get('name')}）",
            f"暴露明细：{subs[0].get('risk_flags', '-')}",
            "将高危并表子公司纳入交割前剥离清单、连带担保排查或原股东全额兜底赔偿承诺",
        ))

    # 4. Related-party counterparties
    rcps = list(f.get("related_counterparties") or []) if deep_on else []
    if deep_on and rcps:
        conf, cs = _detail_conf(len(rcps), gate, is_l4=True)
        out.append(_mk(
            "高关注", conf, cs, "隐性关联客商交易排查",
            f"穿透核心客户/供应商发现 {len(rcps)} 家隐性关联对手方（首家：{rcps[0].get('counterparty')}）",
            f"交叉证据：{rcps[0].get('evidence_chain', '-')}",
            "要求目标公司披露全部关联交易定价公允性、资金流水及独立审计意见",
        ))
    return out


def synthesize_dd_conclusions(report: Dict[str, Any]) -> Dict[str, Any]:
    """Synthesize top ranked, numbered, confidence-tagged, actionable conclusions from L3+L4 forensics."""
    if not isinstance(report, dict) or _is_blocked_or_empty(report):
        return report
    findings = _extract_findings(report)
    if not findings:
        return report
    return _apply_conclusions(
        report,
        "dd_forensics",
        findings,
        consolidated_limit_note="所有口径局限与样本边界已统一收口至本附录，结论严格基于已返回客观数据与标注置信度。",
    )
