from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image


@dataclass
class ImageBundle:
    rgb: np.ndarray
    transform: Any = None
    profile: dict[str, Any] = field(default_factory=dict)
    pixel_size_m: float | None = None


@dataclass
class MapStyleResult:
    style: str
    confidence: float
    method: str
    features: dict[str, Any]
    recommended_parameters: dict[str, Any]
    warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def read_image(path: str | Path, max_samples: int = 2_000_000) -> ImageBundle:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in {".tif", ".tiff"}:
        import rasterio

        with rasterio.open(path) as ds:
            arr = ds.read()
            if arr.shape[0] >= 3:
                arr = arr[:3]
            else:
                arr = np.repeat(arr[:1], 3, axis=0)
            rgb = arr.transpose(1, 2, 0).astype(np.uint8)
            transform = ds.transform
            profile = dict(ds.profile)
            pixel_size = float((abs(transform.a) + abs(transform.e)) / 2.0)
            if ds.crs and ds.crs.is_projected:
                pixel_size_m = pixel_size
            else:
                pixel_size_m = None
        return ImageBundle(rgb=rgb, transform=transform, profile=profile, pixel_size_m=pixel_size_m)

    with Image.open(path) as image:
        rgb = np.asarray(image.convert("RGB"))
    return ImageBundle(rgb=rgb)


def _sample(rgb: np.ndarray, max_samples: int) -> np.ndarray:
    flat = rgb.reshape(-1, 3)
    if len(flat) > max_samples:
        indices = np.linspace(0, len(flat) - 1, max_samples, dtype=int)
        flat = flat[indices]
    return flat.astype(np.float32)


def _edge_density(rgb: np.ndarray) -> float:
    gray = rgb.mean(axis=2)
    dx = np.abs(np.diff(gray, axis=1))
    dy = np.abs(np.diff(gray, axis=0))
    values = np.concatenate([dx.ravel(), dy.ravel()])
    return float(np.mean(values > 24.0)) if values.size else 0.0


def recognize_style(path: str | Path) -> MapStyleResult:
    bundle = read_image(path)
    rgb = bundle.rgb
    sample = _sample(rgb, 1_500_000)
    r, g, b = sample[:, 0], sample[:, 1], sample[:, 2]
    brightness = sample.mean(axis=1)
    saturation = sample.max(axis=1) - sample.min(axis=1)

    near_white = (sample.min(axis=1) >= 245) & (saturation <= 18)
    dark = brightness < 80
    yellow = (r >= 235) & (g >= 175) & (b <= 205) & ((r - b) >= 45) & ((g - b) >= 35)
    green = (g > r * 1.05) & (g > b * 1.05)
    blue = (b > r * 1.10) & (b > g * 1.05)

    features = {
        "width": int(rgb.shape[1]),
        "height": int(rgb.shape[0]),
        "mean_rgb": [round(float(x), 2) for x in sample.mean(axis=0)],
        "mean_brightness": round(float(brightness.mean()), 2),
        "mean_saturation": round(float(saturation.mean()), 2),
        "color_std": round(float(sample.std()), 2),
        "near_white_ratio": round(float(near_white.mean()), 4),
        "dark_ratio": round(float(dark.mean()), 4),
        "yellow_ratio": round(float(yellow.mean()), 4),
        "green_ratio": round(float(green.mean()), 4),
        "blue_ratio": round(float(blue.mean()), 4),
        "edge_density": round(_edge_density(rgb[:: max(1, rgb.shape[0] // 800), :: max(1, rgb.shape[1] // 800)]), 4),
        "pixel_size_m": bundle.pixel_size_m,
        "has_georeference": bundle.transform is not None,
    }

    warnings: list[str] = []
    if bundle.transform is None:
        warnings.append("Image has no georeference; cropping and distance-based repair require a GeoTIFF.")

    if features["mean_brightness"] < 95 and features["dark_ratio"] > 0.35:
        style = "dark_vector"
        confidence = min(0.95, 0.65 + features["dark_ratio"] * 0.3)
        method = "adaptive_color_or_ml"
        params = {"method": method, "invert_luminance": True, "requires_validation": True}
    elif (features["green_ratio"] + features["blue_ratio"] > 0.22 and features["near_white_ratio"] < 0.20 and features["color_std"] > 32):
        style = "satellite"
        confidence = 0.78
        method = "ml_or_manual"
        params = {"method": method, "requires_validation": True}
    elif features["mean_brightness"] > 215 and features["mean_saturation"] < 20 and features["dark_ratio"] < 0.03:
        style = "amap_standard" if features["yellow_ratio"] > 0.008 else "light_vector"
        confidence = 0.76 if style == "amap_standard" else 0.66
        method = "color_threshold"
        params = {
            "method": method,
            "white_min": 250,
            "white_max_channel_diff": 8,
            "closing_kernel": 9,
            "thin_line_width_px": 4.6,
        }
        warnings.append("Warm light vector background detected; validate white and yellow thresholds on a sample crop.")
    elif features["near_white_ratio"] > 0.42 and features["yellow_ratio"] > 0.008:
        style = "amap_roadnet"
        confidence = min(0.96, 0.70 + features["near_white_ratio"] * 0.25)
        method = "color_threshold"
        params = {
            "method": method,
            "white_min": 253,
            "white_max_channel_diff": 2,
            "yellow_r_min": 235,
            "yellow_g_min": 175,
            "yellow_b_max": 205,
            "yellow_rb_min": 45,
            "yellow_gb_min": 35,
            "closing_kernel": 9,
            "thin_line_width_px": 4.6,
        }
    elif features["near_white_ratio"] > 0.28:
        style = "amap_standard"
        confidence = 0.72
        method = "color_threshold"
        params = {
            "method": method,
            "white_min": 250,
            "white_max_channel_diff": 4,
            "closing_kernel": 9,
            "thin_line_width_px": 4.6,
        }
        warnings.append("Light vector styles are visually similar; validate thresholds on a sample crop before full extraction.")
    elif features["near_white_ratio"] > 0.12:
        style = "light_vector"
        confidence = 0.62
        method = "color_threshold"
        params = {
            "method": method,
            "white_min": 245,
            "white_max_channel_diff": 10,
            "closing_kernel": 7,
            "thin_line_width_px": 3.5,
        }
    else:
        style = "unknown"
        confidence = 0.25
        method = "manual_or_ml"
        params = {"method": method, "requires_validation": True}
        warnings.append("No supported map style detected; do not run the AMap-specific extractor without manual validation.")

    return MapStyleResult(
        style=style,
        confidence=round(float(confidence), 3),
        method=method,
        features=features,
        recommended_parameters=params,
        warnings=warnings,
    )


def save_style_result(result: MapStyleResult, path: str | Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
