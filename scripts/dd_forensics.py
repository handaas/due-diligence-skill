#!/usr/bin/env python3
"""L3 Cross-Domain Contradictions & CP Mapping + L4 Subsidiary Contagion & Related-Party Penetration for due-diligence-skill."""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from multi_mcp_client import MultiMcpClient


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


def _extract_entity_profile(name: str, base_res: Any, g4_res: Any, person_res: Any) -> Dict[str, Any]:
    b = _as_res(base_res) if isinstance(base_res, dict) and "_error" not in base_res else {}
    info = b.get("base_info") if isinstance(b, dict) and isinstance(b.get("base_info"), dict) else (b if isinstance(b, dict) else {})
    g4 = _as_res(g4_res) if isinstance(g4_res, dict) and "_error" not in g4_res else {}
    holders = set()
    controllers = set()
    for h in (g4.get("calHolderList") or []) if isinstance(g4, dict) else []:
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
    for inv in investments:
        if len(sub_targets) >= max_entities:
            break
        if not isinstance(inv, Mapping):
            continue
        nm = _s(inv.get("被投资企业") or inv.get("企业名称") or inv.get("name") or inv.get("investEnterprise"), "")
        if not nm or nm == "-" or nm in seen_subs or "其他" in nm:
            continue
        seen_subs.add(nm)
        sub_targets.append({
            "name": nm,
            "ratio": _s(inv.get("持股比例") or inv.get("投资比例") or inv.get("ratio")),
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
            xg = _i(lp.get("limitedTotal") or lp.get("limitHighCount")) or len(_first_list(xg_raw))
            ex = _i(lp.get("enforcementTotal") or lp.get("executedCount")) or 0
            kt = _i(lp.get("caKaitingTotal") or lp.get("courtCount")) or 0
            flags = [lbl for cnt, lbl in ((sx, f"失信({sx})"), (xg, f"限高({xg})"), (ex, f"被执行({ex})"), (kt, f"开庭({kt})")) if cnt > 0]
            has_risk = bool(sx > 0 or xg > 0 or ex > 0 or kt >= 5)
            subsidiary_contagion.append({
                "name": sub["name"],
                "ratio": sub["ratio"],
                "status": sub["status"],
                "risk_score": _s(sc.get("score")) if isinstance(sc, dict) else "-",
                "risk_level": _s(sc.get("riskLevel") or sc.get("grade")) if isinstance(sc, dict) else "-",
                "risk_flags": "、".join(flags) or "暂无司法红线命中",
                "severity": "高关注" if (sx > 0 or xg > 0) else ("中关注" if has_risk else "提示参考"),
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
                        cp_candidates.append((cname, f"招投标甲方({ _s(b_item.get('infoType') or b_item.get('role')) })"))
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
                reasons.append(f"共同实控人({ '、'.join(shared_ctrl[:2]) })")
            if shared_hold:
                reasons.append(f"共股东交叉({ '、'.join(shared_hold[:2]) })")
            if shared_exec:
                reasons.append(f"交叉董监高/法人({ '、'.join(shared_exec[:2]) })")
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

        # Channel dependency snapshot (deduplicate customer/supplier/bid records first)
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


def _dry_run_dd_forensics(enterprise: str) -> Dict[str, Any]:
    return {
        "dry_run": True,
        "summary_kpis": {
            "contradiction_count": 3,
            "red_flags": 1,
            "cp_conditions": 2,
            "post_closing_items": 1,
            "probed_subsidiaries": 2,
            "contagion_alerts": 1,
            "related_counterparties": 1,
        },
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
                "title": "上游信用高评分 vs 非零执行/开庭背离",
                "dimension_a": "上游风险模型未给出高危评级",
                "dimension_b": "7类司法明细中已暴露被执行人及未决开庭公告",
                "severity": "Red Flag",
                "disposition": "由外聘律所出具逐案或有负债测算，并纳入对价扣减或托管账户条款",
            },
            {
                "rule_id": "DD-X03",
                "title": "对外投资板块含注销/异常历史壳主体",
                "dimension_a": "集团控制与参股链条包含多家关联主体",
                "dimension_b": "部分被投子公司显示注销/未实缴资本特征",
                "severity": "持续监控项",
                "disposition": "投后 90 日内完成无效休眠主体清理或工商变更备案",
            },
        ],
        "subsidiary_contagion": [
            {
                "name": f"{enterprise[:6]}精密制造子公司（样例）",
                "ratio": "100%",
                "status": "存续",
                "risk_score": "65",
                "risk_level": "中关注",
                "risk_flags": "被执行(1)、开庭(3)",
                "severity": "中关注",
                "has_contagion": True,
            },
            {
                "name": "示例华东研发院有限公司",
                "ratio": "51%",
                "status": "存续",
                "risk_score": "93",
                "risk_level": "正常参考",
                "risk_flags": "暂无司法红线命中",
                "severity": "提示参考",
                "has_contagion": False,
            },
        ],
        "related_counterparties": [
            {
                "counterparty": "示例关联精密设备采购方",
                "source_role": "渠道披露客户 / 标讯甲方",
                "relation_type": "共股东交叉核查提示",
                "evidence_chain": "【样例演练】共有二级自然人股东及交叉高管任职，需核查交易定价公允性",
                "severity": "中关注",
                "action": "列入关联交易公允性与独立性核查（CP前置确认）",
            }
        ],
        "channel_snapshot": {
            "bidding_count": 6,
            "customer_samples": 4,
            "supplier_samples": 3,
            "top_customers": "示例轨道交通集团、示例智能装备采购中心",
            "top_suppliers": "示例精密传感科技有限公司、示例电子元器件厂",
        },
        "probe_errors": [],
        "methodology": "【样例演练】融合 L3 跨维度悖论检测与 Red Flag/CP 处置映射，及 L4 核心子公司风险传导与上下游/标讯对手方关联穿透。",
    }


def build_dd_forensics(
    model: Mapping[str, Any],
    *,
    report: Optional[Mapping[str, Any]] = None,
    probe_result: Optional[Mapping[str, Any]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    subject_name = _s(model.get("subject_name"), "目标企业")
    if dry_run:
        return _dry_run_dd_forensics(subject_name)

    identity = model.get("identity") or {}
    investments = list(model.get("investments") or [])
    lit_cats = list(model.get("litigation_categories") or [])
    lit_map = {r.get("category"): (r.get("count") or 0) for r in lit_cats if isinstance(r, Mapping)}
    risk_dims = {str(r.get("风险维度")): _i(r.get("记录数")) or 0 for r in (model.get("risk_dims") or []) if isinstance(r, Mapping)}
    rep = report or {}
    rep_core = rep.get("core_analysis") if isinstance(rep.get("core_analysis"), Mapping) else {}
    rep_metrics = {str(m.get("label")): m.get("value") for m in (rep.get("metrics") or []) if isinstance(m, Mapping)}
    patent = model.get("patent") or rep_core.get("dd_patent") or {}
    rec = model.get("recruitment") or rep_core.get("dd_recruitment") or {}
    tax = list(model.get("tax_arrears") or [])
    bank = list(model.get("bankruptcy") or [])
    mortgages = list(model.get("mortgages") or [])
    ip_pledges = list(model.get("ip_pledges") or [])

    pat_total = _i(patent.get("专利总数") or rep_metrics.get("专利储备")) or 0
    rec_jobs = _i(rec.get("在招岗位") or rec.get("当前在招") or rec.get("有效岗位数") or rep_metrics.get("在招岗位")) or 0
    exec_cnt = lit_map.get("被执行人", 0)
    sx_cnt = lit_map.get("失信被执行人", 0)
    xg_cnt = lit_map.get("限制高消费", 0)
    kt_cnt = lit_map.get("开庭公告", 0)
    ws_cnt = lit_map.get("裁判文书", 0)
    up_score = _i(model.get("upstream_score") or rep_metrics.get("上游风险评分") or (rep_core.get("dd_risk_score") or {}).get("上游风险评分"))

    # L3 Contradiction Matrix
    contradictions: List[Dict[str, str]] = []
    if tax or bank or sx_cnt > 0 or xg_cnt > 0:
        contradictions.append({
            "rule_id": "DD-L3-01",
            "title": "重大信用/欠税/限高红线触发一票否决核查",
            "dimension_a": f"在营状态：{identity.get('经营状态', '-')}",
            "dimension_b": f"失信({sx_cnt}) / 限高({xg_cnt}) / 欠税({len(tax)}) / 破产({len(bank)})",
            "severity": "Red Flag",
            "disposition": "建议列为交易重大红旗项：核验清缴证明及失信限高撤销文件后再评估交易可行性",
        })
    if (pat_total >= 5 or rec_jobs >= 5) and (mortgages or ip_pledges or exec_cnt > 0):
        contradictions.append({
            "rule_id": "DD-L3-02",
            "title": "研发扩张 / 扩招活跃度与资产抵质押或被执行冲突",
            "dimension_a": f"专利 {pat_total} 件 / 在招岗位 {rec_jobs} 个",
            "dimension_b": f"动产抵押 {len(mortgages)} 笔 / 知产出质 {len(ip_pledges)} 笔 / 被执行 {exec_cnt} 条",
            "severity": "交割先决条件(CP)",
            "disposition": "查验主债权合同、核心设备与发明专利权属限制清单及解押安排作为交割先决条件",
        })
    if (up_score is not None and up_score >= 80) and (exec_cnt > 0 or kt_cnt > 0 or ws_cnt > 0):
        contradictions.append({
            "rule_id": "DD-L3-03",
            "title": "上游模型高评分与司法涉诉曝光背离",
            "dimension_a": f"上游风险评分 {up_score}（{model.get('upstream_level', '-')}）",
            "dimension_b": f"开庭 {kt_cnt} / 裁判 {ws_cnt} / 被执行 {exec_cnt}",
            "severity": "交割先决条件(CP)",
            "disposition": "禁止仅依据上游单源评分忽略或有负债，须取得外聘律所逐案审理进度与敞口评估报告",
        })

    abn_subs = [
        _s(inv.get("被投资企业") or inv.get("name"))
        for inv in investments
        if any(k in _s(inv.get("经营状态")) for k in ("注销", "吊销", "停业", "清算"))
    ]
    if abn_subs:
        contradictions.append({
            "rule_id": "DD-L3-04",
            "title": "对外投资序列含非存续/已注销主体",
            "dimension_a": f"对外投资总数 {len(investments)} 家",
            "dimension_b": f"含非存续/注销主体 {len(abn_subs)} 家（{'、'.join(abn_subs[:3])}）",
            "severity": "持续监控项",
            "disposition": "交易交割基准日前核对合并报表范围，明确是否需先行剥离清算历史主体",
        })
    if (risk_dims.get("行政处罚", 0) > 0 or risk_dims.get("经营异常", 0) > 0):
        contradictions.append({
            "rule_id": "DD-L3-05",
            "title": "行政处罚与经营异常历史整改核验",
            "dimension_a": f"主体经营状态：{identity.get('经营状态', '-')}",
            "dimension_b": f"行政处罚 {risk_dims.get('行政处罚', 0)} 条 / 经营异常 {risk_dims.get('经营异常', 0)} 条",
            "severity": "持续监控项",
            "disposition": "要求原股东就已发生处罚的整改完结及无重大违法合规声明出具书面承诺",
        })

    probe_result = probe_result or {}
    sub_contagion = list(probe_result.get("subsidiary_contagion") or [])
    rel_cps = list(probe_result.get("related_counterparties") or [])
    ch_snap = dict(probe_result.get("channel_snapshot") or {})

    # Escalate related counterparties or high-risk subsidiary contagion into contradiction list
    if any(s.get("has_contagion") for s in sub_contagion):
        bad_names = [s["name"] for s in sub_contagion if s.get("has_contagion")]
        contradictions.append({
            "rule_id": "DD-L4-01",
            "title": "重点对外投资子公司跨 MCP 风险传导预警",
            "dimension_a": f"已穿透核验 {len(sub_contagion)} 家下属/被投主体",
            "dimension_b": f"{len(bad_names)} 家触发司法或执行红线（{'、'.join(bad_names[:3])}）",
            "severity": "Red Flag" if any(s.get("severity") == "高关注" for s in sub_contagion) else "交割先决条件(CP)",
            "disposition": "将问题子公司纳入重点法定尽调与连带担保排查范围，防止风险向母公司逆向穿透",
        })
    if rel_cps:
        contradictions.append({
            "rule_id": "DD-L4-02",
            "title": "上下游或招投标对手方存在隐性股权/高管关联线索",
            "dimension_a": f"关联对方共 {len(rel_cps)} 家",
            "dimension_b": f"例：{'、'.join(r['counterparty'] for r in rel_cps[:2])}",
            "severity": "Red Flag" if any(r.get("severity") == "高关注" for r in rel_cps) else "交割先决条件(CP)",
            "disposition": "核查标的公司收入真实性、客户/供应商独立性及关联交易定价公允性，必要时列入关联交易规范 CP",
        })

    red_cnt = sum(1 for c in contradictions if c["severity"] == "Red Flag")
    cp_cnt = sum(1 for c in contradictions if "CP" in c["severity"])
    post_cnt = sum(1 for c in contradictions if "监控" in c["severity"])
    contagion_cnt = sum(1 for s in sub_contagion if s.get("has_contagion"))

    return {
        "dry_run": False,
        "summary_kpis": {
            "contradiction_count": len(contradictions),
            "red_flags": red_cnt,
            "cp_conditions": cp_cnt,
            "post_closing_items": post_cnt,
            "probed_subsidiaries": int(probe_result.get("probed_subsidiaries") or len(sub_contagion)),
            "contagion_alerts": contagion_cnt,
            "related_counterparties": len(rel_cps),
        },
        "contradictions": contradictions,
        "subsidiary_contagion": sub_contagion,
        "related_counterparties": rel_cps,
        "channel_snapshot": ch_snap,
        "probe_errors": list(probe_result.get("errors") or []),
        "methodology": "综合 L3 跨维度冲突/悖论规则（映射为 Red Flag / 交割先决条件 CP / 持续监控项）与 L4 子公司风险传导及标讯/渠道对手方隐性关联穿透。",
    }
