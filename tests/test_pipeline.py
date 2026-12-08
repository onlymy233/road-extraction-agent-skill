from pathlib import Path

from conftest import write_lines, write_test_geotiff
from road_agent.audit import AuditLog
from road_agent.pipeline import AgentPipeline


def test_pipeline_runs_and_writes_audit(tmp_path):
    image = tmp_path / "map.tif"
    lines = tmp_path / "lines.geojson"
    write_test_geotiff(image)
    write_lines(lines, [[[113.6010, 34.7550], [113.6090, 34.7550]]])
    output = tmp_path / "run"
    result = AgentPipeline(
        {
            "image": str(image),
            "lines": str(lines),
            "output_dir": str(output),
            "crop_size": 128,
            "batch_size": 1,
        }
    ).run()
    assert result["style"] in {"amap_roadnet", "amap_standard", "light_vector"}
    assert (output / "run_summary.json").exists()
    assert (output / "review" / "contact_sheets" / "batch_001.png").exists()
    assert (output / "diagnostics" / "repair_plan.json").exists()
    assert AuditLog(output / "audit.jsonl").verify()["valid"] is True
