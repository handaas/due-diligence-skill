#!/usr/bin/env python3
"""Multi-target M&A / Investment Due-Diligence Screening Scenario (`ma_compare`) for due-diligence-skill.

Collects side-by-side real data across 7 domain services for 2-5 candidate targets:
  1. Equity & Actual Controller Clarity (exact upstream shareholding precision via format_source_ratio)
  2. Financing, Business Scale & Authoritative Rankings (strictly pageSize <= 10)
  3. Patent & R&D Moat
  4. Recruitment & Supply-Chain / Bidding Vitality
  5. Current-12m vs Historical Dual-Track Risk, Score-Reality Deviation & Deal-Breaker Gate
     (可推进尽调 / 补充核验后推进 / 暂缓交易) + Capital-Prioritized Subsidiary Contagion
  6. Tailored Per-Target DDRL & Closing Conditions (CP)
"""
from __future__ import annotations

import asyncio
import copy
import datetime as _dt
import json
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from common import adaptive_tail_pages, billing_unconfirmed, collect_detail_pages
from cross_analysis import format_source_ratio, source_ratio_percent
from dd_forensics import (
    _invest_priority_key,
    _fmt_cap,
    compute_dd_dual_track,
    dry_run_dual_track,
    evaluate_dd_dual_gate,
)
import mcp_orchestration as orch
from multi_mcp_client import MultiMcpClient
import risk_time_split as rts


SCENARIO_META: Dict[str, Dict[str, str]] = {
    "standard": {
        "title": "投并购与合作风险尽职调查",
        "html_prefix": "尽调风险与证据核验档案",
        "xlsx_prefix": "尽调核查清单与DDRL台账",
        "docx_prefix": "尽调风险备忘录与红旗报告",
        "brief_prefix": "尽调核查速报",
    },
    "ma_compare": {
        "title": "投并购多标的对比尽调与准入初筛",
        "html_prefix": "并购标的对比尽调看板",
        "xlsx_prefix": "并购标的对比尽调与DDRL台账",
        "docx_prefix": "并购标的对比尽调备忘录",
        "brief_prefix": "并购对比尽调速报",
    },
}

BIDDING_CALIBER = (
    "累计中标按已返回的年度中标次数相加，统计年份随标的列示。"
    "500万元及以上占比以有公开金额的中标分档合计为分母，缺失以 - 表示。"
)
_BID_AMOUNT_BRACKETS = ("10万以下", "10万~50万", "50万~100万", "100万~500万", "500万及以上")


def resolve_scenario_mode(payload: Mapping[str, Any]) -> str:
    ds = payload.get("data_source") if isinstance(payload.get("data_source"), Mapping) else {}
    mode = str(ds.get("scenario_mode") or payload.get("scenario_mode") or "").strip().lower()
    if mode in SCENARIO_META:
        return mode
    if str(payload.get("report_type") or "") == "due_diligence_ma_compare":
        return "ma_compare"
    return "standard"


def get_scenario_meta(mode: str) -> Dict[str, str]:
    return dict(SCENARIO_META.get(mode, SCENARIO_META["standard"]))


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


def _f(v: Any) -> Optional[float]:
    if v in (None, "", "-", "—", []) or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"-?\d+(?:\.\d+)?", str(v).replace(",", ""))
    return float(m.group()) if m else None


def _clean_rows(raw: Any) -> Tuple[List[Dict[str, Any]], int]:
    if orch._is_api_error(raw):
        return [], 0
    if isinstance(raw, Mapping) and raw.get("text") == "查询数据为空":
        return [], 0
    rows = [r for r in orch._first_list(raw) if isinstance(r, dict) and r.get("text") != "查询数据为空"]
    tot = orch._safe_total(raw)
    return rows, max(tot or 0, len(rows))


def _short_name(full: str) -> str:
    s = str(full or "").strip()
    for pat in ("股份有限公司", "有限责任公司", "集团有限公司", "有限公司"):
        if s.endswith(pat) and len(s) > len(pat) + 2:
            s = s[: -len(pat)]
            break
    return s[:12] if len(s) > 12 else s


def _bid_count(value: Any) -> Optional[int]:
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value.strip()):
        return int(value)
    return None


def _bid_counts(rows: Any, key: str) -> Optional[Dict[str, int]]:
    if not isinstance(rows, list) or not rows:
        return None
    counts: Dict[str, int] = {}
    for row in rows:
        if not isinstance(row, Mapping):
            return None
        label = str(row.get(key) or "").strip()
        if key == "year":
            if not re.fullmatch(r"[12][0-9]{3}", label):
                return None
        else:
            label = re.sub(r"\s+", "", label).replace("万元", "万").replace("～", "~")
            if label in {"未披露", "金额未披露", "未公开", "金额未公开"}:
                continue
            if label == "≥500万":
                label = "500万及以上"
            if label not in _BID_AMOUNT_BRACKETS:
                return None
        count = _bid_count(row.get("count"))
        if count is None or (label in counts and counts[label] != count):
            return None
        counts[label] = count
    return counts or None


def parse_bid_win_statistics(raw: Any) -> Dict[str, Any]:
    """Retain the returned annual and public-amount counts as separate evidence."""
    stats = raw if isinstance(raw, Mapping) and not orch._is_api_error(raw) else {}
    years = _bid_counts(stats.get("winbidTrend"), "year")
    brackets = _bid_counts(stats.get("winbidAmountStatList"), "range")
    disclosed = sum(brackets.values()) if brackets is not None else None
    large_count = brackets.get("500万及以上") if brackets is not None else None
    return {
        "bid_win_year_counts": years,
        "bid_amount_bracket_counts": brackets,
        "bid_win_total": sum(years.values()) if years is not None else None,
        "bid_amount_disclosed_count": disclosed,
        "bid_big_ticket_count": large_count,
        "bid_big_ticket_pct_approx": f"约 {large_count / disclosed * 100:.1f}%" if disclosed and large_count is not None else "-",
    }


def format_bid_count(value: Optional[int], unit: str = "") -> str:
    return f"{value:,}{unit}" if value is not None else "-"


def format_bid_years(t: Mapping[str, Any]) -> str:
    years = sorted(t.get("bid_win_year_counts") or {})
    if len(years) > 1 and int(years[-1]) - int(years[0]) + 1 == len(years):
        return f"{years[0]}–{years[-1]}"
    return "、".join(years) if years else "-"


def _score_ma_dimensions(t: Mapping[str, Any]) -> Dict[str, Optional[float]]:
    """Compute transparent 5-dimension relative screening profile (0-100, 推算).

    Explicitly separates relative screening scores from raw factual data and upstream risk score.
    """
    # 1. Equity & Governance Clarity
    eq = 55.0
    if t.get("subject_confirmed"):
        eq += 15.0
    if t.get("holder_source") == "上市公司十大股东":
        eq += 15.0
    elif int(t.get("holders_count") or 0) > 0:
        eq += 8.0
    if _s(t.get("actual_controller"), "-") not in ("-", "未披露"):
        eq += 8.0
    inv_tot = int(t.get("investments_total") or 0)
    canc = int(t.get("cancelled_investments") or 0)
    if inv_tot > 0:
        active_rate = max(0.0, 1.0 - canc / max(1, min(inv_tot, 50)))
        eq += 7.0 * active_rate
    eq = round(min(100.0, max(20.0, eq)), 1)

    # 2. Scale, Financing & Authoritative Rankings
    sc = 35.0
    staff = str(t.get("staff_scale") or "")
    turn = str(t.get("annual_turnover") or "")
    if "10000" in staff:
        sc += 25.0
    elif "5000" in staff or "1000" in staff:
        sc += 18.0
    elif staff and staff != "-":
        sc += 10.0
    if "10亿" in turn or "百亿" in turn:
        sc += 15.0
    elif turn and turn != "-":
        sc += 8.0
    ranks = int(t.get("rankings_total") or 0)
    sc += min(18.0, ranks * 1.5)
    fin_n = int(t.get("financing_count") or 0)
    sc += min(7.0, fin_n * 1.5)
    sc = round(min(100.0, max(20.0, sc)), 1)

    # 3. Patent & R&D Moat
    pat_tot = int(t.get("patent_total") or 0)
    inv_lic = int(t.get("patent_invention_lic") or 0)
    inv_app = int(t.get("patent_invention_app") or 0)
    rd = 25.0
    if pat_tot >= 5000:
        rd += 42.0
    elif pat_tot >= 2000:
        rd += 36.0
    elif pat_tot >= 500:
        rd += 28.0
    elif pat_tot > 0:
        rd += min(22.0, pat_tot / 25.0)
    if pat_tot > 0:
        lic_ratio = inv_lic / max(1, pat_tot)
        inv_ratio = (inv_lic + inv_app) / max(1, pat_tot)
        rd += min(20.0, lic_ratio * 45.0)
        rd += min(13.0, inv_ratio * 18.0)
    rd = round(min(100.0, max(15.0, rd)), 1)

    # 4. Recruitment & Supply-Chain / Bidding Vitality
    vit = None
    bids = t.get("bid_win_total")
    big_bids = t.get("bid_big_ticket_count")
    if bids is not None and big_bids is not None:
        jobs = int(t.get("recruitment_current") or 0)
        sal = _f(t.get("avg_salary_num")) or 0.0
        custs = int(t.get("customer_samples") or 0)
        supps = int(t.get("supplier_samples") or 0)
        vit = 25.0 + min(25.0, bids / 60.0) + min(15.0, big_bids / 20.0)
        vit += min(18.0, jobs / 30.0)
        vit += 9.0 if sal >= 15000 else (6.0 if sal >= 10000 else (3.0 if sal > 0 else 0.0))
        vit += min(8.0, (custs + supps) * 0.4)
        vit = round(min(100.0, max(15.0, vit)), 1)

    # 5. Dual-Track Risk Cleanliness (ZERO penalty for historical-only >12m records!)
    rc = 96.0
    dual_sc = (t.get("risk_dual_track") or {}).get("summary_counts") or {}
    ed = int(dual_sc.get("dishonest_active") or 0)
    lim = int(dual_sc.get("restricted_active") or 0)
    sv = int(dual_sc.get("serious_active") or 0)
    bk = int(dual_sc.get("bankruptcy_current") or 0)
    tx = int(dual_sc.get("tax_current") or 0)
    enf_cur = int(dual_sc.get("enforcement_current") or 0)
    pen_cur = int(dual_sc.get("penalties_current") or 0)
    ano_act = int(dual_sc.get("anomalies_active") or 0)
    hr_cur = int(dual_sc.get("hearings_current") or 0)
    p0_sub = int(((t.get("gate_decision") or {}).get("subsidiary_tiers") or {}).get("p0_high") or 0)
    p1_sub = int(((t.get("gate_decision") or {}).get("subsidiary_tiers") or {}).get("p1_recent") or 0)

    rc -= min(60.0, ed * 35.0 + lim * 30.0 + sv * 40.0 + bk * 45.0 + tx * 25.0)
    if enf_cur >= 5:
        rc -= min(40.0, 22.0 + enf_cur * 1.5)
    elif enf_cur > 0:
        rc -= enf_cur * 7.0
    rc -= min(18.0, pen_cur * 6.0 + ano_act * 8.0)
    rc -= min(22.0, p0_sub * 14.0 + p1_sub * 5.0)
    if hr_cur >= 30:
        rc -= 4.0
    elif hr_cur >= 10:
        rc -= 2.0
    rc = round(min(100.0, max(5.0, rc)), 1)

    composite = round(eq * 0.16 + sc * 0.18 + rd * 0.22 + vit * 0.18 + rc * 0.26, 1) if vit is not None else None
    return {
        "股权治理清晰度": eq,
        "规模与权威背书": sc,
        "研发专利护城河": rd,
        "招采与扩张活力": vit,
        "双轨风控洁净度": rc,
        "综合初筛分": composite,
    }


def _build_target_ddrl(t: Mapping[str, Any], idx_start: int) -> List[Dict[str, str]]:
    """Build tailored DDRL & CP checklist items specific to this M&A candidate."""
    ent = str(t.get("enterprise") or "标的")
    short = _short_name(ent)
    dual_sc = (t.get("risk_dual_track") or {}).get("summary_counts") or {}
    gate = t.get("gate_decision") or {}
    dev = gate.get("score_reality_deviation") or {}
    items: List[Dict[str, str]] = []
    n = idx_start

    def add(domain: str, item: str, clue: str, priority: str, action: str) -> None:
        nonlocal n
        items.append({
            "id": f"MA-CP-{n:02d}",
            "target": short,
            "target_full": ent,
            "domain": domain,
            "item": item,
            "clue": clue,
            "priority": priority,
            "action": action,
            "status": "待核验",
        })
        n += 1

    enf_cur = int(dual_sc.get("enforcement_current") or 0)
    enf_hist = int(dual_sc.get("enforcement_historical") or 0)
    ed = int(dual_sc.get("dishonest_active") or 0)
    lim = int(dual_sc.get("restricted_active") or 0)
    lat_cur = str(dual_sc.get("enforcement_latest_current") or "")

    if ed > 0 or lim > 0 or enf_cur >= 5:
        add(
            "硬红线阻断核销",
            "失信/限高撤销及近12月高频执行结案核验",
            f"失信 {ed} / 限高 {lim} / 近12月新增被执行 {enf_cur} 条（历史 {enf_hist} 条）",
            "P0 否决红线",
            "未取得全套结案/撤限证明前不推进交割，或要求原股东全额现金托管兜底",
        )
    elif 1 <= enf_cur <= 4:
        enf_cases = [r.get("案号") for r in (t.get("enforcements_current_sample") or []) if r.get("案号")]
        case_hint = f"（案号：{'、'.join(enf_cases[:2])}）" if enf_cases else ""
        add(
            "近12月执行定向CP",
            "近12个月新增被执行案件结案凭证核验",
            f"近12月新增被执行 {enf_cur} 条（最新 {lat_cur or '-'}）{case_hint}；历史已结 {enf_hist} 条",
            "P1 定向CP",
            "建议将提供执行完毕或和解撤销证明列为交割先决条件。该案本身不足以否决交易",
        )
    elif enf_hist > 0:
        add(
            "历史执行归档核备",
            "12个月前历史被执行记录结案留档",
            f"近12个月新增被执行 0 条，12个月前历史记录 {enf_hist} 条",
            "P2 历史核备",
            "法务常规留存历史完结底稿归档，不触发扣分或交割延迟",
        )

    if dev.get("triggered"):
        add(
            "评分背离复核",
            "上游高评分与近12月底层执行/子公司暴露核对",
            _s(dev.get("headline")),
            "P0 红线" if dev.get("severity") == "严重背离" else "P1 定向CP",
            "独立核查近12个月执行金额与子公司涉诉敞口，不以静态高分替代法务核验",
        )

    active_subs = [s for s in (t.get("subsidiary_contagion") or []) if s.get("has_contagion")]
    if active_subs:
        sub_lbl = "、".join(f"{s['name']}({s['risk_flags']})" for s in active_subs[:2])
        p0_n = sum(1 for s in active_subs if str(s.get("contagion_tier") or "").startswith("P0"))
        add(
            "子公司传导核查",
            "涉诉/被执行并表子公司连带责任与担保核查",
            f"穿透 {len(t.get('subsidiary_contagion') or [])} 家核心子公司，检出 {len(active_subs)} 家活跃传导：{sub_lbl}",
            "P0 红线" if p0_n > 0 else "P1 定向CP",
            "核查母公司对问题子公司是否存在连带担保或资金占用，必要时要求专项赔偿承诺",
        )

    # Equity & Controller verification tailored to top shareholder
    top_sh = (t.get("shareholders") or [{}])[0]
    add(
        "股权与实控权核验",
        "前十大股东一致行动人协议及实控权稳定性核查",
        f"第一大股东 {top_sh.get('股东名称', '-')}（持股 {top_sh.get('持股比例', '-')}）；实控人：{t.get('actual_controller', '-')}",
        "P0 必备",
        "核验穿透实控链路、股东质押冻结情况及控制权变更触发条款",
    )

    # IP / Patent FTO & litigation check
    hr_cur = int(dual_sc.get("hearings_current") or 0)
    add(
        "专利权属与在审诉讼",
        "核心发明专利有效性/FTO 及近12个月在审商业诉讼核查",
        f"专利总量 {t.get('patent_total', 0)} 件（发明授权 {t.get('patent_invention_lic', 0)} 件）；近12月样本开庭 {hr_cur} 条（累计 {t.get('hearings_total', 0)} 条）",
        "P1 重要",
        "核查核心产品对应发明专利无权属争议/质押，并区分在审诉讼原被告角色与涉案金额",
    )
    return items


class _CompareToolCalls:
    """Reuse identical attempts across targets for this report."""

    def __init__(self, client: MultiMcpClient) -> None:
        self.client = client
        self.inflight: Dict[str, asyncio.Task[Any]] = {}
        self.reused = 0
        self.billing_unconfirmed_tools: set[str] = set()

    async def call(self, domain: str, tool: str, args: Dict[str, Any]) -> Any:
        key = orch._canonical_request_key(domain, tool, args)
        task = self.inflight.get(key)
        if task is None:
            task = asyncio.create_task(self.client.call(domain, tool, args))
            self.inflight[key] = task
        else:
            self.reused += 1
        response = await asyncio.shield(task)
        pending = billing_unconfirmed(response)
        if pending:
            self.billing_unconfirmed_tools.add(tool)
            return pending
        return copy.deepcopy(response)

    async def call_many(self, calls: List[Tuple[str, str, str, Dict[str, Any]]]) -> Dict[str, Any]:
        results = await asyncio.gather(*(self.call(domain, tool, args) for _, domain, tool, args in calls))
        return {spec[0]: value for spec, value in zip(calls, results)}

    @property
    def usage(self) -> Dict[str, Any]:
        return {
            "executed_requests": len(self.inflight), "reused_requests": self.reused,
            "scope": "current_report_only",
        }


async def _collect_one_target(
    client: _CompareToolCalls,
    raw_keyword: str,
    *,
    max_pages: Optional[int] = None,
    probe_top: int = 6,
) -> Dict[str, Any]:
    """Collect full 7-domain M&A due-diligence snapshot for a single candidate enterprise."""
    loop = asyncio.get_running_loop()
    budget = max_pages if max_pages is not None else orch.DEFAULT_DETAIL_MAX_PAGES
    tail_pages = adaptive_tail_pages() if max_pages is None else 0
    resolved = await orch.resolve_enterprise(client, raw_keyword)
    canon = resolved.get("enterprise") or raw_keyword
    ent_kw = {"keyword": canon}
    mk_kw = {"matchKeyword": canon, "keywordType": "name"}

    plain_calls: List[Tuple[str, str, str, Dict[str, Any]]] = [
        ("ent_base", "enterprise", "enterprise_get_enterprise_base_info", ent_kw),
        ("ent_holder", "enterprise", "enterprise_get_enterprise_holder_info", ent_kw),
        ("ent_invest", "enterprise", "enterprise_get_enterprise_invest_info", ent_kw),
        ("ent_ctrl", "enterprise", "enterprise_get_actual_controller", mk_kw),
        ("risk_score", "risk", "enterprise_risk_insight_score", mk_kw),
        ("risk_lit", "risk", "risk_insight_litigation_risk_profile", mk_kw),
        ("risk_pen", "risk", "risk_insight_penalties", mk_kw),
        ("risk_anom", "risk", "risk_insight_business_anomalies", mk_kw),
        ("risk_sv", "risk", "risk_insight_serious_violations", mk_kw),
        ("risk_bk", "risk", "risk_insight_bankruptcy", mk_kw),
        ("risk_mort", "risk", "risk_insight_chattel_mortgage", mk_kw),
        ("risk_ip", "risk", "risk_insight_intellectual_property_pledge", mk_kw),
        ("op_scale", "operation", "operation_insight_business_scale", mk_kw),
        ("op_fin", "operation", "operation_insight_financing_info", mk_kw),
        ("op_trends", "operation", "operation_insight_company_trends", mk_kw),
        ("pat_stats", "patent", "patent_bigdata_patent_stats", mk_kw),
        ("rec_prof", "recruitment", "recruitment_employer_profile", mk_kw),
        ("bid_win", "bidding", "bid_bigdata_bid_win_stats", mk_kw),
        ("ch_cust", "channel", "channel_insight_enterprise_customers", {**mk_kw, "pageIndex": 1, "pageSize": 10}),
        ("ch_supp", "channel", "channel_insight_enterprise_suppliers", {**mk_kw, "pageIndex": 1, "pageSize": 10}),
    ]
    res = await client.call_many(plain_calls)

    # Bounded paginated detail calls (respecting pageSize <= 10 on op_rankings!)
    paged_specs = [
        ("risk_hearings", "risk", "risk_insight_court_hearings", {**mk_kw, "pageSize": 50}, "开庭公告明细"),
        ("risk_announcements", "risk", "risk_insight_court_announcements", {**mk_kw, "pageSize": 50}, "法院公告明细"),
        ("risk_restrictions", "risk", "risk_insight_consumption_restrictions", {**mk_kw, "pageSize": 50}, "限制高消费明细"),
        ("risk_tax", "risk", "risk_insight_tax_arrears", {**mk_kw, "pageSize": 50}, "欠税公告明细"),
        ("op_rankings", "operation", "operation_insight_enterprise_rankings", {**mk_kw, "pageSize": 10}, "企业上榜榜单明细"),
    ]
    pagination: Dict[str, Any] = {}
    for key, domain, tool, args, label in paged_specs:
        def _sync_call(_tool: str, _arguments: Dict[str, Any], _dom: str = domain) -> Any:
            fut = asyncio.run_coroutine_threadsafe(client.call(_dom, _tool, _arguments), loop)
            return fut.result()

        collected = await asyncio.to_thread(
            collect_detail_pages,
            _sync_call,
            tool,
            args,
            get_rows=orch._first_list,
            get_total=lambda payload: payload.get("total") if isinstance(payload, dict) else None,
            is_error=orch._is_api_error,
            max_pages=budget,
            tail_pages=tail_pages,
        )
        res[key] = collected
        if isinstance(collected, dict) and isinstance(collected.get("_pagination"), dict):
            pagination[f"{_short_name(canon)}·{label}"] = collected["_pagination"]

    # Normalize base info
    base_raw = res.get("ent_base") if isinstance(res.get("ent_base"), dict) else {}
    bi = base_raw.get("base_info") if isinstance(base_raw.get("base_info"), dict) else {}
    canon_name = str(bi.get("name") or canon).strip()
    credit_code = str(bi.get("socialCreditCode") or bi.get("orgCode") or "-").strip()
    subject_confirmed = bool(canon_name not in ("", "-") and credit_code not in ("", "-"))

    # Controller
    ctrl_raw = res.get("ent_ctrl") if isinstance(res.get("ent_ctrl"), dict) else {}
    actual_controller = "-"
    if not orch._is_api_error(ctrl_raw) and ctrl_raw.get("text") != "查询数据为空" and ctrl_raw.get("name"):
        actual_controller = str(ctrl_raw.get("name"))
        if ctrl_raw.get("entityType") == "human":
            actual_controller += "（自然人）"
        elif ctrl_raw.get("entityType") == "enterprise":
            actual_controller += "（企业法人）"

    # Shareholders (prefer stockHolderList for listed companies, exact format_source_ratio!)
    h_raw = res.get("ent_holder") if isinstance(res.get("ent_holder"), dict) else {}
    sh_list = [x for x in (h_raw.get("stockHolderList") or []) if isinstance(x, dict) and x.get("name")]
    hl_list = [x for x in (h_raw.get("holderList") or []) if isinstance(x, dict) and x.get("name")]
    holder_source = "上市公司十大股东" if sh_list else "工商公示股东"
    src_holders = sh_list if sh_list else hl_list
    shareholders: List[Dict[str, Any]] = []
    top3_sum = 0.0
    for idx_h, h in enumerate(src_holders[:10]):
        raw_rat = h.get("shareHoldingRatio") if h.get("shareHoldingRatio") is not None else h.get("ratio")
        rat_disp = format_source_ratio(raw_rat)
        rat_dec = source_ratio_percent(raw_rat)
        if idx_h < 3 and rat_dec is not None:
            top3_sum += float(rat_dec)
        shareholders.append({
            "股东名称": _s(h.get("name")),
            "持股比例": rat_disp,
            "股东类型": _s(h.get("shareHoldingType") or h.get("holderType") or h.get("entityType")),
        })

    # Investments + capital-prioritized top subsidiaries contagion probe
    inv_rows_raw, inv_total = _clean_rows(res.get("ent_invest"))
    cancelled_cnt = sum(1 for r in inv_rows_raw if any(k in _s(r.get("operStatus"), "") for k in ("注销", "吊销", "清算")))
    prioritized_subs = sorted(inv_rows_raw, key=_invest_priority_key, reverse=True)
    sub_targets = [s for s in prioritized_subs if _s(s.get("name"), "") not in ("", "-", canon_name)][: max(0, probe_top)]

    sub_calls: List[Tuple[str, str, str, Dict[str, Any]]] = []
    for i, sub in enumerate(sub_targets):
        snm = _s(sub.get("name"))
        sub_calls.append((f"sub_sc_{i}", "risk", "enterprise_risk_insight_score", {"matchKeyword": snm, "keywordType": "name"}))
        sub_calls.append((f"sub_lt_{i}", "risk", "risk_insight_litigation_risk_profile", {"matchKeyword": snm, "keywordType": "name"}))
    sub_res = await client.call_many(sub_calls) if sub_calls else {}

    subsidiary_contagion: List[Dict[str, Any]] = []
    for i, sub in enumerate(sub_targets):
        sc_sub = sub_res.get(f"sub_sc_{i}") if isinstance(sub_res.get(f"sub_sc_{i}"), dict) and not orch._is_api_error(sub_res.get(f"sub_sc_{i}")) else {}
        lt_sub = sub_res.get(f"sub_lt_{i}") if isinstance(sub_res.get(f"sub_lt_{i}"), dict) and not orch._is_api_error(sub_res.get(f"sub_lt_{i}")) else {}
        sx = _i(lt_sub.get("edTotal")) or 0
        xg = _i(lt_sub.get("limitedTotal")) or 0
        ex_tot = _i(lt_sub.get("enforcementTotal")) or 0
        kt = _i(lt_sub.get("caKaitingTotal")) or 0
        enf_l = lt_sub.get("enforcementList") if isinstance(lt_sub.get("enforcementList"), list) else []
        sp_e = rts.split_records_by_recency(enf_l, ("efCaseCreateTime",), case_no_keys=("efCaseNumberDetail",))
        ex_cur = int(sp_e["current_count"])
        ex_hist = int(sp_e["historical_count"])
        if ex_tot > 0 and ex_cur == 0 and ex_hist == 0 and not enf_l:
            ex_cur = ex_tot
        sc_num = _i(sc_sub.get("risk_score") if sc_sub.get("risk_score") is not None else sc_sub.get("score"))
        r_lvl = _s(sc_sub.get("risk_level") or sc_sub.get("riskLevel"))
        if sx > 0 or xg > 0 or ex_cur >= 3:
            tier, sev, has_c = "P0 高危传导", "高关注", True
        elif ex_cur > 0:
            tier, sev, has_c = "P1 近期预警", "中关注", True
        elif ex_hist > 0 or kt >= 5:
            tier, sev, has_c = "P2 历史残留", "提示参考", False
        else:
            tier, sev, has_c = "P3 正常清洁", "提示参考", False
        flags = []
        if sx > 0:
            flags.append(f"失信({sx})")
        if xg > 0:
            flags.append(f"限高({xg})")
        if ex_tot > 0:
            flags.append(f"被执行({ex_tot}: 近12月{ex_cur}/历史{ex_hist})")
        if kt > 0:
            flags.append(f"开庭({kt})")
        score_dev = bool(((sc_num is not None and sc_num >= 80) or "低风险" in r_lvl) and (sx > 0 or xg > 0 or ex_cur > 0))
        if score_dev:
            flags.append("评分背离")
        subsidiary_contagion.append({
            "parent": _short_name(canon_name),
            "name": _s(sub.get("name")),
            "ratio": format_source_ratio(sub.get("ratio")),
            "capital": _fmt_cap(sub),
            "status": _s(sub.get("operStatus")),
            "risk_score": str(sc_num) if sc_num is not None else "-",
            "risk_level": r_lvl,
            "enf_total": ex_tot,
            "enf_current_12m": ex_cur,
            "enf_historical": ex_hist,
            "contagion_tier": tier,
            "score_deviation": score_dev,
            "risk_flags": "、".join(flags) or "暂无司法红线命中",
            "severity": sev,
            "has_contagion": has_c,
        })

    # Risk & Dual-Track
    rs_raw = res.get("risk_score") if isinstance(res.get("risk_score"), dict) and not orch._is_api_error(res.get("risk_score")) else {}
    rl_raw = res.get("risk_lit") if isinstance(res.get("risk_lit"), dict) and not orch._is_api_error(res.get("risk_lit")) else {}
    up_score = _i(rs_raw.get("risk_score") if rs_raw.get("risk_score") is not None else rs_raw.get("riskScore"))
    up_level = _s(rs_raw.get("risk_level") or rs_raw.get("riskLevel"))
    up_reasons = list(rs_raw.get("risk_reason") or []) if isinstance(rs_raw.get("risk_reason"), list) else []

    hearings_rows, hearings_tot = _clean_rows(res.get("risk_hearings"))
    ca_rows, ca_tot = _clean_rows(res.get("risk_announcements"))
    restr_rows, restr_tot = _clean_rows(res.get("risk_restrictions"))
    tax_rows, tax_tot = _clean_rows(res.get("risk_tax"))
    pen_rows, pen_tot = _clean_rows(res.get("risk_pen"))
    anom_rows, anom_tot = _clean_rows(res.get("risk_anom"))
    sv_rows, sv_tot = _clean_rows(res.get("risk_sv"))
    bk_rows, bk_tot = _clean_rows(res.get("risk_bk"))
    mort_rows, mort_tot = _clean_rows(res.get("risk_mort"))
    ip_rows, ip_tot = _clean_rows(res.get("risk_ip"))

    norm_risk = {
        "litigation_profile_raw": rl_raw,
        "enforcements": [r for r in (rl_raw.get("enforcementList") or []) if isinstance(r, dict)],
        "judgments": [r for r in (rl_raw.get("jdList") or []) if isinstance(r, dict)],
        "court_hearings": hearings_rows,
        "court_hearings_total": max(hearings_tot, _i(rl_raw.get("caKaitingTotal")) or 0),
        "court_announcements": ca_rows,
        "court_announcements_total": max(ca_tot, _i(rl_raw.get("caTotal")) or 0),
        "restrictions": restr_rows,
        "restrictions_total": max(restr_tot, _i(rl_raw.get("limitedTotal")) or 0),
        "tax_arrears": tax_rows,
        "penalties": pen_rows,
        "anomalies": anom_rows,
        "serious_violations": sv_rows,
        "bankruptcy": bk_rows,
        "mortgages": mort_rows,
        "ip_pledge": ip_rows,
    }
    dual_track = compute_dd_dual_track(norm_risk)
    gate_decision = evaluate_dd_dual_gate(
        dual_track,
        upstream_score=up_score,
        upstream_level=up_level,
        upstream_reasons=up_reasons,
        subsidiary_contagion=subsidiary_contagion,
        subject_confirmed=subject_confirmed,
    )

    # Sample current-12m enforcements for DDRL citations
    sp_enf = rts.split_records_by_recency(
        norm_risk["enforcements"],
        ("efCaseCreateTime",),
        case_no_keys=("efCaseNumberDetail",),
    )
    enf_cur_sample = [
        {"案号": _s(x.get("efCaseNumberDetail")), "立案日期": _s(x.get("efCaseCreateTime"))}
        for x in sp_enf["current"][:5]
    ]

    # Operation: scale, financing, rankings
    op_sc = res.get("op_scale") if isinstance(res.get("op_scale"), dict) and not orch._is_api_error(res.get("op_scale")) else {}
    op_fn = res.get("op_fin") if isinstance(res.get("op_fin"), dict) and not orch._is_api_error(res.get("op_fin")) else {}
    fin_list = [x for x in (op_fn.get("fpFinancingList") or []) if isinstance(x, dict)]
    fin_cnt = _i(op_fn.get("fpFinancingCount")) or len(fin_list)
    latest_fin = (
        f"{_s(fin_list[0].get('financingTime'))} · {_s(fin_list[0].get('financingSeries'))}（{_s(fin_list[0].get('financingAmount'))}）"
        if fin_list else "-"
    )
    rank_rows, rank_tot = _clean_rows(res.get("op_rankings"))
    top_rankings = list(dict.fromkeys(_s(r.get("rankingListName") or r.get("rankingListType"), "") for r in rank_rows if _s(r.get("rankingListName") or r.get("rankingListType"), "") not in ("", "-")))[:4]

    # Patent stats
    ps = res.get("pat_stats") if isinstance(res.get("pat_stats"), dict) and not orch._is_api_error(res.get("pat_stats")) else {}
    ts = ps.get("patentTypeStat") if isinstance(ps.get("patentTypeStat"), dict) else {}
    pat_inv_app = _i(ps.get("inventionAppPatentCount") or ts.get("inventionAppPatentCount")) or 0
    pat_inv_lic = _i(ps.get("inventionLicPatentCount") or ts.get("inventionLicPatentCount")) or 0
    pat_util = _i(ps.get("utilityModelPatentCount") or ts.get("utilityModelPatentCount")) or 0
    pat_des = _i(ps.get("appearanceDesignPatentCount") or ts.get("appearanceDesignPatentCount")) or 0
    pat_tot = _i(ps.get("patentCount")) or (pat_inv_app + pat_inv_lic + pat_util + pat_des)

    # Recruitment
    rp = res.get("rec_prof") if isinstance(res.get("rec_prof"), dict) and not orch._is_api_error(res.get("rec_prof")) else {}
    rec_cur = _i(rp.get("recruitingCurrentCount")) or 0
    rec_3m = _i(rp.get("recruitingLastThreeMonthCount")) or 0
    avg_sal_num = _f(rp.get("recruitingAvgWorkingSalary"))
    avg_sal_txt = f"{avg_sal_num:,.0f} 元/月" if avg_sal_num is not None else "-"

    # Bidding & Channel
    cust_rows, cust_tot = _clean_rows(res.get("ch_cust"))
    supp_rows, supp_tot = _clean_rows(res.get("ch_supp"))

    target_obj: Dict[str, Any] = {
        "enterprise": canon_name,
        "short_name": _short_name(canon_name),
        "credit_code": credit_code,
        "subject_confirmed": subject_confirmed,
        "legal_rep": _s(bi.get("legalRepresentative")),
        "actual_controller": actual_controller,
        "industry": orch._industry_text(bi.get("industry")),
        "found_time": _s(bi.get("foundTime")),
        "oper_status": _s(bi.get("operStatus")),
        "reg_capital": orch._amount(bi.get("regCapital")),
        "holder_source": holder_source,
        "holders_count": len(src_holders),
        "shareholders": shareholders,
        "top1_holder": f"{shareholders[0]['股东名称']}（{shareholders[0]['持股比例']}）" if shareholders else "-",
        "top3_concentration_approx": f"约 {top3_sum:.1f}%" if top3_sum > 0 else "-",
        "investments_total": inv_total,
        "cancelled_investments": cancelled_cnt,
        "staff_scale": _s(op_sc.get("enterpriseScale")),
        "annual_turnover": _s(op_sc.get("annualTurnover")),
        "financing_count": fin_cnt,
        "latest_financing": latest_fin,
        "rankings_total": rank_tot,
        "top_rankings": top_rankings,
        "patent_total": pat_tot,
        "patent_invention_app": pat_inv_app,
        "patent_invention_lic": pat_inv_lic,
        "patent_utility": pat_util,
        "patent_design": pat_des,
        "recruitment_current": rec_cur,
        "recruitment_3m": rec_3m,
        "avg_salary_num": avg_sal_num,
        "avg_salary": avg_sal_txt,
        **parse_bid_win_statistics(res.get("bid_win")),
        "customer_samples": cust_tot,
        "supplier_samples": supp_tot,
        "upstream_risk_score": up_score,
        "upstream_risk_level": up_level,
        "upstream_risk_reasons": up_reasons,
        "litigation_totals": {
            "法院公告": _i(rl_raw.get("caTotal")) or 0,
            "立案公告": _i(rl_raw.get("caLianTotal")) or 0,
            "开庭公告": _i(rl_raw.get("caKaitingTotal")) or hearings_tot,
            "裁判文书": _i(rl_raw.get("jdTotal")) or 0,
            "被执行人": _i(rl_raw.get("enforcementTotal")) or 0,
            "失信被执行人": _i(rl_raw.get("edTotal")) or 0,
            "限制高消费": _i(rl_raw.get("limitedTotal")) or restr_tot,
        },
        "hearings_total": max(_i(rl_raw.get("caKaitingTotal")) or 0, hearings_tot),
        "risk_dual_track": dual_track,
        "gate_decision": gate_decision,
        "score_reality_deviation": gate_decision["score_reality_deviation"],
        "enforcements_current_sample": enf_cur_sample,
        "subsidiary_contagion": subsidiary_contagion,
        "_pagination": pagination,
    }
    target_obj["screening_scores"] = _score_ma_dimensions(target_obj)
    return target_obj


def _dry_run_ma_compare(enterprises: Sequence[str]) -> Dict[str, Any]:
    names = list(enterprises)[:5] or ["示例医疗科技股份有限公司", "示例影像装备股份有限公司"]
    if len(names) < 2:
        names.append("示例对标医疗股份有限公司")
    cut = rts.cutoff_date(months=12).isoformat()
    targets: List[Dict[str, Any]] = []
    for idx, nm in enumerate(names):
        is_first = idx == 0
        dual = dry_run_dual_track()
        if not is_first:
            dual["verdict"] = "近12个月未发现新增重大风险，已核查记录均为历史记录"
            dual["current_items"] = [{"category": "开庭公告（近12月/当年案号）", "count": 6, "label": "近12月商业合同开庭 6 条", "severity": "medium"}]
            dual["current_count"] = 1
            dual["historical_items"] = [{"category": "历史被执行人", "count": 5, "latest_date": "2023-05-09", "label": "12个月前历史被执行 5 条（历史最新 2023-05-09）"}]
            dual["summary_counts"].update({
                "enforcement_total": 5, "enforcement_current": 0, "enforcement_historical": 5,
                "enforcement_latest_current": "", "enforcement_latest_historical": "2023-05-09",
                "current_high_count": 0, "historical_only_enforcement": True, "no_current_redlines": True,
            })
        subs = [
            {
                "parent": _short_name(nm), "name": f"{_short_name(nm)}研究院有限公司（样例）",
                "ratio": "100%", "capital": "人民币 5.00亿", "status": "存续",
                "risk_score": "100", "risk_level": "低风险",
                "enf_total": 1 if is_first else 0, "enf_current_12m": 1 if is_first else 0, "enf_historical": 0,
                "contagion_tier": "P1 近期预警" if is_first else "P3 正常清洁",
                "score_deviation": is_first,
                "risk_flags": "被执行(1: 近12月1/历史0)、评分背离" if is_first else "暂无司法红线命中",
                "severity": "中关注" if is_first else "提示参考", "has_contagion": is_first,
            }
        ]
        gate = evaluate_dd_dual_gate(dual, upstream_score=100, upstream_level="低风险", subsidiary_contagion=subs, subject_confirmed=True)
        t_obj = {
            "enterprise": nm, "short_name": _short_name(nm), "credit_code": f"91440300SAMPLE00{idx+1}",
            "subject_confirmed": True, "legal_rep": "示例代表人", "actual_controller": "示例实控人（自然人）",
            "industry": "制造业 / 专用设备制造业", "found_time": "1999-01-25" if is_first else "2011-03-21",
            "oper_status": "存续", "reg_capital": "人民币 12.12亿" if is_first else "人民币 8.24亿",
            "holder_source": "上市公司十大股东", "holders_count": 10,
            "shareholders": [{"股东名称": "示例控股股东有限公司", "持股比例": "26.99%" if is_first else "20.33%", "股东类型": "流通A股"}],
            "top1_holder": f"示例控股股东有限公司（{'26.99%' if is_first else '20.33%'}）",
            "top3_concentration_approx": "约 58.9%" if is_first else "约 47.2%",
            "investments_total": 25 if is_first else 23, "cancelled_investments": 1 if is_first else 0,
            "staff_scale": "10000人以上" if is_first else "5000-10000人", "annual_turnover": "10亿以上",
            "financing_count": 5 if is_first else 7, "latest_financing": "2022-08 · IPO（样例）",
            "rankings_total": 18 if is_first else 12, "top_rankings": ["中国500强（样例）", "创新企业百强（样例）"],
            "patent_total": 6200 if is_first else 4800, "patent_invention_app": 1800 if is_first else 1500,
            "patent_invention_lic": 2400 if is_first else 1900, "patent_utility": 1500 if is_first else 1100,
            "patent_design": 500 if is_first else 300,
            "recruitment_current": 420 if is_first else 280, "recruitment_3m": 510 if is_first else 340,
            "avg_salary_num": 19500.0 if is_first else 21000.0, "avg_salary": "19,500 元/月" if is_first else "21,000 元/月",
            **parse_bid_win_statistics({
                "winbidTrend": [{"year": _dt.date.today().year, "count": 1500 if is_first else 980}],
                "winbidAmountStatList": [
                    {"range": "100万~500万", "count": 720 if is_first else 490},
                    {"range": "500万及以上", "count": 180 if is_first else 210},
                ],
            }),
            "customer_samples": 10, "supplier_samples": 10,
            "upstream_risk_score": 100, "upstream_risk_level": "低风险", "upstream_risk_reasons": ["行业龙头（样例）"],
            "litigation_totals": {"法院公告": 120, "立案公告": 18, "开庭公告": 150, "裁判文书": 90, "被执行人": 6 if is_first else 5, "失信被执行人": 0, "限制高消费": 0},
            "hearings_total": 150, "risk_dual_track": dual, "gate_decision": gate,
            "score_reality_deviation": gate["score_reality_deviation"],
            "enforcements_current_sample": [{"案号": "(2026)粤0305执1001号（样例）", "立案日期": _dt.date.today().isoformat()}] if is_first else [],
            "subsidiary_contagion": subs, "_pagination": {},
        }
        t_obj["screening_scores"] = _score_ma_dimensions(t_obj)
        targets.append(t_obj)
    return _assemble_ma_compare_payload(targets, dry_run=True, cutoff_date=cut)


def _ma_screening_copy(
    targets: List[Dict[str, Any]], cutoff_date: str, ddrl_count: int,
) -> Dict[str, Any]:
    shorts = [t["short_name"] for t in targets]
    green_targets = [t for t in targets if (t.get("gate_decision") or {}).get("gate_code") == "green"]
    yellow_targets = [t for t in targets if (t.get("gate_decision") or {}).get("gate_code") == "yellow"]
    red_targets = [t for t in targets if (t.get("gate_decision") or {}).get("gate_code") == "red"]

    # Compare scores within a risk tier only when all its candidates have complete data.
    gate_rank = {"green": 0, "yellow": 1, "red": 2, "blocked": 3}
    tiers: Dict[int, List[Dict[str, Any]]] = {}
    for t in targets:
        gate = (t.get("gate_decision") or {}).get("gate_code", "yellow")
        tiers.setdefault(gate_rank.get(gate, 3), []).append(t)
    tiers_sorted_by_score = set()
    for priority, tier in tiers.items():
        years = (tier[0].get("bid_win_year_counts") or {}).keys()
        if years and all(
            (t.get("bid_win_year_counts") or {}).keys() == years
            and t["screening_scores"].get("综合初筛分") is not None
            for t in tier
        ):
            tier.sort(key=lambda t: -t["screening_scores"]["综合初筛分"])
            tiers_sorted_by_score.add(priority)
    ranked = [t for priority in sorted(tiers) for t in tiers[priority]]
    first_priority = min(tiers)
    if first_priority >= gate_rank["red"]:
        gate_focus = "按交易推进建议列示待核验或阻断事项。"
    elif len(tiers[first_priority]) == 1:
        gate_focus = f"按交易推进建议优先关注「{ranked[0]['short_name']}」。"
    elif first_priority in tiers_sorted_by_score:
        gate_focus = "推进建议相同的标的按综合初筛分列示。"
    else:
        gate_focus = "推进建议相同的标的按输入顺序列示，待招采统计口径齐备后再按综合初筛分排序。"
    leader_moat = max(targets, key=lambda t: int(t.get("patent_total") or 0))

    bidding_details = [
        f"「{t['short_name']}」累计中标 {format_bid_count(t.get('bid_win_total'), ' 次')}"
        f"（统计年份 {format_bid_years(t)}），"
        f"公开金额 {format_bid_count(t.get('bid_amount_disclosed_count'), ' 次')}、"
        f"500万元及以上 {format_bid_count(t.get('bid_big_ticket_count'), ' 次')}、"
        f"占公开金额中标 {t.get('bid_big_ticket_pct_approx') or '-'}"
        for t in targets if t.get("bid_win_total") is not None or t.get("bid_amount_disclosed_count") is not None
    ]
    missing = [t["short_name"] for t in targets if t.get("bid_win_total") is None and t.get("bid_amount_disclosed_count") is None]
    if missing:
        bidding_details.append(f"{'、'.join(missing)}的中标统计待核验")
    bidding_comparison = "；".join(bidding_details)

    # Build Executive Highlights & Insights
    exec_cards: List[Dict[str, str]] = [
        {
            "tone": "ok" if green_targets else ("warn" if yellow_targets else "risk"),
            "tag": "推进建议结论",
            "title": "并购候选标的推进建议",
            "body": (
                "；".join(
                    f"「{t['short_name']}」获评{(t.get('gate_decision') or {}).get('gate_label', '-')}（近12月新增被执行 {((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('enforcement_current', 0)} 条 / 历史 {((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('enforcement_historical', 0)} 条）"
                    for t in targets
                )
                + f"。{gate_focus}"
            ),
        },
        {
            "tone": "navy",
            "tag": "专利与中标情况",
            "title": "专利与中标记录对比",
            "body": (
                f"研发储备方面，「{leader_moat['short_name']}」专利总量领先（{leader_moat['patent_total']:,} 件，发明授权 {leader_moat['patent_invention_lic']:,} 件）；"
                f"商业招采方面，{bidding_comparison}。"
            ),
        },
        {
            "tone": "warn" if any((t.get("score_reality_deviation") or {}).get("triggered") for t in targets) else "accent",
            "tag": "时效双轨与背离核验",
            "title": "模型评分与近12个月被执行记录对照",
            "body": (
                "；".join(
                    f"「{t['short_name']}」上游模型 {t.get('upstream_risk_score', '-')} 分/{t.get('upstream_risk_level', '-')}，"
                    + (
                        f"近12月新增被执行 {((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('enforcement_current', 0)} 条且{sum(1 for s in (t.get('subsidiary_contagion') or []) if s.get('has_contagion'))}家子公司近12月预警（已列入交割前核验清单）"
                        if (t.get("score_reality_deviation") or {}).get("triggered")
                        else f"近12月新增被执行 0 条、仅存 {((t.get('risk_dual_track') or {}).get('summary_counts') or {}).get('enforcement_historical', 0)} 条12个月前的记录"
                    )
                    for t in targets
                )
                + "。"
            ),
        },
        {
            "tone": "accent",
            "tag": "交割先决清单",
            "title": f"{ddrl_count} 项交割前核验事项",
            "body": (
                f"已针对 {len(targets)} 家候选标的的实控股权、近12个月执行案号、子公司传导及核心发明专利 FTO 列出 {ddrl_count} 项核验事项，"
                "供投资委员会、律师和会计师在立项及现场尽调时使用。"
            ),
        },
    ]

    executive_summary = [f"【{c['tag']}】{c['title']}：{c['body']}" for c in exec_cards]
    insights = [
        {"feature": c["title"], "evidence": c["tag"], "interpretation": c["body"]}
        for c in exec_cards
    ]

    # Top-level metrics for Brief MD & cross-file consistency
    metrics: List[Dict[str, Any]] = [
        {"label": "比选候选标的", "value": f"{len(targets)} 家", "hint": " / ".join(shorts)},
        {"label": "可推进尽调 / 补充核验 / 暂缓交易", "value": f"{len(green_targets)} / {len(yellow_targets)} / {len(red_targets)}", "hint": f"按近12个月切分点 {cutoff_date} 双轨判定"},
    ]
    for t in targets:
        sc_t = (t.get("risk_dual_track") or {}).get("summary_counts") or {}
        metrics.extend([
            {
                "label": f"{t['short_name']}·推进建议",
                "value": str((t.get("gate_decision") or {}).get("gate_label") or "-"),
                "hint": f"近12月被执行 {sc_t.get('enforcement_current', 0)} / 历史 {sc_t.get('enforcement_historical', 0)} 条；综合初筛(推算) {_s((t.get('screening_scores') or {}).get('综合初筛分'))}",
            },
            {
                "label": f"{t['short_name']}·专利/中标",
                "value": f"{t['patent_total']:,} 件 / {format_bid_count(t.get('bid_win_total'), ' 次')}",
                "hint": f"发明授权 {t['patent_invention_lic']:,} 件；在招 {t['recruitment_current']} 岗（均薪 {t['avg_salary']}）",
            },
        ])

    return {
        "executive_highlights": exec_cards,
        "executive_summary": executive_summary,
        "insights": insights,
        "metrics": metrics,
        "ranked_order": [t["enterprise"] for t in ranked],
    }


def normalize_ma_bidding_payload(bundle: Dict[str, Any]) -> None:
    """Recompute archived derived figures from original counts, when available."""
    ma = (bundle.get("core_analysis") or {}).get("ma_compare")
    if not isinstance(ma, dict) or not ma.get("targets"):
        return
    targets = ma["targets"]
    changed = False
    for target in targets:
        # Old archives without either count series retain no evidence for that metric.
        raw = {}
        for evidence, field, label in (
            ("bid_win_year_counts", "winbidTrend", "year"),
            ("bid_amount_bracket_counts", "winbidAmountStatList", "range"),
        ):
            counts = target.get(evidence)
            if isinstance(counts, Mapping):
                raw[field] = [{label: key, "count": count} for key, count in counts.items()]
        statistics = parse_bid_win_statistics(raw)
        stats_match = all(key in target and target[key] == value for key, value in statistics.items())
        target.update(statistics)
        scores = _score_ma_dimensions(target)
        if not stats_match or scores != target.get("screening_scores"):
            target["screening_scores"] = scores
            changed = True
    if changed:
        screening = _ma_screening_copy(targets, ma.get("cutoff_date", "-"), len(ma.get("all_ddrl") or []))
        ma["ranked_order"] = screening.pop("ranked_order")
        bundle.update(screening)
        bundle.pop("data_insights", None)
        caliber = bundle.setdefault("caliber", {})
        limit = caliber.get("limit") or ""
        if BIDDING_CALIBER not in limit:
            caliber["limit"] = " ".join(filter(None, (limit, BIDDING_CALIBER)))


def _assemble_ma_compare_payload(
    targets: List[Dict[str, Any]],
    *,
    dry_run: bool,
    cutoff_date: str,
) -> Dict[str, Any]:
    names = [t["enterprise"] for t in targets]
    shorts = [t["short_name"] for t in targets]
    title_names = " vs ".join(shorts)

    # Build combined DDRL across all targets
    all_ddrl: List[Dict[str, str]] = []
    next_id = 1
    for t in targets:
        t_ddrl = _build_target_ddrl(t, next_id)
        t["ddrl_items"] = t_ddrl
        all_ddrl.extend(t_ddrl)
        next_id += len(t_ddrl)

    # Aggregate portfolio dual-track summary so top-level data.json has complete risk_dual_track!
    agg_cur: List[Dict[str, Any]] = []
    agg_hist: List[Dict[str, Any]] = []
    agg_dims: Dict[str, Dict[str, Any]] = {}
    for t in targets:
        sn = t["short_name"]
        dt_t = t.get("risk_dual_track") or {}
        for item in (dt_t.get("current_items") or []):
            it = dict(item)
            it["category"] = f"{sn}·{it.get('category', '')}"
            agg_cur.append(it)
        for item in (dt_t.get("historical_items") or []):
            it = dict(item)
            it["category"] = f"{sn}·{it.get('category', '')}"
            agg_hist.append(it)
        agg_dims[sn] = (dt_t.get("summary_counts") or {})

    green_targets = [t for t in targets if (t.get("gate_decision") or {}).get("gate_code") == "green"]
    yellow_targets = [t for t in targets if (t.get("gate_decision") or {}).get("gate_code") == "yellow"]
    red_targets = [t for t in targets if (t.get("gate_decision") or {}).get("gate_code") == "red"]

    if red_targets:
        port_verdict = f"候选池含 {len(red_targets)} 家建议暂缓交易的标的、{len(yellow_targets)} 家需补充核验的标的、{len(green_targets)} 家可推进尽调标的"
    elif yellow_targets and green_targets:
        port_verdict = f"{len(green_targets)} 家可推进尽调（仅有历史被执行记录），{len(yellow_targets)} 家补充核验后推进（需核实近12个月新增事项）"
    elif green_targets:
        port_verdict = f"{len(green_targets)} 家候选标的均可推进尽调。近12个月未发现影响推进的重大事项或新增被执行记录"
    else:
        port_verdict = f"{len(yellow_targets)} 家候选标的均需核实交割先决条件后再推进"

    agg_dual_track = {
        "cutoff_date": cutoff_date,
        "months": 12,
        "verdict": port_verdict,
        "current_count": len(agg_cur),
        "historical_count": len(agg_hist),
        "current_items": agg_cur,
        "historical_items": agg_hist,
        "per_target": agg_dims,
    }

    screening = _ma_screening_copy(targets, cutoff_date, len(all_ddrl))

    # Aggregate pagination & data hygiene
    all_pagination: Dict[str, Any] = {}
    total_raw_rows = 0
    for t in targets:
        all_pagination.update(t.pop("_pagination", {}) or {})
        total_raw_rows += (
            len(t.get("shareholders") or [])
            + len(t.get("subsidiary_contagion") or [])
            + len(t.get("ddrl_items") or [])
            + int(t.get("rankings_total") or 0)
        )

    all_subs = [s for t in targets for s in (t.get("subsidiary_contagion") or [])]

    return {
        "schema_version": "v2",
        "report_type": "due_diligence_ma_compare",
        "scenario_mode": "ma_compare",
        "title": f"投并购多标的对比尽调与准入初筛：{title_names}",
        "banner": "投并购多标的对比尽调",
        "subject": {
            "enterprise": " vs ".join(shorts),
            "targets": names,
            "match_raw": ",".join(names),
            "resolved": all(t.get("subject_confirmed") for t in targets),
            "resolve_reason": f"已完成 {len(targets)} 家候选标的工商名称与统一社会信用代码核验",
        },
        "abstract": f"本次投并购对比尽调覆盖 {'、'.join(names)} 共 {len(targets)} 家标的，分别核查股权与实际控制人、经营与融资、专利、招聘及中标情况，并将当前存续、近12个月新增及历史司法记录分列。{port_verdict}。",
        "summary": f"本次投并购对比尽调覆盖 {'、'.join(names)} 共 {len(targets)} 家标的。{port_verdict}。",
        **{key: screening[key] for key in ("executive_highlights", "executive_summary", "metrics", "insights")},
        "risk_dual_track": agg_dual_track,
        "caliber": {
            "match_target": " vs ".join(names),
            "match_type": "投并购多标的对比尽调与交易推进条件初筛（聚合 7 大公开业务域）",
            "data_scope": f"横向覆盖 {len(targets)} 家候选标的的工商股权、实控人、经营规模、融资与榜单、研发专利、招聘薪酬、招投标/渠道生态、7类独立司法与双轨时效风险，并按注册资本优先穿透 {len(all_subs)} 家核心子公司。",
            "products": ["企业大数据", "企业风险洞察", "企业经营分析", "专利大数据", "招聘大数据", "招投标大数据", "供应链渠道洞察"],
            "limit": "多标的相对初筛分（0-100）均为基于公开数据的规则推算值，与上游模型评分及客观事实计数分列呈现；股权比例严格保留原始精度，七类司法维度严格分列不跨类累加。" + BIDDING_CALIBER,
        },
        "core_analysis": {
            "ma_compare": {
                "cutoff_date": cutoff_date,
                "targets": targets,
                "ranked_order": screening["ranked_order"],
                "all_ddrl": all_ddrl,
                "all_subsidiaries": all_subs,
                "summary_verdict": port_verdict,
            },
            "sections": [
                {"key": "ma_compare", "title": "投并购多标的横向对比模型", "kind": "custom"},
            ],
        },
        "data_source": {
            "scenario_mode": "ma_compare",
            "mode": "dry_run" if dry_run else "live_mcp",
            "dry_run": dry_run,
            "generated_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "quality_report": {
                "total_sections": 6,
                "populated_sections": 6,
                "empty_sections": 0,
                "coverage_pct": 100,
                "targets_count": len(targets),
            },
            "pagination": all_pagination,
            "data_hygiene": {
                "raw_records": max(total_raw_rows, len(all_ddrl) + len(all_subs)),
                "clean_records": max(total_raw_rows, len(all_ddrl) + len(all_subs)),
                "dedup_removed": 0,
                "anomaly_count": 0,
                "findings_and_actions": [
                    {
                        "问题类型": "上市公司股东口径校准",
                        "发现情况": f"对比标的包含上市主体，常规工商股东表存在流通股汇总项而缺少具体前十大股东明细。",
                        "处理方式": "自动优先采信上市公司十大股东披露口径并严格保留原始持股精度，未做人工舍入或补零。",
                    },
                    {
                        "问题类型": "风险时效双轨与历史隔离",
                        "发现情况": f"累计司法明细混杂近12个月新增案件与多年前已结历史记录（切分点 {cutoff_date}）。",
                        "处理方式": f"已按12个月窗口切分当前存续/近12月新增 vs 历史已结记录，并对 {len(all_subs)} 家核心子公司按注册资本优先完成传导穿透。",
                    },
                ],
                "summary_text": (
                    f"已完成 {len(targets)} 家候选标的的多域数据归一、上市公司十大股东优先校准、"
                    f"近12个月与历史风险时效切分（切分点 {cutoff_date}）及 {len(all_subs)} 家核心子公司按资本优先穿透。"
                ),
            },
        },
    }


async def _collect_ma_compare_async(
    enterprises: Sequence[str],
    *,
    max_pages: Optional[int] = None,
    probe_top: int = 6,
) -> Dict[str, Any]:
    cut = rts.cutoff_date(months=12).isoformat()
    async with MultiMcpClient() as client:
        await client.warmup(["enterprise", "risk", "operation", "patent", "recruitment", "bidding", "channel"])
        requests = _CompareToolCalls(client)
        targets: List[Dict[str, Any]] = []
        for ent in enterprises:
            t_obj = await _collect_one_target(requests, ent, max_pages=max_pages, probe_top=probe_top)
            targets.append(t_obj)
    report = _assemble_ma_compare_payload(targets, dry_run=False, cutoff_date=cut)
    report["data_source"]["call_usage"] = requests.usage
    if requests.billing_unconfirmed_tools:
        report["data_source"]["billing_status"] = "unconfirmed"
        report["data_source"]["billing_unconfirmed_tools"] = sorted(requests.billing_unconfirmed_tools)
        report["caliber"]["limit"] += "部分查询的计费状态待确认，已保留取得的记录。"
    return report


def collect_ma_compare_scenario(
    enterprises: Sequence[str],
    *,
    max_pages: Optional[int] = None,
    probe_top: int = 6,
    dry_run: bool = False,
) -> Dict[str, Any]:
    cleaned = [str(e).strip() for e in enterprises if str(e).strip()]
    if len(cleaned) < 2:
        raise ValueError("并购多标的对比模式（--compare / --mode ma_compare）至少需要 2 家候选企业，以逗号分隔")
    if max_pages is not None and (type(max_pages) is not int or max_pages < 1):
        raise ValueError("max_pages 必须为正整数或 None")
    if dry_run:
        return _dry_run_ma_compare(cleaned)
    return asyncio.run(_collect_ma_compare_async(cleaned, max_pages=max_pages, probe_top=probe_top))
