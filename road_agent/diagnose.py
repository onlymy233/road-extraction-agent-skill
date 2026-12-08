from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw
from rasterio.features import rasterize
from scipy import ndimage as ndi
from shapely.geometry import LineString, Point, mapping

from .audit import AuditLog
from .geo import LocalMetric, RoadLine, angle_between, connected_components, endpoints, load_lines, write_lines
from .style import MapStyleResult, read_image, recognize_style


def _road_mask(bundle, style: MapStyleResult) -> np.ndarray:
    rgb = bundle.rgb.astype(np.int16)
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    saturation = rgb.max(axis=2) - rgb.min(axis=2)
    params = style.recommended_parameters
    if style.style in {"satellite", "dark_vector", "unknown"}:
        return (rgb.min(axis=2) >= 235) & (saturation <= 24)
    white_min = int(params.get("white_min", 245))
    max_diff = int(params.get("white_max_channel_diff", 10))
    white = (rgb.min(axis=2) >= white_min) & (saturation <= max_diff)
    if style.style == "amap_roadnet":
        yellow = (
            (r >= params.get("yellow_r_min", 235))
            & (g >= params.get("yellow_g_min", 175))
            & (b <= params.get("yellow_b_max", 205))
            & ((r - b) >= params.get("yellow_rb_min", 45))
            & ((g - b) >= params.get("yellow_gb_min", 35))
        )
        white |= yellow
    return white


def _world_to_pixel(x: float, y: float, transform) -> tuple[float, float]:
    a, b, c, d, e, f = transform.a, transform.b, transform.c, transform.d, transform.e, transform.f
    det = a * e - b * d
    return ((e * (x - c) - d * (y - f)) / det, (-b * (x - c) + a * (y - f)) / det)


def _gap_evidence(p: tuple[float, float], q: tuple[float, float], metric: LocalMetric, bundle, road_mask: np.ndarray) -> float:
    distance = math.hypot(q[0] - p[0], q[1] - p[1])
    samples = max(2, int(distance / 2.0))
    hits = 0
    for i in range(1, samples):
        t = i / samples
        mx = p[0] + (q[0] - p[0]) * t
        my = p[1] + (q[1] - p[1]) * t
        lon, lat = metric.to_wgs84(mx, my)
        px, py = _world_to_pixel(lon, lat, bundle.transform)
        xi, yi = int(round(px)), int(round(py))
        if 0 <= yi < bundle.rgb.shape[0] and 0 <= xi < bundle.rgb.shape[1] and road_mask[yi, xi]:
            hits += 1
    return hits / max(1, samples - 1)


def _save_issue_crop(
    bundle,
    road_lines: list[RoadLine],
    metric: LocalMetric,
    cluster_id: str,
    output_path: Path,
    size: int = 320,
) -> None:
    pixel_points: list[tuple[float, float]] = []
    for line in road_lines:
        for lon, lat in line.geom.coords:
            pixel_points.append(_world_to_pixel(lon, lat, bundle.transform))
    xs = [p[0] for p in pixel_points]
    ys = [p[1] for p in pixel_points]
    span = max(max(xs) - min(xs), max(ys) - min(ys), size)
    cx, cy = (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
    left = int(max(0, cx - span / 2.0))
    top = int(max(0, cy - span / 2.0))
    right = int(min(bundle.rgb.shape[1], cx + span / 2.0))
    bottom = int(min(bundle.rgb.shape[0], cy + span / 2.0))
    crop = bundle.rgb[top:bottom, left:right]
    image = Image.fromarray(crop.astype(np.uint8))
    draw = ImageDraw.Draw(image)
    for line in road_lines:
        pts = [(_world_to_pixel(lon, lat, bundle.transform)[0] - left, _world_to_pixel(lon, lat, bundle.transform)[1] - top) for lon, lat in line.geom.coords]
        if len(pts) >= 2:
            draw.line(pts, fill=(255, 0, 220), width=3)
    draw.rectangle((0, 0, image.width, 24), fill=(0, 0, 0))
    draw.text((4, 4), cluster_id, fill=(255, 255, 255))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path)


def run_diagnostics(
    image_path: str | Path,
    lines_path: str | Path,
    output_dir: str | Path,
    *,
    style: MapStyleResult | None = None,
    audit_log: AuditLog | None = None,
) -> dict[str, Any]:
    bundle = read_image(image_path)
    if bundle.transform is None:
        raise ValueError("Diagnostics require a georeferenced GeoTIFF.")
    lines = load_lines(lines_path)
    if not lines:
        raise ValueError("No line features found.")
    metric = LocalMetric.from_lines(lines)
    metric_geoms = [metric.line_to_metric(line.geom) for line in lines]
    style = style or recognize_style(image_path)
    road_mask = _road_mask(bundle, style)

    line_mask = rasterize(
        [(mapping(line.geom), 1) for line in lines],
        out_shape=(bundle.rgb.shape[0], bundle.rgb.shape[1]),
        transform=bundle.transform,
        fill=0,
        dtype="uint8",
    )
    transform = bundle.transform
    metres_per_pixel = math.hypot(
        transform.a * 111320.0 * math.cos(math.radians(metric.origin_lat)),
        transform.e * 110540.0,
    )
    distance_to_line_px = ndi.distance_transform_edt(~line_mask.astype(bool))
    coverage_tolerance_m = 3.0
    covered_road = road_mask & (distance_to_line_px * metres_per_pixel <= coverage_tolerance_m)
    road_pixels = int(road_mask.sum())
    coverage = float(covered_road.sum() / road_pixels) if road_pixels else None

    tree_geoms = metric_geoms
    from shapely.strtree import STRtree

    tree = STRtree(tree_geoms)
    endpoint_records = []
    dangling = []
    for i, geom in enumerate(metric_geoms):
        coords = list(geom.coords)
        for end_index, point in ((0, coords[0]), (-1, coords[-1])):
            connected = False
            for j in tree.query(Point(point).buffer(1.5), predicate="intersects"):
                if int(j) != i:
                    connected = True
                    break
            prev = coords[1] if end_index == 0 else coords[-2]
            direction = (point[0] - prev[0], point[1] - prev[1])
            record = {"line_id": lines[i].id, "line_index": i, "endpoint": "start" if end_index == 0 else "end", "point": point, "direction": direction, "connected": connected}
            endpoint_records.append(record)
            if not connected:
                dangling.append(record)

    components = connected_components(metric_geoms, 1.5)
    isolated_indices = [component[0] for component in components if len(component) == 1]
    isolated_lines = [lines[i] for i in isolated_indices]

    clusters: dict[tuple[int, int], list[int]] = {}
    for i in isolated_indices:
        c = metric_geoms[i].centroid
        key = (int(c.x // 50), int(c.y // 50))
        clusters.setdefault(key, []).append(i)
    issue_crops = []
    out = Path(output_dir)
    for cluster_no, indices in enumerate(clusters.values(), start=1):
        cluster_id = f"issue_{cluster_no:03d}"
        crop_path = out / "issue_crops" / f"{cluster_id}.png"
        _save_issue_crop(bundle, [lines[i] for i in indices], metric, cluster_id, crop_path)
        issue_crops.append({"cluster_id": cluster_id, "line_ids": [lines[i].id for i in indices], "crop": str(crop_path)})

    repairs: list[dict[str, Any]] = []
    for record in dangling:
        p = record["point"]
        best = None
        for other in endpoint_records:
            if other["line_index"] == record["line_index"]:
                continue
            q = other["point"]
            distance = math.hypot(q[0] - p[0], q[1] - p[1])
            if not 0.5 < distance <= 40.0:
                continue
            vector = (q[0] - p[0], q[1] - p[1])
            angle = angle_between(record["direction"], vector)
            if angle > 40.0:
                continue
            gap_ratio = _gap_evidence(p, q, metric, bundle, road_mask)
            if best is None or distance < best["distance_m"]:
                best = {
                    "target_line_id": lines[other["line_index"]].id,
                    "target_endpoint": other["endpoint"],
                    "target_lonlat": list(metric.to_wgs84(q[0], q[1])),
                    "distance_m": round(distance, 2),
                    "angle_deg": round(angle, 2),
                    "gap_evidence_ratio": round(gap_ratio, 3),
                }
        if best is None:
            action = "manual_review"
            reason = "No endpoint candidate satisfies distance and direction constraints."
        elif best["distance_m"] <= 7.0:
            action = "snap_endpoint"
            reason = "Endpoint is close enough to snap to an existing line."
        elif best["distance_m"] <= 20.0 and best["angle_deg"] <= 28.0 and best["gap_evidence_ratio"] >= 0.70:
            action = "bridge_gap"
            reason = "Gap satisfies distance, direction, and road-pixel evidence constraints."
        else:
            action = "manual_review"
            reason = "Candidate exists but fails one or more bridge constraints; visual review required."
        repairs.append(
            {
                "repair_id": f"repair_{len(repairs) + 1:04d}",
                "action": action,
                "line_id": record["line_id"],
                "endpoint": record["endpoint"],
                "reason": reason,
                "confidence": 0.9 if action == "snap_endpoint" else 0.78 if action == "bridge_gap" else 0.35,
                "requires_human": action == "manual_review" or action == "bridge_gap",
                "candidate": best,
            }
        )

    for i in isolated_indices:
        if metric_geoms[i].length < 15.0:
            repairs.append(
                {
                    "repair_id": f"repair_{len(repairs) + 1:04d}",
                    "action": "drop_isolated_short",
                    "line_id": lines[i].id,
                    "endpoint": None,
                    "reason": "Isolated line shorter than 15 m; likely extraction fragment.",
                    "confidence": 0.72,
                    "requires_human": True,
                    "candidate": None,
                }
            )

    parameter_suggestions = []
    if coverage is not None and coverage < 0.75:
        parameter_suggestions.append({"parameter": "white_min", "suggestion": "lower by 3-5", "reason": "Low road-pixel coverage may indicate an overly strict white threshold."})
    if len(dangling) > max(10, len(lines) * 0.15):
        parameter_suggestions.append({"parameter": "snap_distance_m", "suggestion": "evaluate 7 -> 10", "reason": "High dangling-endpoint ratio may indicate small gaps or a projection issue."})
    if len(components) > max(5, len(lines) * 0.1):
        parameter_suggestions.append({"parameter": "closing_kernel", "suggestion": "evaluate 9 -> 11", "reason": "Many components may indicate fragmented road masks."})

    diagnostics = {
        "style": style.to_dict(),
        "metrics": {
            "line_count": len(lines),
            "road_pixel_count": road_pixels,
            "coverage_tolerance_m": coverage_tolerance_m,
            "surface_coverage_pct": round(coverage * 100.0, 2) if coverage is not None else None,
            "endpoint_total": len(endpoint_records),
            "endpoint_connected": len(endpoint_records) - len(dangling),
            "endpoint_connect_pct": round((len(endpoint_records) - len(dangling)) / max(1, len(endpoint_records)) * 100.0, 2),
            "components": len(components),
            "isolated_lines": len(isolated_lines),
            "dangling_endpoints": len(dangling),
        },
        "isolated_line_ids": [line.id for line in isolated_lines],
        "issue_clusters": issue_crops,
        "parameter_suggestions": parameter_suggestions,
    }
    plan = {"run_id": audit_log.run_id if audit_log else None, "repairs": repairs}
    out.mkdir(parents=True, exist_ok=True)
    (out / "diagnostics.json").write_text(json.dumps(diagnostics, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "repair_plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    if audit_log:
        audit_log.record("diagnostic_generated", entity_type="run", entity_id=audit_log.run_id, after=diagnostics)
        for repair in repairs:
            audit_log.record(
                "repair_proposed",
                entity_type="repair",
                entity_id=repair["repair_id"],
                action=repair["action"],
                after=repair,
                evidence={"reason": repair["reason"]},
                confidence=repair["confidence"],
                requires_human=repair["requires_human"],
            )
        for suggestion in parameter_suggestions:
            audit_log.parameter_change(
                parameter=suggestion["parameter"],
                old_value=None,
                new_value=suggestion["suggestion"],
                reason=suggestion["reason"],
                evidence={"source": "diagnostics"},
                confidence=0.6,
            )
    return diagnostics


def apply_repairs(
    lines_path: str | Path,
    plan_path: str | Path,
    output_path: str | Path,
    *,
    approved_repair_ids: set[str],
    approved_by: str,
    audit_log: AuditLog | None = None,
) -> list[RoadLine]:
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    repairs = {item["repair_id"]: item for item in plan.get("repairs", [])}
    missing = approved_repair_ids - set(repairs)
    if missing:
        raise ValueError(f"Unknown repair ids: {sorted(missing)}")
    lines = load_lines(lines_path)
    by_id = {line.id: line for line in lines}
    removed: set[str] = set()

    for repair_id in sorted(approved_repair_ids):
        repair = repairs[repair_id]
        line = by_id[repair["line_id"]]
        before = {"geometry": line.geom.__geo_interface__, "properties": dict(line.props)}
        action = repair["action"]
        if action == "drop_isolated_short":
            removed.add(line.id)
            after = None
        elif action in {"snap_endpoint", "bridge_gap"}:
            candidate = repair.get("candidate")
            if not candidate:
                raise ValueError(f"Repair {repair_id} has no target candidate")
            target = tuple(candidate["target_lonlat"])
            coords = list(line.geom.coords)
            if repair["endpoint"] == "start":
                if action == "snap_endpoint":
                    coords[0] = target
                else:
                    coords.insert(0, target)
            else:
                if action == "snap_endpoint":
                    coords[-1] = target
                else:
                    coords.append(target)
            line.geom = LineString(coords)
            after = {"geometry": line.geom.__geo_interface__, "properties": dict(line.props)}
        else:
            raise ValueError(f"Repair action {action} cannot be auto-applied")

        if audit_log:
            audit_log.record(
                "repair_approved",
                entity_type="repair",
                entity_id=repair_id,
                action="approve",
                before=repair,
                approved_by=approved_by,
            )
            if action in {"snap_endpoint", "bridge_gap"}:
                audit_log.gap_decision(
                    candidate_id=repair_id,
                    decision=action,
                    reason=repair["reason"],
                    geometry_before=before,
                    geometry_after=after,
                    parameters=repair.get("candidate"),
                    evidence={"repair": repair},
                    confidence=repair.get("confidence"),
                    approved_by=approved_by,
                )
            audit_log.record(
                "repair_applied",
                entity_type="road_line",
                entity_id=line.id,
                action=action,
                before=before,
                after=after,
                parameters={"repair_id": repair_id},
                approved_by=approved_by,
            )

    output = [line for line in lines if line.id not in removed]
    write_lines(output_path, output)
    return output
