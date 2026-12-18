"""Locate documented risk conflicts and the evidence needed to resolve them."""

from __future__ import annotations


def _count(value):
    text = str(value).replace(",", "").strip()
    return int(text) if text.isdecimal() else None


def _enforcement(risk):
    return ((risk or {}).get("dimensions") or {}).get("enforcement") or {}


def _recent_description(enforcement):
    count = _count(enforcement.get("current"))
    if not count:
        return ""
    date = enforcement.get("latest_current")
    suffix = f"（最近一条 {date}）" if date else ""
    return f"公开明细中有近12个月被执行记录 {count:,} 条{suffix}"


def _compare(core):
    targets = (core.get("ma_compare") or {}).get("targets") or []
    confirmed = [target for target in targets if target.get("subject_confirmed") is True]
    missing = [
        target["enterprise"] for target in confirmed
        if target.get("enterprise") and _count(target.get("bid_win_total")) is None
    ]
    lines = []
    if len(confirmed) < len(targets):
        lines.append("部分候选标的的工商主体尚待核验，先确认法人与子公司归属，再比较项目业绩。")
    elif missing:
        names = "、".join(missing)
        lines.append(f"{names}缺少可用的累计中标统计，补齐各方相同年份、相同金额口径的中标明细后再比较商业规模。")
    elif confirmed:
        lines.append("候选标的已披露累计中标统计，复核各方统计年份及披露金额范围后，再逐项核查主要项目合同与回款。")
    reviews = []
    for target in confirmed:
        name = target.get("enterprise")
        recent = _recent_description(_enforcement(target.get("risk_dual_track")))
        if name and recent:
            reviews.append(f"{name}{recent}")
    if reviews:
        lines.append("，".join(reviews) + "。对应标的交割前应逐案取得执行进展及结案证明。")
    return lines


def fusion_findings(data: dict) -> list[str]:
    report_type = data.get("report_type")
    if report_type not in {"due_diligence_direct", "due_diligence_ma_compare"}:
        return []
    if (data.get("data_source") or {}).get("dry_run"):
        return []
    if (data.get("subject") or {}).get("resolved") is not True:
        return ["先核验交易标的工商主体与子公司关系，再把司法记录纳入交割条件。"]

    core = data.get("core_analysis") or {}
    if report_type == "due_diligence_ma_compare":
        return _compare(core)

    risk = data.get("risk_dual_track") or {}
    dossier = core.get("dd_dossier") or {}
    lines = []
    recent = _recent_description(_enforcement(risk))
    if recent:
        score = _count(dossier.get("upstream_score"))
        level = dossier.get("upstream_level")
        context = f"公开风险模型标为{level}（{score} 分），" if score is not None and level not in (None, "", "-") else ""
        lines.append(f"{context}{recent}。建议交割前逐案复核执行标的、账户冻结及结案凭证。")
    subsidiaries = (core.get("dd_forensics") or {}).get("subsidiary_contagion") or []
    limited = [row for row in subsidiaries if row.get("name") and _count(row.get("restricted"))]
    if limited:
        row = limited[0]
        ratio = row.get("ratio")
        ownership = f"（披露持股 {ratio}）" if isinstance(ratio, str) and ratio.endswith("%") else ""
        lines.append(
            f"在已核查子公司中有 {len(limited)} 家披露限高记录，"
            f"其中{row['name']}{ownership}有 {_count(row['restricted']):,} 条。"
            "交割前以担保合同、资金往来及交叉违约条款核定母公司敞口，并核验限高现状。"
        )
    elif not lines:
        lines.append("交割判断仍需核对当前未结执行、被限高主体及集团担保台账，确认结案凭证与上市披露一致。")
    return lines
