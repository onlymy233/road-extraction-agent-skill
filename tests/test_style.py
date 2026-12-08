import numpy as np
from PIL import Image, ImageDraw

from road_agent.style import recognize_style


def test_recognize_light_roadnet_style(tmp_path):
    path = tmp_path / "light.png"
    image = Image.new("RGB", (400, 400), (254, 254, 254))
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 40, 120, 120), fill=(242, 241, 235))
    draw.rectangle((250, 250, 330, 330), fill=(242, 241, 235))
    draw.line((0, 200, 400, 200), fill=(250, 225, 170), width=18)
    draw.line((200, 0, 200, 400), fill=(250, 225, 170), width=18)
    image.save(path)
    result = recognize_style(path)
    assert result.style in {"amap_roadnet", "amap_standard", "light_vector"}
    assert result.confidence > 0.5
    assert result.recommended_parameters["method"] == "color_threshold"


def test_recognize_dark_style(tmp_path):
    path = tmp_path / "dark.png"
    image = Image.new("RGB", (400, 400), (25, 25, 25))
    draw = ImageDraw.Draw(image)
    draw.line((0, 200, 400, 200), fill=(90, 90, 90), width=12)
    image.save(path)
    result = recognize_style(path)
    assert result.style == "dark_vector"
    assert result.recommended_parameters["method"] == "adaptive_color_or_ml"
