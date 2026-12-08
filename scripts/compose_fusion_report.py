#!/usr/bin/env python3
"""Compose a due-diligence report.

Default mode (direct-mcp): connect to 5 MCP servers (enterprise / risk /
operation / patent / recruitment), pull raw data, run cross-domain analysis,
and produce a rich report with cross-dimensional insights + specialty score
matrix + structured verdict. Use ``--dry-run`` to read cached reports_探迹/
JSONs without contacting MCP.

Legacy modes (``--reports-dir`` / ``--skills-dir`` / ``--no-direct-mcp``):
aggregate pre-existing atomic-skill reports via fusion_engine.

Usage::

  # default: direct multi-MCP (or dry-run from cached reports)
  python compose_fusion_report.py --enterprise "广州探迹科技有限公司" \\
    --dry-run --output output/尽调.json --report-output output/尽调.html

  # real run (needs MCP connection configured)
  python compose_fusion_report.py --enterprise "广州探迹科技有限公司" \\
    --output output/尽调.json --report-output output/尽调.html

  # legacy: aggregate pre-existing atomic reports
  python compose_fusion_report.py --enterprise "广州探迹科技有限公司" \\
    --reports-dir ../../reports_探迹 --output output/尽调.json --report-output output/尽调.html
"""
from __future__ import annotations

import argparse
import pathlib
import re
import sys
from typing import Any, Dict, List
# V2 compatibility guard: legacy V1 report.html/report.md renderer removed.
def render_html(payload): return ''
def render_markdown(payload): return ''
def html_to_pdf(h, p): return None
# V2 compatibility guard: legacy V1 report.html/report.md renderer removed.
def render_html(payload): return ''
def render_markdown(payload): return ''
def html_to_pdf(h, p): return None



from common import json_dumps, print_json
def prepare_draft(payload): return payload

from dd_memo_model import build_dd_dossier_model
from deliver_dd_docx import build_dd_docx
from deliver_dd_workbook import build_dd_workbook
from deliver_dd_archive import render_dd_archive_html

SKILLS_ROOT = pathlib.Path(__file__).resolve().parents[2]


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", str(name or "").strip()).strip("_")
    return (cleaned or "目标企业")[:40]


def generate_deliverables(payload: Dict[str, Any], out_dir: pathlib.Path) -> List[Dict[str, str]]:
    """Produce Word Risk Memo (.docx), 5-Sheet DDRL Workbook (.xlsx) & Offline Archive (.html)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    subject = payload.get("subject") or {}
    core = payload.setdefault("core_analysis", {})
    if "dd_dossier" not in core:
        core["dd_dossier"] = build_dd_dossier_model(
            payload, dry_run=bool((payload.get("data_source") or {}).get("dry_run"))
        )
    safe_name = _safe_filename(str(subject.get("enterprise") or subject.get("match_raw") or "目标企业"))
    docx_path = out_dir / f"尽调风险备忘录与红旗报告_{safe_name}.docx"
    xlsx_path = out_dir / f"尽调核查清单与DDRL台账_{safe_name}.xlsx"
    archive_path = out_dir / f"尽调风险与证据核验档案_{safe_name}.html"
    archive_html = render_dd_archive_html(payload)
    archive_path.write_text(archive_html, encoding="utf-8")
    build_dd_docx(payload, docx_path, cockpit_html=archive_html)
    build_dd_workbook(payload, xlsx_path)
    deliverables = [
        {"kind": "docx", "title": "尽调风险备忘录（DD Risk Memo）", "path": str(docx_path)},
        {"kind": "xlsx", "title": "尽调核查清单与DDRL台账（5-Sheet Excel）", "path": str(xlsx_path)},
        {"kind": "archive_html", "title": "尽调风险与证据核验交互档案（HTML）", "path": str(archive_path)},
    ]
    payload["deliverables"] = deliverables
    return deliverables


def _emit(payload: Dict[str, Any], args: argparse.Namespace) -> None:
    """Write JSON + optional HTML + Markdown + deliverables output."""
    payload = prepare_draft(payload)

    if not getattr(args, "no_deliverables", False):
        deliv_dir = None
        if args.report_output:
            deliv_dir = pathlib.Path(args.report_output).expanduser().parent
        elif args.output:
            deliv_dir = pathlib.Path(args.output).expanduser().parent
        if deliv_dir is not None:
            generate_deliverables(payload, deliv_dir)

    if args.output:
        out = pathlib.Path(args.output).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json_dumps(payload, pretty=True), encoding="utf-8")
        print_json({"ok": True, "json": str(out), "dry_run": args.dry_run, "deliverables": payload.get("deliverables", [])})
    else:
        print_json(payload)
    if args.report_output:
        base = pathlib.Path(args.report_output).expanduser()
        base.parent.mkdir(parents=True, exist_ok=True)
        html_path = base.with_suffix(".html") if base.suffix.lower() not in (".html", ".htm") else base
        md_path = html_path.with_suffix(".md")
        pass  # V2: flagship HTML emitted by build_deliverables.py
        pass  # V2: IM brief emitted by build_deliverables.py
        pdf_path = None
        if args.pdf_output:
            pdf_path = pathlib.Path(args.pdf_output).expanduser()
            pdf_path.parent.mkdir(parents=True, exist_ok=True)
            html_to_pdf(render_html(payload), str(pdf_path))
        print_json({"ok": True, "html": str(html_path), "markdown": str(md_path), "pdf": str(pdf_path) if pdf_path else None, "dry_run": args.dry_run})


def main() -> None:
    parser = argparse.ArgumentParser(description="Compose a due-diligence report.")
    parser.add_argument("--enterprise", required=True, help="企业全称或关键词（关键词自动模糊补全）")
    parser.add_argument("--keyword-type", default="name", help="主体类型：name/nameId/regNumber/socialCreditCode")
    parser.add_argument("--max-pages", type=int, default=None,
                        help="每个分页明细接口最多请求的页数（正整数，默认 1 页）；每页均计费，先规划结论与数据维度再定预算")
    parser.add_argument("--dry-run", action="store_true", help="不调真实 MCP，读缓存报告做交叉分析")
    parser.add_argument("--probe-top", type=int, default=10, help="L4跨MCP深挖前N家子公司风险传导与上下游/标讯对手方关联（默认10）")
    parser.add_argument("--no-deep-probe", action="store_true", help="禁用L4子公司传导与标讯/渠道关联方穿透（仅做L3跨维悖论核验）")
    parser.add_argument("--no-direct-mcp", action="store_true", help="禁用多 MCP 直连，改用旧融合引擎聚合原子报告")
    parser.add_argument("--reports-dir", help="[旧模式] 读取已有原子报告 JSON 的目录")
    parser.add_argument("--skills-dir", help="[旧模式] 运行各原子 skill 生成报告")
    parser.add_argument("--output-dir", default="output", help="临时报告输出目录（旧模式）")
    parser.add_argument("--output", help="输出 JSON 路径")
    parser.add_argument("--report-output", help="同时输出 HTML + Markdown")
    parser.add_argument("--pdf-output", help="额外输出 PDF 报告（.pdf）；需要 Playwright + Chromium")
    parser.add_argument("--no-deliverables", action="store_true", help="跳过生成 Word 尽调备忘录、DDRL 台账 Excel 与交互档案 HTML")
    args = parser.parse_args()

    if args.max_pages is not None and (args.max_pages < 1):
        parser.error("--max-pages 必须为正整数（默认 1）")

    # Default: direct multi-MCP mode (unless legacy flags explicitly request old engine)
    use_direct = not (args.no_direct_mcp or args.reports_dir or args.skills_dir)
    if use_direct:
        print(f"模式: 直连多 MCP 交叉分析（{'dry-run 缓存' if args.dry_run else '真实查询'}）", file=sys.stderr)
        from compose_direct import build_direct_payload
        payload = build_direct_payload(
            args.enterprise,
            args.keyword_type,
            dry_run=args.dry_run,
            skills_root=str(SKILLS_ROOT),
            max_pages=args.max_pages,
            deep_probe=not args.no_deep_probe,
            probe_top=max(0, args.probe_top),
        )
        _emit(payload, args)
        return

    # Legacy: fusion_engine aggregation
    print("模式: 旧融合引擎（聚合原子报告）", file=sys.stderr)
    from fusion_engine import DIMENSION_MATRIX, build_fusion_payload, load_existing_report, run_atomic_skill

    all_atomic = sorted(set(s for d in DIMENSION_MATRIX for s in d["skills"]))

    def collect_local(reports_dir: str) -> Dict[str, Dict[str, Any]]:
        reports: Dict[str, Dict[str, Any]] = {}
        for skill in all_atomic:
            r = load_existing_report(skill, reports_dir)
            if r:
                reports[skill] = r
        return reports

    def collect_fresh(skills_dir: str, output_dir: str) -> Dict[str, Dict[str, Any]]:
        reports: Dict[str, Dict[str, Any]] = {}
        pathlib.Path(output_dir).mkdir(parents=True, exist_ok=True)
        for skill in all_atomic:
            r = run_atomic_skill(skill, args.enterprise, skills_dir, output_dir=output_dir, dry_run=args.dry_run)
            if r:
                reports[skill] = r
        return reports

    if not args.reports_dir and not args.skills_dir:
        default_reports = SKILLS_ROOT / "reports_探迹"
        if default_reports.exists():
            args.reports_dir = str(default_reports)
        else:
            args.skills_dir = str(SKILLS_ROOT)

    if args.reports_dir:
        reports = collect_local(args.reports_dir)
        source_mode = "existing_reports"
    else:
        reports = collect_fresh(args.skills_dir, args.output_dir)
        source_mode = "local_atomic"

    if not reports:
        print("错误: 未获取到任何原子报告数据", file=sys.stderr)
        raise SystemExit(1)

    print(f"已聚合 {len(reports)}/{len(all_atomic)} 个原子报告 (场景: due_diligence)", file=sys.stderr)
    payload = build_fusion_payload(args.enterprise, reports, source_mode=source_mode, scenario="due_diligence")
    _emit(payload, args)


if __name__ == "__main__":
    try:
        main()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
