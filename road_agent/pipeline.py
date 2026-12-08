from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .audit import AuditLog
from .diagnose import apply_repairs, run_diagnostics
from .review import apply_review, build_review_batch
from .style import recognize_style, save_style_result


class AgentPipeline:
    """Orchestrates deterministic tools and records every agent-facing decision."""

    def __init__(self, config: dict[str, Any]):
        self.config = config
        self.output_dir = Path(config["output_dir"])
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.audit = AuditLog(self.output_dir / "audit.jsonl", agent=config.get("agent_name", "road-extraction-agent"))

    def run(self) -> dict[str, Any]:
        image = self.config["image"]
        lines = self.config["lines"]
        self.audit.record("run_started", entity_type="run", entity_id=self.audit.run_id, after=self.config)

        style = recognize_style(image)
        save_style_result(style, self.output_dir / "style.json")
        self.audit.record(
            "style_detected",
            entity_type="map_style",
            entity_id=style.style,
            after=style.to_dict(),
            confidence=style.confidence,
            evidence={"warnings": style.warnings},
        )

        for parameter, value in style.recommended_parameters.items():
            self.audit.parameter_change(
                parameter=parameter,
                old_value=None,
                new_value=value,
                reason=f"Recommended by map-style detector for {style.style}.",
                evidence={"style": style.style, "style_confidence": style.confidence},
                confidence=style.confidence,
                approved_by=self.config.get("parameters_approved_by"),
                applied=self.config.get("parameters_approved_by") is not None,
            )

        review_dir = self.output_dir / "review"
        build_review_batch(
            image,
            lines,
            review_dir,
            crop_size=int(self.config.get("crop_size", 256)),
            batch_size=int(self.config.get("batch_size", 12)),
            audit_log=self.audit,
        )

        reviewed_lines = lines
        decisions_path = self.config.get("review_decisions")
        if decisions_path:
            reviewed_lines = str(self.output_dir / "reviewed_lines.geojson")
            apply_review(
                lines,
                decisions_path,
                reviewed_lines,
                audit_log=self.audit,
                approved_by=self.config.get("review_approved_by"),
            )

        diagnostics = run_diagnostics(image, reviewed_lines, self.output_dir / "diagnostics", style=style, audit_log=self.audit)

        approved = set(self.config.get("approved_repair_ids", []))
        repaired_lines = reviewed_lines
        if approved:
            repaired_lines = str(self.output_dir / "repaired_lines.geojson")
            apply_repairs(
                reviewed_lines,
                self.output_dir / "diagnostics" / "repair_plan.json",
                repaired_lines,
                approved_repair_ids=approved,
                approved_by=self.config.get("repairs_approved_by", "human"),
                audit_log=self.audit,
            )

        result = {
            "run_id": self.audit.run_id,
            "style": style.style,
            "style_confidence": style.confidence,
            "review_dir": str(review_dir),
            "reviewed_lines": reviewed_lines,
            "repaired_lines": repaired_lines,
            "diagnostics": diagnostics,
            "audit": str(self.output_dir / "audit.jsonl"),
        }
        (self.output_dir / "run_summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        self.audit.record("run_completed", entity_type="run", entity_id=self.audit.run_id, after=result)
        return result
