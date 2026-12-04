#!/usr/bin/env python3
"""Due-diligence Risk Memo & DDRL Checklist model for due-diligence-skill."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Dict, List, Mapping, Optional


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


def _ratio_display(v: Any) -> str:
    if v in (None, "", "-"):
        return "-"
    if isinstance(v, str):
        t = v.strip()
        return t if t else "-"
    if isinstance(v, (int, float)):
        if float(v) == 0:
            return "0%"
        return f"{v}%"
    return str(v)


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
            "note": _s(r.get("说明"), f"上游 {field} 独立口径（禁止跨类累加）"),
        })
    return out


def _sample_demo_dossier(enterprise: str) -> Dict[str, Any]:
    """Clearly labeled offline drill sample when dry-run has no cached reports_探迹/."""
    name = f"{enterprise or '示例目标科技有限公司'}【样例演练】"
    lit_cats = [
        {"category": "法院公告", "field": "caTotal", "count": 2, "count_display": "2", "note": "样例演练：独立公告统计，不跨类合并"},
        {"category": "立案公告", "field": "caLianTotal", "count": 3, "count_display": "3", "note": "样例演练：独立立案统计"},
        {"category": "开庭公告", "field": "caKaitingTotal", "count": 4, "count_display": "4", "note": "样例演练：含被告涉诉排期，需律所核案号进展"},
        {"category": "裁判文书", "field": "jdTotal", "count": 3, "count_display": "3", "note": "样例演练：独立裁判文书统计"},
        {"category": "被执行人", "field": "enforcementTotal", "count": 1, "count_display": "1", "note": "样例演练：触发尽调红旗，须核验清偿完结证明"},
        {"category": "失信被执行人", "field": "edTotal", "count": 0, "count_display": "0", "note": "样例演练：真实为零"},
        {"category": "限制高消费", "field": "limitedTotal", "count": 0, "count_display": "0", "note": "样例演练：真实为零"},
    ]
    return {
        "is_demo_sample": True,
        "subject_name": enterprise or "示例目标科技有限公司",
        "banner_note": "【样例演练（非实采数据）】当前处于离线 --dry-run 且未配置 reports_探迹/ 缓存，交付物使用带边界标注的演练数据演示结构；真实尽调请移除 --dry-run 运行。",
        "subject_confirmed": False,
        "confirm_reason": "离线 --dry-run 演练模式（主体尚未实采核验）",
        "verdict_level": "样例演练 · 不构成尽调结论",
        "verdict_recommendation": "接入真实 MCP 并确认主体后核查",
        "verdict_summary": "离线演练样例，仅用于预览尽调备忘录与 DDRL 核验清单交付结构。",
        "methodology_note": (
            "1) 七类司法维度严格分列，绝不跨类合并为案件总数；"
            "2) 本 Skill 绝不生成未经验证的自定义综合分或'低风险'背书；"
            "3) 股权及投资比例严格保留上游原始精度。"
        ),
        "identity": {
            "企业名称": name,
            "统一社会信用代码": "91440100SAMPLE0001",
            "法定代表人": "张某某（样例）",
            "企业类型": "有限责任公司（样例）",
            "注册资本": "5000万元人民币",
            "实缴资本": "3200万元人民币",
            "资本实缴率": "64.0%",
            "成立日期": "2018-05-18",
            "经营状态": "存续（样例）",
            "注册地址": "广东省广州市天河区（样例演练）",
        },
        "shareholders": [
            {"股东名称": "张某某（样例）", "股东类型": "自然人", "持股比例": "55.00%", "认缴出资": "2750万元", "实缴出资": "2000万元", "认缴日期": "2028-05-18"},
            {"股东名称": "星辰创投合伙企业（样例）", "股东类型": "有限合伙", "持股比例": "30.00%", "认缴出资": "1500万元", "实缴出资": "1200万元", "认缴日期": "2025-12-31"},
            {"股东名称": "技术员工持股平台（样例）", "股东类型": "有限合伙", "持股比例": "15.00%", "认缴出资": "750万元", "实缴出资": "-", "认缴日期": "2030-12-31"},
        ],
        "investments": [
            {"被投资企业": "华南智能制造子公司（样例）", "注册资本": "1000万元", "持股比例": "100%", "经营状态": "存续", "成立日期": "2020-03-11"},
            {"被投资企业": "华东供应链科技公司（样例）", "注册资本": "500万元", "持股比例": "40.00%", "经营状态": "注销", "成立日期": "2019-07-09"},
        ],
        "red_flags": [
            {"severity": "高优先级红旗", "dimension": "被执行人", "fact": "被执行人记录 1 条（样例）", "action": "要求标的方提供执行和解/结案证明及涉案账户解冻凭证"},
            {"severity": "中优先级关注", "dimension": "开庭公告", "fact": "开庭公告 4 条（样例）", "action": "核查未决买卖合同/劳动争议案由及潜在或有负债"},
            {"severity": "中优先级关注", "dimension": "行政处罚", "fact": "行政处罚 1 条（样例）", "action": "核对合规整改证明与主管部门无重大违法证明"},
            {"severity": "资本结构核查", "dimension": "资本实缴", "fact": "实缴率 64.0%，剩余 1800 万元未实缴（样例）", "action": "结合最新验资报告核实认缴期限（《新公司法》五年实缴约束）"},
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
        "hearings": [
            {"案号": "(2026)粤01民初1024号（样例）", "案由": "承揽合同纠纷", "法院": "广州市天河区人民法院", "相关主体": "原告：示例材料厂；被告：标的方", "开庭/发布日期": "2026-04-12", "公告类型": "开庭公告"},
        ],
        "restrictions": [],
        "penalties": [
            {"处罚类型": "市场监管处罚（样例）", "处罚内容": "广告用语不规范罚款 2 万元", "决定机关": "区市场监督管理局", "决定日期": "2025-08-19", "文号": "穗监处〔2025〕18号"},
        ],
        "anomalies": [],
        "mortgages": [
            {"登记编号": "440100202500881（样例）", "抵押权人": "商业银行广州分行", "金额": "800万元", "状态": "有效", "登记日期": "2025-06-01"},
        ],
        "serious_violations": [],
        "ip_pledges": [
            {"出质登记号": "IP20250401（样例）", "知识产权类型": "发明专利", "质权人": "融资租赁公司", "状态": "有效", "登记日期": "2025-04-01"},
        ],
        "tax_arrears": [
            {"税种": "增值税（样例）", "欠税余额": "12.5万元", "主管税务机关": "国家税务总局广州市天河区税务局", "发布日期": "2025-11-30", "状态": "待核验完税凭证"},
        ],
        "bankruptcy": [],
        "ddrl_items": [
            {"id": "DDRL-01", "domain": "主体身份与股权", "item": "营业执照、章程与最新版实缴验资报告", "clue": "注册资本 5000 万元，公开实缴 3200 万元", "priority": "P0 必备", "action": "核对最新工商内档与股东出资流水", "status": "待核验"},
            {"id": "DDRL-02", "domain": "司法与执行", "item": "被执行人案件清偿及未决诉讼清单", "clue": "被执行人 1 条，开庭公告 4 条（禁止跨类合并）", "priority": "P0 红线", "action": "请律所调取立案卷宗及潜在赔偿敞口测算", "status": "待核验"},
            {"id": "DDRL-03", "domain": "税务合规", "item": "欠税公告核查与完税证明", "clue": "样例提示增值税欠税 12.5 万元线索", "priority": "P0 红线", "action": "提供电子税务局最新《无欠税证明》及滞纳金缴清凭证", "status": "待核验"},
            {"id": "DDRL-04", "domain": "资产权利受限", "item": "动产抵押与知识产权出质合同及对应借款合同", "clue": "动产抵押 1 条、知识产权出质 1 条", "priority": "P1 重要", "action": "核查核心生产设备及专利是否存在质押违约与处置风险", "status": "待核验"},
            {"id": "DDRL-05", "domain": "行政合规", "item": "行政处罚整改完成证明", "clue": "行政处罚 1 条", "priority": "P1 重要", "action": "取得处罚决定书、缴款回单与合规无重大违法证明", "status": "待核验"},
            {"id": "DDRL-06", "domain": "关联方风险隔离", "item": "注销子公司清理与实控人对外担保排查", "clue": "对外投资 2 家（含 1 家注销）", "priority": "P1 重要", "action": "核实注销子公司税务/债务清零及资金往来余额", "status": "待核验"},
        ],
    }


def _collect_ddrl_items(
    *,
    subject_confirmed: bool,
    identity: Mapping[str, Any],
    lit_cats: List[Mapping[str, Any]],
    penalties: List[Any],
    anomalies: List[Any],
    mortgages: List[Any],
    serious: List[Any],
    ip_pledges: List[Any],
    tax_arrears: List[Any],
    bankruptcy: List[Any],
    investments: List[Any],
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

    lit_map = {r["category"]: r["count"] for r in lit_cats}
    if any((lit_map.get(k) or 0) > 0 for k in ("被执行人", "失信被执行人", "限制高消费")):
        add(
            "执行与信用红线",
            "被执行人/失信/限高案件结案与资金冻结排查",
            f"被执行人 {lit_map.get('被执行人') or 0} / 失信 {lit_map.get('失信被执行人') or 0} / 限高 {lit_map.get('限制高消费') or 0}",
            "P0 红线",
            "逐案调取执行通知书、和解协议、结案证明，并排查银行基本户/一般户冻结状态",
        )
    if any((lit_map.get(k) or 0) > 0 for k in ("开庭公告", "立案公告", "法院公告", "裁判文书")):
        add(
            "未决诉讼与或有负债",
            "在审诉讼卷宗、诉请金额及历史生效判决履行情况",
            f"法院公告 {lit_map.get('法院公告') or '-'} / 立案 {lit_map.get('立案公告') or '-'} / 开庭 {lit_map.get('开庭公告') or '-'} / 裁判 {lit_map.get('裁判文书') or '-'}",
            "P0 核查",
            "由外聘律所逐案出具合议进展与最大风险敞口测算，评估是否需交割先决条件/赔偿条款",
        )
    if tax_arrears:
        add(
            "税务合规",
            "欠税公告清缴凭证及主管税务局无欠税证明",
            f"探测到欠税公告线索 {len(tax_arrears)} 条",
            "P0 红线",
            "核对税款、滞纳金完税凭证，并在交割前取得税务局出具的清税/无欠税证明",
        )
    if bankruptcy or serious:
        add(
            "破产重整与严重违法",
            "破产清算/重整进展或严重违法失信名录移除文件",
            f"破产记录 {len(bankruptcy)} 条，严重违法 {len(serious)} 条",
            "P0 红线",
            "一票核验终止/重组条款，确认主体是否具备持续经营和签约合法资格",
        )
    if penalties or anomalies:
        add(
            "行政处罚与经营异常",
            "行政处罚整改报告及经营异常移出证明",
            f"行政处罚 {len(penalties)} 条，经营异常 {len(anomalies)} 条",
            "P1 重要",
            "取得处罚决定书、缴款回单及行业监管部门合规证明，排查重大违法认定",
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
        add(
            "关联方与对外投资",
            "并表子公司及已注销/异常关联方债权债务隔离核查",
            f"对外投资明细 {len(investments)} 家（其中注销线索 {cancelled_cnt} 家）",
            "P1 重要",
            "排查大额关联交易公允性、资金占用及对外担保或有责任",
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
    """Extract evidence-bound M&A / Investment Due-Diligence dossier & DDRL checklist."""
    subj = payload.get("subject") or {}
    core = payload.get("core_analysis") or {}
    verdict = payload.get("verdict") or {}
    canon = _s(subj.get("enterprise") or subj.get("match_raw"), "目标企业")
    subject_confirmed = bool(subj.get("resolved"))
    has_live_rows = any(
        bool(core.get(k))
        for k in (
            "dd_base", "dd_holders", "dd_invest", "dd_litigation",
            "dd_hearings", "dd_restrictions", "dd_penalties", "dd_anomalies",
            "dd_mortgages", "dd_serious_violations", "dd_ip_pledge",
            "dd_tax_arrears", "dd_bankruptcy",
        )
    )
    if dry_run and not subject_confirmed and not has_live_rows:
        return _sample_demo_dossier(canon)

    base = dict(core.get("dd_base") or {})
    shareholders = [dict(r) for r in (core.get("dd_holders") or []) if isinstance(r, Mapping)]
    for sh in shareholders:
        if "持股比例" in sh:
            sh["持股比例"] = _ratio_display(sh.get("持股比例"))
    investments = [dict(r) for r in (core.get("dd_invest") or []) if isinstance(r, Mapping)]
    for iv in investments:
        if "持股比例" in iv:
            iv["持股比例"] = _ratio_display(iv.get("持股比例"))
    lit_cats = _lit_rows_from_core(core)
    risk_dims = [dict(r) for r in (core.get("dd_risk_dims") or []) if isinstance(r, Mapping)]
    hearings = [dict(r) for r in (core.get("dd_hearings") or []) if isinstance(r, Mapping)]
    restrictions = [dict(r) for r in (core.get("dd_restrictions") or []) if isinstance(r, Mapping)]
    penalties = [dict(r) for r in (core.get("dd_penalties") or []) if isinstance(r, Mapping)]
    anomalies = [dict(r) for r in (core.get("dd_anomalies") or []) if isinstance(r, Mapping)]
    mortgages = [dict(r) for r in (core.get("dd_mortgages") or []) if isinstance(r, Mapping)]
    serious = [dict(r) for r in (core.get("dd_serious_violations") or []) if isinstance(r, Mapping)]
    ip_pledges = [dict(r) for r in (core.get("dd_ip_pledge") or []) if isinstance(r, Mapping)]
    tax_arrears = [dict(r) for r in (core.get("dd_tax_arrears") or []) if isinstance(r, Mapping)]
    bankruptcy = [dict(r) for r in (core.get("dd_bankruptcy") or []) if isinstance(r, Mapping)]

    dim_counts = {str(r.get("风险维度") or ""): _i(r.get("记录数")) for r in risk_dims}
    lit_counts = {r["category"]: r["count"] for r in lit_cats}

    red_flags: List[Dict[str, str]] = []
    if not subject_confirmed:
        red_flags.append({
            "severity": "P0 主体阻断",
            "dimension": "工商身份确认",
            "fact": _s(subj.get("resolve_reason"), "企业名称与统一社会信用代码未同时确认"),
            "action": "停止归属风险及尽调判断，先通过工商全称/统一信用代码确认唯一标的",
        })
    for label, key in (("失信被执行人", "失信被执行人"), ("限制高消费", "限制高消费"), ("被执行人", "被执行人")):
        c = lit_counts.get(key)
        if c and c > 0:
            red_flags.append({
                "severity": "高优先级红旗",
                "dimension": label,
                "fact": f"上游返回 {label} {c} 条",
                "action": "强制纳入交割先决条件（CP）与专项赔偿条款核验范围",
            })
    for label, rows, key in (
        ("严重违法失信", serious, "严重违法"),
        ("破产重整", bankruptcy, "破产重整"),
        ("欠税公告", tax_arrears, "欠税公告"),
        ("行政处罚", penalties, "行政处罚"),
        ("经营异常", anomalies, "经营异常"),
        ("开庭公告", hearings, "开庭公告"),
        ("动产抵押", mortgages, "动产抵押"),
        ("知识产权出质", ip_pledges, "知识产权出质"),
    ):
        cnt = dim_counts.get(key)
        eff = cnt if cnt is not None else len(rows)
        if eff > 0:
            sev = "高优先级红旗" if key in ("严重违法", "破产重整", "欠税公告") else "中优先级关注"
            red_flags.append({
                "severity": sev,
                "dimension": label,
                "fact": f"记录数 {eff} 条",
                "action": f"核验{label}具体案号/文号详情、整改或清偿证明",
            })

    ddrl_items = _collect_ddrl_items(
        subject_confirmed=subject_confirmed,
        identity=base,
        lit_cats=lit_cats,
        penalties=penalties,
        anomalies=anomalies,
        mortgages=mortgages,
        serious=serious,
        ip_pledges=ip_pledges,
        tax_arrears=tax_arrears,
        bankruptcy=bankruptcy,
        investments=investments,
    )

    return {
        "is_demo_sample": False,
        "subject_name": canon,
        "banner_note": f"尽调档案与核验台账生成时间：{dt.datetime.now().strftime('%Y-%m-%d %H:%M')}；仅整理公开事实与上游原始口径。",
        "subject_confirmed": subject_confirmed,
        "confirm_reason": _s(subj.get("resolve_reason")),
        "verdict_level": _s(verdict.get("level"), "事实观察（不评分）"),
        "verdict_recommendation": _s(verdict.get("recommendation"), "逐项人工核验"),
        "verdict_summary": _s(verdict.get("summary")),
        "methodology_note": (
            "1) 法院公告/立案公告/开庭公告/裁判文书/被执行人/失信/限高严格分列，绝不累加为案件总数；"
            "2) 绝不输出未经验证的自定义综合分或'低风险'背书；"
            "3) 所有红线与欠税/破产线索须结合法律意见书与财务审计实证核验。"
        ),
        "identity": base or {"企业名称": canon, "状态": "未获取工商基础信息"},
        "shareholders": shareholders,
        "investments": investments,
        "red_flags": red_flags,
        "litigation_categories": lit_cats,
        "risk_dims": risk_dims,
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
