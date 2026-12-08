from __future__ import annotations

import os
import sys


def ensure_proj_env() -> None:
    """Use the PROJ database shipped with Python when a system GIS path contaminates it."""
    current = os.environ.get("PROJ_DATA") or os.environ.get("PROJ_LIB")
    lowered = (current or "").lower()
    contaminated = any(token in lowered for token in ("postgis", "osgeo4w", "arcgis", "program files\\qgis"))
    if current and not contaminated:
        return
    candidates = [
        os.path.join(sys.prefix, "Lib", "site-packages", "pyproj", "proj_dir", "share", "proj"),
        os.path.join(sys.prefix, "Library", "share", "proj"),
        os.path.join(sys.prefix, "share", "proj"),
    ]
    for candidate in candidates:
        if os.path.exists(candidate):
            os.environ["PROJ_DATA"] = candidate
            os.environ["PROJ_LIB"] = candidate
            return
