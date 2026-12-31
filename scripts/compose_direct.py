#!/usr/bin/env python3
"""Direct multi-MCP composition for the due-diligence report.

Connects to 5 MCP servers (or reads cached reports for dry-run), runs
cross-domain analysis, and assembles a rich report payload that no single
atomic skill can produce — including cross-dimensional insights, a specialty
score matrix, and a structured verdict.

Output payload follows the unified JSON skeleton so render_report.py renders it
unchanged.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from typing import Any, Dict, List, Mapping, Optional

import mcp_orchestration as orch
import cross_analysis as xa
from dd_memo_model import build_dd_dossier_model
from dd_forensics import (
    build_dd_forensics,
    compute_dd_dual_track,
    evaluate_dd_dual_gate,
    probe_dd_deep,
)
from dd_conclusions import synthesize_dd_conclusions
import risk_time_split as rts
from cross_analysis import (
    _pick,
    _i,
    _base,
    _risk,
    _operation,
    _patent,
    _recruitment,
    _investments,
)

REPORT_TYPE = "due_diligence_direct"
BANNER = "企业尽调评估报告"

# --------------------------------------------------------------------------- #
# Per-domain detail extractors
# --------------------------------------------------------------------------- #
_BASE_FIELDS = [
    ("企业名称", ("企业名称", "name", "名称")),
    (
        "统一社会信用代码",
        ("统一社会信用代码", "socialCreditCode", "scCode", "信用代码"),
    ),
    ("法定代表人", ("法定代表人", "legalRepresentative", "法人代表")),
    ("实际控制人", ("实际控制人", "actualController")),
    ("企业类型", ("企业类型", "enterpriseType")),
    ("行业", ("行业", "industry", "industryName")),
    ("注册资本", ("注册资本", "regCapital", "regCapitalValue")),
    ("实缴资本", ("实缴资本", "realCapital", "paidInCapital")),
    ("成立日期", ("成立日期", "foundTime", "成立时间")),
    ("经营状态", ("经营状态", "operStatus")),
    ("注册地址", ("注册地址", "address", "addressValue")),
    ("经营范围", ("经营范围", "businessScope")),
]


def _base_kv(data: Mapping[str, Any]) -> Dict[str, str]:
    base = _base(data)
    out: Dict[str, str] = {}
    for label, keys in _BASE_FIELDS:
        v = _pick(base, *keys)
        if v not in (None, "", "-"):
            out[label] = str(v)
    # also surface paid-in rate if present in the cached-report base
    rate = _pick(base, "资本实缴率", "实缴率")
    if rate:
        out["资本实缴率"] = str(rate)
    return out


_RISK_DIMS = [
    ("行政处罚", "penalties"),
    ("经营异常", "anomalies"),
    ("限制高消费", "restrictions"),
    ("开庭公告", "court_hearings"),
    ("动产抵押", "mortgages"),
    ("严重违法", "serious_violations"),
    ("知识产权出质", "ip_pledge"),
]


def _risk_dim_rows(data: Mapping[str, Any]) -> List[Dict[str, Any]]:
    risk = _risk(data)
    litigation = xa._litigation_summary(data)
    source_totals = {
        "restrictions": litigation["restricted"],
        "court_hearings": litigation["hearings"],
    }
    rows = []
    for label, key in _RISK_DIMS:
        val = risk.get(key)
        if val:
            # 优先用上游汇总总数；司法类目回退到同一诉讼汇总口径，
            # 避免把明细样本条数写成总量
            total = risk.get(key + "_total")
            if total is None:
                total = source_totals.get(key)
            count = total if total is not None else (
                len(val) if isinstance(val, list) else 1
            )
            rows.append({"风险维度": label, "记录数": str(count)})
    return rows


def _bucket_label(bucket: str) -> str:
    if bucket == "current":
        return "当前/近12月"
    if bucket == "historical":
        return "历史(>12月)"
    return "待核验日期"


def _enforcement_rows(data: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Dated enforcement (被执行人) records split into Current-12m vs Historical."""
    raw_list = [r for r in (_risk(data).get("enforcements") or []) if isinstance(r, dict)]
    if not raw_list:
        return []
    sp = rts.split_records_by_recency(
        raw_list,
        ("efCaseCreateTime", "caseCreateTime", "publishDate"),
        case_no_keys=("efCaseNumberDetail", "caseNumber"),
    )
    tagged = list(sp["current"]) + list(sp["historical"]) + list(sp["undated"])
    tagged.sort(key=lambda x: str(x.get("_risk_date") or ""), reverse=True)
    rows: List[Dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for r in tagged:
        case_no = str(_pick(r, "efCaseNumberDetail", "caseNumber", "案号") or "-")
        c_date = str(_pick(r, "efCaseCreateTime", "caseCreateTime", "立案日期") or r.get("_risk_date") or "-")
        key = (case_no, c_date)
        if key in seen:
            continue
        seen.add(key)
        b = str(r.get("_risk_bucket") or "undated")
        rows.append({
            "案号": case_no,
            "立案日期": c_date,
            "时效分层": "当前/近12月新增" if b == "current" else ("历史(>12月)" if b == "historical" else "待核验日期"),
        })
        if len(rows) >= 50:
            break
    return rows


def _fmt_related_persons(val: Any) -> str:
    if isinstance(val, list):
        names = [
            str(x.get("name") or "").strip() if isinstance(x, Mapping) else str(x).strip()
            for x in val
        ]
        names = [n for n in names if n and n != "-"]
        return "、".join(dict.fromkeys(names)) or "-"
    return str(val or "-")


def _judicial_display_rows(
    data: Mapping[str, Any], key: str, rows: List[Dict[str, Any]], limit: int,
) -> List[Dict[str, Any]]:
    if key in (_risk(data).get("judicial_timing_counts") or {}) and len(rows) > limit:
        return [rows[i * (len(rows) - 1) // (limit - 1)] for i in range(limit)]
    return rows[:limit]


def _announcement_rows(data: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Court announcement (法院公告) detail records with Current-12m vs Historical tag."""
    raw_list = [r for r in (_risk(data).get("court_announcements") or []) if isinstance(r, dict)]
    if not raw_list:
        return []
    sp = rts.split_records_by_recency(raw_list, ("publishDate", "caPublishDate"))
    tagged = list(sp["current"]) + list(sp["historical"]) + list(sp["undated"])
    rows: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for r in tagged:
        cid = str(r.get("caseId") or json.dumps(r, ensure_ascii=False, sort_keys=True, default=str))
        if cid in seen:
            continue
        seen.add(cid)
        rows.append({
            "公告类型": str(_pick(r, "caseType", "caType", "公告类型") or "法院公告"),
            "法院": str(_pick(r, "publishUnit", "court", "法院") or "-"),
            "相关主体": _fmt_related_persons(r.get("caseRelatedPerson") or _pick(r, "partyName", "相关主体")),
            "发布日期": str(_pick(r, "publishDate", "caPublishDate", "发布日期") or "-"),
            "时效分层": _bucket_label(str(r.get("_risk_bucket") or "")),
        })
    return _judicial_display_rows(data, "court_announcements", rows, 25)


def _hearing_rows(data: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Court hearing detail records with Current-12m vs Historical tag."""
    raw_list = [h for h in (_risk(data).get("court_hearings") or []) if isinstance(h, dict)]
    sp = rts.split_records_by_recency(
        raw_list,
        ("hearingDate", "courtTime", "startDate", "publishDate", "noticeDate"),
        case_no_keys=("relatedCaseNumber", "caseNo", "caseNumber", "caCaseNo"),
    )
    tagged = list(sp["current"]) + list(sp["historical"]) + list(sp["undated"])
    rows = []
    seen = set()
    for h in tagged:
        raw_key = str(h.get("caseId") or json.dumps(h, ensure_ascii=False, sort_keys=True, default=str))
        if raw_key in seen:
            continue
        seen.add(raw_key)
        case_no = _pick(h, "relatedCaseNumber", "caseNo", "caseNumber", "caCaseNo", "案号")
        hearing_date = _pick(
            h,
            "hearingDate",
            "courtTime",
            "startDate",
            "publishDate",
            "noticeDate",
            "开庭日期",
            "发布日期",
        )
        parties = _fmt_related_persons(
            h.get("caseRelatedPerson")
            or _pick(h, "enterpriseName", "partyName", "relatedEntity", "当事人", "相关主体")
        )
        rows.append(
            {
                "案号": str(case_no or "-"),
                "案由": str(_pick(h, "case_reason", "caseReason", "案由") or "-"),
                "法院": str(_pick(h, "publishUnit", "court", "法院") or "-"),
                "相关主体": parties,
                "开庭/发布日期": str(hearing_date or "-"),
                "公告类型": str(_pick(h, "caseType", "公告类型") or "开庭公告"),
                "时效分层": _bucket_label(str(h.get("_risk_bucket") or "")),
                "去重键状态": (
                    "案号+日期可用"
                    if case_no and hearing_date
                    else ("案号年份可用" if case_no else "缺少案号或日期，无法逐案去重")
                ),
            }
        )
    return _judicial_display_rows(data, "court_hearings", rows, 30)


def _hearing_note(data: Mapping[str, Any], rows: List[Dict[str, Any]]) -> str:
    reported = xa._litigation_summary(data)["hearings"]
    raw_records = [
        item
        for item in (_risk(data).get("court_hearings") or [])
        if isinstance(item, dict)
    ]
    unique_raw = {
        json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)
        for item in raw_records
    }
    if "court_hearings" in (_risk(data).get("judicial_timing_counts") or {}):
        return (
            f"来源披露 {reported if reported is not None else '未知'} 条，沿来源排序分段取得 {len(unique_raw)} 条"
            f"唯一原始记录，展示 {len(rows)} 条供逐案核查。该去重口径以原始记录为单位。"
        )
    reconciliation = ""
    reported_count = _i(reported)
    if reported_count is not None and reported_count != len(unique_raw):
        reconciliation = (
            f"；上游统计 {reported} 条与明细唯一原始记录 {len(unique_raw)} 条不一致，"
            "当前未能对账，不推断差异原因"
        )
    return (
        f"上游统计 {reported if reported is not None else '未知'} 条；当前展示 {len(rows)} 条"
        "完整原始记录去重结果（不等同事件级去重）"
        f"{reconciliation}；缺少案号或日期的记录无法逐案去重"
    )


def _restriction_rows(data: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Consumption restriction (限高) detail records."""
    rows = []
    for r in (_risk(data).get("restrictions") or [])[:20]:
        if not isinstance(r, dict):
            continue
        applicant = r.get("efLimitedApplicant")
        if isinstance(applicant, list):
            applicant = "、".join(str(a) for a in applicant)
        rows.append(
            {
                "案号": str(_pick(r, "efCaseNumber", "caseNo", "案号") or "-"),
                "执行法院": str(
                    _pick(r, "efExecutiveCourt", "court", "执行法院") or "-"
                ),
                "申请执行人": str(
                    applicant or _pick(r, "applicant", "申请执行人") or "-"
                ),
                "被限制人": str(_pick(r, "efLimitedPersonName", "被限制人") or "-"),
                "发布日期": str(
                    _pick(
                        r, "efLimitedPersonCasePublishTime", "publishDate", "发布日期"
                    )
                    or "-"
                ),
            }
        )
    return rows


def _restriction_note(data: Mapping[str, Any], rows: List[Dict[str, Any]]) -> str:
    reported = xa._litigation_summary(data)["restricted"]
    return (
        f"上游统计 {reported if reported is not None else '未知'} 条；"
        f"当前展示 {len(rows)} 条代表性明细（分页采样样本，详见「口径与边界」）"
        "；限制高消费是尽调重大风险信号，需核查执行标的与履行情况"
    )


def _anomaly_rows(data: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Business anomaly (经营异常) detail records."""
    rows = []
    for a in (_risk(data).get("anomalies") or [])[:20]:
        if not isinstance(a, dict):
            continue
        rows.append(
            {
                "列入原因": str(_pick(a, "createReason", "reason", "列入原因") or "-"),
                "决定机关": str(
                    _pick(a, "createAuthority", "department", "决定机关") or "-"
                ),
                "列入日期": str(_pick(a, "createDate", "inDate", "列入日期") or "-"),
                "移出日期": str(
                    _pick(a, "removeDate", "outDate", "移出日期") or "未移出"
                ),
                "状态": "已移出" if (_pick(a, "removeDate", "outDate")) else "在列",
            }
        )
    return rows


def _penalty_rows(data: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Administrative penalty (行政处罚) detail records."""
    rows = []
    for p in (_risk(data).get("penalties") or [])[:20]:
        if not isinstance(p, dict):
            continue
        if p.get("text") and len(p) <= 2:
            continue
        rows.append(
            {
                "处罚类型": str(_pick(p, "punishType", "处罚类型") or "-"),
                "处罚内容": str(
                    _pick(p, "punishContent", "penaltyContent", "处罚内容") or "-"
                ),
                "决定机关": str(
                    _pick(p, "punishAuthority", "department", "决定机关") or "-"
                ),
                "决定日期": str(
                    _pick(p, "punishDecisionDate", "penaltyDate", "决定日期") or "-"
                ),
                "文号": str(_pick(p, "punishId", "penaltyNo", "文号") or "-"),
            }
        )
    return rows


def _mortgage_rows(data: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Chattel mortgage (动产抵押) detail records."""
    rows = []
    for m in (_risk(data).get("mortgages") or [])[:20]:
        if not isinstance(m, dict):
            continue
        if m.get("text") and len(m) <= 2:
            continue
        rows.append(
            {
                "登记编号": str(_pick(m, "mortgageRegNum", "登记编号") or "-"),
                "抵押权人": str(_pick(m, "mortgagee", "抵押权人") or "-"),
                "金额": str(_pick(m, "pledgeAmount", "金额") or "-"),
                "状态": str(_pick(m, "status", "状态") or "-"),
                "登记日期": str(_pick(m, "regDate", "登记日期") or "-"),
            }
        )
    return rows


def _operation_kv(data: Mapping[str, Any]) -> Dict[str, str]:
    op = _operation(data)
    scale = op.get("scale") or {}
    out: Dict[str, str] = {}
    for label, keys in [
        ("人员规模", ("staff", "人员规模", "enterpriseScale")),
        ("年营业额", ("turnover", "年营业额", "annualTurnover")),
    ]:
        v = _pick(scale, *keys)
        if v not in (None, "", "-"):
            out[label] = str(v)
    fin_n = _i(op.get("financing_count"))
    if fin_n is not None:
        out["融资轮次"] = str(fin_n)
    rankings = op.get("rankings") or []
    if rankings:
        out["上榜记录"] = str(len(rankings))
    return out


def _patent_kv(data: Mapping[str, Any]) -> Dict[str, str]:
    pat = _patent(data)
    out: Dict[str, str] = {}
    for label, key in [
        ("专利总数", "total"),
        ("发明申请", "invention_app"),
        ("发明授权", "invention_lic"),
        ("实用新型", "utility"),
        ("外观设计", "design"),
    ]:
        v = _i(pat.get(key))
        if v is not None:
            out[label] = str(v)
    return out


def _recruitment_kv(data: Mapping[str, Any]) -> Dict[str, str]:
    rec = _recruitment(data)
    out: Dict[str, str] = {}
    for label, key in [("当前在招", "current"), ("近三月招聘", "last_3m")]:
        v = _i(rec.get(key))
        if v is not None:
            out[label] = str(v)
    current = _i(rec.get("current"))
    last3 = _i(rec.get("last_3m"))
    if current is not None and last3 is not None and current == last3:
        out["窗口口径"] = (
            "上游当前值与近三月值相同，两个时间窗口不可区分；"
            "不能视为两次独立招聘信号"
        )
    sal = rec.get("avg_salary")
    if sal not in (None, "", "-"):
        try:
            out["平均薪酬"] = f"{float(str(sal).replace(',', '')):.2f} 元/月"
        except (TypeError, ValueError):
            out["平均薪酬"] = str(sal)
    welfare = rec.get("welfare") or []
    if welfare:
        out["福利标签"] = "、".join(str(x) for x in welfare if x)
    return out


# --------------------------------------------------------------------------- #
# Payload assembly
# --------------------------------------------------------------------------- #
_LITIGATION_TOTAL_PATHS = {
    "caTotal": "法院公告",
    "caLianTotal": "立案公告",
    "caKaitingTotal": "开庭公告",
    "jdTotal": "裁判文书",
    "enforcementTotal": "被执行人",
    "edTotal": "失信被执行人",
    "limitedTotal": "限制高消费",
}


def _call_totals(calls: Any) -> Dict[str, int]:
    totals: Dict[str, int] = {}
    if not isinstance(calls, list):
        return totals
    for call in calls:
        if not isinstance(call, dict):
            continue
        for evidence in call.get("numeric_evidence") or []:
            if not isinstance(evidence, dict):
                continue
            path = str(evidence.get("path") or "")
            if path in _LITIGATION_TOTAL_PATHS:
                try:
                    totals[path] = int(float(evidence.get("value")))
                except (TypeError, ValueError):
                    continue
    return totals


def _quality_nonempty(value: Any) -> bool:
    """0/False are real values; only None/''/[]/{} count as empty."""
    if value is None or value == "":
        return False
    if isinstance(value, dict):
        return any(_quality_nonempty(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(_quality_nonempty(v) for v in value)
    return True


def _refresh_quality_report(report: Dict[str, Any]) -> None:
    data_source = report.get("data_source")
    core = report.get("core_analysis")
    if not isinstance(data_source, dict) or not isinstance(core, dict):
        return
    sections = core.get("sections")
    if not isinstance(sections, list):
        return
    declared = [s for s in sections if isinstance(s, dict)]
    populated = sum(
        1 for section in declared if _quality_nonempty(core.get(section.get("key")))
    )
    quality = data_source.get("quality_report")
    if not isinstance(quality, dict):
        quality = {}
    # The composer declares every section it attempted before empty bodies are
    # dropped. Keep that declared total so a review pass cannot turn missing
    # dimensions into a false 100% coverage; grow it only when a section was
    # added, and fall back to the current count for foreign payloads.
    try:
        previous_total = int(quality.get("total_sections") or 0)
    except (TypeError, ValueError):
        previous_total = 0
    total = max(len(declared), populated, previous_total)
    quality["total_sections"] = total
    quality["populated_sections"] = populated
    quality["empty_sections"] = max(0, total - populated)
    quality["coverage_pct"] = round(populated / total * 100) if total else 0
    data_source["quality_report"] = quality


def apply_content_review(
    report: Mapping[str, Any], calls: Any = None
) -> Dict[str, Any]:
    """Offline content review for a frozen due-diligence report.

    ``calls`` is the optional frozen calls.json payload. When supplied, its
    already-observed numeric evidence restores litigation category totals that
    the old composer collapsed into 开庭公告. No MCP call is made.
    """
    reviewed = json.loads(json.dumps(report, ensure_ascii=False))
    old_conflict = "上游原等级与司法记录冲突待核验"
    new_conflict = "上游风险等级未在报告中保留；司法暴露需人工核验"
    for key in ("abstract", "summary"):
        if old_conflict in str(reviewed.get(key) or ""):
            reviewed[key] = str(reviewed[key]).replace(old_conflict, new_conflict)
    verdict = reviewed.get("verdict")
    if isinstance(verdict, dict):
        for key in ("summary", "level"):
            if old_conflict in str(verdict.get(key) or ""):
                verdict[key] = str(verdict[key]).replace(old_conflict, new_conflict)
    for metric in reviewed.get("metrics") or []:
        if metric.get("label") == "上游风险评分":
            metric["hint"] = (
                "上游原始评分；来源未说明阈值或方向，"
                "存在司法暴露时不得解读为低风险"
            )
        if metric.get("label") == "开庭公告":
            metric["hint"] = "开庭公告总数，不等同去重后的案件数"
    for record in reviewed.get("representative_records") or []:
        if old_conflict in str(record.get("关键记录") or ""):
            record["关键记录"] = str(record["关键记录"]).replace(
                old_conflict, new_conflict
            )

    subject = reviewed.get("subject") or {}
    # An unconfirmed subject is a named search lead: evidence from a same-name
    # calls.json must not be attributed to it or promoted into blockers.
    totals = _call_totals(calls) if subject.get("resolved") is not False else {}
    if totals:
        core = reviewed.get("core_analysis")
        rows = core.get("dd_litigation") if isinstance(core, dict) else None
        if isinstance(rows, list):
            existing = {str(r.get("诉讼维度")): r for r in rows if isinstance(r, dict)}
            rebuilt = []
            for label in ("作为被告", "作为原告"):
                if label in existing:
                    rebuilt.append(existing[label])
            for key in (
                "caTotal",
                "caLianTotal",
                "caKaitingTotal",
                "jdTotal",
                "enforcementTotal",
                "edTotal",
                "limitedTotal",
            ):
                if key in totals:
                    rebuilt.append(
                        {
                            "诉讼维度": _LITIGATION_TOTAL_PATHS[key],
                            "数值": str(totals[key]),
                        }
                    )
            if rebuilt:
                core["dd_litigation"] = rebuilt
        enforcement = totals.get("enforcementTotal")
        if enforcement:
            blocker = f"被执行人记录 {enforcement} 条"
            blockers = verdict.setdefault("blockers", []) if isinstance(verdict, dict) else []
            if blocker not in blockers:
                blockers.append(blocker)
            if isinstance(verdict, dict) and str(verdict.get("level") or "") in (
                "事实观察（不评分）",
                "数据不足",
                "附条件通过",
                "建议通过",
            ):
                verdict["level"] = "不予综合评级"
            if isinstance(verdict, dict) and str(
                verdict.get("recommendation") or ""
            ) in ("逐项人工核验", "需补充数据"):
                verdict["recommendation"] = "人工司法核验"
            note = f"既有调用记录显示被执行人记录 {enforcement} 条，需人工核验。"
            for key in ("abstract", "summary"):
                text = str(reviewed.get(key) or "")
                if "被执行人" not in text:
                    reviewed[key] = text + note
            if isinstance(verdict, dict) and "被执行人" not in str(
                verdict.get("summary") or ""
            ):
                verdict["summary"] = str(verdict.get("summary") or "") + note
            executive = reviewed.get("executive_summary")
            if isinstance(executive, list) and not any(
                "被执行人" in str(item) for item in executive
            ):
                executive.append(note)
        enforcement_text = totals.get("enforcementTotal", 0)
        limited_text = totals.get("limitedTotal", 0)
        for insight in reviewed.get("insights") or []:
            evidence = str(insight.get("evidence") or "")
            if "开庭公告" not in evidence or "被执行人" in evidence:
                continue
            evidence = evidence.replace(
                f"限制高消费 {limited_text} 条",
                f"被执行人 {enforcement_text} 条，限制高消费 {limited_text} 条",
            )
            evidence = evidence.replace(
                f"限高 {limited_text} 条",
                f"被执行人 {enforcement_text} 条，限高 {limited_text} 条",
            )
            evidence = evidence.replace(
                f"限高 {limited_text}。",
                f"被执行人 {enforcement_text} 条，限高 {limited_text}。",
            )
            insight["evidence"] = evidence
    core = reviewed.get("core_analysis")
    rec = core.get("dd_recruitment") if isinstance(core, dict) else None
    if isinstance(rec, dict):
        current = _i(rec.get("当前在招"))
        last3 = _i(rec.get("近三月招聘"))
        if current is not None and last3 is not None and current == last3:
            rec["窗口口径"] = (
                "上游当前值与近三月值相同，两个时间窗口不可区分；"
                "不能视为两次独立招聘信号"
            )
        salary = rec.get("平均薪酬")
        try:
            rec["平均薪酬"] = f"{float(str(salary).replace(',', '')):.2f} 元/月"
        except (TypeError, ValueError):
            pass
    caliber = reviewed.get("caliber")
    if isinstance(caliber, dict):
        note = (
            "诉讼维度按上游分类字段分列（法院公告/立案公告/开庭公告/裁判文书/"
            "被执行人/失信被执行人/限制高消费），不得合并为案件总数；"
            "字段值未新增推断。"
        )
        if note not in str(caliber.get("limit") or ""):
            caliber["limit"] = str(caliber.get("limit") or "") + note
    _refresh_quality_report(reviewed)
    return reviewed


def build_direct_payload(
    enterprise: str, keyword_type: str, *, dry_run: bool, skills_root: str,
    max_pages: Optional[int] = None, calls: Any = None,
    deep_probe: bool = False, probe_top: int = 10, report_focus: str = "transaction",
) -> Dict[str, Any]:
    # 1. Collect multi-source data (live MCP or cached reports)
    data = orch.collect_direct(
        enterprise, keyword_type, dry_run=dry_run, skills_root=skills_root,
        detail_max_pages=max_pages,
    )
    meta = data.get("_meta") or {}
    evidence = calls
    if evidence is None:
        evidence = data.get("calls")
    if evidence is None:
        evidence = meta.get("calls")
    resolved = meta.get("resolved") or {}
    canon = resolved.get("enterprise") or enterprise
    errors = meta.get("errors") or {}
    source_mode = "live_mcp" if meta.get("source") == "live" else "cached_reports"
    identity_base = _base(data)
    identity_name = str(_pick(identity_base, "企业名称", "name", "名称") or "").strip()
    identity_code = str(
        _pick(identity_base, "统一社会信用代码", "socialCreditCode", "信用代码") or ""
    ).strip()
    subject_confirmed = (
        resolved.get("resolved") is not False
        and identity_name not in ("", "-")
        and identity_code not in ("", "-")
        and identity_name == canon
    )
    subject_reason = (
        "工商基础信息中的企业名称和统一社会信用代码已返回"
        if subject_confirmed
        else "未能同时核验企业名称与统一社会信用代码"
    )

    if errors:
        for k, msg in list(errors.items())[:5]:
            print(f"⚠️  工具调用失败 [{k}]: {msg[:120]}", file=sys.stderr)

    # 2. Cross-domain analysis
    cross = xa.analyze(data)
    verdict = dict(cross["verdict"])
    scores: Dict[str, Any] = {"items": [], "average": None}
    factual_metric_labels = {
        "上游风险评分",
        "对外投资",
        "专利储备",
        "在招岗位",
        "注册资本",
        "股东数量",
        "成立年限",
        "限制高消费",
        "开庭公告",
        "行政处罚",
        "经营异常",
        "融资轮次",
        "上榜记录",
    }
    cross["metrics"] = [
        dict(item)
        for item in cross["metrics"]
        if item.get("label") in factual_metric_labels
    ]
    cross["section_specs"] = [
        spec for spec in cross["section_specs"] if spec.get("key") != "dd_specialty"
    ]
    cross["section_data"].pop("dd_specialty", None)
    cross["insights"] = [
        item
        for item in cross["insights"]
        if "评分" not in str(item) and "观察值" not in str(item)
    ]
    verdict["specialty_average"] = None
    litigation_totals = xa._litigation_summary(data)
    judicial_exposure = bool(
        litigation_totals["hearings"]
        or litigation_totals["restricted"]
        or litigation_totals["executed"]
        or litigation_totals["dishonest"]
    )
    upstream_level = str(_risk(data).get("level") or "").strip()
    if upstream_level:
        # Preserve the upstream level verbatim. Judicial exposure is a reason to
        # verify, not evidence that the upstream level itself contradicts it.
        risk_level_display = (
            f"{upstream_level}，另有司法记录需要核实"
            if judicial_exposure and not any(
                token in upstream_level for token in ("高", "严重")
            )
            else upstream_level
        )
    else:
        risk_level_display = (
            "上游未返回风险等级（司法暴露需人工核验）"
            if judicial_exposure
            else "上游未返回风险等级"
        )
    verdict["key_concerns"] = [
        concern
        for concern in verdict.get("key_concerns", [])
        if concern != "资本充实性薄弱"
    ]
    if not subject_confirmed:
        verdict.update(
            gate_code="blocked",
            level="主体未确认 · 暂停评级",
            recommendation="仅作具名检索线索",
            summary="工商名称与统一社会信用代码未同时确认；返回内容不得归属于目标主体，不作风险或尽调评级。",
            blockers=[],
            key_concerns=["主体身份未确认"],
        )
    elif verdict.get("blockers"):
        verdict.update(
            level="不予综合评级",
            recommendation="人工司法核验",
            summary=f"发现需人工核验的司法或合规线索：{'、'.join(verdict['blockers'])}；不生成自定义综合或专项评分。",
        )
    else:
        verdict.update(
            level="事实观察（不评分）",
            recommendation="逐项人工核验",
            summary="报告仅整理公开事实和上游原始口径；缺少经验证模型与同行分母，不生成自定义综合或专项评分。",
        )
    risk_errors = any(str(key).startswith("risk_") for key in errors)
    evidence_gate = (
        subject_confirmed and xa._risk_evidence_known(data) and not risk_errors
    )
    if not evidence_gate:
        cross["insights"] = (
            []
            if not subject_confirmed
            else [
                item
                for item in cross["insights"]
                if not any(
                    word in str(item.get("feature") or "")
                    for word in ("风险", "司法", "诉讼")
                )
            ]
        )

    # 3. Build core_analysis sections + data
    sections: List[Dict[str, Any]] = []
    core: Dict[str, Any] = {}
    attempted_sections = 0

    def _effective(value: Any) -> bool:
        if value in (None, "", "-", [], {}):
            return False
        if isinstance(value, dict):
            return any(_effective(v) for v in value.values())
        if isinstance(value, list):
            return any(_effective(v) for v in value)
        return True

    def _add(spec: Dict[str, Any], body: Any) -> None:
        nonlocal attempted_sections
        attempted_sections += 1
        key = spec["key"]
        # radar carries its data in the chart spec (indicators/series), not the body
        if spec.get("kind") == "radar":
            sections.append(spec)
            if body:
                core[key] = body
            return
        if _effective(body):
            sections.append(spec)
            core[key] = body

    # business base
    base_kv = _base_kv(data)
    _add(
        {
            "key": "dd_base",
            "title": "工商基础信息",
            "kind": "kv",
            "note": "工商登记 + 简介 + 经营范围",
        },
        base_kv,
    )

    # cross-analysis sections (shareholders, investments, litigation, specialty matrix)
    for spec in cross["section_specs"]:
        _add(spec, cross["section_data"].get(spec["key"]))

    # risk gauge + risk dimension counts — paired to avoid whitespace
    risk_score = _i(_risk(data).get("score"))
    if risk_score is not None:
        _add(
            {
                "key": "dd_risk_gauge",
                "title": "综合风险评分",
                "kind": "gauge",
                "chart": {"value_key": "风险评分", "level_key": "风险等级", "max": 100},
                "note": "评分沿用原始记录，判断风险时还需核对司法记录",
                "pair_with": "dd_risk_dims",
            },
            {"风险评分": risk_score, "风险等级": risk_level_display},
        )
    risk_rows = _risk_dim_rows(data)
    _add(
        {
            "key": "dd_risk_dims",
            "title": "风险维度统计",
            "kind": "table",
            "note": "各风险维度记录数（尽调合规核查）",
            "columns": [("风险维度", "风险维度"), ("记录数", "记录数")],
        },
        risk_rows,
    )

    # --- 风险案件明细（尽调核心：展开具体案件，按近12个月vs历史分层）---
    enf_rows = _enforcement_rows(data)
    _add(
        {
            "key": "dd_enforcements",
            "title": "被执行人按时效分层明细",
            "kind": "table",
            "note": "按立案日期以12个月切分点区分「当前/近12月新增」与「历史(>12月)」执行记录",
            "columns": [
                ("案号", "案号"),
                ("立案日期", "立案日期"),
                ("时效分层", "时效分层"),
            ],
        },
        enf_rows,
    )

    ann_rows = _announcement_rows(data)
    timing_counts = _risk(data).get("judicial_timing_counts") or {}
    _add(
        {
            "key": "dd_announcements",
            "title": "法院公告明细",
            "kind": "table",
            "note": (
                "沿来源排序分段抽取的法院公告明细，按记录日期标注各条时效。"
                if "court_announcements" in timing_counts else "法院公告记录（含近12个月vs历史时效归类）"
            ),
            "columns": [
                ("公告类型", "公告类型"),
                ("法院", "法院"),
                ("相关主体", "相关主体"),
                ("发布日期", "发布日期"),
                ("时效分层", "时效分层"),
            ],
        },
        ann_rows,
    )

    hearing_rows = _hearing_rows(data)
    _add(
        {
            "key": "dd_hearings",
            "title": "开庭公告明细",
            "kind": "table",
            "note": _hearing_note(data, hearing_rows),
            "columns": [
                ("案号", "案号"),
                ("案由", "案由"),
                ("法院", "法院"),
                ("相关主体", "相关主体"),
                ("开庭/发布日期", "开庭/发布日期"),
                ("公告类型", "公告类型"),
                ("时效分层", "时效分层"),
                ("去重键状态", "去重键状态"),
            ],
        },
        hearing_rows,
    )

    restriction_rows = _restriction_rows(data)
    _add(
        {
            "key": "dd_restrictions",
            "title": "限制高消费明细",
            "kind": "table",
            "note": _restriction_note(data, restriction_rows),
            "columns": [
                ("案号", "案号"),
                ("执行法院", "执行法院"),
                ("申请执行人", "申请执行人"),
                ("被限制人", "被限制人"),
                ("发布日期", "发布日期"),
            ],
        },
        restriction_rows,
    )

    anomaly_rows = _anomaly_rows(data)
    _add(
        {
            "key": "dd_anomalies",
            "title": "经营异常明细",
            "kind": "table",
            "note": "经营异常名录记录（如通过住所无法联系），核查是否已移出",
            "columns": [
                ("列入原因", "列入原因"),
                ("决定机关", "决定机关"),
                ("列入日期", "列入日期"),
                ("移出日期", "移出日期"),
                ("状态", "状态"),
            ],
        },
        anomaly_rows,
    )

    penalty_rows = _penalty_rows(data)
    _add(
        {
            "key": "dd_penalties",
            "title": "行政处罚明细",
            "kind": "table",
            "note": "行政处罚记录，核查违法事实与处罚影响",
            "columns": [
                ("处罚类型", "处罚类型"),
                ("处罚内容", "处罚内容"),
                ("决定机关", "决定机关"),
                ("决定日期", "决定日期"),
                ("文号", "文号"),
            ],
        },
        penalty_rows,
    )

    mortgage_rows = _mortgage_rows(data)
    _add(
        {
            "key": "dd_mortgages",
            "title": "动产抵押明细",
            "kind": "table",
            "note": "动产抵押反映资产质押状况",
            "columns": [
                ("登记编号", "登记编号"),
                ("抵押权人", "抵押权人"),
                ("金额", "金额"),
                ("状态", "状态"),
                ("登记日期", "登记日期"),
            ],
        },
        mortgage_rows,
    )

    def _fmt_nested_val(val: Any) -> str:
        if val in (None, "", [], {}):
            return "-"
        if isinstance(val, Mapping):
            if "value" in val and any(k in val for k in ("coinType", "unit")):
                raw_v = val.get("value")
                unit = str(val.get("unit") or "").strip()
                coin = str(val.get("coinType") or "").strip()
                if raw_v in (None, ""):
                    return "-"
                try:
                    num = float(raw_v)
                    num_txt = f"{int(num):,}" if num.is_integer() else f"{num:,.2f}".rstrip("0").rstrip(".")
                except (TypeError, ValueError):
                    num_txt = str(raw_v).strip()
                suffix = f" {unit}" if unit else ""
                coin_txt = f"（{coin}）" if coin else ""
                return f"{num_txt}{suffix}{coin_txt}".strip()
            parts = [f"{k}: {_fmt_nested_val(v)}" for k, v in val.items() if v not in (None, "", [], {})]
            return "；".join(parts) or "-"
        if isinstance(val, (list, tuple)):
            parts = [_fmt_nested_val(x) for x in val if x not in (None, "", [], {})]
            return "、".join(p for p in parts if p != "-") or "-"
        return " ".join(str(val).split()) or "-"

    def _norm_ext_rows(field_key: str, raw_items: Any) -> List[Dict[str, str]]:
        out_rows: List[Dict[str, str]] = []
        for item in (raw_items or [])[:20]:
            if not isinstance(item, Mapping):
                continue
            if field_key == "tax_arrears":
                out_rows.append({
                    "税种": _fmt_nested_val(_pick(item, "taxType", "taxCategory", "税种")),
                    "欠税余额": _fmt_nested_val(_pick(item, "amount", "taxBalance", "欠税余额")),
                    "当期新发生欠税": _fmt_nested_val(_pick(item, "newOwingTax", "当期新发生欠税")),
                    "主管税务机关": _fmt_nested_val(_pick(item, "authority", "taxAuthority", "主管税务机关", "税务机关")),
                    "发布日期": _fmt_nested_val(_pick(item, "publishDate", "pubDate", "发布日期")),
                })
            elif field_key == "bankruptcy":
                out_rows.append({
                    "案号": _fmt_nested_val(_pick(item, "caseNo", "caseNumber", "案号")),
                    "法院": _fmt_nested_val(_pick(item, "court", "courtName", "法院")),
                    "案件类型": _fmt_nested_val(_pick(item, "caseType", "案件类型")),
                    "状态": _fmt_nested_val(_pick(item, "status", "状态")),
                    "发布日期": _fmt_nested_val(_pick(item, "publishDate", "createTime", "发布日期")),
                })
            elif field_key == "serious_violations":
                out_rows.append({
                    "类别": _fmt_nested_val(_pick(item, "type", "category", "类别")),
                    "列入原因": _fmt_nested_val(_pick(item, "putReason", "reason", "列入原因")),
                    "决定机关": _fmt_nested_val(_pick(item, "putDepartment", "authority", "决定机关")),
                    "列入日期": _fmt_nested_val(_pick(item, "putDate", "列入日期")),
                    "移除日期": _fmt_nested_val(_pick(item, "removeDate", "移除日期")),
                })
            elif field_key == "ip_pledge":
                out_rows.append({
                    "知识产权名称": _fmt_nested_val(_pick(item, "iprName", "name", "知识产权名称")),
                    "种类": _fmt_nested_val(_pick(item, "iprType", "type", "种类")),
                    "质权人": _fmt_nested_val(_pick(item, "pledgee", "质权人")),
                    "出质登记号": _fmt_nested_val(_pick(item, "regNo", "iprCertificateNum", "出质登记号", "登记编号")),
                    "状态": _fmt_nested_val(_pick(item, "status", "状态")),
                    "登记日期": _fmt_nested_val(_pick(item, "pubDate", "regDate", "登记日期", "公示日期")),
                })
            else:
                out_rows.append({str(k): _fmt_nested_val(v) for k, v in item.items()})
        return out_rows

    risk_data = _risk(data)
    for ext_key, field_key, ext_title, ext_note in (
        ("dd_serious_violations", "serious_violations", "严重违法失信明细", "严重违法失信名录探测记录"),
        ("dd_ip_pledge", "ip_pledge", "知识产权出质明细", "知识产权出质登记记录"),
        ("dd_tax_arrears", "tax_arrears", "欠税公告明细", "税务主管部门欠税公告记录（须核验清缴证明）"),
        ("dd_bankruptcy", "bankruptcy", "破产重整明细", "破产案件/重整清算公开线索"),
    ):
        ext_rows = _norm_ext_rows(field_key, risk_data.get(field_key))
        if ext_rows:
            _add({"key": ext_key, "title": ext_title, "kind": "table", "note": ext_note}, ext_rows)

    # operation
    op_kv = _operation_kv(data)
    _add(
        {
            "key": "dd_operation",
            "title": "经营规模与资本运作",
            "kind": "kv",
            "note": "人员规模 / 营业额 / 融资 / 上榜记录",
        },
        op_kv,
    )

    # patent
    pat_kv = _patent_kv(data)
    _add(
        {
            "key": "dd_patent",
            "title": "专利公开统计",
            "kind": "kv",
            "note": "专利公开字段事实统计；未核验申请人归属、有效性、质量、研发投入或同行分母，不推断技术壁垒与研发深度",
        },
        pat_kv,
    )

    # recruitment
    rec_kv = _recruitment_kv(data)
    _add(
        {
            "key": "dd_recruitment",
            "title": "招聘公开统计",
            "kind": "kv",
            "note": "招聘平台公开字段事实统计；“当前/近三月”为上游窗口标签，未返回精确观察起止日期，不能单独证明经营动能、扩张结果或履约能力",
        },
        rec_kv,
    )

    # 4. Metrics
    metrics: List[Dict[str, Any]] = list(cross["metrics"])
    for item in metrics:
        if item.get("label") == "上游风险评分":
            item["hint"] = "评分沿用原始记录，判断风险时还需核对司法记录"
            if judicial_exposure:
                item.pop("delta", None)
        elif item.get("label") == "专利储备":
            item["hint"] = "专利公开数量；归属、有效性和质量待核验"
        elif item.get("label") == "在招岗位":
            item["hint"] = "招聘平台公开数量；不代表经营动能或扩张结果"

    # 5. Insights (cross-domain first, then can supplement)
    insights: List[Dict[str, Any]] = list(cross["insights"])

    # 6. Representative records (key cross-domain facts for the "Records" section)
    rep_records: List[Dict[str, str]] = []
    invests = _investments(data)
    inv_total = _risk(data).get("investments_total") or len(invests)
    cancelled = [
        i
        for i in invests
        if "注销" in str(_pick(i, "operStatus", "经营状态", "状态") or "")
    ]
    if inv_total:
        rep_records.append(
            {
                "维度": "对外投资",
                "关键记录": f"{inv_total} 家关联企业"
                + (f"（其中 {len(cancelled)} 家已注销）" if cancelled else ""),
            }
        )
    ls = xa._litigation_summary(data)
    if ls["executed"]:
        rep_records.append(
            {"维度": "执行风险", "关键记录": f"被执行记录 {ls['executed']} 条"}
        )
    risk_score = _i(_risk(data).get("score"))
    if risk_score is not None:
        rep_records.append(
            {
                "维度": "风险评级",
                "关键记录": f"上游风险评分 {risk_score}（{risk_level_display}）",
            }
        )
    patent_total = _i(_patent(data).get("total"))
    if patent_total is not None:
        rep_records.append({"维度": "创新储备", "关键记录": f"专利 {patent_total} 件"})
    fin_n = _i(_operation(data).get("financing_count"))
    if fin_n:
        rep_records.append({"维度": "资本运作", "关键记录": f"已完成 {fin_n} 轮融资"})
    hearing_total = ls["hearings"]
    if hearing_total:
        rep_records.append(
            {"维度": "诉讼记录", "关键记录": f"开庭公告 {hearing_total} 条"}
        )
    if not rep_records:
        rep_records.append({"维度": "数据状态", "关键记录": "多维数据覆盖，详见各章节"})

    # 7. Abstract & summary — 数据驱动，不重复 verdict.summary
    n_sources = sum(
        1
        for d in (
            data.get("enterprise"),
            data.get("risk"),
            data.get("operation"),
            data.get("patent"),
            data.get("recruitment"),
        )
        if _effective(d)
    )
    risk_score = _i(_risk(data).get("score"))
    risk_level = risk_level_display
    inv_total = _risk(data).get("investments_total") or len(_investments(data))
    ls = xa._litigation_summary(data)
    hearing_total = ls["hearings"] or 0
    restriction_total = ls["restricted"] or 0
    patent_total = _i(_patent(data).get("total"))
    abstract_parts = [
        f"本报告以「{canon}」为尽调对象，直接聚合工商、风险、经营、创新、招聘 {n_sources} 大数据源，",
    ]
    # 核心数据概览（与正文表格数据一致）
    data_facts = []
    if risk_score is not None:
        data_facts.append(
            f"上游风险评分 {risk_score}（{risk_level}）"
        )
    if inv_total:
        data_facts.append(f"对外投资 {inv_total} 家")
    if hearing_total:
        data_facts.append(f"开庭公告 {hearing_total} 条")
    if restriction_total:
        data_facts.append(f"限制高消费 {restriction_total} 条")
    if patent_total is not None:
        data_facts.append(f"专利 {patent_total} 件")
    if data_facts:
        abstract_parts.append(f"核心数据：{'; '.join(data_facts[:5])}。")
    # 尽调结论
    if verdict["blockers"]:
        abstract_parts.append(f"阻断项：{'、'.join(verdict['blockers'])}。")
    if verdict["key_concerns"]:
        abstract_parts.append(f"关注点：{'、'.join(verdict['key_concerns'][:3])}。")
    abstract = "".join(abstract_parts)

    if not subject_confirmed:
        sections = []
        core = {}
        metrics = []
        insights = []
        n_sources = 0
        rep_records = [
            {
                "维度": "检索状态",
                "关键记录": "仅形成具名检索线索；工商名称与统一社会信用代码未同时确认，所有返回记录归属待核验",
            }
        ]
        abstract = (
            f"本报告仅记录对关键词「{enterprise}」的具名检索线索。"
            "工商名称与统一社会信用代码未同时确认，返回的风险、投资、专利、经营及招聘记录不得归属于目标主体；不作风险、低风险或尽调评级。"
        )

    # Keep evidence-bound narrative deterministic.  An unconstrained optional
    # rewrite can turn sparse public counts into unsupported strength claims.

    # Upstream risk scores may remain as explicitly sourced factual metrics,
    # but must never be promoted into this report's own gauge or "综合" chart.
    gauge_keys = {
        str(section.get("key") or "")
        for section in sections
        if section.get("kind") == "gauge"
    }
    if gauge_keys:
        sections = [section for section in sections if section.get("kind") != "gauge"]
        for key in gauge_keys:
            core.pop(key, None)
        attempted_sections = max(0, attempted_sections - len(gauge_keys))

    # quality report
    populated = sum(
        1
        for s in sections
        if s.get("kind") == "radar" or _effective(core.get(s["key"]))
    )
    quality = {
        "total_sections": attempted_sections,
        "populated_sections": populated,
        "empty_sections": attempted_sections - populated,
        "coverage_pct": round(populated / max(1, attempted_sections) * 100),
        "data_sources": n_sources,
        "cross_insights": len(insights),
    }

    report = {
        "report_type": REPORT_TYPE,
        "title": f"{canon} 尽调评估报告",
        "banner": BANNER,
        "subject": {
            "enterprise": canon,
            "match_raw": enterprise,
            "resolved": subject_confirmed,
            "resolve_reason": subject_reason,
        },
        "abstract": abstract,
        "summary": abstract,
        "executive_summary": [verdict["summary"]]
        + [i["interpretation"] for i in insights[:4]],
        "verdict": verdict,
        "specialty_scores": scores,
        "metrics": metrics,
        "caliber": {
            "match_target": canon,
            "match_type": "企业尽调评估（聚合 5 大业务域：工商/风险/经营/创新/招聘）",
            "data_scope": f"覆盖 {n_sources}/5 大数据源，{len(sections)} 个明细章节，{len(insights)} 条跨维度洞察",
            "products": [
                "企业大数据",
                "企业风险洞察",
                "企业经营分析",
                "专利大数据",
                "招聘大数据",
            ],
            "limit": "未确认主体时所有返回仅为具名检索线索；已确认主体时也仅整理公开事实，不生成自定义评分；专利申请人/权利人与工商主体关系、有效性及质量需逐项核验，并结合财务审计、司法核验与实地尽调。",
        },
        "core_analysis": {**core, "sections": sections},
        "representative_records": rep_records,
        "insights": insights,
        "data_source": {
            "mcp_server": "5 MCP（工商/风险/经营/创新/招聘）",
            "mcp_servers": [
                "enterprise-mcp-server",
                "enterprise-risk-mcp-server",
                "enterprise-operation-mcp-server",
                "patent-mcp-server",
                "recruitment-mcp-server",
            ],
            "report_focus": report_focus,
            "mode": source_mode,
            "dry_run": dry_run,
            "generated_at": dt.datetime.now()
            .astimezone()
            .isoformat(timespec="seconds"),
            "quality_report": quality,
            "tool_errors": list(errors.keys()) if errors else [],
            "upstream_risk_level": str(_risk(data).get("level") or ""),
            "upstream_risk_reasons": list(_risk(data).get("score_reason") or []),
            "holder_source": str((data.get("enterprise") or {}).get("holder_source") or "工商公示股东"),
        },
    }
    if not subject_confirmed:
        # A named search lead cannot attribute source records to the target.
        for key in ("upstream_risk_level", "upstream_risk_reasons", "holder_source"):
            report["data_source"].pop(key, None)
        reviewed = apply_content_review(report)
        reviewed.setdefault("data_source", {})["enabled_modules"] = {"deep_probe_enabled": bool(deep_probe)}
        if dry_run:
            # Build the labeled demonstration from its own fixture.
            dossier = build_dd_dossier_model(reviewed, dry_run=True)
            dd_f = build_dd_forensics(
                dossier,
                report=reviewed,
                dual_track=dossier["risk_dual_track"],
                dry_run=True,
                deep_probe_enabled=bool(deep_probe),
            )
            dd_f["deep_probe_enabled"] = bool(deep_probe)
            reviewed["core_analysis"]["dd_forensics"] = dd_f
            reviewed["core_analysis"]["dd_dossier"] = dossier
            reviewed["risk_dual_track"] = dossier["risk_dual_track"]
            reviewed["data_source"]["mode"] = "sample"
            reviewed["title"] = f"{canon} 投资并购尽职调查报告"
            sample_summary = dossier["verdict_summary"]
            reviewed["abstract"] = reviewed["summary"] = sample_summary
            reviewed["executive_summary"] = [sample_summary]
            reviewed["verdict"].update(
                level=dossier["verdict_level"],
                recommendation=dossier["verdict_recommendation"],
                summary=sample_summary,
            )
            reviewed["caliber"]["data_scope"] = "离线样例演练，覆盖工商与股权、近期与历史风险分层及尽调资料清单（DDRL）。"
            reviewed["insights"] = [{
                "feature": "近12个月新增与历史记录分层核验",
                "evidence": "近12个月新增被执行 1 条、开庭公告 2 条，12个月前历史行政处罚 1 次及裁判文书 3 份已分层单列。",
                "interpretation": "建议将近12个月新增执行案件结案证明及欠税完税凭证纳入交割先决条件，历史已结记录常规归档备查。",
            }]
        return reviewed

    # Compute Current-12m vs Historical Dual-Track Risk directly on live/raw risk bundle
    dual_track = compute_dd_dual_track(_risk(data))
    report["risk_dual_track"] = dual_track
    if _risk(data).get("judicial_timing_counts"):
        report["caliber"]["limit"] += (
            " 分段抽取的司法公告明细用于逐项核查，相应的时效计数和日期覆盖来源起始样本。"
        )
    if meta.get("source") == "live":
        from common import attach_pagination

        report = attach_pagination(report, meta.get("pagination_payloads") or {})
        call_usage = meta.get("call_usage")
        if isinstance(call_usage, dict) and call_usage:
            report["data_source"]["call_usage"] = call_usage
        pending_sources = meta.get("billing_unconfirmed_sources")
        if pending_sources:
            report["data_source"]["billing_status"] = "unconfirmed"
            report["data_source"]["billing_unconfirmed_sources"] = pending_sources
            report["caliber"]["limit"] += "部分来源的查询计费状态待确认，已保留取得的记录。"
        if max_pages is not None:
            report["caliber"]["limit"] += f"每项明细最多采集 {max_pages} 页。"
        report["caliber"]["limit"] += "各项明细的采集量及披露总量见分页统计。"
        for note in (meta.get("schema_limited") or {}).values():
            report["caliber"]["limit"] += note
    reviewed = apply_content_review(report, evidence)

    # Probe capital-prioritized subsidiaries & related counterparties first so gate_decision sees contagion!
    probe_res: Optional[Dict[str, Any]] = None
    if (not dry_run) and deep_probe and probe_top > 0 and subject_confirmed:
        probe_res = probe_dd_deep(canon, _investments(data), max_entities=probe_top)

    # Build preliminary dossier -> forensics (with dual_track + probe_res) -> re-sync verdict & dossier
    prelim_dossier = build_dd_dossier_model(reviewed, dry_run=dry_run)
    dd_f = build_dd_forensics(
        prelim_dossier,
        report=reviewed,
        probe_result=probe_res,
        dual_track=dual_track,
        upstream_reasons=list(_risk(data).get("score_reason") or []),
        dry_run=dry_run,
        deep_probe_enabled=bool(deep_probe),
    )
    dd_f["deep_probe_enabled"] = bool(deep_probe)
    if not deep_probe:
        dd_f["subsidiary_contagion"] = []
        dd_f["related_counterparties"] = []
        dd_f["channel_snapshot"] = {}
        if isinstance(dd_f.get("summary_kpis"), dict):
            dd_f["summary_kpis"]["probed_subsidiaries"] = 0
            dd_f["summary_kpis"]["contagion_alerts"] = 0
            dd_f["summary_kpis"]["p0_subsidiaries"] = 0
            dd_f["summary_kpis"]["related_counterparties"] = 0
    reviewed.setdefault("core_analysis", {})["dd_forensics"] = dd_f

    # Sync top-level verdict & KPI metrics with Dual-Track Gate Decision
    gate_dec = dd_f.get("gate_decision") or {}
    if gate_dec.get("gate_label") and not dry_run:
        reviewed["verdict"] = {
            **dict(reviewed.get("verdict") or {}),
            "gate_code": gate_dec.get("gate_code"),
            "level": gate_dec.get("gate_label"),
            "recommendation": gate_dec.get("recommendation"),
            "summary": gate_dec.get("summary"),
            "blockers": list(gate_dec.get("red_triggers") or []),
            "key_concerns": list(gate_dec.get("yellow_triggers") or []),
            "historical_note": gate_dec.get("historical_note"),
            "score_reality_deviation": gate_dec.get("score_reality_deviation"),
        }
    sc_cnt = dual_track.get("summary_counts") or {}
    if subject_confirmed:
        _ec = int(sc_cnt.get("enforcement_current") or 0)
        _eh = int(sc_cnt.get("enforcement_historical") or 0)
        _et = int(sc_cnt.get("enforcement_total") or 0)
        _enf_val = f"≥{_ec} 条" if (_et > _ec + _eh and _ec >= 50) else f"{_ec} 条"
        _enf_hint = (
            f"最新50条样本全在近12月内（累计总量 {_et} 条）"
            if (_et > _ec + _eh and _ec >= 50)
            else f"12个月前历史 {_eh} 条（累计 {_et} 条）"
        )
        extra_metrics = [
            {
                "label": "交易推进建议",
                "value": str(gate_dec.get("gate_label") or reviewed["verdict"].get("level") or "-"),
                "hint": f"分别核查当前存续、近12个月新增及历史记录（分界日期 {dual_track.get('cutoff_date', '-')}）",
            },
            {
                "label": "近12月新增被执行",
                "value": _enf_val,
                "hint": _enf_hint,
            },
        ]
        reviewed["metrics"] = extra_metrics + [
            m for m in (reviewed.get("metrics") or [])
            if m.get("label") not in ("交易推进建议", "尽调准入闸口", "近12月新增被执行")
        ]

    # Rebuild final dossier with synchronized forensics + gate_decision + dual_track
    reviewed["core_analysis"]["dd_dossier"] = build_dd_dossier_model(reviewed, dry_run=dry_run)
    reviewed.setdefault("data_source", {})["enabled_modules"] = {"deep_probe_enabled": bool(deep_probe)}
    raw_cnt = sum(
        len(v) for k, v in core.items()
        if k != "sections" and isinstance(v, list)
    ) + int((probe_res or {}).get("probed_subsidiaries") or 0) + int(((probe_res or {}).get("channel_snapshot") or {}).get("bidding_count") or 0)
    reviewed["data_source"]["data_hygiene"] = {
        "raw_records": raw_cnt,
        "summary_text": f"多域原始数据已执行主体归一、列表去重、近12个月与历史时效切分及缺失值核查（核查明细记录 {raw_cnt} 条）。",
    }
    return synthesize_dd_conclusions(reviewed)
