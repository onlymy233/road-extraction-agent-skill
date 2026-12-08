from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from shapely.geometry import LineString, shape
from shapely.strtree import STRtree


@dataclass
class RoadLine:
    id: str
    geom: LineString
    props: dict[str, Any]


class LocalMetric:
    """Small-area equirectangular projection in metres."""

    def __init__(self, origin_lon: float, origin_lat: float):
        self.origin_lon = origin_lon
        self.origin_lat = origin_lat
        self.kx = 111320.0 * math.cos(math.radians(origin_lat))
        self.ky = 110540.0

    @classmethod
    def from_lines(cls, lines: Iterable[RoadLine]) -> "LocalMetric":
        first = next(iter(lines))
        c = first.geom.centroid
        return cls(c.x, c.y)

    def to_metric(self, lon: float, lat: float) -> tuple[float, float]:
        return ((lon - self.origin_lon) * self.kx, (lat - self.origin_lat) * self.ky)

    def to_wgs84(self, x: float, y: float) -> tuple[float, float]:
        return (self.origin_lon + x / self.kx, self.origin_lat + y / self.ky)

    def line_to_metric(self, geom: LineString) -> LineString:
        return LineString([self.to_metric(x, y) for x, y in geom.coords])

    def line_to_wgs84(self, geom: LineString) -> LineString:
        return LineString([self.to_wgs84(x, y) for x, y in geom.coords])


def load_lines(path: str | Path) -> list[RoadLine]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    lines: list[RoadLine] = []
    for index, feature in enumerate(data.get("features", [])):
        geometry = feature.get("geometry") or {}
        if geometry.get("type") != "LineString":
            continue
        geom = shape(geometry)
        props = dict(feature.get("properties") or {})
        line_id = str(props.get("FID") or props.get("id") or f"line_{index:04d}")
        props.setdefault("FID", line_id)
        lines.append(RoadLine(line_id, geom, props))
    return lines


def write_lines(path: str | Path, lines: Iterable[RoadLine]) -> None:
    features = []
    for line in lines:
        features.append(
            {
                "type": "Feature",
                "properties": line.props,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[round(x, 8), round(y, 8)] for x, y in line.geom.coords],
                },
            }
        )
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(
        json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def endpoints(geom: LineString) -> tuple[tuple[float, float], tuple[float, float]]:
    coords = list(geom.coords)
    return coords[0], coords[-1]


def angle_between(v1: tuple[float, float], v2: tuple[float, float]) -> float:
    n1 = math.hypot(*v1) or 1.0
    n2 = math.hypot(*v2) or 1.0
    cosine = (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))


def connected_components(geoms: list[LineString], tolerance_m: float) -> list[list[int]]:
    if not geoms:
        return []
    tree = STRtree(geoms)
    parent = list(range(len(geoms)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i, geom in enumerate(geoms):
        for j in tree.query(geom.buffer(tolerance_m), predicate="intersects"):
            if int(j) != i:
                union(i, int(j))
    groups: dict[int, list[int]] = {}
    for i in range(len(geoms)):
        groups.setdefault(find(i), []).append(i)
    return list(groups.values())
