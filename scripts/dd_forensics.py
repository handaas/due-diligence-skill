#!/usr/bin/env python3
"""Due-diligence Forensics Engine:
  - Current-12m vs Historical Dual-Track Risk Engine (`risk_time_split`)
  - Deal-Breaker Traffic-Light Gate (`可推进尽调` / `补充核验后推进` / `暂缓交易`)
  - Score-Reality Deviation Detector (exposing 100/低风险 scores that hide active enforcements or subsidiary redlines)
  - Cross-Domain Contradictions & CP Mapping (DD-R01 .. DD-R07)
  - Capital-Prioritized Subsidiary Contagion & Related-Party Counterparty Penetration
"""
from __future__ import annotations

import asyncio
import datetime as _dt
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from cross_analysis import format_source_ratio
from multi_mcp_client import MultiMcpClient
import risk_time_split as rts


def _s(v: Any, default: str = "-") -> str:
    if v in (None, "", [], {}):
        return default
    return " ".join(str(v).split()) or default


def _i(v: Any) -> Optional[int]:
    if v in (None, "", "-", "—", []) or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    m = re.search(r"-?\d+", str(v).replace(",", ""))
    return int(m.group()) if m else None


def _as_res(raw: Any) -> Any:
    if isinstance(raw, dict) and isinstance(raw.get("result"), (dict, list)):
        return raw["result"]
    return raw


def _first_list(raw: Any) -> List[Dict[str, Any]]:
    obj = _as_res(raw)
    if isinstance(obj, list):
        return [x for x in obj if isinstance(x, dict)]
    if isinstance(obj, dict):
        for k in ("resultList", "items", "list", "rows", "records", "data"):
            v = obj.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    return []


# --------------------------------------------------------------------------- #
# Dual-Track Risk & Deal-Breaker Gate Engine
# --------------------------------------------------------------------------- #

def compute_dd_dual_track(
    risk: Mapping[str, Any],
    *,
    months: int = 12,
    ref_date: Optional[_dt.date] = None,
) -> Dict[str, Any]:
    """Run risk_time_split.analyze_risk_bundle_dual on normalized MCP risk data and attach DD summary counts."""
    rl_raw = risk.get("litigation_profile_raw")
    if not isinstance(rl_raw, Mapping) or not rl_raw:
        lit = risk.get("litigation") if isinstance(risk.get("litigation"), Mapping) else {}
        rl_raw = {
            "edTotal": lit.get("dishonest_total") or lit.get("失信被执行人数") or 0,
            "limitedTotal": lit.get("restricted_total") or risk.get("restrictions_total") or 0,
            "enforcementTotal": lit.get("enforcement_total") or lit.get("被执行人记录数") or 0,
            "jdTotal": lit.get("judgments_total") or 0,
            "caTotal": lit.get("announcements_total") or lit.get("case_count") or 0,
            "caKaitingTotal": lit.get("hearings_count") or risk.get("court_hearings_total") or 0,
            "enforcementList": list(risk.get("enforcements") or []),
            "jdList": list(risk.get("judgments") or []),
        }

    def _wrap_total(rows: Any, total_val: Any) -> Any:
        if isinstance(rows, Mapping):
            return rows
        lst = list(rows or [])
        t = _i(total_val)
        if t is not None and t > len(lst):
            return {"resultList": lst, "total": t}
        return lst

    timing_counts = risk.get("judicial_timing_counts") or {}

    def _timing_rows(key: str) -> Any:
        rows = risk.get(key)
        return rows[:timing_counts[key]] if key in timing_counts and isinstance(rows, list) else rows

    dual = rts.analyze_risk_bundle_dual(
        litigation_profile=rl_raw,
        penalties=_wrap_total(risk.get("penalties"), risk.get("penalties_total")),
        anomalies=_wrap_total(risk.get("anomalies"), risk.get("anomalies_total")),
        serious_violations=_wrap_total(risk.get("serious_violations"), risk.get("serious_violations_total")),
        consumption_restrictions=_wrap_total(
            risk.get("restrictions"),
            max(_i(risk.get("restrictions_total")) or 0, _i(rl_raw.get("limitedTotal")) or 0),
        ),
        tax_arrears=_wrap_total(risk.get("tax_arrears"), risk.get("tax_arrears_total")),
        court_hearings=_wrap_total(
            _timing_rows("court_hearings"),
            max(_i(risk.get("court_hearings_total")) or 0, _i(rl_raw.get("caKaitingTotal")) or 0),
        ),
        court_announcements=_wrap_total(
            _timing_rows("court_announcements"),
            max(_i(risk.get("court_announcements_total")) or 0, _i(rl_raw.get("caTotal")) or 0),
        ),
        bankruptcy=_wrap_total(risk.get("bankruptcy"), risk.get("bankruptcy_total")),
        chattel_mortgage=_wrap_total(risk.get("mortgages"), risk.get("mortgages_total")),
        ip_pledge=_wrap_total(risk.get("ip_pledge"), risk.get("ip_pledge_total")),
        months=months,
        ref_date=ref_date,
    )

    dims = dual.get("dimensions") or {}
    enf_d = dims.get("enforcement") or {}
    pen_d = dims.get("penalties") or {}
    ano_d = dims.get("anomalies") or {}
    sv_d = dims.get("serious_violations") or {}
    tax_d = dims.get("tax_arrears") or {}
    bk_d = dims.get("bankruptcy") or {}
    ch_d = dims.get("court_hearings") or {}
    ca_d = dims.get("court_announcements") or {}
    jd_d = dims.get("judgments") or {}
    cr_d = dims.get("consumption_restrictions") or {}

    lit_ed = _i(rl_raw.get("edTotal") or rl_raw.get("dishonestCount")) or 0
    lit_lim = _i(rl_raw.get("limitedTotal") or rl_raw.get("limitHighCount")) or 0
    lit_enf = _i(rl_raw.get("enforcementTotal") or rl_raw.get("zhixingCount")) or int(enf_d.get("total") or 0)
    enf_cur = int(enf_d.get("current") or 0)
    enf_hist = int(enf_d.get("historical") or 0)
    # If upstream reports enforcementTotal > 0 but enforcementList was truncated or absent, preserve raw total
    if lit_enf > 0 and enf_cur == 0 and enf_hist == 0 and not (rl_raw.get("enforcementList") or []):
        enf_cur = lit_enf

    cur_items = list(dual.get("current_items") or [])
    hist_items = list(dual.get("historical_items") or [])
    if timing_counts and not cur_items:
        dual["verdict"] = "近期司法情况待核（公告时效计数覆盖各来源起始样本）"
    cur_high = sum(1 for x in cur_items if x.get("severity") == "high")

    summary_counts = {
        "dishonest_active": lit_ed,
        "restricted_active": max(lit_lim, int(cr_d.get("total") or 0)),
        "restricted_current_12m": int(cr_d.get("current") or 0),
        "restricted_historical": int(cr_d.get("historical") or 0),
        "serious_active": int(sv_d.get("current") or 0),
        "serious_historical": int(sv_d.get("historical") or 0),
        "bankruptcy_current": int(bk_d.get("current") or 0),
        "bankruptcy_historical": int(bk_d.get("historical") or 0),
        "tax_current": int(tax_d.get("current") or 0),
        "tax_historical": int(tax_d.get("historical") or 0),
        "enforcement_total": lit_enf,
        "enforcement_current": enf_cur,
        "enforcement_historical": enf_hist,
        "enforcement_latest_current": str(enf_d.get("latest_current") or ""),
        "enforcement_latest_historical": str(enf_d.get("latest_historical") or ""),
        "penalties_total": int(pen_d.get("total") or 0),
        "penalties_current": int(pen_d.get("current") or 0),
        "penalties_historical": int(pen_d.get("historical") or 0),
        "anomalies_total": int(ano_d.get("total") or 0),
        "anomalies_active": int(ano_d.get("active_in_list") or ano_d.get("current") or 0),
        "anomalies_historical": int(ano_d.get("historical") or 0),
        "hearings_total": max(int(ch_d.get("total") or 0), _i(rl_raw.get("caKaitingTotal")) or 0),
        "hearings_current": int(ch_d.get("current") or 0),
        "hearings_historical": int(ch_d.get("historical") or 0),
        "announcements_total": max(int(ca_d.get("total") or 0), _i(rl_raw.get("caTotal")) or 0),
        "announcements_current": int(ca_d.get("current") or 0),
        "announcements_historical": int(ca_d.get("historical") or 0),
        "judgments_total": max(int(jd_d.get("total") or 0), _i(rl_raw.get("jdTotal")) or 0),
        "judgments_current": int(jd_d.get("current") or 0),
        "judgments_historical": int(jd_d.get("historical") or 0),
        "current_high_count": cur_high,
        "historical_only_enforcement": bool(lit_enf > 0 and enf_cur == 0 and enf_hist > 0),
        "no_current_redlines": bool(
            lit_ed == 0
            and max(lit_lim, int(cr_d.get("total") or 0)) == 0
            and int(sv_d.get("current") or 0) == 0
            and int(bk_d.get("current") or 0) == 0
            and int(tax_d.get("current") or 0) == 0
            and enf_cur == 0
        ),
    }

    dual["summary_counts"] = summary_counts
    return dual


def dry_run_dual_track(ref_date: Optional[_dt.date] = None) -> Dict[str, Any]:
    """Deterministic illustrative dual-track object for offline --dry-run drills."""
    ref = ref_date or _dt.date.today()
    cut = rts.cutoff_date(months=12, ref_date=ref).isoformat()
    return {
        "cutoff_date": cut,
        "months": 12,
        "verdict": "中度关注（近12个月存在少量待核验线索，历史记录已分层隔离）",
        "current_count": 2,
        "historical_count": 2,
        "current_items": [
            {"category": "被执行人（近12月）", "count": 1, "latest_date": ref.isoformat(), "label": "近12月新增被执行 1 条（需核验结案证明）", "severity": "high"},
            {"category": "开庭公告（近12月/当年案号）", "count": 2, "label": "近12月/当年案号开庭 2 条", "severity": "medium"},
        ],
        "historical_items": [
            {"category": "历史行政处罚", "count": 1, "latest_date": "2024-08-19", "label": "12个月前历史行政处罚 1 次（已整改）"},
            {"category": "历史裁判文书", "count": 3, "latest_date": "2024-05-12", "label": "12个月前历史裁判文书 3 份"},
        ],
        "dimensions": {
            "enforcement": {"total": 1, "current": 1, "historical": 0, "latest_current": ref.isoformat(), "latest_historical": ""},
            "penalties": {"total": 1, "current": 0, "historical": 1, "latest_current": "", "latest_historical": "2024-08-19"},
            "court_hearings": {"total": 4, "current": 2, "historical": 2, "by_case_year": True},
            "judgments": {"total": 3, "current": 0, "historical": 3, "latest_current": "", "latest_historical": "2024-05-12"},
        },
        "summary_counts": {
            "dishonest_active": 0,
            "restricted_active": 0,
            "restricted_current_12m": 0,
            "restricted_historical": 0,
            "serious_active": 0,
            "serious_historical": 0,
            "bankruptcy_current": 0,
            "bankruptcy_historical": 0,
            "tax_current": 0,
            "tax_historical": 0,
            "enforcement_total": 1,
            "enforcement_current": 1,
            "enforcement_historical": 0,
            "enforcement_latest_current": ref.isoformat(),
            "enforcement_latest_historical": "",
            "penalties_total": 1,
            "penalties_current": 0,
            "penalties_historical": 1,
            "anomalies_total": 0,
            "anomalies_active": 0,
            "anomalies_historical": 0,
            "hearings_total": 4,
            "hearings_current": 2,
            "hearings_historical": 2,
            "announcements_total": 2,
            "announcements_current": 0,
            "announcements_historical": 2,
            "judgments_total": 3,
            "judgments_current": 0,
            "judgments_historical": 3,
            "current_high_count": 1,
            "historical_only_enforcement": False,
            "no_current_redlines": False,
        },
    }


def evaluate_dd_dual_gate(
    dual_track: Mapping[str, Any],
    *,
    upstream_score: Optional[int] = None,
    upstream_level: str = "",
    upstream_reasons: Sequence[str] = (),
    subsidiary_contagion: Sequence[Mapping[str, Any]] = (),
    subject_confirmed: bool = True,
    deep_probe_enabled: bool = True,
) -> Dict[str, Any]:
    """Re-weighted Dual-Track DD Gate Engine.

    Separates Current/Recent-12m Active Redlines from Historical (>12m) records so:
      - Historical-only clean leaders (0 current redlines, old resolved cases only) get 可推进尽调;
      - Mild recent-12m exposure (1-4 recent enforcements, minor active penalty/subsidiary alert) gets 补充核验后推进;
      - Current redlines (dishonest / restricted / active serious violation / current bankruptcy or tax arrears /
        >=5 recent-12m enforcements / >=2 P0 subsidiaries) get 暂缓交易;
      - High upstream scores (>=80 / 低风险) coexisting with active enforcements or P0 subsidiary redlines
        explicitly trigger 评分-现实背离 alert!
    """
    sc = dict((dual_track or {}).get("summary_counts") or {})
    ed = int(sc.get("dishonest_active") or 0)
    lim = int(sc.get("restricted_active") or 0)
    sv = int(sc.get("serious_active") or 0)
    bk_cur = int(sc.get("bankruptcy_current") or 0)
    tax_cur = int(sc.get("tax_current") or 0)
    enf_tot = int(sc.get("enforcement_total") or 0)
    enf_cur = int(sc.get("enforcement_current") or 0)
    enf_hist = int(sc.get("enforcement_historical") or 0)
    pen_cur = int(sc.get("penalties_current") or 0)
    ano_act = int(sc.get("anomalies_active") or 0)

    effective_subs = list(subsidiary_contagion or []) if deep_probe_enabled else []
    p0_subs = [s for s in effective_subs if isinstance(s, Mapping) and str(s.get("contagion_tier") or "").startswith("P0")]
    p1_subs = [s for s in effective_subs if isinstance(s, Mapping) and str(s.get("contagion_tier") or "").startswith("P1")]
    p2_subs = [s for s in effective_subs if isinstance(s, Mapping) and str(s.get("contagion_tier") or "").startswith("P2")]

    # 1. Score-Reality Deviation detection
    high_score_flag = (upstream_score is not None and upstream_score >= 80) or ("低风险" in str(upstream_level or ""))
    reason_tag = f"（标注理由：{'、'.join(str(x) for x in upstream_reasons if x)}）" if upstream_reasons else ""
    dev_reasons: List[str] = []
    if ed > 0:
        dev_reasons.append(f"失信被执行 {ed} 条")
    if lim > 0:
        dev_reasons.append(f"限制高消费 {lim} 条")
    if enf_cur > 0:
        lat = sc.get("enforcement_latest_current") or ""
        dev_reasons.append(f"近12月新增被执行 {enf_cur} 条" + (f"（最新 {lat}）" if lat else ""))
    if tax_cur > 0:
        dev_reasons.append(f"近12月欠税公告 {tax_cur} 条")
    if p0_subs:
        dev_reasons.append(f"{len(p0_subs)} 家核心子公司触发 P0 限高/高频执行传导（首家：{p0_subs[0].get('name')}）")
    elif p1_subs:
        dev_reasons.append(f"{len(p1_subs)} 家子公司存在近12月新增被执行（首家：{p1_subs[0].get('name')}）")

    if high_score_flag and (ed > 0 or lim > 0 or sv > 0 or bk_cur > 0 or tax_cur > 0 or enf_cur >= 5 or len(p0_subs) >= 1):
        deviation = {
            "triggered": True,
            "severity": "严重背离",
            "upstream_score": upstream_score,
            "upstream_level": upstream_level or "-",
            "headline": f"评分-现实严重背离：模型给分 {upstream_score if upstream_score is not None else '-'}（{upstream_level or '低风险'}）{reason_tag}，但实证检出{'；'.join(dev_reasons)}",
            "detail": (
                f"上游风控模型基于主体属性标签{reason_tag}给出了 {upstream_score if upstream_score is not None else '-'} 分/{upstream_level or '低风险'} 评级，"
                + (
                    f"但穿透底层司法时效明细与并表子公司后，明确检出{'；'.join(dev_reasons)}。"
                    "请逐项核验近12个月司法记录及相关子公司的债务，确认履约情况与或有负债。"
                    if deep_probe_enabled
                    else f"但核查底层司法时效明细后，明确检出{'；'.join(dev_reasons)}。"
                    "请逐项核验近12个月司法记录，确认履约情况与或有负债。"
                )
            ),
        }
    elif high_score_flag and (1 <= enf_cur <= 4 or pen_cur > 0 or ano_act > 0 or len(p1_subs) >= 1):
        deviation = {
            "triggered": True,
            "severity": "定向提示",
            "upstream_score": upstream_score,
            "upstream_level": upstream_level or "-",
            "headline": f"评分-明细局部背离：模型给分 {upstream_score if upstream_score is not None else '-'}（{upstream_level or '低风险'}）{reason_tag}，但近12个月存在{'；'.join(dev_reasons)}",
            "detail": (
                f"模型评定为 {upstream_score if upstream_score is not None else '-'} 分/{upstream_level or '低风险'}，"
                f"但近12个月实证检出{'；'.join(dev_reasons)}。建议将逐案核实清偿和结案情况列为交割先决条件。"
            ),
        }
    else:
        deviation = {
            "triggered": False,
            "severity": "无显著背离",
            "upstream_score": upstream_score,
            "upstream_level": upstream_level or "-",
            "headline": "模型评级与近12个月底层司法时效明细基本一致",
            "detail": (
                "未发现上游高评分掩盖近12个月实质执行或子公司高危传导的情形。"
                if deep_probe_enabled
                else "未发现上游高评分掩盖近12个月实质执行记录的情形。"
            ),
        }

    # 2. Deal-Breaker Gate
    red_triggers: List[str] = []
    yellow_triggers: List[str] = []

    if ed > 0:
        red_triggers.append(f"当前失信被执行人 {ed} 条")
    if lim > 0:
        red_triggers.append(f"当前限制高消费 {lim} 条")
    if sv > 0:
        red_triggers.append(f"当前在列严重违法 {sv} 条")
    if bk_cur > 0:
        red_triggers.append(f"近12月破产重整 {bk_cur} 条")
    if tax_cur > 0:
        red_triggers.append(f"近12月欠税公告 {tax_cur} 条")
    if enf_cur >= 5:
        lat = sc.get("enforcement_latest_current") or ""
        red_triggers.append(f"近12月新增被执行 {enf_cur} 条" + (f"（最新 {lat}）" if lat else ""))
    if len(p0_subs) >= 2:
        red_triggers.append(f"并表子公司高危传导 {len(p0_subs)} 家（含限高/高频被执行）")

    if 1 <= enf_cur <= 4:
        lat = sc.get("enforcement_latest_current") or ""
        yellow_triggers.append(f"近12月新增被执行 {enf_cur} 条" + (f"（最新 {lat}，须定向核验结案）" if lat else ""))
    if pen_cur > 0:
        yellow_triggers.append(f"近12月新增行政处罚 {pen_cur} 条")
    if ano_act > 0:
        yellow_triggers.append(f"当前在列经营异常 {ano_act} 条")
    if len(p0_subs) == 1:
        yellow_triggers.append(f"1 家子公司触发 P0 传导（{p0_subs[0].get('name')}）")
    if p1_subs:
        yellow_triggers.append(f"{len(p1_subs)} 家子公司存在近12月新增被执行（首家：{p1_subs[0].get('name')}）")

    hist_notes: List[str] = []
    if enf_hist > 0:
        hist_lat = sc.get("enforcement_latest_historical") or ""
        hist_notes.append(f"12个月前历史被执行 {enf_hist} 条" + (f"（最新 {hist_lat}）" if hist_lat else ""))
    if int(sc.get("penalties_historical") or 0) > 0:
        hist_notes.append(f"历史行政处罚 {int(sc['penalties_historical'])} 条")
    if int(sc.get("anomalies_historical") or 0) > 0:
        hist_notes.append(f"历史已移出经营异常 {int(sc['anomalies_historical'])} 条")
    if int(sc.get("tax_historical") or 0) > 0:
        hist_notes.append(f"12个月前历史欠税公告 {int(sc['tax_historical'])} 条")
    if p2_subs:
        hist_notes.append(f"{len(p2_subs)} 家子公司仅存历史涉诉残留")

    historical_note = (
        f"历史背景记录（{'、'.join(hist_notes)}）已按12个月时效窗口分层隔离，不构成当前否决扣分。"
        if hist_notes
        else "历史公开维度亦未见实质执行或合规异常记录。"
    )

    if not subject_confirmed:
        gate_code, gate_label, gate_tone = "blocked", "主体未确认 · 暂停评级", "warn"
        recommendation = "先核验营业执照与统一社会信用代码"
        summary = "工商名称与统一社会信用代码未同时确认，所有检索线索暂不归属目标主体。"
        triggers = ["主体身份未确认"]
    elif red_triggers:
        gate_code, gate_label, gate_tone = "red", "暂缓交易", "risk"
        recommendation = "暂缓放款和交割，核实重大风险及处置进展"
        summary = (
            f"发现 {len(red_triggers)} 项涉及当前存续或近12个月的重大事项（{'；'.join(red_triggers)}），"
            + (
                "建议暂缓放款和交割，待完成清偿及解除限制、剥离相关子公司或落实原股东全额承担相关责任的安排后再议。"
                if deep_probe_enabled
                else "建议暂缓放款和交割，待完成清偿及解除限制或落实原股东全额承担相关责任的安排后再议。"
            )
        )
        triggers = red_triggers + yellow_triggers
    elif yellow_triggers:
        gate_code, gate_label, gate_tone = "yellow", "补充核验后推进", "warn"
        recommendation = "核实近12个月新增事项，并列入交割先决条件"
        summary = (
            f"发现 {len(yellow_triggers)} 项近12个月需核实的事项（{'；'.join(yellow_triggers)}）；"
            f"建议将核验及处置要求纳入交割先决条件。{historical_note}"
        )
        triggers = yellow_triggers
    else:
        gate_code, gate_label, gate_tone = "green", "可推进尽调", "ok"
        recommendation = "按常规流程推进尽调，并核验合规文件原件"
        extra_clean = (
            f"累计披露的 {enf_tot} 条被执行记录均属12个月前记录（近12个月新增 0 条）。"
            if sc.get("historical_only_enforcement")
            else "已核查的当前存续及近12个月记录中，未发现失信、限高、新增被执行、在列经营异常或欠税。"
        )
        summary = f"{extra_clean}{historical_note}"
        triggers = []

    return {
        "gate_code": gate_code,
        "gate_label": gate_label,
        "gate_tone": gate_tone,
        "recommendation": recommendation,
        "summary": summary,
        "red_triggers": red_triggers,
        "yellow_triggers": yellow_triggers,
        "triggers": triggers,
        "historical_note": historical_note,
        "score_reality_deviation": deviation,
        "subsidiary_tiers": {
            "p0_high": len(p0_subs),
            "p1_recent": len(p1_subs),
            "p2_historical": len(p2_subs),
            "p3_clean": max(0, len(effective_subs) - len(p0_subs) - len(p1_subs) - len(p2_subs)),
        },
    }


# --------------------------------------------------------------------------- #
# Capital-Prioritized Subsidiary Contagion & Related-Party Penetration
# --------------------------------------------------------------------------- #

def _invest_priority_key(inv: Mapping[str, Any]) -> tuple[int, float, float]:
    status = _s(inv.get("operStatus") or inv.get("经营状态") or inv.get("状态"), "")
    is_active = 0 if any(k in status for k in ("注销", "吊销", "清算", "停业")) else 1
    cap_raw = inv.get("subscriptionAmount") or inv.get("regCapital") or inv.get("注册资本") or inv.get("投资金额")
    cap_val = 0.0
    if isinstance(cap_raw, Mapping):
        try:
            cap_val = float(cap_raw.get("value") or cap_raw.get("amount") or 0)
        except (TypeError, ValueError):
            cap_val = 0.0
    elif cap_raw not in (None, "", "-"):
        s = str(cap_raw)
        mult = 1e8 if "亿" in s else (1e4 if "万" in s else 1.0)
        m = re.search(r"\d+(?:\.\d+)?", s.replace(",", ""))
        cap_val = (float(m.group(0)) * mult) if m else 0.0
    rat_raw = inv.get("ratio") or inv.get("持股比例") or inv.get("投资比例")
    rat_val = 0.0
    if isinstance(rat_raw, (int, float)):
        rat_val = float(rat_raw) * 100 if float(rat_raw) <= 1 else float(rat_raw)
    elif rat_raw not in (None, "", "-"):
        m = re.search(r"\d+(?:\.\d+)?", str(rat_raw))
        if m:
            fv = float(m.group(0))
            rat_val = fv * 100 if "%" not in str(rat_raw) and fv <= 1 else fv
    return (is_active, cap_val, rat_val)


def _fmt_cap(inv: Mapping[str, Any]) -> str:
    cap_raw = inv.get("subscriptionAmount") or inv.get("regCapital") or inv.get("注册资本") or inv.get("投资金额")
    if isinstance(cap_raw, Mapping):
        val = cap_raw.get("value") or cap_raw.get("amount")
        coin = cap_raw.get("coinType") or ""
        try:
            fv = float(val)
            if fv >= 1e8:
                return f"{coin} {fv / 1e8:.2f}亿".strip()
            if fv >= 1e4:
                return f"{coin} {fv / 1e4:.0f}万".strip()
            return f"{coin} {fv:.0f}".strip()
        except (TypeError, ValueError):
            return _s(val)
    return _s(cap_raw)


def _extract_entity_profile(name: str, base_res: Any, g4_res: Any, person_res: Any) -> Dict[str, Any]:
    b = _as_res(base_res) if isinstance(base_res, dict) and "_error" not in base_res else {}
    info = b.get("base_info") if isinstance(b, dict) and isinstance(b.get("base_info"), dict) else (b if isinstance(b, dict) else {})
    g4 = _as_res(g4_res) if isinstance(g4_res, dict) and "_error" not in g4_res else {}
    holders = set()
    controllers = set()
    if isinstance(g4, dict):
        for h_key in ("calHolderList", "calStockHolderList"):
            for h in (g4.get(h_key) or []):
                if isinstance(h, dict) and _s(h.get("name"), "") not in ("", "-"):
                    hn = _s(h.get("name"))
                    holders.add(hn)
                    if h.get("isController") in (1, "1", True, "true"):
                        controllers.add(hn)
    execs = set()
    for p in _first_list(person_res):
        pn = _s(p.get("name"), "")
        if pn and pn != "-":
            execs.add(pn)
    lrep = _s(info.get("legalRepresentative") or info.get("legalPersonName"), "")
    if lrep and lrep != "-":
        execs.add(lrep)
    addr = _s(info.get("address") or info.get("regAddr") or info.get("regAddress"), "")
    phone = _s(info.get("phoneNumber") or info.get("contactPhone") or info.get("phone"), "")
    return {
        "name": name,
        "holders": holders,
        "controllers": controllers,
        "execs": execs,
        "address": addr,
        "phone": phone,
    }


def _norm_addr(addr: str) -> str:
    return re.sub(r"[\s,，;；\-—()（）]+", "", addr or "").strip()


async def _probe_dd_async(
    enterprise: str,
    investments: Sequence[Mapping[str, Any]],
    *,
    max_entities: int = 10,
) -> Dict[str, Any]:
    errors: List[str] = []
    sub_targets: List[Dict[str, str]] = []
    seen_subs: set[str] = {enterprise}
    prioritized = sorted(
        [inv for inv in (investments or []) if isinstance(inv, Mapping)],
        key=_invest_priority_key,
        reverse=True,
    )
    for inv in prioritized:
        if len(sub_targets) >= max_entities:
            break
        nm = _s(inv.get("被投资企业") or inv.get("企业名称") or inv.get("name") or inv.get("investEnterprise"), "")
        if not nm or nm == "-" or nm in seen_subs or "其他" in nm:
            continue
        seen_subs.add(nm)
        raw_ratio = inv.get("ratio") if inv.get("ratio") is not None else (inv.get("持股比例") or inv.get("投资比例"))
        sub_targets.append({
            "name": nm,
            "ratio": format_source_ratio(raw_ratio),
            "capital": _fmt_cap(inv),
            "status": _s(inv.get("经营状态") or inv.get("operStatus")),
        })

    async with MultiMcpClient() as client:
        await client.warmup(["enterprise", "risk", "bidding", "channel"])
        root_calls: list[tuple[str, str, str, Dict[str, Any]]] = [
            ("r_base", "enterprise", "enterprise_get_enterprise_base_info", {"keyword": enterprise}),
            ("r_g4", "enterprise", "enterprise_get_four_level_graph", {"matchKeyword": enterprise, "keywordType": "name"}),
            ("r_person", "enterprise", "enterprise_get_enterprise_main_person_info", {"keyword": enterprise}),
            ("r_bid", "bidding", "bid_bigdata_bidding_info", {"matchKeyword": enterprise, "keywordType": "name", "pageIndex": 1, "pageSize": 20}),
            ("r_cust", "channel", "channel_insight_enterprise_customers", {"matchKeyword": enterprise, "keywordType": "name", "pageIndex": 1, "pageSize": 10}),
            ("r_supp", "channel", "channel_insight_enterprise_suppliers", {"matchKeyword": enterprise, "keywordType": "name", "pageIndex": 1, "pageSize": 10}),
        ]
        for idx, sub in enumerate(sub_targets):
            snm = sub["name"]
            root_calls.extend([
                (f"sub_sc_{idx}", "risk", "enterprise_risk_insight_score", {"matchKeyword": snm, "keywordType": "name"}),
                (f"sub_lt_{idx}", "risk", "risk_insight_litigation_risk_profile", {"matchKeyword": snm, "keywordType": "name"}),
                (f"sub_xg_{idx}", "risk", "risk_insight_consumption_restrictions", {"matchKeyword": snm, "keywordType": "name", "pageIndex": 1, "pageSize": 5}),
            ])
        res = await client.call_many(root_calls)

        root_prof = _extract_entity_profile(enterprise, res.get("r_base"), res.get("r_g4"), res.get("r_person"))

        subsidiary_contagion: List[Dict[str, Any]] = []
        for idx, sub in enumerate(sub_targets):
            sc = _as_res(res.get(f"sub_sc_{idx}")) if isinstance(res.get(f"sub_sc_{idx}"), dict) and "_error" not in res[f"sub_sc_{idx}"] else {}
            lt = _as_res(res.get(f"sub_lt_{idx}")) if isinstance(res.get(f"sub_lt_{idx}"), dict) and "_error" not in res[f"sub_lt_{idx}"] else {}
            xg_raw = res.get(f"sub_xg_{idx}")
            lp = lt.get("profile") if isinstance(lt, dict) and isinstance(lt.get("profile"), dict) else (lt if isinstance(lt, dict) else {})
            sx = _i(lp.get("edTotal") or lp.get("dishonestCount")) or 0
            xg_rows = [r for r in _first_list(xg_raw) if isinstance(r, dict) and r.get("text") != "查询数据为空"]
            xg = _i(lp.get("limitedTotal") or lp.get("limitHighCount")) or len(xg_rows)
            ex_tot = _i(lp.get("enforcementTotal") or lp.get("executedCount")) or 0
            kt = _i(lp.get("caKaitingTotal") or lp.get("courtCount")) or 0
            enf_list = lp.get("enforcementList") if isinstance(lp.get("enforcementList"), list) else []
            sp_enf = rts.split_records_by_recency(
                enf_list,
                ("efCaseCreateTime", "caseCreateTime", "publishDate"),
                case_no_keys=("efCaseNumberDetail", "caseNumber"),
            )
            ex_cur = int(sp_enf["current_count"])
            ex_hist = int(sp_enf["historical_count"])
            if ex_tot > 0 and ex_cur == 0 and ex_hist == 0 and not enf_list:
                ex_cur = ex_tot

            sc_raw = sc.get("risk_score") if isinstance(sc, dict) and sc.get("risk_score") is not None else (sc.get("score") if isinstance(sc, dict) else None)
            sc_num = _i(sc_raw)
            lvl_raw = _s((sc.get("risk_level") or sc.get("riskLevel") or sc.get("grade")) if isinstance(sc, dict) else None)

            if sx > 0 or xg > 0 or ex_cur >= 3:
                tier = "P0 高危传导"
                sev = "高关注"
                has_risk = True
            elif ex_cur > 0:
                tier = "P1 近期预警"
                sev = "中关注"
                has_risk = True
            elif ex_hist > 0 or kt >= 5:
                tier = "P2 历史残留"
                sev = "提示参考"
                has_risk = False
            else:
                tier = "P3 正常清洁"
                sev = "提示参考"
                has_risk = False

            flags: List[str] = []
            if sx > 0:
                flags.append(f"失信({sx})")
            if xg > 0:
                flags.append(f"限高({xg})")
            if ex_tot > 0:
                flags.append(f"被执行({ex_tot}: 近12月{ex_cur}/历史{ex_hist})")
            if kt > 0:
                flags.append(f"开庭({kt})")
            score_dev = bool(((sc_num is not None and sc_num >= 80) or "低风险" in lvl_raw) and (sx > 0 or xg > 0 or ex_cur > 0))
            if score_dev:
                flags.append("评分背离")

            subsidiary_contagion.append({
                "name": sub["name"],
                "ratio": sub["ratio"],
                "capital": sub["capital"],
                "status": sub["status"],
                "risk_score": str(sc_num) if sc_num is not None else "-",
                "risk_level": lvl_raw,
                "dishonest": sx,
                "restricted": xg,
                "enf_total": ex_tot,
                "enf_current_12m": ex_cur,
                "enf_historical": ex_hist,
                "hearings": kt,
                "contagion_tier": tier,
                "score_deviation": score_dev,
                "risk_flags": "、".join(flags) or "暂无司法红线命中",
                "severity": sev,
                "has_contagion": has_risk,
            })

        # Discover counterparties from bidding + channel customers/suppliers
        cp_candidates: List[tuple[str, str]] = []
        cp_seen: set[str] = {enterprise} | {s["name"] for s in sub_targets}

        for b_item in _first_list(res.get("r_bid")):
            pb = b_item.get("purchasingBidderList") or b_item.get("biddingPurchasingInfoList") or []
            if isinstance(pb, list):
                for entry in pb:
                    cname = _s(entry.get("name") if isinstance(entry, dict) else entry, "")
                    if cname and cname != "-" and cname not in cp_seen and len(cp_candidates) < min(max_entities, 8):
                        cp_seen.add(cname)
                        cp_candidates.append((cname, f"招投标甲方({_s(b_item.get('infoType') or b_item.get('role'))})"))
        for c_item in _first_list(res.get("r_cust")):
            cname = _s(c_item.get("customName") or c_item.get("customerName") or c_item.get("name") or c_item.get("entName"), "")
            if cname and cname != "-" and cname not in cp_seen and len(cp_candidates) < min(max_entities, 8):
                cp_seen.add(cname)
                cp_candidates.append((cname, "渠道披露客户"))
        for s_item in _first_list(res.get("r_supp")):
            sname = _s(s_item.get("supplierName") or s_item.get("suppName") or s_item.get("name") or s_item.get("entName"), "")
            if sname and sname != "-" and sname not in cp_seen and len(cp_candidates) < min(max_entities, 8):
                cp_seen.add(sname)
                cp_candidates.append((sname, "渠道披露供应商"))

        cp_calls: list[tuple[str, str, str, Dict[str, Any]]] = []
        for idx, (cname, _) in enumerate(cp_candidates[:6]):
            cp_calls.extend([
                (f"cp_b_{idx}", "enterprise", "enterprise_get_enterprise_base_info", {"keyword": cname}),
                (f"cp_g4_{idx}", "enterprise", "enterprise_get_four_level_graph", {"matchKeyword": cname, "keywordType": "name"}),
                (f"cp_p_{idx}", "enterprise", "enterprise_get_enterprise_main_person_info", {"keyword": cname}),
            ])
        cp_res = await client.call_many(cp_calls) if cp_calls else {}

        related_counterparties: List[Dict[str, Any]] = []
        for idx, (cname, source_role) in enumerate(cp_candidates[:6]):
            prof = _extract_entity_profile(cname, cp_res.get(f"cp_b_{idx}"), cp_res.get(f"cp_g4_{idx}"), cp_res.get(f"cp_p_{idx}"))
            reasons: List[str] = []
            shared_ctrl = sorted((root_prof["controllers"] & prof["controllers"]) - {""})
            shared_hold = sorted((root_prof["holders"] & prof["holders"]) - {""})
            shared_exec = sorted((root_prof["execs"] & prof["execs"]) - {""})
            if shared_ctrl:
                reasons.append(f"共同实控人({'、'.join(shared_ctrl[:2])})")
            if shared_hold:
                reasons.append(f"共股东交叉({'、'.join(shared_hold[:2])})")
            if shared_exec:
                reasons.append(f"交叉董监高/法人({'、'.join(shared_exec[:2])})")
            if root_prof["address"] and prof["address"] and _norm_addr(root_prof["address"]) == _norm_addr(prof["address"]):
                reasons.append("注册地址高度一致")
            if root_prof["phone"] and prof["phone"] and root_prof["phone"] == prof["phone"]:
                reasons.append("工商联系电话一致")
            if reasons:
                related_counterparties.append({
                    "counterparty": cname,
                    "source_role": source_role,
                    "relation_type": "隐性关联方交易疑似核查" if (shared_ctrl or shared_hold) else "管理层/联系地址交叉",
                    "evidence_chain": "；".join(reasons),
                    "severity": "高关注" if (shared_ctrl or shared_hold) else "中关注",
                    "action": "列入关联交易公允性与独立性核查（CP前置确认）",
                })

        raw_bids = _first_list(res.get("r_bid"))
        dedup_bids = list({(b.get("biddingId") or b.get("title") or idx): b for idx, b in enumerate(raw_bids)}.values())
        cust_list = _first_list(res.get("r_cust"))
        supp_list = _first_list(res.get("r_supp"))
        cust_names = list(dict.fromkeys(
            nm for x in cust_list
            for nm in [_s(x.get("customName") or x.get("customerName") or x.get("name") or x.get("entName"), "")]
            if nm and nm != "-"
        ))
        supp_names = list(dict.fromkeys(
            nm for x in supp_list
            for nm in [_s(x.get("supplierName") or x.get("suppName") or x.get("name") or x.get("entName"), "")]
            if nm and nm != "-"
        ))
        channel_snapshot = {
            "bidding_count": len(dedup_bids),
            "customer_samples": len(cust_list),
            "supplier_samples": len(supp_list),
            "top_customers": "、".join(cust_names[:5]) or "-",
            "top_suppliers": "、".join(supp_names[:5]) or "-",
        }

    return {
        "probed_subsidiaries": len(subsidiary_contagion),
        "subsidiary_contagion": subsidiary_contagion,
        "probed_counterparties": len(cp_candidates[:6]),
        "related_counterparties": related_counterparties,
        "channel_snapshot": channel_snapshot,
        "errors": errors,
    }


def probe_dd_deep(
    enterprise: str,
    investments: Sequence[Mapping[str, Any]],
    *,
    max_entities: int = 10,
) -> Dict[str, Any]:
    if not enterprise or enterprise == "-":
        return {"probed_subsidiaries": 0, "subsidiary_contagion": [], "probed_counterparties": 0, "related_counterparties": [], "channel_snapshot": {}, "errors": []}
    try:
        return asyncio.run(_probe_dd_async(enterprise, investments, max_entities=max_entities))
    except Exception as exc:
        return {"probed_subsidiaries": 0, "subsidiary_contagion": [], "probed_counterparties": 0, "related_counterparties": [], "channel_snapshot": {}, "errors": [f"尽调深层穿透异常: {exc}"]}


def _dry_run_dd_forensics(enterprise: str, *, deep_probe_enabled: bool = True) -> Dict[str, Any]:
    dual = dry_run_dual_track()
    subs = [
        {
            "name": f"{enterprise[:6]}精密制造子公司",
            "ratio": "100%",
            "capital": "人民币 1000万",
            "status": "存续",
            "risk_score": "65",
            "risk_level": "中关注",
            "dishonest": 0,
            "restricted": 0,
            "enf_total": 1,
            "enf_current_12m": 1,
            "enf_historical": 0,
            "hearings": 3,
            "contagion_tier": "P1 近期预警",
            "score_deviation": False,
            "risk_flags": "被执行(1: 近12月1/历史0)、开庭(3)",
            "severity": "中关注",
            "has_contagion": True,
        },
        {
            "name": "示例华东研发院有限公司",
            "ratio": "51%",
            "capital": "人民币 500万",
            "status": "存续",
            "risk_score": "93",
            "risk_level": "正常参考",
            "dishonest": 0,
            "restricted": 0,
            "enf_total": 0,
            "enf_current_12m": 0,
            "enf_historical": 0,
            "hearings": 0,
            "contagion_tier": "P3 正常清洁",
            "score_deviation": False,
            "risk_flags": "暂无司法红线命中",
            "severity": "提示参考",
            "has_contagion": False,
        },
    ] if deep_probe_enabled else []
    rel_cps = [
        {
            "counterparty": "示例关联精密设备采购方",
            "source_role": "渠道披露客户 / 标讯甲方",
            "relation_type": "共股东交叉核查提示",
            "evidence_chain": "共有二级自然人股东及交叉高管任职，需核查交易定价公允性",
            "severity": "中关注",
            "action": "列入关联交易公允性与独立性核查（CP前置确认）",
        }
    ] if deep_probe_enabled else []
    ch_snap = {
        "bidding_count": 6,
        "customer_samples": 4,
        "supplier_samples": 3,
        "top_customers": "示例轨道交通集团、示例智能装备采购中心",
        "top_suppliers": "示例精密传感科技有限公司、示例电子元器件厂",
    } if deep_probe_enabled else {}
    gate = evaluate_dd_dual_gate(
        dual,
        upstream_score=92,
        upstream_level="低风险",
        subsidiary_contagion=subs,
        subject_confirmed=False,
        deep_probe_enabled=deep_probe_enabled,
    )
    return {
        "dry_run": True,
        "deep_probe_enabled": bool(deep_probe_enabled),
        "summary_kpis": {
            "contradiction_count": 3,
            "red_flags": 0,
            "cp_conditions": 2,
            "post_closing_items": 1,
            "probed_subsidiaries": len(subs),
            "contagion_alerts": sum(1 for s in subs if s.get("has_contagion")),
            "p0_subsidiaries": gate["subsidiary_tiers"]["p0_high"],
            "related_counterparties": len(rel_cps),
        },
        "gate_decision": gate,
        "score_reality_deviation": gate["score_reality_deviation"],
        "contradictions": [
            {
                "rule_id": "DD-X01",
                "title": "研发扩张与知识产权/资产权利受限悖论",
                "dimension_a": "专利储备与人员扩招均维持高位",
                "dimension_b": "同时存在动产抵押或核心知产出质担保记录",
                "severity": "交割先决条件(CP)",
                "disposition": "要求签署主债权解除协议或抵押权人书面同意函，方可执行股权交割",
            },
            {
                "rule_id": "DD-X02",
                "title": "上游信用高评分 vs 近12个月新增被执行背离",
                "dimension_a": "上游风险模型给出高评分（低风险）",
                "dimension_b": "近12个月新增被执行人 1 条",
                "severity": "交割先决条件(CP)",
                "disposition": "由外聘律所核查近12个月执行案件清偿证明，并纳入交割先决条件",
            },
            {
                "rule_id": "DD-X03",
                "title": "对外投资板块含注销/异常历史壳主体",
                "dimension_a": "对外投资链条包含多家被投主体",
                "dimension_b": "部分被投企业显示注销/未实缴资本特征",
                "severity": "持续监控项",
                "disposition": "投后 90 日内完成无效休眠主体清理或工商变更备案",
            },
        ],
        "subsidiary_contagion": subs,
        "related_counterparties": rel_cps,
        "channel_snapshot": ch_snap,
        "probe_errors": [],
        "methodology": (
            "结合近12个月与历史风险分层、评分与实际记录核验、子公司按注册资本优先核查与对手方隐性关联排查。"
            if deep_probe_enabled
            else "结合近12个月与历史风险分层及评分与实际记录核验，聚焦目标主体工商、股权、司法与合规核查。"
        ),
    }


def build_dd_forensics(
    model: Mapping[str, Any],
    *,
    report: Optional[Mapping[str, Any]] = None,
    probe_result: Optional[Mapping[str, Any]] = None,
    dual_track: Optional[Mapping[str, Any]] = None,
    upstream_reasons: Sequence[str] = (),
    dry_run: bool = False,
    deep_probe_enabled: bool = True,
) -> Dict[str, Any]:
    subject_name = _s(model.get("subject_name"), "目标企业")
    if dry_run:
        return _dry_run_dd_forensics(subject_name, deep_probe_enabled=bool(deep_probe_enabled))

    identity = model.get("identity") or {}
    investments = list(model.get("investments") or [])
    lit_cats = list(model.get("litigation_categories") or [])
    lit_map = {r.get("category"): (r.get("count") or 0) for r in lit_cats if isinstance(r, Mapping)}
    rep = report or {}
    rep_core = rep.get("core_analysis") if isinstance(rep.get("core_analysis"), Mapping) else {}
    rep_metrics = {str(m.get("label")): m.get("value") for m in (rep.get("metrics") or []) if isinstance(m, Mapping)}
    patent = model.get("patent") or rep_core.get("dd_patent") or {}
    rec = model.get("recruitment") or rep_core.get("dd_recruitment") or {}
    mortgages = list(model.get("mortgages") or [])
    ip_pledges = list(model.get("ip_pledges") or [])

    pat_total = _i(patent.get("专利总数") or rep_metrics.get("专利储备")) or 0
    rec_jobs = _i(rec.get("在招岗位") or rec.get("当前在招") or rec.get("有效岗位数") or rep_metrics.get("在招岗位")) or 0
    up_score = _i(model.get("upstream_score") or rep_metrics.get("上游风险评分") or (rep_core.get("dd_risk_score") or {}).get("上游风险评分"))
    up_level = str(model.get("upstream_level") or "")
    if not up_level:
        for m in (rep.get("metrics") or []):
            if isinstance(m, Mapping) and m.get("label") == "上游风险评分":
                up_level = str(m.get("delta") or "")

    dt_obj = dual_track or model.get("risk_dual_track") or rep.get("risk_dual_track") or {}
    sc = dict(dt_obj.get("summary_counts") or {})

    sx_cnt = int(sc.get("dishonest_active") if "dishonest_active" in sc else (lit_map.get("失信被执行人") or 0))
    xg_cnt = int(sc.get("restricted_active") if "restricted_active" in sc else (lit_map.get("限制高消费") or 0))
    sv_cur = int(sc.get("serious_active") or 0)
    tax_cur = int(sc.get("tax_current") if "tax_current" in sc else len(model.get("tax_arrears") or []))
    bk_cur = int(sc.get("bankruptcy_current") if "bankruptcy_current" in sc else len(model.get("bankruptcy") or []))
    enf_tot = int(sc.get("enforcement_total") if "enforcement_total" in sc else (lit_map.get("被执行人") or 0))
    enf_cur = int(sc.get("enforcement_current") if "enforcement_current" in sc else enf_tot)
    enf_hist = int(sc.get("enforcement_historical") or 0)
    pen_cur = int(sc.get("penalties_current") or 0)
    pen_hist = int(sc.get("penalties_historical") or 0)
    ano_act = int(sc.get("anomalies_active") or 0)
    ano_hist = int(sc.get("anomalies_historical") or 0)

    probe_result = probe_result or {}
    sub_contagion = list(probe_result.get("subsidiary_contagion") or []) if deep_probe_enabled else []
    rel_cps = list(probe_result.get("related_counterparties") or []) if deep_probe_enabled else []
    ch_snap = dict(probe_result.get("channel_snapshot") or {}) if deep_probe_enabled else {}

    gate = evaluate_dd_dual_gate(
        dt_obj,
        upstream_score=up_score,
        upstream_level=up_level,
        upstream_reasons=upstream_reasons,
        subsidiary_contagion=sub_contagion,
        subject_confirmed=bool(model.get("subject_confirmed", True)),
        deep_probe_enabled=bool(deep_probe_enabled),
    )
    deviation = gate["score_reality_deviation"]

    # Cross-domain contradictions mapped by Dual-Track recency!
    contradictions: List[Dict[str, str]] = []

    if sx_cnt > 0 or xg_cnt > 0 or sv_cur > 0 or tax_cur > 0 or bk_cur > 0 or enf_cur >= 5:
        lat_enf = sc.get("enforcement_latest_current") or ""
        contradictions.append({
            "rule_id": "DD-R01",
            "title": "当前存续与近12个月的重大风险",
            "dimension_a": f"在营状态：{identity.get('经营状态', '-')}",
            "dimension_b": (
                f"失信({sx_cnt}) / 限高({xg_cnt}) / 近12月被执行({enf_cur}"
                + (f", 最新 {lat_enf}" if lat_enf else "")
                + f") / 近12月欠税({tax_cur}) / 破产({bk_cur})"
            ),
            "severity": "Red Flag",
            "disposition": "重大交易风险。取得全部清偿结案、撤销限高及完税证明前，建议暂缓放款和交割",
        })
    elif 1 <= enf_cur <= 4:
        lat_enf = sc.get("enforcement_latest_current") or ""
        contradictions.append({
            "rule_id": "DD-R01",
            "title": "需核验近12个月新增被执行记录的履行进展",
            "dimension_a": f"当前失信(0) / 限高(0)，经营状态：{identity.get('经营状态', '-')}",
            "dimension_b": f"近12月新增被执行 {enf_cur} 条" + (f"（最新 {lat_enf}）" if lat_enf else "") + f"；历史被执行 {enf_hist} 条",
            "severity": "交割先决条件(CP)",
            "disposition": "建议将近12个月执行案件的结案或和解证明列为交割先决条件",
        })

    if deviation.get("triggered"):
        contradictions.append({
            "rule_id": "DD-R03",
            "title": "上游模型高评分与近12个月底层风险严重背离" if deviation.get("severity") == "严重背离" else "上游模型高评分与近12个月局部执行提示背离",
            "dimension_a": f"上游模型评分 {up_score if up_score is not None else '-'}（{up_level or '低风险'}）",
            "dimension_b": deviation.get("headline", "-"),
            "severity": "Red Flag" if deviation.get("severity") == "严重背离" else "交割先决条件(CP)",
            "disposition": (
                "禁止仅凭模型高分或国企/龙头属性免除司法核验，须逐案调取近12个月执行及子公司涉诉卷宗测算或有负债"
                if deep_probe_enabled
                else "禁止仅凭模型高分或国企/龙头属性免除司法核验，须逐案调取近12个月执行卷宗测算或有负债"
            ),
        })

    if (pat_total >= 5 or rec_jobs >= 5) and (mortgages or ip_pledges or enf_cur >= 5):
        contradictions.append({
            "rule_id": "DD-R02",
            "title": "研发扩张 / 扩招活跃度与资产抵质押或高频被执行冲突",
            "dimension_a": f"专利 {pat_total} 件 / 在招岗位 {rec_jobs} 个",
            "dimension_b": f"动产抵押 {len(mortgages)} 笔 / 知产出质 {len(ip_pledges)} 笔 / 近12月被执行 {enf_cur} 条",
            "severity": "交割先决条件(CP)",
            "disposition": "查验主债权合同、核心设备与发明专利权属限制清单及解押安排作为交割先决条件",
        })

    if enf_cur == 0 and enf_hist > 0:
        hist_lat = sc.get("enforcement_latest_historical") or ""
        contradictions.append({
            "rule_id": "DD-R04",
            "title": "仅有12个月前的被执行记录",
            "dimension_a": "近12个月新增被执行 0 条、失信 0 条、限高 0 条",
            "dimension_b": f"12个月前历史被执行 {enf_hist} 条" + (f"（最新历史立案 {hist_lat}）" if hist_lat else ""),
            "severity": "持续监控项",
            "disposition": "按常规流程核验历史案件的结案材料",
        })

    abn_subs = [
        _s(inv.get("被投资企业") or inv.get("name"))
        for inv in investments
        if any(k in _s(inv.get("经营状态")) for k in ("注销", "吊销", "停业", "清算"))
    ]
    if abn_subs:
        contradictions.append({
            "rule_id": "DD-R05",
            "title": "对外投资序列含非存续/已注销主体",
            "dimension_a": f"对外投资列表核查 {len(investments)} 家",
            "dimension_b": f"含非存续/注销主体 {len(abn_subs)} 家（{'、'.join(abn_subs[:3])}）",
            "severity": "持续监控项",
            "disposition": "交易交割基准日前核对合并报表范围，明确是否需先行剥离清算历史主体",
        })

    if pen_cur > 0 or ano_act > 0:
        contradictions.append({
            "rule_id": "DD-R08",
            "title": "当前在列经营异常或近12个月新增行政处罚",
            "dimension_a": f"主体经营状态：{identity.get('经营状态', '-')}",
            "dimension_b": f"近12月行政处罚 {pen_cur} 条（历史 {pen_hist}） / 当前在列异常 {ano_act} 条（已移出 {ano_hist}）",
            "severity": "交割先决条件(CP)",
            "disposition": "交割前须取得最新整改完结及移出异常名录证明，并由原股东出具合规兜底承诺",
        })
    elif pen_hist > 0 or ano_hist > 0:
        contradictions.append({
            "rule_id": "DD-R08",
            "title": "历史行政处罚与已移出经营异常背景核备",
            "dimension_a": "近12个月无新增处罚且当前无在列异常",
            "dimension_b": f"12个月前历史行政处罚 {pen_hist} 条 / 历史已移出异常 {ano_hist} 条",
            "severity": "持续监控项",
            "disposition": "保留历史合规底稿归档，不作为当前交易阻断项",
        })

    active_contagion_subs = [s for s in sub_contagion if s.get("has_contagion")]
    if active_contagion_subs:
        p0_list = [s for s in active_contagion_subs if str(s.get("contagion_tier") or "").startswith("P0")]
        dev_subs = [s["name"] for s in active_contagion_subs if s.get("score_deviation")]
        bad_names = [f"{s['name']}({s.get('risk_flags', '-')})" for s in active_contagion_subs[:3]]
        contradictions.append({
            "rule_id": "DD-R06",
            "title": "核心子公司当前/近12个月风险传导预警" + ("（含高分背离）" if dev_subs else ""),
            "dimension_a": f"按资本优先级穿透 {len(sub_contagion)} 家核心子公司",
            "dimension_b": f"{len(active_contagion_subs)} 家触发活跃传导（P0 高危 {len(p0_list)} 家）：{'；'.join(bad_names)}",
            "severity": "Red Flag" if p0_list else "交割先决条件(CP)",
            "disposition": "将 P0/P1 问题子公司纳入合并报表风险隔离、对外担保穿透及交割前剥离/赔偿承诺范围",
        })

    if rel_cps:
        contradictions.append({
            "rule_id": "DD-R07",
            "title": "上下游或招投标对手方存在隐性股权/高管关联线索",
            "dimension_a": f"关联对方共 {len(rel_cps)} 家",
            "dimension_b": f"例：{'、'.join(r['counterparty'] for r in rel_cps[:2])}",
            "severity": "Red Flag" if any(r.get("severity") == "高关注" for r in rel_cps) else "交割先决条件(CP)",
            "disposition": "核查标的公司收入真实性、客户/供应商独立性及关联交易定价公允性，必要时列入关联交易规范 CP",
        })

    red_cnt = sum(1 for c in contradictions if c["severity"] == "Red Flag")
    cp_cnt = sum(1 for c in contradictions if "CP" in c["severity"])
    post_cnt = sum(1 for c in contradictions if "监控" in c["severity"])
    contagion_cnt = len(active_contagion_subs)

    return {
        "dry_run": False,
        "deep_probe_enabled": bool(deep_probe_enabled),
        "summary_kpis": {
            "contradiction_count": len(contradictions),
            "red_flags": red_cnt,
            "cp_conditions": cp_cnt,
            "post_closing_items": post_cnt,
            "probed_subsidiaries": int(probe_result.get("probed_subsidiaries") or len(sub_contagion)) if deep_probe_enabled else 0,
            "contagion_alerts": contagion_cnt if deep_probe_enabled else 0,
            "p0_subsidiaries": gate["subsidiary_tiers"]["p0_high"] if deep_probe_enabled else 0,
            "related_counterparties": len(rel_cps) if deep_probe_enabled else 0,
        },
        "gate_decision": gate,
        "score_reality_deviation": deviation,
        "contradictions": contradictions,
        "subsidiary_contagion": sub_contagion,
        "related_counterparties": rel_cps,
        "channel_snapshot": ch_snap,
        "probe_errors": list(probe_result.get("errors") or []) if deep_probe_enabled else [],
        "methodology": (
            "严格区分当前存续/近12个月新增风险与12个月前历史记录，结合评分-现实背离检验、按资本优先级筛选核心子公司传导穿透及标讯/渠道对手方关联排查。"
            if deep_probe_enabled
            else "严格区分当前存续/近12个月新增风险与12个月前历史记录，结合评分与实际记录核验，聚焦目标主体工商、股权、司法与合规核查。"
        ),
    }
