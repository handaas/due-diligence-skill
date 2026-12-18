#!/usr/bin/env python3
"""V2 Step 1 — Collect, clean & model due-diligence data into clean data.json.

Unified V2 CLI entrypoint for `due-diligence-skill` (works from any host workspace CWD).
Supports two analytical modes:
  - Standard (`--enterprise "<企业全称>"`) : Single-target DD with Current-12m vs Historical Dual-Track Risk,
    Score-Reality Deviation detection & Capital-Prioritized Subsidiary Contagion.
  - M&A Multi-Target Compare (`--compare "企业A,企业B"` or `--mode ma_compare --enterprise "企业A,企业B"`) :
    Side-by-side equity/controller clarity, financing & rankings, patent/R&D moat, recruitment & bidding vitality,
    Dual-Track Risk & Red/Yellow/Green Deal-Breaker Gating, and tailored per-target DDRL/CP checklists.

Optionally invokes `build_deliverables.py` when `--build` is passed (plus `--pdf` for A4 PDF).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys
from typing import List


def _split_compare_names(raw: str) -> List[str]:
    return [p.strip() for p in re.split(r"[,，;；、\n]+", str(raw or "")) if p.strip()]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="V3 Step 1: Collect, clean & model due-diligence data into data.json.",
        add_help=True,
    )
    parser.add_argument("--report-focus", choices=["transaction", "debt"], default="transaction",
                        help="单标的 Word 版式按交易尽调或债务与履约核验选用，不改变查询范围")
    parser.add_argument("--enterprise", help="目标企业全称（standard 模式；或 ma_compare 模式下以逗号分隔多家标的）")
    parser.add_argument("--mode", choices=["standard", "ma_compare"], default="standard", help="分析模式：standard（单主体尽调）/ ma_compare（投并购多标的对比尽调）")
    parser.add_argument("--compare", help="投并购多标的对比清单，以逗号分隔（自动启用 ma_compare 模式）")
    parser.add_argument("--max-pages", type=int, default=None, help="每项明细的严格页数上限，省略时按 5 页基础预算和可取全范围采集")
    parser.add_argument("--probe-top", type=int, default=None, help="核心子公司按注册资本优先穿透数量上限（默认单主体 10 / 对比 6）")
    parser.add_argument("--dry-run", action="store_true", help="离线样例演练模式（不调用外部接口）")
    parser.add_argument("--output", help="Output data.json path")
    parser.add_argument("--output-dir", help="Output directory (writes data.json inside)")
    parser.add_argument("--build", action="store_true", help="Compile V3 Word (.docx) + data.json deliverables immediately after collection")
    parser.add_argument("--pdf", action="store_true", help="Compatibility flag. V3 deliverables exclude standalone PDF.")
    args, passthrough = parser.parse_known_args()
    if args.max_pages is not None and args.max_pages < 1:
        parser.error("--max-pages 必须为正整数")

    script_dir = pathlib.Path(__file__).resolve().parent
    if str(script_dir) not in sys.path:
        sys.path.insert(0, str(script_dir))

    out_path = None
    if args.output:
        out_path = pathlib.Path(args.output).expanduser().resolve()
    elif args.output_dir:
        out_path = pathlib.Path(args.output_dir).expanduser().resolve() / "data.json"

    is_compare = bool(args.compare and str(args.compare).strip()) or args.mode == "ma_compare"
    if is_compare:
        from common import json_dumps
        from dd_scenarios import collect_ma_compare_scenario

        raw_targets = args.compare or args.enterprise or ""
        peers = _split_compare_names(raw_targets)
        if len(peers) < 2:
            parser.error("多标的对比尽调模式（--compare / --mode ma_compare）需提供至少 2 家企业，以逗号分隔")
        data = collect_ma_compare_scenario(
            peers,
            max_pages=args.max_pages,
            probe_top=max(0, args.probe_top if args.probe_top is not None else 6),
            dry_run=args.dry_run,
        )
        data["schema_version"] = "v2"
        if isinstance(data.get("data_source"), dict):
            data["data_source"].pop("semantic_review", None)
        from report_evidence import enrich_report
        enrich_report(data, "due-diligence")
        if out_path is None:
            print(json_dumps(data, pretty=True))
            return
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json_dumps(data, pretty=True) + "\n", encoding="utf-8")
    else:
        if not args.enterprise:
            parser.error("必须提供 --enterprise（或使用 --compare \"企业A,企业B\"）")
        collector = script_dir / "compose_fusion_report.py"
        cmd: List[str] = [sys.executable, str(collector), "--enterprise", args.enterprise, *passthrough]
        cmd.extend(["--report-focus", args.report_focus])
        if args.max_pages is not None:
            cmd.extend(["--max-pages", str(args.max_pages)])
        if args.probe_top is not None:
            cmd.extend(["--probe-top", str(args.probe_top)])
        if args.dry_run:
            cmd.append("--dry-run")
        if out_path is not None:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            cmd.extend(["--output", str(out_path)])
        if "--no-deliverables" not in passthrough:
            cmd.append("--no-deliverables")

        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            sys.stderr.write(proc.stderr or proc.stdout)
            sys.exit(proc.returncode)

        if out_path is None:
            try:
                data = json.loads(proc.stdout)
            except json.JSONDecodeError:
                data = None
            if not isinstance(data, dict) or not isinstance(data.get("data_source"), dict):
                sys.stdout.write(proc.stdout)
                return
        else:
            data = json.loads(out_path.read_text(encoding="utf-8"))
        data["schema_version"] = "v2"
        if isinstance(data.get("data_source"), dict):
            data["data_source"].pop("semantic_review", None)
        from report_evidence import enrich_report
        enrich_report(data, "due-diligence")
        if out_path is None:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return
        out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    sys.path.insert(0, str(script_dir)) if str(script_dir) not in sys.path else None

    from no_data_guard import abort_if_no_data as _abort_if_no_data

    _abort_if_no_data(data, domain_slug="due-diligence-skill", domain_label="投资与合规尽职调查", is_dry_run=(bool(getattr(args, 'dry_run', False)) or '--dry-run' in passthrough), cleanup_paths=[out_path] if out_path is not None else ())

    result = {
        "ok": True,
        "scenario_mode": (data.get("data_source") or {}).get("scenario_mode", "standard"),
        "data_json": str(out_path),
        "subject": (data.get("subject") or {}).get("enterprise") or (data.get("subject") or {}).get("keywords") or (data.get("subject") or {}).get("matchKeyword"),
        "quality_report": (data.get("data_source") or {}).get("quality_report"),
    }
    if args.build:
        from build_deliverables import compile_deliverables
        built = compile_deliverables(data, out_path.parent, emit_pdf=args.pdf)
        result["deliverables"] = built["deliverables"]
        result["verify_gate"] = built["verify_gate"]
        if not built["ok"]:
            print(json.dumps(result, ensure_ascii=False, indent=2))
            sys.exit(1)

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
