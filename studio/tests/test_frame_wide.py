"""The 16:9 frame of the series episode (owner, 01.12.2026; studio/studio/frame.py):
the channel's `format.aspect` chooses the frame (480x270 logical, 1920x1080 out),
the template is drawn for it (nes-desk-wide), its text is twice the 9:16 size,
the subtitles stay off the anchor, the cover is a 16:9 thumbnail, the safe zones
and the picture style are the frame's own files, and pictures are asked for in
16:9. The 9:16 output staying byte for byte what it was is
tests/test_vertical_unchanged.py."""
import io
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from studio.build import _resolve_template_dir, build_package, check_narration_length
from studio.builtin_script import BUILTIN_SCRIPT, builtin_timeline
from studio.channel_assets import anchor_ids, load_channel_assets
from studio.constants import FONT_PX
from studio.engine import (
    _compose_anchor_sprite,
    ai_label_box,
    ai_label_font,
    content_plate_boxes,
    render_frame,
    scene_palette,
    subtitle_box,
)
from studio.errors import BuildError, TemplateValidationError
from studio.frame import SCALE, VERTICAL, WIDE, channel_frame, frame_format
from studio.openrouter import ImageReply, JsonReply, OpenRouterClient
from studio.paths import TEMPLATES_DIR
from studio.quantize import quantize
from studio.safe_zones import common_safe_rect, load_safe_zones, rect_within
from studio.scene_images import FINDINGS, generate_scene_images
from studio.subtitles import cue_lines
from studio.template_pkg import load_template
from studio.validate import _visible_anchor, validate_template

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
WIDE_CHANNELS = FIXTURES_DIR / "channels-wide"
SHORT = FIXTURES_DIR / "scripts" / "short.json"


@pytest.fixture
def wide():
    return load_template(TEMPLATES_DIR / "nes-desk-wide")


def _png(size, color) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


def _landscape_picture(seed: int) -> Image.Image:
    """A 16:9 picture with detail everywhere (a crop or a squeeze would show)."""
    rng = np.random.default_rng(seed)
    small = rng.integers(0, 256, (9, 16, 3), dtype=np.uint8)
    return Image.fromarray(small).resize((1344, 756), Image.NEAREST)


# --- the frame --------------------------------------------------------------


def test_the_aspect_chooses_the_frame():
    assert frame_format("16:9") is WIDE and (WIDE.size, WIDE.output_size) == ((480, 270), (1920, 1080))
    assert frame_format("9:16") is VERTICAL and (VERTICAL.size, VERTICAL.output_size) == ((270, 480), (1080, 1920))
    assert WIDE.output_w == WIDE.logical_w * SCALE == 1920
    assert channel_frame({"format": {"aspect": "16:9"}}) is WIDE
    assert channel_frame({"format": {}}) is VERTICAL  # a profile without format.aspect is the 9:16 there always was


@pytest.mark.parametrize("aspect", ["4:3", "16x9", "", None, 16])
def test_an_unknown_aspect_is_a_readable_error(aspect):
    with pytest.raises(BuildError, match=r"is not a frame the studio draws: it knows 9:16 and 16:9"):
        frame_format(aspect)


def _wide_channels(tmp_path: Path, **fmt) -> Path:
    d = tmp_path / "channels"
    shutil.copytree(WIDE_CHANNELS, d)
    path = d / "8bitnews-es" / "channel.yaml"
    import yaml

    profile = yaml.safe_load(path.read_text())
    profile["format"].update(fmt)
    path.write_text(yaml.safe_dump(profile))
    return d


def test_a_channel_with_an_unknown_aspect_fails_the_build_before_anything_is_made(tmp_path):
    with pytest.raises(BuildError, match=r"aspect '4:3' is not a frame the studio draws"):
        build_package(SHORT, "8bitnews-es", tmp_path / "out", channels_dir=_wide_channels(tmp_path, aspect="4:3"),
                      tts_name="stub")
    assert not list((tmp_path / "out").iterdir())


def test_a_template_for_another_frame_fails_the_build(tmp_path):
    with pytest.raises(BuildError, match=r"'nes-desk' is drawn for a 9:16 frame, channel 8bitnews-es's format.aspect is 16:9"):
        build_package(SHORT, "8bitnews-es", tmp_path / "out", channels_dir=WIDE_CHANNELS, template_dir_arg="nes-desk",
                      tts_name="stub")
    with pytest.raises(BuildError, match=r"'nes-desk-wide' is drawn for a 16:9 frame, channel 8bitnews-us's format.aspect is 9:16"):
        build_package(SHORT, "8bitnews-us", tmp_path / "out", channels_dir=FIXTURES_DIR / "channels",
                      template_dir_arg="nes-desk-wide", tts_name="stub")


def test_the_series_channel_gets_the_wide_template():
    import yaml

    from studio.pick import pick

    profile = yaml.safe_load((WIDE_CHANNELS / "8bitnews-es" / "channel.yaml").read_text())
    script = json.loads(SHORT.read_text())
    assert _resolve_template_dir(None, script, profile) == TEMPLATES_DIR / "nes-desk-wide"
    assert pick(script, profile, []).template == "nes-desk-wide"
    assert pick(dict(script, serious_mode=True, serious_reason="war"), profile, []).template == "nes-desk-wide"


# --- the template -------------------------------------------------------------


@pytest.mark.parametrize("channel", ["8bitnews-es", "8bitnews-us"])
def test_nes_desk_wide_is_a_valid_16x9_template(wide, channel):
    validate_template(wide.dir, channel)
    assert wide.frame is WIDE


def test_the_wide_assets_are_drawn_by_the_generator_and_licensed(wide):
    for rel in wide.data["assets"]:
        assert Image.open(wide.asset_path(rel)).size == WIDE.size
    license_text = (wide.dir / "assets" / "LICENSE.txt").read_text()
    assert "generate_assets.py" in license_text and "CC0-1.0" in license_text
    assert "assets/LICENSE.txt" in wide.data["license_note"]


def test_text_is_twice_the_vertical_size(wide):
    """A 16:9 frame is 480 logical pixels across a phone held upright, 9:16 is
    270: text twice as large reads at least as large (owner, 01.12.2026). Not
    the AI line: small, in the corner (owner, 02.12.2026: «Voz IA много места
    занимает и отвлекает»)."""
    desk = load_template(TEMPLATES_DIR / "nes-desk")
    assets = load_channel_assets("8bitnews-es")
    assert wide.text_scale == 2 * desk.text_scale == 2
    wide_sub, desk_sub = wide.data["subtitles"]["style"], desk.data["subtitles"]["style"]
    assert wide_sub["font_scale"] == 2 * desk_sub["font_scale"] == 4
    assert subtitle_box(wide, assets, "Los hechos")[2] == 4
    scene = {"on_screen_text": "La partición de 1947", "source_plate": "Fuente: ONU, resolución 181"}
    font = assets.font(FONT_PX * wide.text_scale)
    title, lines = content_plate_boxes(scene, {"scene_title"}, wide, font)["scene_title"]
    assert font.size == 16 and title["h"] == len(lines) * 20 + 4  # every row twice nes-desk's 10 px
    strip = ai_label_box(wide, assets.labels.line(True), ai_label_font(wide, assets))
    assert strip["h"] == ai_label_box(desk, assets.labels.line(True), assets.font(FONT_PX))["h"]
    safe = common_safe_rect("8bitnews-es", WIDE)
    assert strip["x"] + strip["w"] == safe["x"] + safe["w"] and strip["y"] + strip["h"] == safe["y"] + safe["h"]


def test_plates_hold_20_characters_a_line_and_never_cover_an_anchor_or_the_screen(wide):
    """The widest the plates get (series/gaza/rules.md takes the limit from
    here): 20 characters a line, the title and the source 2 lines each. On a
    scene shot they are centered across the frame; on an anchor shot they sit
    on the desk (studio.anchor_plates), where no pixel of any anchor of either
    channel shows and clear of the screen (owner, 02.12.2026: «надписи наезжают
    на блоки»)."""
    from studio.engine import plate_lines, plate_max_lines

    assert len(plate_lines(wide, "scene_title", "x" * 20)) == 1 and len(plate_lines(wide, "scene_title", "x" * 21)) == 2
    assert plate_lines(wide, "source_plate", "Fuente: ONU, resolución 181") == ["Fuente: ONU,", "resolución 181"]
    assert (plate_max_lines(wide, "scene_title"), plate_max_lines(wide, "source_plate")) == (2, 2)
    font = load_channel_assets("8bitnews-es").font(FONT_PX * wide.text_scale)
    scene = {"on_screen_text": "La partición de 1947", "source_plate": "Fuente: ONU, resolución 181"}
    for name, (box, _lines) in content_plate_boxes(dict(scene, shot="scene"), {"scene_title", "source_plate"},
                                                   wide, font).items():
        assert abs(2 * box["x"] + box["w"] - WIDE.logical_w) <= 1, name  # centered across the frame
    desk = wide.data["studio"]["anchor_plates"]["rect"]
    screen = wide.data["studio"]["screen"]
    for text in ({"on_screen_text": "x" * 20 + " " + "y" * 20}, {"on_screen_text": "1897", "source_plate": "Fuente: JVL"}):
        shown = {"scene_title"} | ({"source_plate"} if "source_plate" in text else set())
        for name, (box, _lines) in content_plate_boxes(dict(text, shot="anchor"), shown, wide, font).items():
            assert rect_within(box, desk), (text, name)
            assert abs(2 * box["x"] + box["w"] - WIDE.logical_w) <= 1, name
            assert box["y"] > screen["y"] + screen["h"] + 2, name  # under the screen and its border
    for channel in ("8bitnews-es", "8bitnews-us"):
        for anchor_id in anchor_ids(channel):
            shown = np.asarray(_visible_anchor(wide.dir, wide.data, load_channel_assets(channel, anchor_id).anchor, WIDE))
            assert not shown[desk["y"]:desk["y"] + desk["h"], desk["x"]:desk["x"] + desk["w"]].any(), (channel, anchor_id)


def test_a_layer_drawn_for_another_frame_is_refused(wide, tmp_path):
    d = tmp_path / "nes-desk-wide"
    shutil.copytree(wide.dir, d)
    Image.new("RGBA", VERTICAL.size, (0, 0, 0, 0)).save(d / "assets" / "desk.png")
    with pytest.raises(TemplateValidationError, match=r"studio.layers\[1\] \(assets/desk.png\) is 270x480 at \(0, 0\): "
                                                       r"it does not fit the 480x270 frame of a 16:9 template"):
        validate_template(d, "8bitnews-es")


@pytest.mark.parametrize("edit, problem", [
    (lambda d: d.update(text_scale=1), "text_scale 1: a 16:9 frame needs at least 2"),
    (lambda d: d["subtitles"].update(drawn=True, style=dict(d["subtitles"]["style"], font_scale=2)),
     "subtitles.style.font_scale 2: a 16:9 frame needs at least 4"),
    (lambda d: d["studio"]["anchor_plates"]["rect"].update(y=120), "studio.anchor_plates.rect .* covers anchor m1"),
    (lambda d: d["studio"]["anchor_plates"]["rect"].update(y=150), "studio.anchor_plates.rect .* overlaps the screen"),
    (lambda d: d["studio"]["anchor_plates"]["rect"].update(y=200), "studio.anchor_plates.rect .* overlaps the AI line"),
    (lambda d: d["studio"]["anchor_plates"]["rect"].update(h=40), "studio.anchor_plates.rect h=40 is too low"),
    (lambda d: d["studio"]["anchor_plates"]["rect"].update(x=80, w=320), "narrower than plates.scene_title.rect"),
    (lambda d: d.update(aspect="4:3"), "schema: aspect"),
])
def test_the_validator_holds_a_wide_template_to_its_frame(wide, tmp_path, edit, problem):
    d = tmp_path / "nes-desk-wide"
    shutil.copytree(wide.dir, d)
    data = json.loads((d / "template.json").read_text())
    edit(data)
    (d / "template.json").write_text(json.dumps(data))
    with pytest.raises(TemplateValidationError, match=problem):
        validate_template(d, "8bitnews-es")


def test_safe_zones_are_the_frames_own(wide):
    for frame, name in ((VERTICAL, "safe_zones.json"), (WIDE, "safe_zones.16x9.json")):
        zones = load_safe_zones("8bitnews-es", frame)
        assert (zones["frame"]["w"], zones["frame"]["h"]) == frame.size and frame.channel_file("safe_zones") == name
        assert rect_within(zones["common_safe_rect"], {"x": 0, "y": 0, "w": frame.logical_w, "h": frame.logical_h})
    # SMPTE ST 2046-1 safe title: 90% of the width and height, centered
    assert common_safe_rect("8bitnews-es", WIDE) == {"x": 24, "y": 14, "w": 432, "h": 242}


def test_a_channel_without_the_frames_safe_zones_is_named(tmp_path, monkeypatch):
    from studio import safe_zones

    (tmp_path / "no-wide").mkdir()
    shutil.copy(safe_zones.channel_dir("8bitnews-es") / "safe_zones.json", tmp_path / "no-wide")
    monkeypatch.setattr(safe_zones, "channel_dir", lambda channel_id: tmp_path / channel_id)
    assert common_safe_rect("no-wide", VERTICAL)
    with pytest.raises(FileNotFoundError, match=r"no safe zones for the 16:9 frame"):
        common_safe_rect("no-wide", WIDE)


# --- frames ----------------------------------------------------------------------


def test_every_frame_is_480x270(wide):
    assets = load_channel_assets("8bitnews-us")
    timeline = builtin_timeline(subtitle_style=wide.data["subtitles"]["style"])
    for t in (0.0, 1.0, 3.5, 6.0, timeline.duration_s - 0.01, timeline.duration_s + 1):
        assert render_frame(BUILTIN_SCRIPT, timeline, wide, assets, t).size == WIDE.size


def test_an_anchor_shots_plate_is_drawn_where_the_desk_rect_puts_it(wide, tmp_path):
    """The pixels follow `studio.anchor_plates`, not the plate's own rect: on a
    desk rect that doesn't line up with the plates' rects, the title is drawn
    centered on the desk rect."""
    d = tmp_path / "nes-desk-wide"
    shutil.copytree(wide.dir, d)
    data = json.loads((d / "template.json").read_text())
    data["studio"]["anchor_plates"]["rect"].update(x=24, w=400)
    (d / "template.json").write_text(json.dumps(data))
    moved = load_template(d)
    assets = load_channel_assets("8bitnews-es", "m1")
    timeline = builtin_timeline(subtitle_style=moved.data["subtitles"]["style"])
    s1 = timeline.scenes[0]
    t = (s1.start_s + s1.end_s) / 2
    scene = BUILTIN_SCRIPT["scenes"][0]
    box, _lines = content_plate_boxes(scene, {"scene_title"}, moved, assets.font(FONT_PX * moved.text_scale))["scene_title"]
    assert 2 * box["x"] + box["w"] == 2 * 24 + 400  # centered on the desk rect, not on the plate's (x 73, w 334)
    frame = np.asarray(render_frame(BUILTIN_SCRIPT, timeline, moved, assets, t, burn_subtitles=False))
    rows = slice(box["y"], box["y"] + box["h"])
    assert (frame[rows, box["x"]] == (0, 0, 0)).all()  # the plate's black edge columns, both of them, are there
    assert (frame[rows, box["x"] + box["w"] - 1] == (0, 0, 0)).all()
    assert (frame[rows, box["x"] - 1] != (0, 0, 0)).any(axis=1).all()  # and the desk just outside them
    assert (frame[rows, box["x"] + box["w"]] != (0, 0, 0)).any(axis=1).all()


@pytest.mark.parametrize("anchor_id", anchor_ids("8bitnews-es"))
def test_nothing_covers_the_anchor_where_the_desk_leaves_them_in_view(wide, anchor_id):
    """Every anchor pixel in view on an anchor shot with its title up is the
    sprite's: the plates stay off the anchor, not only off the face. (The
    template draws no subtitles: `subtitles.drawn` false.)"""
    assets = load_channel_assets("8bitnews-es", anchor_id)
    timeline = builtin_timeline(subtitle_style=wide.data["subtitles"]["style"])
    s1 = timeline.scenes[0]
    cue = s1.subtitles[0]
    t = (cue.start_s + cue.end_s) / 2
    frame = np.asarray(render_frame(BUILTIN_SCRIPT, timeline, wide, assets, t, burn_subtitles=False))
    sprite = _compose_anchor_sprite(assets, "normal", "closed" if assets.anchor.is_blinking(t) else "open",
                                    assets.anchor.mouth_level_for_volume(s1.volume_at(t)))
    cfg = wide.data["studio"]["anchor"]
    want = np.zeros((*WIDE.size[::-1], 4), np.uint8)
    want[cfg["y"]:cfg["y"] + sprite.height, cfg["x"]:cfg["x"] + sprite.width] = np.asarray(sprite)
    shown = (np.asarray(_visible_anchor(wide.dir, wide.data, assets.anchor, WIDE)) == 255) & (want[:, :, 3] == 255)
    assert shown.sum() > 5000
    assert (frame[shown] == want[shown][:, :3]).all()


def test_a_long_word_drops_the_subtitle_one_step_not_to_the_smallest_font():
    assert cue_lines(["administración"], 12, 4) == (3, ["administración"])  # 16 a line at 24 px
    assert cue_lines(["internacionalización"], 12, 4) == (2, ["internacionalización"])  # 24 a line at 16 px
    assert cue_lines(["administration", "said"], 12, 2) == (1, ["administration said"])  # 9:16 as before


# --- pictures --------------------------------------------------------------------


class Client:
    """Draws `pictures` in turn (PNG bytes); every check passes."""

    def __init__(self, pictures):
        self.pictures = list(pictures)
        self.prompts, self.aspects = [], []

    def generate_image(self, model, prompt, aspect_ratio, images=(), variant=0):
        self.prompts.append(prompt)
        self.aspects.append(aspect_ratio)
        return ImageReply(self.pictures.pop(0) if self.pictures else _png((1344, 768), (90, 120, 200)), 0.04, False, model)

    def ask_json(self, model, prompt, images=()):
        return JsonReply({k: False for k in FINDINGS}, 0.001, False, model)


def _screen_script():
    script = json.loads(SHORT.read_text())
    script["scenes"][0]["visual"] = "The anchor at the desk; on the screen: a map of the Gaza Strip coast."
    return script


def test_a_wide_template_asks_for_16x9_pictures_in_the_16x9_style(wide, tmp_path):
    from studio.scene_images import load_style

    client = Client([])
    _dir, report = generate_scene_images(_screen_script(), wide, "8bitnews-es", tmp_path, client)
    assert client.aspects and set(client.aspects) == {"16:9"}  # the scenes and the 208x117 screen behind the anchor
    style = load_style("8bitnews-es", WIDE)
    for prompt in client.prompts:
        assert "horizontal 16:9" in prompt and "9:16" not in prompt and style["top_room"] in prompt
    assert "top two fifths" in style["top_room"] and not any(s["fallback"] for s in report.scenes)


def test_a_picture_turned_the_other_way_is_drawn_again(wide, tmp_path):
    client = Client([_png((768, 1344), (200, 80, 80)), _png((1344, 768), (80, 200, 80))])
    script = json.loads(SHORT.read_text())
    _dir, report = generate_scene_images(script, wide, "8bitnews-es", tmp_path, client)
    first = report.scenes[0]
    assert first["attempts"][0]["unusable"] == "image (768, 1344), not 16:9"
    assert first["accepted"] == f"images/attempts/{first['id']}-1.png" and not first["fallback"]


def test_the_image_budget_comes_from_the_environment(monkeypatch, tmp_path):
    """STUDIO_IMAGE_BUDGET_USD: 2 by default, 6 for an episode (studio/README.md)."""
    import base64

    monkeypatch.delenv("STUDIO_IMAGE_BUDGET_USD", raising=False)
    assert OpenRouterClient(api_key="k", cache_dir=tmp_path).max_cost_usd == 2.0
    monkeypatch.setenv("STUDIO_IMAGE_BUDGET_USD", "6")
    url = "data:image/png;base64," + base64.b64encode(_png((4, 4), (0, 0, 0))).decode()
    reply = {"choices": [{"message": {"content": "", "images": [{"image_url": {"url": url}}]}}], "usage": {"cost": 2.5}}
    client = OpenRouterClient(api_key="k", cache_dir=tmp_path, transport=lambda *a: reply)
    assert client.max_cost_usd == 6.0
    for n in range(3):  # $0, $2.50, $5.00 spent before each: under $6
        client.generate_image("model", f"picture {n}", "16:9")
    with pytest.raises(BuildError, match=r"image budget exhausted \(\$7.5000 of \$6.00\)"):
        client.generate_image("model", "picture 3", "16:9")


# --- a whole 16:9 build -------------------------------------------------------------


@pytest.fixture(scope="module")
def wide_package(tmp_path_factory):
    """short.json for the series channel (16:9, nes-desk-wide), presented by the
    series' one anchor (--anchor m1), with 16:9 pictures for its scene shots."""
    tmp = tmp_path_factory.mktemp("wide-build")
    assets = tmp / "assets"
    assets.mkdir()
    for i, sid in enumerate(("S2", "S3")):
        _landscape_picture(i).save(assets / f"{sid}.png")
    package_path = build_package(SHORT, "8bitnews-es", tmp / "out", channels_dir=WIDE_CHANNELS, tts_name="stub",
                                 anchor_id="m1", assets_dir=assets)
    return {"out_dir": tmp / "out", "package": json.loads(package_path.read_text()), "assets": assets}


def test_the_wide_build_passes_every_check(wide_package):
    package = wide_package["package"]
    failed = [c for c in package["validate"]["checks"] if not c["ok"]]
    assert package["validate"]["passed"], failed
    notes = {c["id"]: c["note"] for c in package["validate"]["checks"]}
    assert notes["format"] == "1920x1080 30fps H.264+AAC"
    assert notes["keyframes_grid"].endswith("images: 1920x1080, 4x4 grid")
    assert package["template"] == "nes-desk-wide" and package["anchor"] == {"id": "m1", "chosen_by": "argument"}
    assert package["voice"]["voice_id"] == "em_santa"  # the anchor's own voice, the same in every episode


def test_srt_only_draws_no_subtitles_but_writes_the_srt(wide_package, wide):
    """The series channel's format.subtitles is srt_only (owner, 01.12.2026): the
    frames carry no subtitle, subtitles.srt has every word for YouTube's caption
    upload, and the SRT checks still run."""
    from studio.srt import parse_srt
    from studio.timeline import load_timeline

    out, package = wide_package["out_dir"], wide_package["package"]
    cues = parse_srt(out / package["files"]["subtitles"]["path"])
    words = [w for s in json.loads(SHORT.read_text())["scenes"] for w in s["narration"].split()]
    assert cues and [w for c in cues for w in c.text.split()] == words
    checks = {c["id"]: c for c in package["validate"]["checks"]}
    assert checks["subtitles_cover_words"]["ok"] and checks["template_valid"]["ok"]
    assert any("format.subtitles is srt_only" in n for n in package["notes"])
    script = json.loads((out / "script.json").read_text())
    timeline = load_timeline(out / "timeline.json")
    assets = load_channel_assets("8bitnews-es", "m1")
    records = json.loads((out / "timeline.json").read_text())["keyframes"]
    with_cue = 0
    for kf in records:
        shipped = np.asarray(Image.open(out / kf["path"]).convert("RGB"))[::SCALE, ::SCALE]
        bare = np.asarray(render_frame(script, timeline, wide, assets, kf["t_s"], wide_package["assets"], burn_subtitles=False))
        burned = np.asarray(render_frame(script, timeline, wide, assets, kf["t_s"], wide_package["assets"]))
        assert (shipped == bare).all(), kf["path"]
        with_cue += not (bare == burned).all()
    assert with_cue >= 4  # a subtitle would have been drawn on these, and isn't


def test_srt_only_needs_no_room_for_subtitles_in_the_template(wide, tmp_path):
    """For a channel that burns none in, the rules on where the subtitles are
    drawn don't stop the build: here a subtitle rect over the anchor. The
    series template has no room for them at all (its desk holds the anchor
    shot's plates) and says so, `subtitles.drawn` false."""
    assert wide.data["subtitles"]["drawn"] is False
    validate_template(wide.dir, "8bitnews-es")  # the rules on drawn subtitles don't apply to it
    d = tmp_path / "nes-desk-wide"
    shutil.copytree(wide.dir, d)
    data = json.loads((d / "template.json").read_text())
    data["subtitles"]["rect"].update(y=40)
    data["subtitles"]["drawn"] = True
    (d / "template.json").write_text(json.dumps(data))
    validate_template(d, "8bitnews-es", burned_subtitles=False)
    with pytest.raises(TemplateValidationError, match="covers anchor"):
        validate_template(d, "8bitnews-es")


def test_a_channel_that_burns_subtitles_in_cannot_use_a_template_without_room_for_them(tmp_path):
    with pytest.raises(BuildError, match=r"template 'nes-desk-wide' has no room for subtitles in frame"):
        build_package(SHORT, "8bitnews-es", tmp_path / "out", tts_name="stub",
                      channels_dir=_wide_channels(tmp_path, subtitles="burned_in"))


@pytest.mark.parametrize("mode, burns", [("burned_in", True), ("srt_only", False), (None, True)])
def test_format_subtitles_says_whether_they_are_burned_in(mode, burns):
    from studio.frame import burns_subtitles

    fmt = {"aspect": "16:9"} if mode is None else {"aspect": "16:9", "subtitles": mode}
    assert burns_subtitles({"format": fmt}) is burns


def test_an_unknown_subtitles_mode_fails_the_build_before_anything_is_made(tmp_path):
    with pytest.raises(BuildError, match=r"format.subtitles 'open_captions': the studio knows burned_in and srt_only"):
        build_package(SHORT, "8bitnews-es", tmp_path / "out", tts_name="stub",
                      channels_dir=_wide_channels(tmp_path, subtitles="open_captions"))
    assert not list((tmp_path / "out").iterdir())


def test_the_series_profile_passes_the_channel_schema_and_asks_for_this_format():
    """series/gaza/channels/8bitnews-es/channel.yaml (newsroom, PR #78) against
    channels/channel.schema.json, and what studio takes from it."""
    import jsonschema
    import yaml

    from studio import repo
    from studio.frame import burns_subtitles

    root = repo.repo_root()
    profile = repo.load_channel_profile("8bitnews-es", channels_dir=root / "series" / "gaza" / "channels")
    schema = json.loads((root / "channels" / "channel.schema.json").read_text())
    jsonschema.Draft202012Validator(schema).validate(profile)
    assert profile == yaml.safe_load((root / "series/gaza/channels/8bitnews-es/channel.yaml").read_text())
    assert channel_frame(profile) is WIDE and not burns_subtitles(profile)
    assert _resolve_template_dir(None, json.loads(SHORT.read_text()), profile) == TEMPLATES_DIR / "nes-desk-wide"
    assert (profile["format"]["duration_s"]["min"], profile["format"]["duration_s"]["max"]) == (300, 600)


def test_the_wide_video_and_images_are_1920x1080(wide_package):
    out, package = wide_package["out_dir"], wide_package["package"]
    assert (package["render"]["width"], package["render"]["height"]) == (1920, 1080)
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                            "-of", "csv=p=0", str(out / "video.mp4")], capture_output=True, text=True, check=True)
    assert probe.stdout.strip() == "1920,1080"
    for scene in package["scenes"]:
        for kf in scene["keyframes"]:
            assert Image.open(out / kf["path"]).size == (1920, 1080)


def test_the_wide_cover_is_a_16x9_youtube_thumbnail(wide_package):
    """YouTube (help 72431 and thumbnails.set, checked 01.12.2026): 16:9, at least
    640 px across, JPG or PNG, at most 50 MB. 1920x1080 is the frame's own x4 grid."""
    path = wide_package["out_dir"] / wide_package["package"]["files"]["cover"]["path"]
    img = Image.open(path)
    assert img.format == "PNG" and img.size == (1920, 1080) and img.size[0] * 9 == img.size[1] * 16
    assert path.stat().st_size < 50 * 1000 * 1000


def test_a_16x9_picture_fills_the_wide_cover_uncropped(wide_package, wide):
    """cover.frame S1 is an anchor scene without its own picture: the cover shows
    S2's, the whole 16:9 picture on the 480x270 grid, nothing cut off."""
    from studio.build import cover_plate_layout

    package, out = wide_package["package"], wide_package["out_dir"]
    assert package["cover"]["picture"] == "S2"
    script = json.loads(SHORT.read_text())
    assets = load_channel_assets("8bitnews-es", "m1")
    want = np.asarray(quantize(Image.open(wide_package["assets"] / "S2.png"), scene_palette(wide, False, "8bitnews-es"),
                               *WIDE.size))
    got = np.asarray(Image.open(out / "cover.png").convert("RGB"))[::SCALE, ::SCALE]
    area = np.ones(WIDE.size[::-1], bool)
    for box in (cover_plate_layout(script["cover"]["text"], wide, assets, package["cover"]["layout"])[0],
                ai_label_box(wide, assets.labels.cover, ai_label_font(wide, assets))):
        area[box["y"]:box["y"] + box["h"], box["x"]:box["x"] + box["w"]] = False
    assert (got[area] == want[area]).all()


def test_studio_validate_holds_the_package_to_the_channels_frame(wide_package):
    from studio.cli import main

    package_json = str(wide_package["out_dir"] / "package.json")
    assert main(["validate", "--package", package_json, "--channels-dir", str(WIDE_CHANNELS)]) == 0
    # The same package against a 9:16 channel: wrong size everywhere.
    from studio import repo
    from studio.checks import run_checks

    vertical = repo.load_channel_profile("8bitnews-es", channels_dir=FIXTURES_DIR / "channels-wide")
    vertical["format"]["aspect"] = "9:16"
    result = run_checks(wide_package["out_dir"], wide_package["package"], vertical)
    failed = {c["id"]: c["note"] for c in result["checks"] if not c["ok"]}
    assert "expected {'width': 1080, 'height': 1920" in failed["format"]
    assert "1920x1080, expected 1080x1920" in failed["keyframes_grid"]
    assert "drawn for a 16:9 frame, the channel's format.aspect is 9:16" in failed["template_valid"]


def test_studio_takes_an_episode_script_that_names_its_series(tmp_path):
    """The contract (newsroom, PR #78) gives a script with `series` 600 s and 48
    scenes; `studio build` reads it with that contract, without one the news limits."""
    from studio.build import _load_script_validated

    script = json.loads(SHORT.read_text())
    first, *middle, last = script["scenes"]
    scenes = [first] + [dict(s, id=f"S{i + 2}") for i, s in enumerate(middle * 20)] + [dict(last, id="S42")]
    episode = dict(script, scenes=scenes, duration_s=420, series={"id": "gaza", "episode": 1})
    (tmp_path / "episode.json").write_text(json.dumps(episode))
    assert len(_load_script_validated(tmp_path / "episode.json")["scenes"]) == 42
    del episode["series"]
    (tmp_path / "news.json").write_text(json.dumps(episode))
    with pytest.raises(BuildError, match="failed script.schema.json validation"):
        _load_script_validated(tmp_path / "news.json")


def test_an_episode_length_passes_the_series_channels_range():
    """The series' channel.yaml (newsroom) sets duration_s 300-600: a 7-minute
    voice passes the length check that a news channel's 45-65 would stop."""
    series = {"format": {"duration_s": {"min": 300, "max": 600}}}
    check_narration_length(420.0, 1100, series)
    with pytest.raises(BuildError, match="over the channel's 65s"):
        check_narration_length(420.0, 1100, {"format": {"duration_s": {"min": 45, "max": 65}}})
