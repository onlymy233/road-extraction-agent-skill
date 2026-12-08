import json
import os
import sys
from pathlib import Path

_current_proj = os.environ.get("PROJ_DATA") or os.environ.get("PROJ_LIB")
if not _current_proj or any(token in _current_proj.lower() for token in ("postgis", "osgeo4w", "arcgis", "program files\\qgis")):
    for _candidate in (
        os.path.join(sys.prefix, "Lib", "site-packages", "pyproj", "proj_dir", "share", "proj"),
        os.path.join(sys.prefix, "Library", "share", "proj"),
        os.path.join(sys.prefix, "share", "proj"),
    ):
        if os.path.exists(_candidate):
            os.environ["PROJ_DATA"] = _candidate
            os.environ["PROJ_LIB"] = _candidate
            break

import numpy as np
import rasterio
from PIL import Image, ImageDraw
from rasterio.transform import from_bounds


def write_test_geotiff(path: Path, width: int = 400, height: int = 400) -> None:
    arr = np.full((height, width, 3), 250, dtype=np.uint8)
    image = Image.fromarray(arr)
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 40, 120, 120), fill=(242, 241, 235))
    draw.rectangle((250, 250, 330, 330), fill=(242, 241, 235))
    draw.line((0, 200, width, 200), fill=(254, 254, 254), width=14)
    draw.line((200, 0, 200, height), fill=(250, 230, 170), width=10)
    transform = from_bounds(113.6000, 34.7500, 113.6100, 34.7600, width, height)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=height,
        width=width,
        count=3,
        dtype="uint8",
        crs="EPSG:4326",
        transform=transform,
    ) as dst:
        dst.write(np.asarray(image).transpose(2, 0, 1))


def write_lines(path: Path, coords_list: list[list[list[float]]]) -> None:
    features = []
    for i, coords in enumerate(coords_list):
        features.append(
            {
                "type": "Feature",
                "properties": {"FID": f"line_{i:03d}", "TYPE": "walkway", "WIDTH_M": 2.0},
                "geometry": {"type": "LineString", "coordinates": coords},
            }
        )
    path.write_text(json.dumps({"type": "FeatureCollection", "features": features}), encoding="utf-8")
