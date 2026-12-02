"""`studio template validate <dir>`: schema, asset colors, safe zones (of the
template's own frame: 9:16 or 16:9), text size and contrast, required plates,
faces clear, subtitles clear of the anchor, no external URLs. Every failure is collected
into one readable message (not just the first); `cli.py` turns a non-empty
result into a non-zero exit."""
from __future__ import annotations

import json
import wave
from pathlib import Path

import jsonschema

from PIL import Image, ImageChops

from .channel_assets import AnchorSprites, anchor_ids, load_ai_labels, load_anchor, load_channel_assets
from .constants import FONT_PX, MAX_SUBTITLE_CHARS_PER_LINE, MAX_SUBTITLE_LINES
from .cover_title import (
    COVER_LAYOUTS,
    COVER_TEXT_MAX_CHARS,
    cover_font_px,
    cover_plate_box,
    cover_text_capacity,
    worst_case_title_lines,
)
from .engine import logo_card
from .errors import TemplateValidationError
from .frame import FrameFormat, template_frame
from .palette import channel_palette_set, image_colors_in_palette
from .palette import contrast_ratio as _contrast_ratio
from .paths import TEMPLATE_SCHEMA_PATH
from .safe_zones import common_safe_rect, rect_within, rects_intersect
from .text_render import text_size

_MIN_CONTRAST_RATIO = 4.5  # WCAG AA for normal text, used as a simple readability floor
_PLATE_PAD_X, _PLATE_PAD_Y, _PLATE_GAP = 3, 2, 2  # engine.plate_box / content_plate_boxes
# scene_title/source_plate hold scene-dependent text; validate only that the
# rect can fit at least one line of *some* text, per the review ("хотя бы одну строку").
_MIN_LINE_PROBE_TEXT = "W"
# ...and that it is tall enough for its declared max_lines (engine._draw_plate:
# 2px pad, then FONT_PX+2 per line).
_TEXT_PLATES = ("scene_title", "source_plate")
_DEFAULT_PLATE_MAX_LINES = 2


def _hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _find_urls(data, path: str = "$") -> list[str]:
    hits = []
    if isinstance(data, str):
        if "://" in data:
            hits.append(f"{path} = {data!r}")
    elif isinstance(data, dict):
        for k, v in data.items():
            hits.extend(_find_urls(v, f"{path}.{k}"))
    elif isinstance(data, list):
        for i, v in enumerate(data):
            hits.extend(_find_urls(v, f"{path}[{i}]"))
    return hits


def _referenced_files(data: dict) -> list[str]:
    """Every file path a template package can reference: declared `assets[]`
    plus the studio background/foreground layers and the cover background --
    the review found these last two were never checked against the palette
    or against path traversal, only the (redundant) `assets[]` declaration."""
    files: list[str] = list(data.get("assets", []))
    for layer in data.get("studio", {}).get("layers", []):
        files.append(layer["file"])
    cover_bg = data.get("cover", {}).get("layout", {}).get("background")
    if cover_bg:
        files.append(cover_bg)
    files.extend(t["sound"] for t in data.get("transitions", []) if t.get("sound"))
    seen: set[str] = set()
    ordered: list[str] = []
    for f in files:
        if f not in seen:
            seen.add(f)
            ordered.append(f)
    return ordered


_MAX_SOUND_S = 1.0


def _sound_problems(rel: str, path: Path) -> list[str]:
    """A transition sound: a readable PCM wav no longer than _MAX_SOUND_S,
    with its license in `<file>.license.txt` next to it (format.md: our own
    or CC0 sounds only)."""
    problems = []
    try:
        with wave.open(str(path), "rb") as wf:
            length = wf.getnframes() / wf.getframerate()
        if length > _MAX_SOUND_S:
            problems.append(f"{rel}: sound lasts {length:.2f}s, longer than {_MAX_SOUND_S}s")
    except (wave.Error, EOFError) as e:
        problems.append(f"{rel}: not a readable PCM wav ({e})")
    note = path.with_name(path.name + ".license.txt")
    if not note.is_file() or not note.read_text().strip():
        problems.append(f"{rel}: no license note next to it ({note.name})")
    return problems


def _min_plate_size(plate_name: str, font, scale: int = 1) -> tuple[int, int]:
    tw, th = text_size(_MIN_LINE_PROBE_TEXT, font)
    return tw + 2 * _PLATE_PAD_X * scale, th + 2 * _PLATE_PAD_Y * scale


def _plate_extents(plates: dict, scale: int = 1) -> dict[str, dict]:
    """Where each text plate can reach at most: its rect, moved down under
    its `below` plate at that plate's full height (engine.content_plate_boxes)."""
    out = {}
    for name in sorted((n for n in _TEXT_PLATES if n in plates), key=lambda n: bool(plates[n].get("below"))):
        rect = dict(plates[name]["rect"])
        above = out.get(plates[name].get("below"))
        if above:
            rect["y"] = above["y"] + above["h"] + _PLATE_GAP * scale
        out[name] = rect
    return out


def _ai_label_rect(plate: dict, font, widest: str, frame: FrameFormat, scale: int = 1) -> dict:
    """`widest`: the longest AI line the channel draws (AiLabels.widest), in
    `font` at `scale` (the line's own, `plates.ai_label.text_scale`)."""
    w, _h = text_size(widest, font)
    # engine.ai_label_box: the strip reaches a plate's padding past the glyphs; with `right` it ends there.
    strip_w = w + 2 * _PLATE_PAD_X * scale
    x = plate["right"] - strip_w if "right" in plate else (frame.logical_w - w) // 2 - _PLATE_PAD_X * scale
    return {"x": x, "y": plate["y"] - _PLATE_PAD_Y * scale, "w": strip_w, "h": FONT_PX * scale + 2 * _PLATE_PAD_Y * scale}


def _visible_anchor(template_dir: Path, data: dict, anchor: AnchorSprites, frame: FrameFormat) -> Image.Image:
    """Where `anchor` shows in an anchor shot: its sprite (every pose) at
    `studio.anchor`, less what the layers in front of it (the desk) hide at
    either end of their parallax drift. An "L" mask of the frame, 255 where
    the anchor shows."""
    cfg = data["studio"]["anchor"]
    shown = Image.new("L", frame.size, 0)
    for body in anchor.bodies.values():
        alpha = body.getchannel("A").point(lambda v: 255 if v else 0)
        alpha = alpha.resize((alpha.width * cfg["scale"], alpha.height * cfg["scale"]), Image.NEAREST)
        sprite = Image.new("L", frame.size, 0)
        sprite.paste(alpha, (cfg["x"], cfg["y"]))
        shown = ImageChops.lighter(shown, sprite)
    parallax = next((p for p in data.get("motion_presets", []) if p.get("type") == "parallax"), None)
    for i, layer in enumerate(data["studio"]["layers"]):
        if not layer.get("front") or not (template_dir / layer["file"]).is_file():
            continue
        drift = 0
        if parallax and i in parallax["params"].get("layer_indices", []):
            drift = round(layer.get("parallax", 0.0) * parallax["params"].get("shift_px", 6))
        alpha = Image.open(template_dir / layer["file"]).convert("RGBA").getchannel("A").point(lambda v: 255 if v else 0)
        hidden = None
        for dx in {0, drift}:
            at = Image.new("L", frame.size, 0)
            at.paste(alpha, (layer["x"] + dx, layer["y"]))
            hidden = at if hidden is None else ImageChops.darker(hidden, at)
        shown = ImageChops.subtract(shown, hidden)
    return shown


def _subtitle_box_problems(rect: dict, style: dict) -> list[str]:
    """The widest, tallest cue's plate must fit `subtitles.rect` (engine.subtitle_box)."""
    scale = style.get("font_scale", 1)
    chars = style.get("max_chars_per_line", MAX_SUBTITLE_CHARS_PER_LINE)
    lines = style.get("max_lines", MAX_SUBTITLE_LINES)
    w = chars * FONT_PX * scale + 2 * _PLATE_PAD_X * scale
    h = lines * (FONT_PX + 2) * scale + _PLATE_PAD_Y * scale
    if w > rect["w"] or h > rect["h"]:
        return [f"subtitles.rect {rect['w']}x{rect['h']} is too small for {lines} line(s) of {chars} characters at "
                f"font_scale {scale} (needs {w}x{h})"]
    return []


def validate_template(template_dir: Path, channel_id: str = "8bitnews-us", burned_subtitles: bool = True) -> None:
    """Raises TemplateValidationError with every problem found, or returns
    None if the package is valid. `burned_subtitles=False` (a channel whose
    `format.subtitles` is srt_only: nothing is drawn from `subtitles`) leaves
    out the rules about where and how large the subtitles are drawn."""
    template_dir = Path(template_dir)
    problems: list[str] = []

    template_json_path = template_dir / "template.json"
    if not template_json_path.is_file():
        raise TemplateValidationError(f"{template_json_path} does not exist")

    try:
        data = json.loads(template_json_path.read_text())
    except json.JSONDecodeError as e:
        raise TemplateValidationError(f"{template_json_path} is not valid JSON: {e}") from e

    with open(TEMPLATE_SCHEMA_PATH) as f:
        schema = json.load(f)
    validator = jsonschema.Draft202012Validator(schema)
    for error in sorted(validator.iter_errors(data), key=lambda e: list(e.path)):
        loc = "/".join(str(p) for p in error.path) or "<root>"
        problems.append(f"schema: {loc}: {error.message}")

    if problems:
        # Every later check assumes a schema-valid document; stop here.
        raise TemplateValidationError(_format(template_dir, problems))

    url_hits = _find_urls(data)
    if url_hits:
        problems.append("external URLs are not allowed in a template package: " + "; ".join(url_hits))

    if data.get("assets") and not data.get("license_note", "").strip():
        problems.append(
            "license_note is required when assets[] is non-empty (template.schema.json)"
        )

    palette_set = channel_palette_set(channel_id)
    template_dir_resolved = template_dir.resolve()
    for rel in _referenced_files(data):
        if Path(rel).is_absolute():
            problems.append(f"referenced file {rel!r} must be a relative path inside the template package")
            continue
        if ".." in Path(rel).parts:
            problems.append(f"referenced file {rel!r} must not escape the template package directory ('..' is not allowed)")
            continue
        asset_path = template_dir / rel
        try:
            if template_dir_resolved not in (asset_path.resolve(), *asset_path.resolve().parents):
                problems.append(f"referenced file {rel!r} resolves outside the template package directory")
                continue
        except OSError:
            pass
        if not asset_path.is_file():
            problems.append(f"referenced file {rel!r} is referenced but does not exist at {asset_path}")
            continue
        if asset_path.suffix.lower() == ".png":
            bad_colors = image_colors_in_palette(asset_path, palette_set)
            if bad_colors:
                problems.append(
                    f"{rel}: has colors outside the NES palette "
                    f"(channels/{channel_id}/palette.json): {', '.join(bad_colors)}"
                )
        elif asset_path.suffix.lower() == ".wav":
            problems.extend(_sound_problems(rel, asset_path))

    frame = template_frame(data)
    zones_file = f"channels/{channel_id}/{frame.channel_file('safe_zones')}"
    # A template with no room for subtitles in frame (`subtitles.drawn` false) serves srt_only channels alone.
    burned_subtitles = burned_subtitles and data.get("subtitles", {}).get("drawn", True)
    scale = data.get("text_scale", 1)  # the plates' font, padding and pitch; the AI line's unless it has its own
    sub_scale = data.get("subtitles", {}).get("style", {}).get("font_scale", 1)
    if scale < frame.min_text_scale:
        problems.append(f"text_scale {scale}: a {frame.aspect} frame needs at least {frame.min_text_scale} for the "
                        "plates to read on a phone as large as in 9:16")
    if burned_subtitles and sub_scale < frame.min_subtitle_scale:
        problems.append(f"subtitles.style.font_scale {sub_scale}: a {frame.aspect} frame needs at least "
                        f"{frame.min_subtitle_scale} for the subtitles to read on a phone as large as in 9:16")
    assets = load_channel_assets(channel_id)
    font = assets.font(FONT_PX * scale)
    # Any active anchor may present a video in any template: nothing may
    # cover any of their faces, and every one must fit in the frame.
    anchor_cfg = data["studio"]["anchor"]
    faces = {}
    anchors = {}
    for anchor_id in anchor_ids(channel_id):
        anchor = anchors[anchor_id] = load_anchor(channel_id, anchor_id)
        faces[anchor_id] = anchor.face_rect_in_frame(anchor_cfg)
        w, h = anchor.canvas[0] * anchor_cfg["scale"], anchor.canvas[1] * anchor_cfg["scale"]
        if (anchor_cfg["x"] < 0 or anchor_cfg["y"] < 0 or anchor_cfg["x"] + w > frame.logical_w
                or anchor_cfg["y"] + h > frame.logical_h):
            problems.append(f"studio.anchor {anchor_cfg} puts anchor {anchor_id!r} ({w}x{h}) outside the "
                            f"{frame.logical_w}x{frame.logical_h} frame")

    def covered_faces(rect: dict) -> str:
        """'' when `rect` clears every anchor's face, else which faces it covers."""
        hit = [f"{anchor_id} {face}" for anchor_id, face in faces.items() if rects_intersect(rect, face)]
        return ", ".join(hit)

    for i, layer in enumerate(data["studio"]["layers"]):
        path = template_dir / layer["file"]
        if not path.is_file() or path.suffix.lower() != ".png":
            continue
        with Image.open(path) as img:
            lw, lh = img.size
        if layer["x"] < 0 or layer["y"] < 0 or layer["x"] + lw > frame.logical_w or layer["y"] + lh > frame.logical_h:
            problems.append(f"studio.layers[{i}] ({layer['file']}) is {lw}x{lh} at ({layer['x']}, {layer['y']}): it "
                            f"does not fit the {frame.logical_w}x{frame.logical_h} frame of a {frame.aspect} template")

    parallax = next((p for p in data.get("motion_presets", []) if p.get("type") == "parallax"), None)
    for i, layer in enumerate(data["studio"]["layers"]):
        if not layer.get("front") or not (template_dir / layer["file"]).is_file():
            continue
        # engine._parallax_shift moves a layer right by up to parallax * shift_px
        drift = 0
        if parallax and i in parallax["params"].get("layer_indices", []):
            drift = round(layer.get("parallax", 0.0) * parallax["params"].get("shift_px", 6))
        alpha = Image.open(template_dir / layer["file"]).convert("RGBA").getchannel("A")
        for anchor_id, face in faces.items():
            box = (face["x"] - layer["x"] - drift, face["y"] - layer["y"],
                   face["x"] - layer["x"] + face["w"], face["y"] - layer["y"] + face["h"])
            if alpha.crop(box).getbbox() is not None:
                problems.append(f"studio.layers[{i}] ({layer['file']}) is drawn in front of the anchor and covers "
                                f"the face of anchor {anchor_id} {face}")

    try:
        safe_rect = common_safe_rect(channel_id, frame)
    except (FileNotFoundError, ValueError) as e:
        raise TemplateValidationError(_format(template_dir, problems + [str(e)])) from e
    plates = data.get("plates", {})
    ai_plate = plates["ai_label"]
    widest_ai_label = load_ai_labels(channel_id).widest
    ai_scale = ai_plate.get("text_scale", scale)
    ai_rect = _ai_label_rect(ai_plate, assets.font(FONT_PX * ai_scale), widest_ai_label, frame, ai_scale)
    if not rect_within(ai_rect, safe_rect):
        problems.append(f"plates.ai_label: the line {widest_ai_label!r} at y={ai_plate['y']} ({ai_rect}) is outside "
                        f"the common safe zone {safe_rect} ({zones_file})")
    if covered := covered_faces(ai_rect):
        problems.append(f"plates.ai_label {ai_rect} overlaps the face of anchor {covered}")
    ratio = _contrast_ratio(_hex_to_rgb(ai_plate["text_color"]), _hex_to_rgb(ai_plate["bg_color"]))
    if ratio < _MIN_CONTRAST_RATIO:
        problems.append(f"plates.ai_label: contrast ratio {ratio:.2f} between text_color {ai_plate['text_color']} "
                        f"and bg_color {ai_plate['bg_color']} is below {_MIN_CONTRAST_RATIO}")
    for plate_name in _TEXT_PLATES:
        below, seen = plates[plate_name].get("below"), {plate_name}
        while below and below not in seen:
            seen.add(below)
            below = plates.get(below, {}).get("below")
        if below:
            problems.append(f"plates.{plate_name}: `below` leads back to plates.{below}: a plate can't sit under itself")
    if problems:
        raise TemplateValidationError(_format(template_dir, problems))
    extents = _plate_extents(plates, scale)
    for plate_name, reach in extents.items():
        if rects_intersect(reach, ai_rect):
            problems.append(f"plates.{plate_name} can reach {reach} and cover the AI line {ai_rect}")
    # With `studio.anchor_plates` an anchor shot's plates are there, and the plates' own rects hold only on scene
    # shots, where there is no anchor: the desk rect is what must clear the anchor and the screen.
    anchor_plates = data["studio"].get("anchor_plates")
    if anchor_plates:
        arect = anchor_plates["rect"]
        screen = data["studio"]["screen"]
        b = 2  # engine.SCREEN_BORDER_PX
        framed = {"x": screen["x"] - b, "y": screen["y"] - b, "w": screen["w"] + 2 * b, "h": screen["h"] + 2 * b}
        if not rect_within(arect, safe_rect):
            problems.append(f"studio.anchor_plates.rect {arect} is outside the common safe zone {safe_rect} ({zones_file})")
        if rects_intersect(arect, ai_rect):
            problems.append(f"studio.anchor_plates.rect {arect} overlaps the AI line {ai_rect}")
        if rects_intersect(arect, framed):
            problems.append(f"studio.anchor_plates.rect {arect} overlaps the screen {framed}: a plate would cover "
                            "the picture")
        box = (arect["x"], arect["y"], arect["x"] + arect["w"], arect["y"] + arect["h"])
        for anchor_id, anchor in anchors.items():
            if _visible_anchor(template_dir, data, anchor, frame).crop(box).getbbox() is not None:
                problems.append(f"studio.anchor_plates.rect {arect} covers anchor {anchor_id} where nothing in front "
                                "hides them")
        for plate_name in _TEXT_PLATES:
            plate = plates[plate_name]
            if arect["w"] < plate["rect"]["w"]:
                problems.append(f"studio.anchor_plates.rect w={arect['w']} is narrower than plates.{plate_name}.rect "
                                f"w={plate['rect']['w']}: its lines would not fit")
            n = plate.get("max_lines", _DEFAULT_PLATE_MAX_LINES)
            if arect["h"] < (10 * n + 2) * scale:
                problems.append(f"studio.anchor_plates.rect h={arect['h']} is too low for plates.{plate_name} "
                                f"alone (max_lines={n}): needs at least {(10 * n + 2) * scale}")
    for plate_name in _TEXT_PLATES:
        plate = plates[plate_name]
        rect = plate["rect"]
        reach = extents[plate_name]
        if reach != rect and not rect_within(reach, safe_rect):
            problems.append(f"plates.{plate_name} under plates.{plate['below']} can reach {reach}, outside the "
                            f"common safe zone {safe_rect}")
        if reach != rect and not anchor_plates and (covered := covered_faces(reach)):
            problems.append(f"plates.{plate_name} under plates.{plate['below']} can reach {reach} and overlap the "
                            f"face of anchor {covered}")
        if not rect_within(rect, safe_rect):
            problems.append(
                f"plates.{plate_name}.rect {rect} is outside the common safe zone {safe_rect} ({zones_file})"
            )
        if not anchor_plates and (covered := covered_faces(rect)):
            problems.append(
                f"plates.{plate_name}.rect {rect} overlaps the face of anchor {covered} "
                f"(channels/{channel_id}/anchors/<id>/manifest.json face_rect, scaled/offset by studio.anchor)"
            )
        n = plate.get("max_lines", _DEFAULT_PLATE_MAX_LINES)
        if rect["h"] < (10 * n + 2) * scale:
            problems.append(
                f"plates.{plate_name}.rect h={rect['h']} is too low for max_lines={n}: needs at least {(10 * n + 2) * scale}"
            )
        min_w, min_h = _min_plate_size(plate_name, font, scale)
        if rect["w"] < min_w or rect["h"] < min_h:
            problems.append(
                f"plates.{plate_name}.rect {rect['w']}x{rect['h']} is too small to fit its text at "
                f"{FONT_PX * scale}px (needs at least {min_w}x{min_h})"
            )
        ratio = _contrast_ratio(_hex_to_rgb(plate["bg_color"]), _hex_to_rgb(plate["text_color"]))
        if ratio < _MIN_CONTRAST_RATIO:
            problems.append(
                f"plates.{plate_name}: contrast ratio {ratio:.2f} between bg_color "
                f"{plate['bg_color']} and text_color {plate['text_color']} is below {_MIN_CONTRAST_RATIO}"
            )

    sub_rect = data.get("subtitles", {}).get("rect") if burned_subtitles else None
    if sub_rect is not None:
        if not rect_within(sub_rect, safe_rect):
            problems.append(f"subtitles.rect {sub_rect} is outside the common safe zone {safe_rect}")
        if covered := covered_faces(sub_rect):
            problems.append(f"subtitles.rect {sub_rect} overlaps the face of anchor {covered}")
        if rects_intersect(sub_rect, ai_rect):
            problems.append(f"subtitles.rect {sub_rect} overlaps the AI line {ai_rect}: a subtitle would cover it")
        # Not only the face: no subtitle covers any of the anchor that the desk leaves in view.
        for anchor_id, anchor in anchors.items():
            box = (sub_rect["x"], sub_rect["y"], sub_rect["x"] + sub_rect["w"], sub_rect["y"] + sub_rect["h"])
            hit = _visible_anchor(template_dir, data, anchor, frame).crop(box).getbbox()
            if hit is not None:
                problems.append(f"subtitles.rect {sub_rect} covers anchor {anchor_id} where nothing in front hides "
                                f"them (frame y {sub_rect['y'] + hit[1]}-{sub_rect['y'] + hit[3] - 1})")
    sub_style = data.get("subtitles", {}).get("style", {}) if burned_subtitles else {}
    if sub_style:
        behind = "bg_color" if sub_style.get("bg_color") else "outline_color"
        ratio = _contrast_ratio(_hex_to_rgb(sub_style["color"]), _hex_to_rgb(sub_style[behind]))
        if ratio < _MIN_CONTRAST_RATIO:
            problems.append(
                f"subtitles.style: contrast ratio {ratio:.2f} between color {sub_style['color']} "
                f"and {behind} {sub_style[behind]} is below {_MIN_CONTRAST_RATIO}"
            )
        if sub_rect is not None:
            problems.extend(_subtitle_box_problems(sub_rect, sub_style))

    cover_rect = data.get("cover", {}).get("layout", {}).get("text_rect")
    if cover_rect is not None:
        font_px = cover_font_px(data["cover"]["layout"])
        max_chars, max_rows = cover_text_capacity(cover_rect, font_px)
        needed = worst_case_title_lines(max_chars)
        if needed > max_rows:
            problems.append(
                f"cover.layout.text_rect {cover_rect} fits {max_rows} line(s) of {max_chars} characters; a "
                f"{COVER_TEXT_MAX_CHARS}-character title can need {needed} at {font_px}px "
                f"(h >= {font_px + (needed - 1) * (font_px + 2) + 4})"
            )
        # The title's plate (build._render_cover) for the longest title a build
        # accepts, in both layouts: inside the safe zone and clear of the AI
        # line. The cover has no anchor, so faces don't matter.
        lines = min(needed, max_rows)
        widest = text_size("W" * min(max_chars, COVER_TEXT_MAX_CHARS), assets.font(font_px))[0]
        for layout in COVER_LAYOUTS if lines else ():
            plate = cover_plate_box(lines, widest, font_px, cover_rect["w"], layout, ai_rect["y"], safe_rect["y"],
                                    frame.logical_w)
            if not rect_within(plate, safe_rect):
                problems.append(f"cover: the {layout} title plate {plate} ({lines} line(s) of {max_chars} characters, "
                                f"cover.layout.text_rect w={cover_rect['w']}) is outside the common safe zone {safe_rect}")
            if rects_intersect(plate, ai_rect):
                problems.append(f"cover: the {layout} title plate {plate} ({lines} line(s)) overlaps the AI line "
                                f"{ai_rect} (plates.ai_label)")

    for color in data.get("palette", {}).get("colors", []):
        if color.lower() not in palette_set:
            problems.append(f"palette.colors: {color} is not in the NES palette (channels/{channel_id}/palette.json)")
    for color in data.get("palette", {}).get("scene_colors", []):
        if color.lower() not in palette_set:
            problems.append(f"palette.scene_colors: {color} is not in the NES palette (channels/{channel_id}/palette.json)")
    for color in data.get("palette", {}).get("serious_colors", []):
        if color.lower() not in palette_set:
            problems.append(
                f"palette.serious_colors: {color} is not in the NES palette (channels/{channel_id}/palette.json)"
            )

    # The last anchor shot's screen: the logo and, unless the template leaves it out, the sources address
    # (engine.logo_card) must fit, at the plates' size.
    screen = data["studio"]["screen"]
    address = load_ai_labels(channel_id).sources_url if screen.get("sources_address", True) else None
    try:
        logo_card(assets.logo, screen["w"], screen["h"], (0, 0, 0), address, font, (255, 255, 255))
    except ValueError as e:
        problems.append(f"studio.screen {screen['w']}x{screen['h']}: {e} (or set studio.screen.sources_address false)")

    motion_types = {p.get("type") for p in data.get("motion_presets", [])}
    if not ({"pan", "zoom"} & motion_types):
        problems.append(
            "motion_presets: at least one preset of type 'pan' or 'zoom' is required "
            "(every shot: scene must move, docs/architecture.md §5)"
        )

    if problems:
        raise TemplateValidationError(_format(template_dir, problems))


def _format(template_dir: Path, problems: list[str]) -> str:
    lines = [f"Template package {template_dir} failed validation ({len(problems)} problem(s)):"]
    lines.extend(f"  - {p}" for p in problems)
    return "\n".join(lines)
