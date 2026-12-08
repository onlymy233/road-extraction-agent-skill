import json
from pathlib import Path

from conftest import write_lines, write_test_geotiff
from road_agent.audit import AuditLog
from road_agent.diagnose import apply_repairs, run_diagnostics


def test_diagnose_and_apply_snap_repair(tmp_path):
    image = tmp_path / "map.tif"
    lines = tmp_path / "lines.geojson"
    write_test_geotiff(image)
    # Two collinear lines with a small gap near the image centre.
    write_lines(
        lines,
        [
            [[113.6010, 34.7550], [113.60497, 34.7550]],
            [[113.60503, 34.7550], [113.6090, 34.7550]],
        ],
    )
    audit = AuditLog(tmp_path / "audit.jsonl")
    out = tmp_path / "diagnostics"
    diagnostics = run_diagnostics(image, lines, out, audit_log=audit)
    assert diagnostics["metrics"]["line_count"] == 2
    assert diagnostics["metrics"]["dangling_endpoints"] >= 2
    plan = json.loads((out / "repair_plan.json").read_text(encoding="utf-8"))
    snap = next(item for item in plan["repairs"] if item["action"] == "snap_endpoint")
    repaired = apply_repairs(
        lines,
        out / "repair_plan.json",
        tmp_path / "repaired.geojson",
        approved_repair_ids={snap["repair_id"]},
        approved_by="human",
        audit_log=audit,
    )
    assert len(repaired) == 2
    assert audit.verify()["valid"] is True
    event_types = [json.loads(line)["event_type"] for line in (tmp_path / "audit.jsonl").read_text(encoding="utf-8").splitlines()]
    assert "gap_connection_decided" in event_types
