#!/usr/bin/env python3
"""Due-diligence Risk Memo & DDRL Checklist model for due-diligence-skill (Dual-Track Current vs Historical)."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Dict, List, Mapping, Optional

from cross_analysis import format_source_ratio
from dd_forensics import dry_run_dual_track, evaluate_dd_dual_gate


def _s(v: Any, default: str = "-") -> str:
    if v in (None, "", [], {}):
        return default
    if isinstance(v, Mapping):
        if "value" in v and any(k in v for k in ("coinType", "unit")):
            raw_v = v.get("value")
            if raw_v in (None, ""):
                return default
            unit = str(v.get("unit") or "").strip()
            coin = str(v.get("coinType") or "").strip()
            try:
                num = float(raw_v)
                num_txt = f"{int(num):,}" if num.is_integer() else f"{num:,.2f}".rstrip("0").rstrip(".")
            except (TypeError, ValueError):
                num_txt = str(raw_v).strip()
            return f"{num_txt}{' ' + unit if unit else ''}{f'（{coin}）' if coin else ''}".strip() or default
        parts = [f"{k}: {_s(val)}" for k, val in v.items() if val not in (None, "", [], {})]
        return "；".join(parts) or default
    if isinstance(v, (list, tuple)):
        parts = [_s(x, "") for x in v if x not in (None, "", [], {})]
        return "、".join(p for p in parts if p) or default
    t = " ".join(str(v).split())
    return t or default


def _i(v: Any) -> Optional[int]:
    if v in (None, "", "-", "—", []) or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    m = re.search(r"-?\d+", str(v).replace(",", ""))
    return int(m.group()) if m else None


def _lit_rows_from_core(core: Mapping[str, Any]) -> List[Dict[str, Any]]:
    raw_rows = core.get("dd_litigation") or []
    wanted = [
        ("法院公告", "caTotal"),
        ("立案公告", "caLianTotal"),
        ("开庭公告", "caKaitingTotal"),
        ("裁判文书", "jdTotal"),
        ("被执行人", "enforcementTotal"),
        ("失信被执行人", "edTotal"),
        ("限制高消费", "limitedTotal"),
    ]
    by_dim: Dict[str, Dict[str, Any]] = {}
    for row in raw_rows if isinstance(raw_rows, list) else []:
        if isinstance(row, Mapping):
            dim = str(row.get("诉讼维度") or row.get("维度") or "").strip()
            if dim:
                by_dim[dim] = dict(row)
    out: List[Dict[str, Any]] = []
    for dim, field in wanted:
        r = by_dim.get(dim) or {}
        val_raw = r.get("数值")
        val_num = _i(val_raw)
        out.append({
            "category": dim,
            "field": field,
            "count": val_num,
            "count_display": _s(val_raw),
            "note": _s(r.get("说明"), f"统计口径标识 {field}（严格独立计次，不跨类累加）"),
        })
    return out


def _sample_demo_dossier(enterprise: str, *, deep_probe_enabled: bool = True) -> Dict[str, Any]:
    """Offline drill sample when dry-run has no cached reports."""
    name = enterprise or "示例目标科技有限公司"
    dual = dry_run_dual_track()
    gate = evaluate_dd_dual_gate(
        dual,
        upstream_score=92,
        upstream_level="低风险",
        subject_confirmed=False,
        deep_probe_enabled=deep_probe_enabled,
    )
    lit_cats = [
        {"category": "法院公告", "field": "caTotal", "count": 2, "count_display": "2", "note": "独立公告统计，不跨类合并"},
        {"category": "立案公告", "field": "caLianTotal", "count": 3, "count_display": "3", "note": "独立立案统计"},
        {"category": "开庭公告", "field": "caKaitingTotal", "count": 4, "count_display": "4", "note": "近12月 2 条 / 历史 2 条"},
        {"category": "裁判文书", "field": "jdTotal", "count": 3, "count_display": "3", "note": "均为12个月前历史记录"},
        {"category": "被执行人", "field": "enforcementTotal", "count": 1, "count_display": "1", "note": "近12月新增 1 条，列为定向 CP 核查"},
        {"category": "失信被执行人", "field": "edTotal", "count": 0, "count_display": "0", "note": "真实为零"},
        {"category": "限制高消费", "field": "limitedTotal", "count": 0, "count_display": "0", "note": "真实为零"},
    ]
    return {
        "is_demo_sample": True,
        "subject_name": name,
        "banner_note": "尽调档案与核验台账严格执行当前存续/近12个月与历史已结分层核查。",
        "subject_confirmed": False,
        "confirm_reason": "主体身份待实采核验",
        "verdict_level": "补充核验后推进",
        "verdict_recommendation": "核实近12个月新增事项，并列入交割先决条件",
        "verdict_summary": "近12个月存在新增被执行 1 条及开庭公告 2 条待核验，建议将结案证明与完税凭证纳入交割先决条件；12个月前历史记录已分层单列。",
        "upstream_score": 92,
        "upstream_level": "低风险",
        "risk_dual_track": dual,
        "gate_decision": gate,
        "score_reality_deviation": gate["score_reality_deviation"],
        "methodology_note": (
            "1) 风险严格区分当前存续/近12个月新增 vs 12个月前历史已结分层；"
            "2) 七类司法维度严格分列，绝不跨类合并为案件总数；"
            "3) 股权及投资比例严格保留原始精度。"
        ),
        "identity": {
            "企业名称": name,
            "统一社会信用代码": "91440100SAMPLE0001",
            "法定代表人": "张某某",
            "企业类型": "有限责任公司",
            "注册资本": "5000万元人民币",
            "实缴资本": "3200万元人民币",
            "资本实缴率": "64.0%",
            "成立日期": "2018-05-18",
            "经营状态": "存续",
            "注册地址": "广东省广州市天河区",
        },
        "shareholders": [
            {"股东名称": "张某某", "股东类型": "自然人", "持股比例": "55.00%", "认缴金额": "2750万元", "实缴金额": "2000万元", "认缴日期": "2028-05-18"},
            {"股东名称": "星辰创投合伙企业", "股东类型": "有限合伙", "持股比例": "30.00%", "认缴金额": "1500万元", "实缴金额": "1200万元", "认缴日期": "2025-12-31"},
            {"股东名称": "技术员工持股平台", "股东类型": "有限合伙", "持股比例": "15.00%", "认缴金额": "750万元", "实缴金额": "-", "认缴日期": "2030-12-31"},
        ],
        "investments": [
            {"被投资企业": "华南智能制造有限公司", "注册资本": "1000万元", "持股比例": "100%", "经营状态": "存续", "成立日期": "2020-03-11"},
            {"被投资企业": "华东供应链科技公司", "注册资本": "500万元", "持股比例": "40.00%", "经营状态": "注销", "成立日期": "2019-07-09"},
        ],
        "red_flags": [
            {"severity": "中优先级关注", "dimension": "被执行人（近12月）", "fact": "近12月新增被执行 1 条", "action": "纳入定向交割先决条件（CP）要求提供执行和解或结案证明"},
            {"severity": "中优先级关注", "dimension": "开庭公告（近12月）", "fact": "近12月开庭 2 条 / 历史 2 条", "action": "核查在审合同纠纷案由及潜在或有负债"},
            {"severity": "历史背景参考", "dimension": "历史行政处罚", "fact": "12个月前历史行政处罚 1 条（已过窗口）", "action": "常规核备整改归档文件，不作为当前一票否决项"},
            {"severity": "资本结构核查", "dimension": "资本实缴", "fact": "实缴率 64.0%，剩余 1800 万元未实缴", "action": "结合最新验资报告核实认缴期限（《新公司法》五年实缴约束）"},
        ],
        "litigation_categories": lit_cats,
        "risk_dims": [
            {"风险维度": "行政处罚", "记录数": 1},
            {"风险维度": "经营异常", "记录数": 0},
            {"风险维度": "限制高消费", "记录数": 0},
            {"风险维度": "开庭公告", "记录数": 4},
            {"风险维度": "动产抵押", "记录数": 1},
            {"风险维度": "严重违法", "记录数": 0},
            {"风险维度": "知识产权出质", "记录数": 1},
            {"风险维度": "欠税公告", "记录数": 1},
            {"风险维度": "破产重整", "记录数": 0},
        ],
        "enforcements": [
            {"案号": "(2026)粤0106执881号", "立案日期": dt.date.today().isoformat(), "时效分层": "当前/近12月新增"},
        ],
        "announcements": [],
        "hearings": [
            {"案号": "(2026)粤01民初1024号", "案由": "承揽合同纠纷", "法院": "广州市天河区人民法院", "相关主体": "原告：示例材料厂；被告：标的方", "开庭/发布日期": "2026-04-12", "公告类型": "开庭公告", "时效分层": "当前/近12月"},
        ],
        "restrictions": [],
        "penalties": [
            {"处罚类型": "市场监管处罚", "处罚内容": "广告用语不规范罚款 2 万元", "决定机关": "区市场监督管理局", "决定日期": "2024-08-19", "文号": "穗监处〔2024〕18号", "时效分层": "历史(>12月)"},
        ],
        "anomalies": [],
        "mortgages": [
            {"登记编号": "440100202500881", "抵押权人": "商业银行广州分行", "金额": "800万元", "状态": "有效", "登记日期": "2025-06-01"},
        ],
        "serious_violations": [],
        "ip_pledges": [
            {"出质登记号": "IP20250401", "知识产权类型": "发明专利", "质权人": "融资租赁公司", "状态": "有效", "登记日期": "2025-04-01"},
        ],
        "tax_arrears": [
            {"税种": "增值税", "欠税余额": "12.5万元", "主管税务机关": "国家税务总局广州市天河区税务局", "发布日期": "2025-11-30", "状态": "待核验完税凭证"},
        ],
        "bankruptcy": [],
        "ddrl_items": [
            {"id": "DDRL-01", "domain": "主体身份与股权", "item": "营业执照、章程与最新版实缴验资报告", "clue": "注册资本 5000 万元，公开实缴 3200 万元", "priority": "P0 必备", "action": "核对最新工商内档与股东出资流水", "status": "待核验"},
            {"id": "DDRL-02", "domain": "近12月司法与执行", "item": "近12个月新增被执行案件结案证明", "clue": "近12月被执行 1 条，失信 0 条，限高 0 条", "priority": "P1 定向CP", "action": "调取执行和解或结案凭证，确认无账户冻结", "status": "待核验"},
            {"id": "DDRL-03", "domain": "税务合规", "item": "欠税公告核查与完税证明", "clue": "公开记录提示增值税欠税 12.5 万元线索", "priority": "P0 红线", "action": "提供电子税务局最新《无欠税证明》及滞纳金缴清凭证", "status": "待核验"},
            {"id": "DDRL-04", "domain": "资产权利受限", "item": "动产抵押与知识产权出质合同及对应借款合同", "clue": "动产抵押 1 条、知识产权出质 1 条", "priority": "P1 重要", "action": "核查核心生产设备及专利是否存在质押违约与处置风险", "status": "待核验"},
            {"id": "DDRL-05", "domain": "历史合规核备", "item": "12个月前历史行政处罚整改归档", "clue": "历史行政处罚 1 条（近12月 0 条）", "priority": "P2 历史核备", "action": "取得历史缴款回单及整改完成底稿归档", "status": "待核验"},
            (
                {"id": "DDRL-06", "domain": "关联方风险隔离", "item": "注销子公司清理与实控人对外担保排查", "clue": "对外投资 2 家（含 1 家注销）", "priority": "P1 重要", "action": "核实注销子公司税务/债务清零及资金往来余额", "status": "待核验"}
                if deep_probe_enabled
                else {"id": "DDRL-06", "domain": "对外投资核查", "item": "注销被投企业清理与实控人对外担保排查", "clue": "对外投资 2 家（含 1 家注销）", "priority": "P1 重要", "action": "核实注销被投企业税务/债务清零及资金往来余额", "status": "待核验"}
            ),
        ],
    }


def _collect_ddrl_items(
    *,
    subject_confirmed: bool,
    identity: Mapping[str, Any],
    lit_cats: List[Mapping[str, Any]],
    dual_track: Mapping[str, Any],
    gate_decision: Mapping[str, Any],
    penalties: List[Any],
    anomalies: List[Any],
    mortgages: List[Any],
    serious: List[Any],
    ip_pledges: List[Any],
    tax_arrears: List[Any],
    bankruptcy: List[Any],
    investments: List[Any],
    deep_probe_enabled: bool = True,
) -> List[Dict[str, str]]:
    items: List[Dict[str, str]] = []
    idx = 1

    def add(domain: str, item: str, clue: str, priority: str, action: str) -> None:
        nonlocal idx
        items.append({
            "id": f"DDRL-{idx:02d}",
            "domain": domain,
            "item": item,
            "clue": clue,
            "priority": priority,
            "action": action,
            "status": "待核验",
        })
        idx += 1

    sc = dict((dual_track or {}).get("summary_counts") or {})
    ed = int(sc.get("dishonest_active") or 0)
    lim = int(sc.get("restricted_active") or 0)
    enf_tot = int(sc.get("enforcement_total") or 0)
    enf_cur = int(sc.get("enforcement_current") or 0)
    enf_hist = int(sc.get("enforcement_historical") or 0)
    pen_cur = int(sc.get("penalties_current") or 0)
    pen_hist = int(sc.get("penalties_historical") or 0)
    ano_act = int(sc.get("anomalies_active") or 0)
    ano_hist = int(sc.get("anomalies_historical") or 0)
    tax_cur = int(sc.get("tax_current") or 0)
    bk_cur = int(sc.get("bankruptcy_current") or 0)
    sv_act = int(sc.get("serious_active") or 0)
    dev = (gate_decision or {}).get("score_reality_deviation") or {}

    if not subject_confirmed:
        add(
            "主体唯一性",
            "企业全称与统一社会信用代码核验",
            "当前主体身份未完全确认，公开检索线索尚不能唯一归属目标主体",
            "P0 阻断",
            "取得营业执照正副本、法定代表人身份证及授权委托书确认唯一主体",
        )
    else:
        add(
            "主体与实缴资本",
            "工商内档、最新公司章程及实缴验资凭证",
            f"注册资本 {_s(identity.get('注册资本'))} / 实缴资本 {_s(identity.get('实缴资本'))}（实缴率 {_s(identity.get('资本实缴率'))}）",
            "P0 必备",
            "对照《新公司法》出资期限要求，核对实缴银行回单及股东出资协议",
        )

    if ed > 0 or lim > 0 or enf_cur >= 5:
        add(
            "当前执行与信用红线",
            "失信/限高撤销文件及近12个月高频被执行清偿排查",
            f"当前失信 {ed} / 限高 {lim} / 近12月新增被执行 {enf_cur} 条（历史 {enf_hist} 条，累计 {enf_tot} 条）",
            "P0 红线",
            "逐案调取执行通知书、和解协议、结案证明，并排查银行基本户/一般户查封冻结状态",
        )
    elif 1 <= enf_cur <= 4:
        add(
            "近12月新增执行核销",
            "近12个月新增被执行案件和解或结案凭证",
            f"近12月新增被执行 {enf_cur} 条（失信 0 / 限高 0；12个月前历史 {enf_hist} 条）",
            "P1 定向CP",
            "纳入交割先决条件（CP），要求标的方逐案出具履行完毕或和解撤执证明",
        )
    elif enf_hist > 0:
        add(
            "历史执行归档核备",
            "12个月前历史被执行案件完结底稿归档",
            f"近12月新增被执行 0 条；仅存12个月前历史记录 {enf_hist} 条（不构成当前阻断项）",
            "P2 历史核备",
            "由法务常规查验历史案件已结案或已履行完毕归档记录即可",
        )

    if dev.get("triggered"):
        add(
            "评分背离专项复核",
            "上游高评分与近12个月底层执行/子公司暴露交叉核对" if deep_probe_enabled else "上游高评分与近12个月底层执行记录交叉核对",
            _s(dev.get("headline")),
            "P0 红线" if dev.get("severity") == "严重背离" else "P1 定向CP",
            (
                "不采信模型静态高分背书，独立测算母公司及并表问题子公司或有负债与连带担保敞口"
                if deep_probe_enabled
                else "不采信模型静态高分背书，独立测算目标主体或有负债与连带担保敞口"
            ),
        )

    lit_map = {r["category"]: r["count"] for r in lit_cats}
    if any((lit_map.get(k) or 0) > 0 for k in ("开庭公告", "立案公告", "法院公告", "裁判文书")):
        hr_cur = int(sc.get("hearings_current") or 0)
        ca_cur = int(sc.get("announcements_current") or 0)
        jd_cur = int(sc.get("judgments_current") or 0)
        add(
            "未决诉讼与或有负债",
            "近12个月在审诉讼卷宗、诉请金额及生效判决履行情况",
            f"累计：法院公告 {lit_map.get('法院公告') or '-'} / 开庭 {lit_map.get('开庭公告') or '-'} / 裁判 {lit_map.get('裁判文书') or '-'}（近12月样本：开庭 {hr_cur} / 公告 {ca_cur} / 裁判 {jd_cur}）",
            "P0 核查" if (hr_cur >= 20 or jd_cur >= 10) else "P1 重要",
            "优先核查近12个月新增被告类诉讼进展与最大赔偿敞口，历史已结案件常规留档",
        )
    if tax_arrears or tax_cur > 0:
        add(
            "税务合规",
            "欠税公告清缴凭证及主管税务局无欠税证明",
            f"探测到欠税公告 {len(tax_arrears)} 条（近12月新增 {tax_cur} 条）",
            "P0 红线" if tax_cur > 0 else "P1 重要",
            "核对税款、滞纳金完税凭证，并在交割前取得税务局出具的清税/无欠税证明",
        )
    if bankruptcy or serious or bk_cur > 0 or sv_act > 0:
        add(
            "破产重整与严重违法",
            "破产清算/重整进展或严重违法失信名录移除文件",
            f"破产记录 {len(bankruptcy)} 条（近12月 {bk_cur}），严重违法 {len(serious)} 条（在列 {sv_act}）",
            "P0 红线",
            "一票核验终止/重组条款，确认主体是否具备持续经营和签约合法资格",
        )
    if pen_cur > 0 or ano_act > 0:
        add(
            "当前行政合规整改",
            "近12个月行政处罚整改报告及在列经营异常移出证明",
            f"近12月处罚 {pen_cur} 条（历史 {pen_hist}），在列异常 {ano_act} 条（已移出 {ano_hist}）",
            "P1 定向CP",
            "取得处罚决定书、缴款回单及主管部门合规与异常移出证明",
        )
    elif penalties or anomalies:
        add(
            "历史行政合规核备",
            "历史已结行政处罚及已移出经营异常归档核查",
            f"近12月无新增处罚及在列异常；历史处罚 {len(penalties)} 条、已移出异常 {len(anomalies)} 条",
            "P2 历史核备",
            "索取历史整改完结底稿归档，确认无重大持续影响",
        )
    if mortgages or ip_pledges:
        add(
            "资产权利受限",
            "动产抵押与知识产权出质清单及主债权合同",
            f"动产抵押 {len(mortgages)} 条，知识产权出质 {len(ip_pledges)} 条",
            "P1 重要",
            "核实抵质押对应融资余额、到期日及核心生产资产/专利处置受限边界",
        )
    if investments:
        cancelled_cnt = sum(1 for r in investments if isinstance(r, Mapping) and "注销" in _s(r.get("经营状态")))
        if deep_probe_enabled:
            p0_sub = int(((gate_decision or {}).get("subsidiary_tiers") or {}).get("p0_high") or 0)
            add(
                "子公司风险传导与隔离",
                "核心并表子公司司法穿透、对外担保及注销主体清理核查",
                f"展示核心投资 {len(investments)} 家（注销线索 {cancelled_cnt} 家；穿透 P0 高危子公司 {p0_sub} 家）",
                "P0 红线" if p0_sub > 0 else "P1 重要",
                "重点核查高危子公司资金归集、母公司连带担保与交叉违约条款，必要时交割前剥离",
            )
        else:
            add(
                "对外投资核查",
                "注销被投企业清理及母公司对外担保核查",
                f"展示对外投资 {len(investments)} 家（注销线索 {cancelled_cnt} 家）",
                "P1 重要",
                "核实注销被投企业税务/债务清零及母公司对外连带担保敞口",
            )
    if len(items) < 4:
        add(
            "财务审计与实地访谈",
            "近三年审计报告、银行流水及管理层访谈",
            "公开工商与风险检索未代替经审计财务报表与合同台账",
            "P1 常规",
            "补充索取近三年一期审计报表、大额客户/供应商合同及涉密/合规承诺函",
        )
    return items


def build_dd_dossier_model(payload: Mapping[str, Any], *, dry_run: bool = False) -> Dict[str, Any]:
    """Extract evidence-bound M&A / Investment Due-Diligence dossier & Dual-Track DDRL checklist."""
    subj = payload.get("subject") or {}
    core = payload.get("core_analysis") or {}
    verdict = payload.get("verdict") or {}
    canon = _s(subj.get("enterprise") or subj.get("match_raw"), "目标企业")
    subject_confirmed = bool(subj.get("resolved"))
    has_live_rows = any(
        bool(core.get(k))
        for k in (
            "dd_base", "dd_holders", "dd_invest", "dd_investments", "dd_litigation",
            "dd_enforcements", "dd_hearings", "dd_announcements", "dd_restrictions",
            "dd_penalties", "dd_anomalies", "dd_mortgages", "dd_serious_violations",
            "dd_ip_pledge", "dd_tax_arrears", "dd_bankruptcy",
        )
    )
    ds_en = (payload.get("data_source") or {}).get("enabled_modules") or {}
    forensics_pre = core.get("dd_forensics") if isinstance(core.get("dd_forensics"), Mapping) else {}
    deep_on = bool(
        forensics_pre.get("deep_probe_enabled")
        if "deep_probe_enabled" in forensics_pre
        else ds_en.get("deep_probe_enabled", True)
    )
    if dry_run and not subject_confirmed and not has_live_rows:
        return _sample_demo_dossier(canon, deep_probe_enabled=deep_on)

    base = dict(core.get("dd_base") or {})
    shareholders = [dict(r) for r in (core.get("dd_holders") or []) if isinstance(r, Mapping)]
    for sh in shareholders:
        if "持股比例" in sh:
            sh["持股比例"] = format_source_ratio(sh.get("持股比例"))
    investments = [dict(r) for r in (core.get("dd_investments") or core.get("dd_invest") or []) if isinstance(r, Mapping)]
    for iv in investments:
        if "持股比例" in iv:
            iv["持股比例"] = format_source_ratio(iv.get("持股比例"))
    lit_cats = _lit_rows_from_core(core)
    risk_dims = [dict(r) for r in (core.get("dd_risk_dims") or []) if isinstance(r, Mapping)]
    enforcements = [dict(r) for r in (core.get("dd_enforcements") or []) if isinstance(r, Mapping)]
    announcements = [dict(r) for r in (core.get("dd_announcements") or []) if isinstance(r, Mapping)]
    hearings = [dict(r) for r in (core.get("dd_hearings") or []) if isinstance(r, Mapping)]
    restrictions = [dict(r) for r in (core.get("dd_restrictions") or []) if isinstance(r, Mapping)]
    penalties = [dict(r) for r in (core.get("dd_penalties") or []) if isinstance(r, Mapping)]
    anomalies = [dict(r) for r in (core.get("dd_anomalies") or []) if isinstance(r, Mapping)]
    mortgages = [dict(r) for r in (core.get("dd_mortgages") or []) if isinstance(r, Mapping)]
    serious = [dict(r) for r in (core.get("dd_serious_violations") or []) if isinstance(r, Mapping)]
    ip_pledges = [dict(r) for r in (core.get("dd_ip_pledge") or []) if isinstance(r, Mapping)]
    tax_arrears = [dict(r) for r in (core.get("dd_tax_arrears") or []) if isinstance(r, Mapping)]
    bankruptcy = [dict(r) for r in (core.get("dd_bankruptcy") or []) if isinstance(r, Mapping)]

    # Extract upstream score & level from payload metrics
    up_score: Optional[int] = None
    up_level = ""
    for m in (payload.get("metrics") or []):
        if isinstance(m, Mapping) and m.get("label") == "上游风险评分":
            up_score = _i(m.get("value"))
            up_level = str(m.get("delta") or "")
            break
    if not up_level:
        up_level = str((payload.get("data_source") or {}).get("upstream_risk_level") or "")
    up_reasons = list((payload.get("data_source") or {}).get("upstream_risk_reasons") or [])

    dual_track = payload.get("risk_dual_track") if isinstance(payload.get("risk_dual_track"), Mapping) else {}
    forensics_existing = core.get("dd_forensics") if isinstance(core.get("dd_forensics"), Mapping) else {}
    sub_contagion = list(forensics_existing.get("subsidiary_contagion") or []) if deep_on else []
    gate_decision = (
        dict(forensics_existing["gate_decision"])
        if isinstance(forensics_existing.get("gate_decision"), Mapping)
        else evaluate_dd_dual_gate(
            dual_track,
            upstream_score=up_score,
            upstream_level=up_level,
            upstream_reasons=up_reasons,
            subsidiary_contagion=sub_contagion,
            subject_confirmed=subject_confirmed,
            deep_probe_enabled=deep_on,
        )
    )
    deviation = gate_decision.get("score_reality_deviation") or {}
    sc = dict((dual_track or {}).get("summary_counts") or {})

    dim_counts = {str(r.get("风险维度") or ""): _i(r.get("记录数")) for r in risk_dims}
    lit_counts = {r["category"]: r["count"] for r in lit_cats}

    # Build recency-aware Red Flags (Current/Recent-12m vs Historical!)
    red_flags: List[Dict[str, str]] = []
    if not subject_confirmed:
        red_flags.append({
            "severity": "P0 主体阻断",
            "dimension": "工商身份确认",
            "fact": _s(subj.get("resolve_reason"), "企业名称与统一社会信用代码未同时确认"),
            "action": "停止归属风险及尽调判断，先通过工商全称/统一信用代码确认唯一标的",
        })

    if deviation.get("triggered"):
        red_flags.append({
            "severity": "重大风险" if deviation.get("severity") == "严重背离" else "中优先级关注",
            "dimension": "评分-现实背离预警",
            "fact": _s(deviation.get("headline")),
            "action": (
                "禁止以模型高分替代底层核查，须逐案核对近12个月执行及子公司涉诉敞口"
                if deep_on
                else "禁止以模型高分替代底层核查，须逐案核对近12个月执行案件敞口"
            ),
        })

    ed = int(sc.get("dishonest_active") if "dishonest_active" in sc else (lit_counts.get("失信被执行人") or 0))
    lim = int(sc.get("restricted_active") if "restricted_active" in sc else (lit_counts.get("限制高消费") or 0))
    enf_tot = int(sc.get("enforcement_total") if "enforcement_total" in sc else (lit_counts.get("被执行人") or 0))
    enf_cur = int(sc.get("enforcement_current") if "enforcement_current" in sc else enf_tot)
    enf_hist = int(sc.get("enforcement_historical") or 0)
    enf_lat_cur = str(sc.get("enforcement_latest_current") or "")
    enf_lat_hist = str(sc.get("enforcement_latest_historical") or "")

    if ed > 0:
        red_flags.append({
            "severity": "重大风险",
            "dimension": "当前失信被执行人",
            "fact": f"当前存续失信被执行人 {ed} 条",
            "action": "核实义务是否已全部履行、相关限制是否已撤销。在取得证明前，建议暂缓放款和交割",
        })
    if lim > 0:
        red_flags.append({
            "severity": "重大风险",
            "dimension": "当前限制高消费",
            "fact": f"当前限制高消费 {lim} 条",
            "action": "核查法定代表人及公司限高撤销进度，纳入交割前置阻断条件",
        })
    if enf_cur >= 5:
        red_flags.append({
            "severity": "重大风险",
            "dimension": "近12月新增被执行人",
            "fact": f"近12个月新增被执行 {enf_cur} 条" + (f"（最新 {enf_lat_cur}）" if enf_lat_cur else "") + f"；12个月前历史 {enf_hist} 条（累计 {enf_tot} 条）",
            "action": "存在高频持续执行压力，强制纳入交割先决条件（CP）与专项赔偿/托管账户条款",
        })
    elif 1 <= enf_cur <= 4:
        red_flags.append({
            "severity": "中优先级关注",
            "dimension": "近12月新增被执行人",
            "fact": f"近12个月新增被执行 {enf_cur} 条" + (f"（最新 {enf_lat_cur}）" if enf_lat_cur else "") + f"；历史已过窗口 {enf_hist} 条",
            "action": "非系统性红线，纳入定向 CP 核销近12个月执行案履行/结案证明即可",
        })
    elif enf_hist > 0:
        red_flags.append({
            "severity": "历史背景参考",
            "dimension": "历史被执行人（已过12月窗口）",
            "fact": f"近12个月新增 0 条；仅存12个月前历史被执行 {enf_hist} 条" + (f"（历史最新 {enf_lat_hist}）" if enf_lat_hist else ""),
            "action": "按常规流程核验并留存历史案件的结案材料",
        })

    sv_act = int(sc.get("serious_active") or 0)
    bk_cur = int(sc.get("bankruptcy_current") or 0)
    tax_cur = int(sc.get("tax_current") or 0)
    pen_cur = int(sc.get("penalties_current") or 0)
    pen_hist = int(sc.get("penalties_historical") or 0)
    ano_act = int(sc.get("anomalies_active") or 0)
    ano_hist = int(sc.get("anomalies_historical") or 0)

    if sv_act > 0 or (not sc and len(serious) > 0):
        red_flags.append({"severity": "重大风险", "dimension": "当前在列严重违法", "fact": f"当前在列严重违法 {sv_act or len(serious)} 条", "action": "核查移除进展与经营资格受限影响"})
    if bk_cur > 0 or (not sc and len(bankruptcy) > 0):
        red_flags.append({"severity": "重大风险", "dimension": "破产重整（近12月）", "fact": f"近12月破产重整记录 {bk_cur or len(bankruptcy)} 条", "action": "优先核验破产或重整裁定及债权申报状态"})
    if tax_cur > 0 or (not sc and len(tax_arrears) > 0):
        red_flags.append({"severity": "重大风险", "dimension": "欠税公告（近12月）", "fact": f"近12月欠税公告 {tax_cur or len(tax_arrears)} 条", "action": "交割前必须取得主管税务机关《无欠税证明》"})
    elif len(tax_arrears) > 0:
        red_flags.append({"severity": "历史背景参考", "dimension": "历史欠税公告", "fact": f"12个月前历史欠税公告 {len(tax_arrears)} 条（近12月 0 条）", "action": "核验历史税款滞纳金已清缴完税凭证"})
    if pen_cur > 0:
        red_flags.append({"severity": "中优先级关注", "dimension": "行政处罚（近12月）", "fact": f"近12月新增行政处罚 {pen_cur} 条（历史 {pen_hist} 条）", "action": "核验整改完结及无重大违法违规证明"})
    elif pen_hist > 0 or (not sc and (dim_counts.get("行政处罚") or len(penalties)) > 0):
        red_flags.append({"severity": "历史背景参考", "dimension": "历史行政处罚", "fact": f"12个月前历史行政处罚 {pen_hist or dim_counts.get('行政处罚') or len(penalties)} 条（近12月 0 条）", "action": "常规留存历史整改归档底稿"})
    if ano_act > 0:
        red_flags.append({"severity": "中优先级关注", "dimension": "当前在列经营异常", "fact": f"当前仍在列经营异常 {ano_act} 条（历史已移出 {ano_hist} 条）", "action": "要求交割前完成异常名录移出手续"})
    elif ano_hist > 0:
        red_flags.append({"severity": "历史背景参考", "dimension": "历史经营异常（已移出）", "fact": f"历史已移出经营异常 {ano_hist} 条（当前在列 0 条）", "action": "已移出不构成当前阻断，留档备查"})

    for label, rows, key in (
        ("开庭公告", hearings, "开庭公告"),
        ("动产抵押", mortgages, "动产抵押"),
        ("知识产权出质", ip_pledges, "知识产权出质"),
    ):
        cnt = dim_counts.get(key)
        eff = cnt if cnt is not None else len(rows)
        if eff > 0:
            if key == "开庭公告" and sc:
                fact_txt = f"累计开庭公告 {eff} 条（近12月/当年样本 {int(sc.get('hearings_current') or 0)} 条，历史样本 {int(sc.get('hearings_historical') or 0)} 条）"
            else:
                fact_txt = f"记录数 {eff} 条"
            red_flags.append({
                "severity": "中优先级关注",
                "dimension": label,
                "fact": fact_txt,
                "action": f"核验{label}具体案号/文号详情、主体角色及整改或解押证明",
            })

    ddrl_items = _collect_ddrl_items(
        subject_confirmed=subject_confirmed,
        identity=base,
        lit_cats=lit_cats,
        dual_track=dual_track,
        gate_decision=gate_decision,
        penalties=penalties,
        anomalies=anomalies,
        mortgages=mortgages,
        serious=serious,
        ip_pledges=ip_pledges,
        tax_arrears=tax_arrears,
        bankruptcy=bankruptcy,
        investments=investments,
        deep_probe_enabled=deep_on,
    )

    return {
        "is_demo_sample": False,
        "subject_name": canon,
        "banner_note": f"尽调档案与核验台账生成时间：{dt.datetime.now().strftime('%Y-%m-%d %H:%M')}；严格执行当前存续/近12个月 vs 历史已结双轨分层。",
        "subject_confirmed": subject_confirmed,
        "confirm_reason": _s(subj.get("resolve_reason")),
        "verdict_level": _s(gate_decision.get("gate_label") or verdict.get("level"), "事实观察"),
        "verdict_recommendation": _s(gate_decision.get("recommendation") or verdict.get("recommendation"), "逐项人工核验"),
        "verdict_summary": _s(gate_decision.get("summary") or verdict.get("summary")),
        "upstream_score": up_score,
        "upstream_level": up_level or "-",
        "risk_dual_track": dict(dual_track) if isinstance(dual_track, Mapping) else {},
        "gate_decision": gate_decision,
        "score_reality_deviation": deviation,
        "methodology_note": (
            "1) 风险按12个月切分点严格区分「当前存续/近12月新增」与「12个月前/已移出历史」，以案件日期和移出状态区分当前风险与历史背景；"
            + (
                "2) 主动检验「上游模型高分 vs 底层近12个月执行及子公司传导」背离；"
                if deep_on
                else "2) 主动检验「上游模型高分 vs 底层近12个月执行记录」背离；"
            )
            + "3) 法院公告/立案/开庭/裁判/被执行人/失信/限高七类严格分列，持股比例保留原始精度。"
        ),
        "identity": base or {"企业名称": canon, "状态": "未获取工商基础信息"},
        "shareholders": shareholders,
        "investments": investments,
        "red_flags": red_flags,
        "litigation_categories": lit_cats,
        "risk_dims": risk_dims,
        "enforcements": enforcements,
        "announcements": announcements,
        "hearings": hearings,
        "restrictions": restrictions,
        "penalties": penalties,
        "anomalies": anomalies,
        "mortgages": mortgages,
        "serious_violations": serious,
        "ip_pledges": ip_pledges,
        "tax_arrears": tax_arrears,
        "bankruptcy": bankruptcy,
        "ddrl_items": ddrl_items,
    }
