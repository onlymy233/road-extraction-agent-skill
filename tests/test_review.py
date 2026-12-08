import json
from pathlib import Path

from conftest import write_lines, write_test_geotiff
from road_agent.audit import AuditLog
from road_agent.review import apply_review, build_review_batch


def test_build_and_apply_review_batch(tmp_path):
    image = tmp_path / "map.tif"
    lines = tmp_path / "lines.geojson"
    write_test_geotiff(image)
    write_lines(lines, [[[113.6010, 34.7550], [113.6090, 34.7550]]])
    out = tmp_path / "review"
    audit = AuditLog(tmp_path / "audit.jsonl")
    candidates = build_review_batch(image, lines, out, crop_size=128, batch_size=1, audit_log=audit)
    assert len(candidates) == 1
    assert (out / "crops" / "line_000_original.png").exists()
    assert (out / "contact_sheets" / "batch_001.png").exists()
    assert (out / "review_batch.jsonl").exists()

    decisions = tmp_path / "decisions.jsonl"
    decisions.write_text(
        json.dumps(
            {
                "candidate_id": "cand_line_000",
                "label": "walkway",
                "action": "keep",
                "confidence": 0.93,
                "reason": "Continuous internal path beside buildings.",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    reviewed = apply_review(lines, decisions, tmp_path / "reviewed.geojson", audit_log=audit, approved_by="agent")
    assert len(reviewed) == 1
    assert reviewed[0].props["review_label"] == "walkway"
    assert audit.verify()["valid"] is True
