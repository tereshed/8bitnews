"""Review follow-up (cycle 1): every field in template.schema.json must
actually influence a rendered frame, or it should be removed from the
schema. These tests exercise motion preset selection, transitions and the
palette-subset/anchor-protection split in studio/engine.py directly."""
from __future__ import annotations

import numpy as np
from PIL import Image

from studio import engine
from studio.builtin_script import BUILTIN_SCRIPT, builtin_timeline
from studio.channel_assets import load_channel_assets
from studio.frame import VERTICAL
from studio.engine import render_frame
from studio.template_pkg import load_template
from studio.timeline import SceneTiming

LOGICAL_W, LOGICAL_H = VERTICAL.size


def test_scene_motion_presets_are_selected_round_robin_by_scene_index(nes_desk_dir):
    template = load_template(nes_desk_dir)
    presets = engine._scene_motion_presets(template)
    assert len(presets) >= 2  # nes-desk ships pan-right and zoom-in

    chosen_ids = [engine._select_scene_motion(template, i)["id"] for i in range(5)]
    expected = [presets[i % len(presets)]["id"] for i in range(5)]
    assert chosen_ids == expected


def test_zoom_progress_past_half_crops_an_oversized_render_not_a_resize(nes_desk_dir):
    """The zoom preset ('zoom-in', duration_s=3.0): at the start the scene
    shot is the plain frame; later, a slightly oversized render is cropped
    (never resized) to the same logical size -- so the frames must differ in
    content but never in size."""
    template = load_template(nes_desk_dir)
    scene = BUILTIN_SCRIPT["scenes"][1]  # S2, a `shot: scene` scene
    timeline = builtin_timeline()
    scene_timing = next(s for s in timeline.scenes if s.scene_id == "S2")

    early = engine._render_scene_shot(BUILTIN_SCRIPT, scene, scene_timing, template, scene_timing.start_s, None, template.palette(), load_channel_assets().font(8))
    late = engine._render_scene_shot(BUILTIN_SCRIPT, scene, scene_timing, template, scene_timing.start_s + 2.9, None, template.palette(), load_channel_assets().font(8))

    assert early.size == (LOGICAL_W, LOGICAL_H)
    assert late.size == (LOGICAL_W, LOGICAL_H)
    assert not np.array_equal(np.array(early), np.array(late))


def test_zoom_is_gentle_and_keeps_the_picture_in_view(nes_desk_dir, tmp_path):
    """The zoom eases in over the preset's duration and then holds, cutting
    off only a sliver at the edges: a mark 5% in from the side stays on
    screen the whole scene (trial 2: a 2x jump cut S4's filing cabinets down
    to something QA read as a staircase)."""
    template = load_template(nes_desk_dir)
    duration = next(p for p in template.data["motion_presets"] if p["type"] == "zoom")["params"]["duration_s"]
    index = next(i for i in range(10) if engine._select_scene_motion(template, i)["type"] == "zoom")
    script = {"scenes": [{"id": f"S{i + 1}", "shot": "scene", "visual": "a picture"} for i in range(index + 1)]}
    scene = script["scenes"][index]
    # a generated picture is about 4x the frame: a black band at its very left edge and one 5-7% in
    pic = Image.new("RGB", (LOGICAL_W * 4, LOGICAL_H * 4), (255, 255, 255))
    pic.paste((0, 0, 0), (0, 0, 8, pic.height))
    pic.paste((0, 0, 0), (54, 0, 76, pic.height))
    pic.save(tmp_path / f"{scene['id']}.png")
    timing = SceneTiming(scene["id"], "scene", 10.0, 20.0)

    def frame(t):
        img = engine._render_scene_shot(script, scene, timing, template, 10.0 + t, tmp_path, template.palette(), None)
        assert img.size == (LOGICAL_W, LOGICAL_H)
        return np.array(img.convert("L"))

    def inner_band_on_screen(f):
        return bool((f[:, 1:30] < 128).all(axis=0).any())

    start, end, held = frame(0.0), frame(duration), frame(9.9)
    assert (start[:, 0] < 128).all() and inner_band_on_screen(start)
    assert (end[:, 0] > 128).all()  # zoomed in past the very edge
    assert all(inner_band_on_screen(frame(t)) for t in (duration / 3, duration / 2, duration, 9.9))
    assert np.array_equal(end, held)  # holds after the preset's duration


def test_pan_shifts_crop_window_by_integer_pixels(nes_desk_dir):
    """S3's selected preset (index 2 % 2 == 0) is pan-right, dx_px=24: the
    window shifts right as progress advances, so frames at different
    progress must differ, and both stay the exact logical size (no resize
    is ever used for a pan)."""
    template = load_template(nes_desk_dir)
    scene = BUILTIN_SCRIPT["scenes"][2]  # S3
    timeline = builtin_timeline()
    scene_timing = next(s for s in timeline.scenes if s.scene_id == "S3")
    font = load_channel_assets().font(8)

    start = engine._render_scene_shot(BUILTIN_SCRIPT, scene, scene_timing, template, scene_timing.start_s, None, template.palette(), font)
    mid = engine._render_scene_shot(BUILTIN_SCRIPT, scene, scene_timing, template, scene_timing.start_s + 1.5, None, template.palette(), font)

    assert start.size == (LOGICAL_W, LOGICAL_H) == mid.size
    assert not np.array_equal(np.array(start), np.array(mid))


def test_apply_transition_cut_is_an_instant_switch():
    prev = Image.new("RGB", (LOGICAL_W, LOGICAL_H), (10, 10, 10))
    curr = Image.new("RGB", (LOGICAL_W, LOGICAL_H), (200, 200, 200))
    out = engine._apply_transition("cut", prev, curr, 0.3)
    assert np.array_equal(np.array(out), np.array(curr))


def test_apply_transition_wipe_reveals_current_on_the_left_only():
    prev = Image.new("RGB", (LOGICAL_W, LOGICAL_H), (10, 10, 10))
    curr = Image.new("RGB", (LOGICAL_W, LOGICAL_H), (200, 200, 200))
    out = np.array(engine._apply_transition("wipe", prev, curr, 0.5))
    x = round(LOGICAL_W * 0.5)
    assert (out[:, :x] == 200).all()
    assert (out[:, x + 2 :] == 10).all()


def test_apply_transition_slide_moves_both_frames_by_integer_offset():
    prev = Image.new("RGB", (LOGICAL_W, LOGICAL_H), (10, 10, 10))
    curr = Image.new("RGB", (LOGICAL_W, LOGICAL_H), (200, 200, 200))
    out = np.array(engine._apply_transition("slide", prev, curr, 0.25))
    offset = round(LOGICAL_W * 0.25)
    # prev has slid left by `offset`; curr enters from the right at the same offset.
    assert (out[:, LOGICAL_W - offset :] == 200).all()
    assert (out[:, : LOGICAL_W - offset - 2] == 10).all()


def test_apply_transition_pixelate_reveals_more_blocks_as_progress_grows():
    prev = Image.new("RGB", (LOGICAL_W, LOGICAL_H), (10, 10, 10))
    curr = Image.new("RGB", (LOGICAL_W, LOGICAL_H), (200, 200, 200))
    early = np.array(engine._apply_transition("pixelate", prev, curr, 0.1))
    late = np.array(engine._apply_transition("pixelate", prev, curr, 0.9))
    assert (early == 200).sum() < (late == 200).sum()


def test_transition_at_scene_boundary_blends_into_the_first_frame(nes_desk_dir):
    """render_frame (not the internal helper) must actually use the boundary
    transition: nes-desk's transitions round-robin to 'pixel-wipe' (a
    pixelate, duration_s=0.4) at the S1->S2 boundary. Two points inside that
    0.4s window (the AI line drawn on top is the same at both) must differ,
    because the pixelate reveal fraction grows with elapsed time."""
    template = load_template(nes_desk_dir)
    assets = load_channel_assets("8bitnews-us")
    timeline = builtin_timeline(wpm=165.0)
    s2 = next(s for s in timeline.scenes if s.scene_id == "S2")

    just_inside = render_frame(BUILTIN_SCRIPT, timeline, template, assets, s2.start_s + 0.01)
    near_end_of_transition = render_frame(BUILTIN_SCRIPT, timeline, template, assets, s2.start_s + 0.39)

    assert just_inside.size == (LOGICAL_W, LOGICAL_H)
    assert not np.array_equal(np.array(just_inside), np.array(near_end_of_transition))


def test_scene_shot_colors_are_restricted_to_template_palette_subset(night_report_dir):
    """Regression for the review's 'pink placeholder in night-report preview'
    bug: a `shot: scene` frame (background + plates + subtitles, no anchor)
    must only use colors from the *template's* palette.colors, not the full
    54-color channel master palette."""
    template = load_template(night_report_dir)
    assets = load_channel_assets("8bitnews-us")
    timeline = builtin_timeline()
    subset = {c.lower() for c in template.data["palette"]["colors"]}

    s3 = next(s for s in timeline.scenes if s.scene_id == "S3")
    mid_t = (s3.start_s + s3.end_s) / 2
    frame = render_frame(BUILTIN_SCRIPT, timeline, template, assets, mid_t)
    for _count, rgb in frame.getcolors(maxcolors=1_000_000):
        assert ("#%02x%02x%02x" % rgb) in subset


def test_anchor_shot_is_not_restricted_to_template_palette_subset(night_report_dir):
    """The anchor's own sprite colors (skin, hair, suit) must survive
    untouched even though night-report's palette subset doesn't include
    them -- the review's point 2: only the studio/scene art gets muted, not
    the anchor."""
    template = load_template(night_report_dir)
    assets = load_channel_assets("8bitnews-us")
    timeline = builtin_timeline()
    subset = {c.lower() for c in template.data["palette"]["colors"]}

    s1 = next(s for s in timeline.scenes if s.scene_id == "S1")
    mid_t = (s1.start_s + s1.end_s) / 2
    frame = render_frame(BUILTIN_SCRIPT, timeline, template, assets, mid_t)
    colors = {("#%02x%02x%02x" % rgb) for _count, rgb in frame.getcolors(maxcolors=1_000_000)}
    assert colors - subset, "expected at least one anchor-sprite color outside the template's muted subset"


def test_serious_mode_does_not_recolor_the_anchor(nes_desk_dir):
    """Rendering the same anchor scene in serious_mode must keep the exact
    same anchor skin/hair colors (only the pose sprite may change, not the
    palette the sprite is drawn in); regression for the review's point 2
    (the old code re-quantized the *whole* frame to serious_colors)."""
    template = load_template(nes_desk_dir)
    assets = load_channel_assets("8bitnews-us")

    normal_script = dict(BUILTIN_SCRIPT, serious_mode=False)
    serious_script = dict(BUILTIN_SCRIPT, serious_mode=True)
    timeline = builtin_timeline()
    s1 = next(s for s in timeline.scenes if s.scene_id == "S1")
    mid_t = (s1.start_s + s1.end_s) / 2

    normal_frame = render_frame(normal_script, timeline, template, assets, mid_t)
    serious_frame = render_frame(serious_script, timeline, template, assets, mid_t)

    # The anchor's own pixels are the same in both modes (the pose is the
    # same calm one; nothing re-quantizes the sprite).
    cfg = template.data["studio"]["anchor"]
    w, h = assets.anchor.canvas[0] * cfg["scale"], assets.anchor.canvas[1] * cfg["scale"]
    box = (cfg["x"], cfg["y"], cfg["x"] + w, cfg["y"] + h)
    opaque = np.asarray(assets.anchor.bodies["normal"].resize((w, h), Image.NEAREST))[..., 3] > 0
    for layer in template.data["studio"]["layers"]:  # the desk in front of the anchor takes the template's colors
        if layer.get("front"):
            front = template.load_asset_image(layer["file"]).convert("RGBA")
            opaque &= np.asarray(front.crop((box[0] - layer["x"], box[1] - layer["y"],
                                             box[2] - layer["x"], box[3] - layer["y"])))[..., 3] == 0
    normal_px = np.asarray(normal_frame.convert("RGB").crop(box))[opaque]
    serious_px = np.asarray(serious_frame.convert("RGB").crop(box))[opaque]
    assert (normal_px == serious_px).all()
    anchor_colors = {"#%02x%02x%02x" % tuple(c) for c in normal_px}
    assert anchor_colors - set(template.palette(serious=True).hex_colors), "anchor drawn only in serious colors"
