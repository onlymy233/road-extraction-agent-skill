import json

from road_agent.audit import AuditLog


def test_audit_hash_chain_and_decision_helpers(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path, run_id="run_test")
    log.parameter_change(
        parameter="white_min",
        old_value=253,
        new_value=250,
        reason="Coverage too low",
        confidence=0.82,
        approved_by="human",
        applied=True,
    )
    log.gap_decision(
        candidate_id="repair_0001",
        decision="bridge_gap",
        reason="Direction and pixel evidence passed",
        geometry_before={"wkt": "before"},
        geometry_after={"wkt": "after"},
        parameters={"distance_m": 12.0, "angle_deg": 18.0},
        confidence=0.86,
        approved_by="human",
    )
    result = log.verify()
    assert result["valid"] is True
    assert result["events"] == 2

    lines = path.read_text(encoding="utf-8").splitlines()
    event = json.loads(lines[0])
    event["parameters"]["parameter"] = "tampered"
    lines[0] = json.dumps(event, ensure_ascii=False)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert AuditLog(path).verify()["valid"] is False
