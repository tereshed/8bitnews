"""Two things the series episode needs (owner and coordinator, 01.12.2026, after
the pilot build of episode 1):

- `format.serious_look: false` -- serious mode keeps the colors: every epoch of
  the series has its own visual set, and a whole grey-blue episode looks like
  mass-produced content. The voice's serious pace and the missing music and
  transition sounds stay. Without the field (both news channels) serious mode
  looks as it always did (tests/test_vertical_unchanged.py holds that).
- the desk caption -- with `subtitles: srt_only` an anchor shot's desk shows
  the series' title and the episode (labels.json `series`, `episode`; script
  `series`) where the subtitles would be, not an empty band."""
import io
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
import yaml
from PIL import Image

from studio.build import build_package, check_desk_caption
from studio.channel_assets import AiLabels, load_channel_assets
from studio.engine import desk_caption_lines, render_frame, scene_palette
from studio.errors import BuildError, TemplateValidationError
from studio.frame import SCALE, VERTICAL, WIDE, serious_look
from studio.openrouter import ImageReply, JsonReply
from studio.paths import TEMPLATES_DIR
from studio.quantize import quantize
from studio.scene_images import FINDINGS, generate_scene_images, load_style
from studio.template_pkg import load_template
from studio.timeline import uniform_timeline
from studio.validate import validate_template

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


# --- the desk caption -----------------------------------------------------------------


def test_the_desk_caption_is_the_series_title_and_the_episode_from_the_labels():
    wide = load_template(TEMPLATES_DIR / "nes-desk-wide")
    labels = load_channel_assets("8bitnews-es").labels
    assert labels.series_caption({"id": "gaza", "episode": 3}) == ["Gaza, historia", "de un conflicto", "Episodio 3"]
    assert desk_caption_lines(wide, labels.series_caption(SERIES)) == ["Gaza, historia", "de un conflicto", "Episodio 1"]
    with pytest.raises(BuildError, match="labels.json has no desk caption for series 'other'"):
        labels.series_caption({"id": "other", "episode": 1})


def test_a_desk_caption_only_where_no_subtitle_is_burned_in_and_only_for_a_series():
    wide, desk = load_template(TEMPLATES_DIR / "nes-desk-wide"), load_template(TEMPLATES_DIR / "nes-desk")
    assets = load_channel_assets("8bitnews-es")
    script = json.loads(SHORT.read_text())
    assert check_desk_caption(dict(script, series=SERIES), wide, assets, burn_subtitles=False) == [
        "Gaza, historia", "de un conflicto", "Episodio 1"]
    assert check_desk_caption(dict(script, series=SERIES), wide, assets, burn_subtitles=True) is None
    assert check_desk_caption(script, wide, assets, burn_subtitles=False) is None  # not an episode of a series
    assert check_desk_caption(dict(script, series=SERIES), desk, assets, burn_subtitles=False) is None  # no room


def test_a_desk_caption_that_does_not_fit_stops_the_build_before_tts():
    from dataclasses import replace

    wide = load_template(TEMPLATES_DIR / "nes-desk-wide")
    assets = load_channel_assets("8bitnews-es")
    long = replace(assets, labels=replace(assets.labels, series=(("gaza", ("Gaza,", "historia", "de un conflicto")),)))
    with pytest.raises(BuildError, match="the desk caption .* needs 4 lines, studio.desk_caption of template "
                                         "'nes-desk-wide' holds 3"):
        check_desk_caption(dict(json.loads(SHORT.read_text()), series=SERIES), wide, long, burn_subtitles=False)


@pytest.mark.parametrize("edit, problem", [
    (lambda c: c["rect"].update(y=120), "studio.desk_caption.rect .* covers anchor m1"),
    (lambda c: c["rect"].update(y=150), "studio.desk_caption.rect .* overlaps the AI line"),
    (lambda c: c.update(color="#123456"), "studio.desk_caption.color: #123456 is not in the NES palette"),
    (lambda c: c["rect"].update(h=20), "too low for one line at font_scale 3"),
])
def test_the_validator_holds_the_desk_caption_to_the_frame(tmp_path, edit, problem):
    d = tmp_path / "nes-desk-wide"
    shutil.copytree(TEMPLATES_DIR / "nes-desk-wide", d)
    data = json.loads((d / "template.json").read_text())
    edit(data["studio"]["desk_caption"])
    (d / "template.json").write_text(json.dumps(data))
    with pytest.raises(TemplateValidationError, match=problem):
        validate_template(d, "8bitnews-es")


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


def test_every_anchor_shot_of_an_episode_shows_the_caption_on_the_desk_and_no_scene_shot_does(episode_build):
    from studio.timeline import load_timeline

    out, package, script = episode_build["dir"], episode_build["package"], episode_build["script"]
    assert package["validate"]["passed"], [c for c in package["validate"]["checks"] if not c["ok"]]
    wide = load_template(TEMPLATES_DIR / "nes-desk-wide")
    assets = load_channel_assets("8bitnews-es", "m1")
    timeline = load_timeline(out / "timeline.json")
    caption = assets.labels.series_caption(SERIES)
    rect = wide.data["studio"]["desk_caption"]["rect"]
    shots = {s["id"]: s["shot"] for s in script["scenes"]}
    for kf in json.loads((out / "timeline.json").read_text())["keyframes"]:
        shipped = np.asarray(Image.open(out / kf["path"]).convert("RGB"))[::SCALE, ::SCALE]
        args = (script, timeline, wide, assets, kf["t_s"], episode_build["assets"], False)
        with_caption = np.asarray(render_frame(*args, serious_look=False, desk_caption=caption))
        bare = np.asarray(render_frame(*args, serious_look=False))
        assert (shipped == with_caption).all(), kf["path"]
        band = shipped[rect["y"]:rect["y"] + rect["h"], rect["x"]:rect["x"] + rect["w"]]
        if shots[kf["scene_id"]] == "anchor":
            assert not (with_caption == bare).all(), kf["path"]
            # the desk in the studio's own colors, not a black band, and the caption in white on it
            assert (band == (0, 0, 0)).all(axis=2).mean() < 0.2 and (band == (252, 252, 252)).all(axis=2).any()
        else:
            assert (with_caption == bare).all(), kf["path"]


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


def test_labels_without_series_stay_as_they_were():
    labels = AiLabels(voice="AI voice", illustration="AI illustration", text="AI text")
    assert labels.series == () and labels.episode is None
    with pytest.raises(BuildError, match="no desk caption for series 'gaza'"):
        labels.series_caption(SERIES)
