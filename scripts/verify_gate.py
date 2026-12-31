#!/usr/bin/env python3
"""V3 Step 3 — Deliverable Quality Gate for `due-diligence-skill`.

Supports positional `<bundle_dir>` as well as `--dir <bundle_dir>`.
Enforces final V3 deliverable contract (Word `.docx` + `data.json` ONLY):
  - Required deliverables exist: Word `.docx` + `data.json`
  - Retired formats DO NOT EXIST in output_dir: fails if any `*.html`, `*.xlsx`, `*.md`, `*.pdf`, `*.pptx` exists
  - High-DPI embedded charts in Word (`docx_inline_images >= 1`, `docx_images >= 2`)
  - Institutional reading flow: colored one-sentence `数据洞察`, `口径与边界` (`数据范围`/`参考依据`/`需要注意的点` non-empty), `术语注释`
  - ZERO `数据问题发现以及处理方式`, ZERO raw `**` markdown markers, ZERO MCP/Skill meta/tier leaks, ZERO forbidden phrases
  - Cross-file consistency between `data.json` and rendered Word `.docx`
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import zipfile
from typing import Any, Dict, List

from report_layout_flow import has_ordered_insight_copy

_VISIBLE_MCP_RE = re.compile(r"(?:\bMCP\b|[a-z]+(?:-[a-z]+)*-mcp-server)", re.I)


def _find_matches(rx: re.Pattern[str], text: str) -> List[str]:
    if not text:
        return []
    hits: List[str] = []
    for m in rx.finditer(text):
        s = max(0, m.start() - 10)
        e = min(len(text), m.end() + 12)
        frag = " ".join(text[s:e].split())
        if frag not in hits:
            hits.append(frag)
        if len(hits) >= 4:
            break
    return hits


def _find_visible_mcp_leaks(text: str) -> List[str]:
    if not text or "mcp" not in text.lower():
        return []
    hits: List[str] = []
    for m in _VISIBLE_MCP_RE.finditer(text):
        s = max(0, m.start() - 10)
        e = min(len(text), m.end() + 12)
        frag = " ".join(text[s:e].split())
        if frag not in hits:
            hits.append(frag)
        if len(hits) >= 4:
            break
    return hits


_VISIBLE_SKILL_META_RE = re.compile(
    r"(?:智能模式识别|当前自动启用|自动路由依据|识别依据：自动识别"
    r"|\b[a-z]+(?:-[a-z]+)+-skill\b|本\s*Skill|专项\s*Skill"
    r"|--max-pages|--deep-probe|--sweep-top|china-geo\.json|无外链\s*CDN|回归审查工具"
    r"|公开接口(?:返回|不返回|不覆盖|原始)|接口返回|上游接口|未调用[^\n，。；]{0,16}接口"
    r"|扩展接口|静态接口记录|登记接口返回|名录接口|接口未返回)",
    re.I,
)

_DRY_BODY_BADGE_RE = re.compile(
    r"(?:【样例(?:演练)?[^】]*】|[（(]样例(?:演练|数据|演示)?[）)]|[（(]离线样例[^）)]*[）)]|\[样例\]|样例演练：|样例提示)"
)

_DISABLED_DEEP_PHRASES = (
    "子公司风险核查",
    "子公司活跃传导",
    "子公司风险传导",
    "核心子公司风险传导",
    "核心被投子公司",
    "重点子公司风险",
    "并表子公司",
    "关联方调查",
    "对手方隐性关联",
    "隐性关联客商",
    "隐性关联对手方",
    "标讯/渠道对手方",
    "未开启穿透",
)


def _find_visible_skill_meta_leaks(text: str) -> List[str]:
    if not text:
        return []
    hits: List[str] = []
    for m in _VISIBLE_SKILL_META_RE.finditer(text):
        s = max(0, m.start() - 10)
        e = min(len(text), m.end() + 12)
        frag = " ".join(text[s:e].split())
        if frag not in hits:
            hits.append(frag)
        if len(hits) >= 4:
            break
    return hits


FORBIDDEN_PHRASES = (
    "MCP 回数质检与清洗",
    "回数质检与清洗",
    "MCP回数质检与清洗",
    "不能据此推断总体",
    "明细含未完整采集的来源",
    "数据草稿（待AI语义审校）",
    "严禁将样本金额",
    "V2 旗舰",
    "旗舰出版级",
    "出版级",
    "作战驾驶舱",
    "按需模块直隐",
    "未选即直隐",
    "零空壳",
    "严禁甩锅",
    "草稿黄条",
    "宿主 AI",
    "跨源核验",
    "跨源穿透",
    "上游开放标记",
    "-公开数据源",
    "AI 潜在机会",
    "AI 机会排雷",
    "多因子智能研判",
    "客户心智占位",
    "商业落地抓手",
    "数据问题发现以及处理方式",
    "数据清洗与问题处理",
)

_VISIBLE_TIER_LEAK_RE = re.compile(
    r"(?:(?:穿透|核验|核查|投资|股东|关联|风控|传导|取证)\s*[（(]L[1-4][)）]|(?<![A-Za-z0-9/-])L[34](?![店层楼号铺室区座馆期门])(?=[\u4e00-\u9fff]{2}))"
)

_RAW_MD_BOLD_RE = re.compile(r"\*\*[^*\n]{1,60}\*\*")

_RETIRED_SUFFIXES = (".html", ".htm", ".xlsx", ".md", ".pdf", ".pptx")


def _find_visible_tier_leaks(text: str) -> List[str]:
    if not text:
        return []
    hits: List[str] = []
    for m in _VISIBLE_TIER_LEAK_RE.finditer(text):
        s = max(0, m.start() - 8)
        e = min(len(text), m.end() + 12)
        frag = " ".join(text[s:e].split())
        if frag not in hits:
            hits.append(frag)
        if len(hits) >= 4:
            break
    return hits


def _mask_raw_dd_titles(text: str, data: Dict[str, Any]) -> str:
    """Mask verbatim upstream entity/investment/case titles before disabled-module scans."""
    if not text or not data:
        return text
    core = data.get("core_analysis") or {}
    dos = core.get("dd_dossier") if isinstance(core.get("dd_dossier"), dict) else {}
    tokens: set[str] = set()
    for row in (dos.get("investments") or []) + (dos.get("shareholders") or []):
        if isinstance(row, dict):
            for k in ("被投资企业", "股东名称", "name"):
                v = row.get(k)
                if isinstance(v, str) and len(v.strip()) >= 4:
                    tokens.add(v.strip())
    for row in (dos.get("hearings") or []) + (dos.get("penalties") or []):
        if isinstance(row, dict):
            for k in ("案由", "处罚内容", "相关主体"):
                v = row.get(k)
                if isinstance(v, str) and len(v.strip()) >= 4:
                    tokens.add(v.strip())
    masked = text
    for t in sorted(tokens, key=len, reverse=True):
        if t in masked:
            masked = masked.replace(t, " ")
    return masked


def _scan_json_for_body_badges(obj: Any, path: str, hits: List[str]) -> None:
    if len(hits) >= 4:
        return
    if isinstance(obj, str):
        m = _DRY_BODY_BADGE_RE.search(obj)
        if m:
            hits.append(f"{path}:{m.group(0)}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _scan_json_for_body_badges(v, f"{path}[{i}]", hits)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _scan_json_for_body_badges(v, f"{path}.{k}" if path else str(k), hits)


def _check_module_switch_and_sample_hygiene(
    data: Dict[str, Any],
    *,
    scenario_mode: str,
    docx_text: str,
    errors: List[str],
    checks: Dict[str, Any],
) -> None:
    """Enforce zero disabled-module residue and dry-run sample-vs-fact separation across deliverables."""
    switch_errs: List[str] = []
    sample_errs: List[str] = []
    ds = data.get("data_source") or {}
    core = data.get("core_analysis") or {}
    df = core.get("dd_forensics") if isinstance(core.get("dd_forensics"), dict) else {}
    enabled = ds.get("enabled_modules") if isinstance(ds.get("enabled_modules"), dict) else {}

    # 1. Sample-vs-fact separation (enforced even when dry_run=True)
    badge_hits: List[str] = []
    _scan_json_for_body_badges(core, "core_analysis", badge_hits)
    _scan_json_for_body_badges(data.get("subject"), "subject", badge_hits)
    _scan_json_for_body_badges(data.get("verdict"), "verdict", badge_hits)
    _scan_json_for_body_badges(data.get("risk_dual_track"), "risk_dual_track", badge_hits)
    _scan_json_for_body_badges(ds.get("data_hygiene"), "data_hygiene", badge_hits)
    if badge_hits:
        sample_errs.append(f"data.json 业务记录或主体字段混入样例标签：{'；'.join(badge_hits)}")
    if isinstance(data.get("title"), str) and ("样例演练" in data["title"] or _DRY_BODY_BADGE_RE.search(data["title"])):
        sample_errs.append(f"data.json 报告标题混入样例演练标签：{data['title'][:40]}")
    if docx_text:
        hits = _find_matches(_DRY_BODY_BADGE_RE, docx_text)
        if hits:
            sample_errs.append(f"Word 尽调备忘录正文/表格残留演练伪业务徽章：{'；'.join(hits)}")

    # 2. Disabled-module zero-residue enforcement (--no-deep-probe in standard mode)
    deep_enabled = bool(
        enabled.get("deep_probe_enabled")
        if "deep_probe_enabled" in enabled
        else df.get("deep_probe_enabled", True)
    )
    checks["deep_probe_enabled"] = deep_enabled
    if scenario_mode != "ma_compare" and not deep_enabled:
        if df.get("subsidiary_contagion"):
            switch_errs.append("data.json 已关闭深度关联穿透（--no-deep-probe）但 dd_forensics.subsidiary_contagion 非空")
        if df.get("related_counterparties"):
            switch_errs.append("data.json 已关闭深度关联穿透（--no-deep-probe）但 dd_forensics.related_counterparties 非空")
        if docx_text:
            masked_txt = _mask_raw_dd_titles(docx_text, data)
            hits = [p for p in _DISABLED_DEEP_PHRASES if p in masked_txt]
            if hits:
                switch_errs.append(f"Word 尽调备忘录已关闭深度穿透但残留子公司/对手方穿透内容：{'、'.join(hits[:5])}")

    checks["module_switch_hygiene_ok"] = len(switch_errs) == 0
    checks["sample_fact_separation_ok"] = len(sample_errs) == 0
    for err in switch_errs + sample_errs:
        if err not in errors:
            errors.append(err)


def _check_cross_file_consistency(
    data: Dict[str, Any],
    *,
    docx_text: str,
    errors: List[str],
    checks: Dict[str, Any],
) -> None:
    """Verify data.json dry_run flag and core metrics align with rendered Word deliverable."""
    ds = data.get("data_source") or {}
    is_dry = bool(ds.get("dry_run"))
    if not is_dry and docx_text and "样例演练" in docx_text:
        errors.append("Word 尽调备忘录残留演练占位文本（样例演练），与实采 data.json 不一致")

    metrics = [m for m in (data.get("metrics") or []) if isinstance(m, dict)]
    checked = 0
    mismatches: List[str] = []
    if docx_text and metrics:
        docx_compact = docx_text.replace(",", "")
        for m in metrics:
            lbl = str(m.get("label") or "").strip()
            val = str(m.get("value") or "").strip()
            if not lbl or not val or val in ("-", "0", "0 条", "0 家"):
                continue
            checked += 1
            val_compact = val.replace(",", "")
            if val not in docx_text and val_compact not in docx_compact:
                m_num = re.search(r"\d+(?:\.\d+)?", val_compact)
                if not (m_num and m_num.group(0) in docx_compact):
                    mismatches.append(f"{lbl}={val}")
            if checked >= 3:
                break
    checks["cross_file_metrics_checked"] = checked
    if mismatches and checked > 0 and len(mismatches) == checked:
        errors.append(
            f"Word 尽调备忘录与 data.json 核心指标不一致（疑似未重新生成旧 Word）：{'、'.join(mismatches)}"
        )


def _verify_data_insights_docx(docx_text: str, errors: List[str], checks: Dict[str, Any], data: dict) -> None:
    from data_insights_engine import INSIGHTS_INSUFFICIENT_NOTICE

    has_dx_di = "数据洞察" in docx_text and (
        has_ordered_insight_copy(docx_text, data)
        or INSIGHTS_INSUFFICIENT_NOTICE in docx_text
    )
    checks["data_insights_docx_ok"] = has_dx_di
    if not has_dx_di:
        errors.append("Word 专报缺少「数据洞察」先事实后判断的条目")


def verify_directory(out_dir: pathlib.Path, *, require_ai_insights: bool = False) -> Dict[str, Any]:
    out_dir = out_dir.expanduser().resolve()
    errors: List[str] = []
    warnings: List[str] = []
    checks: Dict[str, Any] = {}

    retired_files = sorted(
        p.name for p in out_dir.iterdir()
        if p.is_file() and p.suffix.lower() in _RETIRED_SUFFIXES
    ) if out_dir.is_dir() else []
    checks["retired_files_found"] = retired_files
    checks["retired_files_purged"] = len(retired_files) == 0
    if retired_files:
        errors.append(f"存在已下线/禁止交付格式文件（V3 仅允许 Word .docx + data.json）：{'、'.join(retired_files)}")

    data_json = out_dir / "data.json"
    docx_files = sorted(p for p in out_dir.glob("*.docx") if p.is_file() and not p.name.startswith("~$"))

    files_found = {
        "data_json": str(data_json) if data_json.is_file() else None,
        "docx": str(docx_files[0]) if docx_files else None,
    }
    if not files_found["data_json"]:
        errors.append("缺少 V3 必需交付物：data_json")
    if not files_found["docx"]:
        errors.append("缺少 V3 必需交付物：docx")
    if len(docx_files) > 1:
        warnings.append(f"目录包含多个 .docx 文件（{[p.name for p in docx_files]}），建议仅保留 1 份主交付 Word")

    data: Dict[str, Any] = {}
    if data_json.is_file():
        data = json.loads(data_json.read_text(encoding="utf-8"))
        ds = data.get("data_source") or {}
        checks["schema_version"] = data.get("schema_version") or "v2"
        checks["scenario_mode"] = str(ds.get("scenario_mode") or (data.get("core_analysis") or {}).get("scenario_mode") or "standard")
        checks["ai_insights_applied"] = bool(ds.get("ai_insights_applied"))
        checks["has_risk_dual_track"] = bool(isinstance(data.get("risk_dual_track"), dict) and bool(data.get("risk_dual_track")))
        if require_ai_insights and not checks["ai_insights_applied"]:
            errors.append("未检测到深度研判注入（ai_insights_applied=false）")
        bad_delivs = [
            str(item.get("path") or item.get("kind"))
            for item in (data.get("deliverables") or [])
            if isinstance(item, dict)
            and pathlib.Path(str(item.get("path") or "")).suffix.lower() in _RETIRED_SUFFIXES
        ]
        if bad_delivs:
            errors.append(f"data.json 的 deliverables 字段仍登记已下线格式：{'、'.join(bad_delivs)}")

    d_joined = ""
    if docx_files:
        try:
            import docx
            d = docx.Document(str(docx_files[0]))
            checks["docx_paragraphs"] = len(d.paragraphs)
            checks["docx_tables"] = len(d.tables)
            with zipfile.ZipFile(docx_files[0], "r") as zf:
                media_imgs = [
                    n for n in zf.namelist()
                    if n.startswith("word/media/")
                    and pathlib.Path(n).suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".emf", ".wmf"}
                ]
            checks["docx_inline_images"] = len(d.inline_shapes)
            checks["docx_images"] = max(len(media_imgs), len(d.inline_shapes))
            if checks["docx_inline_images"] < 1:
                errors.append(f"Word 文档缺少嵌入式高清统计图表（docx_inline_images={checks['docx_inline_images']} < 1）")
            if checks["docx_images"] < 2:
                errors.append(f"Word 文档嵌入图片/图表不足（docx_images={checks['docx_images']} < 2）")

            d_parts = [p.text for p in d.paragraphs if p.text]
            attn_non_empty = False
            for tb in d.tables:
                for row in tb.rows:
                    row_cells = [c.text.strip() for c in row.cells]
                    for txt in row_cells:
                        if txt:
                            d_parts.append(txt)
                    if len(row_cells) >= 2 and "需要注意的点" in row_cells[0]:
                        val = row_cells[1].strip()
                        if val and val not in ("-", "—", "无", "暂无"):
                            attn_non_empty = True
            for s in d.sections:
                for p in list(s.header.paragraphs) + list(s.footer.paragraphs):
                    if p.text:
                        d_parts.append(p.text)
            d_joined = "\n".join(d_parts)

            checks["docx_attention_non_empty"] = attn_non_empty
            for req in ("口径与边界", "数据范围", "参考依据", "需要注意的点", "术语注释"):
                if req not in d_joined:
                    errors.append(f"Word 文档缺少必要板块或口径项：{req}")
            if not attn_non_empty:
                errors.append("Word 文档「需要注意的点」内容为空")

            raw_md = _RAW_MD_BOLD_RE.findall(d_joined)
            checks["docx_raw_md_bold_count"] = len(raw_md)
            if raw_md:
                errors.append(f"Word 文档残留未解析 Markdown 粗体符号 **：{'；'.join(raw_md[:3])}")

            mcp_leaks = _find_visible_mcp_leaks(d_joined)
            if mcp_leaks:
                errors.append(f"Word 文档残留底层术语 MCP：{'；'.join(mcp_leaks)}")
            meta_leaks = _find_visible_skill_meta_leaks(d_joined)
            if meta_leaks:
                errors.append(f"Word 文档残留 Skill 自述/工程元描述：{'；'.join(meta_leaks)}")
            tier_leaks = _find_visible_tier_leaks(d_joined)
            if tier_leaks:
                errors.append(f"Word 文档残留内部层级标签：{'；'.join(tier_leaks)}")
            for bad in FORBIDDEN_PHRASES:
                if bad in d_joined:
                    errors.append(f"Word 文档残留禁用文案：{bad}")

            _verify_data_insights_docx(d_joined, errors, checks, data=data)
        except Exception as exc:
            errors.append(f"Word DOCX 校验失败：{exc}")

    if data and d_joined:
        _check_cross_file_consistency(data, docx_text=d_joined, errors=errors, checks=checks)
    if data:
        _check_module_switch_and_sample_hygiene(
            data,
            scenario_mode=str(checks.get("scenario_mode") or "standard"),
            docx_text=d_joined,
            errors=errors,
            checks=checks,
        )

    # Universal V3 30-point Word (.docx) + HTML JS hard-gate (cover, font, insights, appendices, zero leaks)
    _vg_scripts_dir = str(pathlib.Path(__file__).resolve().parent)
    if _vg_scripts_dir not in sys.path:
        sys.path.insert(0, _vg_scripts_dir)
    from report_layout_flow import enforce_v3_directory_quality
    enforce_v3_directory_quality(out_dir, checks, errors, files_map=files_found)

    return {
        "ok": len(errors) == 0,
        "dir": str(out_dir),
        "files": files_found,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pos_dir", nargs="?", help="V3 deliverable output directory (positional)")
    parser.add_argument("--dir", dest="opt_dir", help="V3 deliverable output directory")
    parser.add_argument("--require-ai-insights", action="store_true")
    args = parser.parse_args()
    target_dir = args.opt_dir or args.pos_dir
    if not target_dir:
        parser.error("请提供交付物目录路径（位置参数或 --dir）")
    res = verify_directory(pathlib.Path(target_dir), require_ai_insights=args.require_ai_insights)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if not res["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
