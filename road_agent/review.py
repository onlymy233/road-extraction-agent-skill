from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .audit import AuditLog
from .geo import LocalMetric, RoadLine, load_lines, write_lines
from .style import read_image


@dataclass
class ReviewCandidate:
    candidate_id: str
    line_id: str
    crop_path: str
    overlay_path: str
    bbox_px: list[int]
    length_m: float
    width_m: float | None
    current_label: str | None
    properties: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _font(size: int = 14):
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size)
    except Exception:
        return ImageFont.load_default()


def _pixel_coords(geom, transform) -> list[tuple[float, float]]:
    # rasterio transform maps pixel -> world; invert its affine coefficients.
    a, b, c, d, e, f = transform.a, transform.b, transform.c, transform.d, transform.e, transform.f
    det = a * e - b * d
    coords = []
    for x, y in geom.coords:
        px = (e * (x - c) - d * (y - f)) / det
        py = (-b * (x - c) + a * (y - f)) / det
        coords.append((px, py))
    return coords


def _expand_bbox(points: list[tuple[float, float]], width: int, height: int, crop_size: int) -> list[int]:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span = max(max_x - min_x, max_y - min_y, crop_size)
    cx, cy = (min_x + max_x) / 2.0, (min_y + max_y) / 2.0
    left = int(max(0, math.floor(cx - span / 2.0)))
    top = int(max(0, math.floor(cy - span / 2.0)))
    right = int(min(width, math.ceil(cx + span / 2.0)))
    bottom = int(min(height, math.ceil(cy + span / 2.0)))
    if right - left < crop_size:
        right = min(width, left + crop_size)
        left = max(0, right - crop_size)
    if bottom - top < crop_size:
        bottom = min(height, top + crop_size)
        top = max(0, bottom - crop_size)
    return [left, top, right, bottom]


def _save_overlay(crop: np.ndarray, points: list[tuple[float, float]], bbox: list[int], label: str, path: Path) -> None:
    image = Image.fromarray(crop.astype(np.uint8))
    draw = ImageDraw.Draw(image)
    left, top, _, _ = bbox
    local = [(x - left, y - top) for x, y in points]
    if len(local) >= 2:
        draw.line(local, fill=(255, 0, 220), width=3)
    for x, y in (local[0], local[-1]):
        draw.ellipse((x - 4, y - 4, x + 4, y + 4), fill=(255, 255, 0), outline=(0, 0, 0))
    draw.rectangle((0, 0, image.width, 24), fill=(0, 0, 0))
    draw.text((4, 4), label, fill=(255, 255, 255), font=_font(14))
    image.save(path)


def _contact_sheet(items: list[ReviewCandidate], path: Path, columns: int = 3, thumb: int = 280) -> None:
    rows = math.ceil(len(items) / columns)
    label_h = 26
    sheet = Image.new("RGB", (columns * thumb, rows * (thumb + label_h)), (245, 245, 245))
    draw = ImageDraw.Draw(sheet)
    for index, item in enumerate(items):
        image = Image.open(item.overlay_path).convert("RGB")
        image.thumbnail((thumb, thumb))
        x = (index % columns) * thumb
        y = (index // columns) * (thumb + label_h)
        sheet.paste(image, (x, y))
        draw.text((x + 4, y + thumb + 4), item.candidate_id, fill=(0, 0, 0), font=_font(13))
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path)


def build_review_batch(
    image_path: str | Path,
    lines_path: str | Path,
    output_dir: str | Path,
    *,
    crop_size: int = 256,
    batch_size: int = 12,
    candidate_ids: list[str] | None = None,
    audit_log: AuditLog | None = None,
) -> list[ReviewCandidate]:
    bundle = read_image(image_path)
    if bundle.transform is None:
        raise ValueError("Review cropping requires a georeferenced GeoTIFF.")
    lines = load_lines(lines_path)
    if candidate_ids is not None:
        wanted = set(candidate_ids)
        lines = [line for line in lines if line.id in wanted]
    if not lines:
        return []

    metric = LocalMetric.from_lines(lines)
    out = Path(output_dir)
    crop_dir = out / "crops"
    sheet_dir = out / "contact_sheets"
    crop_dir.mkdir(parents=True, exist_ok=True)
    sheet_dir.mkdir(parents=True, exist_ok=True)

    candidates: list[ReviewCandidate] = []
    for line in lines:
        pixel_points = _pixel_coords(line.geom, bundle.transform)
        bbox = _expand_bbox(pixel_points, bundle.rgb.shape[1], bundle.rgb.shape[0], crop_size)
        left, top, right, bottom = bbox
        crop = bundle.rgb[top:bottom, left:right]
        crop_path = crop_dir / f"{line.id}_original.png"
        overlay_path = crop_dir / f"{line.id}_overlay.png"
        Image.fromarray(crop.astype(np.uint8)).save(crop_path)
        _save_overlay(crop, pixel_points, bbox, line.id, overlay_path)
        metric_geom = metric.line_to_metric(line.geom)
        width = line.props.get("WIDTH_M")
        candidates.append(
            ReviewCandidate(
                candidate_id=f"cand_{line.id}",
                line_id=line.id,
                crop_path=str(crop_path),
                overlay_path=str(overlay_path),
                bbox_px=bbox,
                length_m=round(float(metric_geom.length), 2),
                width_m=float(width) if width not in (None, "", 0) else None,
                current_label=line.props.get("TYPE") or line.props.get("review_label"),
                properties=line.props,
            )
        )

    for start in range(0, len(candidates), batch_size):
        batch = candidates[start : start + batch_size]
        sheet_path = sheet_dir / f"batch_{start // batch_size + 1:03d}.png"
        _contact_sheet(batch, sheet_path)

    with (out / "review_batch.jsonl").open("w", encoding="utf-8") as fh:
        for candidate in candidates:
            fh.write(json.dumps(candidate.to_dict(), ensure_ascii=False) + "\n")
    manifest = {
        "image": str(image_path),
        "lines": str(lines_path),
        "candidate_count": len(candidates),
        "crop_size": crop_size,
        "batch_size": batch_size,
        "contact_sheets": sorted(str(p) for p in sheet_dir.glob("*.png")),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    if audit_log:
        audit_log.record(
            "crop_batch_created",
            entity_type="review_batch",
            entity_id=str(out),
            action="create",
            after=manifest,
            evidence={"candidate_ids": [c.candidate_id for c in candidates]},
        )
    return candidates


def apply_review(
    lines_path: str | Path,
    decisions_path: str | Path,
    output_path: str | Path,
    *,
    audit_log: AuditLog | None = None,
    approved_by: str | None = None,
) -> list[RoadLine]:
    decisions: dict[str, dict[str, Any]] = {}
    with Path(decisions_path).open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            item = json.loads(line)
            candidate_id = item["candidate_id"]
            if candidate_id in decisions:
                raise ValueError(f"Duplicate review decision for {candidate_id}")
            if item.get("action") not in {"keep", "drop", "review"}:
                raise ValueError(f"Invalid review action: {item.get('action')}")
            if item.get("label") not in {"real_road", "walkway", "building_outline", "parking_edge", "barrier", "unknown"}:
                raise ValueError(f"Invalid review label: {item.get('label')}")
            confidence = float(item.get("confidence", 0.0))
            if not 0.0 <= confidence <= 1.0:
                raise ValueError("confidence must be between 0 and 1")
            decisions[candidate_id] = item

    lines = load_lines(lines_path)
    output: list[RoadLine] = []
    for line in lines:
        decision = decisions.get(f"cand_{line.id}")
        if not decision:
            output.append(line)
            continue
        line.props.update(
            {
                "review_label": decision["label"],
                "review_action": decision["action"],
                "review_confidence": decision["confidence"],
                "review_reason": decision.get("reason", ""),
                "needs_human": decision["action"] == "review" or decision["confidence"] < 0.75,
            }
        )
        if decision["action"] == "drop":
            if audit_log:
                audit_log.record(
                    "semantic_review_applied",
                    entity_type="road_line",
                    entity_id=line.id,
                    action="drop",
                    before={"geometry": line.geom.__geo_interface__, "properties": line.props},
                    evidence={"decision": decision},
                    confidence=decision["confidence"],
                    approved_by=approved_by,
                )
            continue
        output.append(line)
        if audit_log:
            audit_log.record(
                "semantic_review_applied",
                entity_type="road_line",
                entity_id=line.id,
                action=decision["action"],
                after={"properties": line.props},
                evidence={"decision": decision},
                confidence=decision["confidence"],
                approved_by=approved_by,
            )
    write_lines(output_path, output)
    return output
