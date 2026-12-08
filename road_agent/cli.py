from __future__ import annotations

import argparse
import json
from pathlib import Path

from .audit import AuditLog
from .diagnose import apply_repairs, run_diagnostics
from .pipeline import AgentPipeline
from .review import apply_review, build_review_batch
from .style import recognize_style, save_style_result


def _audit(args) -> AuditLog | None:
    return AuditLog(args.audit) if getattr(args, "audit", None) else None


def main() -> None:
    parser = argparse.ArgumentParser(prog="road-agent", description="Agent workflow utilities for road extraction review and repair.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_style = sub.add_parser("style", help="Recognize map style and recommend parameters.")
    p_style.add_argument("--image", required=True)
    p_style.add_argument("--output", required=True)

    p_review = sub.add_parser("review-build", help="Create candidate crops and contact sheets.")
    p_review.add_argument("--image", required=True)
    p_review.add_argument("--lines", required=True)
    p_review.add_argument("--output-dir", required=True)
    p_review.add_argument("--crop-size", type=int, default=256)
    p_review.add_argument("--batch-size", type=int, default=12)
    p_review.add_argument("--candidate-id", action="append", default=[])
    p_review.add_argument("--audit")

    p_apply = sub.add_parser("review-apply", help="Apply agent semantic review decisions.")
    p_apply.add_argument("--lines", required=True)
    p_apply.add_argument("--decisions", required=True)
    p_apply.add_argument("--output", required=True)
    p_apply.add_argument("--audit")
    p_apply.add_argument("--approved-by", default="agent")

    p_diag = sub.add_parser("diagnose", help="Diagnose road network and propose repairs.")
    p_diag.add_argument("--image", required=True)
    p_diag.add_argument("--lines", required=True)
    p_diag.add_argument("--output-dir", required=True)
    p_diag.add_argument("--audit")

    p_repair = sub.add_parser("repair-apply", help="Apply explicitly approved repairs.")
    p_repair.add_argument("--lines", required=True)
    p_repair.add_argument("--plan", required=True)
    p_repair.add_argument("--output", required=True)
    p_repair.add_argument("--approve", action="append", required=True)
    p_repair.add_argument("--approved-by", default="human")
    p_repair.add_argument("--audit")

    p_verify = sub.add_parser("audit-verify", help="Verify audit hash chain.")
    p_verify.add_argument("--audit", required=True)

    p_run = sub.add_parser("run", help="Run the staged agent pipeline from a JSON config.")
    p_run.add_argument("--config", required=True)

    args = parser.parse_args()
    if args.command == "style":
        result = recognize_style(args.image)
        save_style_result(result, args.output)
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    elif args.command == "review-build":
        candidates = build_review_batch(
            args.image,
            args.lines,
            args.output_dir,
            crop_size=args.crop_size,
            batch_size=args.batch_size,
            candidate_ids=args.candidate_id or None,
            audit_log=_audit(args),
        )
        print(json.dumps({"candidates": len(candidates), "output_dir": args.output_dir}, ensure_ascii=False))
    elif args.command == "review-apply":
        lines = apply_review(args.lines, args.decisions, args.output, audit_log=_audit(args), approved_by=args.approved_by)
        print(json.dumps({"lines": len(lines), "output": args.output}, ensure_ascii=False))
    elif args.command == "diagnose":
        result = run_diagnostics(args.image, args.lines, args.output_dir, audit_log=_audit(args))
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.command == "repair-apply":
        lines = apply_repairs(
            args.lines,
            args.plan,
            args.output,
            approved_repair_ids=set(args.approve),
            approved_by=args.approved_by,
            audit_log=_audit(args),
        )
        print(json.dumps({"lines": len(lines), "output": args.output}, ensure_ascii=False))
    elif args.command == "audit-verify":
        print(json.dumps(AuditLog(args.audit).verify(), ensure_ascii=False, indent=2))
    elif args.command == "run":
        config = json.loads(Path(args.config).read_text(encoding="utf-8"))
        print(json.dumps(AgentPipeline(config).run(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
