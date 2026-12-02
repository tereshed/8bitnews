"""Two things the series episode needs (owner and coordinator, 01.12.2026, after
the pilot build of episode 1):

- `format.serious_look: false` -- serious mode keeps the colors: every epoch of
  the series has its own visual set, and a whole grey-blue episode looks like
  mass-produced content. The voice's serious pace and the missing music and
  transition sounds stay. Without the field (both news channels) serious mode
  looks as it always did (tests/test_vertical_unchanged.py holds that).
- the anchor shot's plates on the desk (owner, 02.12.2026, after watching
  episode 1: the big series caption on the desk was too much text, the plates
  covered the screen): with `studio.anchor_plates` the title and the source go
  on the desk under the anchor and the screen, centered, and nothing else is
  written there."""
import io
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
import yaml
from PIL import Image

from studio.build import build_package, check_plate_text
from studio.channel_assets import load_channel_assets
from studio.engine import content_plate_boxes, render_frame, scene_palette
from studio.errors import BuildError
from studio.frame import SCALE, VERTICAL, WIDE, serious_look
from studio.openrouter import ImageReply, JsonReply
from studio.paths import TEMPLATES_DIR
from studio.quantize import quantize
from studio.scene_images import FINDINGS, generate_scene_images, load_style
from studio.template_pkg import load_template
from studio.timeline import uniform_timeline

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
SHORT = FIXTURES_DIR / "scripts" / "short.json"
SERIES = {"id": "gaza", "episode": 1}


def _serious(script: dict, **extra) -> dict:
    return dict(script, serious_mode=True, serious_reason="A test of serious mode.", **extra)


def _picture(w: int, h: int, seed: int) -> Image.Image:
    """Bright, saturated detail (integer arithmetic only)."""
    x, y = np.arange(w)[None, :], np.arange(h)[:, None]
    channels = np.broadcast_arrays((x * 5 + seed * 40) % 256, (y * 3 + 128) % 256, ((x + y) * 2 + seed * 90) % 256)
    return Image.fromarray(np.stack(channels, axis=2).astype(np.uint8))


def _channels(tmp: Path, src: Path, channel: str, **fmt) -> Path:
    d = tmp / "channels"
    shutil.copytree(src, d)
    path = d / channel / "channel.yaml"
    profile = yaml.safe_load(path.read_text())
    profile["format"].update(fmt)
    path.write_text(yaml.safe_dump(profile, allow_unicode=True))
    return d


# --- format.serious_look ---------------------------------------------------------


@pytest.mark.parametrize("fmt, look", [({}, True), ({"serious_look": True}, True), ({"serious_look": False}, False)])
def test_serious_look_is_true_unless_the_channel_says_false(fmt, look):
    assert serious_look({"format": fmt}) is look


@pytest.mark.parametrize("value", ["false", 0, None])
def test_serious_look_is_a_boolean(value):
    with pytest.raises(BuildError, match="format.serious_look"):
        serious_look({"format": {"serious_look": value}})


class Client:
    def __init__(self):
        self.prompts = []

    def generate_image(self, model, prompt, aspect_ratio, images=(), variant=0):
        self.prompts.append(prompt)
        buf = io.BytesIO()
        _picture(768, 1344, len(self.prompts)).save(buf, "PNG")
        return ImageReply(buf.getvalue(), 0.04, False, model)

    def ask_json(self, model, prompt, images=()):
        return JsonReply({k: False for k in FINDINGS}, 0.001, False, model)


def test_without_the_serious_look_a_serious_script_asks_for_pictures_as_in_normal_mode(tmp_path):
    template = load_template(TEMPLATES_DIR / "nes-desk")
    style = load_style("8bitnews-us", VERTICAL)
    script = json.loads(SHORT.read_text())
    prompts = {}
    for name, s, kwargs in (("normal", script, {}), ("serious", _serious(script), {}),
                            ("serious_kept_colors", _serious(script), {"serious_look": False})):
        client = Client()
        generate_scene_images(s, template, "8bitnews-us", tmp_path / name, client, **kwargs)
        prompts[name] = client.prompts
    assert all(style["serious"] in p for p in prompts["serious"])  # the default, as before
    assert not any(style["serious"] in p for p in prompts["serious_kept_colors"])
    assert prompts["serious_kept_colors"] == prompts["normal"]


@pytest.mark.parametrize("template_name", ["nes-desk", "nes-desk-wide"])
def test_without_the_serious_look_a_serious_frame_is_drawn_in_normal_colors(tmp_path, template_name):
    """The studio and the scene pictures: the same pixels as in normal mode (the
    ES anchor m1 has one pose for both), muted ones with the serious look."""
    template = load_template(TEMPLATES_DIR / template_name)
    assets = load_channel_assets("8bitnews-es", "m1")
    script = json.loads(SHORT.read_text())
    for sid in ("S2", "S3"):
        _picture(*template.frame.size, seed=int(sid[1])).resize((1344, 1344)).save(tmp_path / f"{sid}.png")
    timeline = uniform_timeline(script)
    for scene in timeline.scenes:
        t = (scene.start_s + scene.end_s) / 2
        normal = np.asarray(render_frame(script, timeline, template, assets, t, tmp_path))
        kept = np.asarray(render_frame(_serious(script), timeline, template, assets, t, tmp_path, serious_look=False))
        muted = np.asarray(render_frame(_serious(script), timeline, template, assets, t, tmp_path))
        assert (kept == normal).all(), scene.scene_id
        assert not (muted == normal).all(), scene.scene_id


@pytest.fixture(scope="module")
def serious_builds(tmp_path_factory):
    """A serious short.json with bright pictures on the 9:16 test channel (it has
    nes-desk, whose transitions have sounds), with the serious look and without."""
    tmp = tmp_path_factory.mktemp("serious-look")
    script = _serious(json.loads(SHORT.read_text()))
    (tmp / "script.json").write_text(json.dumps(script, indent=2))
    assets = tmp / "assets"
    assets.mkdir()
    for i, sid in enumerate(("S2", "S3")):
        _picture(768, 1344, seed=i).save(assets / f"{sid}.png")
    out = {}
    for name, fmt in (("muted", {}), ("kept", {"serious_look": False})):
        channels = _channels(tmp / name, FIXTURES_DIR / "channels", "8bitnews-us", **fmt)
        path = build_package(tmp / "script.json", "8bitnews-us", tmp / name / "out", channels_dir=channels,
                             tts_name="stub", assets_dir=assets)
        out[name] = {"dir": tmp / name / "out", "package": json.loads(path.read_text())}
    out["assets"] = assets
    return out


def test_without_the_serious_look_serious_mode_still_sets_the_pace_and_leaves_out_the_sounds(serious_builds):
    muted, kept = serious_builds["muted"], serious_builds["kept"]
    assert kept["package"]["validate"]["passed"] and muted["package"]["validate"]["passed"]
    timelines = [json.loads((b["dir"] / "timeline.json").read_text()) for b in (muted, kept)]
    assert timelines[0] == timelines[1] and timelines[1]["sfx"] == []  # the serious pace; no transition sound
    for build in (muted, kept):
        assert any("transition sounds were left out" in n for n in build["package"]["notes"])
    assert any("format.serious_look is false" in n for n in kept["package"]["notes"])
    assert not any("serious_look" in n for n in muted["package"]["notes"])


def test_without_the_serious_look_the_pictures_keep_their_colors(serious_builds):
    template = load_template(TEMPLATES_DIR / "nes-desk")
    muted_colors = {tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in template.data["palette"]["serious_colors"]}
    covers = {name: np.asarray(Image.open(serious_builds[name]["dir"] / "cover.png").convert("RGB"))[::SCALE, ::SCALE]
              for name in ("muted", "kept")}
    assert {tuple(p) for p in covers["muted"][:300].reshape(-1, 3)} <= muted_colors  # the picture, above the title
    # cover.frame S1, an anchor scene without its own picture: the cover is S2's picture, in its own colors
    own = np.asarray(quantize(Image.open(serious_builds["assets"] / "S2.png"), scene_palette(template, False, "x"),
                              *VERTICAL.size))
    assert len({tuple(p) for p in covers["kept"][:300].reshape(-1, 3)} - muted_colors) > 1000
    assert (covers["kept"][:300] == own[:300]).all()  # above the title plate and the AI line


# --- the anchor shot's plates on the desk ---------------------------------------------


def test_an_anchor_shot_whose_plates_do_not_fit_the_desk_stops_the_build_before_tts():
    wide = load_template(TEMPLATES_DIR / "nes-desk-wide")
    script = json.loads(SHORT.read_text())
    anchor = next(s for s in script["scenes"] if s["shot"] == "anchor")
    one_line_each = dict(anchor, on_screen_text="1897 · Basilea", source_plate="Fuente: JVL")
    check_plate_text(dict(script, scenes=[one_line_each]), wide)  # 2 lines in all: they fit
    two_and_one = dict(one_line_each, on_screen_text="Hogar judío por derecho público")
    with pytest.raises(BuildError, match=f"anchor scene {anchor['id']}: on_screen_text and source_plate stacked are "
                                         "72 px high, studio.anchor_plates of template 'nes-desk-wide' holds 52"):
        check_plate_text(dict(script, scenes=[two_and_one]), wide)
    # the same text on a scene shot has the whole top of the frame
    check_plate_text(dict(script, scenes=[dict(two_and_one, shot="scene")]), wide)


def test_a_late_title_does_not_move_the_source_plate_on_the_desk():
    """The title appears 0.15 s into a scene (`title-appear`); on the desk the
    source above it is already where it stays."""
    wide = load_template(TEMPLATES_DIR / "nes-desk-wide")
    font = load_channel_assets("8bitnews-es").font(8 * wide.text_scale)
    scene = {"shot": "anchor", "on_screen_text": "1897 · Basilea", "source_plate": "Fuente: JVL"}
    alone = content_plate_boxes(scene, {"source_plate"}, wide, font)["source_plate"][0]
    both = content_plate_boxes(scene, {"source_plate", "scene_title"}, wide, font)
    assert alone == both["source_plate"][0]
    desk = wide.data["studio"]["anchor_plates"]["rect"]
    assert both["source_plate"][0]["y"] == desk["y"] and both["scene_title"][0]["y"] + both["scene_title"][0]["h"] == \
        desk["y"] + desk["h"]  # 1 + 1 lines fill the desk's 52 px exactly


@pytest.fixture(scope="module")
def episode_build(tmp_path_factory):
    """A serious episode script (`series` gaza 1) on the series' test channel:
    16:9, srt_only, serious_look false."""
    tmp = tmp_path_factory.mktemp("episode")
    script = _serious(json.loads(SHORT.read_text()), series=SERIES)
    (tmp / "script.json").write_text(json.dumps(script, indent=2))
    assets = tmp / "assets"
    assets.mkdir()
    for i, sid in enumerate(("S2", "S3")):
        _picture(1344, 756, seed=i).save(assets / f"{sid}.png")
    path = build_package(tmp / "script.json", "8bitnews-es", tmp / "out", channels_dir=FIXTURES_DIR / "channels-wide",
                         tts_name="stub", anchor_id="m1", assets_dir=assets)
    return {"dir": tmp / "out", "package": json.loads(path.read_text()), "script": script, "assets": assets}


def test_an_anchor_shot_has_its_plates_on_the_desk_and_nothing_over_the_screen(episode_build):
    """What ships: on an anchor shot nothing is drawn over the screen's picture
    and the plates are on the desk; on a scene shot they are centered across
    the top of the frame."""
    from studio.timeline import load_timeline

    out, package, script = episode_build["dir"], episode_build["package"], episode_build["script"]
    assert package["validate"]["passed"], [c for c in package["validate"]["checks"] if not c["ok"]]
    wide = load_template(TEMPLATES_DIR / "nes-desk-wide")
    assets = load_channel_assets("8bitnews-es", "m1")
    font = assets.font(8 * wide.text_scale)
    timeline = load_timeline(out / "timeline.json")
    desk = wide.data["studio"]["anchor_plates"]["rect"]
    screen = wide.data["studio"]["screen"]
    scenes = {s["id"]: s for s in script["scenes"]}
    anchors_seen = 0
    for kf in json.loads((out / "timeline.json").read_text())["keyframes"]:
        if kf["kind"] != "mid":
            continue
        scene = scenes[kf["scene_id"]]
        shipped = np.asarray(Image.open(out / kf["path"]).convert("RGB"))[::SCALE, ::SCALE]
        boxes = content_plate_boxes(scene, {"scene_title", "source_plate"} & {
            n for n, f in (("scene_title", "on_screen_text"), ("source_plate", "source_plate")) if scene.get(f)}, wide, font)
        if scene["shot"] == "anchor":
            anchors_seen += 1
            picture = np.asarray(render_frame(dict(script, scenes=[dict(s, on_screen_text="", source_plate="")
                                                                   for s in script["scenes"]]),
                                              timeline, wide, assets, kf["t_s"], episode_build["assets"], False,
                                              serious_look=False))
            sy, sx = slice(screen["y"], screen["y"] + screen["h"]), slice(screen["x"], screen["x"] + screen["w"])
            assert (shipped[sy, sx] == picture[sy, sx]).all(), kf["path"]  # no plate over the screen
            for box, _lines in boxes.values():
                assert box["y"] >= desk["y"] and box["y"] + box["h"] <= desk["y"] + desk["h"], kf["path"]
        for box, _lines in boxes.values():
            assert abs(2 * box["x"] + box["w"] - WIDE.logical_w) <= 1, kf["path"]
    assert anchors_seen >= 2


def test_the_series_profile_keeps_the_colors_and_passes_the_channel_schema():
    import jsonschema

    from studio import repo
    from studio.frame import burns_subtitles, channel_frame

    root = repo.repo_root()
    profile = repo.load_channel_profile("8bitnews-es", channels_dir=root / "series" / "gaza" / "channels")
    jsonschema.Draft202012Validator(json.loads((root / "channels" / "channel.schema.json").read_text())).validate(profile)
    assert profile["format"]["serious_look"] is False and not serious_look(profile)
    assert channel_frame(profile) is WIDE and not burns_subtitles(profile)
    news = repo.load_channel_profile("8bitnews-es")
    assert "serious_look" not in news["format"] and serious_look(news)
