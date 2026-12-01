"""Safe-zone rectangles for the channel, one file per frame (logical px, with
their sources): studio/channels/<id>/safe_zones.json for 9:16 (270x480),
safe_zones.16x9.json for 16:9 (480x270) -- `FrameFormat.channel_file`.
`studio template validate` checks every plate/subtitle rect against the
common rectangle of the template's own frame."""
from __future__ import annotations

import json
from functools import lru_cache

from .frame import FrameFormat
from .paths import channel_dir


@lru_cache(maxsize=8)
def load_safe_zones(channel_id: str, frame: FrameFormat) -> dict:
    path = channel_dir(channel_id) / frame.channel_file("safe_zones")
    if not path.is_file():
        raise FileNotFoundError(f"channel {channel_id!r} has no safe zones for the {frame.aspect} frame: {path}")
    with open(path) as f:
        zones = json.load(f)
    if (zones["frame"]["w"], zones["frame"]["h"]) != frame.size:
        raise ValueError(f"{path} is drawn for a {zones['frame']['w']}x{zones['frame']['h']} frame, "
                         f"not {frame.aspect}'s {frame.logical_w}x{frame.logical_h}")
    return zones


def common_safe_rect(channel_id: str, frame: FrameFormat) -> dict:
    return load_safe_zones(channel_id, frame)["common_safe_rect"]


def rect_within(rect: dict, container: dict) -> bool:
    return (
        rect["x"] >= container["x"]
        and rect["y"] >= container["y"]
        and rect["x"] + rect["w"] <= container["x"] + container["w"]
        and rect["y"] + rect["h"] <= container["y"] + container["h"]
    )


def rects_intersect(a: dict, b: dict) -> bool:
    return a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]
